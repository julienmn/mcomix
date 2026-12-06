"""backend.py - The comic book library, as a sqlite database.

One connection, in auto-commit mode, to a file holding a table of books,
a table of collections, the contain table that files one in the other,
the recent table of where a book was left, a watchlist of directories
to look in for more, and the fingerprint table of what was read of a
book to find its copies (mcomix.library.fingerprint).  A book's id is its sqlite rowid, which
sqlite hands out again as soon as the highest row is free.

The schema is versioned: DB_VERSION below is what this code expects, and
_upgrade_database() brings an older file up to it a version at a time.
"""

import contextlib
import os
import stat
import threading
import time

from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from typing import Any, TYPE_CHECKING

from mcomix import archive_tools
from mcomix import tools
from mcomix.archive import password as archive_password
from mcomix import constants
from mcomix import thumbnail_tools
from mcomix import log
from mcomix import callback
from mcomix.library import backend_types
from mcomix.library.fingerprint import Fingerprint
from mcomix.library import pixbuf_cache
from mcomix import i18n
from mcomix.i18n import _
# Only for importing legacy data from last-read module
from mcomix import last_read_page

from sqlite3 import dbapi2

if TYPE_CHECKING:
    from gi.repository import GdkPixbuf


#: What the covers of the library's books are stored as.  Nothing but
#: MComix reads them, so they need not be the PNG every program's
#: thumbnails are: WebP takes a fifth of the room.
_COVERS_STORED_AS = 'webp'


def _name_order(name: str) -> tools.NaturalKey:
    """The key collections are put in order by: their names as a
    folder's files are, case aside and runs of digits by value, so
    "Vol 2" comes before "Vol 10" and "manga" before "Zeta".  SQL's
    "order by name" compared the bytes, which put both the other way.
    """
    return tools.natural_key(name)


def _holds_anything(folder: str) -> bool:
    """Whether <folder> is there and holds a file or a folder."""
    try:
        with os.scandir(folder) as entries:
            return next(entries, None) is not None
    except OSError:
        return False


def _volume_of(path: str, known: dict[str, str]) -> str:
    """The volume <path> lies on, by the folder it is mounted on: where
    a drive or a share is mounted, or the root of the file system (on
    Windows, of its drive).

    <known> holds the answer for each folder asked about before, which
    the books of a library share.
    """
    walked = []
    folder = os.path.dirname(path)
    while folder not in known:
        walked.append(folder)
        parent = os.path.dirname(folder)
        if parent == folder or os.path.ismount(folder):
            known[folder] = folder
            break
        folder = parent
    volume = known[folder]
    for each in walked:
        known[each] = volume
    return volume


def _stored(device: int) -> int:
    """<device> as the database holds it: an SQLite INTEGER is signed,
    and a device number with its top bit set does not fit.  Windows
    gives the volume's serial number, 64 bits since Python 3.12, and one
    of a drive on GitHub's runner raised OverflowError for every book
    added from it.  Taken as signed, it stays one number for one
    device."""
    return device - (1 << 64) if device >= 1 << 63 else device


def _device_of(path: str) -> int | None:
    """The device of the file at <path>, or None if no file is there.
    On Windows it is the serial number of the volume, which stays with
    the drive; elsewhere the number of the device it is mounted from,
    which a drive plugged in again may be given anew.  As the database
    holds it: see _stored()."""
    try:
        status = os.stat(path)
    except (OSError, ValueError):
        return None
    return _stored(status.st_dev) if stat.S_ISREG(status.st_mode) else None


def _device_of_folder(folder: str) -> int | None:
    """The device of <folder>, or None if it cannot be read; as
    _device_of() gives it."""
    try:
        return _stored(os.stat(folder).st_dev)
    except (OSError, ValueError):
        return None


class _Volumes:

    """What one look through the library learns of the volumes its
    books lie on.

    The library records the volume of a book, and its device, whenever
    it finds the book's file, so that a book whose file is not there
    can be told apart: gone, from a drive that is connected, or on a
    drive that is not.  Its folder alone cannot tell: a folder deleted
    and a drive unplugged both leave the path missing, and a folder
    emptied of its last book looks like an empty folder a drive is
    mounted on.
    """

    def __init__(self, library: '_LibraryBackend') -> None:
        self._library = library
        self._of: dict[str, str] = {}
        self._devices: dict[str, int | None] = {}
        self._held: dict[str, bool] = {}
        self._found: list[tuple[str, int, int]] = []

    def found(self, book: int, path: str, device: int) -> None:
        """Note the volume of <book>, whose file was found at <path> on
        <device>, for write() to record."""
        self._found.append((_volume_of(path, self._of), device, book))

    def write(self) -> None:
        """Record the volumes found() was told of, in one transaction.

        After the upgrade that added the columns every book is found
        anew, and so is every book of a drive given a new device number:
        one commit a book, an fsync each, took 140 s over 17,000 books.
        """
        if not self._found:
            return
        with self._library.transaction():
            for row in self._found:
                self._library.execute(
                    'update Book set volume = ?, device = ? where id = ?',
                    row)
        self._found.clear()

    def there(self, volume: str, device: int | None) -> bool:
        """Whether the drive a book was last found on, at <volume> and
        on <device>, is connected.

        Something has to be mounted at <volume>, and be that drive and
        not another mounted in its place, as drive letters and fixed
        mount points take whichever drive comes: either its device is
        still <device>, or it holds another book the library found on
        it.  A drive plugged in again under a new device number, whose
        every book is gone, counts as away: the safe answer.
        """
        if volume not in self._devices:
            self._devices[volume] = (
                _device_of_folder(volume) if os.path.ismount(volume)
                else None)
        there = self._devices[volume]
        if there is None:
            return False
        if there == device:
            return True
        if volume not in self._held:
            self._held[volume] = any(
                _device_of(path) == there
                for path in self._library.fetchall(
                    'select path from Book where volume = ?', (volume,)))
        return self._held[volume]


class _LibraryBackend:

    """The library database, and the statements run against it.

    There is one of these, handed out by LibraryBackend() at the foot of
    this module.  The types in backend_types reach it that way rather
    than being handed it, which is how a book fetched from the library
    can go on asking the library questions.
    """

    #: Current version of the library database structure.
    # See method _upgrade_database() for changes between versions.
    DB_VERSION = 15

    def __init__(self) -> None:
        #: Held from running a statement to closing its cursor.  Threads
        #: other than the main one read the library through this same
        #: connection - the cover workers ask each book for the page it
        #: was left on, and the watch list scan reads the paths of the
        #: books - and sqlite3 caches prepared statements per connection,
        #: so two threads running one statement at once could step the
        #: same prepared one between them: that raised "bad parameter or
        #: other API misuse", or answered None for a row that was there.
        #: Everything below goes through execute(), fetchone(), fetchall()
        #: or the transaction methods, which take it.  Only the schema
        #: code run from here reaches the connection directly, since no
        #: other thread can hold a backend that LibraryBackend() has not
        #: handed out yet.
        self._lock = threading.Lock()

        self.watchlist = backend_types._WatchList(self)

        connection = None
        try:
            connection = self._con = self._connect(
                constants.LIBRARY_DATABASE_PATH)
            self._upgrade_database(self._library_version(),
                                   _LibraryBackend.DB_VERSION)
        except dbapi2.DatabaseError as error:
            if connection is not None:
                connection.close()
            self._open_another(error)

    @staticmethod
    def _connect(path: str) -> dbapi2.Connection:
        """A connection to the database at <path>, which answers a row
        of one column with the value alone."""

        def row_factory(cursor: dbapi2.Cursor, row: tuple[Any, ...]) -> Any:  # type: ignore[explicit-any]  # a row holds whatever the query selected
            """Return rows as sequences only when they have more than
            one element.
            """
            if len(row) == 1:
                return row[0]
            return row

        connection = dbapi2.connect(path, check_same_thread=False,
                                    isolation_level=None)
        connection.row_factory = row_factory
        # The library's filter, which SQLite's own LIKE cannot be: see
        # backend_types.matches().
        connection.create_function('mcomix_matches', 3,
                                   backend_types.matches, deterministic=True)
        return connection

    def _open_another(self, error: dbapi2.DatabaseError) -> None:
        """Go on with another library in place of the file that could
        not be read, which raised <error>.

        The library is opened by the file handler as the main window is
        built, so a library.db SQLite would not read stopped MComix
        before it had a window (upstream forum topic 768ea634).  A file
        that is not a database, or a damaged one, is kept beside as
        library.db.broken, as an unreadable preferences file is, and a
        new library is started in its place.  Any other error - a file
        that cannot be opened at all, or is locked - leaves the file
        alone, and the library is kept in memory until MComix quits.
        """
        path = constants.LIBRARY_DATABASE_PATH
        if error.sqlite_errorname in ('SQLITE_NOTADB', 'SQLITE_CORRUPT'):
            broken = path + '.broken'
            try:
                os.replace(path, broken)
            except OSError as move_error:
                log.error('The library database cannot be read (%s), '
                          'nor kept as %s: %s', error, broken, move_error)
            else:
                log.error('The library database cannot be read (%s), and '
                          'is kept as %s', error, broken)
                self._con = self._connect(path)
                self._upgrade_database(self._library_version(),
                                       _LibraryBackend.DB_VERSION)
                return
        else:
            log.error('The library database cannot be opened (%s); the '
                      'library is kept in memory until MComix quits', error)
        self._con = self._connect(':memory:')
        self._upgrade_database(self._library_version(),
                               _LibraryBackend.DB_VERSION)

    def has_books(self) -> bool:
        """Whether the library holds any book at all.

        One row looked at, rather than every id listed: at 20,000 books
        that took 4.2 ms of the Shelf's show_books().
        """
        return bool(self.fetchone('SELECT EXISTS (SELECT 1 FROM book)'))

    def get_books_in_collection(self, collection: int | None = None) -> list[int]:
        """Return a sequence with all the books in <collection>, or *ALL*
        books if <collection> is None.
        """
        return self._books_in_collection('id', collection)

    def get_book_paths_in_collection(
            self, collection: int | None = None) -> "list[tuple[int, str]]":
        """The id and path of every book in <collection>, or of every
        book in the library if <collection> is None.

        For a caller that wants both and would otherwise ask for the ids
        and then look each path up on its own, which is one statement
        per book.
        """
        return self._books_in_collection('id, path', collection)

    def _books_in_collection(self, columns: str,  # type: ignore[explicit-any]  # the rows hold whichever columns were asked for
                             collection: int | None = None) -> list[Any]:
        """<columns> of the book table, for the books in <collection>.

        The connection's row factory unwraps a row of one column, so a
        single column comes back as a list of values and several as a
        list of tuples.
        """
        if collection is None:
            return self.fetchall('select %s from Book order by id' % columns)
        if collection == constants.COLLECTION_BOOKMARKS:
            return self.fetchall(
                'select %s from Book where %s order by id'
                % (columns, backend_types.BOOKMARKED_SQL),
                (backend_types.bookmarked_paths(),))
        # One statement over the collection and everything under it,
        # rather than one each with the answers added together, which
        # named a book filed in both a collection and one under it once
        # for each.  clean_collection() survived that - its second
        # removal finds no path and does nothing - at the cost of
        # looking the book up again, and any other caller would act on
        # it twice.
        collections = [collection] + \
            self.get_all_collections_in_collection(collection)
        sql = '''select %s from Book
            where id in (select book from Contain
                         where collection in (%s))''' \
            % (columns, ', '.join('?' * len(collections)))
        return self.fetchall(sql + ' order by id', list(collections))

    def books_missing_named(self, name: str,
                            size: int) -> list[tuple[int, str]]:
        """The books called <name>, of <size> bytes, whose files are not
        where the library has them: (id, path) each."""
        return [(book, path) for book, path in self.fetchall(
            'select id, path from Book where size = ? and name = ?',
            (size, name)) if not os.path.exists(path)]

    def get_book_by_path(self, path: str) -> backend_types._Book | None:
        """Return the book at <path>, or None if the library has no
        book there.

        The path is made absolute first: that is the form add_book()
        stores, and the column it is looked up in is unique.
        """

        path = os.path.abspath(path)
        if not backend_types.storable(path):
            return None

        book = self.fetchone('''select id, name, path, pages, format,
                                       size, added
                                from book where path = ?''', (path,))

        if book:
            return backend_types._Book(*book)
        else:
            return None

    def get_book_of_file(self, path: str) -> backend_types._Book | None:
        """Return the book whose file <path> leads to, or None if the
        library has none: the book stored at <path>, or else the one
        stored under another path to the same file, through a symbolic
        link or a hard link.  For what follows the book rather than the
        path, such as the page it was left at."""
        book = self.get_book_by_path(path)
        if book is None and backend_types.storable(os.path.abspath(path)):
            book = self._book_of_same_file(os.path.abspath(path))
        return book

    def _book_of_same_file(self, path: str) -> backend_types._Book | None:
        """The book stored under another path to the file at <path>,
        or None.

        A file is the same where its device and its number on the device
        are: what a symbolic link leads to, and what each name of a hard
        link names.  The books of its size are the only ones it can be,
        so only they are looked at (book_size).  A file system that
        numbers no file, as FAT does on Windows, gives 0, which tells
        nothing apart.
        """
        try:
            found = os.stat(path)
        except OSError:
            return None
        if not found.st_ino:
            return None
        for row in self.fetchall(
                'select id, name, path, pages, format, size, added '
                'from book where size = ? and path != ? order by id',
                (found.st_size, path)):
            try:
                other = os.stat(row[2])
            except OSError:
                continue
            if os.path.samestat(found, other):
                return backend_types._Book(*row)
        return None

    def get_book_by_id(self, id: int) -> backend_types._Book | None:
        """Return the book with <id>, or None if the library has no
        such book."""

        book = self.fetchone('''select id, name, path, pages, format,
                                       size, added
                                from book where id = ?''', (id,))

        if book:
            return backend_types._Book(*book)
        else:
            return None

    def last_read_times(self) -> dict[int, str]:
        """When each book read was last read, by book id, as the recent
        table stores it: an ISO timestamp, which sorts as it reads."""
        return {book: time_set for book, time_set in self.fetchall(
            'select book, time_set from recent where time_set is not null')}

    def reading_statistics(self, books: "Iterable[int]"
                           ) -> backend_types.ReadingStatistics:
        """What has been read of <books>, given by id.

        One statement over the recent table, which holds a row for each
        book left past its first page, joined to the book table for the
        page count by its key; the books asked about are picked out here
        rather than in SQL, since "All books" may name tens of
        thousands.
        """
        wanted = set(books)
        started = finished = pages_read = 0
        # The times are kept as ISO text, which sorts as the times do,
        # so only the newest is parsed.
        last_read = ''
        for book, page, time_set, pages in self.fetchall(
                '''select recent.book, recent.page, recent.time_set,
                          book.pages
                   from recent join book on book.id = recent.book'''):
            if book not in wanted:
                continue
            # As the library's choice of a reading state parts them: a
            # book is started until it is left on its last page.
            if pages and page >= pages:
                finished += 1
            else:
                started += 1
            pages_read += min(page, pages) if pages else page
            if time_set and time_set > last_read:
                last_read = time_set
        return backend_types.ReadingStatistics(
            len(wanted), started, finished, pages_read,
            backend_types.parse_time(last_read) if last_read else None)

    def get_book_cover(self, book: int) -> "GdkPixbuf.Pixbuf | None":
        """Return a pixbuf with a thumbnail of the cover of <book>, or
        None if the cover can not be fetched.

        A book that is not in the library has no cover to fetch, which
        is one of the ways this answers None rather than an error.
        """
        path = self.get_book_path(book)
        if path is None:
            return None

        return self.get_book_thumbnail(path)

    def get_book_path(self, book: int) -> str | None:
        """Return the filesystem path to <book>, or None if <book> isn't
        in the library.
        """
        path: str | None = self.fetchone('''select path from Book
            where id = ?''', (book,))

        if path is None:
            log.error(_('! Non-existent book #%i'), book)

        return path

    def get_paths_of_books_outside_recent(self) -> list[str]:
        """The path of every book that is in the library for a reason
        other than having been read once.

        A book filed nowhere but in "Recent" got there by being opened,
        not by being collected, so the watch list scan counts it as new
        and files it properly when it turns up again.  Asked as one
        statement because the alternative is a query per book: at 40,000
        books the scan spent 173.6ms working this out a collection list
        at a time, against 31.3ms here.
        """
        paths: list[str] = self.fetchall('''select path from Book
            where id not in (select book from Contain
                             group by book
                             having count(*) = 1
                                and min(collection) = ?)''',
                                         (constants.COLLECTION_RECENT,))
        return paths

    def get_book_thumbnail(self, path: str,
                           size: int = constants.MAX_LIBRARY_COVER_SIZE
                           ) -> "GdkPixbuf.Pixbuf | None":
        """ Returns a pixbuf with a thumbnail of the cover of the book at <path>,
        or None, if no thumbnail could be generated.

        <size> is the height, in the screen's pixels, of the largest
        cover the caller may draw of it; the cover is made at least that
        large, and at least as large as the largest cover size.  One
        stored larger is answered as it is. """

        size = max(size, constants.MAX_LIBRARY_COVER_SIZE)
        while True:
            cover = self.get_chosen_cover(path)
            # Use the maximum image size the library draws, so that thumbnails
            # might be downscaled, but never need to be upscaled (and look ugly).
            thumbnailer = thumbnail_tools.Thumbnailer(dst_dir=constants.LIBRARY_COVERS_PATH,
                                                      sized_dir=constants.LIBRARY_COVERS_SIZED_PATH,
                                                      store_on_disk=True,
                                                      archive_support=True,
                                                      size=(size, size),
                                                      cover_orientation_required=True,
                                                      cover=cover,
                                                      stored_as=_COVERS_STORED_AS,
                                                      larger_is_current=True)
            thumb = thumbnailer.thumbnail(path)
            if self.get_chosen_cover(path) == cover:
                break
            # Another picture was chosen during that read, on the main
            # thread, whose delete of the stored cover may have come before
            # this read stored the old one.
            thumbnailer.delete(path)
        if self.get_book_by_path(path) is None:
            # The book left the library, or moved within it, during that
            # read. remove_book() and update_book_path() take the stored
            # cover with them, and one stored after them belongs to no
            # book. They change the row first, so one of the two always
            # sees the other's work.
            thumbnailer.delete(path)

        if thumb is None:
            log.warning(_('! Could not get cover for book "%s"'), path)
        return thumb

    def get_sized_book_cover(
            self, path: str,
            made_for: "Sequence[int]") -> "GdkPixbuf.Pixbuf | None":
        """The cover of the book at <path> as keep_sized_book_cover()
        kept it for <made_for>, or None where get_book_thumbnail() has
        to be asked: none was kept, or the cover stored has changed
        since.  It reads one small file and decodes nothing."""
        return self._covers().sized(path, made_for)

    def keep_sized_book_cover(self, path: str, pixbuf: "GdkPixbuf.Pixbuf",
                              made_for: "Sequence[int]",
                              thumbnail: "GdkPixbuf.Pixbuf") -> None:
        """Keep <pixbuf>, drawn from the <thumbnail>
        get_book_thumbnail() answered for the book at <path>, for
        get_sized_book_cover() to answer with for <made_for>: the size
        drawn, and whatever else the drawing depended on."""
        self._covers().keep_sized(path, pixbuf, made_for, thumbnail)

    def get_chosen_cover(self, path: str) -> str | None:
        """The picture the reader chose as the cover of the book at
        <path>, as FileHandler.page_member() names it, or None where
        the cover is the one guessed or the library has no such book."""
        path = os.path.abspath(path)
        if not backend_types.storable(path):
            return None
        cover: str | None = self.fetchone(
            'select cover from Book where path = ?', (path,))
        return cover

    def book_rewritten(self, path: str) -> None:
        """The book at <path> was written again by MComix: keep the
        size the library sorts it by, and drop the cover and the
        fingerprint made of the file as it was.  Each is told from a
        stale one by the file's date, which a save may have kept."""
        path = os.path.abspath(path)
        try:
            size = os.stat(path).st_size
        except OSError:
            return
        if not backend_types.storable(path):
            return
        if not self.execute('update Book set size = ? where path = ?',
                            (size, path)):
            return
        self.execute("""delete from fingerprint where book =
                        (select id from Book where path = ?)""", (path,))
        self._covers().delete(path)
        pixbuf_cache.get_pixbuf_cache().invalidate(path)
        self.book_cover_changed(path)

    def rename_last_read_member(self, path: str,
                                renamed: "Mapping[str, str]") -> None:
        """Follow the page the book at <path> was left at to the name
        <renamed> gives it now that the archive was written again; a
        page it does not name keeps what was remembered."""
        book = self.get_book_of_file(path)
        if book is None:
            return
        member = book.get_last_read_member()
        if member is None or renamed.get(member, member) == member:
            return
        self.execute('update recent set member = ? where book = ?',
                     (renamed[member], book.id))

    def set_chosen_cover(self, path: str, member: str | None) -> bool:
        """Make the picture called <member> within the book at <path>
        its cover in the library, or go back to the guessed one where
        <member> is None.  False where the library has no such book.

        The book is not changed (upstream feature request 65 asks for
        archives kept to the checksum).  The cover stored and the one
        the library last drew are of the picture that was the cover,
        and both go.
        """
        path = os.path.abspath(path)
        if not backend_types.storable(path):
            return False
        if not self.execute('update Book set cover = ? where path = ?',
                            (member, path)):
            return False
        self._covers().delete(path)
        pixbuf_cache.get_pixbuf_cache().invalidate(path)
        self.book_cover_changed(path)
        return True

    @callback.Callback
    def book_cover_changed(self, path: str) -> None:
        """Called when set_chosen_cover() has given the book at <path>
        another cover, for whatever is showing the old one."""
        pass

    def get_all_collections_in_collection(self, collection: int) -> list[int]:
        """Return every collection under <collection>, including the
        ones under those, in no particular order.

        Walked by the database rather than here: the tree cost a query
        for every node in it, which over a library of 340 collections
        was 85 statements and 1.00ms for a subtree of 84, against one
        statement and 0.09ms.  SQLite builds itself a covering index on
        supercollection for the recursive step, so only the anchor reads
        the table through.  The recursion ends because a collection is
        only ever put under one the library already holds, so the
        supercollection edges cannot make a cycle.

        A <collection> of None means the whole library elsewhere in this
        class; here it is not a collection at all and raises ValueError.
        """

        if collection is None:
            raise ValueError("Collection must not be <None>")

        return self.fetchall('''with recursive subtree(id) as (
                select id from Collection where supercollection = ?
                union all
                select Collection.id from Collection
                    join subtree on Collection.supercollection = subtree.id)
            select id from subtree''', (collection,))

    def get_collection_tree(self) -> dict[int | None, list[tuple[int, str]]]:
        """Every collection in the library, as the id and name of each
        one grouped by the collection it sits under.

        The collections at the root are under None.  Each group is in
        the order the sidebar draws it: by name as _name_order() puts
        it, with "Recent" under its translation rather than under the
        RECENT the row holds.

        The sidebar built its tree by asking for the collections under
        each one it had found and then for the name of each of those, so
        drawing it cost two statements per collection and one per
        parent - 683 over a library of 340 collections, against one
        here.
        """
        rows = self.fetchall('''select supercollection, id,
                case when id = ? then ? else name end
            from Collection''',
                             (constants.COLLECTION_RECENT, _('Recent')))
        rows.sort(key=lambda row: _name_order(row[2]))
        tree: dict[int | None, list[tuple[int, str]]] = {}
        for supercollection, id, name in rows:
            tree.setdefault(supercollection, []).append((id, name))
        return tree

    def get_all_collections(self) -> list[int]:
        """Return a sequence with all collections (flattened hierarchy).

        Sorted by collection name as get_collection_tree() sorts each
        group, with "Recent" under its translated name rather than under
        the RECENT it is stored as.
        """
        rows = self.fetchall('''select id,
                case when id = ? then ? else name end
            from Collection''',
                             (constants.COLLECTION_RECENT, _('Recent')))
        rows.sort(key=lambda row: _name_order(row[1]))
        return [id for id, name in rows]

    def get_collection_name(self, collection: int | None) -> str | None:
        """Return the name field of the <collection>, or None if the
        collection does not exist.  No collection has None for an id, so
        that is one of the ways of not existing.

        "Recent" is stored under the untranslated name RECENT and comes
        back translated, which is what the case expression is for.
        "Bookmarks" is stored nowhere.
        """
        if collection == constants.COLLECTION_BOOKMARKS:
            return _('Bookmarks')
        name: str | None = self.fetchone('''select case when id = ? then ? else name end from Collection
            where id = ?''', (constants.COLLECTION_RECENT, _('Recent'), collection,))
        return name

    def get_collection_by_name(self, name: str) -> backend_types._Collection | None:
        """Return the collection called <name>, or None if no such
        collection exists. Names are unique, so at most one such collection
        can exist.
        """
        result = self.fetchone('''select id, name, supercollection
            from collection
            where name = ?''', (name,))
        if result:
            return backend_types._Collection(*result)
        else:
            return None

    def get_collection_by_id(self, id: int | None
                             ) -> backend_types._Collection | None:
        """Return the collection with <id>, or None if there is none.

        Some ids are answered without asking the database.  None and
        COLLECTION_ALL are both the default collection, which stands for
        the whole library and has no row of its own; COLLECTION_RECENT
        has a row, but it holds the untranslated name RECENT, so the
        collection is built here with the translation instead.
        COLLECTION_BOOKMARKS has no row either.
        """
        if id is None or id == constants.COLLECTION_ALL:
            return backend_types.DefaultCollection
        elif id == constants.COLLECTION_RECENT:
            return backend_types._Collection(constants.COLLECTION_RECENT, _('Recent'))
        elif id == constants.COLLECTION_BOOKMARKS:
            return backend_types._BookmarksCollection()
        else:
            result = self.fetchone('''select id, name, supercollection
                from collection
                where id = ?''', (id,))

            if result:
                return backend_types._Collection(*result)
            else:
                return None

    def get_recent_collection(self) -> backend_types._Collection:
        """The "Recent" collection, which a book is filed in when it is
        read.

        Never None: get_collection_by_id() builds this one rather than
        looking it up, and the assertion is what says so to the type
        checker.
        """
        collection = self.get_collection_by_id(constants.COLLECTION_RECENT)
        assert collection is not None
        return collection

    def get_supercollection(self, collection: int) -> int | None:
        """Return the supercollection of <collection>."""
        supercollection: int | None = self.fetchone('''select supercollection from Collection
            where id = ?''', (collection,))
        return supercollection

    def collection_is_within(self, collection: int,
                             ancestor: int | None) -> bool:
        """Whether <collection> is <ancestor> or one of the collections
        under it, at any depth.  "All books", the ancestor None or
        COLLECTION_ALL, holds every collection there is."""
        if ancestor is None or ancestor == constants.COLLECTION_ALL:
            return True
        seen: set[int] = set()
        walk: int | None = collection
        while walk is not None and walk not in seen:
            if walk == ancestor:
                return True
            seen.add(walk)
            walk = self.get_supercollection(walk)
        return False

    def add_book(self, path: str, collection: int | None = None) -> bool:
        """Add the archive at <path> to the library. If <collection> is
        not None, it is the collection that the books should be put in.
        Return True if the book was successfully added (or was already
        added).
        """
        path = os.path.abspath(path)
        if not backend_types.storable(path):
            log.warning('Not adding "%s" to the library: its name is not '
                        'UTF-8, which is what the library stores',
                        i18n.to_display_string(path))
            return False
        if archive_tools.is_later_volume(path):
            # Read through the first volume of its set, and not a book
            # by itself: what it lists is the rest of the set from the
            # middle of a page on.
            log.info('Not adding "%s" to the library: it is a later '
                     'volume of a RAR set, or a part of a KFX book other '
                     'than its main one', i18n.to_display_string(path))
            return False
        # The date the book was added comes back with the id, so that a
        # book that is in the library already can be described to the
        # collection listeners without being read a second time.
        old = self.fetchone('''select id, added from Book
            where path = ?''', (path,))
        if old is None:
            # A symbolic link to a book the library holds, or another
            # name of its file, is that book: a second row would read
            # and draw it again, and part its collections and its place
            # in reading from the first.  The path stored first stays.
            same = self._book_of_same_file(path)
            if same is not None:
                log.info('Not adding "%s" to the library: it is "%s", '
                         'which the library holds',
                         i18n.to_display_string(path),
                         i18n.to_display_string(same.path))
                if collection is not None and same.id is not None:
                    self._file_book(same.id, collection, same)
                return True
        name = os.path.basename(path)
        # The library lists what it is given, and what a watched
        # directory holds, on the reader's behalf: an encrypted archive
        # is not asked the password of.  One whose very listing is
        # encrypted is still a book, of pages not yet known.
        with archive_password.never_asked() as withheld:
            try:
                info = archive_tools.get_archive_info(path)
            except Exception as error:
                # A handler that gives up on no password may say so by
                # raising, as libunrar does over an encrypted listing.
                # Any other failure is a damaged book, which is not
                # added; raising left the books after it in a batch
                # unadded too.
                if not withheld.wanted:
                    log.warning(_('! Could not add book "%s" to the library'),
                                i18n.to_display_string(path))
                    log.debug('%s', error)
                    return False
                info = None
        if info is None and withheld.wanted:
            mime = archive_tools.archive_mime_type(path)
            if mime is not None:
                info = (mime, 0, os.stat(path).st_size)
        if info is None:
            # Not a format MComix reads, or one no installed program
            # does: said nowhere before, so the status bar's "Could not
            # add" named books the log did not.
            log.warning('%s %s', _('! Could not add book "%s" to the '
                                   'library') % i18n.to_display_string(path),
                        archive_tools.cannot_open(path))
            return False
        format, pages, size = info
        if pages == 0 and not withheld.wanted:
            # An archive of videos, say, or of text: listed, but with
            # nothing in it to read, so nothing a cover or a page could
            # be drawn from.  One whose listing is encrypted counts its
            # pages as 0 only for not knowing them, and is a book.
            log.warning('%s %s', _('! Could not add book "%s" to the '
                                   'library') % i18n.to_display_string(path),
                        _("No images in '%s'") % name)
            return False

        # Thumbnail for the newly added book will be generated once it
        # is actually needed with get_book_thumbnail().
        try:
            volume = _volume_of(path, {})
            device = _device_of(path)
            if old is not None:
                self.execute('''update Book set
                    name = ?, pages = ?, format = ?, size = ?, volume = ?,
                    device = ? where path = ?''', (
                        name, pages, format, size, volume, device, path))
                book_id, added = old
                book = backend_types._Book(book_id, name, path, pages,
                                           format, size, added)
            else:
                # The date the row is stamped with comes back with the
                # id it was given.  Reporting datetime.now() instead put
                # a local time in ISO format where the column holds UTC
                # in sqlite's, so the library sorted a book by "Date
                # added" against a date no other book had.
                book_id, added = self.fetchone('''insert into Book
                    (name, path, pages, format, size, volume, device)
                    values (?, ?, ?, ?, ?, ?, ?)
                    returning id, added''', (name, path, pages, format, size,
                                             volume, device))
                book = backend_types._Book(book_id, name, path, pages,
                                           format, size, added)
                self.book_added(book)

            if collection is not None:
                self._file_book(book_id, collection, book)

            return True
        except dbapi2.Error:
            log.error(_('! Could not add book "%s" to the library'), path)
            return False

    def update_book_path(self, old_path: str, new_path: str) -> bool:
        """Follow the book at <old_path>, which is now at <new_path>.

        The library stores a book by its path, so a book MComix has
        moved itself would otherwise be left pointing at a file that is
        not there any more.  Its collections and where it was last read
        hang off the row's id, so they come with it; its cover is stored
        under a name made of the path, and is moved to the new one's.

        Returns whether a row was moved: False if the book was not in
        the library, and False if a row holds <new_path> already - the
        path column is unique, and a stale row there is not this book's
        to throw away.
        """
        old_path = os.path.abspath(old_path)
        new_path = os.path.abspath(new_path)
        if not (backend_types.storable(old_path)
                and backend_types.storable(new_path)):
            # Not in the library, or a name it cannot hold: the row
            # stays where it was, for "Clean up" to find gone.
            return False
        try:
            # The volume is found again by the next look that finds
            # the file.
            changed = self.execute('''update Book set path = ?, name = ?,
                volume = null, device = null where path = ?''', (
                    new_path, os.path.basename(new_path), old_path))
        except dbapi2.Error:
            log.error(_('! Could not move book "%s" in the library'), old_path)
            return False
        if changed > 0:
            self._covers().follow(old_path, new_path)
            self.book_moved(old_path, new_path)
        return changed > 0

    @callback.Callback
    def book_moved(self, old_path: str, new_path: str) -> None:
        """Called when update_book_path() has followed a book to
        <new_path>, for whatever shows it under <old_path>: the main
        window moves and renames the book being read, and the library
        its own, and either may be open over the other.  Like
        book_added(), the body is empty and the listeners are the
        point."""
        pass

    def sweep_covers(self) -> Callable[[], int] | None:
        """What takes away the stored covers that belong to no book of
        the library, as a function to run on another thread, which says
        how many files went; None where the last sweep was less than a
        day ago.

        Once a day at most, whichever MComix starts first: a book's
        covers go with it as it leaves the library, and what is left
        over is left by older versions, or by a book taken out while
        its cover was being made, which a day does not make worse; and
        MComix starts once per window.  A file in the cache folder
        records when.

        The books are read here, on the calling thread; the files are
        looked at by the function.  It takes as well what an MComix
        before 26.12 kept of drawn covers in the data folder, which
        moved to the cache folder then and was left behind, where the
        two are not the same folder (on Windows they are).
        """
        now = time.time()
        stamp = os.path.join(
            os.path.dirname(constants.LIBRARY_COVERS_SIZED_PATH),
            'library_covers_swept')
        try:
            if now - os.stat(stamp).st_mtime < thumbnail_tools.SWEEP_AFTER:
                return None
        except OSError:
            pass
        try:
            os.makedirs(os.path.dirname(stamp), 0o700, exist_ok=True)
            # Stamped now, before the sweep: another MComix started in
            # the meantime has no need to sweep as well.
            with open(stamp, 'w'):
                pass
        except OSError:
            # Unstamped, every start would sweep; better none.
            return None
        # One column, so each row is the path itself (fetchone()).
        kept: list[str] = self.fetchall('select path from book')
        before = now - thumbnail_tools.SWEEP_AFTER
        covers = self._covers()
        left = os.path.join(constants.DATA_DIR, 'library_covers_sized')
        obsolete = (None if os.path.normcase(os.path.abspath(left))
                    == os.path.normcase(os.path.abspath(
                        constants.LIBRARY_COVERS_SIZED_PATH)) else left)

        def sweep() -> int:
            removed = covers.sweep(kept, before)
            if obsolete is not None:
                # Every file in it, whatever its age: nothing reads it.
                removed += thumbnail_tools.Thumbnailer(
                    dst_dir=obsolete, sized_dir=obsolete).sweep(
                        (), float('inf'))
                with contextlib.suppress(OSError):
                    os.rmdir(obsolete)
            if removed:
                log.debug('Removed %d stored covers no book has.', removed)
            return removed
        return sweep

    @staticmethod
    def _covers() -> thumbnail_tools.Thumbnailer:
        """What keeps the covers of the library's books: where, and as
        what, as get_book_thumbnail() makes them."""
        return thumbnail_tools.Thumbnailer(
            dst_dir=constants.LIBRARY_COVERS_PATH,
            sized_dir=constants.LIBRARY_COVERS_SIZED_PATH,
            stored_as=_COVERS_STORED_AS)

    def relocate(self, old_folder: str, new_folder: str) -> int:
        """Follow every book kept in <old_folder>, at any depth, to
        <new_folder>, and say how many books that was.

        For a shelf that was moved or renamed outside MComix (upstream
        feature requests 56 and 122): the library holds each book by its
        path, so every one of them pointed at a file that was not there,
        and removing and adding them again loses their collections and
        the pages they were read to.  Those hang off the row's id and
        come with it, as in update_book_path().

        A book whose new path the library holds already keeps its row
        where it was: the path column is unique, and the row there is
        not this book's to replace.  The watched folders under
        <old_folder> are followed as well, and the covers of the books
        that moved, which are stored under names made of their paths.
        """
        old = tools.folder_prefix(old_folder)
        new = tools.folder_prefix(new_folder)
        if old == new or not (backend_types.storable(old)
                              and backend_types.storable(new)):
            return 0
        # Every path that starts with <old> and no other, as a range
        # the index on the column answers: the separator's successor
        # ends it.  A LIKE would read the folder's own % and _ as its
        # wildcards and every row of the table besides.
        end = old[:-1] + chr(ord(old[-1]) + 1)
        try:
            with self.transaction():
                books = self.fetchall(
                    'select id, path from Book where path >= ? and path < ?',
                    (old, end))
                # A book at a time rather than the lot in one statement,
                # which takes them in the order of their ids: where one
                # folder is inside the other, the place a book goes to
                # can be the place another has yet to leave, and that
                # one has to go first.  It is the one with the longer
                # path going down, and the shorter coming up.
                books.sort(key=lambda book: len(book[1]),
                           reverse=new.startswith(old))
                followed = []
                for book, path in books:
                    target = new + path[len(old):]
                    if self.execute(
                            '''update or ignore Book set path = ?,
                            volume = null, device = null
                            where id = ?''', (target, book)):
                        followed.append((path, target))
                self.execute(
                    '''update or ignore watchlist
                    set path = ? || substr(path, ?)
                    where path >= ? and path < ?''',
                    (new, len(old) + 1, old, end))
                self.execute(
                    '''update or ignore watchlist set path = ?
                    where path = ?''', (new[:-1] or new, old[:-1] or old))
        except dbapi2.Error:
            log.error(_('! Could not move book "%s" in the library'),
                      old_folder)
            return 0
        # In the same order, and for the same reason.
        covers = self._covers()
        for path, target in followed:
            covers.follow(path, target)
        return len(followed)

    @callback.Callback
    def book_added(self, book: backend_types._Book) -> None:
        """Called when add_book() has put a book in the library that was
        not there before.

        Re-adding a book that is there already updates its row and says
        nothing.  The body does nothing either: the point of the call is
        the listeners the Callback decorator runs afterwards.
        """
        pass

    @callback.Callback
    def book_added_to_collection(self, book: backend_types._Book, collection_id: int) -> None:
        """Called when a book has been filed in a collection.

        Only for a book that is really there: add_book_to_collection()
        will file an id that names no row, and stays quiet when it does.
        Like book_added(), the body is empty and the listeners are the
        point.
        """
        pass

    def add_collection(self, name: str) -> int | None:
        """Add a new collection called <name>, and return its id.

        None if it could not be added, which a name that is taken is
        the usual reason for: the name column is unique.
        """
        try:
            # The Recent pseudo collection initializes the lowest rowid
            # with -2, meaning that instead of starting from 1,
            # auto-incremental will start from -1. Avoid this.
            maxid = self.fetchone('''select max(id) from collection''')
            if maxid is not None and maxid < 1:
                collection: int = self.fetchone('''insert into collection
                    (id, name) values (?, ?) returning id''', (1, name))
            else:
                collection = self.fetchone('''insert into Collection
                    (name) values (?) returning id''', (name,))
            return collection
        except dbapi2.Error:
            log.error(_('! Could not add collection "%s"'), name)
        return None

    def add_book_to_collection(self, book: int, collection: int) -> None:
        """Put the book with id <book> into <collection>.

        The listeners take the book itself, so a caller with nothing but
        the id pays for a read of the row; add_book() has just built the
        book and hands it over instead.
        """
        self._file_book(book, collection, None)

    def _file_book(self, book: int, collection: int,
                   added: backend_types._Book | None) -> None:
        """Put the book with id <book> into <collection>, and tell the
        listeners about it.

        <added> is that book where the caller already holds it, and None
        where the row has to be read back to find out what it says.
        """
        try:
            self.execute('''insert into Contain
                (collection, book) values (?, ?)''', (collection, book))
            if added is None:
                added = self.get_book_by_id(book)
            # Contain has no foreign key on book, so an id that names no
            # row inserts happily; the listeners take a book, not a hole.
            if added is not None:
                self.book_added_to_collection(added, collection)
        except dbapi2.DatabaseError:  # E.g. book already in collection.
            pass
        except dbapi2.Error:
            log.error(_('! Could not add book %(book)s to collection %(collection)s'),
                      {"book": book, "collection": collection})

    def add_collection_to_collection(self, subcollection: int, supercollection: int | None) -> None:
        """Put <subcollection> into <supercollection>, or put
        <subcollection> in the root if <supercollection> is None.
        """
        if supercollection is None:
            self.execute('''update Collection
                set supercollection = NULL
                where id = ?''', (subcollection,))
        else:
            self.execute('''update Collection
                set supercollection = ?
                where id = ?''', (supercollection, subcollection))

    def rename_collection(self, collection: int, name: str) -> bool:
        """Rename the <collection> to <name>. Return True if the renaming
        was successful.
        """
        try:
            self.execute('''update Collection set name = ?
                where id = ?''', (name, collection))
            return True
        except dbapi2.DatabaseError:  # E.g. name taken.
            pass
        except dbapi2.Error:
            log.error(_('! Could not rename collection to "%s"'), name)
        return False

    def duplicate_collection(self, collection: int) -> bool:
        """Duplicate <collection> as a new collection beside it, holding
        the books it shows, and say whether that worked.

        A collection shows the books of every collection under it as
        well as its own, so the copy is filed with all of them - flat,
        rather than with copies of the collections under it, whose names
        would all have to change, a name being unique in the library.
        It goes under the collection the original is under, as a file
        manager puts a copy beside the file it was made from.
        """
        name = self.get_collection_name(collection)
        if name is None:  # Original collection does not exist.
            return False
        copy_name = name + ' ' + _('(Copy)')
        while self.get_collection_by_name(copy_name):
            copy_name = copy_name + ' ' + _('(Copy)')
        shown = [collection] + self.get_all_collections_in_collection(
            collection)
        with self.transaction():
            copy = self.add_collection(copy_name)
            if copy is None:  # Could not create the new.
                return False
            supercollection = self.get_supercollection(collection)
            if supercollection is not None:
                self.add_collection_to_collection(copy, supercollection)
            # The collection's own books first, with the places they
            # were given by hand; the books of those under it have none
            # in it, and get none in the copy.
            self.execute('''insert into Contain (collection, book, position)
                select ?, book, position from Contain
                where collection = ?''', (copy, collection))
            self.execute('''insert or ignore into Contain (collection, book)
                select ?, book from Contain
                where collection in (%s)''' % ','.join('?' * len(shown)),
                         [copy] + shown)
        return True

    def get_book_positions(self, collection: int | None) -> dict[int, int]:
        """The place of each book <collection> itself holds that has
        been given one by hand, by the book's id.

        A book nobody has placed is not in the answer, and neither is a
        book of a collection under this one.
        """
        return dict(self.fetchall('''select book, position from Contain
            where collection = ? and position is not null''', (collection,)))

    def get_collection_order(self, collection: int) -> list[int]:
        """The ids of the books <collection> itself holds, in the order
        they were put in by hand.

        The books nobody has placed - every book, until the first is
        moved - follow the placed ones, by their paths, which is where
        the library's covers show them.
        """
        rows = self.fetchall('''select Book.id, Contain.position, Book.path
            from Contain join Book on Book.id = Contain.book
            where Contain.collection = ?''', (collection,))
        rows.sort(key=lambda row: (row[1] is None, row[1] or 0,
                                   tools.natural_key(row[2])))
        return [row[0] for row in rows]

    def set_collection_order(self, collection: int,
                             books: Sequence[int]) -> None:
        """Place the books of <collection> in the order of <books>,
        which are ids.  An id the collection does not hold is passed
        over: it has no row to keep a place in."""
        with self.transaction():
            for position, book in enumerate(books):
                self.execute('''update Contain set position = ?
                    where collection = ? and book = ?''',
                             (position, collection, book))

    def clean_collection(self,
                         collection: int | None = None) -> tuple[int, int]:
        """Remove the books of <collection>, or of the whole library when
        it is None, whose files are gone.  Returns how many were
        removed, and how many were kept as possibly on a drive not
        connected.

        A book is gone when the volume the library last found it on is
        connected (_Volumes.there()), whatever is left of its folder.
        It is kept while that volume is not: the books on a drive left
        unplugged were all removed, with their collections, covers and
        the pages they were left at.  A book never found since the
        library began recording volumes is judged by its folder, and
        kept while that is missing or empty.
        """
        # The paths come back with the ids rather than being looked up
        # one at a time, which was a statement per book in the library.
        books = self._books_in_collection('id, path, volume, device',
                                          collection)
        volumes = _Volumes(self)
        reached: dict[str, bool] = {}
        deleted = kept = 0
        # A sweep of a real library runs the two deletes remove_book()
        # makes thousands of times; take the lot as one transaction.
        with self.transaction():
            missing = []
            for id, path, volume, device in books:
                if not path:
                    continue
                found = _device_of(path)
                if found is None:
                    missing.append((id, path, volume, device))
                elif volume is None or found != device:
                    volumes.found(id, path, found)
            volumes.write()
            for id, path, volume, device in missing:
                if volume is not None:
                    gone = volumes.there(volume, device)
                else:
                    folder = os.path.dirname(path)
                    if folder not in reached:
                        reached[folder] = _holds_anything(folder)
                    gone = reached[folder]
                if gone:
                    self.remove_book(id)
                    deleted += 1
                else:
                    kept += 1

        return deleted, kept

    def same_file_books(
            self, collection: int | None = None) -> list[list[int]]:
        """The books the library holds more than once: for each file
        with more than one row, the ids of its rows, first stored
        first.  Rows lead to one file through symbolic links, or as
        names of a hard link, as add_book() no longer stores them.
        Only files one of whose rows is in <collection>, or every one
        where it is None.

        One statement reads the books whose size another book shares,
        through the index on it, and only their files are looked at.
        A file not there, or on a file system that numbers no file
        (0), is left out.
        """
        rows = self.fetchall('''select id, path from Book
            where size in (select size from Book
                           group by size having count(*) > 1)
            order by id''')
        files: dict[tuple[int, int], list[int]] = {}
        for book, path in rows:
            try:
                found = os.stat(path)
            except OSError:
                continue
            if found.st_ino:
                files.setdefault((found.st_dev, found.st_ino),
                                 []).append(book)
        twice = [books for books in files.values() if len(books) > 1]
        if collection is None or not twice:
            return twice
        wanted = set(self._books_in_collection('id', collection))
        return [books for books in twice if not wanted.isdisjoint(books)]

    def join_books(self, books: Sequence[Sequence[int]]) -> int:
        """Fold each group of <books>, ids as same_file_books() gives
        them, into its first: that book joins the collections of the
        others, takes the cover chosen for one where none was chosen
        for it, and the page last read where that was set later than
        its own; then the others leave the library.  Returns how many
        left."""
        joined = 0
        with self.transaction():
            for kept, *others in books:
                for other in others:
                    self.execute('''insert or ignore into Contain
                        (collection, book, position)
                        select collection, ?, position from Contain
                        where book = ?''', (kept, other))
                    self.execute('''update Book
                        set cover = (select cover from Book where id = ?)
                        where id = ? and cover is null''', (other, kept))
                    self.execute('''insert or replace into Recent
                        (book, page, time_set, member)
                        select ?, page, time_set, member from Recent later
                        where book = ? and not exists
                            (select 1 from Recent where book = ?
                             and time_set >= later.time_set)''',
                                 (kept, other, kept))
                    self.remove_book(other)
                    joined += 1
        return joined

    def books_missing_from(
            self, folder: str,
            recursive: bool) -> list[tuple[int, str, int, bool]]:
        """The books the library holds in <folder>, or at any depth under
        it with <recursive>, whose files are not there: (id, path, size,
        gone) each.

        None while <folder> is not there: a watched folder renamed is
        followed by "Relocate...", and its books would otherwise all be
        gone.  A book is gone when the volume the library last found it
        on is connected (_Volumes.there()).  One never found since the
        library began recording volumes is judged by its folder: gone
        when the nearest folder above it that is there holds anything,
        so that a subfolder deleted takes its books with it, and not
        while <folder> or that nearest folder is empty, as a folder a
        drive is mounted on is while the drive is not.
        """
        if not os.path.isdir(folder):
            return []
        prefix = tools.folder_prefix(folder)
        # As relocate() reads a folder's books: a range the index on the
        # path answers, ended by the separator's successor.
        end = prefix[:-1] + chr(ord(prefix[-1]) + 1)
        books = self.fetchall(
            '''select id, path, size, volume, device from Book
            where path >= ? and path < ?''', (prefix, end))
        volumes = _Volumes(self)
        reached: dict[str, bool] = {folder: _holds_anything(folder)}
        missing = []
        for book, path, size, volume, device in books:
            if not recursive and os.sep in path[len(prefix):]:
                continue
            found = _device_of(path)
            if found is None:
                missing.append((book, path, size, volume, device))
            elif volume is None or found != device:
                volumes.found(book, path, found)
        # Before the books missing are judged: there() reads the books
        # recorded on a volume.
        volumes.write()
        judged = []
        for book, path, size, volume, device in missing:
            if volume is not None:
                gone = volumes.there(volume, device)
            elif not reached[folder]:
                gone = False
            else:
                there = os.path.dirname(path)
                while len(there) >= len(prefix) \
                        and not os.path.isdir(there):
                    there = os.path.dirname(there)
                if there not in reached:
                    reached[there] = _holds_anything(there)
                gone = reached[there]
            judged.append((book, path, size, gone))
        return judged

    def remove_book(self, book: int) -> None:
        """Remove the <book> from the library."""
        path = self.get_book_path(book)
        # The row goes before the cover, which get_book_thumbnail() relies
        # on: a read in flight that stores after this checks for the row.
        self.execute('delete from Book where id = ?', (book,))
        if path is not None:
            self._covers().delete(path)
        self.execute('delete from Contain where book = ?', (book,))
        # A book's id is its sqlite rowid, which is handed out again as
        # soon as the highest row is free, so a page left behind here
        # belongs to whichever book is added next.
        self.execute('delete from Recent where book = ?', (book,))
        self.execute('delete from fingerprint where book = ?', (book,))

    def fingerprints(self) -> dict[int, Fingerprint]:
        """The fingerprint stored of each book that has one, by its id;
        whether each is current is for the caller to see
        (fingerprint.is_current()).  The whole table, as a search for
        copies reads it."""
        found = {}
        for book, size, mtime, pages, samples, digest in self.fetchall(
                '''select book, size, mtime, pages, samples, digest
                from fingerprint'''):
            unpacked = Fingerprint.unpacked_samples(samples)
            if unpacked is not None:
                found[book] = Fingerprint(
                    size, mtime, pages, unpacked, digest)
        return found

    def store_fingerprint(self, book: int,
                          fingerprint: Fingerprint) -> None:
        """Keep <fingerprint> as that of <book>, in place of any before.
        Not for a book that is no longer in the library, which a read
        that ends after its removal would leave behind for whichever
        book takes its id next: one statement, so that a removal on
        another thread comes wholly before or after it."""
        self.execute('''insert or replace into fingerprint
            (book, size, mtime, pages, samples, digest)
            select ?, ?, ?, ?, ?, ? where exists
            (select 1 from Book where id = ?)''', (
                book, fingerprint.size, fingerprint.mtime,
                fingerprint.pages, fingerprint.packed_samples(),
                fingerprint.digest, book))

    def store_digest(self, book: int, fingerprint: Fingerprint,
                     digest: bytes) -> None:
        """Keep <digest> as the hash of the file of <book>, if its
        stored fingerprint is still <fingerprint>'s file: one read again
        meanwhile is of another."""
        self.execute('''update fingerprint set digest = ?
            where book = ? and size = ? and mtime = ?''', (
                digest, book, fingerprint.size, fingerprint.mtime))

    def remove_collection(self, collection: int) -> None:
        """Remove the <collection> from the library.

        The books in it are not removed, only their membership of it, and
        a collection under it is moved to the root rather than going with
        its parent - so nothing a reader has added to the library is lost
        by removing a shelf it was on.

        All of it is one transaction.  A collection's id is its sqlite
        rowid, which is handed out again as soon as the highest row is
        free, so an interrupted removal that had deleted the Collection
        row but not yet cleared the rows naming it would give the next
        collection created the deleted one's books and children - the
        same hazard the version 8 upgrade step repairs for books.  The
        references go first for the same reason: the row that names the
        collection is the last thing to go, so there is no moment at
        which the rows pointing at it outlive it.
        """
        with self.transaction():
            self.execute('''update watchlist set collection = NULL
                where collection = ?''', (collection,))
            self.execute('delete from Contain where collection = ?',
                         (collection,))
            self.execute('''update Collection set supercollection = NULL
                where supercollection = ?''', (collection,))
            self.execute('delete from Collection where id = ?',
                         (collection,))

    def remove_book_from_collection(self, book: int, collection: int) -> None:
        """Remove <book> from <collection>."""
        self.execute('''delete from Contain
            where book = ? and collection = ?''', (book, collection))

    def execute(self, statement: str,
                parameters: "Sequence[str | int | float | bytes | None]" = ()
                ) -> int:
        """Run <statement>, and return how many rows it changed.

        For a statement whose rows nobody reads; fetchone() and
        fetchall() are for those that answer with some.  All three
        hold the lock from running the statement to closing its cursor,
        so that no cursor outlives the call - see __init__().
        """
        with self._lock:
            cursor = self._con.execute(statement, parameters)
            try:
                return cursor.rowcount
            finally:
                cursor.close()

    def fetchone(self, statement: str,  # type: ignore[explicit-any]  # a row holds whatever the query selected
                 parameters: "Sequence[str | int | float | bytes | None]" = ()
                 ) -> Any:
        """Run <statement>, and return the first row it answers with, or
        None if it answers with none.

        The connection's row factory unwraps a row of one column, so a
        single column comes back as the value itself.
        """
        with self._lock:
            cursor = self._con.execute(statement, parameters)
            try:
                return cursor.fetchone()
            finally:
                cursor.close()

    def fetchall(self, statement: str,  # type: ignore[explicit-any]  # as fetchone()
                 parameters: "Sequence[str | int | float | bytes | None]" = ()
                 ) -> list[Any]:
        """Run <statement>, and return every row it answers with, each
        unwrapped as fetchone() says."""
        with self._lock:
            cursor = self._con.execute(statement, parameters)
            try:
                return cursor.fetchall()
            finally:
                cursor.close()

    @contextlib.contextmanager
    def transaction(self) -> Iterator[None]:
        """Run the statements in the block as one transaction.

        The connection is in auto-commit mode, so without this every
        statement is a transaction of its own - which on a real
        filesystem is a journal write and an fsync each. Any loop that
        writes a row per book wants this around it.

        Nesting does nothing: the outermost block is the transaction.
        The commit happens whether the block raised or not, because
        what was written before an error stays written, which is what
        auto-commit did.
        """
        if self._con.isolation_level is not None:
            # A caller further out is already holding one.
            yield
            return

        self.begin_transaction()
        try:
            yield
        finally:
            self.end_transaction()

    @contextlib.contextmanager
    def _migration(self) -> Iterator[None]:
        """Run one upgrade step as an all-or-nothing transaction.

        The steps that rebuild a table rename the original aside, create
        the new one, copy the rows across and drop the original.  In
        auto-commit mode each of those four commits by itself, so an
        upgrade that stops after the rename leaves a database with no
        book table and a book_old holding every row - and
        _library_version() reads a missing book table as a database that
        is not there yet, answers -1, and has _create_tables() write an
        empty schema over the top.  The library then opens and reports no
        books at all, every one of them still in book_old where nothing
        will ever look again.

        transaction() is deliberately not this, on two counts.  It
        commits whether the block raised or not, because a bulk write
        that stops half way has written what it wrote, which is what
        auto-commit would have done, whereas a schema that stops half way
        is not usable.  And it opens the transaction by setting
        isolation_level, which the sqlite3 module acts on only for
        insert, update, delete and replace: an alter, create or drop runs
        outside the transaction it looks as though it is in, and survives
        the rollback.  Every statement here is one of those, so the BEGIN
        is issued by hand.

        This does not nest, and does not need to - the upgrade runs from
        __init__(), on a connection no caller has yet seen.
        """
        self._con.execute('begin immediate')
        try:
            yield
        except BaseException:
            self._con.rollback()
            raise
        else:
            self._con.commit()

    def begin_transaction(self) -> None:
        """ Normally, the connection is in auto-commit mode. Calling
        this method will switch to transactional mode, automatically
        starting a transaction when a DML statement is used. """
        with self._lock:
            self._con.isolation_level = 'IMMEDIATE'

    def end_transaction(self) -> None:
        """ Commits any changes to the database and switches back
        to auto-commit mode. """
        with self._lock:
            self._con.commit()
            self._con.isolation_level = None

    def close(self) -> None:
        """Commit changes and close the connection.

        The singleton goes with it, so that the next LibraryBackend()
        call opens the database again rather than handing out a closed
        connection.
        """
        with self._lock:
            self._con.commit()
            self._con.close()

        global _backend
        _backend = None

    def _table_exists(self, table: str) -> bool:
        """Whether <table> exists in the database.

        Asked of sqlite_master rather than of "pragma table_info",
        whose argument is part of the statement and so has to be
        pasted into it: a name that is not a bare identifier made that
        a syntax error rather than an answer.
        """
        cursor = self._con.execute("""select 1 from sqlite_master
            where type = 'table' and name = ?""", (table,))
        exists = cursor.fetchone() is not None
        cursor.close()
        return exists

    def _library_version(self) -> int:
        """Which version of the schema the database file holds.

        The version is a row of the info table.  A file without the
        book, collection and contain tables has not been created yet and
        answers -1; one that has them but no info table was written by
        Comix, before the version was recorded, and answers 0.  An info
        table with no version row is a file this cannot place, and
        answers -1 as well, which has the tables created over it - every
        create is "if not exists", so whichever tables are there
        survive, and the version row is written to the current version
        whether or not one was already held.
        """

        # Check if Comix' tables exist
        tables = ('book', 'collection', 'contain')
        for table in tables:
            if not self._table_exists(table):
                return -1

        if self._table_exists('info'):
            cursor = self._con.cursor()
            version = cursor.execute('''select value from info
                where key = 'version' ''').fetchone()
            cursor.close()

            if not version:
                log.warning(_('Could not determine library database version!'))
                return -1
            else:
                return int(version)
        else:
            # Comix database format
            return 0

    def _create_tables(self) -> None:
        """Create the tables a library needs, as one transaction.

        All six or none of them, because the info table is written in the
        middle of the list and is what says the database is complete.  A
        creation that stopped after it left book, collection, contain and
        info behind, which _library_version() reads as a finished version
        9 database - so _upgrade_database() found nothing to do, and the
        library opened every time thereafter with no watchlist and no
        recent table, raising "no such table: watchlist" out of the watch
        list on each attempt and never repairing itself.
        """
        with self._migration():
            self._create_table_book()
            self._create_index_book_volume()
            self._create_index_book_size()
            self._create_table_collection()
            self._create_table_contain()
            self._create_table_info()
            self._create_table_watchlist()
            self._create_table_recent()
            self._create_table_fingerprint()

    def _upgrade_database(self, from_version: int, to_version: int) -> None:
        """Bring the database from <from_version> up to <to_version>.

        Each step is written against the schema the step before it left,
        so they are applied in order and a file of any age arrives at
        the current one.  A <from_version> of -1 is a database that is
        not there yet, and is created at the current version instead of
        being upgraded.

        The version is written last, so an upgrade that stops part way is
        attempted again next time; every step is safe to run twice, which
        is what makes that work.  A step that rebuilds a table is one
        transaction on its own, so a stop inside one leaves the table it
        was rebuilding alone rather than half rebuilt - see _migration().
        """

        if from_version == -1:
            self._create_tables()
            return

        if from_version != to_version:
            upgrades = list(range(from_version, to_version))
            log.info(_("Upgrading library database version from %(from)d to %(to)d."),
                     {"from": from_version, "to": to_version})

            if 0 in upgrades:
                # Upgrade from Comix database structure to DB version 1
                # (Added table 'info')
                self._create_table_info()

            if 1 in upgrades:
                # Upgrade to database structure version 2.
                # (Added table 'watchlist' for storing auto-add directories)
                self._create_table_watchlist()

            if 2 in upgrades:
                # Changed 'added' field in 'book' from date to datetime.
                with self._migration():
                    self._con.execute('''alter table book rename to book_old''')
                    self._create_table_book()
                    self._con.execute('''insert into book
                        (id, name, path, pages, format, size, added)
                        select id, name, path, pages, format, size, datetime(added)
                        from book_old''')
                    self._con.execute('''drop table book_old''')

            if 3 in upgrades:
                # Added field 'recursive' to table 'watchlist'
                with self._migration():
                    self._con.execute('''alter table watchlist rename to watchlist_old''')
                    self._create_table_watchlist()
                    self._con.execute('''insert into watchlist
                        (path, collection, recursive)
                        select path, collection, 0 from watchlist_old''')
                    self._con.execute('''drop table watchlist_old''')

            if 4 in upgrades:
                # Added table 'recent' to store recently viewed book information and
                # create a collection (-2, Recent).
                #
                # Not a _migration(): the migration deletes the legacy
                # lastreadpage.db when it has carried its rows over, and
                # no rollback brings a deleted file back, so a stopped
                # upgrade would lose the pages that were already moved
                # along with the file they came from.  Committing as it
                # goes is safe instead, because the step can be run
                # again: _init_database() recreates the legacy file when
                # it is not there, and the second run finds it empty and
                # moves nothing.
                self._create_table_recent()
                # The books it adds are written as add_book() writes
                # them, with the columns of version 13.
                self._add_columns_book_volume()
                lastread = last_read_page.LastReadPage(self)
                lastread.migrate_database_to_library(constants.COLLECTION_RECENT)

            if 5 in upgrades:
                # Changed all 'string' columns into 'text' columns.  Both
                # rebuilds are one step and so one transaction: a
                # database holding the new book table and the old
                # collection one is a shape no step is written against.
                with self._migration():
                    self._con.execute('''alter table book rename to book_old''')
                    self._create_table_book()
                    self._con.execute('''insert into book
                        (id, name, path, pages, format, size, added)
                        select id, name, path, pages, format, size, added from book_old''')
                    self._con.execute('''drop table book_old''')

                    self._con.execute('''alter table collection rename to collection_old''')
                    self._create_table_collection()
                    self._con.execute('''insert into collection
                        (id, name, supercollection)
                        select id, name, supercollection from collection_old''')
                    self._con.execute('''drop table collection_old''')

            if 6 in upgrades:
                # Non-localized name for Recent collection
                self._con.execute('''update collection set name = ? where id = ?''',
                                  ('RECENT', constants.COLLECTION_RECENT))

            if 7 in upgrades:
                # Added an index on contain (book); see
                # _create_index_contain_book().
                self._create_index_contain_book()

            if 8 in upgrades:
                # remove_book() used to leave the removed book's row in
                # recent behind, and a book's id is its sqlite rowid,
                # which is handed out again as soon as the highest row
                # is free: those rows belong to whichever book was added
                # next.  Nothing tells them apart from a live one after
                # the fact, so every recent row naming a book that is
                # gone goes.  This is a repair rather than a schema
                # change - a database written before it is readable by
                # an MComix that has it, and the other way round - and
                # it costs 1.5ms over 20,000 recent rows.
                self._con.execute('''delete from recent
                    where book not in (select id from book)''')

            if 9 in upgrades:
                # The name within its archive of the page a book was
                # left on, which finds that page wherever a change of
                # sort order has put it.  An older MComix leaves the
                # column alone and writes rows without it, so a file it
                # has opened says version 9 again with the column
                # already there: added only where it is missing.
                columns = [row[1] for row in self._con.execute(
                    '''pragma table_info(recent)''').fetchall()]
                if 'member' not in columns:
                    self._con.execute(
                        '''alter table recent add column member text''')

            if 10 in upgrades:
                # The picture the reader chose as a book's cover, by its
                # name within the archive (upstream feature request
                # 65).  As with the column above: an older MComix
                # leaves it alone and labels the file with its own
                # version, so it is added only where it is missing.
                columns = [row[1] for row in self._con.execute(
                    '''pragma table_info(book)''').fetchall()]
                if 'cover' not in columns:
                    self._con.execute(
                        '''alter table book add column cover text''')

            if 11 in upgrades:
                # The place of a book in the order its collection was
                # put in by hand, a reading list (upstream feature
                # request 19).  Null for a book nobody has placed.  As
                # with the two columns above, it is added only where an
                # older MComix has not left it there already.
                columns = [row[1] for row in self._con.execute(
                    '''pragma table_info(contain)''').fetchall()]
                if 'position' not in columns:
                    self._con.execute(
                        '''alter table contain add column position integer''')

            if 12 in upgrades:
                self._add_columns_book_volume()

            if 13 in upgrades:
                # The fingerprint table, for finding a book's copies.
                # An older MComix writes its own version back and leaves
                # the table alone, so its removals leave rows behind,
                # and this step runs again once this one opens the file:
                # the rows of books gone go, as step 8 does for recent.
                # A row an id handed out again inherits is of another
                # file's size and time, which is read again anyway.
                self._create_table_fingerprint()
                self._con.execute('''delete from fingerprint
                    where book not in (select id from book)''')

            if 14 in upgrades:
                self._create_index_book_size()

            self._con.execute('''update info set value = ? where key = 'version' ''',
                              (str(_LibraryBackend.DB_VERSION),))

    def _create_table_book(self) -> None:
        self._con.execute('''create table if not exists book (
            id integer primary key,
            name text,
            path text unique,
            pages integer,
            format integer,
            size integer,
            added datetime default current_timestamp,
            cover text,
            volume text,
            device integer)''')

    def _create_index_book_size(self) -> None:
        """Index the size of each book's file, by which the books that
        another path to a file may be are looked up
        (_book_of_same_file)."""
        self._con.execute(
            'create index if not exists book_size on book (size)')

    def _create_index_book_volume(self) -> None:
        """Index the volume books were found on, which _Volumes.there()
        looks a volume's books up by."""
        self._con.execute('''create index if not exists book_volume
            on book (volume)''')

    def _add_columns_book_volume(self) -> None:
        """Add the volume and the device each book was last found on
        (_Volumes), which tell a book deleted from one on a drive not
        connected; null until the book is next found.  As with the
        columns of the steps before, each is added only where it is
        missing, so that the step can run twice."""
        columns = [row[1] for row in self._con.execute(
            '''pragma table_info(book)''').fetchall()]
        if 'volume' not in columns:
            self._con.execute('''alter table book add column volume text''')
        if 'device' not in columns:
            self._con.execute(
                '''alter table book add column device integer''')
        self._create_index_book_volume()

    def _create_table_collection(self) -> None:
        self._con.execute('''create table if not exists collection (
            id integer primary key,
            name text unique,
            supercollection integer)''')

    def _create_table_contain(self) -> None:
        self._con.execute('''create table if not exists contain (
            collection integer not null,
            book integer not null,
            position integer,
            primary key (collection, book))''')
        self._create_index_contain_book()

    def _create_index_contain_book(self) -> None:
        """Index the second half of contain's primary key.

        That key is (collection, book), which a lookup by book alone
        cannot use, so 'delete from Contain where book = ?' - one of the
        two statements remove_book() runs - scanned the whole table.
        Removing books in bulk was therefore quadratic in the size of
        the library.
        """
        self._con.execute('''create index if not exists contain_book
            on contain (book)''')

    def _create_table_info(self) -> None:
        self._con.execute('''create table if not exists info (
            key text primary key,
            value text)''')
        # "or replace", because the table may already hold a version
        # row: a file whose info table outlived the tables it describes
        # is placed at -1 and has the whole schema created over it, and a
        # plain insert raised IntegrityError there and left the library
        # unopenable.  The current version is the right answer in that
        # case - the tables that were missing have just been created at
        # it - and it is what the row holds on every other path here.
        self._con.execute('''insert or replace into info
            (key, value) values ('version', ?)''',
                          (str(_LibraryBackend.DB_VERSION),))

    def _create_table_watchlist(self) -> None:
        self._con.execute('''create table if not exists watchlist (
            path text primary key,
            collection integer references collection (id) on delete set null,
            recursive boolean not null)''')

    def _create_table_fingerprint(self) -> None:
        """What was read of each book to find its copies; see
        mcomix.library.fingerprint.  A row is for the file as it was at
        <size> and <mtime>, in nanoseconds; <digest>, the hash of the
        whole file, is null until one was made."""
        self._con.execute('''create table if not exists fingerprint (
            book integer primary key,
            size integer not null,
            mtime integer not null,
            pages integer not null,
            samples blob not null,
            digest blob)''')

    def _create_table_recent(self) -> None:
        self._con.execute('''create table if not exists recent (
            book integer primary key,
            page integer,
            time_set datetime,
            member text)''')
        self._con.execute('''insert or ignore into collection (id, name)
            values (?, ?)''', (constants.COLLECTION_RECENT, 'RECENT'))


_backend: "_LibraryBackend | None" = None


def LibraryBackend() -> _LibraryBackend:
    """The one library backend, opened on the first call.

    Everything that touches the library goes through this, so that there
    is a single connection to the database file rather than one per
    caller.
    """
    global _backend
    if _backend is not None:
        return _backend
    else:
        _backend = _LibraryBackend()
        return _backend

# vim: expandtab:sw=4:ts=4

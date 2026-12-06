"""file_handler.py - Opening a book, and unpacking it as it is read.

A book is either an archive or a run of loose image files, and this is
what tells the two apart and hands the image handler a list of image
files either way.  For loose images that list is ready at once.  An
archive is unpacked into a temporary directory in the background, so
the list names files that do not exist yet: file_is_available() says
whether one has been written out, wait_on_file() blocks until it has,
and the file_available callback announces each one as it arrives.

Opening an archive is therefore not over when open_file() returns.  The
extractor lists the archive on a thread of its own and calls back into
_listed_contents(), which sorts the images out from the comment files
and goes on to _archive_opened() - and even that can end in a question
to the reader about resuming where they left off, whose answer arrives
later still.

Where the reader left off is kept in two places.  The library records
the last page read of each archive, which is what that question offers.
Separately, the file and page open at any moment are written to a
pickle of their own, and a start-up after "quit and save" reads it back
to reopen the book.
"""


import contextlib
import json
import os
import shutil
import tempfile
import threading
import random
import re
import pickle
from gi.repository import GLib, Gtk

from mcomix.preferences import prefs
from mcomix import archive_extractor
from mcomix import archive_tools
from mcomix import image_tools
from mcomix import tools
from mcomix import constants
from mcomix import file_provider
from mcomix import callback
from mcomix import log
from mcomix import last_read_page
from mcomix import message_dialog
from mcomix import save_progress
from mcomix.library import backend
from mcomix import i18n
from mcomix.i18n import _

from collections import OrderedDict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from typing import NamedTuple, TYPE_CHECKING

if TYPE_CHECKING:
    # main imports this module, so the window it is handed can only be
    # named while the checker is reading and not while Python is.
    from mcomix import main
from mcomix.dialog import Response

from collections.abc import Callable


def listed_with(path: str) -> list[str] | None:
    """The books the library showed when <path> was picked from it, in
    the order shown, where <path> is the book the last one picked from
    there led to; None otherwise.

    A book reopened from the last session - "auto load last file", or
    "Save and quit" - walks the books it was being read among for Next
    and Previous archive, as it did before the restart, rather than its
    folder.
    """
    try:
        with open(constants.LIBRARY_LIST_PATH, encoding='utf-8') as file:
            listed = json.load(file)
    except (OSError, ValueError):
        return None
    if not (isinstance(listed, list)
            and all(isinstance(book, str) for book in listed)):
        return None
    return listed if os.path.abspath(path) in listed else None


def _keep_listed(listed: Sequence[str] | None) -> None:
    """Keep <listed> for listed_with(), or forget the books kept where
    it is None: a book opened any other way walks its folder."""
    try:
        if listed is None:
            os.remove(constants.LIBRARY_LIST_PATH)
            return
        os.makedirs(os.path.dirname(constants.LIBRARY_LIST_PATH),
                    exist_ok=True)
        with tools.atomic_write(constants.LIBRARY_LIST_PATH) as file:
            json.dump([os.path.abspath(book) for book in listed], file)
    except FileNotFoundError:
        pass
    except OSError as error:
        log.debug('Could not keep the books listed: %s', error)


#: How many closed books keep their unpacked pages: the one before and
#: the one after the book being read, which is where Next and Previous
#: archive lead back to (upstream feature request 129).
KEPT_BOOKS = 2


class _Unpacked(NamedTuple):

    """The pages of a closed book, left where they were unpacked."""

    #: The temporary directory the book was unpacked into.
    directory: str
    #: The files in it that were whole, by their names in the archive.
    members: frozenset[str]
    #: What they take on disk, in bytes.
    size: int


def unpack_folder() -> str | None:
    """The folder a book is unpacked into: the one the preference "unpack
    folder" names, or None for the system's temporary folder (upstream
    feature request 114, which wanted a RAM disk).  A folder that has
    gone, or cannot be written to, is passed over with a warning rather
    than leaving the book unopened."""
    folder: str = prefs['unpack folder']
    if not folder:
        return None
    if os.path.isdir(folder) and os.access(folder, os.W_OK | os.X_OK):
        return folder
    log.warning(_('! Could not unpack into %s; the temporary folder is used instead.'),
                folder)
    return None


def _pick_at_random(files: Sequence[str], leave_out: set[str]) -> str | None:
    """One of <files> that is not in <leave_out>, picked at random, or
    None.  A file named as an archive that does not read as one is
    passed over, as Next and Previous book pass it over."""
    candidates = [path for path in files if path not in leave_out]
    while candidates:
        path = random.choice(candidates)
        if archive_tools.archive_mime_type(path) is not None:
            return path
        candidates.remove(path)
    return None


def _run_once(step: "Callable[[], object]") -> bool:
    """Run <step> from the main loop, once."""
    step()
    return GLib.SOURCE_REMOVE


class FileHandler:

    """The FileHandler keeps track of the actual files/archives opened.

    While ImageHandler takes care of pages/images, this class provides
    the raw file names for archive members and image files, extracts
    archives, and lists directories for image files.
    """

    def __init__(self, window: 'main.MainWindow') -> None:
        #: Indicates if files/archives are currently loaded/loading.
        self.file_loaded = False
        self.file_loading = False
        #: True while one book is being put in the place of another:
        #: the book going is closed first, and for that moment nothing
        #: is open, but the window is to show nothing of that.
        self.file_opening = False
        #: What was asked for meanwhile, by wait_for_opening(), to be
        #: done once the new book is open.
        self._after_opening: list[Callable[[], object]] = []
        #: None if current file is not an archive, or unrecognized format.
        self.archive_type: int | None = None

        #: The archive that is open, or the image file the book was
        #: opened at.  Not the page on screen: which page that is
        #: belongs to the image handler, and it moves as the book is
        #: read while this does not.
        self._current_file: str | None = None
        self._window = window
        #: Path to opened archive file, or directory containing current images.
        self._base_path: str | None = None
        #: Temporary directory used for extracting archives.
        self._tmp_dir: str | None = None
        #: Where the copies of files dropped into the archive editor
        #: are kept, made when the first is dropped; see keep_copy().
        self._dropped_dir: str | None = None
        #: The name within the archive of each page that the archive
        #: was written again under, by the path of its file: a save
        #: numbers the pages anew, and their files stay where they were
        #: unpacked to.
        self._member_names: dict[str, str] = {}
        #: The open archive as it was when it was opened: its path, the
        #: time it was last written and its size.  None for a book that
        #: is no archive, and for one whose file could not be asked.
        self._archive_stamp: "tuple[str, int, int] | None" = None
        #: The open archive as MComix last wrote it, None before then:
        #: what a save expects to find on disk.
        self._written_stamp: "tuple[str, int, int] | None" = None
        #: Whether the unpacked pages are still what the archive holds.
        self._pages_as_unpacked = True
        #: The unpacked pages of the books closed last, by what each
        #: archive was when it was opened, the oldest first.  False once
        #: the window is closing, when nothing more is kept.
        self._kept: "OrderedDict[tuple[str, int, int], _Unpacked]" = \
            OrderedDict()
        self._keeping = True
        #: Set when the file is closed, so that a thread waiting on an
        #: extraction gives up instead of waiting for a file that is no
        #: longer coming.
        self._stop_waiting = False
        #: The prompt asking whether to resume, until it is answered.
        self._resume_prompt: message_dialog.MessageDialog | None = None
        #: List of comment files inside of the currently opened archive.
        self._comment_files: list[str] = []
        #: The members of the open archive that are neither pages nor
        #: comments: metadata files, above all, which nothing in MComix
        #: reads but which the archive is not the same archive without.
        self._other_files: list[str] = []
        #: Mapping of absolute paths to archive path names.
        self._name_table: dict[str, str] = {}
        #: Archive extractor.
        self._extractor = archive_extractor.Extractor()
        self._extractor.file_extracted += self._extracted_file
        self._extractor.contents_listed += self._listed_contents
        self._extractor.listing_failed += self._listing_failed
        self._extractor.unpacking_failed += self._unpacking_failed
        #: Condition to wait on when extracting archives and waiting on files.
        self._condition: threading.Condition | None = None
        #: Provides a list of available files/archives in the open directory.
        self._file_provider: file_provider.FileProvider | None = None
        #: Which kind of file the walk through sibling directories is
        #: looking for, archives or images.
        self._directory_listmode = file_provider.FileProvider.IMAGES
        #: The books "Shuffle books" has opened in this round, in the
        #: order Next and Previous book walk them: the newest at the
        #: end, those Previous reached past the first at the start.
        self._shuffle_trail: list[str] = []
        #: The books the library showed when the open book was picked
        #: from it, in the order shown, kept while Next and Previous
        #: book walk its folder instead (walk_library_list()); None
        #: for a book opened any other way.
        self._library_list: list[str] | None = None
        #: Keeps track of the last read page in archives
        self.last_read_page = last_read_page.LastReadPage(backend.LibraryBackend())
        #: Regexp used for determining which archive files are comment files.
        #: update_comment_extensions() just below fills it in.
        self._comment_re: re.Pattern[str]
        self.update_comment_extensions()

        self.last_read_page.set_enabled(bool(prefs['store recent file info']))

    @property
    def _archive_condition(self) -> threading.Condition:
        """The condition the extractor signals on, which an archive has.

        _open_archive() takes it from the extractor and puts it back to
        None if that raised, so an archive that opened has one.  Saying
        which invariant broke beats an attribute error on None for
        whoever asked about a file when no archive was open.
        """
        if self._condition is None:
            raise ValueError('no archive is open')
        return self._condition

    @property
    def _opened_provider(self) -> file_provider.FileProvider:
        """What lists the files beside the open one.

        There is one from _initialize_fileprovider() onwards, and
        close_file() is the only thing that takes it away again.
        """
        if self._file_provider is None:
            raise ValueError('no file has been opened')
        return self._file_provider

    def refresh_file(self, *args: object, **kwargs: object) -> None:
        """Close the current file(s)/archive and reload them.

        A file deleted since it was opened is replaced by the one nearest
        to it in its folder: the next in the folder's order, or the last
        where it was the last.  Only where the folder holds nothing of
        its kind is the reader told it is gone.
        """
        real_path = self._window.imagehandler.get_real_path()
        if self.file_loaded and real_path is not None:
            current_file = os.path.abspath(real_path)
            start_member = None
            if not os.path.exists(current_file):
                nearest = self.nearest_in_folder(current_file)
                if nearest is not None:
                    self.open_file(nearest, keep_fileprovider=True)
                    return
            if self.archive_type is not None:
                start_page = self._window.imagehandler.get_current_page()
                # The picture on screen, by its name in the archive: a
                # change to how the archive is sorted reopens it, and
                # the page number it had then names another picture.
                start_member = self.page_member(start_page)
            else:
                start_page = 0
            # A picture its folder no longer lists - one in a folder
            # below, with the folders in it no longer read as part of
            # it - is opened in its own folder.
            keep = (self.archive_type is not None or current_file in
                    self._opened_provider.list_files(
                        file_provider.FileProvider.IMAGES))
            self.open_file(current_file, start_page, keep_fileprovider=keep,
                           start_member=start_member)

    def book_moved(self, old: str, new: str) -> bool:
        """Put the open book, moved or renamed from <old> to <new>, in
        its place among the books it is walked among, where those are
        a list - the library's, or the files opened together - and say
        whether they are.

        Reopened at <new> as a book opened afresh, it lost the list:
        it was alone in it, and Next archive went on through the
        folders.  Among the books of its folder it goes on among those
        of the folder it is now in, which is what opening it there
        does.
        """
        provider = self._file_provider
        old, new = os.path.abspath(old), os.path.abspath(new)
        if not (isinstance(provider, file_provider.PreDefinedFileProvider)
                and provider.moved(old, new)):
            return False
        kept = listed_with(old)
        if kept is not None:
            _keep_listed([new if book == old else book for book in kept])
        if self._library_list is not None:
            self._library_list = [new if book == old else book
                                  for book in self._library_list]
        return True

    def walks_library_list(self) -> bool:
        """Whether Next and Previous book walk the books the library
        showed when the open book was picked from it, rather than its
        folder."""
        return (self._library_list is not None
                and isinstance(self._file_provider,
                               file_provider.PreDefinedFileProvider))

    def can_walk_library_list(self) -> bool:
        """Whether the open book can walk the library's books and its
        folder's in turn: it was picked from the library, and is still
        one of the books shown there.  One reached through its folder
        since may be none of them."""
        return (self.file_loaded and self._library_list is not None
                and self._current_file in self._library_list)

    def walk_library_list(self, library: bool) -> None:
        """Have Next and Previous book walk the books the library
        showed, where <library> is True, or the open book's folder in
        natural order, as for a book opened from a file chooser.

        The book and its page stay.  The list is kept either way, so
        the walk can go back to it; a restart reopens the book among
        the books it was last walked among.
        """
        if not self.can_walk_library_list() \
                or library == self.walks_library_list():
            return
        assert self._library_list is not None
        assert self._current_file is not None
        if library:
            self._file_provider = file_provider.PreDefinedFileProvider(
                self._library_list)
            _keep_listed(self._library_list)
        else:
            self._file_provider = file_provider.get_file_provider(
                [self._current_file])
            _keep_listed(None)

    def nearest_in_folder(self, gone: str) -> str | None:
        """The file of the open book's kind that is nearest to <gone> in
        its folder's order, or None where there is none.

        Where the books are a list - the library's, or the files opened
        together - that still names <gone>, it is the nearest in the
        list's order: the next book there, or the one before where
        <gone> was the last.  The folder's order took the book next to
        it on disk, which may be any of the list's, or none of them.
        """
        mode = (file_provider.FileProvider.ARCHIVES
                if self.archive_type is not None
                else file_provider.FileProvider.IMAGES)
        provider = self._opened_provider
        listed = provider.list_files(mode)
        if isinstance(provider, file_provider.PreDefinedFileProvider) \
                and gone in listed:
            index = listed.index(gone)
            for path in listed[index + 1:] + listed[:index][::-1]:
                if path != gone and os.path.exists(path) \
                        and not archive_tools.is_later_volume(path):
                    return path
            return None
        files = [path for path in listed
                 if path != gone and not archive_tools.is_later_volume(path)]
        if not files:
            return None
        # A folder read with the folders in it is sorted folder by
        # folder: the nearest is one from the folder <gone> was in,
        # where that holds another.
        folder = os.path.dirname(gone)
        files = [path for path in files
                 if os.path.dirname(path) == folder] or files
        # Where <gone> would be listed: sorted in among the rest, by a
        # key that may read the file, which then counts as empty and
        # old.
        placed = files + [gone]
        file_provider.FileProvider.sort_files(placed)
        index = placed.index(gone)
        return files[min(index, len(files) - 1)]

    def page_date(self, page: int) -> float | None:
        """When the picture of <page> was last modified, in seconds since
        the epoch, or None where that cannot be told.

        In an archive it is the date the archive records for the
        picture, as an image viewer would show it, and the archive's
        own where the format keeps none (a PDF's pages, a MOBI's, or a
        handler that does not read them out); the unpacked file only
        tells when it was unpacked.  In a folder it is the picture's.
        """
        path = self._window.imagehandler.get_path_to_page(page)
        if self.archive_type is not None:
            # By the name the extractor listed the page under, which
            # is what it keeps the date by.
            member = self._name_table.get(path) if path is not None else None
            date = (self._extractor.member_date(member)
                    if member is not None else None)
            if date is not None:
                return date
            path = self.get_path_to_base()
        if path is None:
            return None
        try:
            return os.stat(path).st_mtime
        except OSError:
            return None

    def page_member(self, page: int) -> str | None:
        """The name within the open archive of the file of <page>, or
        None where no archive is open or the page has no file.

        What stays with a picture when the archive is sorted another
        way, which moves the page number.  Written with "/", as archives
        write it, whatever the system: it is kept in the preferences, the
        bookmarks and the library, which may be read on another system.
        """
        if self.archive_type is None or self._tmp_dir is None:
            return None
        path = self._window.imagehandler.get_path_to_page(page)
        if path is None:
            return None
        return self.member_of(path)

    def member_of(self, path: str) -> str:
        """The name within the open archive of the page whose file is
        unpacked at <path>: what it is called in the archive as it was
        last written, which need not be what the file is called."""
        written = self._member_names.get(path)
        if written is not None:
            return written
        try:
            name = os.path.relpath(path, self._tmp_dir or '')
        except ValueError:
            # Windows: a picture imported from another drive than the
            # temporary folder's has no path relative to it.  It is in
            # no archive yet, so its own path names it until a save
            # gives it a name there.
            name = path
        return name.replace(os.sep, '/')

    def stand_for(self, path: str, original: str) -> None:
        """Have the file at <path> stand for the member of the open
        archive the file at <original> holds: a changed copy of that
        page, which keeps its bookmarks, its marks and its place, and is
        as unpacked as that member is."""
        self._member_names[path] = self.member_of(original)
        listed = self._name_table.get(original)
        if listed is not None:
            self._name_table[path] = listed

    def members_written(self, names: "Mapping[str, str]") -> None:
        """The open archive was written again with each page under the
        name <names> gives the path of its file."""
        self._member_names = dict(names)

    def page_identity(self, page: int) -> "tuple[str, str] | None":
        """What names <page> for as long as its picture is where it is:
        the archive and the file's name within it, or the picture's own
        path and nothing.  None where the page has no file."""
        member = self.page_member(page)
        if member is not None and self._base_path is not None:
            return os.path.abspath(self._base_path), member
        if self.archive_type is not None:
            return None
        path = self._window.imagehandler.get_path_to_page(page)
        return (os.path.abspath(path), '') if path is not None else None

    def _extracted_path(self, member: str) -> str:
        """Where <member>, as page_member() names it, is extracted to."""
        return os.path.join(self._tmp_dir or '', os.path.normpath(member))

    def page_of_member(self, member: str) -> int | None:
        """The page of the open archive whose file is called <member>
        within it, or None where it has none."""
        if self.archive_type is None or self._tmp_dir is None:
            return None
        files = self._window.imagehandler.get_image_files()
        if self._member_names:
            # Written again since it was opened: the names are the ones
            # it was written under, not those of the unpacked files.
            for number, path in enumerate(files, start=1):
                if self.member_of(path) == member:
                    return number
            return None
        wanted = self._extracted_path(member)
        return files.index(wanted) + 1 if wanted in files else None

    def open_file(self, path: str | list[str], start_page: int = 0,
                  keep_fileprovider: bool = False,
                  start_member: str | None = None,
                  listed: Sequence[str] | None = None) -> bool:
        """Open the file pointed to by <path>.

        If <start_page> is 0 we show the first page, or the last read page
        if one was stored for this book. If it is positive we show that page,
        and if it is negative we show the last image.  <start_member>, the
        name of a file within an archive, is opened in preference to any
        of those where the archive still has it.

        <listed> is where the book was picked from, such as the books
        the library shows, in the order shown: Next and Previous archive
        walk those instead of the book's folder.

        Return True if the file is successfully loaded.  A book with
        changes that have not been written is asked about first, and
        the file is then opened once that question has been answered:
        the answer is not waited for, so the caller is told the file is
        being opened rather than that it failed to open.
        """
        def open_it() -> None:
            self._open_file(path, start_page, keep_fileprovider,
                            start_member, listed)

        # While the book is being written out its pages are read from
        # where they were extracted, and only before_closing() waits.
        if (self._window.file_actions.has_unsaved_changes()
                or save_progress.saving()):
            self._window.file_actions.before_closing(open_it)
            return True
        return self._open_file(path, start_page, keep_fileprovider,
                               start_member, listed)

    @contextlib.contextmanager
    def _replacing(self) -> Iterator[None]:
        """Mark the book that is open as being replaced by another for
        as long as the block runs.  Where nothing is open at the end,
        the next book having failed to open, the window is told once
        the block is over."""
        if self.file_opening:
            yield
            return
        self.file_opening = True
        try:
            yield
        finally:
            self.file_opening = False
            if not (self.file_loaded or self.file_loading) \
                    and self._window is not None:
                GLib.idle_add(self._window.update_shelf)
            waiting, self._after_opening = self._after_opening, []
            for step in waiting:
                GLib.idle_add(_run_once, step)

    def wait_for_opening(self, step: "Callable[[], object]") -> bool:
        """Put <step> off until the book being put in the place of
        another is open, and say whether it was put off; False, and
        nothing done, where no book is being replaced.

        For the commands that open the book beside this one.  Closing
        the book that goes runs what is waiting in the main loop, and
        the reader's next key press is among it: a Previous book pressed
        right after Next came in while no book was open, found none to
        go back from, went on to the previous folder and moved the walk
        under the book being opened, and the pages of two books came
        into one window.  Put off, it goes back from the book that
        opened, as the reader meant.
        """
        if not self.file_opening:
            return False
        self._after_opening.append(step)
        return True

    def _open_file(self, path: str | list[str], start_page: int = 0,
                   keep_fileprovider: bool = False,
                   start_member: str | None = None,
                   listed: Sequence[str] | None = None) -> bool:
        """Open <path>, the book that was open having been dealt with."""
        with self._replacing():
            return self._open_closed(path, start_page, keep_fileprovider,
                                     start_member, listed)

    def _open_closed(self, path: str | list[str], start_page: int,
                     keep_fileprovider: bool, start_member: str | None,
                     listed: Sequence[str] | None) -> bool:
        """The body of _open_file(), run while the book is replaced."""
        self._close()

        # A book is kept by its path, so by its one spelling of it.
        if isinstance(path, str):
            path = tools.disk_spelling(path)
        else:
            path = [tools.disk_spelling(page) for page in path]

        # A later volume of a RAR set is the rest of the set from the
        # middle of a page on; the book is read from its first volume.
        if isinstance(path, str):
            path = archive_tools.first_volume(path) or path

        if listed is not None and isinstance(path, str):
            _keep_listed(listed)
            self._library_list = [os.path.abspath(book) for book in listed]
        elif not keep_fileprovider:
            # Opened afresh, not walked to from a book picked in the
            # library.
            _keep_listed(None)
            self._library_list = None

        try:
            if listed is not None and isinstance(path, str):
                self._file_provider = file_provider.PreDefinedFileProvider(
                    listed)
                keep_fileprovider = True
            path = self._initialize_fileprovider(path, keep_fileprovider)
            path, start_member = self._book_in_folder(path, start_member)
        except ValueError as ex:
            self._tell(str(ex))
            return False

        error_message = self._check_access(path)
        if error_message:
            # Nothing is open now: _close() has told the window about the
            # book that went, and file_opened() would mark this failure
            # as a book loaded.
            self._tell(error_message)
            return False

        archive_type = archive_tools.archive_mime_type(path)
        if archive_type is None and os.path.isfile(path) \
                and archive_tools.is_archive_file(path) \
                and not image_tools.is_image_file(path):
            # Named as a book and not readable as one: a download cut
            # short.  Opened as a file that is no book, it showed the
            # pictures of its folder as though they were its pages.
            self._tell(_('Could not read %s') % os.path.basename(path))
            return False

        # The pictures of the folder are the book only where no archive
        # is opened; an archive's folder was listed for nothing.
        self.filelist = (self._opened_provider.list_files()
                         if archive_type is None else [])
        self.archive_type = archive_type
        self._directory_listmode = (file_provider.FileProvider.ARCHIVES
                                    if self.archive_type is not None
                                    else file_provider.FileProvider.IMAGES)
        self._start_page = start_page
        self._start_member = start_member
        self._current_file = os.path.abspath(path)
        self._stop_waiting = False

        # Actually open the file(s)/archive passed in path.
        if self.archive_type is not None:
            try:
                self._open_archive(self._current_file)
            except Exception as ex:
                self._tell(str(ex))
                # No archive is open, and nothing may take one for open:
                # _close() would wait on the condition it never got, and
                # raise, for this book and every one opened after it.
                self.archive_type = None
                self.file_opened()
                return False
            self.file_loading = True
            # The extractor is listing the archive on a thread of its own
            # and nothing is on screen until it answers, which on a large
            # archive is long enough to look like nothing happened.
            self._window.cursor_handler.set_busy(True)
        else:
            self._open_image_files()
            self._archive_opened(self.filelist)

        return True

    def _archive_opened(self, image_files: list[str]) -> None:
        """ Called once the archive has been opened and its contents listed.
        """

        self._window.cursor_handler.set_busy(False)
        self._window.imagehandler.set_image_files(image_files)
        self.file_opened()

        current_file = self._current_file or ''
        if not image_files:
            self._tell(_("No images in '%s'") % os.path.basename(current_file))

        else:
            if self.archive_type is None:
                # If no extraction is required, mark all files as available.
                self.file_available(self.filelist)
                # Set current page to current file.
                if self._current_file in self.filelist:
                    current_image_index = self.filelist.index(self._current_file)
                else:
                    current_image_index = 0
            else:
                # The pages kept from the last time the book was open
                # are there already, and no extraction will say so.
                kept = [path for path, name in self._name_table.items()
                        if self._extractor.is_ready(name)]
                if kept:
                    self.file_available(kept)
                last_image_index = self._get_index_for_page(self._start_page,
                                                            len(image_files),
                                                            current_file)
                start_member = self._start_member
                if start_member is None and self._start_page == 0:
                    # Where the book was left, found by its picture
                    # rather than its number where that was kept.
                    start_member = self.last_read_page.get_member(
                        current_file)
                if start_member is not None:
                    member = self._extracted_path(start_member)
                    if member in image_files:
                        last_image_index = image_files.index(member)
                # A page the caller asked for, or a standing "yes" to
                # the prompt below, opens the book where it was left.
                # That standing answer is the response the prompt was
                # last answered with, so it is compared against one
                # rather than asked whether it is there at all.
                remembered = prefs['stored dialog choices'].get(
                    message_dialog.RememberedDialog.RESUME_FROM_LAST_READ_PAGE)
                if self._start_page or remembered == Response.YES:
                    current_image_index = last_image_index
                else:
                    # The front of the book: either the prompt has still
                    # to be answered, or the standing answer is no.
                    current_image_index = 0
                if last_image_index != current_image_index:
                    # The prompt may yet turn to it, so it is unpacked
                    # right after the pages shown meanwhile.
                    self._window.imagehandler.set_resume_page(
                        last_image_index + 1)

            # A book opened at its end is arrived at backwards - from the
            # first page of the one after it - and is shown from the
            # bottom of its last page, as a page turned back to is.
            self._window.set_page(current_image_index + 1,
                                  at_bottom=self._start_page < 0)
            if (self._start_page < 0 and self._window.is_double_page
                    and current_image_index + 2 == len(image_files)):
                self._window.arrive_at_end(current_image_index + 1)

            if self.archive_type is None:
                self.write_fileinfo_file()
            else:
                self._extractor.extract()
                if self._extractor.get_files() == []:
                    # Every member was unpacked the last time the book
                    # was open: the archive is let go at once, as
                    # _extracted_file() lets it go after the last one.
                    self._extractor.close()
                if last_image_index == current_image_index:
                    self.write_fileinfo_file()
                else:
                    def resume(goto_last_read_page: bool) -> None:
                        """Finish opening once the prompt has been answered.

                        The file info records the current page, so it is
                        written when the answer has settled which that is."""
                        self._window.imagehandler.set_resume_page(None)
                        if goto_last_read_page:
                            self._window.set_page(last_image_index + 1)
                        else:
                            self.update_last_read_page()
                        self.write_fileinfo_file()

                    self._ask_goto_last_read_page(
                        current_file, last_image_index + 1, resume)

        self._window.uimanager.recent.add_path(self._book_opened(current_file))

    def _book_opened(self, current_file: str) -> str:
        """What the recent files call the book just opened at
        <current_file>: itself, or for a picture that was opened as a
        page of a folder read with the folders in it, that folder.

        Such a page is reopened by the folder and the picture's path
        below it (resume_point()), and what was opened is the picture;
        listed by the picture, the book came back from the recent files
        as the one folder the picture is in.
        """
        if self.archive_type is None and os.path.isfile(current_file):
            folder = self.resume_point()[0]
            if folder is not None and os.path.isdir(folder):
                return folder
        return current_file

    @callback.Callback
    def file_opened(self) -> None:
        """ Called when a new set of files has successfully been opened. """
        self.file_loaded = True

    @callback.Callback
    def file_closed(self) -> None:
        """ Called when the current file has been closed. """
        pass

    def close_file(self) -> None:
        """Close the currently opened file and its provider.

        A book whose pages have been changed without being written is
        offered to the reader to write first: closing is what throws
        those changes away, and the offer made at the change itself may
        have been turned down by a reader who meant to go on editing.

        A slideshow ends here: with no book its toggle cannot be reached,
        and it would start turning the pages of whichever book came next.
        It goes on when one book is opened over another, which does not
        come through here, since that is how it reaches the next book.
        """
        def close() -> None:
            self._window.slideshow.stop()
            self._close(close_provider=True)

        self._window.file_actions.before_closing(close)

    def _close(self, close_provider: bool = False) -> None:
        """Run tasks for "closing" the currently opened file(s)."""
        if self.file_loaded or self.file_loading:
            if close_provider:
                self._file_provider = None
                self._library_list = None
            self.update_last_read_page()
            # Another book can be opened with the prompt up, handed over
            # by a second MComix or reached by a slideshow, and its
            # answer would turn that book to this one's page.
            if self._resume_prompt is not None:
                self._resume_prompt.destroy()
                self._resume_prompt = None
            if self.archive_type is not None:
                # Wake whatever is parked in wait_on_file() before the
                # extractor stops.  The only notify_all() there is fires
                # when a file finishes extracting, and after this no
                # file will, so a waiter that is not woken here waits
                # for good - on a condition the next archive replaces.
                # The flag is set under the lock as well, or a waiter
                # that has just tested it and not yet parked would miss
                # the wake-up.  cleanup() below joins the caching
                # thread, which is one of the two that park there.
                with self._archive_condition:
                    self._stop_waiting = True
                    self._archive_condition.notify_all()
                self._extractor.close()
                self._put_away()
            self._window.imagehandler.cleanup()
            self.file_loaded = False
            self.file_loading = False
            self.archive_type = None
            self._current_file = None
            self._base_path = None
            self._stop_waiting = True
            self._comment_files = []
            self._other_files = []
            self._name_table.clear()
            self._member_names = {}
            # A listing that was still running will not reach
            # _archive_opened(), since _listed_contents() gives up on a
            # file_loading that has been cleared: the wait cursor has to go
            # from here or it would stay for the rest of the session.
            self._window.cursor_handler.set_busy(False)
            self.file_closed()
        # Catch up on UI events, so we don't leave idle callbacks.
        context = GLib.MainContext.default()
        while context.pending():
            context.iteration(False)
        tools.garbage_collect()
        if self._tmp_dir is not None:
            self.thread_delete(self._tmp_dir)
            self._tmp_dir = None
        if self._dropped_dir is not None:
            self.thread_delete(self._dropped_dir)
            self._dropped_dir = None

    def keep_copy(self, path: str, link: bool = False) -> str:
        """Copy the file at <path> to a temporary folder of the book's
        own, and return the copy's path; raises OSError.  With <link>,
        the copy is a hard link to the file where the disk allows one.

        For a page dropped into the archive editor from another MComix:
        the file is that one's, unpacked into a folder it deletes when
        its book closes, which may be before this book is written.  And
        for a page dragged out of it, linked: a program that moves the
        file it is given takes the link, not the page's file.  The
        copies go when this book closes, as its unpacked pages do, or
        with forget_copies().  Each gets a folder of its own, so that
        two pages of one name, from two books or two folders of one,
        are both kept.
        """
        copy = self.kept_path(os.path.basename(path))
        if link:
            try:
                os.link(path, copy)
                return copy
            except OSError:
                # Another disk, or a file system with no hard links.
                pass
        shutil.copyfile(path, copy)
        return copy

    def kept_path(self, name: str) -> str:
        """A path named <name> in a folder of its own among the copies
        keep_copy() makes, for a file to be written there; raises
        OSError."""
        if self._dropped_dir is None:
            self._dropped_dir = tempfile.mkdtemp(
                prefix='mcomix.', suffix=os.sep, dir=unpack_folder())
        return os.path.join(tempfile.mkdtemp(dir=self._dropped_dir), name)

    def forget_copies(self, copies: "Iterable[str]") -> None:
        """Delete copies keep_copy() made that nothing needs now."""
        if self._dropped_dir is None:
            return
        for copy in copies:
            folder = os.path.dirname(copy)
            if os.path.dirname(folder) == os.path.normpath(
                    self._dropped_dir):
                shutil.rmtree(folder, ignore_errors=True)

    def _initialize_fileprovider(self, path: str | list[str],
                                 keep_fileprovider: bool) -> str:
        """Set up what lists the files around <path>; return the one to open.

        A list of names is taken to be the whole of what should be
        available, and the first of them is the one to open.  A single
        name is the classic Comix way round: the file or directory named
        brings the rest of its directory with it, and the name itself is
        what opens.

        <keep_fileprovider> leaves a provider that is already there
        alone, which is how refreshing a file, paging on into the next
        archive and walking into the next directory keep the listing
        they have instead of starting a fresh one around the new file.

        Raises ValueError, carrying a message meant for the reader, for
        a single name that is neither a file nor a directory.
        """

        if isinstance(path, list) and not path:
            # This is a programming error and does not need translation.
            raise AssertionError("Tried to open an empty list of files.")

        elif isinstance(path, list) and path:
            # A list of files was passed - open only these files.
            if self._file_provider is None or not keep_fileprovider:
                self._file_provider = file_provider.get_file_provider(path)

            return path[0]
        else:
            # A single file was passed - use Comix' classic open mode
            # and open all files in its directory.
            assert isinstance(path, str)
            if self._file_provider is None or not keep_fileprovider:
                self._file_provider = file_provider.get_file_provider([path])

            return path

    def _book_in_folder(self, path: str, start_member: str | None
                        ) -> tuple[str, str | None]:
        """What opening <path> opens, and what is left of <start_member>.

        A folder opened at <start_member>, a picture's path below it
        written with "/", is that picture opened in the folder: how a
        page in a folder below the one opened is found again (see
        resume_point()).  Where the folder does not list the picture,
        the folders in it being no longer read with it, the picture is
        opened in its own folder.

        A folder with no pictures and some archives is its first
        archive, as walking into it would open it.  Anything else is
        itself.
        """
        if not os.path.isdir(path):
            # Which may be a name that is not there, and no provider.
            return path, start_member
        provider = self._opened_provider
        pictures = provider.list_files(file_provider.FileProvider.IMAGES)
        if start_member is not None:
            picture = os.path.normpath(
                os.path.join(path, *start_member.split('/')))
            if os.path.isfile(picture):
                if picture not in pictures:
                    self._file_provider = file_provider.OrderedFileProvider(
                        picture)
                return picture, None
        if not pictures:
            for archive in provider.list_files(
                    file_provider.FileProvider.ARCHIVES):
                if not archive_tools.is_later_volume(archive):
                    return archive, None
        return path, start_member

    def resume_point(self) -> tuple[str | None, str | None]:
        """What reopens the book at the page on screen: a path to open
        and the start_member to open it at.

        An archive and the name of the page's file within it, or a
        picture and nothing.  A picture in a folder below the one that
        was opened, read as part of it, is that folder and the picture's
        path below it written with "/": opened by itself, the picture
        would bring only its own folder with it.
        """
        path = self._window.imagehandler.get_real_path()
        member = self.page_member(self._window.imagehandler.get_current_page())
        if (path is None or self.archive_type is not None or not isinstance(
                self._file_provider, file_provider.OrderedFileProvider)):
            return path, member
        folder = self._file_provider.get_directory()
        below = tools.names_below(folder, path)
        if below is None or len(below) < 2:
            return path, member
        return folder, '/'.join(below)

    def _check_access(self, path: str) -> str | None:
        """Return why <path> cannot be opened, or None if it can.

        The answer is shown to the reader, so it is translated.
        """
        if not os.path.exists(path):
            return _('Could not open %s: No such file.') % path

        elif not os.access(path, os.R_OK):
            return _('Could not open %s: Permission denied.') % path

        else:
            return None

    def _open_archive(self, path: str) -> None:
        """Point the extractor at the archive <path>, and return at once.

        Nothing has been listed and nothing extracted by the time this
        is done.  The extractor reads the archive on a thread of its own
        and calls _listed_contents() when it knows what is in there,
        which is where the opening carries on.  What is kept here is the
        temporary directory the archive will be unpacked into, and the
        condition the extractor signals on as files appear.

        An archive that cannot be opened - an unsupported format, most
        often - raises, and the condition is put back to None so that a
        later question about a file cannot find a half-open archive.
        """

        self._base_path = path
        self._archive_stamp = self._stamp(path)
        self._written_stamp = None
        self._pages_as_unpacked = True
        kept = self._kept.pop(self._archive_stamp, None) \
            if self._archive_stamp is not None else None
        # The pages of the file that was here before it was written
        # again are of no book any more.
        for stamp in [stamp for stamp in self._kept if stamp[0] == path]:
            self.thread_delete(self._kept.pop(stamp).directory)
        if kept is None:
            self._tmp_dir = tempfile.mkdtemp(prefix='mcomix.', suffix=os.sep,
                                             dir=unpack_folder())
            unpacked: set[str] = set()
        else:
            # The book was open a moment ago and its archive is as it
            # was: what was unpacked then is not unpacked again.  Only
            # what is still there, a temporary folder being one that
            # other programs tidy.
            self._tmp_dir = kept.directory
            unpacked = {
                member for member in kept.members if os.path.isfile(
                    os.path.join(kept.directory, os.path.normpath(member)))}
        try:
            self._condition = self._extractor.setup(self._base_path,
                                                    self._tmp_dir,
                                                    self.archive_type,
                                                    unpacked)
        except Exception:
            self._condition = None
            raise

    @staticmethod
    def _stamp(path: str) -> "tuple[str, int, int] | None":
        """What tells the archive at <path> from the same file once it
        has been written again, or None where the file cannot be asked."""
        try:
            status = os.stat(path)
        except OSError:
            return None
        return os.path.abspath(path), status.st_mtime_ns, status.st_size

    def archive_written(self) -> None:
        """Say that MComix has just written the open archive itself."""
        # Its pages are called something else in it now, and the stamp
        # need not tell: a save may keep the file's date.
        self._pages_as_unpacked = False
        if self._archive_stamp is not None:
            before = self._written_stamp or self._archive_stamp
            self._written_stamp = self._stamp(self._archive_stamp[0])
            if self._written_stamp is not None:
                # Kept in its place in the folder's order, sorted by
                # date or size: see file_provider.written_over().
                file_provider.written_over(self._written_stamp[0],
                                           before[1:], self._written_stamp[1:])

    def archive_changed_outside(self) -> bool:
        """Whether the open archive is no longer the file MComix opened
        or last wrote: another program has written it in the meantime.
        An archive that is gone has not changed: writing it back loses
        nothing."""
        expected = self._written_stamp or self._archive_stamp
        if expected is None:
            return False
        now = self._stamp(expected[0])
        return now is not None and now != expected

    def unpacked_pages_changed(self) -> None:
        """Say that the unpacked pages may no longer be what the archive
        holds - an outside program has been run on them - so that they
        are not kept for the next time the book is opened."""
        self._pages_as_unpacked = False

    def _put_away(self) -> None:
        """Keep the unpacked pages of the archive that is closing, for
        the next time it is opened in this session.

        Going back to the book before, or on again to the one just
        left, unpacked the whole archive a second time, into a new
        directory, while the first was being deleted (upstream feature
        request 129).  The pages are kept where the archive is the file
        it was when it was opened and nothing has touched them: no page
        was taken out, moved or renamed, and no outside program run.
        Otherwise the directory is left for _close() to delete.
        """
        directory, stamp = self._tmp_dir, self._archive_stamp
        self._archive_stamp = self._written_stamp = None
        if not self._keeping or directory is None or stamp is None \
                or self._condition is None or not self._pages_as_unpacked \
                or not self._window.file_actions.pages_untouched() \
                or stamp != self._stamp(stamp[0]):
            return
        members = self._extractor.unpacked()
        if not members:
            return
        self._tmp_dir = None
        self._kept[stamp] = _Unpacked(directory, members,
                                      tools.directory_size(directory))
        self._trim_kept()

    def _trim_kept(self) -> None:
        """Delete the oldest of the kept pages while there are more
        books of them than KEPT_BOOKS, or while they take more than
        half of what would be free without them.

        A temporary folder is often memory, and a book of a thousand
        pages a gigabyte of it: what is kept for a reader who may come
        back is not to be what the next book has no room for.
        """
        while self._kept:
            kept = sum(book.size for book in self._kept.values())
            newest = next(reversed(self._kept.values()))
            try:
                free = shutil.disk_usage(newest.directory).free
            except OSError:
                free = kept
            if len(self._kept) <= KEPT_BOOKS and kept <= (free + kept) // 2:
                break
            _stamp, oldest = self._kept.popitem(last=False)
            self.thread_delete(oldest.directory)

    def discard_kept_pages(self) -> None:
        """Delete the unpacked pages of every closed book, and keep none
        from now on: the window is closing."""
        self._keeping = False
        while self._kept:
            _stamp, book = self._kept.popitem()
            self.thread_delete(book.directory)

    def _listed_contents(self, archive: archive_extractor.Extractor,
                         files: list[str]) -> None:

        if not self.file_loading:
            return
        self.file_loading = False

        archive_images = [image for image in files
                          if image_tools.is_image_file(image)
                          and not archive_tools.is_finder_file(image)]

        self._sort_archive_images(archive_images)
        # An archive is being listed, so it was extracted somewhere.
        tmp_dir = self._tmp_dir or ''
        image_files = [os.path.join(tmp_dir, f)
                       for f in archive_images]

        comment_files = [name for name in files
                         if self._comment_re.search(name)
                         and not archive_tools.is_finder_file(name)]
        tools.alphanumeric_sort(comment_files)
        self._comment_files = [os.path.join(tmp_dir, f)
                               for f in comment_files]

        # Whatever is left is carried rather than read: a ComicInfo.xml
        # the comment extensions do not cover, an OPF, a JSON sidecar.
        # MComix has nothing to do with any of it, but the archive
        # editor writes a new archive out of what it was given, so
        # anything not named here is dropped the moment a book is saved.
        # The files Finder leaves behind are not part of the book, and
        # are left out here as they are left out of the pages.
        accounted = set(archive_images) | set(comment_files)
        other_files = [name for name in files
                       if name not in accounted
                       and not name.endswith('/')
                       and not archive_tools.is_finder_file(name)]
        self._other_files = [os.path.join(tmp_dir, f) for f in other_files]

        self._name_table = dict(list(zip(image_files, archive_images)))
        self._name_table.update(list(zip(self._comment_files, comment_files)))
        self._name_table.update(list(zip(self._other_files, other_files)))

        self._extractor.set_files(archive_images + comment_files + other_files)

        self._archive_opened(image_files)

    def _listing_failed(self, archive: archive_extractor.Extractor,
                        path: str) -> None:
        """Tell the reader the archive <path> could not be read.

        Nothing is opened: as for a name that is not there, the book
        before it has gone and nothing claims to be open.  The archive
        is closed as one still being listed is, which lets go of the
        extractor's threads and the wait cursor; the folder's other
        books stay a page turn away.
        """
        if not self.file_loading or path != self._base_path:
            return
        self._close()
        self._tell(_('Could not read %s') % os.path.basename(path))

    def _unpacking_failed(self, archive: archive_extractor.Extractor,
                          path: str, folder: str) -> None:
        """Tell the reader why the pages of <path> show as missing: the
        folder they are unpacked into, <folder>, is full.

        Each page refused is only logged, and drawn as a missing page,
        which says nothing of why.  The folder named is the one the
        reader chose under "Unpack books in", or the system's temporary
        folder, rather than the folder of this book's own inside it.
        """
        if path != self._base_path:
            return
        self._tell(_('There is no room left to unpack the pages in %s.')
                   % os.path.dirname(os.path.normpath(folder)))

    def _tell(self, message: str) -> None:
        """Tell the reader <message>, why a book did not open or what
        went wrong with it: in the status bar, which keeps it, and over
        the page, since the status bar may be hidden."""
        self._window.statusbar.set_message(message)
        self._window.osd.show(message)

    def _sort_archive_images(self, filelist: list[str]) -> None:
        """Sort <filelist> in place, by the archive sort preferences.

        One of the choices is not to sort at all, which leaves the order
        the archive itself gave; a descending sort order still reverses
        that.
        """

        if prefs['sort archive by'] == constants.SORT_NAME:
            tools.alphanumeric_sort(filelist)
        elif prefs['sort archive by'] == constants.SORT_NAME_LITERAL:
            filelist.sort()
        elif prefs['sort archive by'] == constants.SORT_NAME_GLIB:
            # Names the collation cannot tell apart are put in natural
            # order, rather than left in the order the archive lists them.
            filelist.sort(key=lambda filename: (
                GLib.utf8_collate_key_for_filename(os.path.basename(filename), -1),
                tools.natural_key(filename)))
        else:
            # No sorting
            pass

        if prefs['sort archive order'] == constants.SORT_DESCENDING:
            filelist.reverse()

    def _get_index_for_page(self, start_page: int, num_of_pages: int,
                            path: str) -> int:
        """The index, not the page number, to open the archive <path> at.

        A negative <start_page> means the end of the book, which in
        double page mode is the second page from the end so that the
        last pair is what shows.  Zero means wherever the book was left
        off, or its first page when nothing was recorded for it.
        Anything else is that page.

        The answer is clamped to the <num_of_pages> pages there are,
        because <start_page> is whatever the caller had - a bookmark,
        the page a "quit and save" ended on, a preference - and none of
        those need still fit this book.
        """
        if start_page < 0 and self._window.is_double_page:
            current_image_index = num_of_pages - 2
        elif start_page < 0:
            current_image_index = num_of_pages - 1
        elif start_page == 0:
            current_image_index = (self.last_read_page.get_page(path) or 1) - 1
        else:
            current_image_index = start_page - 1

        return min(max(0, current_image_index), num_of_pages - 1)

    def _ask_goto_last_read_page(self, path: str, last_read_page: int,
                                 on_answer: Callable[[bool], None]) -> None:
        """ If the user read an archive previously, ask whether to continue
        from where they stopped, or from page 1.

        Calls <on_answer> with True to resume.  The answer arrives later,
        so anything that depends on which page is current has to wait for
        it rather than follow this call. """

        read_date = self.last_read_page.get_date(path)
        if read_date is None:
            # The record went between the page and the date being read,
            # which is what another window closing the same book does,
            # so there is nothing left to resume to.  The answer still
            # comes from the main loop, as it does from the dialog.
            def no_record() -> bool:
                on_answer(False)
                return GLib.SOURCE_REMOVE

            GLib.idle_add(no_record)
            return

        dialog = message_dialog.MessageDialog(
            self._window, modal=True, buttons=Gtk.ButtonsType.YES_NO)
        dialog.set_default_response(Response.YES)
        dialog.set_should_remember_choice(
            message_dialog.RememberedDialog.RESUME_FROM_LAST_READ_PAGE)
        dialog.set_text(
            (_('Continue reading from page %d?') % last_read_page),
            _('You stopped reading here on %(date)s, %(time)s. '
              'If you choose "Yes", reading will resume on page %(page)d. Otherwise, '
              'the first page will be loaded.') % {'date': read_date.date().strftime("%x"),
                                                   'time': read_date.time().strftime("%X"), 'page': last_read_page})
        self._resume_prompt = dialog

        def answered(response: int) -> None:
            # A prompt taken down by _close() is about a book that went.
            if self._resume_prompt is dialog:
                self._resume_prompt = None
                on_answer(response == Response.YES)

        dialog.run_async(answered)

    def _open_image_files(self) -> None:
        """Note the directory the loose image files sit in.

        The counterpart of _open_archive() for a book that is a
        directory of images, which needs no opening: they are already
        there, and what the rest of the handler wants is the base path.
        Which of them to show is worked out by _archive_opened(), the
        same way for both kinds of book.
        """

        self._base_path = self._opened_provider.get_directory()

    def get_file_number(self) -> tuple[int, int]:
        """The open archive's place among its folder's books, and how
        many there are.  The later volumes of a RAR set are not books,
        as the archive keys take them, unless one is what is open: its
        first volume is gone.  (0, 0) for loose images."""
        if self.archive_type is None:
            # No file numbers for images.
            return 0, 0
        file_list = [path for path in self._opened_provider.list_files(
                         file_provider.FileProvider.ARCHIVES)
                     if path == self._current_file
                     or not archive_tools.is_later_volume(path)]
        if self._current_file in file_list:
            current_index = file_list.index(self._current_file)
        else:
            current_index = 0
        return current_index + 1, len(file_list)

    def get_number_of_comments(self) -> int:
        """Return the number of comments in the current archive."""
        return len(self._comment_files)

    def get_comment_text(self, num: int) -> str | None:
        """Return the text in comment <num> or None if comment <num> is not
        readable.

        The file was read as text, which decodes it in whatever encoding
        the machine's locale names - so a comment written in another one
        raised UnicodeDecodeError and the dialog said it could not read
        the file at all.  Nothing says what encoding a text file inside
        an archive is in, so the bytes are read and i18n.to_unicode()
        works it out, as it does for the names of the files beside it.
        """
        self._wait_on_comment(num)
        try:
            with open(self._comment_files[num - 1], 'rb') as fd:
                data = fd.read()
        except Exception:
            return None
        return i18n.to_unicode(data)

    def get_comment_name(self, num: int) -> str:
        """Return the filename of comment <num>."""
        return self._comment_files[num - 1]

    def wait_for_files(self, paths: "Iterable[str]") -> None:
        """Block until every one of <paths> is out of the archive.

        What writing the open archive back over itself needs: a page
        that has not been extracted yet cannot be written into the new
        archive, and once the old one has been replaced the name it
        would have been read under is not in it any more.
        """
        for path in paths:
            self.wait_on_file(path)

    def release_archive(self) -> None:
        """Unpack what is left of the open archive, and close its file.

        Windows neither moves nor replaces a file that is open, and the
        extractor holds the archive open until every member is out
        (_extracted_file() lets go of it then), so moving the book or
        writing it back over itself soon after opening it failed there with
        "The process cannot access the file because it is being used by
        another process".  Whatever moves the archive or writes over it
        calls this first.  Every member is waited for before the file is
        closed, since nothing more comes out of it until the book is
        opened again.
        """
        if self.archive_type is None:
            return
        self.wait_for_files(list(self._name_table))
        self._extractor.close()

    def get_other_files(self) -> dict[str, str]:
        """The archive members that are neither pages nor comments.

        Keyed by the path each was extracted to, valued by the name it
        had in the archive - which is the name it has to go back under,
        directory and all, for the archive to still hold what it held.
        Each is waited for, since a file that is not out yet cannot be
        written into a new archive.
        """
        carried = {}
        for path in self._other_files:
            self.wait_on_file(path)
            if os.path.isfile(path):
                carried[path] = self._name_table[path]
        return carried

    def get_member_names(self) -> dict[str, str]:
        """Every archive member that is not a page - the comments and
        the files carried along with them - keyed by the path it is
        extracted to and valued by its name in the archive.

        Nothing is waited for.  This is for a caller on the main thread
        that only needs to know what is there: whether a member is out
        yet is for file_is_available() to say, and ask_for_files() moves
        it to the front of the queue.  The comments are in it because
        the default comment extensions take in .xml, which is where a
        ComicInfo.xml usually ends up.
        """
        return {path: self._name_table[path]
                for path in self._comment_files + self._other_files}

    def update_comment_extensions(self) -> None:
        """Update the regular expression used to filter out comments in
        archives by their filename.

        The extensions are what a reader typed into the preferences,
        not a pattern: joined into one as they stood, "c++" matched
        "cc", "a.b" matched "axb", and a lone bracket raised re.error
        here - in the handler's constructor, so MComix would not start
        at all until the preferences file was edited by hand.
        """
        self._comment_re = re.compile(
            r'\.' + tools.fixed_strings_regex(prefs['comment extensions'])
            + r'\s*$', re.I)

    def get_path_to_base(self) -> str | None:
        """Return the full path to the current base (path to archive or
        image directory.)
        """
        if self.archive_type is not None:
            return self._base_path
        # Otherwise it is the directory the current image sits in, and
        # there is no current image until a page has been chosen.
        path = self._window.imagehandler.get_path_to_page()
        return os.path.dirname(path) if path is not None else None

    def book_identity(self) -> str | None:
        """What names the open book as a whole for as long as it is
        where it is: the archive's path, or the folder of pictures that
        was opened.  None with no book open."""
        if not self.file_loaded or not self._base_path:
            return None
        return os.path.abspath(self._base_path)

    def get_book_folder(self) -> str | None:
        """The folder that was opened, for a book of loose pictures: the
        one they are in, or one above it that is read with the folders
        in it.  None for an archive and with no book open."""
        return self._base_path if self.archive_type is None else None

    def get_base_filename(self) -> str:
        """Return the filename of the current base (archive filename or
        directory name), or the empty string where there is no base yet.
        """
        base = self.get_path_to_base()
        return '' if base is None else os.path.basename(base)

    def get_pretty_current_filename(self) -> str:
        """Return a string with the name of the currently viewed file that is
        suitable for printing.
        """

        return self._window.imagehandler.get_pretty_current_filename()

    def open_next_archive(self, *args: object) -> bool:
        """Open the archive that comes directly after the currently loaded
        archive in that archive's directory listing, sorted alphabetically.
        Returns True if a new archive was opened, False otherwise.

        The later volumes of a RAR set are passed over: the set is read
        from its first volume, and one of the others opened by itself
        is what is left of the set from there on.

        With "Shuffle books" on, the archive is one picked at random
        instead (see _open_shuffled_archive()).
        """
        if prefs['shuffle books']:
            return self._open_shuffled_archive(+1)
        return self._open_archive_beside(+1)

    def open_previous_archive(self, *args: object) -> bool:
        """Open the archive that comes directly before the currently loaded
        archive in that archive's directory listing, sorted alphabetically.
        Returns True if a new archive was opened, False otherwise.

        With "Shuffle books" on, the archive the shuffle opened before
        this one, or one picked at random (see _open_shuffled_archive()).
        """
        if prefs['shuffle books']:
            return self._open_shuffled_archive(-1)
        return self._open_archive_beside(-1)

    def _open_archive_beside(self, step: int) -> bool:
        """Open the archive after (<step> +1) or before (-1) the open one
        in its folder's listing, and say whether there was one.  A file
        named as an archive that does not read as one is passed over,
        as are the later volumes of RAR sets."""
        if self.archive_type is None:
            return False
        files = self._opened_provider.list_files(
            file_provider.FileProvider.ARCHIVES)
        absolute_path = os.path.abspath(self._base_path or '')
        if absolute_path not in files:
            return False
        current_index = files.index(absolute_path)
        beside = (files[current_index + 1:] if step > 0
                  else files[:current_index][::-1])
        for path in beside:
            if archive_tools.archive_mime_type(path) is not None \
                    and not archive_tools.is_later_volume(path):
                # open_file() closes this book itself, once it has
                # asked about changes that have not been written.
                start_page = 0 if step > 0 else \
                    prefs['open first file in prev archive'] - 1
                self.open_file(path, start_page, keep_fileprovider=True)
                return True
        return False

    def next_archive(self, *args: object) -> bool:
        """The Next archive command: open_next_archive(), and past the
        folder's last archive, with "auto open next directory" on, the
        first book of the next folder that has one, as a page turn past
        the book's end opens it.

        Only the command goes on: deleting the last archive opens the one
        before it in its folder, and a page turn walks on by itself.
        """
        if self.wait_for_opening(self.next_archive):
            return True
        if self.open_next_archive():
            return True
        return self._at_end_of_archives(-1) and self.open_next_directory()

    def previous_archive(self, *args: object) -> bool:
        """The Previous archive command, next_archive() the other way."""
        if self.wait_for_opening(self.previous_archive):
            return True
        if self.open_previous_archive():
            return True
        return self._at_end_of_archives(0) and self.open_previous_directory()

    def _at_end_of_archives(self, end: int) -> bool:
        """Whether the open book is the archive at the end <end> (0 or -1)
        of its folder's archives, the later volumes of RAR sets left out,
        and the walk past it is wanted."""
        if self.archive_type is None or not prefs['auto open next directory']:
            return False
        files = [path for path in self._opened_provider.list_files(
                     file_provider.FileProvider.ARCHIVES)
                 if not archive_tools.is_later_volume(path)]
        return bool(files) and \
            files[end] == os.path.abspath(self._base_path or '')

    def open_random_archive(self, *args: object) -> bool:
        """Open an archive picked at random from the open archive's folder,
        never the open one, and say whether one was.  The later volumes
        of RAR sets are left out, as the archive keys leave them out."""
        if self.wait_for_opening(self.open_random_archive):
            return True
        if self.archive_type is None:
            return False
        current = os.path.abspath(self._base_path or '')
        files = [path for path in self._opened_provider.list_files(
                     file_provider.FileProvider.ARCHIVES)
                 if path != current
                 and not archive_tools.is_later_volume(path)]
        if not files:
            return False
        self.open_file(random.choice(files), keep_fileprovider=True)
        return True

    def _open_shuffled_archive(self, step: int) -> bool:
        """Next book (<step> +1) or Previous book (-1) with "Shuffle
        books" on, and say whether a book was opened.

        Next opens an archive of the folder this round has not opened
        yet, picked at random, and Previous goes back through the ones
        it opened, as a music player's shuffle does.  Next after
        Previous goes forward along them again before it picks anew,
        and Previous before the first of them picks one too.  Once
        every archive has had its turn a new round starts, so the walk
        never ends and never leaves the folder: only one with no other
        archive answers False, and the caller then goes on as it would
        past the folder's last archive.

        The round belongs to the open book: one opened another way that
        the round has not opened starts a new round from it.  A book
        the folder no longer lists is dropped from it.
        """
        if self.archive_type is None:
            return False
        current = os.path.abspath(self._base_path or '')
        files = [path for path in self._opened_provider.list_files(
                     file_provider.FileProvider.ARCHIVES)
                 if not archive_tools.is_later_volume(path)]
        listed = set(files)
        trail = [path for path in self._shuffle_trail
                 if path in listed or path == current]
        if current not in trail:
            trail = [current]
        target = trail.index(current) + step
        path: str | None
        if 0 <= target < len(trail):
            path = trail[target]
        else:
            path = _pick_at_random(files, set(trail))
            if path is None:
                trail = [current]
                path = _pick_at_random(files, {current})
            if path is None:
                self._shuffle_trail = trail
                return False
            if step > 0:
                trail.append(path)
            else:
                trail.insert(0, path)
        self._shuffle_trail = trail
        start_page = 0 if step > 0 else \
            prefs['open first file in prev archive'] - 1
        self.open_file(path, start_page, keep_fileprovider=True)
        return True

    def open_next_directory(self, *args: object) -> bool:
        """Open the first book in the next directory on the shelf that
        holds one (see file_provider.OrderedFileProvider).  Returns True
        if one was opened, or if it is being opened once the book has
        been dealt with.

        The walk moves the file provider on before anything is opened, so
        a book with changes that have not been written is asked about
        first, and the walk waits for the answer.
        """
        if self.wait_for_opening(self.open_next_directory):
            return True

        if self._file_provider is None:
            return False
        return self._once_dealt_with(lambda: self._open_directory_beside(+1))

    def _once_dealt_with(self, step: "Callable[[], bool]") -> bool:
        """Run <step> once the open book has been dealt with, and return
        what it answers, or True where it is waiting for an answer."""
        answer: list[bool] = []
        self._window.file_actions.before_closing(lambda: answer.append(step()))
        return answer[0] if answer else True

    def _open_directory_beside(self, step: int) -> bool:
        """open_next_directory() (<step> +1) or open_previous_directory()
        (-1), the book having been dealt with."""
        if self._file_provider is None:
            return False

        listmode = self._directory_listmode
        files: list[str] = []

        def has_books() -> bool:
            files[:] = self._books_in_directory(listmode)
            return bool(files)

        # Directories with no book in them are passed over; at the end
        # of the shelf the provider is left where it was.
        move = (self._file_provider.next_directory if step > 0
                else self._file_provider.previous_directory)
        if not move(has_books):
            return False

        with self._replacing():
            self._close()
            if step > 0:
                path, start_page = files[0], 0
            else:
                path = files[prefs['open first file in prev directory'] - 1]
                start_page = (prefs['open first file in prev archive']
                              or prefs['open first file in prev directory']) - 1
            self.open_file(path, start_page, keep_fileprovider=True)
        # Whatever opened - a book of the other kind - the walk goes on
        # looking for the kind it set out over.
        self._directory_listmode = listmode
        return True

    def _books_in_directory(self, listmode: int) -> list[str]:
        """What a walk into the directory now listed opens one of.

        The files of the kind <listmode> names, the kind the walk set out
        over, or the other kind where the directory holds none of those:
        a walk from an archive into a directory of loose images opens the
        images, and one from loose images into a directory of archives
        opened the directory as a book with no pages.  Empty where the
        directory holds neither.
        """
        assert self._file_provider is not None
        other = (file_provider.FileProvider.IMAGES
                 if listmode == file_provider.FileProvider.ARCHIVES
                 else file_provider.FileProvider.ARCHIVES)
        for mode in (listmode, other):
            # The later volumes of a RAR set are read through its first,
            # and are not books to open by themselves.
            files = [path for path in self._file_provider.list_files(mode)
                     if not archive_tools.is_later_volume(path)]
            if files:
                return files
        return []

    def open_previous_directory(self, *args: object) -> bool:
        """Open a book in the previous directory on the shelf that holds
        one, the last unless the preferences say the first.  Returns as
        open_next_directory() does."""
        if self.wait_for_opening(self.open_previous_directory):
            return True

        if self._file_provider is None:
            return False
        return self._once_dealt_with(lambda: self._open_directory_beside(-1))

    def file_is_available(self, filepath: str | None) -> bool:
        """ Returns True if the file specified by "filepath" is available
        for reading, i.e. extracted to harddisk. """

        if filepath is None:
            # Asked about no file at all, which is never available.  This
            # was tested for after the archive branch below, which looked
            # the name up in a table keyed by path and raised a KeyError.
            return False

        elif self.archive_type is not None:
            with self._archive_condition:
                return self._extractor.is_ready(self._name_table[filepath])

        elif os.path.isfile(filepath):
            return True

        else:
            return False

    @callback.Callback
    def file_available(self, filepaths: list[str]) -> None:
        """Announce that the files named in <filepaths> can now be read.

        A callback, so what it does is whatever has subscribed to it:
        the image handler, which is waiting to draw those pages, and the
        comments dialog.  Loose image files are all announced in one go
        when the book opens, since none of them has to be extracted
        first.
        """
        pass

    def _extracted_file(self, extractor: archive_extractor.Extractor,
                        name: str) -> None:
        """ Called when the extractor finishes extracting the file at
        <name>. This name is relative to the temporary directory
        the files were extracted to. """
        if not self.file_loaded:
            return
        filepath = os.path.join(extractor.get_directory(), name)
        self.file_available([filepath])
        if self._extractor.get_files() == []:
            # Every member is out, and nothing more is read from the
            # archive until the book is opened again, so its file is let
            # go: Windows deletes, moves and renames no file that is
            # open, and the reader expects to do all three in Explorer
            # to a book they are only reading.  Closing again is a no-op.
            self._extractor.close()

    def _wait_on_comment(self, num: int) -> None:
        """Block the running (main) thread until the file corresponding to
        comment <num> has been fully extracted.
        """
        path = self._comment_files[num - 1]
        self.wait_on_file(path)

    def wait_on_file(self, path: str | None) -> None:
        """Block until the file <path> has been extracted, and return.

        Returns at once for a loose image, and for an archive member the
        extractor has already written out.  Otherwise it waits on the
        condition the extractor signals, so it blocks whichever thread
        called it: the main one when a page is turned to a file that is
        not out yet, and the image handler's caching thread when it
        reads ahead.  _stop_waiting, which closing the file sets, is the
        other way out of the wait.
        """
        if self.archive_type is None or path is None:
            return
        name = self._name_table.get(path)
        if name is None:
            # No member of the archive: a picture imported into the book,
            # which is where it was imported from and has nothing to
            # wait for.
            return

        try:
            condition = self._archive_condition
            with condition:
                while not self._extractor.is_ready(name) and not self._stop_waiting:
                    condition.wait()
        except Exception as ex:
            log.error('Waiting on extraction of "%s" failed: %s', path, ex)
            return

    def ask_for_files(self, files: Sequence[str]) -> None:
        """Ask for <files> to be given priority for extraction.

        They go to the front in the order given, and whatever else is
        still to be unpacked follows in the order it was in.  The image
        handler names every page not unpacked yet on each page turn, so
        this is one pass over the list rather than a move per name.
        """
        if self.archive_type is None:
            return

        with self._archive_condition:
            extractor_files = self._extractor.get_files()
            if extractor_files is None:
                # The archive has not been listed yet, so there is no
                # order of extraction to move anything to the front of.
                return
            pending = set(extractor_files)
            first = list(dict.fromkeys(
                name for name in (self._name_table[path] for path in files)
                if name in pending))
            moved = set(first)
            self._extractor.set_files(
                first + [name for name in extractor_files if name not in moved])

    def thread_delete(self, path: str) -> None:
        """Start a threaded removal of the directory tree rooted at <path>.
        This is to avoid long blockings when removing large temporary dirs.
        """
        del_thread = threading.Thread(target=tools.remove_tree, args=(path,))
        del_thread.name += '-delete'
        del_thread.daemon = False
        del_thread.start()

    def write_fileinfo_file(self) -> None:
        """Write current open file information."""

        if self.file_loaded:
            path, member = self.resume_point()
            page = self._window.imagehandler.get_current_page()
            current_file_info = [path, page - 1]

            with tools.atomic_write(constants.FILEINFO_PICKLE_PATH, binary=True) as config:
                pickle.dump(current_file_info, config, pickle.HIGHEST_PROTOCOL)
                # The file of the page within an archive, in a record of
                # its own after the pair, which an older MComix stops
                # short of: it finds the page however the archive is
                # sorted by the time the file is read.
                pickle.dump(member, config, pickle.HIGHEST_PROTOCOL)

    def read_fileinfo_file(self) -> "tuple[str, int, str | None] | None":
        """The file and page index a "quit and save" left off at, and
        the name within an archive of the page's file where it was kept.

        What the pickle holds is whatever was written to it, so the pair
        is checked rather than trusted: a file of the wrong shape says
        nothing about where to reopen.
        """

        fileinfo = None
        member = None

        if os.path.isfile(constants.FILEINFO_PICKLE_PATH):
            try:
                with open(constants.FILEINFO_PICKLE_PATH, 'rb') as config:
                    fileinfo = pickle.load(config)
                    try:
                        member = pickle.load(config)
                    except EOFError:
                        # Written by an older MComix.
                        member = None
            except Exception as ex:
                log.error(_('! Corrupt file "%s", deleting it; the last file '
                            'read will not be reopened.'),
                          constants.FILEINFO_PICKLE_PATH)
                log.info('Error was: %s', ex)
                os.remove(constants.FILEINFO_PICKLE_PATH)

        if not (isinstance(fileinfo, (list, tuple)) and len(fileinfo) == 2
                and isinstance(fileinfo[0], str)
                and isinstance(fileinfo[1], int)):
            return None
        return (fileinfo[0], fileinfo[1],
                member if isinstance(member, str) else None)

    def update_last_read_page(self) -> None:
        """ Stores the currently viewed page. """
        if self.archive_type is None or not self.file_loaded:
            return
        if self._resume_prompt is not None:
            # The front of the book is on show while the prompt waits,
            # which says nothing about where it is being read.  Storing
            # it would throw away the page being offered, should MComix
            # be killed before the prompt is answered.
            return

        archive_path = self.get_path_to_base()
        if archive_path is None:
            return
        page = self._window.imagehandler.get_current_page()
        if page == 0:
            # No page at all: the archive had no pictures in it, or
            # could not be opened, and either still counts as loaded.
            # Storing it would file a book nobody read under "Recent".
            return
        # Do not store first page (first page is default
        # behaviour and would waste space unnecessarily)
        try:
            if page == 1:
                self.last_read_page.clear_page(archive_path)
            else:
                self.last_read_page.set_page(archive_path, page,
                                             self.page_member(page))
        except ValueError:
            # The book no longer exists in the library and has been deleted
            pass


# vim: expandtab:sw=4:ts=4

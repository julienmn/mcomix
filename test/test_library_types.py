import contextlib
import datetime
import unittest
from unittest import mock
import tempfile
import shutil
import os

from . import NORMAL_ZIP, copy_rar_set, get_testfile_path, posix_byte_names
from .test_library_backend import OpenLibraryTest

from mcomix import archive_tools
from mcomix import bookmark_backend
from mcomix import constants
from mcomix.library import backend
from mcomix.library import backend_types


class CollectionTest(OpenLibraryTest):

    def setUp(self):
        super().setUp()
        # Initialize database
        self.library.add_collection("Test")
        self.library.add_collection("Subtest")
        test_col = self.library.get_collection_by_name("Test")
        sub_col = self.library.get_collection_by_name("Subtest")
        self.library.add_collection_to_collection(sub_col.id, test_col.id)
        # There is also a collection Recent that is added by default!

        # Add first two archives to no collection, remaining two
        # to subcollections.
        directory = get_testfile_path('archives')
        zip_archive = str(os.path.join(directory, '01-ZIP-Normal.zip'))
        tar_archive = str(os.path.join(directory, '02-TAR-Normal.tar'))
        rar_archive = str(os.path.join(directory, '03-RAR-Normal.rar'))
        sz_archive = str(os.path.join(directory, '04-7Z-Normal.7z'))

        self.library.add_book(zip_archive, None)
        self.library.add_book(tar_archive, None)
        self.library.add_book(rar_archive, test_col.id)
        self.library.add_book(sz_archive, sub_col.id)

    def _read(self, name, page):
        """Leave the book named <name> on <page>."""
        for book in backend_types.DefaultCollection.get_books():
            if book.name == name:
                book.set_last_read_page(page)
                return book
        raise AssertionError('no book %s' % name)

    def test_books_by_how_far_they_were_read(self):
        """All four test archives hold four pages.  One is left on its
        second, one on its last, two were never opened: each state
        names its own books, in "All books" and in a collection, and
        the three states together name every book once."""
        states = backend_types.ReadState
        self._read('01-ZIP-Normal.zip', 4)
        self._read('02-TAR-Normal.tar', 2)
        self._read('03-RAR-Normal.rar', 2)
        default = backend_types.DefaultCollection
        test_col = self.library.get_collection_by_name('Test')

        def names(collection, state, typed=None):
            return sorted(book.name
                          for book in collection.get_books(typed, state))

        self.assertEqual(names(default, states.FINISHED),
                         ['01-ZIP-Normal.zip'])
        self.assertEqual(names(default, states.STARTED),
                         ['02-TAR-Normal.tar', '03-RAR-Normal.rar'])
        self.assertEqual(names(default, states.UNREAD), ['04-7Z-Normal.7z'])
        self.assertEqual(len(names(default, states.ANY)), 4)
        # Test holds the RAR, and the 7z in the collection under it.
        self.assertEqual(names(test_col, states.FINISHED), [])
        self.assertEqual(names(test_col, states.STARTED),
                         ['03-RAR-Normal.rar'])
        self.assertEqual(names(test_col, states.UNREAD), ['04-7Z-Normal.7z'])
        # Together with the search.
        self.assertEqual(names(default, states.STARTED, 'tar'),
                         ['02-TAR-Normal.tar'])
        self.assertEqual(names(default, states.STARTED, 'zip'), [])
        self.assertEqual(names(test_col, states.UNREAD, 'rar'), [])

    def test_a_book_whose_pages_were_never_counted_is_not_finished(self):
        book = self._read('01-ZIP-Normal.zip', 4)
        self.library.execute('update book set pages = 0 where id = ?',
                             (book.id,))
        states = backend_types.ReadState
        default = backend_types.DefaultCollection
        self.assertEqual(default.get_books(None, states.FINISHED), [])
        self.assertEqual(
            [found.name for found in default.get_books(None, states.STARTED)],
            ['01-ZIP-Normal.zip'])

    def test_get_books_default(self):
        default_col = backend_types.DefaultCollection

        # All books
        books = default_col.get_books()
        self.assertEqual(len(books), 4)
        # Only RAR
        books = default_col.get_books('rar')
        self.assertEqual(len(books), 1)
        # No matches
        books = default_col.get_books('NOMATCH')
        self.assertEqual(len(books), 0)

    def test_get_books_normal_collection(self):
        test_col = self.library.get_collection_by_name("Test")

        # Two books should be stored (including subcollections)
        self.assertEqual(len(test_col.get_books()), 2)
        # Only RAR
        self.assertEqual(len(test_col.get_books('rar')), 1)
        # ZIP shouldn't be included
        self.assertEqual(len(test_col.get_books('zip')), 0)

    def test_a_book_in_a_collection_and_its_subcollection_is_listed_once(self):
        """The books were collected one collection at a time and the
        lists added together, so a book filed in both a collection and
        one under it came back twice - and the library drew two covers
        for it."""
        test_col = self.library.get_collection_by_name("Test")
        sub_col = self.library.get_collection_by_name("Subtest")
        rar = self.library.get_book_by_path(
            os.path.join(get_testfile_path('archives'), '03-RAR-Normal.rar'))
        self.library.add_book_to_collection(rar.id, sub_col.id)

        books = test_col.get_books()

        self.assertEqual(len(books), 2)
        self.assertEqual(len(set(book.id for book in books)), 2)

    def test_a_filter_still_only_reaches_this_collection(self):
        """The collection used to be named in the join and the filter in
        the WHERE clause; with both in the WHERE clause an unparenthesised
        OR would hand back every book in the library whose path matched."""
        test_col = self.library.get_collection_by_name("Test")
        self.assertEqual([book.name for book in test_col.get_books('rar')],
                         ['03-RAR-Normal.rar'])
        self.assertEqual(test_col.get_books('zip'), [])

    def _books_named(self, *names):
        """Add a copy of the fixture archive under each of <names>."""
        directory = tempfile.mkdtemp('mcomix-test')
        self.addCleanup(shutil.rmtree, directory)
        source = NORMAL_ZIP
        for name in names:
            shutil.copy(source, os.path.join(directory, name))
            self.library.add_book(os.path.join(directory, name), None)

    def test_a_filter_is_read_as_text_and_not_as_a_pattern(self):
        """A per-cent sign is LIKE's "anything at all" and an underscore
        its "any character", so a filter holding either answered with
        books that do not hold it - and with every book in the library
        for a filter of "%" alone."""
        self._books_named('50% off.zip', '50x off.zip',
                          'Vol_01.zip', 'VolX01.zip')
        default = backend_types.DefaultCollection

        self.assertEqual([book.name for book in default.get_books('50%')],
                         ['50% off.zip'])
        self.assertEqual([book.name for book in default.get_books('vol_')],
                         ['Vol_01.zip'])
        self.assertEqual(default.get_books('%.zip%'), [])

    def test_a_filter_finds_a_capital_of_any_script(self):
        """SQLite's LIKE, which chose the books before, folds the case
        of A to Z only: a filter typed in lower case found no name
        written with any other capital."""
        self._books_named('\xc9crit Un.zip', '\u0412\u043e\u0439\u043d\u0430.zip',
                          'Plain.zip')
        default = backend_types.DefaultCollection

        for typed, found in (('\xe9crit', '\xc9crit Un.zip'),
                             ('\xc9CRIT', '\xc9crit Un.zip'),
                             ('\u0432\u043e\u0439\u043d\u0430',
                              '\u0412\u043e\u0439\u043d\u0430.zip'),
                             ('PLAIN', 'Plain.zip')):
            with self.subTest(typed):
                self.assertEqual(
                    [book.name for book in default.get_books(typed)], [found])

    def test_a_collection_filter_finds_such_a_capital_too(self):
        self._books_named('\xc9crit Un.zip', 'Plain.zip')
        test_col = self.library.get_collection_by_name("Test")
        for book in backend_types.DefaultCollection.get_books():
            if book.name.endswith('Un.zip'):
                self.library.add_book_to_collection(book.id, test_col.id)

        self.assertEqual(
            [book.name for book in test_col.get_books('\xe9crit')],
            ['\xc9crit Un.zip'])

    def test_a_filter_is_matched_word_by_word(self):
        """Read as one piece of text, "batman 0001" did not find "Batman
        - 0001", and no title was found without its punctuation."""
        # The folder is matched too, and its name is made up afresh
        # each time: of four characters where a word of two, "01", was
        # in it once in some hundred runs and found every book.
        self._books_named('Batman - 0001.zip', 'Batman - 0002.zip',
                          'Pepper and Carrot 0001.zip')
        default = backend_types.DefaultCollection

        for typed, found in (('batman 0001', ['Batman - 0001.zip']),
                             ('0001  BATMAN', ['Batman - 0001.zip']),
                             ('pepper carrot', ['Pepper and Carrot 0001.zip']),
                             ('batman -', ['Batman - 0001.zip',
                                           'Batman - 0002.zip']),
                             ('batman carrot', [])):
            with self.subTest(typed):
                self.assertEqual(
                    sorted(book.name for book in default.get_books(typed)),
                    found)

    def test_a_word_may_be_in_the_folder_and_another_in_the_name(self):
        self.assertTrue(backend_types.matches(
            'batman 01', '01.cbz', '/books/Batman/01.cbz'))
        self.assertFalse(backend_types.matches(
            'batman 02', '01.cbz', '/books/Batman/01.cbz'))

    def test_an_accent_matches_however_it_is_stored(self):
        """A name out of a macOS archive holds a letter and its accent
        as two characters; a keyboard types one."""
        self.assertTrue(backend_types.matches(
            '\xe9crit', 'E\u0301crit Un.zip', '/books/E\u0301crit Un.zip'))
        self.assertTrue(backend_types.matches(
            'e\u0301crit', '\xc9crit Un.zip', '/books/\xc9crit Un.zip'))
        self.assertFalse(backend_types.matches(
            'ecrit', '\xc9crit Un.zip', '/books/\xc9crit Un.zip'))

    def test_a_collection_filter_is_read_as_text_too(self):
        """The collection's own query filters by the same test."""
        self._books_named('50% off.zip', '50x off.zip')
        test_col = self.library.get_collection_by_name("Test")
        for book in backend_types.DefaultCollection.get_books():
            if book.name.startswith('50'):
                self.library.add_book_to_collection(book.id, test_col.id)

        self.assertEqual([book.name for book in test_col.get_books('50%')],
                         ['50% off.zip'])

    def test_get_book_with_attribs(self):
        books = backend_types.DefaultCollection.get_books('zip')

        self.assertEqual(len(books), 1)

        zipbook = books[0]
        self.assertEqual(zipbook.id, 1)
        self.assertEqual(zipbook.pages, 4)

    def test_add_subcollection_normal_collection(self):
        test_col = self.library.get_collection_by_name("Test")

        self.library.add_collection("New test")
        new_col = self.library.get_collection_by_name("New test")
        self.library.add_collection_to_collection(new_col.id, test_col.id)
        new_col = self.library.get_collection_by_name("New test")

        self.assertIsNone(test_col.supercollection, None)
        self.assertEqual(new_col.supercollection, test_col.id)

    def test_get_collections_default(self):
        col = backend_types.DefaultCollection
        root_collections = col.get_collections()

        self.assertEqual(len(root_collections), 2)
        self.assertEqual(root_collections[1].name, "Test")

    def test_get_collections_normal_collection(self):
        col = self.library.get_collection_by_name("Test")
        root_collections = col.get_collections()

        self.assertEqual(len(root_collections), 1)
        self.assertEqual(root_collections[0].name, "Subtest")

    def test_equal(self):
        test_col1 = self.library.get_collection_by_name("Test")
        test_col2 = self.library.get_collection_by_name("Test")
        other = 123

        self.assertEqual(test_col1, test_col2)
        self.assertNotEqual(test_col1, other)

    def test_get_all_collections(self):
        all_cols = backend_types.DefaultCollection.get_all_collections()
        self.assertEqual(len(all_cols), 3)

        col = self.library.get_collection_by_name("Test")
        subcol = self.library.get_collection_by_name("Subtest")
        self.library.add_collection("New test")
        new_col = self.library.get_collection_by_name("New test")
        self.library.add_collection_to_collection(new_col.id, subcol.id)

        self.assertEqual(len(backend_types.DefaultCollection.get_all_collections()), 4)
        self.assertEqual(len(col.get_all_collections()), 2)

    def test_get_default_collection(self):
        collection = self.library.get_collection_by_id(None)
        self.assertEqual(collection, backend_types.DefaultCollection)


class BookmarksCollectionTest(OpenLibraryTest):

    """The books a bookmark is in."""

    def setUp(self):
        super().setUp()
        self.books = []
        for name in ('One', 'Two'):
            path = os.path.join(self.tmp_dir, name + '.cbz')
            shutil.copy(NORMAL_ZIP, path)
            self.library.add_book(path)
            self.books.append(path)

    def _mark(self, path, page=2):
        bookmark_backend.BookmarksStore.add_bookmark_by_values(
            'x', path, page, 4, None, datetime.datetime(2026, 1, 1))

    def _shown(self, *args):
        collection = self.library.get_collection_by_id(
            constants.COLLECTION_BOOKMARKS)
        return [book.path for book in collection.get_books(*args)]

    def test_a_book_is_in_it_once_while_it_has_a_bookmark(self):
        self.assertEqual([], self._shown())
        self._mark(self.books[1])
        self._mark(self.books[1], 3)
        # Neither in the library, nor a name it could store.
        self._mark(os.path.join(self.tmp_dir, 'elsewhere.cbz'))
        self._mark('/odd\udcff.cbz')
        self.assertEqual([self.books[1]], self._shown())
        bookmark_backend.BookmarksStore.clear_bookmarks()
        self.assertEqual([], self._shown())

    def test_the_filter_and_the_reading_state_narrow_it(self):
        for path in self.books:
            self._mark(path)
        self.assertEqual([self.books[0]], self._shown('one'))
        self.assertEqual([], self._shown(None, backend_types.ReadState.FINISHED))
        self.assertEqual(self.books, self._shown(None, backend_types.ReadState.UNREAD))

    def test_it_is_named_and_cleaned_up_without_a_row(self):
        self.assertEqual('Bookmarks', self.library.get_collection_name(
            constants.COLLECTION_BOOKMARKS))
        for path in self.books:
            self._mark(path)
        os.remove(self.books[0])
        self.assertEqual((1, 0), self.library.clean_collection(
            constants.COLLECTION_BOOKMARKS))
        self.assertEqual([self.books[1]], self._shown())


class BackendObjectTest(unittest.TestCase):

    """Which backend a row read out of the library talks through."""

    @staticmethod
    def _book():
        return backend_types._Book(1, 'name', '/path', 3, 0, 0, '')

    def test_a_row_asks_for_the_one_backend_by_default(self):
        given = object()
        with mock.patch.object(backend, 'LibraryBackend', return_value=given):
            self.assertIs(given, self._book().get_backend())

    def test_a_row_that_was_given_a_backend_talks_through_that_one(self):
        """The library's migration hands each book the backend that is
        still opening: it runs from _LibraryBackend.__init__(), so
        asking LibraryBackend() for one would start building a second
        and never stop."""
        book = self._book()
        given = object()
        book.set_backend(given)
        with mock.patch.object(backend, 'LibraryBackend',
                               side_effect=AssertionError(
                                   'LibraryBackend() was asked for one')):
            self.assertIs(given, book.get_backend())

    def test_giving_one_row_a_backend_leaves_the_others_asking(self):
        book = self._book()
        book.set_backend(object())
        other = object()
        with mock.patch.object(backend, 'LibraryBackend', return_value=other):
            self.assertIs(other, self._book().get_backend())


class WatchListEntryTest(unittest.TestCase):

    def test_invalid_dir(self):
        tmpdir = tempfile.mkdtemp(prefix='library_types.')
        entry = backend_types._WatchListEntry(os.path.join(tmpdir, "invalid-directory"), False, None)
        self.assertFalse(entry.is_valid())
        self.assertIsInstance(entry.get_new_files([]), list)
        self.assertEqual(len(entry.get_new_files([])), 0)
        shutil.rmtree(tmpdir)

    def test_valid_dir(self):
        tmpdir = os.path.abspath(tempfile.mkdtemp(prefix='library_types.'))
        directory = get_testfile_path('archives')
        available = ['01-ZIP-Normal.zip', '02-TAR-Normal.tar']
        others = ['03-RAR-Normal.rar', '04-7Z-Normal.7z']
        for entry_list in (available, others):
            for n, entry in enumerate(entry_list):
                src = os.path.join(directory, entry)
                dst = os.path.join(tmpdir, entry)
                shutil.copy(src, dst)
                entry_list[n] = dst

        entry = backend_types._WatchListEntry(tmpdir, True, None)
        new_files = entry.get_new_files(available)
        new_files.sort()

        self.assertIsInstance(new_files, list)
        self.assertEqual(new_files, others)

        shutil.rmtree(tmpdir)


    def test_the_later_volumes_of_a_rar_set_are_nothing_new(self):
        tmpdir = os.path.abspath(tempfile.mkdtemp(prefix='library_types.'))
        try:
            first = copy_rar_set(tmpdir, 'Multivolume')[0]
            for recursive in (False, True):
                with self.subTest(recursive=recursive):
                    entry = backend_types._WatchListEntry(
                        tmpdir, recursive, None)
                    self.assertEqual([first], entry.get_new_files([]))
        finally:
            shutil.rmtree(tmpdir)

    def test_an_archive_being_written_again_is_nothing_new(self):
        """MComix writes a book again under a name of its own beside it,
        which ends as the book's does; a scan meanwhile found it and
        then said it could not add it."""
        tmpdir = os.path.abspath(tempfile.mkdtemp(prefix='library_types.'))
        self.addCleanup(shutil.rmtree, tmpdir)
        book = os.path.join(tmpdir, 'book.cbz')
        shutil.copy(NORMAL_ZIP, book)
        shutil.copy(NORMAL_ZIP, os.path.join(
            tmpdir, archive_tools.WORKING_PREFIX + 'x1y2.book.cbz'))
        for recursive in (False, True):
            with self.subTest(recursive=recursive):
                entry = backend_types._WatchListEntry(tmpdir, recursive, None)
                self.assertEqual([book], entry.get_new_files([]))

    def test_a_book_in_a_trash_is_nothing_new(self):
        """The trash of a mount lies at its top, below a watched folder
        that is the whole drive: a book thrown away came back at the
        next scan."""
        tmpdir = os.path.abspath(tempfile.mkdtemp(prefix='library_types.'))
        self.addCleanup(shutil.rmtree, tmpdir)
        for folder in ('.Trash/1000/files', '.Trash-1000/files',
                       '$RECYCLE.BIN/S-1-5', 'data/Trash/files', 'Trash'):
            os.makedirs(os.path.join(tmpdir, folder))
            shutil.copy(NORMAL_ZIP, os.path.join(tmpdir, folder, 'book.cbz'))
        entry = backend_types._WatchListEntry(tmpdir, True, None)
        with mock.patch.object(backend_types.tools.GLib, 'get_user_data_dir',
                               return_value=os.path.join(tmpdir, 'data')):
            self.assertEqual([os.path.join(tmpdir, 'Trash', 'book.cbz')],
                             entry.get_new_files([]))

    def test_new_files_come_in_the_order_they_are_numbered(self):
        """They are added to the library in this order, and "All books"
        shows the books in the order they were added: a set's order put
        volume 10 before volume 2, or anywhere at all."""
        tmpdir = os.path.abspath(tempfile.mkdtemp(prefix='library_types.'))
        try:
            names = ['Vol %d.cbz' % n for n in range(1, 13)]
            for name in names:
                open(os.path.join(tmpdir, name), 'wb').close()
            entry = backend_types._WatchListEntry(tmpdir, False, None)
            self.assertEqual([os.path.join(tmpdir, name) for name in names],
                             entry.get_new_files([]))
            recursive = backend_types._WatchListEntry(tmpdir, True, None)
            self.assertEqual([os.path.join(tmpdir, name) for name in names],
                             recursive.get_new_files([]))
        finally:
            shutil.rmtree(tmpdir)

    @posix_byte_names
    def test_a_file_the_library_cannot_hold_is_not_new(self):
        """A name that is not UTF-8 cannot be stored (b54fa3ed), so it
        was found new at every scan, and the library said each time that
        it had added a book it had not."""
        tmpdir = os.path.abspath(tempfile.mkdtemp(prefix='library_types.'))
        try:
            plain = os.path.join(tmpdir, 'plain.cbz')
            open(plain, 'wb').close()
            open(os.path.join(os.fsencode(tmpdir),
                              'B\xfccher.cbz'.encode('latin-1')), 'wb').close()
            for recursive in (False, True):
                entry = backend_types._WatchListEntry(tmpdir, recursive, None)
                with self.subTest(recursive=recursive):
                    self.assertEqual([plain], entry.get_new_files([]))
        finally:
            shutil.rmtree(tmpdir)


class WatchListTest(OpenLibraryTest):

    """Looking a watched directory up by the path the caller happens to
    have.

    add_directory() stores normpath(abspath(path)), so a lookup that
    only normalises matches nothing for a path that is relative - the
    watch list dialog's own entries are absolute, but nothing in the
    signature says a caller's has to be.
    """

    def setUp(self):
        super().setUp()
        # realpath so that chdir() below lands on the name that was
        # stored: getcwd() reports a directory with its symlinks
        # resolved, and abspath() does not resolve any.
        self.tmpdir = os.path.realpath(tempfile.mkdtemp(prefix='library_types.'))
        self.watched = os.path.join(self.tmpdir, 'comics')
        os.makedirs(self.watched)
        self.library.watchlist.add_directory(self.watched)

    def tearDown(self):
        super().tearDown()
        shutil.rmtree(self.tmpdir)

    def test_an_absolute_path_finds_the_entry(self):
        entry = self.library.watchlist.get_watchlist_entry(self.watched)
        self.assertEqual(self.watched, entry.directory)

    def test_a_relative_path_finds_the_entry(self):
        with contextlib.chdir(self.tmpdir):
            entry = self.library.watchlist.get_watchlist_entry('comics')
        self.assertEqual(self.watched, entry.directory)

    @posix_byte_names
    def test_a_directory_the_library_cannot_hold_is_not_watched(self):
        """Its path would be a watch list row, which is UTF-8 text:
        adding it raised UnicodeEncodeError out of the watch list
        dialog."""
        latin = os.fsdecode(os.path.join(os.fsencode(self.tmpdir),
                                         'B\xfccher'.encode('latin-1')))
        os.makedirs(latin)
        self.library.watchlist.add_directory(latin)
        self.assertEqual([self.watched],
                         [entry.directory for entry
                          in self.library.watchlist.get_watchlist()])

    def _scanned(self):
        """The paths one scan of the watched directories reports new."""
        found = []
        self.library.watchlist.new_files_found += \
            lambda paths, entry: found.extend(paths)
        self.library.watchlist._scan_for_new_files_thread()
        return found

    def _held_book_and(self, name, make):
        """A book of the watched directory the library holds, and
        another path to its file, <name> beside it, made by <make>."""
        book = os.path.join(self.watched, 'Book.cbz')
        shutil.copy(NORMAL_ZIP, book)
        self.assertTrue(self.library.add_book(book))
        make(book, os.path.join(self.watched, name))

    @unittest.skipIf(os.name == 'nt', 'a symbolic link needs a privilege')
    def test_a_link_to_a_book_held_is_not_new_at_every_scan(self):
        """The library keeps a linked book under the path it was given
        first, so the link's path was never a known one: "Scan now"
        found it new every time."""
        self._held_book_and('Link.cbz', os.symlink)
        self.assertEqual([], self._scanned())

    def test_another_name_of_a_book_held_is_not_new_at_every_scan(self):
        self._held_book_and('Other name.cbz', os.link)
        self.assertEqual([], self._scanned())

    def test_a_directory_that_cannot_be_listed_leaves_the_others_scanned(self):
        """os.listdir() raised PermissionError out of the first one, and
        the scan ended there: the directories after it never had their
        new books found."""
        other = os.path.join(self.tmpdir, 'more')
        os.makedirs(other)
        open(os.path.join(other, 'new.cbz'), 'wb').close()
        self.library.watchlist.add_directory(other)
        first = self.library.watchlist.get_watchlist()[0].directory
        real = backend_types._WatchListEntry.get_new_files

        def refused(entry, filelist, stop=None):
            if entry.directory == first:
                raise PermissionError(13, 'Permission denied', first)
            return real(entry, filelist, stop)

        found = []
        finished = []
        self.library.watchlist.new_files_found += \
            lambda paths, entry: found.append(entry.directory)
        self.library.watchlist.scan_finished += lambda: finished.append(True)
        with mock.patch.object(backend_types._WatchListEntry,
                               'get_new_files', refused), \
                self.assertLogs('mcomix', 'ERROR') as logs:
            self.library.watchlist._scan_for_new_files_thread()
        self.assertEqual([path for path in (self.watched, other)
                          if path != first], found)
        self.assertEqual([True], finished)
        self.assertEqual(1, len(logs.output))
        self.assertIn('Permission denied', logs.output[0])

    def test_a_book_read_once_is_new_only_where_the_scan_files_it(self):
        """A book read once is in "Recent" alone, and the scan counts it
        as new, to file it in the collection its directory is watched
        for.  A directory watched into no collection filed it nowhere,
        so it stayed in "Recent" alone and was found and added again at
        every scan."""
        read = os.path.join(self.watched, 'read.cbz')
        shutil.copy(NORMAL_ZIP, read)
        self.library.add_book(read, constants.COLLECTION_RECENT)
        entry = self.library.watchlist.get_watchlist_entry(self.watched)
        self.library.add_collection('Filed')
        filed = self.library.get_collection_by_name('Filed')
        found = []
        self.library.watchlist.new_files_found += \
            lambda paths, entry: found.append(list(paths))
        for collection, new in ((backend_types.DefaultCollection, []),
                                (filed, [read])):
            with self.subTest(collection=collection.name):
                entry.set_collection(collection)
                found.clear()
                self.library.watchlist._scan_for_new_files_thread()
                self.assertEqual([new], found)

    def test_a_directory_that_is_not_watched_is_an_error(self):
        with self.assertRaises(ValueError):
            self.library.watchlist.get_watchlist_entry(self.tmpdir)


class CollectionBooksPlanTest(OpenLibraryTest):

    """The books of a collection are found without sorting them twice.

    Collecting them with a join and a DISTINCT costs a temporary B-tree
    for the DISTINCT and another for the ordering, whatever the size of
    the library; the membership test needs neither.  Asserted as the
    query plan rather than as a duration, which is not reproducible.

    Whether the planner also scans book depends on how many collections
    are named at once and is not reproducible at a size the suite can
    afford: at 40,000 books across six collections the join scans it and
    the subquery does not, and with one collection neither does at any
    size.  The temporary B-trees are the part that holds everywhere.
    """

    #: Enough rows that sqlite's planner has something to choose
    #: between; on a four-row table every plan costs the same.
    BOOKS = 2000

    def setUp(self):
        super().setUp()
        connection = self.library._con
        connection.execute('begin')
        connection.execute(
            "insert into collection (id, name) values (500, 'Plans')")
        for index in range(1, self.BOOKS + 1):
            connection.execute(
                '''insert into book (id, name, path, pages, format, size)
                values (?, ?, ?, 1, 1, 1)''',
                (index, 'b%d.cbz' % index, '/does/not/exist/%d.cbz' % index))
        for index in range(1, 6):
            connection.execute(
                'insert into contain (collection, book) values (500, ?)',
                (index,))
        connection.execute('commit')
        connection.execute('analyze')

    def _plan_of_get_books(self, filter_string=None,
                           read_state=backend_types.ReadState.ANY,
                           collection=None):
        """The plan of the statement get_books() actually runs."""
        if collection is None:
            collection = self.library.get_collection_by_id(500)
        statements = []
        original = self.library.fetchall

        def watched(sql, *args):
            statements.append((sql, args[0] if args else ()))
            return original(sql, *args)

        self.library.fetchall = watched
        try:
            collection.get_books(filter_string, read_state)
        finally:
            self.library.fetchall = original
        sql, parameters = statements[-1]
        return ' '.join(str(row) for row in self.library._con.execute(
            'explain query plan ' + sql, parameters).fetchall())

    def test_a_collection_is_read_without_a_temporary_b_tree(self):
        plan = self._plan_of_get_books()
        self.assertNotIn('TEMP B-TREE', plan,
                         'get_books() sorts the books itself: %s' % plan)
        self.assertIn('SEARCH book', plan,
                      'get_books() no longer searches by id: %s' % plan)

    def test_a_filtered_collection_is_read_the_same_way(self):
        # The filter is a LIKE with a leading wildcard, which no index
        # serves - but it applies to the books the collection holds,
        # not to the library.
        plan = self._plan_of_get_books('999')
        self.assertNotIn('TEMP B-TREE', plan,
                         'a filtered get_books() sorts them itself: %s' % plan)

    def test_a_reading_state_looks_each_book_up_by_its_key(self):
        """The reading state is read from recent, which grows with the
        books read: one search by its key for each book, in a
        collection and in "All books", and never a walk over it."""
        for state in (backend_types.ReadState.UNREAD,
                      backend_types.ReadState.STARTED,
                      backend_types.ReadState.FINISHED):
            for collection in (None, backend_types.DefaultCollection):
                with self.subTest(state=state, collection=collection):
                    plan = self._plan_of_get_books(None, state, collection)
                    self.assertNotIn('SCAN recent', plan)
                    # SQLite 3.54 writes "SEARCH recent EXISTS USING".
                    self.assertRegex(
                        plan,
                        'SEARCH recent [A-Z -]*USING INTEGER PRIMARY KEY')
                    self.assertNotIn('TEMP B-TREE', plan)


class CollectionHashTest(unittest.TestCase):

    """A collection is hashable, and hashes as the id it equals.

    _Collection defines __eq__, which removes the inherited __hash__
    unless the class puts one back.
    """

    def test_a_collection_can_go_in_a_set(self):
        collection = backend_types._Collection(3, 'Shelf')
        self.assertIn(collection, {collection})

    def test_two_collections_with_one_id_are_one_key(self):
        self.assertEqual(1, len({backend_types._Collection(3, 'Shelf'),
                                 backend_types._Collection(3, 'Shelf')}))

    def test_a_collection_hashes_as_its_id(self):
        # __eq__ answers True for the bare id as well, so a dictionary
        # keyed by either finds the other.
        collection = backend_types._Collection(3, 'Shelf')
        self.assertEqual({collection: 'x'}[3], 'x')

    def test_the_default_collection_is_hashable(self):
        self.assertEqual(hash(None),
                         hash(backend_types.DefaultCollection))

# vim: expandtab:sw=4:ts=4

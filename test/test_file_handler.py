""" Walking from one directory to the next, and back again. """

import argparse
import errno
import io
import os
import pickle
import shutil
import sys
import threading
import unittest
import time
import types
import zipfile
from unittest import mock

from gi.repository import Gtk
from PIL import Image

from . import (MComixTest, MainWindowLaterTest, MainWindowOpenTest, NORMAL_ZIP,
               close_a_main_window, copy_rar_set, get_testfile_path,
               prompts_over, pump, remove_when_let_go, skip_unless_rar_reads,
               wait_for)

from mcomix import archive_extractor
from mcomix import constants
from mcomix import file_handler
from mcomix import file_provider
from mcomix import main
from mcomix import tools
from mcomix import run
from mcomix.dialog import Response
from mcomix.preferences import prefs

from .test_main_window import _descriptors_on


class DirectoryWalkTest(MainWindowLaterTest):

    """ The next/previous directory commands, over directories that hold
    an archive, images, or nothing worth opening. """

    def setUp(self):
        super().setUp()
        self.root = os.path.join(self.tmp_dir, 'books')
        for name in ('a', 'b', 'c'):
            os.makedirs(os.path.join(self.root, name))
        self.open_main_window()
        self.handler = self.window.filehandler
        pump()

    def _put_archive(self, directory):
        """ Copies the test archive into <directory>, and returns its path. """
        path = os.path.join(self.root, directory, '01-ZIP-Normal.zip')
        shutil.copy(NORMAL_ZIP, path)
        return path

    def _put_image(self, directory):
        """ Copies a test image into <directory>, and returns its path. """
        path = os.path.join(self.root, directory, '01-JPG-Indexed.jpg')
        shutil.copy(get_testfile_path('images', '01-JPG-Indexed.jpg'), path)
        return path

    def _open(self, path):
        self.handler.open_file(path)
        self.assertTrue(wait_for(lambda: self.handler.file_loaded and
                                 self.window.imagehandler.get_number_of_pages() > 0),
                        "'%s' never finished opening" % path)

    def _opened_file(self):
        """ The file the handler currently has open. """
        pump()
        wait_for(lambda: not self.handler.file_loading, seconds=3)
        return self.handler._current_file

    def test_an_archive_opened_lists_no_pictures_beside_it(self):
        """The pictures of the folder are the book only where no archive
        is opened; the archive's were listed and sorted for nothing."""
        archive = self._put_archive('a')
        self._put_image('a')
        listed = []
        real = file_provider.OrderedFileProvider.list_files

        def list_files(provider, mode=file_provider.FileProvider.IMAGES):
            listed.append(mode)
            return real(provider, mode)

        with mock.patch.object(file_provider.OrderedFileProvider,
                               'list_files', list_files):
            self._open(archive)
        self.assertTrue(listed)
        self.assertNotIn(file_provider.FileProvider.IMAGES, listed)

    def test_an_image_opened_still_has_its_folder_s_pictures(self):
        image = self._put_image('a')
        shutil.copy(image, os.path.join(self.root, 'a', '02.jpg'))
        self._open(image)
        self.assertEqual(2, self.window.imagehandler.get_number_of_pages())

    def test_with_no_book_ahead_the_walk_stays_where_it_is(self):
        """A directory with nothing to open used to be opened, as a book
        with no pages; now it is passed over, and past the last one
        holding a book nothing moves."""
        archive = self._put_archive('a')
        self._open(archive)
        self.assertFalse(self.handler.open_next_directory())
        self.assertEqual(archive, self._opened_file())
        self.assertTrue(self.handler.file_loaded)

    def test_walking_on_past_an_empty_directory_finds_the_next_archive(self):
        archive = self._put_archive('a')
        last = self._put_archive('c')
        self._open(archive)
        self.assertTrue(self.handler.open_next_directory())
        self.assertEqual(last, self._opened_file())

    def test_walking_on_past_an_empty_directory_finds_the_next_images(self):
        image = self._put_image('a')
        last = self._put_image('c')
        self._open(image)
        self.assertTrue(self.handler.open_next_directory())
        self.assertEqual(last, self._opened_file())

    def test_walking_back_past_an_empty_directory_finds_the_archive(self):
        archive = self._put_archive('a')
        self._open(self._put_archive('c'))
        self.assertTrue(self.handler.open_previous_directory())
        self.assertEqual(archive, self._opened_file())

    def _page_walked_back_to(self, first_in_archive, first_in_directory):
        """The page the archive of the directory before opens at."""
        archive = self._put_archive('a')
        self._open(self._put_archive('c'))
        with mock.patch.dict(prefs, {
                'open first file in prev archive': first_in_archive,
                'open first file in prev directory': first_in_directory}):
            self.assertTrue(self.handler.open_previous_directory())
            self.assertEqual(archive, self._opened_file())
            self.wait_for_pages(4)
            return self.window.imagehandler.get_current_page()

    def test_walking_back_opens_the_last_page_when_neither_says_first(self):
        self.assertEqual(4, self._page_walked_back_to(False, False))

    def test_walking_back_opens_the_first_page_when_either_says_first(self):
        """Its first page where the archive preference asks for it, and
        where the directory one does: a directory walked back into from
        its start is read from its start."""
        for first_in_archive, first_in_directory in ((True, False),
                                                     (False, True)):
            with self.subTest(archive=first_in_archive,
                              directory=first_in_directory):
                self.assertEqual(1, self._page_walked_back_to(
                    first_in_archive, first_in_directory))

    def test_the_walk_goes_into_a_series_and_out_again(self):
        """Volumes kept in a directory of their own are walked into
        from the book before the series, and out of to the one after."""
        before = self._put_archive('a')
        volumes = []
        for name in ('Volume 1', 'Volume 2'):
            os.makedirs(os.path.join(self.root, 'b', name))
            volumes.append(self._put_archive(os.path.join('b', name)))
        after = self._put_archive('c')
        self._open(before)
        for expected in volumes + [after]:
            self.assertTrue(self.handler.open_next_directory())
            self.assertEqual(expected, self._opened_file())
        for expected in reversed([before] + volumes):
            self.assertTrue(self.handler.open_previous_directory())
            self.assertEqual(expected, self._opened_file())

    def test_walking_from_images_into_a_directory_of_archives_opens_one(self):
        """The walk looks for the kind of book it left, and takes the
        other kind where the directory has none: from loose images into
        a directory of archives it opened the directory, a book with no
        pages."""
        self._open(self._put_image('a'))
        archive = self._put_archive('b')
        self.assertTrue(self.handler.open_next_directory())
        self.assertEqual(archive, self._opened_file())
        self.wait_for_pages(4)

    def test_walking_back_from_images_into_a_directory_of_archives(self):
        archive = self._put_archive('a')
        self._open(self._put_image('b'))
        self.assertTrue(self.handler.open_previous_directory())
        self.assertEqual(archive, self._opened_file())

    def test_a_walk_goes_on_over_the_kind_of_book_it_set_out_over(self):
        """From an archive, through a directory of loose images, into
        one with both: its archive, not its images."""
        self._open(self._put_archive('a'))
        self._put_image('b')
        self._put_image('c')
        archive = self._put_archive('c')
        self.handler.open_next_directory()
        self._opened_file()
        self.assertIsNone(self.handler.archive_type)
        self.assertEqual(1, self.window.imagehandler.get_number_of_pages())
        self.handler.open_next_directory()
        self.assertEqual(archive, self._opened_file())

    def test_opening_a_directory_of_images_leaves_the_archives_behind(self):
        """ Opening a directory by hand, rather than walking into it,
        starts a walk over the images in it. """
        self._open(self._put_archive('a'))
        self._put_image('b')
        image = self._put_image('c')
        self._open(os.path.join(self.root, 'b'))
        self.handler.open_next_directory()
        self.assertEqual(image, self._opened_file())

    def test_with_no_book_behind_the_walk_back_stays_where_it_is(self):
        image = self._put_image('b')
        self._open(image)
        self.assertFalse(self.handler.open_previous_directory())
        self.assertEqual(image, self._opened_file())

    @unittest.skipIf(sys.platform == 'win32',
                     'Windows deletes no archive MComix holds open')
    def test_an_archive_gone_from_its_directory_is_not_walked_from(self):
        """Its place among the others cannot be told once it is not
        listed, so neither the next nor the previous archive opens."""
        first = os.path.join(self.root, 'b', 'first.cbz')
        last = os.path.join(self.root, 'b', 'last.cbz')
        middle = os.path.join(self.root, 'b', 'middle.cbz')
        for path in (first, middle, last):
            shutil.copy(NORMAL_ZIP, path)
        self._open(middle)
        os.remove(middle)
        self.assertFalse(self.handler.open_next_archive())
        self.assertFalse(self.handler.open_previous_archive())
        self.assertEqual(middle, self._opened_file())

    def test_next_archive_goes_on_into_the_next_folder(self):
        """Ctrl+Shift+N at a folder's last archive did nothing, while a
        page turn past its end walked on."""
        first = self._put_archive('a')
        after = self._put_archive('c')
        self._open(first)
        self.assertTrue(self.handler.next_archive())
        self.assertEqual(after, self._opened_file())
        self.assertTrue(self.handler.previous_archive())
        self.assertEqual(first, self._opened_file())

    def test_a_book_typed_in_another_case_is_its_folder_s_book(self):
        """Where case does not matter to the file system, a book typed in
        another case (c:\\books\\a\\vol1.cbz in cmd) kept that
        spelling: Next archive found it nowhere in its folder, and the
        library, the last page and the bookmarks took it for a book of
        its own."""
        first = os.path.join(self.root, 'a', 'Vol1.cbz')
        second = os.path.join(self.root, 'a', 'Vol2.cbz')
        for path in (first, second):
            shutil.copy(NORMAL_ZIP, path)
        typed = os.path.join(self.root, 'A', 'VOL1.CBZ')
        # Here too where the file system tells case apart: there the
        # typed path names no file until it is spelled as the disk does.
        with unittest.mock.patch.object(tools, '_CASE_BLIND', True):
            self._open(typed)
            self.assertEqual(first, self._opened_file())
            self.assertTrue(self.handler.next_archive())
            self.assertEqual(second, self._opened_file())

    def test_next_archive_stays_in_its_folder_where_the_walk_is_off(self):
        prefs['auto open next directory'] = False
        first = self._put_archive('a')
        self._put_archive('c')
        self._open(first)
        self.assertFalse(self.handler.next_archive())
        self.assertEqual(first, self._opened_file())

    def test_next_archive_takes_the_folder_s_next_archive_first(self):
        first = self._put_archive('a')
        second = os.path.join(self.root, 'a', 'z.cbz')
        shutil.copy(first, second)
        self._put_archive('c')
        self._open(first)
        self.assertTrue(self.handler.next_archive())
        self.assertEqual(second, self._opened_file())

    def test_previous_archive_takes_the_folder_s_previous_archive_first(self):
        self._put_archive('a')
        first = self._put_archive('c')
        second = os.path.join(self.root, 'c', 'z.cbz')
        shutil.copy(first, second)
        self._open(second)
        self.assertTrue(self.handler.previous_archive())
        self.assertEqual(first, self._opened_file())

    def _put_archives(self, *names):
        paths = [os.path.join(self.root, 'b', name) for name in names]
        for path in paths:
            shutil.copy(NORMAL_ZIP, path)
        return paths

    @unittest.skipIf(sys.platform == 'win32',
                     'Windows deletes no archive MComix holds open')
    def test_refreshing_a_deleted_archive_opens_the_next_one(self):
        """It said "No such file" and closed the book, with the rest
        of the folder there to read."""
        first, middle, last = self._put_archives('1.cbz', '2.cbz', '3.cbz')
        self._open(middle)
        os.remove(middle)
        self.handler.refresh_file()
        self.assertEqual(last, self._opened_file())
        self.assertTrue(wait_for(lambda: self.handler.file_loaded))

    @unittest.skipIf(sys.platform == 'win32',
                     'Windows deletes no archive MComix holds open')
    def test_refreshing_the_deleted_last_archive_opens_the_one_before(self):
        first, last = self._put_archives('1.cbz', '2.cbz')
        self._open(last)
        os.remove(last)
        self.handler.refresh_file()
        self.assertEqual(first, self._opened_file())

    @unittest.skipIf(sys.platform == 'win32',
                     'Windows deletes no archive MComix holds open')
    def test_refreshing_the_folder_s_only_archive_says_it_is_gone(self):
        only, = self._put_archives('1.cbz')
        self._open(only)
        os.remove(only)
        with mock.patch.object(self.window.osd, 'show') as shown:
            self.handler.refresh_file()
        self.assertIn('No such file', shown.call_args.args[0])
        self.assertFalse(self.handler.file_loaded)

    def test_refreshing_a_deleted_picture_opens_the_next_one(self):
        pictures = [os.path.join(self.root, 'b', '%d.jpg' % number)
                    for number in (1, 2, 3)]
        for path in pictures:
            shutil.copy(get_testfile_path('images', '01-JPG-Indexed.jpg'),
                        path)
        self._open(pictures[1])
        self.assertTrue(remove_when_let_go(pictures[1]))
        self.handler.refresh_file()
        self.wait_for_pages(2)
        self.assertEqual(pictures[2],
                         self.window.imagehandler.get_real_path())

    def test_a_second_turn_past_the_end_while_the_next_book_opens(self):
        """Upstream bug 106: a fast wheel past a volume's end jumped from
        volume 2 to 4.  A turn while the next book is still being listed
        has no page to turn and is dropped, so one book is passed, not
        two."""
        books = self._put_archives('1.cbz', '2.cbz', '3.cbz')
        self._open(books[0])
        self.window.set_page(self.window.imagehandler.get_number_of_pages())
        self.window.flip_page(+1)
        self.window.flip_page(+1)
        self.assertEqual(books[1], self._opened_file())
        self.assertTrue(wait_for(
            lambda: self.handler.file_loaded
            and self.window.imagehandler.get_number_of_pages() > 0))
        self.assertEqual(books[1], self._opened_file())

    def _put_rar_set(self, directory):
        """Copy the RAR set packed in three volumes into <directory>, and
        return the path of its first volume."""
        skip_unless_rar_reads(self)
        return copy_rar_set(os.path.join(self.root, directory),
                            'Multivolume')[0]

    def _rar_set_and_an_archive(self):
        """The RAR set in b, and z.cbz after it there; both paths."""
        first = self._put_rar_set('b')
        after = os.path.join(self.root, 'b', 'z.cbz')
        shutil.copy(NORMAL_ZIP, after)
        return first, after

    def _rar_set_without_its_first(self):
        """The RAR set in b with part1 gone; the path of part2."""
        self._put_rar_set('b')
        os.remove(os.path.join(self.root, 'b', 'Multivolume.part1.rar'))
        return os.path.join(self.root, 'b', 'Multivolume.part2.rar')

    def test_the_later_volumes_of_a_rar_set_are_not_books_of_their_own(self):
        """Opened by itself, part2 is the rest of the set from the middle
        of a page on; the set is read through part1."""
        first, after = self._rar_set_and_an_archive()
        self._open(first)
        self.assertTrue(self.handler.open_next_archive())
        self.assertEqual(after, self._opened_file())
        self.assertTrue(self.handler.open_previous_archive())
        self.assertEqual(first, self._opened_file())

    def test_the_later_volumes_of_a_rar_set_are_not_counted_as_books(self):
        """The counter says how many books the archive keys can reach:
        a set in three volumes and one archive more are two."""
        first, after = self._rar_set_and_an_archive()
        self._open(first)
        self.assertEqual((1, 2), self.handler.get_file_number())
        self._open(after)
        self.assertEqual((2, 2), self.handler.get_file_number())

    def test_a_later_volume_open_without_its_first_is_counted(self):
        """Nothing else stands for the book being read, and the counter
        does not say it is somewhere it is not."""
        second = self._rar_set_without_its_first()
        self._open(second)
        self.assertEqual((1, 1), self.handler.get_file_number())

    def test_a_later_volume_opened_by_hand_opens_the_whole_book(self):
        """From the file chooser, the command line or Recent: what the
        reader wants is the book, not its rest from the middle of a
        page on."""
        first = self._put_rar_set('b')
        self._open(os.path.join(self.root, 'b', 'Multivolume.part3.rar'))
        self.assertEqual(first, self._opened_file())
        self.assertEqual(4, self.window.imagehandler.get_number_of_pages())

    def test_without_its_first_volume_a_later_one_opens_as_it_is(self):
        second = self._rar_set_without_its_first()
        self._open(second)
        self.assertEqual(second, self._opened_file())

    def test_walking_back_into_a_rar_set_opens_its_first_volume(self):
        """The walk back opens the last book of the directory before,
        which is the set, not its last volume."""
        first = self._put_rar_set('b')
        self._open(self._put_archive('c'))
        self.assertTrue(self.handler.open_previous_directory())
        self.assertEqual(first, self._opened_file())

    def test_there_is_nothing_before_the_first_directory(self):
        archive = self._put_archive('a')
        self._open(archive)
        self.assertFalse(self.handler.open_previous_directory())
        self.assertEqual(archive, self._opened_file())
        self.assertTrue(self.handler.file_loaded)

    def test_there_is_nothing_after_the_last_directory(self):
        archive = self._put_archive('c')
        self._open(archive)
        self.assertFalse(self.handler.open_next_directory())
        self.assertEqual(archive, self._opened_file())
        self.assertTrue(self.handler.file_loaded)

    def test_a_loose_page_is_available_for_as_long_as_its_file_is_there(self):
        """Pages that are files of their own need no extracting: they
        are there to be read, until something takes them away."""
        image = self._put_image('a')
        self._open(image)
        self.assertTrue(self.handler.file_is_available(image))
        self.assertTrue(remove_when_let_go(image))
        self.assertFalse(self.handler.file_is_available(image))


class _WindowTest(MainWindowOpenTest):

    """A main window with nothing open, and its file handler."""

    def setUp(self):
        super().setUp()
        self.handler = self.window.filehandler


class ResumedLibraryListTest(_WindowTest):

    """A book picked in the library walks the books the library showed
    for Next and Previous archive.  Reopened by the next session it
    walks them still, as it did before the restart; opened any other
    way it walks its folder."""

    def setUp(self):
        super().setUp()
        self.books = {}
        for name in ('a.cbz', 'b.cbz', 'c.cbz'):
            self.books[name[0]] = os.path.join(self.tmp_dir, name)
            shutil.copy2(NORMAL_ZIP, self.books[name[0]])
        # The folder goes a, b, c; the library showed a, c, b.
        self.listed = [self.books[key] for key in 'acb']

    def _opened(self, handler, key):
        self.assertTrue(wait_for(lambda: handler.file_loaded
                                 and handler.get_path_to_base()
                                 == self.books[key], seconds=20))

    def test_the_books_shown_are_kept_as_long_as_they_are_walked(self):
        self.handler.open_file(self.books['a'], listed=self.listed)
        self._opened(self.handler, 'a')
        self.assertEqual(self.listed, file_handler.listed_with(self.books['a']))
        self.handler.open_next_archive()
        self._opened(self.handler, 'c')
        self.assertEqual(self.listed, file_handler.listed_with(self.books['c']))

    def test_a_book_moved_is_walked_among_them_still(self):
        """Reopened where it landed as if opened afresh, it was alone
        in its list, and Next archive went on through the folders."""
        self.handler.open_file(self.books['a'], listed=self.listed)
        self._opened(self.handler, 'a')
        destination = os.path.join(self.tmp_dir, 'read')
        os.makedirs(destination)
        self.window.file_actions.move_current_file(destination)
        self.books['a'] = os.path.join(destination, 'a.cbz')
        self._opened(self.handler, 'a')
        moved = [self.books[key] for key in 'acb']
        self.assertEqual(moved, file_handler.listed_with(self.books['a']))
        self.assertEqual((1, 3), self.handler.get_file_number())
        self.handler.open_next_archive()
        self._opened(self.handler, 'c')

    def _deleted(self, key):
        """The library's list over two folders, a and c in one and b in
        the other, with <key> opened from it and then deleted."""
        other = os.path.join(self.tmp_dir, 'other')
        os.makedirs(other)
        moved = os.path.join(other, 'b.cbz')
        os.rename(self.books['b'], moved)
        self.books['b'] = moved
        self.handler.open_file(self.books[key],
                               listed=[self.books[key] for key in 'abc'])
        self._opened(self.handler, key)
        # Windows deletes no file that is open.
        self.handler.release_archive()
        os.remove(self.books[key])
        self.handler.refresh_file()

    def test_a_book_deleted_gives_way_to_the_next_of_them(self):
        """Not to the next of its folder, c."""
        self._deleted('a')
        self._opened(self.handler, 'b')

    def test_the_last_of_them_deleted_gives_way_to_the_one_before(self):
        """Not to the one before in its folder, a."""
        self._deleted('c')
        self._opened(self.handler, 'b')

    def test_a_book_opened_afresh_forgets_them(self):
        self.handler.open_file(self.books['a'], listed=self.listed)
        self._opened(self.handler, 'a')
        self.handler.open_file(self.books['b'])
        self._opened(self.handler, 'b')
        self.assertFalse(os.path.exists(constants.LIBRARY_LIST_PATH))
        self.assertIsNone(file_handler.listed_with(self.books['b']))

    def test_a_list_that_cannot_be_written_leaves_the_book_to_open(self):
        with mock.patch.object(file_handler.tools, 'atomic_write',
                               side_effect=PermissionError('read-only')):
            self.handler.open_file(self.books['a'], listed=self.listed)
        self._opened(self.handler, 'a')
        self.assertIsNone(file_handler.listed_with(self.books['a']))
        self.handler.open_next_archive()
        self._opened(self.handler, 'c')

    def _order(self):
        return self.window.actiongroup.get_action('library_order')

    def test_the_folder_and_the_library_are_walked_in_turn(self):
        """Once a book was open there was no way to walk its folder in
        place of the books the library showed, or back."""
        self.handler.open_file(self.books['a'], listed=self.listed)
        self._opened(self.handler, 'a')
        order = self._order()
        self.assertTrue(order.get_sensitive())
        self.assertTrue(order.get_active())
        order.activate()
        self.assertFalse(self.handler.walks_library_list())
        self.assertFalse(order.get_active())
        self.assertEqual(self.books['a'], self.handler.get_path_to_base())
        self.assertIsNone(file_handler.listed_with(self.books['a']))
        self.handler.open_next_archive()
        self._opened(self.handler, 'b')
        self.assertTrue(order.get_sensitive())
        self.assertFalse(order.get_active())
        order.activate()
        self.assertTrue(self.handler.walks_library_list())
        self.assertEqual(self.listed, file_handler.listed_with(self.books['b']))
        self.assertEqual((3, 3), self.handler.get_file_number())
        self.handler.open_previous_archive()
        self._opened(self.handler, 'c')

    def test_a_book_not_from_the_library_cannot_walk_it(self):
        self.handler.open_file(self.books['a'])
        self._opened(self.handler, 'a')
        order = self._order()
        self.assertFalse(order.get_sensitive())
        self.assertFalse(order.get_active())
        self.handler.walk_library_list(True)
        self.assertFalse(self.handler.walks_library_list())

    def test_a_book_the_library_did_not_show_cannot_go_back_to_it(self):
        """Walked to through its folder, a book none of the library's
        has no place among them."""
        stranger = os.path.join(self.tmp_dir, 'd.cbz')
        shutil.copy2(NORMAL_ZIP, stranger)
        self.handler.open_file(self.books['b'], listed=self.listed)
        self._opened(self.handler, 'b')
        self._order().activate()
        self.handler.open_next_archive()
        self._opened(self.handler, 'c')
        self.handler.open_next_archive()
        self.assertTrue(wait_for(lambda: self.handler.file_loaded
                                 and self.handler.get_path_to_base()
                                 == stranger, seconds=20))
        self.assertFalse(self._order().get_sensitive())

    def test_a_list_of_the_wrong_shape_is_no_list(self):
        os.makedirs(constants.DATA_DIR, exist_ok=True)
        for content in ('{"a": 1}', '[1, 2]', 'not json'):
            with self.subTest(content=content):
                with open(constants.LIBRARY_LIST_PATH, 'w') as file:
                    file.write(content)
                self.assertIsNone(file_handler.listed_with(self.books['a']))


class ResumedWindowTest(MComixTest):

    """What a window reopening the last session's book walks."""

    def setUp(self):
        super().setUp()
        self.prepare_main_window()
        self.books = {}
        for name in ('a.cbz', 'b.cbz', 'c.cbz'):
            self.books[name[0]] = os.path.join(self.tmp_dir, name)
            shutil.copy2(NORMAL_ZIP, self.books[name[0]])
        # The folder goes a, b, c; the library showed a, c, b, and the
        # last session had picked a there.
        file_handler._keep_listed([self.books[key] for key in 'acb'])

    def _next_after_a(self, resumed):
        window = main.MainWindow(open_path=self.books['a'], resumed=resumed)
        main.set_main_window(window)
        try:
            handler = window.filehandler
            self.assertTrue(wait_for(lambda: handler.file_loaded, seconds=20))
            handler.open_next_archive()
            self.assertTrue(wait_for(
                lambda: handler.file_loaded and handler.get_path_to_base()
                != self.books['a'], seconds=20))
            return os.path.basename(handler.get_path_to_base())
        finally:
            close_a_main_window(window)

    def test_the_next_session_walks_the_books_shown(self):
        self.assertEqual('c.cbz', self._next_after_a(resumed=True))

    def test_a_book_named_on_the_command_line_walks_its_folder(self):
        self.assertEqual('b.cbz', self._next_after_a(resumed=False))


class AFolderTreeAsOneBookTest(_WindowTest):

    """ A folder read with the folders in it: what opens, what the
    walk takes for one book, and how a page in it is found again. """

    PAGES = ['cover.jpg',
             'Vol 1/Ch 1/1.jpg', 'Vol 1/Ch 1/2.jpg', 'Vol 1/Ch 2/1.jpg',
             'Vol 2/Ch 1/1.jpg', 'Vol 2/Ch 1/2.jpg']

    def setUp(self):
        super().setUp()
        self.root = os.path.join(self.tmp_dir, 'shelf')
        self.manga = os.path.join(self.root, 'Manga')
        for name in self.PAGES:
            self._put('Manga/' + name)
        self._put('Other/1.jpg')
        prefs['open folder tree as one book'] = True

    def _put(self, name):
        """ Copies a test image to <name>, a path below the shelf
        written with "/", and returns its path. """
        path = os.path.join(self.root, *name.split('/'))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        shutil.copy(get_testfile_path('images', '01-JPG-Indexed.jpg'), path)
        return path

    def _page(self, name):
        return os.path.join(self.manga, *name.split('/'))

    def _open(self, path, **kwargs):
        self.handler.open_file(path, **kwargs)
        self.assertTrue(wait_for(lambda: self.handler.file_loaded
                                 and not self.handler.file_loading),
                        "'%s' never finished opening" % path)

    def _pages(self):
        """ The pages of the open book, as paths below the shelf. """
        return [os.path.relpath(path, self.root).replace(os.sep, '/')
                for path in self.window.imagehandler.get_image_files()]

    def _shown(self):
        return self.window.imagehandler.get_path_to_page()

    def test_the_folder_opens_with_the_pictures_of_the_folders_in_it(self):
        self._open(self.manga)
        self.assertEqual(['Manga/' + name for name in self.PAGES],
                         self._pages())
        self.assertEqual(self._page('cover.jpg'), self._shown())

    def test_without_the_preference_it_opens_with_its_own(self):
        prefs['open folder tree as one book'] = False
        self._open(self.manga)
        self.assertEqual(['Manga/cover.jpg'], self._pages())

    def test_the_walk_takes_the_tree_for_one_book(self):
        """Past the tree comes the next folder on the shelf, not the
        folders of the tree once more, and back from there the last
        page of the whole tree."""
        self._open(self.manga)
        self.assertTrue(self.handler.open_next_directory())
        self.assertTrue(wait_for(
            lambda: self._pages() == ['Other/1.jpg']))
        self.assertTrue(self.handler.open_previous_directory())
        self.assertTrue(wait_for(lambda: len(self._pages()) == 6))
        self.assertEqual(self._page('Vol 2/Ch 1/2.jpg'), self._shown())
        self.assertFalse(self.handler.open_previous_directory())

    def test_a_page_below_the_folder_is_found_again_by_the_folder(self):
        self._open(self.manga)
        self.window.set_page(5)
        self.assertEqual((self.manga, 'Vol 2/Ch 1/1.jpg'),
                         self.handler.resume_point())
        self.window.set_page(1)
        self.assertEqual((self._page('cover.jpg'), None),
                         self.handler.resume_point())

    def _recent(self):
        """What opening a book adds to the recent files, in order."""
        added = []
        self.window.uimanager.recent.add_path = added.append
        return added

    def test_a_page_below_the_folder_is_listed_among_the_recent_files_as_the_folder(self):
        """Reopened at a page below it, the folder was listed by that
        page's picture, which by itself opens only its own folder."""
        added = self._recent()
        self._open(self.manga, start_member='Vol 2/Ch 1/1.jpg')
        self.assertEqual(self._page('Vol 2/Ch 1/1.jpg'),
                         self.window.imagehandler.get_real_path())
        self.assertEqual([self.manga], added)

    def test_a_folder_opened_by_hand_is_listed_as_itself(self):
        added = self._recent()
        self._open(self.manga)
        self.assertEqual([self.manga], added)

    def test_a_picture_opened_by_itself_is_listed_as_itself(self):
        added = self._recent()
        self._open(self._page('Vol 2/Ch 1/1.jpg'))
        self.assertEqual([self._page('Vol 2/Ch 1/1.jpg')], added)
        del added[:]
        self._open(self._page('cover.jpg'))
        self.assertEqual([self._page('cover.jpg')], added)

    def test_a_folder_opened_alone_is_found_again_by_its_picture(self):
        prefs['open folder tree as one book'] = False
        picture = self._page('Vol 2/Ch 1/2.jpg')
        self._open(picture)
        self.assertEqual((picture, None), self.handler.resume_point())

    def test_a_list_of_pictures_is_found_again_by_its_picture(self):
        """A list names no folder that could be opened in its place."""
        pictures = [self._page('cover.jpg'), self._page('Vol 1/Ch 1/1.jpg')]
        self._open(pictures)
        self.window.set_page(2)
        self.assertEqual((pictures[1], None), self.handler.resume_point())

    def test_the_folder_opens_at_the_page_it_was_left_on(self):
        self._open(self.manga, start_member='Vol 2/Ch 1/1.jpg')
        self.assertEqual(6, self.window.imagehandler.get_number_of_pages())
        self.assertEqual(self._page('Vol 2/Ch 1/1.jpg'), self._shown())
        self.assertEqual(5, self.window.imagehandler.get_current_page())

    def test_with_the_preference_off_again_the_page_opens_in_its_folder(self):
        prefs['open folder tree as one book'] = False
        self._open(self.manga, start_member='Vol 2/Ch 1/2.jpg')
        self.assertEqual(['Manga/Vol 2/Ch 1/1.jpg', 'Manga/Vol 2/Ch 1/2.jpg'],
                         self._pages())
        self.assertEqual(self._page('Vol 2/Ch 1/2.jpg'), self._shown())
        # And the walk is the one from that folder.
        self.assertEqual(os.path.dirname(self._shown()),
                         self.handler._file_provider.get_directory())

    def test_a_page_that_has_gone_leaves_the_folder_to_open(self):
        self._open(self.manga, start_member='Vol 9/1.jpg')
        self.assertEqual(6, self.window.imagehandler.get_number_of_pages())
        self.assertEqual(self._page('cover.jpg'), self._shown())

    def test_save_and_quit_writes_the_folder_and_the_page(self):
        self._open(self.manga)
        self.window.set_page(3)
        self.handler.write_fileinfo_file()
        self.assertEqual((self.manga, 2, 'Vol 1/Ch 1/2.jpg'),
                         self.handler.read_fileinfo_file())

    def test_the_last_file_is_the_folder_and_the_page(self):
        prefs['auto load last file'] = True
        self._open(self.manga)
        self.window.set_page(4)
        self.window._remember_last_file()
        self.assertEqual(self.manga, prefs['path to last file'])
        self.assertEqual('Vol 1/Ch 2/1.jpg', prefs['member of last file'])
        self.assertEqual(
            (self.manga, 4, 'Vol 1/Ch 2/1.jpg'),
            run.what_to_open(argparse.Namespace(page=None), []))

    def test_the_title_names_the_page_from_the_folder_down(self):
        self._open(self.manga)
        self.window.set_page(5)
        self.assertEqual(
            os.path.join('Manga', 'Vol 2', 'Ch 1', '1.jpg'),
            self.window.imagehandler.get_pretty_current_filename())
        self.window.set_page(1)
        self.assertEqual(
            os.path.join('Manga', 'cover.jpg'),
            self.window.imagehandler.get_pretty_current_filename())
        self._open(self._page('Vol 2/Ch 1/1.jpg'))
        self.assertEqual(
            os.path.join('Ch 1', '1.jpg'),
            self.window.imagehandler.get_pretty_current_filename())

    def test_turning_the_preference_off_keeps_the_page(self):
        """The folder no longer lists the picture on screen, which used
        to be exchanged for the folder's first."""
        self._open(self.manga)
        self.window.set_page(6)
        prefs['open folder tree as one book'] = False
        self.handler.refresh_file()
        self.assertTrue(wait_for(lambda: len(self._pages()) == 2))
        self.assertEqual(self._page('Vol 2/Ch 1/2.jpg'), self._shown())

    def test_turning_the_preference_on_keeps_the_page(self):
        prefs['open folder tree as one book'] = False
        self._open(self._page('cover.jpg'))
        prefs['open folder tree as one book'] = True
        self.handler.refresh_file()
        self.assertTrue(wait_for(lambda: len(self._pages()) == 6))
        self.assertEqual(self._page('cover.jpg'), self._shown())

    def test_a_picture_that_went_gives_way_to_one_from_its_folder(self):
        self._open(self.manga)
        gone = self._page('Vol 1/Ch 1/2.jpg')
        self.assertEqual(self._page('Vol 1/Ch 1/1.jpg'),
                         self.handler.nearest_in_folder(gone))
        self.assertTrue(remove_when_let_go(gone))
        self.assertEqual(self._page('Vol 1/Ch 1/1.jpg'),
                         self.handler.nearest_in_folder(gone))

    def test_a_folder_of_archives_opens_its_first(self):
        """Opened as a folder it showed "No images", with the archives
        a page turn away."""
        prefs['open folder tree as one book'] = False
        folder = os.path.join(self.root, 'Books')
        os.makedirs(folder)
        archives = []
        for name in ('b.zip', 'a.zip'):
            archives.append(os.path.join(folder, name))
            shutil.copy(NORMAL_ZIP, archives[-1])
        self.handler.open_file(folder)
        self.wait_for_pages(4)
        self.assertEqual(archives[1], self.handler.get_path_to_base())
        self.assertTrue(self.handler.open_next_archive())
        self.assertTrue(wait_for(
            lambda: self.handler.get_path_to_base() == archives[0]))

    def test_a_tree_of_archives_opens_its_first(self):
        folder = os.path.join(self.root, 'Series')
        archive = os.path.join(folder, 'Volume 1', 'a.zip')
        os.makedirs(os.path.dirname(archive))
        shutil.copy(NORMAL_ZIP, archive)
        self.handler.open_file(folder)
        self.wait_for_pages(4)
        self.assertEqual(archive, self.handler.get_path_to_base())


class UnpackFolderTest(_WindowTest):

    """Where a book is unpacked (upstream feature request 114)."""

    def test_by_default_it_is_the_temporary_folder(self):
        prefs['unpack folder'] = ''
        self.assertIsNone(file_handler.unpack_folder())

    def test_a_book_is_unpacked_into_the_folder_named(self):
        folder = os.path.join(self.tmp_dir, 'ramdisk')
        os.mkdir(folder)
        prefs['unpack folder'] = folder
        self.assertTrue(self.handler.open_file(NORMAL_ZIP))
        self.wait_for_pages()
        self.assertEqual(folder, os.path.dirname(
            self.handler._tmp_dir.rstrip(os.sep)))
        self.assertTrue(os.listdir(folder))

    def test_a_folder_that_has_gone_is_passed_over(self):
        prefs['unpack folder'] = os.path.join(self.tmp_dir, 'gone')
        with mock.patch.object(file_handler.log, 'warning') as warned:
            self.assertIsNone(file_handler.unpack_folder())
        warned.assert_called_once()
        self.assertTrue(self.handler.open_file(NORMAL_ZIP))
        self.wait_for_pages()


class AnExtensionlessPictureTest(_WindowTest):

    """A picture with no extension, opened by itself, is shown."""

    def test_it_opens_as_a_page_of_its_folder(self):
        folder = os.path.join(self.tmp_dir, 'book')
        os.mkdir(folder)
        for name in ('cover', 'page'):
            shutil.copyfile(get_testfile_path('images', 'red.png'),
                            os.path.join(folder, name))
        self.assertTrue(self.handler.open_file(os.path.join(folder, 'page')))
        self.wait_for_pages(2)
        self.assertEqual(2, self.window.imagehandler.get_current_page())


class AnArchiveThatWillNotOpenTest(_WindowTest):

    """An archive the extractor refuses - a format with no handler
    installed, most often - is reported and left, and the window goes on
    working."""

    def test_closing_it_and_opening_another_still_work(self):
        """The failure left the handler marked as holding an archive with
        no condition to wait on, so the next close raised ValueError: no
        other book would open after it, and quitting raised before the
        library was closed and the threads were joined."""
        path = NORMAL_ZIP
        with mock.patch.object(self.handler._extractor, 'setup',
                               side_effect=Exception('no handler')):
            self.assertFalse(self.handler.open_file(path))
        self.handler.close_file()
        self.assertTrue(self.handler.open_file(path))
        self.wait_for_pages()


class AnArchiveThatCannotBeListedTest(_WindowTest):

    """An archive that opens but whose listing fails half way - a
    damaged central directory, a name the codec cannot read - is
    reported, and the window stops waiting for it."""

    def test_the_reader_is_told_and_the_wait_ends(self):
        """The listing thread logged the error and stopped, and nothing
        told the file handler: the wait cursor stayed for the session,
        and the window showed no book and said nothing."""
        path = NORMAL_ZIP
        busy = []
        self.window.cursor_handler.set_busy = busy.append
        with mock.patch('mcomix.archive.zip.ZipArchive.iter_contents',
                        side_effect=OSError('damaged')), \
                mock.patch.object(self.window.osd, 'show') as shown:
            self.assertTrue(self.handler.open_file(path))
            self.assertEqual([True], busy)
            self.assertTrue(wait_for(lambda: not self.handler.file_loading,
                                     seconds=10), 'still loading')
        self.assertEqual([True, False], busy)
        message = 'Could not read %s' % os.path.basename(path)
        shown.assert_called_once_with(message)
        self.assertEqual(message,
                         self.window.statusbar.message.get_text())
        # Nothing claims to be open: no Close, no page menus.
        self.assertFalse(self.handler.file_loaded)
        self.assertEqual(0, self.window.imagehandler.get_number_of_pages())
        # And the next book opens as ever.
        self.handler.close_file()
        self.assertTrue(self.handler.open_file(path))
        self.wait_for_pages()


class AnArchiveCutShortTest(_WindowTest):

    """A .cbz whose download stopped half way reads as no zip at all,
    and was opened as a file that is no book: the book shown was the
    pictures of its folder, and nothing said the .cbz was damaged."""

    def test_the_reader_is_told_and_no_other_pages_are_shown(self):
        folder = os.path.join(self.tmp_dir, 'books')
        os.mkdir(folder)
        for name in ('red.png', 'blue.png'):
            shutil.copy(get_testfile_path('images', name),
                        os.path.join(folder, name))
        with open(NORMAL_ZIP,
                  'rb') as whole:
            data = whole.read()
        path = os.path.join(folder, 'book.cbz')
        with open(path, 'wb') as cut:
            cut.write(data[:len(data) // 2])
        with mock.patch.object(self.window.osd, 'show') as shown:
            self.assertFalse(self.handler.open_file(path))
            pump()
        message = 'Could not read book.cbz'
        shown.assert_called_once_with(message)
        self.assertEqual(message,
                         self.window.statusbar.message.get_text())
        self.assertFalse(self.handler.file_loaded)
        self.assertEqual(0, self.window.imagehandler.get_number_of_pages())


class AFullUnpackFolderTest(_WindowTest):

    """Pages that cannot be unpacked because the folder they go to is
    full were each logged and drawn as missing, and nothing on screen
    said why."""

    def test_the_reader_is_told_once(self):
        path = NORMAL_ZIP

        def full(archive, name, destination):
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC),
                          os.path.join(destination, name))

        with mock.patch('mcomix.archive.zip.ZipArchive.extract', full), \
                mock.patch.object(self.window.osd, 'show') as shown, \
                mock.patch.object(archive_extractor.log, 'error'):
            self.assertTrue(self.handler.open_file(path))
            self.assertTrue(wait_for(lambda: shown.called, seconds=10),
                            'nothing was said')
            for _ in range(10):
                pump()
        message = ('There is no room left to unpack the pages in %s.'
                   % os.path.dirname(os.path.normpath(
                       self.handler._tmp_dir)))
        shown.assert_called_once_with(message)
        self.assertEqual(message,
                         self.window.statusbar.message.get_text())

    def test_a_book_closed_since_is_not_spoken_of(self):
        self.handler._base_path = '/books/this one.cbz'
        with mock.patch.object(self.window.osd, 'show') as shown:
            self.handler._unpacking_failed(
                self.handler._extractor, '/books/the last one.cbz', '/tmp')
        shown.assert_not_called()


class APathThatCannotBeOpenedTest(_WindowTest):

    """A name that is not there, or not a file or a folder, opened over
    a book: the book is closed, the reason is shown, and nothing claims
    to be open."""

    def _over_a_book(self, path):
        self.assertTrue(self.handler.open_file(NORMAL_ZIP))
        self.wait_for_pages()
        pump()
        with mock.patch.object(self.window.osd, 'show') as shown:
            self.assertFalse(self.handler.open_file(path))
        pump()
        return shown

    def _closed(self):
        self.assertFalse(self.handler.file_loaded)
        self.assertFalse(self.window.actiongroup.get_action('close')
                         .get_sensitive())

    def test_a_name_that_is_not_there(self):
        """The failure was answered with file_opened(), which marks a
        book as loaded: the Close, Save and page menus came back for a
        window with nothing in it."""
        path = os.path.join(self.tmp_dir, 'gone.cbz')
        shown = self._over_a_book(path)
        self.assertIn('No such file', shown.call_args.args[0])
        self._closed()

    @unittest.skipUnless(hasattr(os, 'mkfifo'), 'Windows has no named pipes '
                         'in the file system')
    def test_a_name_that_is_neither_file_nor_folder(self):
        path = os.path.join(self.tmp_dir, 'pipe')
        os.mkfifo(path)
        shown = self._over_a_book(path)
        self.assertIn('Invalid path', shown.call_args.args[0])
        self._closed()

    def test_a_file_that_cannot_be_read(self):
        path = os.path.join(self.tmp_dir, 'locked.cbz')
        shutil.copy(NORMAL_ZIP, path)
        os.chmod(path, 0)
        self.addCleanup(os.chmod, path, 0o600)
        if os.access(path, os.R_OK):
            self.skipTest('cannot make the file unreadable (running as root?)')
        shown = self._over_a_book(path)
        self.assertIn('Permission denied', shown.call_args.args[0])
        self._closed()


class _RememberingTest(MainWindowLaterTest):

    """A main window whose file handler remembers the page each book
    was left at, as MComix does by default."""

    def _open_remembering(self):
        """Build the main window as self.window, its file handler as
        self.handler, remembering last read pages."""
        self.open_main_window()
        self.handler = self.window.filehandler
        self.handler.last_read_page.set_enabled(True)


class RememberedResumeAnswerTest(_RememberingTest):

    """Opening a book the reader has stopped in before.

    MComix offers to carry on where they left off, and the prompt can be
    answered once and for all.  A standing "yes" resumes without asking;
    a standing "no" opens at the front, also without asking.  With no
    standing answer the book opens at the front while the prompt waits,
    and turns to where it was left only on a "yes".
    """

    def setUp(self):
        super().setUp()
        self.archive = os.path.join(self.tmp_dir, '01-ZIP-Normal.zip')
        shutil.copy(NORMAL_ZIP, self.archive)
        self._open_remembering()
        self.handler.last_read_page.set_page(self.archive, 3)
        pump()

    def _open_and_settle(self):
        self.handler.open_file(self.archive)
        wait_for(lambda: self.handler.file_loaded and
                 self.window.imagehandler.get_number_of_pages() > 0)
        # The answer, remembered or not, arrives from the main loop.
        for _round in range(10):
            pump()
        return self.window.imagehandler.get_current_page()

    def test_a_standing_yes_opens_the_book_where_it_was_left(self):
        prefs['stored dialog choices']['resume-from-last-read-page'] = \
            int(Response.YES)
        self.assertEqual(3, self._open_and_settle())

    def test_a_standing_no_opens_the_book_at_the_front(self):
        # Both answers are stored as their response number, and both of
        # those are negative, so asking whether one is there at all took
        # "no" for a "yes" and resumed anyway.
        prefs['stored dialog choices']['resume-from-last-read-page'] = \
            int(Response.NO)
        self.assertEqual(1, self._open_and_settle())

    def _answer_the_prompt(self, response):
        """Open the book with no standing answer, answer the prompt that
        comes up with <response>, and give the page shown then."""
        self._open_and_settle()
        prompts = prompts_over(self.window)
        self.assertEqual(1, len(prompts), 'nothing asked where to resume')
        self.assertEqual(1, self.window.imagehandler.get_current_page(),
                         'the book was not shown from the front while '
                         'the prompt waited')
        prompts[0].response(response)
        for _round in range(10):
            pump()
        return self.window.imagehandler.get_current_page()

    def test_a_record_gone_before_its_date_was_read_asks_nothing(self):
        """Another window closing the same book takes the record away
        between the page being read and its date: there is nothing to
        resume to, so nothing is asked and the book stays at its front."""
        with mock.patch.object(self.handler.last_read_page, 'get_date',
                               return_value=None), \
                mock.patch.object(self.handler, 'write_fileinfo_file') \
                as recorded:
            page = self._open_and_settle()
        # The answer that there is nothing to resume to finishes the
        # opening as an answer from the prompt would.
        recorded.assert_called_once_with()
        prompts = prompts_over(self.window)
        self.assertEqual([], prompts)
        self.assertEqual(1, page)

    def test_answering_yes_turns_to_the_page_where_it_was_left(self):
        self.assertEqual(3, self._answer_the_prompt(Response.YES))

    def test_answering_no_stays_at_the_front(self):
        self.assertEqual(1, self._answer_the_prompt(Response.NO))

    def test_a_book_opened_over_the_prompt_takes_it_down(self):
        """A second MComix can hand a book over with the prompt up, and
        a "yes" then turned that book to the page of the one asked about."""
        self._open_and_settle()
        self.assertEqual(1, len(prompts_over(self.window)))
        other = os.path.join(self.tmp_dir, 'other.zip')
        shutil.copy(self.archive, other)
        self.handler.open_file(other)
        self.assertTrue(wait_for(lambda: self.handler.file_loaded and
                                 self.window.imagehandler.get_number_of_pages() > 0))
        pump()
        self.assertEqual([], prompts_over(self.window))
        self.assertEqual(1, self.window.imagehandler.get_current_page())

    def test_the_page_offered_stays_stored_until_the_prompt_is_answered(self):
        """The timer that stores the reading position saw the front of
        the book and cleared the record, so a reader who was slow to
        answer and then lost MComix lost the page without saying no."""
        self._open_and_settle()
        self.window._keep_reading_position()
        self.assertEqual(3, self.handler.last_read_page.get_page(self.archive))
        self.handler.close_file()
        pump()
        self.assertEqual(3, self.handler.last_read_page.get_page(self.archive))

    def test_a_no_clears_the_page_offered(self):
        self._open_and_settle()
        prompts_over(self.window)[0].response(Response.NO)
        pump()
        self.assertIsNone(self.handler.last_read_page.get_page(self.archive))

    def test_closing_the_book_takes_the_prompt_down(self):
        self._open_and_settle()
        self.handler.close_file()
        pump()
        self.assertEqual([], prompts_over(self.window))


class ExtractionOrderTest(_RememberingTest):

    """The order an archive's pages are unpacked in, opened at a page
    other than the first.

    The pages around the one shown come first, and the rest follow
    nearest first: a book resumed at its end was unpacked from its
    first page onwards, so turning back from the end waited on every
    page before the one turned to.
    """

    PAGES = 12

    def setUp(self):
        super().setUp()
        self.archive = os.path.join(self.tmp_dir, 'book.zip')
        with open(get_testfile_path('images', 'red.png'), 'rb') as image:
            data = image.read()
        with zipfile.ZipFile(self.archive, 'w') as book:
            for number in range(1, self.PAGES + 1):
                book.writestr('%02d.png' % number, data)
        prefs['max extract threads'] = 1
        prefs['max pages to cache'] = 7
        prefs['default double page'] = False
        prefs['stored dialog choices']['resume-from-last-read-page'] = \
            int(Response.YES)
        self._open_remembering()
        pump()

        self.unpacked = []
        extract_file = archive_extractor.Extractor._extract_file

        def recording(extractor, name):
            self.unpacked.append(name)
            extract_file(extractor, name)

        patcher = mock.patch.object(archive_extractor.Extractor,
                                    '_extract_file', recording)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _unpacked(self):
        self.assertTrue(wait_for(lambda: len(self.unpacked) == self.PAGES))
        return [int(name[:2]) for name in self.unpacked]

    def test_a_book_opened_at_its_end_is_unpacked_back_to_front(self):
        """As turning back from the next book opens it."""
        self.handler.open_file(self.archive, -1)
        self.assertEqual(list(range(self.PAGES, 0, -1)), self._unpacked())
        self.assertEqual(self.PAGES,
                         self.window.imagehandler.get_current_page())

    def test_a_book_resumed_in_its_middle_is_unpacked_outwards(self):
        self.handler.last_read_page.set_page(self.archive, 6)
        self.handler.open_file(self.archive)
        # The cache window first: the page shown, the one before it and
        # the five after it.  Then the rest, nearest first.
        self.assertEqual([6, 7, 5, 8, 9, 10, 11, 4, 3, 2, 1, 12],
                         self._unpacked())
        self.assertEqual(6, self.window.imagehandler.get_current_page())

    def test_the_page_offered_to_resume_at_comes_after_the_front(self):
        """While the reader is asked whether to go back to page 10, the
        book is shown from its front, and page 10 is unpacked next."""
        del prefs['stored dialog choices']['resume-from-last-read-page']
        self.handler.last_read_page.set_page(self.archive, 10)
        self.handler.open_file(self.archive)
        unpacked = self._unpacked()
        prompts = []
        self.assertTrue(wait_for(lambda: prompts.extend(
            prompts_over(self.window)) or prompts))
        prompts[0].response(Response.YES)
        pump()
        self.assertEqual([1, 2, 3, 4, 5, 6, 10, 11, 9, 12, 7, 8], unpacked)
        self.assertEqual(10, self.window.imagehandler.get_current_page())
        self.assertIsNone(self.window.imagehandler._resume_page)


@unittest.skipUnless(os.path.isdir('/proc/self/fd'),
                     'the open descriptors are read from /proc')
class AnUnpackedArchiveIsLetGoTest(_WindowTest):

    """Windows deletes, moves and renames no file that is open, and the
    extractor held the archive open for as long as the book was, though
    nothing more came out of it once every member was unpacked: Explorer
    refused to touch a book that was only being read."""

    def test_the_archive_is_closed_once_every_member_is_out(self):
        source = os.path.join(self.tmp_dir, 'Book.cbz')
        shutil.copy(NORMAL_ZIP, source)
        self.handler.open_file(source)
        self.assertTrue(wait_for(
            lambda: self.handler.file_loaded
            and self.handler._extractor.get_files() == [], seconds=20),
            'the archive was never unpacked')
        # The list empties on the extracting thread, and the archive is
        # closed by the file handler's answer to the last file, which
        # comes through the main loop after it.
        self.assertTrue(wait_for(lambda: _descriptors_on(source) == []),
                        _descriptors_on(source))
        # The pages are still there to be read, from the unpacked files.
        pages = self.window.imagehandler.get_number_of_pages()
        self.assertGreater(pages, 2)
        self.window.set_page(pages)
        pump()
        self.assertEqual(pages, self.window.imagehandler.get_current_page())


class UnpackedPagesKeptTest(_WindowTest):

    """Going back to the book before, or on again to the one just left,
    unpacked the whole archive a second time into a new directory while
    the first was being deleted (upstream feature request 129)."""

    def setUp(self):
        super().setUp()
        self.books = []
        for name in ('1.cbz', '2.cbz', '3.cbz', '4.cbz'):
            book = os.path.join(self.tmp_dir, name)
            shutil.copy2(NORMAL_ZIP, book)
            self.books.append(book)

    def _open(self, number):
        """Open book <number>, wait until every page of it is on disk,
        and say where that is."""
        self.assertTrue(self.handler.open_file(self.books[number - 1]))
        self.assertTrue(wait_for(
            lambda: self.handler.file_loaded
            and self.handler._extractor.get_files() == []
            and self.window.imagehandler.page_is_available(), seconds=20),
            'book %d was never unpacked' % number)
        return self.handler._tmp_dir

    def _gone(self, directory):
        return wait_for(lambda: not os.path.exists(directory))

    def test_a_book_gone_back_to_is_not_unpacked_again(self):
        first = self._open(1)
        pages = sorted(os.listdir(first))
        self._open(2)
        with mock.patch.object(
                archive_extractor.Extractor, '_extraction_finished',
                autospec=True) as unpacked:
            self.assertEqual(first, self._open(1))
        unpacked.assert_not_called()
        self.assertEqual(pages, sorted(os.listdir(first)))
        # And its pages are there to be shown.
        last = self.window.imagehandler.get_number_of_pages()
        self.assertGreater(last, 2)
        self.window.set_page(last)
        pump()
        self.assertTrue(self.window.imagehandler.page_is_available(last))

    def test_the_archive_gone_back_to_is_let_go_at_once(self):
        """Nothing more is read from it, as once its last member is
        out: Windows moves and deletes no file that is open."""
        self._open(1)
        self._open(2)
        self._open(1)
        self.assertIsNone(self.handler._extractor._archive)
        # Read from /proc, which Windows does not have - and which Wine
        # shows a Windows Python all the same, so that this passed there
        # and failed on Windows itself.
        if os.path.isdir('/proc/self/fd') and sys.platform != 'win32':
            self.assertEqual([], _descriptors_on(self.books[0]))

    def test_a_book_written_since_is_unpacked_anew(self):
        first = self._open(1)
        self._open(2)
        status = os.stat(self.books[0])
        os.utime(self.books[0], ns=(status.st_atime_ns,
                                    status.st_mtime_ns + 2_000_000_000))
        self.assertNotEqual(first, self._open(1))
        self.assertTrue(self._gone(first))

    def test_a_book_written_while_it_was_open_is_not_kept(self):
        """Its pages are those of a file that is no longer there, and
        nothing would ever ask for them again."""
        first = self._open(1)
        status = os.stat(self.books[0])
        os.utime(self.books[0], ns=(status.st_atime_ns,
                                    status.st_mtime_ns + 2_000_000_000))
        self._open(2)
        self.assertTrue(self._gone(first))
        self.assertEqual(0, len(self.handler._kept))

    def test_pages_that_were_changed_are_not_kept(self):
        """A page taken out, moved or renamed, or an outside program
        run on the unpacked files: what is on disk is then not known to
        be what the archive holds."""
        first = self._open(1)
        # What a page taken out and put back with Undo leaves: nothing
        # to write, and a book that has been worked on.
        self.window.file_actions._redone.append(
            self.window.imagehandler.get_image_files())
        self.assertFalse(self.window.file_actions.pages_untouched())
        self._open(2)
        self.assertTrue(self._gone(first))

        second = self.handler._tmp_dir
        self.handler.unpacked_pages_changed()
        self.assertNotEqual(first, self._open(1))
        self.assertTrue(self._gone(second))

    def test_a_page_that_has_gone_from_the_folder_is_unpacked_again(self):
        """A temporary folder is one other programs tidy."""
        first = self._open(1)
        page = self.window.imagehandler.get_path_to_page(1)
        self._open(2)
        os.remove(page)
        self.assertEqual(first, self._open(1))
        self.assertTrue(os.path.isfile(page))

    def test_the_two_books_closed_last_are_kept_and_no_more(self):
        first, second, third = self._open(1), self._open(2), self._open(3)
        self._open(4)
        self.assertTrue(self._gone(first))
        self.assertTrue(os.path.isdir(second))
        self.assertTrue(os.path.isdir(third))
        self.assertEqual(file_handler.KEPT_BOOKS, len(self.handler._kept))

    def test_they_are_not_kept_at_the_cost_of_the_room_left(self):
        """A temporary folder is often memory: kept pages may take half
        of what would be free without them, and no more."""
        first = self._open(1)
        size = tools.directory_size(first)
        self.assertGreater(size, 0)
        usage = shutil.disk_usage(first)
        for free, kept in ((size, True), (size - 1, False)):
            with self.subTest(free=free):
                with mock.patch.object(
                        file_handler.shutil, 'disk_usage',
                        return_value=usage._replace(free=free)):
                    self._open(2)
                self.assertEqual(kept, os.path.isdir(first)
                                 and bool(self.handler._kept))
                first = self._open(1)

    def test_where_the_room_left_cannot_be_read_they_are_kept_by_number(self):
        first = self._open(1)
        with mock.patch.object(file_handler.shutil, 'disk_usage',
                               side_effect=OSError('gone')):
            second = self._open(2)
            self._open(3)
        self.assertTrue(os.path.isdir(first))
        self.assertTrue(os.path.isdir(second))
        self.assertEqual(file_handler.KEPT_BOOKS, len(self.handler._kept))

    def test_closing_the_window_keeps_none(self):
        first, second = self._open(1), self._open(2)
        self.handler.discard_kept_pages()
        self.assertTrue(self._gone(first))
        self.handler.close_file()
        pump()
        self.assertTrue(self._gone(second))
        self.assertEqual(0, len(self.handler._kept))


class ABookOpenedAtItsEndTest(_WindowTest):

    """A book opened at its end, as going back past the first page of
    the next one does, showed the top of its last page; a page turned
    back to within a book is shown from its bottom (upstream bug 70)."""

    def test_its_last_page_is_shown_from_the_bottom(self):
        # Pages this long would otherwise open as a strip, which has
        # tests of its own in test_continuous.py.
        prefs['continuous for long strips'] = False
        prefs['zoom mode'] = constants.ZoomMode.WIDTH
        self.window.change_zoom_mode()
        source = os.path.join(self.tmp_dir, 'tall.cbz')
        with zipfile.ZipFile(source, 'w') as archive:
            for name in ('1.png', '2.png'):
                page = io.BytesIO()
                Image.new('RGB', (100, 3000), (90, 90, 90)).save(page, 'PNG')
                archive.writestr(name, page.getvalue())
        self.handler.open_file(source, -1)
        self.assertTrue(wait_for(
            lambda: self.handler.file_loaded
            and self.window.imagehandler.page_is_available(2), seconds=20))
        pump()
        adjustment = self.window.page_area.get_vadjustment()
        self.assertTrue(wait_for(
            lambda: adjustment.get_upper() > adjustment.get_page_size()))
        self.assertEqual(2, self.window.imagehandler.get_current_page())
        self.assertAlmostEqual(
            adjustment.get_upper() - adjustment.get_page_size(),
            adjustment.get_value())


class ABookOpenedAtItsEndUnderATitleBarTest(ABookOpenedAtItsEndTest):

    """The same, in a window with a title bar of its own, as GTK draws
    on Windows: the room for the pages was worked out from the window's
    height, title bar and all, so its last page stopped 39 px short of
    the bottom there, and a page fitted to the height was 39 px too
    tall."""

    def setUp(self):
        shown = main.MainWindow.present

        def present(window):
            # Before the window is shown, as GTK sets its own.
            window.set_titlebar(Gtk.HeaderBar())
            shown(window)

        with mock.patch.object(main.MainWindow, 'present', present):
            super().setUp()

    def test_the_room_for_the_pages_leaves_out_the_title_bar(self):
        # The window may still be taking its size when setUp's pump is
        # done, as on the Windows runner (553 against 458 once): the
        # page area and the window's content are then allocated at two
        # sizes. Compare once the layout has settled.
        area = self.window.page_area
        wait_for(lambda: area.get_height() > 0 and area.get_height()
                 == self.window.get_visible_area_size()[1])
        self.assertEqual(area.get_height(),
                         self.window.get_visible_area_size()[1])


class ABookOpenedAtItsEndInDoublePageTest(_WindowTest):

    """Double page mode, wide pages shown on their own: a book opened
    at its end, as going back from the next one does, showed its last
    page but one when that was wide, and never its last page (upstream
    bug 95)."""

    def _open(self, sizes):
        prefs['default double page'] = True
        prefs['virtual double page for fitting images'] = \
            constants.SHOW_DOUBLE_AS_ONE_WIDE
        source = os.path.join(self.tmp_dir, 'book.cbz')
        with zipfile.ZipFile(source, 'w') as archive:
            for number, size in enumerate(sizes, 1):
                page = io.BytesIO()
                Image.new('RGB', size, (90, 90, 90)).save(page, 'PNG')
                archive.writestr('%d.png' % number, page.getvalue())
        self.handler.open_file(source, -1)
        self.assertTrue(wait_for(
            lambda: self.handler.file_loaded and all(
                self.window.imagehandler.page_is_available(page)
                for page in range(1, len(sizes) + 1)), seconds=20))
        pump()

    def test_a_wide_page_before_the_last_leaves_the_last_on_its_own(self):
        self._open([(100, 150), (300, 150), (100, 150)])
        self.assertEqual(3, self.window.imagehandler.get_current_page())

    def test_two_narrow_pages_at_the_end_are_shown_together(self):
        self._open([(100, 150), (300, 150), (100, 150), (100, 150)])
        self.assertEqual(3, self.window.imagehandler.get_current_page())
        self.assertEqual(2, self.window.displayed_page_count())


class ABookWithNoPagesTest(_RememberingTest):

    """Closing an archive that has no pictures in it.

    It opens - the handler counts it as loaded, and says there are no
    images - but no page is ever shown, so there is no page to remember
    and no reading to file under "Recent".
    """

    def setUp(self):
        super().setUp()
        self.archive = os.path.join(self.tmp_dir, 'no-pictures.zip')
        with zipfile.ZipFile(self.archive, 'w') as archive:
            archive.writestr('readme.txt', 'Nothing to look at.')
        self._open_remembering()
        pump()

    def test_closing_it_does_not_file_it_as_read(self):
        self.assertTrue(self.handler.open_file(self.archive))
        self.assertTrue(wait_for(lambda: self.handler.file_loaded))
        pump()
        self.assertEqual(0, self.window.imagehandler.get_current_page())

        self.handler.close_file()
        pump()

        self.assertIsNone(self.handler.last_read_page.get_page(self.archive))
        self.assertIsNone(
            self.handler.last_read_page.backend.get_book_by_path(
                self.archive),
            'a book no page of which was shown went into the library')


class BeforeAPageIsChosenTest(MainWindowOpenTest):

    """What the handler answers between being given a book and being told
    which page of it is showing.

    set_image_files() and set_page() are two separate calls, so there is a
    moment where the image handler knows the files but not the page.
    """

    def test_there_is_no_base_path_before_a_page_is_chosen(self):
        """Outside an archive the base is the directory the current image
        sits in, and the index of that image is None until set_page() has
        run.  Indexing the list of files with it raised."""
        self.window.imagehandler.set_image_files(['/nowhere/one.jpg',
                                                  '/nowhere/two.jpg'])
        self.window.imagehandler._current_image_index = None
        self.assertIsNone(self.window.filehandler.archive_type)
        self.assertIsNone(self.window.filehandler.get_path_to_base())

    def test_there_is_no_base_filename_before_a_page_is_chosen(self):
        """get_base_filename() handed whatever get_path_to_base()
        answered straight to os.path.basename(), which raised on the None
        that means no file is open."""
        self.assertEqual(self.window.filehandler.get_base_filename(), '')

    def test_the_base_filename_is_the_directory_name_once_there_is_one(self):
        self.window.imagehandler.set_image_files(['/nowhere/books/one.jpg'])
        self.window.imagehandler._current_image_index = 0
        self.assertEqual(self.window.filehandler.get_base_filename(), 'books')

    def test_no_file_at_all_is_never_available_inside_an_archive_either(self):
        """Asking about no file reached the archive branch first, which
        goes to the extractor and looks the path up in a table keyed by
        path; the test for None came only after it.  Setting the archive
        type is enough to take that branch."""
        self.window.filehandler.archive_type = constants.ZIP
        self.assertFalse(self.window.filehandler.file_is_available(None))

    def test_the_base_path_is_the_directory_once_a_page_is_chosen(self):
        self.window.imagehandler.set_image_files(['/nowhere/one.jpg',
                                                  '/nowhere/two.jpg'])
        self.window.imagehandler._current_image_index = 1
        self.assertEqual(self.window.filehandler.get_path_to_base(),
                         '/nowhere')


class BusyCursorTest(MComixTest):

    """Whether the wait cursor covers the stretch it is meant to.

    open_file() points the extractor at the archive and returns at once;
    nothing is on screen until the listing thread answers, which on a large
    archive is long enough to look like nothing happened.
    """

    class _StubCursorHandler:

        def __init__(self):
            self.calls = []

        def set_busy(self, busy):
            self.calls.append(busy)

        def set_cursor_type(self, cursor):
            pass

    def setUp(self):
        super().setUp()
        os.makedirs(constants.DATA_DIR, exist_ok=True)
        self.cursor = self._StubCursorHandler()

    def _handler(self):
        """A file handler over a window that answers anything.

        The two attributes given real values are the ones that leave the
        program: write_fileinfo() pickles the path and the page number, and
        a MagicMock cannot be pickled.
        """
        window = mock.MagicMock()
        window.cursor_handler = self.cursor
        # A book with changes that have not been written stops to ask
        # about them before it closes; this window holds no book.
        window.file_actions.has_unsaved_changes.return_value = False
        window.imagehandler.get_real_path.return_value = '/book/page.png'
        window.imagehandler.get_current_page.return_value = 1
        handler = file_handler.FileHandler(window)
        # The handler opens the library database for the last page read,
        # and only a real window's terminate_program() closes it.
        self.addCleanup(handler.last_read_page.backend.close)
        return handler

    def test_listing_an_archive_sets_the_wait_cursor(self):
        handler = self._handler()
        handler.open_file(NORMAL_ZIP)
        try:
            self.assertIn(True, self.cursor.calls,
                          'nothing said the program was working')
        finally:
            handler._close(close_provider=True)

    def test_a_directory_of_images_sets_no_wait_cursor(self):
        """Listing a directory is not threaded, so there is no wait to
        report and the pointer must not flicker."""
        handler = self._handler()
        handler.open_file(get_testfile_path('images', 'blue.png'))
        try:
            self.assertNotIn(True, self.cursor.calls)
        finally:
            handler._close(close_provider=True)

    def test_closing_while_a_listing_runs_clears_the_wait_cursor(self):
        """_listed_contents() gives up on a file_loading that has been
        cleared, so _archive_opened() is never reached and _close() is the
        only place left to clear it."""
        handler = self._handler()
        handler.open_file(NORMAL_ZIP)
        self.cursor.calls.clear()
        handler._close(close_provider=True)
        self.assertIn(False, self.cursor.calls,
                      'the wait cursor would have stayed for the session')


class CloseWakesWaitersTest(MComixTest):

    """Closing a file wakes whatever is parked in wait_on_file().

    That wait parks on the extractor's condition, and the only
    notify_all() the extractor makes fires when a file has finished
    extracting.  Closing stops the extractor, so no file will finish
    after it: a waiter closing does not wake is never woken, on a
    condition the next archive opened replaces.  It matters because
    _close() goes on to call ImageHandler.cleanup(), which joins the
    caching thread - one of the two threads that park there - so a
    waiter left parked hangs the main thread inside close_file().
    """

    class _StubImageHandler:

        def cleanup(self):
            pass

    class _StubCursorHandler:

        """_close() clears the wait cursor the archive listing set, so the
        stub window has to have one to clear."""

        def __init__(self):
            self.busy = None

        def set_busy(self, busy):
            self.busy = busy

    class _StubFileActions:

        """Closing asks this whether the book has changes to write."""

        @staticmethod
        def has_unsaved_changes():
            return False

        @staticmethod
        def before_closing(then):
            then()

    class _StubWindow:

        def __init__(self):
            self.imagehandler = CloseWakesWaitersTest._StubImageHandler()
            self.cursor_handler = \
                CloseWakesWaitersTest._StubCursorHandler()
            self.file_actions = CloseWakesWaitersTest._StubFileActions()
            self.slideshow = types.SimpleNamespace(stop=lambda: None)

    PAGE = '/book/page.png'

    def setUp(self):
        super().setUp()
        os.makedirs(constants.DATA_DIR, exist_ok=True)
        self.handler = file_handler.FileHandler(self._StubWindow())
        # An open archive with one member that is never extracted.  The
        # real extractor answers is_ready() out of a set setup() fills
        # in, and setting it up would need an archive to extract.
        self.handler.file_loaded = True
        self.handler.archive_type = constants.ZIP
        self.handler._condition = threading.Condition()
        self.handler._name_table = {self.PAGE: 'page.png'}
        self.asked = threading.Event()

        def is_ready(name):
            self.asked.set()
            return False

        self.handler._extractor.is_ready = is_ready
        self.returned = threading.Event()
        self.waiter = threading.Thread(target=self._wait, name='test-waiter')
        self.waiter.daemon = True

    def tearDown(self):
        # Wake the waiter whatever the test found, so that a failure
        # leaves no thread parked on the condition.
        with self.handler._archive_condition:
            self.handler._stop_waiting = True
            self.handler._archive_condition.notify_all()
        if self.waiter.ident is not None:
            self.waiter.join(timeout=5)
        self.handler.last_read_page.backend.close()
        super().tearDown()

    def _wait(self):
        self.handler.wait_on_file(self.PAGE)
        self.returned.set()

    def test_a_file_that_is_no_member_is_not_waited_for(self):
        """A picture imported into the book is in no archive yet.  Saving
        waits on every page, and for each such picture logged 'Waiting on
        extraction of "..." failed' with the KeyError as an error."""
        with self.assertNoLogs('mcomix', level='ERROR'):
            self.handler.wait_on_file('/elsewhere/imported.png')
        self.assertFalse(self.asked.is_set())

    def _park_the_waiter(self):
        """Start the waiting thread and return once it is parked.

        is_ready() is called with the condition held, and the wait that
        follows is what releases it, so a caller that then takes the
        lock cannot get it until the thread is parked.
        """
        self.waiter.start()
        self.assertTrue(self.asked.wait(timeout=5),
                        'the waiting thread never asked about the file')

    def test_closing_the_file_wakes_a_parked_waiter(self):
        self._park_the_waiter()

        self.handler.close_file()

        self.assertTrue(self.returned.wait(timeout=5),
                        'the thread waiting on an extraction was still '
                        'parked after the file was closed')

    def test_a_waiter_is_not_woken_while_the_file_is_open(self):
        self._park_the_waiter()

        self.assertFalse(self.returned.wait(timeout=0.2),
                         'the wait ended without the file being extracted '
                         'or closed')


class FileInfoTest(MComixTest):

    """The file and page "Save and quit" leaves behind for the next start.

    read_fileinfo_file() has to answer for whatever is in that file,
    which is a pickle no other program writes but which any of them can
    truncate: nothing about it is trusted, and one that cannot be read
    is removed rather than left to fail the same way at every start.
    """

    def setUp(self):
        super().setUp()
        os.makedirs(constants.DATA_DIR, exist_ok=True)
        # read_fileinfo_file() reads the pickle and nothing else, so a
        # handler without a window is all it needs.
        self.handler = file_handler.FileHandler(None)

    def tearDown(self):
        # Building a handler opens the library backend, which is a
        # singleton: left behind, it hands every later test a connection
        # to a database in a temporary directory that is about to be
        # removed.
        self.handler.last_read_page.backend.close()
        super().tearDown()

    def _write(self, content):
        with open(constants.FILEINFO_PICKLE_PATH, 'wb') as pickle_file:
            pickle_file.write(content)

    def test_an_archive_s_pages_of_one_name_come_in_path_order(self):
        """GLib's order compares the names alone, so the first page of
        each chapter of an archive - "b/01.jpg" and "a/01.jpg" - tied,
        and kept the order the archive listed them in."""
        prefs['sort archive by'] = constants.SORT_NAME_GLIB
        prefs['sort archive order'] = constants.SORT_ASCENDING
        for listed in (['b/01.jpg', 'a/01.jpg'], ['a/01.jpg', 'b/01.jpg']):
            files = list(listed)
            self.handler._sort_archive_images(files)
            self.assertEqual(['a/01.jpg', 'b/01.jpg'], files)

    def test_each_archive_order_and_its_reverse(self):
        """Natural order counts, literal order compares characters - a
        capital first - and no sorting keeps the archive's own order;
        descending turns each of them round."""
        listed = ['p10.jpg', 'P3.jpg', 'p2.jpg']
        for key, ascending in (
                (constants.SORT_NAME, ['p2.jpg', 'P3.jpg', 'p10.jpg']),
                (constants.SORT_NAME_LITERAL, ['P3.jpg', 'p10.jpg', 'p2.jpg']),
                (0, listed)):
            for order, expected in (
                    (constants.SORT_ASCENDING, ascending),
                    (constants.SORT_DESCENDING, ascending[::-1])):
                with self.subTest(key=key, order=order):
                    prefs['sort archive by'] = key
                    prefs['sort archive order'] = order
                    files = list(listed)
                    self.handler._sort_archive_images(files)
                    self.assertEqual(expected, files)

    def test_a_negative_page_opens_at_the_end_of_the_book(self):
        """At the last page, or at the last two in double page mode, so
        that the last pair is what shows; a page past the end is the
        last one."""
        for double, start, expected in ((False, -1, 9), (True, -1, 8),
                                        (False, 50, 9), (False, 3, 2)):
            with self.subTest(double=double, start=start):
                # The window's answer: the preference, but never in a
                # strip, which has no pairs.
                self.handler._window = types.SimpleNamespace(
                    is_double_page=double)
                self.assertEqual(expected, self.handler._get_index_for_page(
                    start, 10, '/books/a.zip'))

    def test_the_file_and_page_come_back(self):
        """As an older MComix wrote them, without the file of the page."""
        self._write(pickle.dumps(['/books/a.zip', 41]))

        self.assertEqual(('/books/a.zip', 41, None),
                         self.handler.read_fileinfo_file())

    def test_the_file_of_the_page_comes_back_with_them(self):
        """Written in a record after the pair, which is all an older
        MComix reads."""
        self._write(pickle.dumps(['/books/a.zip', 41])
                    + pickle.dumps('pages/42.jpg'))

        self.assertEqual(('/books/a.zip', 41, 'pages/42.jpg'),
                         self.handler.read_fileinfo_file())

    def test_no_file_is_no_answer(self):
        self.assertIsNone(self.handler.read_fileinfo_file())

    def test_a_pair_of_the_wrong_types_is_refused(self):
        self._write(pickle.dumps([41, '/books/a.zip']))

        self.assertIsNone(self.handler.read_fileinfo_file())
        self.assertTrue(os.path.isfile(constants.FILEINFO_PICKLE_PATH),
                        'a readable file was deleted for holding the wrong '
                        'pair')

    def test_a_file_that_cannot_be_read_is_deleted(self):
        self._write(b'not a pickle at all')

        self.assertIsNone(self.handler.read_fileinfo_file())
        self.assertFalse(os.path.isfile(constants.FILEINFO_PICKLE_PATH),
                         'a file that could not be unpickled was left to '
                         'fail again at the next start')

    def test_the_message_about_a_corrupt_file_names_that_file(self):
        """It used to call it the preferences file, which is a different
        file that this code does not touch."""
        self._write(b'not a pickle at all')
        messages = []
        with mock.patch.object(file_handler.log, 'error',
                               lambda text, *args: messages.append(text % args)):
            self.handler.read_fileinfo_file()

        self.assertEqual(1, len(messages), messages)
        self.assertIn(constants.FILEINFO_PICKLE_PATH, messages[0])
        self.assertNotIn('preferences', messages[0])


class CommentExtensionsTest(MainWindowOpenTest):

    """The extensions that say which files in an archive are comments.

    They are what a reader typed into the preferences, and they went
    into a regular expression as they stood: a lone bracket raised
    re.error inside the file handler's constructor, so MComix would not
    start until the preferences file was edited by hand.
    """

    def _pattern_for(self, *extensions):
        prefs['comment extensions'] = list(extensions)
        self.window.filehandler.update_comment_extensions()
        return self.window.filehandler._comment_re

    def test_a_bracket_is_an_extension_rather_than_a_syntax_error(self):
        pattern = self._pattern_for('(', 'txt')
        self.assertTrue(pattern.search('read me.txt'))
        self.assertFalse(pattern.search('read me.doc'))

    def test_an_extension_is_matched_as_the_text_it_is(self):
        pattern = self._pattern_for('c++')
        self.assertTrue(pattern.search('notes.c++'))
        self.assertFalse(pattern.search('notes.cc'),
                         'the plus signs were read as "one or more"')

    def test_a_dot_in_an_extension_matches_only_a_dot(self):
        pattern = self._pattern_for('a.b')
        self.assertTrue(pattern.search('notes.a.b'))
        self.assertFalse(pattern.search('notes.axb'))


class APageIsDatedAsItsArchiveRecordsItTest(_WindowTest):

    """The date the status bar shows for a page of an archive is the one
    the archive keeps for it (upstream feature request 94).  It was
    looked up by the page's name written with "/", and the handlers
    list names with the system's separator: on Windows every page was
    dated by the archive file instead."""

    def test_the_member_date_is_found(self):
        source = os.path.join(self.tmp_dir, 'Book.cbz')
        shutil.copy(NORMAL_ZIP, source)
        self.handler.open_file(source)
        self.assertTrue(wait_for(
            lambda: self.handler.file_loaded
            and self.window.imagehandler.get_number_of_pages() > 2,
            seconds=20))
        member = self.handler.page_member(1)
        with zipfile.ZipFile(source) as archive:
            recorded = time.mktime(
                archive.getinfo(member).date_time + (0, 0, -1))
        self.assertEqual(recorded, self.handler.page_date(1))

# vim: expandtab:sw=4:ts=4

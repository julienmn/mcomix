"""The Properties dialog, which is about the archive and the page.

A loose image is in no archive, so there was nothing on the Archive
page and nothing to choose between: it is offered only where there is
an archive to describe.
"""

import os
import shutil
import sys
import types
import unittest
import zipfile
from unittest import mock

from gi.repository import Gtk

from . import (MComixTest, NORMAL_ZIP, children, described_book, descendants,
               get_testfile_path, label_texts, notebook_tabs, pump, wait_for,
               wait_frames)

from mcomix import main
from mcomix import properties_dialog


class PropertiesDialogTest(MComixTest):

    def setUp(self):
        super().setUp()
        self.prepare_main_window()

    def tearDown(self):
        # The dialogs only: close_main_window(), a cleanup and so run after this,
        # stops the main window before destroying it.  Destroyed first,
        # its menus let go of their actions, and closing the book then
        # reached for them: "There is no action named 'add'", 144 times
        # over the file.
        for window in Gtk.Window.list_toplevels():
            if window.get_visible() and not isinstance(window, main.MainWindow):
                window.destroy()
        pump()
        super().tearDown()

    def _open(self, path):
        self.open_main_window(open_path=path)
        self.wait_for_pages()
        self.addCleanup(self.close_main_window)
        self.dialog = properties_dialog._PropertiesDialog(self.window)
        pump()
        return self.dialog

    def test_a_closed_dialog_does_not_read_the_pages_turned_to(self):
        """A destroyed dialog stayed listening, and read every page turned
        to - its file, its size, its thumbnail - for the rest of the
        session."""
        self._open(NORMAL_ZIP)
        with mock.patch.object(properties_dialog._PropertiesDialog,
                               '_update_image_page') as updated:
            self.turn_page()
            self.assertTrue(updated.called, 'an open dialog did not follow')
            updated.reset_mock()

            self.dialog.destroy()
            pump()
            self.turn_page()
        updated.assert_not_called()

    def _rows(self, page):
        """What a page says about the file, top box first."""
        return [child.get_text()
                for box in (page._mainbox, page._extrabox)
                for child in children(box) if isinstance(child, Gtk.Label)]

    def test_an_archive_is_described_on_a_page_of_its_own(self):
        dialog = self._open(NORMAL_ZIP)
        self.assertEqual(notebook_tabs(self.dialog._notebook), ['Archive', 'Image'])
        self.assertTrue(dialog._notebook.get_show_tabs())

    def test_a_loose_image_is_offered_no_archive_page(self):
        self._open(get_testfile_path('images', 'blue.png'))
        self.assertEqual(notebook_tabs(self.dialog._notebook), ['Image'])

    def test_one_page_is_shown_without_tabs_to_choose_between(self):
        dialog = self._open(get_testfile_path('images', 'blue.png'))
        self.assertFalse(dialog._notebook.get_show_tabs())

    def test_the_page_says_which_archive_is_open(self):
        dialog = self._open(NORMAL_ZIP)
        rows = self._rows(dialog._archive_page)
        self.assertIn('01-ZIP-Normal.zip', rows)
        self.assertTrue([row for row in rows if row.endswith(' pages')], rows)

    def test_one_page_and_one_comment_are_counted_in_the_singular(self):
        """The counts were written with one form for every number, so
        a book of one page with one comment said "1 pages, 1 comments"."""
        path = os.path.join(self.tmp_dir, 'single.zip')
        with zipfile.ZipFile(path, 'w') as archive:
            archive.write(get_testfile_path('images', 'blue.png'), 'blue.png')
            archive.writestr('notes.txt', 'Scanned by nobody.')
        rows = self._rows(self._open(path)._archive_page)
        self.assertIn('1 page', rows)
        self.assertIn('1 comment', rows)

    def test_describing_the_archive_again_does_not_say_it_twice(self):
        """Every update resets the page first, and a reset that left the
        rows behind would stack the next book's on top of them."""
        dialog = self._open(NORMAL_ZIP)
        before = self._rows(dialog._archive_page)
        dialog._update_archive_page()
        pump()
        self.assertEqual(self._rows(dialog._archive_page), before)

    def test_the_archive_page_comes_back_when_there_is_one_to_show(self):
        """Opening an archive after a loose image puts the page back,
        and the tabs with it."""
        dialog = self._open(get_testfile_path('images', 'blue.png'))
        self.assertEqual(notebook_tabs(self.dialog._notebook), ['Image'])
        dialog._offer_archive_page(True)
        self.assertEqual(notebook_tabs(self.dialog._notebook), ['Archive', 'Image'])
        self.assertTrue(dialog._notebook.get_show_tabs())

    def test_offering_the_page_that_is_already_there_changes_nothing(self):
        dialog = self._open(NORMAL_ZIP)
        dialog._offer_archive_page(True)
        self.assertEqual(notebook_tabs(self.dialog._notebook), ['Archive', 'Image'])

    def test_an_open_dialog_follows_the_book_to_a_loose_image_and_back(self):
        """The tabs follow each book opened while the dialog stands."""
        self._open(NORMAL_ZIP)
        self.assertEqual(notebook_tabs(self.dialog._notebook), ['Archive', 'Image'])
        self.window.filehandler.open_file(
            get_testfile_path('images', 'blue.png'))
        self.assertTrue(wait_for(lambda: notebook_tabs(self.dialog._notebook) == ['Image'],
                                 seconds=10), notebook_tabs(self.dialog._notebook))
        self.assertFalse(self.dialog._notebook.get_show_tabs())
        self.window.filehandler.open_file(NORMAL_ZIP)
        self.assertTrue(wait_for(lambda: notebook_tabs(self.dialog._notebook) == ['Archive', 'Image'],
                                 seconds=10), notebook_tabs(self.dialog._notebook))
        self.assertTrue(self.dialog._notebook.get_show_tabs())

    # -- What the archive's ComicInfo.xml says ----------------------------

    def _book(self, comicinfo=None):
        """Two of the test pages zipped up, with <comicinfo> as the
        archive's ComicInfo.xml where one is given."""
        return described_book(os.path.join(self.tmp_dir, 'Described.cbz'),
                              comicinfo)

    def test_the_archive_page_says_what_its_comicinfo_says(self):
        dialog = self._open(self._book(
            '<?xml version="1.0" encoding="utf-8"?>'
            '<ComicInfo><Title>The Long Night</Title>'
            '<Series>Night Watch</Series><Number>3</Number>'
            '<Writer>A. Writer</Writer><Volume>2</Volume><Year>1998</Year>'
            '<Penciller>B. Artist</Penciller><Publisher>Vertigo</Publisher>'
            '</ComicInfo>'))
        page = dialog._archive_page
        self.assertTrue(
            wait_for(lambda: 'Night Watch' in label_texts(page), seconds=10),
            'the series never appeared: %r' % label_texts(page))
        texts = label_texts(page)
        for label, value in (('Series:', 'Night Watch'), ('Number:', '3'),
                             ('Title:', 'The Long Night'),
                             ('Writer:', 'A. Writer'), ('Volume:', '2'),
                             ('Year:', '1998'), ('Artist:', 'B. Artist'),
                             ('Publisher:', 'Vertigo')):
            self.assertIn(label, texts)
            self.assertIn(value, texts)
        # What the file on disk is still follows what the comic is.
        self.assertIn('Location:', texts)

    def test_a_comicinfo_still_in_the_archive_is_waited_for(self):
        """The dialog does not hold itself up while ComicInfo.xml is
        extracted: it asks for it at the front of the queue and says
        what it says once it is out."""
        book = self._book('<ComicInfo><Series>Night Watch</Series>'
                          '</ComicInfo>')
        with mock.patch('mcomix.file_handler.FileHandler.file_is_available',
                        return_value=False), \
                mock.patch('mcomix.file_handler.FileHandler.ask_for_files'
                           ) as asked:
            dialog = self._open(book)
            page = dialog._archive_page
            self.assertNotIn('Night Watch', label_texts(page))
        awaited = dialog._awaited_comicinfo
        self.assertIsNotNone(awaited)
        self.assertIn(mock.call([awaited]), asked.call_args_list)
        self.assertTrue(wait_for(
            lambda: self.window.filehandler.file_is_available(awaited),
            seconds=10))
        self.window.filehandler.file_available([awaited])
        pump()
        self.assertIn('Night Watch', label_texts(page))
        self.assertIsNone(dialog._awaited_comicinfo)

    def test_an_archive_without_comicinfo_names_no_series(self):
        dialog = self._open(self._book())
        page = dialog._archive_page
        self.assertTrue(wait_for(lambda: 'Location:' in label_texts(page),
                                 seconds=10))
        pump()
        self.assertNotIn('Series:', label_texts(page))

    def test_a_comicinfo_that_does_not_parse_leaves_the_page_as_it_was(self):
        dialog = self._open(self._book('<ComicInfo><Series>Broken'))
        page = dialog._archive_page
        # Described once more when the ComicInfo.xml is out, and then
        # waiting for nothing.
        self.assertTrue(wait_for(lambda: 'Location:' in label_texts(page)
                                 and dialog._awaited_comicinfo is None,
                                 seconds=10))
        self.assertNotIn('Series:', label_texts(page))

    @unittest.skipIf(sys.platform == 'win32',
                     'Windows keeps no permission bits but read-only')
    def test_the_permissions_are_written_as_ls_writes_them(self):
        """They were Python's octal literal, "0o644"."""
        picture = os.path.join(self.tmp_dir, 'blue.png')
        shutil.copy(get_testfile_path('images', 'blue.png'), picture)
        os.chmod(picture, 0o640)
        page = self._open(picture)._image_page
        self.assertTrue(wait_for(lambda: 'Permissions:' in label_texts(page),
                                 seconds=10))
        self.assertIn('-rw-r-----', label_texts(page))
        self.assertNotIn('0o640', label_texts(page))

    @unittest.skipIf(os.name == 'nt', 'a symbolic link needs a privilege')
    def test_a_file_reached_through_a_link_names_the_file(self):
        """The page named the folder of the link alone, so nothing told
        where the book really was."""
        shelf = os.path.join(self.tmp_dir, 'shelf')
        os.mkdir(shelf)
        picture = os.path.join(shelf, 'blue.png')
        shutil.copy(get_testfile_path('images', 'blue.png'), picture)
        linked = os.path.join(self.tmp_dir, 'linked')
        os.symlink(shelf, linked)
        os.symlink(picture, os.path.join(self.tmp_dir, 'link.png'))
        real = os.path.realpath(picture)
        for path in (os.path.join(self.tmp_dir, 'link.png'),
                     os.path.join(linked, 'blue.png')):
            with self.subTest(path=path):
                rows = dict(properties_dialog.file_rows(path))
                self.assertEqual(os.path.dirname(path), rows['Location'])
                self.assertEqual(real, rows['Link target'])
        self.assertNotIn('Link target',
                         dict(properties_dialog.file_rows(real)))
        page = self._open(os.path.join(self.tmp_dir, 'link.png'))._image_page
        self.assertTrue(wait_for(lambda: real in label_texts(page),
                                 seconds=10))
        self.assertIn('Link target:', label_texts(page))

    def test_windows_is_not_said_to_keep_an_owner_or_permissions(self):
        """os.stat() on Windows gives every file the owner 0 and the
        mode bits of its read-only attribute: the page said "Owner: 0"
        and "-rw-rw-rw-" of every file."""
        picture = os.path.join(self.tmp_dir, 'blue.png')
        shutil.copy(get_testfile_path('images', 'blue.png'), picture)
        windows = types.SimpleNamespace(platform='win32')
        with unittest.mock.patch.object(properties_dialog, 'sys', windows,
                                        create=True):
            page = self._open(picture)._image_page
            self.assertTrue(wait_for(lambda: 'Size:' in label_texts(page),
                                     seconds=10))
        self.assertNotIn('Owner:', label_texts(page))
        self.assertNotIn('Permissions:', label_texts(page))
        self.assertIn('Modified:', label_texts(page))

    def test_a_file_whose_owner_has_no_name_here_is_described(self):
        """A file from another system - a USB stick, an unpacked
        download - can be owned by a user id this one has no name for.
        pwd.getpwuid() raised KeyError for it, and the page was left
        without its file's size, dates and owner."""
        if not properties_dialog._has_pwd:
            self.skipTest('no user database to lack the owner')

        def nobody(uid):
            raise KeyError('getpwuid(): uid not found: %d' % uid)

        with mock.patch('pwd.getpwuid', nobody):
            dialog = self._open(get_testfile_path('images', 'blue.png'))
            page = dialog._image_page
            self.assertTrue(
                wait_for(lambda: 'Owner:' in label_texts(page), seconds=10),
                'the page was left without its file: %r' % label_texts(page))
        uid = str(os.stat(get_testfile_path('images', 'blue.png')).st_uid)
        self.assertIn(uid, label_texts(page))



class LongTextTest(PropertiesDialogTest):

    # Not the tests of the class it borrows its set-up from again.
    locals().update({name: None for name in dir(PropertiesDialogTest)
                     if name.startswith('test_')})

    def test_a_long_name_and_folder_wrap_inside_the_window(self):
        """Overlong names and folders ran past the window's edge behind
        a scroll bar, instead of breaking over several lines."""
        folder = os.path.join(self.tmp_dir, 'a-folder-' + 'f' * 150)
        os.makedirs(folder)
        book = os.path.join(folder, 'a-picture-' + 'b' * 150 + '.png')
        shutil.copyfile(get_testfile_path('images', 'blue.png'), book)
        dialog = self._open(book)
        dialog.present()
        self.assertTrue(wait_for(lambda: dialog.get_width() > 0))
        pump()
        page = dialog._image_page
        self.assertTrue(wait_for(lambda: page.get_width() > 0))
        width = page.get_width()
        self.assertLessEqual(dialog.get_width(), 600)
        long_labels = [label for label in _labels(page)
                       if 'b' * 150 in label.get_text()
                       or 'f' * 150 in label.get_text()]
        self.assertGreaterEqual(len(long_labels), 2)
        for label in long_labels:
            self.assertLessEqual(label.get_width(), width, label.get_text())
            # Broken over lines: taller than one.
            single = label.create_pango_layout('x').get_pixel_size()[1]
            self.assertGreater(label.get_height(), single * 1.5,
                               label.get_text())


    def test_a_short_name_leaves_nothing_to_scroll(self):
        """Wrapping labels in a Gtk.Grid were given the height they
        would take at their narrowest: a page about blue.png scrolled
        down over three times its height of empty space."""
        dialog = self._open(get_testfile_path('images', 'blue.png'))
        dialog.present()
        page = dialog._image_page
        self.assertTrue(wait_for(lambda: page.get_height() > 0))
        # The labels' heights settle as they are laid out at the width
        # they were given, a frame on.
        self.assertTrue(wait_frames(dialog))
        adjustment = page.get_vadjustment()
        self.assertLessEqual(adjustment.get_upper(),
                             adjustment.get_page_size())

def _labels(widget):
    return (child for child in descendants(widget)
            if isinstance(child, Gtk.Label))

# vim: expandtab:sw=4:ts=4

""""Shrink oversized pages..." in the library (mcomix.shrink_dialog), from
the limit asked for to the books written smaller."""

import errno
import os
import threading
import types
import unittest.mock
import zipfile

from gi.repository import GLib, Gtk
from PIL import Image

from . import MComixTest, drawn_page, encoded, pump, visible_prompts, wait_for
from .test_library_dialog import _LibraryWindowTest
from mcomix import constants
from mcomix import shrink_dialog
from mcomix import tools
from mcomix import webp_books
from mcomix import webp_dialog
from mcomix.dialog import Response
from mcomix.preferences import prefs


class ShrinkPagesTest(_LibraryWindowTest):

    """Three books: two with a page over the limit, one without."""

    def setUp(self):
        super().setUp()
        self.library = self._open_all()
        self.large = self._book('large.cbz', (1000, 1500))
        self.larger = self._book('larger.cbz', (2000, 3000))
        self.small = self._book('small.cbz', (400, 600))
        self.enterContext(unittest.mock.patch.dict(
            prefs, {'shrink page height': 600, 'shrink page quality': 70,
                    'shrink least share': 25}))

    def _book(self, name, size):
        path = os.path.join(self.tmp_dir, name)
        with zipfile.ZipFile(path, 'w') as book:
            book.writestr('01.jpg', encoded(drawn_page(len(name), size),
                                            'JPEG', quality=95))
            book.writestr('02.png', encoded(drawn_page(1, (400, 600)), 'PNG'))
        return path

    def _asked(self, *paths):
        """Hold <paths> in the library, select every cover and give the
        command; answer with its window."""
        self._held(self.library, *paths)
        self.library.book_area._covers.select_all()
        self.library.book_area.shrink_pages()
        asked, = [window for window in Gtk.Window.list_toplevels()
                  if isinstance(window, shrink_dialog.ShrinkDialog)]
        self.addCleanup(asked.destroy)
        return asked

    def _found(self, *paths):
        asked = self._asked(*paths)
        asked.response(shrink_dialog._FIND)
        self.assertTrue(wait_for(lambda: asked.surveyed, seconds=20))
        pump()
        return asked

    def test_the_limit_and_quality_are_those_set_last(self):
        asked = self._asked(self.large)
        self.assertEqual((600, 70),
                         (asked.shrink.limit, asked.shrink.quality))
        asked._limit.set_value(800)
        asked.response(shrink_dialog._FIND)
        self.assertTrue(wait_for(lambda: asked.surveyed, seconds=20))
        self.assertEqual(800, prefs['shrink page height'])

    def test_a_number_typed_and_not_yet_taken_is_the_one_used(self):
        """Typed text is taken in on leaving the field or on Enter;
        Find Books reached by its access key, Alt+F, does neither."""
        asked = self._asked(self.large)
        asked._limit.set_text('800')
        asked._quality.set_text('55')
        asked._least.set_text('7')
        asked.response(shrink_dialog._FIND)
        self.assertTrue(wait_for(lambda: asked.surveyed, seconds=20))
        self.assertEqual((800, 55, 7), (prefs['shrink page height'],
                                        prefs['shrink page quality'],
                                        prefs['shrink least share']))

    def test_the_books_over_the_limit_are_listed_ticked(self):
        asked = self._found(self.large, self.larger, self.small)
        self.assertEqual(sorted([self.large, self.larger]),
                         sorted(asked.ticked()))
        self.assertEqual(sorted([self.large, self.larger]),
                         sorted(path for path, _found in asked.found))
        status = asked._status.get_text()
        self.assertIn('2 books have pages over the limit', status)
        self.assertIn('1 book left as it was: no page over the limit',
                      status)
        shrink = asked.get_widget_for_response(Response.OK)
        self.assertTrue(shrink.get_sensitive())
        for tick in asked.ticks.values():
            tick.set_active(False)
        self.assertFalse(shrink.get_sensitive())

    def test_only_the_books_left_ticked_are_shrunk_and_trashed(self):
        asked = self._found(self.large, self.larger, self.small)
        asked.ticks[self.larger].set_active(False)
        before = {path: os.path.getsize(path)
                  for path in (self.large, self.larger, self.small)}
        progress = self._written(asked)
        with zipfile.ZipFile(self.large) as book:
            self.assertEqual(['01.webp', '02.png'], sorted(book.namelist()))
            with book.open('01.webp') as member, Image.open(member) as page:
                self.assertEqual((400, 600), page.size)
        for path in (self.larger, self.small):
            self.assertEqual(before[path], os.path.getsize(path))
        self.assertEqual(1, len(os.listdir(self.trash_dir)))
        self.assertTrue(progress._status.get_text().startswith(
            '1 book shrunk'))

    def test_the_other_steps_are_ticked_as_saving_does_them(self):
        """Lossless where PNG pages become WebP when saving, the repack
        where an edited archive is always saved as a ZIP."""
        with unittest.mock.patch.dict(prefs, {
                'png pages as webp when saving': True,
                'save archive format': constants.SAVE_KEEP_FORMAT}):
            asked = self._asked(self.large)
        self.assertEqual((True, False), (asked._lossless.get_active(),
                                         asked._repack.get_active()))
        asked.destroy()
        with unittest.mock.patch.dict(prefs, {
                'png pages as webp when saving': False,
                'save archive format': constants.SAVE_ALL_AS_ZIP}):
            other = self._asked()
        self.assertEqual((False, True), (other._lossless.get_active(),
                                         other._repack.get_active()))

    def test_the_steps_ticked_are_done_in_the_same_pass(self):
        """The page under the limit made smaller without loss, and the
        book repacked as a ZIP: still a ZIP here, of the same name."""
        asked = self._found(self.large)
        asked._lossless.set_active(True)
        asked._repack.set_active(True)
        progress = self._written(asked)
        with zipfile.ZipFile(self.large) as book:
            self.assertEqual(['01.webp', '02.webp'], sorted(book.namelist()))
        self.assertEqual(1, len(os.listdir(self.trash_dir)))
        self.assertTrue(progress._status.get_text().startswith(
            '1 book shrunk'))

    def test_a_full_disk_stops_the_books_left(self):
        """Every book after the one with no room would be unpacked only
        to fail; the summary says why, and where the room went."""
        third = self._book('largest.cbz', (1500, 2200))
        asked = self._found(self.large, self.larger, third)
        real = webp_dialog.webp_books.convert
        calls = []

        def convert(path, *args, **kwargs):
            calls.append(path)
            if len(calls) == 1:
                return real(path, *args, **kwargs)
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), path)

        with unittest.mock.patch.object(webp_dialog.webp_books, 'convert',
                                        convert), \
                self.assertLogs('mcomix', level='WARNING'):
            progress = self._written(asked)
        self.assertEqual(2, len(calls), 'the third book was still tried')
        text = progress._status.get_text()
        self.assertIn('not yet looked at', text)
        self.assertIn('in the trash', text)
        self.assertIn('The disk is full', progress.log_text())

    def _refused_asked(self, *paths, made='/mnt/.Trash-1'):
        """The command given where the trash takes nothing from the
        folder of <paths>, and <made> is the one MComix could make."""
        self.enterContext(unittest.mock.patch.object(
            tools, 'trash_refuses', return_value=True))
        self.enterContext(unittest.mock.patch.object(
            tools, 'made_trash', return_value=made))
        return self._asked(*paths)

    def _find(self, asked):
        asked.response(shrink_dialog._FIND)
        self.assertTrue(wait_for(lambda: asked.surveyed, seconds=20))
        pump()

    def test_nothing_is_asked_where_the_trash_takes_every_book(self):
        asked = self._asked(self.large)
        self.assertEqual({}, asked.choices)
        self.assertEqual('', asked._originals.get_text())

    def test_no_trash_is_said_before_any_book_is_read(self):
        """It was found only once a book had been unpacked and shrunk."""
        asked = self._refused_asked(self.large, self.small)
        self.assertIn('There is no trash for 2 of these books.',
                      asked._originals.get_text())
        self.assertIs(webp_books.Refused.KEEP, asked.choice)
        keep = asked.choices[webp_books.Refused.KEEP]
        self.assertEqual('/mnt/.Trash-1', keep.get_tooltip_text())

    def test_books_without_a_trash_can_be_left_out_unread(self):
        asked = self._refused_asked(self.large)
        asked.choices[webp_books.Refused.LEAVE].set_active(True)
        with unittest.mock.patch.object(shrink_dialog.webp_books,
                                        'survey') as survey:
            self._find(asked)
        survey.assert_not_called()
        self.assertIn('there is no trash for it',
                      asked._status.get_text())

    def test_originals_without_a_trash_can_be_deleted(self):
        asked = self._refused_asked(self.large)
        asked.choices[webp_books.Refused.DELETE].set_active(True)
        self._find(asked)
        self.assertIn('1 original will be deleted permanently',
                      asked._status.get_text())
        # They take no room beside the book shrunk.
        full = types.SimpleNamespace(
            disk_usage=lambda folder: types.SimpleNamespace(free=1))
        with unittest.mock.patch.object(shrink_dialog, 'shutil', full):
            progress = self._written(asked)
        self.assertTrue(progress._status.get_text().startswith(
            '1 book shrunk'))
        self.assertFalse(os.path.exists(self.trash_dir), 'trashed')

    def test_originals_can_go_to_a_trash_mcomix_makes(self):
        asked = self._refused_asked(self.large)
        self._find(asked)
        with unittest.mock.patch.object(
                tools, 'move_to_made_trash',
                side_effect=lambda path: os.remove(path) or '/mnt/.Trash-1'):
            progress = self._written(asked)
        line = '1 original moved to /mnt/.Trash-1'
        self.assertIn(line, progress._status.get_text())
        self.assertIn(line + '\n  ' + self.large, progress.log_text())

    def test_no_trash_to_make_is_not_offered(self):
        asked = self._refused_asked(self.large, made=None)
        self.assertNotIn(webp_books.Refused.KEEP, asked.choices)
        self.assertIs(webp_books.Refused.LEAVE, asked.choice)

    def _short_of_room(self):
        """Found and asked to shrink with no room on the disk; answer
        with the window that found them and the question."""
        asked = self._found(self.large, self.larger)
        room = types.SimpleNamespace(free=1)
        with unittest.mock.patch.object(shrink_dialog.shutil, 'disk_usage',
                                        return_value=room):
            asked.response(Response.OK)
        pump()
        prompt, = visible_prompts()
        self.addCleanup(prompt.destroy)
        self.assertIs(prompt.get_default_widget(),
                      prompt.get_widget_for_response(Response.CANCEL))
        return asked, prompt

    def test_short_of_room_asks_before_writing_and_cancel_writes_nothing(
            self):
        before = {path: os.path.getsize(path)
                  for path in (self.large, self.larger)}
        _asked, prompt = self._short_of_room()
        prompt.response(Response.CANCEL)
        pump()
        self.assertEqual([], [window for window in Gtk.Window.list_toplevels()
                              if isinstance(window,
                                            webp_dialog._ProgressDialog)])
        self.assertEqual(before, {path: os.path.getsize(path)
                                  for path in before})

    def test_short_of_room_the_originals_can_be_deleted_instead(self):
        asked, prompt = self._short_of_room()
        progress = self._written(prompt)
        self.assertTrue(progress._status.get_text().startswith(
            '2 books shrunk'))
        self.assertFalse(os.path.exists(self.trash_dir), 'trashed')
        with zipfile.ZipFile(self.larger) as book:
            self.assertIn('01.webp', book.namelist())

    def test_a_fault_in_one_book_does_not_stop_the_window(self):
        """An exception that is no OSError ended the thread, and the
        window never showed its summary."""
        asked = self._found(self.large, self.larger)
        real = webp_dialog.webp_books.convert

        def convert(path, *args, **kwargs):
            if path == self.large:
                raise TypeError('a fault')
            return real(path, *args, **kwargs)

        with unittest.mock.patch.object(webp_dialog.webp_books, 'convert',
                                        convert), \
                self.assertLogs('mcomix', level='ERROR'):
            progress = self._written(asked)
        self.assertEqual([(self.large, 'a fault')], progress._failed)
        self.assertTrue(progress._status.get_text().startswith(
            '1 book shrunk'))

    def test_nothing_over_the_limit_offers_only_to_close(self):
        asked = self._found(self.small)
        self.assertEqual([], asked.ticked())
        self.assertIsNone(asked.get_widget_for_response(Response.OK))
        asked.response(Response.CANCEL)
        pump()
        self.assertFalse(asked.get_visible())

    def test_books_read_at_once_are_listed_in_the_order_given(self):
        """The books are read several at once, and listed in the order
        they were given, whichever is read first."""
        second_read = threading.Event()
        waited = []

        def survey(path, *args):
            if path == self.large:
                # Read one after another, the second book would never
                # be begun while the first waits.
                waited.append(second_read.wait(5))
            else:
                second_read.set()
            return webp_books.Surveyed(1, 10, 5)
        with unittest.mock.patch.object(
                shrink_dialog.webp_books, 'survey', survey), \
                unittest.mock.patch.object(
                    shrink_dialog.webp_books, 'survey_threads',
                    lambda count: 2):
            asked = self._found(self.large, self.larger)
        self.assertEqual([True], waited)
        self.assertEqual([self.large, self.larger],
                         [path for path, _surveyed in asked.found])

    def test_a_book_that_would_save_little_is_listed_unticked(self):
        """Every book with a page over the limit was ticked, one that
        would save 5 MiB of 40 as well: an eighth is not worth pages
        that lose detail for good."""
        mib = 1024 * 1024
        saving = {self.large: webp_books.Surveyed(3, 40 * mib, 5 * mib),
                  self.larger: webp_books.Surveyed(9, 40 * mib, 30 * mib)}
        with unittest.mock.patch.object(
                shrink_dialog.webp_books, 'survey',
                lambda path, *args: saving[path]):
            asked = self._found(self.large, self.larger)
        self.assertEqual([self.larger], asked.ticked())
        little = asked.ticks[self.large]
        self.assertIn('(12%) smaller', little.get_child().get_text())
        self.assertIn('(75%) smaller',
                      asked.ticks[self.larger].get_child().get_text())
        self.assertIn('smaller share', little.get_tooltip_text())
        self.assertIsNone(asked.ticks[self.larger].get_tooltip_text())
        status = asked._status.get_text
        self.assertIn('about %s to save' % GLib.format_size(30 * mib),
                      status(), 'only the books ticked count')
        little.set_active(True)
        self.assertIn('about %s to save' % GLib.format_size(35 * mib),
                      status())
        shrink = asked.get_widget_for_response(Response.OK)
        for tick in asked.ticks.values():
            tick.set_active(False)
        self.assertFalse(shrink.get_sensitive())

    def test_the_least_share_is_the_one_set_last(self):
        """10 MiB of 40 is a quarter: ticked at 25 %, not at 26 %."""
        mib = 1024 * 1024
        for least, ticked in ((25, True), (26, False)):
            with self.subTest(least=least), unittest.mock.patch.object(
                    shrink_dialog.webp_books, 'survey',
                    lambda path, *args: webp_books.Surveyed(
                        1, 40 * mib, 10 * mib)):
                asked = self._asked(self.large)
                asked._least.set_value(least)
                asked.response(shrink_dialog._FIND)
                self.assertTrue(wait_for(lambda: asked.surveyed, seconds=20))
                pump()
                self.assertEqual(least, prefs['shrink least share'])
                self.assertEqual([self.large] if ticked else [],
                                 asked.ticked())
                asked.destroy()
                pump()

    def test_shrink_is_not_offered_ticked_where_no_book_saves_anything(self):
        with unittest.mock.patch.object(
                shrink_dialog.webp_books, 'survey',
                lambda path, *args: webp_books.Surveyed(1, 40 * 1024, 0)):
            asked = self._found(self.large)
        self.assertEqual([], asked.ticked())
        self.assertFalse(
            asked.get_widget_for_response(Response.OK).get_sensitive())

# vim: expandtab:sw=4:ts=4


class BooksAtOnceTest(MComixTest):

    """How many books the progress window writes at once, and the order
    it lists them in whichever is done first."""

    def setUp(self):
        super().setUp()
        self.books = []
        for number in range(3):
            path = os.path.join(self.tmp_dir, '%d.cbr' % number)
            with open(path, 'wb') as book:
                book.write(b'x' * 100)
            self.books.append(path)
        self.parent = Gtk.Window()
        self.addCleanup(self.parent.destroy)
        self.enterContext(unittest.mock.patch.object(
            webp_dialog.tools, 'thread_count', lambda *args: 4))

    def _waits(self, seconds, **kwargs):
        """Write the books with <kwargs>, the first waiting up to
        <seconds> for the third to be begun; answer whether it was, once
        every book is listed in the order given."""
        third = threading.Event()
        waited = []

        def convert(path, *args):
            if path == self.books[0]:
                waited.append(third.wait(seconds))
            elif path == self.books[2]:
                third.set()
            raise webp_books.Skipped('looked at')
        with unittest.mock.patch.object(webp_dialog.webp_books, 'convert',
                                        convert):
            progress = webp_dialog._ProgressDialog(
                self.parent, list(self.books), lambda: None,
                lambda path, converted: None, lambda: None, **kwargs)
            self.addCleanup(progress.destroy)
            self.assertTrue(wait_for(lambda: progress.finished, seconds=10))
        self.assertEqual(self.books, progress._left['looked at'])
        return waited == [True]

    def test_a_repack_alone_writes_a_book_for_each_processor(self):
        self.assertTrue(self._waits(5, repack=True))

    def test_a_book_waited_on_does_not_hold_the_next_one_back(self):
        """Two at once, the third is begun when the second is done, not
        once the first is."""
        self.assertTrue(self._waits(5, repack=True, lossless=True))

    def test_books_are_begun_only_while_they_fit_in_the_unpack_folder(self):
        with unittest.mock.patch.object(
                webp_dialog._ProgressDialog, '_unpack_room',
                staticmethod(lambda: 150)):
            self.assertFalse(self._waits(0.5, repack=True))

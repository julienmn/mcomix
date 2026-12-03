"""Files dropped on the main window's page area."""

import unittest.mock

from gi.repository import Gdk, Gio, GLib, Gtk

from mcomix import constants

from . import MainWindowOpenTest, NORMAL_ZIP, get_testfile_path, wait_for


class _DropTest(MainWindowOpenTest):

    def setUp(self):
        super().setUp()
        patcher = unittest.mock.patch.object(self.window.filehandler,
                                             'open_file')
        self.opened = patcher.start()
        self.addCleanup(patcher.stop)


class DropTest(_DropTest):

    def _drop(self, files, from_inside=False):
        """Drop <files> (Gio.File) as a drag from outside MComix would,
        or as one from inside it."""
        target = unittest.mock.Mock()
        drop = target.get_current_drop.return_value
        drop.get_drag.return_value = object() if from_inside else None
        return self.window.event_handler.drag_n_drop_event(
            target, Gdk.FileList.new_from_array(files), 0, 0)

    def _file(self, name):
        return Gio.File.new_for_path(get_testfile_path('archives', name))

    def test_a_book_dropped_is_opened(self):
        self.assertTrue(self._drop([self._file('01-ZIP-Normal.zip')]))
        self.opened.assert_called_once_with(NORMAL_ZIP)

    def test_several_books_dropped_are_opened_together(self):
        names = ('01-ZIP-Normal.zip', '02-TAR-Normal.tar')
        self.assertTrue(self._drop([self._file(name) for name in names]))
        self.opened.assert_called_once_with(
            [get_testfile_path('archives', name) for name in names])

    def test_a_drag_from_inside_mcomix_is_left_alone(self):
        self.assertFalse(self._drop([self._file('01-ZIP-Normal.zip')],
                                    from_inside=True))
        self.opened.assert_not_called()

    def test_files_with_no_path_here_open_nothing(self):
        remote = Gio.File.new_for_uri('https://example.com/book.cbz')
        self.assertIsNone(remote.get_path())
        self.assertFalse(self._drop([remote]))
        self.opened.assert_not_called()


class _BooksDrop:

    """Stands in for the Gdk.Drop of books dragged from covers: <data>
    is what the drag carries, an exception what reading it raises, and
    <drag> the Gdk.Drag where it began in this process."""

    def __init__(self, data=b'', drag=None):
        self._data = data
        self._drag = drag
        self.finished = []

    def get_drag(self):
        return self._drag

    def get_formats(self):
        return Gdk.ContentFormats.new([constants.BOOKS_MIME_TYPE])

    def read_async(self, mimes, priority, cancellable, callback):
        GLib.idle_add(lambda: callback(self, None) or False)

    def read_finish(self, result):
        if isinstance(self._data, Exception):
            raise self._data
        return (Gio.MemoryInputStream.new_from_bytes(
            GLib.Bytes.new(self._data)), constants.BOOKS_MIME_TYPE)

    def finish(self, action):
        self.finished.append(action)


class BooksDropTest(_DropTest):

    """Books dragged from another window's covers onto this one."""

    def _accepts(self, drop):
        target = Gtk.DropTargetAsync.new(drop.get_formats(),
                                         Gdk.DragAction.COPY)
        return self.window.event_handler._accepts_books(target, drop)

    def _drop(self, data):
        drop = _BooksDrop(data)
        self.assertTrue(self.window.event_handler._books_dropped(
            None, drop, 0, 0))
        self.assertTrue(wait_for(lambda: drop.finished))
        return drop.finished

    @staticmethod
    def _uri(path):
        return Gio.File.new_for_path(path).get_uri().encode('ascii')

    def test_a_book_is_opened(self):
        self.assertEqual([Gdk.DragAction.COPY], self._drop(
            self._uri(NORMAL_ZIP)))
        self.opened.assert_called_once_with(NORMAL_ZIP)

    def test_several_books_are_opened_together(self):
        paths = [NORMAL_ZIP, get_testfile_path('archives', 'p#1 ü.cbz')]
        self._drop(b'\n'.join(map(self._uri, paths)))
        self.opened.assert_called_once_with(paths)

    def test_nothing_readable_opens_nothing(self):
        for data in (b'', b'https://example.com/book.cbz',
                     GLib.Error('the other MComix has gone')):
            with self.subTest(data=data):
                self.assertEqual([Gdk.DragAction(0)], self._drop(data))
        self.opened.assert_not_called()

    def test_the_targets_own_formats_are_left_to_it(self):
        """Before GTK 4.22 a call to get_formats() of this target took
        from it formats it went on using: the process aborted."""
        with unittest.mock.patch.object(Gtk.DropTargetAsync, 'get_formats',
                                        autospec=True) as get_formats:
            self.assertTrue(self._accepts(_BooksDrop()))
        get_formats.assert_not_called()

    def test_books_of_other_windows_are_taken_and_its_own_are_not(self):
        self.assertTrue(self._accepts(_BooksDrop()))
        own = object()
        shelf = unittest.mock.Mock()
        with unittest.mock.patch.object(self.window, '_shelf', shelf):
            shelf.book_area.drag = None
            self.assertTrue(self._accepts(_BooksDrop(drag=own)))
            shelf.book_area.drag = own
            self.assertTrue(self._accepts(_BooksDrop(drag=object())))
            self.assertFalse(self._accepts(_BooksDrop(drag=own)))

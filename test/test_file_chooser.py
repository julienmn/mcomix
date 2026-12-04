""" The file chooser dialog, which GTK4 leaves MComix to assemble. """

import glob
import os
import shutil
import tempfile
import threading
import types
import unittest.mock

from gi.repository import Gdk, Gio, GLib, Graphene, Gsk, Gtk

from . import (MComixTest, MainWindowLaterTest, MainWindowOpenTest, NORMAL_ZIP,
               descendants, get_testfile_path, pump, refuse_passwords,
               remove_own_styles, skip_without_render_nodes, wait_for,
               wait_for_deletions, wait_frames)

from mcomix import archive_tools
from mcomix import constants
from mcomix import image_tools
from mcomix import file_chooser_base_dialog
from mcomix import widgets
from mcomix import file_chooser_library_dialog
from mcomix import file_chooser_simple_dialog
from mcomix import preview
from mcomix import theme
from mcomix.dialog import Response
from mcomix.preferences import prefs


class FileChooserTest(MainWindowOpenTest):

    def setUp(self):
        super().setUp()
        from mcomix import file_chooser_main_dialog
        self._module = file_chooser_main_dialog
        file_chooser_main_dialog.open_main_filechooser_dialog(None, self.window)
        pump()
        self.dialog = file_chooser_main_dialog._main_filechooser_dialog

    def tearDown(self):
        self._module._close_main_filechooser_dialog()
        super().tearDown()

    # -- What is drawn round the chooser ----------------------------------

    def test_no_line_is_drawn_under_the_chooser(self):
        """libadwaita draws one along a file chooser's bottom edge, where
        the dialog GTK wraps it in ends.  This dialog has room round the
        chooser, and the line came out a pixel under the buttons."""
        skip_without_render_nodes()
        theme.follow_theme()
        self.addCleanup(remove_own_styles)
        chooser = self.dialog.filechooser
        wait_frames(chooser)
        snapshot = Gtk.Snapshot()
        Gtk.WidgetPaintable(widget=chooser).snapshot(
            snapshot, chooser.get_width(), chooser.get_height())
        size = (chooser.get_width(), chooser.get_height())
        self.assertNotIn(size, [
            (shadow.width, shadow.height)
            for shadow in self._shadows(snapshot.to_node())])

    def test_there_is_as_much_room_under_the_chooser_as_left_of_it(self):
        """The dialog's own row of buttons is left empty, the buttons
        being beside the chooser's filter, and still took room.  Not
        against the room above it, which takes in the title bar where
        the window draws its own (on Windows)."""
        self.assertTrue(wait_for(lambda: self.dialog.get_height() > 0))
        ok, bounds = self.dialog.filechooser.compute_bounds(self.dialog)
        self.assertTrue(ok)
        below = (self.dialog.get_height()
                 - bounds.get_y() - bounds.get_height())
        self.assertEqual(below, bounds.get_x())

    @classmethod
    def _shadows(cls, node):
        """The outlines of the shadows <node> draws outside a box."""
        if node is None:
            return []
        kind = node.get_node_type()
        if kind == Gsk.RenderNodeType.OUTSET_SHADOW_NODE:
            return [node.get_outline().bounds.size]
        if kind == Gsk.RenderNodeType.CONTAINER_NODE:
            return [found for index in range(node.get_n_children())
                    for found in cls._shadows(node.get_child(index))]
        if hasattr(node, 'get_child'):
            return cls._shadows(node.get_child())
        return []

    # -- Walking from the search box into what it found -------------------

    def test_the_search_box_and_the_list_of_files_are_both_found(self):
        """Both are GTK's own, inside the Gtk.FileChooserWidget, and the
        filter dropdown has a search box and a list of its own that are
        not them."""
        self.assertIsInstance(self.dialog._search, Gtk.SearchEntry)
        self.assertIsInstance(self.dialog._listing, Gtk.ColumnView)
        self.assertIsNone(self.dialog._search.get_ancestor(Gtk.Popover))
        self.assertIsNone(self.dialog._listing.get_ancestor(Gtk.Popover))

    def test_down_from_the_search_box_takes_the_first_file_it_found(self):
        """The arrows used to stay in the box, so the only way to a
        result was the mouse."""
        self.assertTrue(wait_for(
            lambda: self.dialog._listing.get_model().get_n_items()))
        self.assertTrue(self.dialog._into_the_list(Gdk.KEY_Down))
        selected = self.dialog._listing.get_model().get_selection()
        self.assertFalse(selected.is_empty())
        self.assertEqual(selected.get_minimum(), 0)

    def test_down_does_nothing_where_nothing_was_found(self):
        self.dialog._listing.set_model(None)
        self.assertFalse(self.dialog._into_the_list(Gdk.KEY_Down))

    def test_only_the_down_arrow_leaves_the_search_box(self):
        self.assertTrue(wait_for(
            lambda: self.dialog._listing.get_model().get_n_items()))
        self.assertFalse(self.dialog._into_the_list(Gdk.KEY_Right))

    def test_up_off_the_top_of_the_list_goes_back_to_the_search_box(self):
        self.assertTrue(wait_for(
            lambda: self.dialog._listing.get_model().get_n_items()))
        self.dialog._listing.get_model().select_item(0, True)
        self.assertTrue(self.dialog._back_to_the_search(Gdk.KEY_Up))

    def test_up_anywhere_else_in_the_list_is_the_row_above(self):
        """Which is what the list does with it itself."""
        self.assertTrue(wait_for(
            lambda: self.dialog._listing.get_model().get_n_items() > 1))
        self.dialog._listing.get_model().select_item(1, True)
        self.assertFalse(self.dialog._back_to_the_search(Gdk.KEY_Up))

    def test_the_dialog_border_is_not_a_transparent_strip(self):
        # Margins on a toplevel fall outside what it paints.
        self.assertEqual(self.dialog.get_margin_top(), 0)
        self.assertEqual(self.dialog.get_margin_end(), 0)

    def test_the_dialog_has_a_transient_parent(self):
        # It shows itself as it is built, so a parent set by the caller
        # afterwards arrived after the mapping GTK warns about.
        self.assertIs(self.dialog.get_transient_for(), self.window)

    def test_a_chooser_with_no_parent_takes_the_main_window(self):
        dialog = file_chooser_simple_dialog.SimpleFileChooserDialog()
        # GTK starts loading the folder once the loop turns, and a
        # chooser destroyed before then reports the cancelled load in
        # an error dialog of GTK's own, which outlives the chooser.
        pump()
        try:
            self.assertIs(dialog.get_transient_for(), self.window)
        finally:
            dialog.destroy()
            pump()

    def test_the_preview_keeps_one_size(self):
        # It scaled whatever it was given to whatever room it had, so a
        # thumbnail came out blurred and moved with the dialog.
        picture = self.dialog._preview_image
        self.assertEqual(picture.get_content_fit(), Gtk.ContentFit.SCALE_DOWN)
        self.assertEqual(picture.get_size_request(),
                         (self.dialog._preview_size,
                          self.dialog._preview_size))

    def test_the_preview_follows_the_screen(self):
        base = file_chooser_base_dialog
        size, pixels = base.preview_size(self.dialog)
        self.assertGreaterEqual(size, base._PREVIEW_SIZE)
        self.assertLessEqual(size,
                             base._PREVIEW_SIZE * preview._MAX_FACTOR)
        # Rendered from at least as many pixels as it is drawn with, so
        # a scaled screen does not get a blurred one.
        self.assertGreaterEqual(pixels, size)
        self.assertEqual(pixels % size, 0)

    def test_the_preview_is_rendered_for_the_screen_it_is_drawn_on(self):
        self.assertEqual(self.dialog._preview_pixels,
                         self.dialog._preview_size
                         * max(1, self.dialog.get_scale_factor()))

    def test_the_preview_column_keeps_its_width(self):
        # An ellipsized label still asks for room for all of its text, so
        # the column - and the file list beside it - moved every time the
        # name under the preview changed, or a file with no preview was
        # picked.
        folder = self._unlisted_folder('names')
        long_name = 'a-really-quite-extremely-long-file-name-for-testing.png'
        shutil.copy(get_testfile_path('images', 'blue.png'),
                    os.path.join(folder, long_name))
        with open(os.path.join(folder, 'notes.txt'), 'w') as handle:
            handle.write('not an image')
        column = self.dialog._preview_image.get_parent()

        def select(path, expected):
            self._select(path)
            self.assertTrue(wait_for(
                lambda: self.dialog._namelabel.get_text() == expected))
            pump()
            return column.get_width()

        widths = {
            'short name': select(get_testfile_path('images', 'blue.png'),
                                 'blue.png'),
            'long name': select(os.path.join(folder, long_name), long_name),
            'no preview': select(os.path.join(folder, 'notes.txt'), ''),
        }
        self.assertEqual(len(set(widths.values())), 1,
                         'the preview column changed width: %r' % (widths,))

    def _filter_menu(self):
        return self.dialog._descendant(self.dialog.filechooser, Gtk.DropDown)

    def test_the_filter_and_the_buttons_share_a_row(self):
        # The chooser keeps its filter in an action bar of its own and a
        # Gtk.Dialog keeps its buttons in another, so they came out on
        # two rows stacked against the bottom right corner.
        menu = self._filter_menu()
        self.assertIsNotNone(menu, 'the chooser has no filter menu')
        self.assertTrue(self.dialog._buttons, 'the dialog has no buttons')
        pump()

        def bounds(widget):
            ok, rectangle = widget.compute_bounds(self.dialog)
            self.assertTrue(ok)
            return rectangle

        row = bounds(menu)
        for button in self.dialog._buttons:
            self.assertAlmostEqual(bounds(button).origin.y, row.origin.y,
                                   delta=6,
                                   msg='a button is not on the filter row')
            self.assertGreater(bounds(button).origin.x, row.origin.x,
                               'the filter should come before the buttons')

    def test_the_buttons_still_answer(self):
        answered = []
        self.dialog.connect('response', lambda _d, r: answered.append(r))
        # Without the dialog's own answer to them: the first would close
        # it, and a closed dialog's buttons let go of it.
        self.dialog.handler_block_by_func(self.dialog._response)
        try:
            for button in self.dialog._buttons:
                button.emit('clicked')
        finally:
            self.dialog.handler_unblock_by_func(self.dialog._response)
        self.assertIn(Response.CANCEL, answered)
        self.assertIn(Response.OK, answered)

    def test_a_remembered_filter_that_is_gone_falls_back_to_all_files(self):
        """The preference is an index into a list built afresh from
        what MComix can open, so one written by a build with more
        formats in it names nothing here.  What this pins is that the
        index is caught: GTK selects the first filter of its own accord,
        so the fallback shows only by the dialog opening at all."""
        from mcomix import file_chooser_main_dialog
        prefs['last filter in main filechooser'] = 999
        self._module._close_main_filechooser_dialog()
        pump()
        file_chooser_main_dialog.open_main_filechooser_dialog(None, self.window)
        pump()
        dialog = file_chooser_main_dialog._main_filechooser_dialog
        self.assertEqual(dialog.filechooser.get_filter().get_name(),
                         'All files')

    # -- Opening what was chosen --------------------------------------------

    def test_one_file_chosen_opens_its_directory(self):
        self.dialog.files_chosen(
            [get_testfile_path('images', 'portrait-no-exif.png')])
        self.assertTrue(wait_for(
            lambda: self.window.imagehandler.get_number_of_pages() > 1))
        self.assertIsNone(self._module._main_filechooser_dialog)

    def test_several_files_chosen_open_those_alone(self):
        """Choosing several restricts the book to them, rather than to
        the directory the first is in."""
        chosen = [get_testfile_path('images', name)
                  for name in ('portrait-no-exif.png', 'red.png')]
        self.dialog.files_chosen(chosen)
        self.wait_for_pages()
        pump()
        self.assertEqual(2, self.window.imagehandler.get_number_of_pages())

    def test_the_filter_files_were_opened_with_is_remembered(self):
        images = self.dialog.list_filters().index(
            next(f for f in self.dialog.list_filters()
                 if f.get_name() == 'All images'))
        self.dialog.filechooser.set_filter(self.dialog.list_filters()[images])
        self.dialog.files_chosen(
            [get_testfile_path('images', 'portrait-no-exif.png')])
        self.assertEqual(images, prefs['last filter in main filechooser'])

    def test_choosing_nothing_only_closes_it(self):
        self.dialog.files_chosen([])
        pump()
        self.assertIsNone(self._module._main_filechooser_dialog)
        self.assertFalse(self.window.filehandler.file_loaded)

    def test_the_group_filters_come_first(self):
        names = [f.get_name() for f in self.dialog.list_filters()]
        self.assertEqual(names[:3], ['All files', 'All archives',
                                     'All images'])

    def test_the_formats_a_reader_opens_come_before_the_rest(self):
        # Alphabetical order put ANI, APM and APNG ahead of JPEG and PNG.
        # Which formats there are depends on the gdk-pixbuf: the one on
        # Ubuntu 26.04, which decodes through glycin, offers no ANI.
        names = [f.get_name() for f in self.dialog.list_filters()]
        for kind, common in (
                ('archives', file_chooser_base_dialog._COMMON_ARCHIVES),
                ('images', file_chooser_base_dialog._COMMON_IMAGES)):
            with self.subTest(kind):
                offered = [name.removesuffix(' ' + kind) for name in names
                           if name.endswith(' ' + kind)
                           and not name.startswith('All ')]
                known = [name for name in common if name in offered]
                self.assertIn(common[0], known)
                self.assertEqual(
                    offered,
                    known + sorted(set(offered) - set(known)))

    def test_closing_the_chooser_stops_the_preview_poll(self):
        """Nothing announces a change of selection, so the preview is
        polled every 200 ms.  The timer was dropped from the window's
        'destroy' signal, which GTK4 emits when the last reference to
        the window goes rather than when it is destroyed - and the
        handler is a method of the window, so the closure held a
        reference and the poll went on reading a destroyed chooser for
        the rest of the session."""
        self.assertIsNotNone(self.dialog._preview_timer)
        self._module._close_main_filechooser_dialog()
        pump()
        self.assertIsNone(self.dialog._preview_timer,
                          'the preview poll is still running')

    def test_choosing_a_file_hands_it_on(self):
        # get_filenames() is not in GTK4, and it was what the response
        # asked for, so Open and a double click both did nothing at all.
        chosen = []
        self.dialog.files_chosen = chosen.extend
        path = NORMAL_ZIP
        self._select(path)
        self.dialog.response(Response.OK)
        self.assertEqual(chosen, [path])

    def _select(self, path, ask=True):
        """Select the file or folder <path> in the chooser, and wait
        until the chooser says it is selected.

        set_file() into a folder the chooser is not showing keeps the
        file to select until a folder finishes loading, and asks for the
        new folder asynchronously.  The folder the chooser opened in is
        still loading when a test starts, and when its load finished
        first, it took the file to select, did not find it there and
        dropped it; the new folder then loaded with nothing to select,
        and the chooser selected its first file.  On GitHub's runners
        the preview went on to describe 01-JPG-Indexed.jpg, "1x1 px",
        for blue.png.  Once the right folder is shown and loaded,
        set_file() selects at once, so a wrong selection there, or none,
        is answered by asking again: the race could also leave nothing
        selected, which was waited out in vain (the CI's run 46486635238).
        """
        chooser = self.dialog.filechooser
        target = Gio.File.new_for_path(path)

        def selected():
            paths = widgets.chooser_paths(chooser)
            if paths == [path]:
                return True
            folder = chooser.get_current_folder()
            if folder is not None and folder.equal(target.get_parent()):
                chooser.set_file(target)
            return False

        chooser.set_file(target)
        self.assertTrue(
            wait_for(selected, seconds=10),
            'the chooser selected %r, not %r'
            % (widgets.chooser_paths(chooser), path))
        # The dialog notices a selection by asking for it every 200 ms,
        # which test_a_selected_file_is_previewed leaves to it (<ask>
        # false); a test that only needs the preview asks at once.
        if ask:
            self.dialog._poll_preview()

    def _unlisted_folder(self, name):
        """Make and return a folder the chooser has not listed.

        The chooser lists the temporary folder as it opens, and a file
        made there afterwards is not there to be selected until the
        chooser notices it, which took GTK 4.14 on GitHub longer than
        the wait: the folder's first entry was selected instead.  Files
        a test writes go into a folder of their own, written before the
        chooser is sent there.
        """
        folder = os.path.join(self.tmp_dir, name)
        os.mkdir(folder)
        return folder

    def _choose(self, path):
        """Select <path> and answer Open, keeping what is handed on."""
        chosen = []
        self.dialog.files_chosen = chosen.extend
        self._select(path)
        self.dialog.response(Response.OK)
        return chosen

    def test_the_folder_a_file_was_chosen_in_is_remembered(self):
        prefs['store recent file info'] = True
        path = NORMAL_ZIP
        self.assertEqual([path], self._choose(path))
        self.assertEqual(os.path.dirname(path),
                         prefs['path of last browsed in filechooser'])

    def test_without_a_file_history_no_folder_is_remembered(self):
        """"Store information about recently opened files" off keeps
        where the reader has been browsing out of the preferences too:
        the chooser opens in the home folder next time."""
        prefs['store recent file info'] = False
        prefs['path of last browsed in filechooser'] = self.tmp_dir
        path = NORMAL_ZIP
        self.assertEqual([path], self._choose(path))
        self.assertEqual(constants.HOME_DIR,
                         prefs['path of last browsed in filechooser'])

    def _reopened_in(self):
        """Close the chooser, open it again with no book open, and
        answer with the folder it shows."""
        self._module._close_main_filechooser_dialog()
        pump()
        self._module.open_main_filechooser_dialog(None, self.window)
        pump()
        self.dialog = self._module._main_filechooser_dialog
        self.assertTrue(wait_for(
            lambda: self.dialog.filechooser.get_current_folder()
            is not None))
        return self.dialog.filechooser.get_current_folder().get_path()

    def test_it_opens_where_the_reader_last_browsed(self):
        browsed = os.path.join(self.tmp_dir, 'browsed')
        os.makedirs(browsed)
        prefs['store recent file info'] = True
        prefs['path of last browsed in filechooser'] = browsed
        self.assertEqual(browsed, self._reopened_in())

    def test_without_a_file_history_it_opens_in_the_home_folder(self):
        """A folder remembered before the history was turned off is
        not where it opens either."""
        browsed = os.path.join(self.tmp_dir, 'browsed')
        os.makedirs(browsed)
        prefs['store recent file info'] = False
        prefs['path of last browsed in filechooser'] = browsed
        self.assertEqual(os.path.realpath(constants.HOME_DIR),
                         os.path.realpath(self._reopened_in()))

    def test_it_opens_on_the_file_last_chosen(self):
        prefs['store recent file info'] = True
        path = NORMAL_ZIP
        self._choose(path)
        self.assertEqual(os.path.dirname(path), self._reopened_in())
        # GTK selects the file once the folder has loaded, after the
        # folder is set: the Windows runner read it before that, once
        # in four runs.
        self.assertTrue(wait_for(
            lambda: self.dialog.filechooser.get_file() is not None))
        self.assertEqual(path, self.dialog.filechooser.get_file().get_path())

    def test_without_a_file_history_it_forgets_the_file_last_chosen(self):
        """With "Store information about recently opened files" off,
        the next chooser opened on the book chosen last, which the
        reader may have closed so as not to leave it on show."""
        prefs['store recent file info'] = False
        path = NORMAL_ZIP
        self._choose(path)
        self.assertEqual(os.path.realpath(constants.HOME_DIR),
                         os.path.realpath(self._reopened_in()))

    def test_a_file_chosen_before_the_history_was_turned_off_is_forgotten(self):
        prefs['store recent file info'] = True
        path = NORMAL_ZIP
        self._choose(path)
        prefs['store recent file info'] = False
        self.assertEqual(os.path.realpath(constants.HOME_DIR),
                         os.path.realpath(self._reopened_in()))

    def _point_on(self, widget, near_its_end=False):
        """A point of <widget>, in the chooser's coordinates, as the
        gesture that hears a double click is given it."""
        found, point = widget.compute_point(self.dialog.filechooser, Graphene.Point().init(
            widget.get_width() / 2,
            widget.get_height() - 2 if near_its_end else widget.get_height() / 2))
        self.assertTrue(found)
        return point.x, point.y

    def _row_of(self, name):
        """The row of the list that shows the file called <name>."""
        def row():
            for widget in descendants(self.dialog._listing):
                if isinstance(widget, Gtk.Inscription) and widget.get_text() == name:
                    while widget.get_css_name() != 'row':
                        widget = widget.get_parent()
                    return widget
            return None
        self.assertTrue(wait_for(row))
        return row()

    def _book_selected(self):
        """A folder with one book, which is selected, and the book."""
        path = os.path.join(self.tmp_dir, 'book.zip')
        shutil.copy(NORMAL_ZIP, path)
        self._select(path)
        return path

    def test_a_double_click_on_a_file_opens_it(self):
        chosen = []
        self.dialog.files_chosen = chosen.extend
        path = self._book_selected()
        x, y = self._point_on(self._row_of('book.zip'))
        self.dialog._activated(None, 1, x, y)
        self.assertEqual([], chosen, 'a single click opened the file')
        self.dialog._activated(None, 2, x, y)
        self.assertEqual([path], chosen)

    def test_a_double_click_anywhere_else_answers_nothing(self):
        """The gesture is on the whole chooser, so a quick double click
        on a place in the sidebar took whatever the chooser had to say
        then, and when saving wrote the page into the folder being left."""
        chosen = []
        self.dialog.files_chosen = chosen.extend
        self._book_selected()
        row = self._row_of('book.zip')
        widgets_in = list(descendants(self.dialog.filechooser))
        place = next(widget for widget in widgets_in
                     if isinstance(widget, Gtk.ListBoxRow) and widget.get_mapped())
        heading = next(widget for widget in descendants(self.dialog._listing)
                       if widget.get_css_name() == 'button')
        for name, widget, near_its_end in (('a place', place, False),
                                           ('a heading', heading, False),
                                           ('below the rows', row.get_parent(), True)):
            with self.subTest(name):
                x, y = self._point_on(widget, near_its_end)
                self.assertIsNotNone(self.dialog.filechooser.get_file())
                self.dialog._activated(None, 2, x, y)
                self.assertEqual([], chosen)

    def _choose_folder(self, folder, filter_name):
        """ What the dialog hands on when <folder> is chosen with the
        filter called <filter_name> on show. """
        chosen = []
        self.dialog.files_chosen = chosen.extend
        self._select(folder)
        # Chosen after the folder: GTK takes the filter away when
        # set_file() is given a folder.
        self.dialog.filechooser.set_filter(next(
            f for f in self.dialog.list_filters()
            if f.get_name() == filter_name))
        self.dialog.response(Response.OK)
        return chosen

    def _folder_of(self, *names):
        folder = os.path.join(self.tmp_dir, 'book')
        for name in names:
            path = os.path.join(folder, *name.split('/'))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            source = (NORMAL_ZIP
                      if name.endswith('.zip') else
                      get_testfile_path('images', '01-JPG-Indexed.jpg')
                      if name.endswith('.jpg') else
                      get_testfile_path('images', 'blue.png'))
            shutil.copy(source, path)
        return folder

    def test_a_folder_chosen_hands_on_the_files_the_filter_shows(self):
        """In order, and only those the filter on show lets through,
        where it hides the pictures that make the folder's book."""
        # Enough books that the order the folder lists them in is not
        # the natural one by chance.
        books = ['book %d.zip' % number for number in range(1, 13)]
        # The filter is one of another kind of file altogether.  One
        # image format's filter over a picture of another would not do:
        # GLib on Windows takes every type the registry calls an image
        # for any other, so a PNG filter shows a JPEG there, and "All
        # images" shows a picture with no extension.
        folder = self._folder_of(
            *reversed(books[::2] + books[1::2]), 'cover.png')
        with open(os.path.join(folder, 'notes.txt'), 'w') as notes:
            notes.write('Scanned at 600 dpi.\n')
        self.assertEqual([os.path.join(folder, name) for name in books],
                         self._choose_folder(folder, 'All archives'))

    def test_a_folder_chosen_is_handed_on_as_the_folder(self):
        """It went out as its files: a fixed list, which a page turn
        past its end did not leave for the next folder, though it did
        where the folder held one picture."""
        folder = self._folder_of('1.png', '2.png', 'notes.zip')
        self.assertEqual([folder], self._choose_folder(folder, 'All images'))
        self.assertEqual([folder], self._choose_folder(folder, 'All files'))

    def test_a_folder_of_archives_is_handed_on_as_the_folder(self):
        folder = self._folder_of('1.zip', '2.zip')
        self.assertEqual([folder], self._choose_folder(folder, 'All files'))
        self.assertEqual([folder],
                         self._choose_folder(folder, 'All archives'))
        self.assertEqual([], self._choose_folder(folder, 'All images'))

    def test_a_folder_that_holds_only_folders_opens_with_them(self):
        """Nothing was handed on, and nothing opened."""
        folder = self._folder_of('Vol 1/1.png', 'Vol 2/1.png')
        self.assertEqual([], self._choose_folder(folder, 'All images'))
        prefs['open folder tree as one book'] = True
        self.assertEqual([folder], self._choose_folder(folder, 'All images'))

    def test_a_folder_chosen_opens_and_walks_on(self):
        folder = self._folder_of('1.png', '2.png')
        beside = os.path.join(self.tmp_dir, 'book 2')
        os.makedirs(beside)
        shutil.copy(get_testfile_path('images', 'blue.png'),
                    os.path.join(beside, '1.png'))
        self._select(folder)
        self.dialog.response(Response.OK)
        handler = self.window.filehandler
        self.wait_for_pages(2)
        self.assertTrue(handler.open_next_directory())
        self.assertTrue(wait_for(
            lambda: self.window.imagehandler.get_image_files()
            == [os.path.join(beside, '1.png')]))

    def test_a_selected_file_is_previewed(self):
        # The thumbnail arrives on a worker thread, and the callback that
        # takes it used to ask the chooser what was being previewed with
        # an API GTK4 had removed, so it never arrived at all.
        path = get_testfile_path('images', 'blue.png')
        self._select(path, ask=False)
        wait_for(lambda: self.dialog._preview_image.get_paintable() is not None)
        self.assertIsNotNone(self.dialog._preview_image.get_paintable(),
                             'the preview never appeared')
        self.assertEqual(self.dialog._namelabel.get_text(), 'blue.png')
        self.assertTrue(self.dialog._sizelabel.get_text(),
                        'the preview says no file size')

    def test_a_books_preview_is_done_with_its_folders_for_the_test_to_go(self):
        """The preview of a book unpacks it into temporary folders, which
        lie in the test's own directory, and removes them from threads of
        its own.  Python 3.12's shutil.rmtree() raises FileNotFoundError
        for an entry such a thread removed first, as it did on CI for a
        test that closed its chooser with such a preview under way."""
        real = archive_tools.get_recursive_archive_handler
        unpacking = []
        release = threading.Event()
        self.addCleanup(release.set)

        def slow(*args, **kwargs):
            unpacking.append(args)
            release.wait(10)
            return real(*args, **kwargs)

        self.dialog._stop_previewing()
        self.dialog._previewed = NORMAL_ZIP
        with unittest.mock.patch.object(
                archive_tools, 'get_recursive_archive_handler', slow):
            self.dialog._update_preview()
            self.assertTrue(wait_for(lambda: unpacking, seconds=10),
                            'the preview did not unpack the book')
            timer = threading.Timer(0.1, release.set)
            timer.start()
            wait_for_deletions()
            timer.join()
        self.assertEqual(
            [], glob.glob(os.path.join(tempfile.gettempdir(), 'mcomix_*')))

    def test_choosing_a_folder_after_a_file_clears_the_preview(self):
        """Driven through what the selection poll calls rather than
        through the chooser: GTK 4.14's chooser, handed a folder by
        set_file(), put up a dialog of its own."""
        self.dialog._stop_previewing()
        self.dialog._previewed = get_testfile_path('images', 'blue.png')
        self.dialog._update_preview()
        self.assertTrue(wait_for(
            lambda: self.dialog._preview_image.get_paintable() is not None))
        self.dialog._previewed = get_testfile_path('archives')
        self.dialog._update_preview()
        self.assertIsNone(self.dialog._preview_image.get_paintable(),
                          'the file stayed previewed')
        self.assertEqual(('', '', ''),
                         (self.dialog._namelabel.get_text(),
                          self.dialog._sizelabel.get_text(),
                          self.dialog._detailslabel.get_text()))

    def test_a_folder_is_previewed_by_its_first_picture(self):
        """A folder opens as a book of its pictures, and the preview
        stayed empty for it.  Driven through what the selection poll
        calls, as the test above is."""
        folder = self._unlisted_folder('book')
        shutil.copy(get_testfile_path('images', '01-JPG-Indexed.jpg'),
                    os.path.join(folder, '1.jpg'))
        shutil.copy(get_testfile_path('images', 'blue.png'),
                    os.path.join(folder, '2.png'))
        self.dialog._stop_previewing()
        self.dialog._previewed = folder
        self.dialog._update_preview()
        self.assertTrue(wait_for(
            lambda: self.dialog._namelabel.get_text() == 'book', seconds=10))
        paintable = self.dialog._preview_image.get_paintable()
        self.assertIsNotNone(paintable)
        # 1.jpg is a single pixel, framed; 2.png is 100 pixels wide.
        self.assertLess(paintable.get_intrinsic_width(), 10)
        self.assertEqual(('', '2 pages'),
                         (self.dialog._sizelabel.get_text(),
                          self.dialog._detailslabel.get_text()))

    def test_a_folder_left_before_its_preview_came_is_not_shown(self):
        folder = self._unlisted_folder('book')
        shutil.copy(get_testfile_path('images', 'blue.png'),
                    os.path.join(folder, '1.png'))
        self.dialog._stop_previewing()
        self.dialog._previewed = folder
        self.dialog._update_preview()
        self.dialog._previewed = None
        self.dialog._update_preview()
        # The folder's thread hands its cover over through the idle
        # queue: once it has ended, one turn of the main loop shows
        # whatever it found.
        for thread in threading.enumerate():
            if thread.name.endswith('-preview-folder'):
                thread.join(10)
        pump()
        self.assertEqual('', self.dialog._namelabel.get_text())
        self.assertIsNone(self.dialog._preview_image.get_paintable())

    def test_a_file_gone_before_its_preview_came_is_shown_with_no_size(self):
        path = os.path.join(self.tmp_dir, 'gone.png')
        self.dialog._stop_previewing()
        self.dialog._previewed = path
        self.dialog._preview_thumbnail_finished(
            path, image_tools.missing_image_icon(16, 16))
        self.assertEqual('gone.png', self.dialog._namelabel.get_text())
        self.assertEqual('', self.dialog._sizelabel.get_text())

    def test_what_is_found_out_about_a_file_no_longer_previewed_is_dropped(self):
        path = get_testfile_path('images', 'blue.png')
        self.dialog._stop_previewing()
        self.dialog._previewed = get_testfile_path('images', 'red.png')
        self.dialog._details_found(path, '100 x 100')
        self.assertIsNone(self.dialog._details)
        self.assertEqual('', self.dialog._detailslabel.get_text())

    def test_a_picture_is_previewed_turned_as_it_is_shown(self):
        """The picture is 210 pixels wide and 297 high, and its Exif
        data turns it a quarter when it is read; the preview showed it
        as it is stored."""
        prefs['auto rotate from exif'] = True
        path = get_testfile_path('images', 'landscape-exif-270-rotation.jpg')
        self._select(path)
        wait_for(lambda: self.dialog._preview_image.get_paintable() is not None)
        paintable = self.dialog._preview_image.get_paintable()
        self.assertIsNotNone(paintable, 'the preview never appeared')
        self.assertGreater(paintable.get_intrinsic_width(),
                           paintable.get_intrinsic_height())
    def test_a_file_that_will_not_load_is_previewed_as_one(self):
        """A picture or a book whose thumbnail could not be made left
        the preview empty, with no name under it, as though nothing
        were selected, while the library and the thumbnail bar show the
        picture that says the image would not load."""
        folder = self._unlisted_folder('damaged')
        broken = {'broken.jpg': b'not an image',
                  'broken.cbz': b'PK\x03\x04garbage'}
        for name, body in broken.items():
            with open(os.path.join(folder, name), 'wb') as damaged:
                damaged.write(body)
        for name in broken:
            with self.subTest(name):
                path = os.path.join(folder, name)
                self.dialog._preview_image.set_paintable(None)
                self._select(path)
                self.assertTrue(wait_for(
                    lambda: self.dialog._namelabel.get_text() == name))
                paintable = self.dialog._preview_image.get_paintable()
                self.assertIsNotNone(paintable, 'the preview stayed empty')
                self.assertEqual(self.dialog._namelabel.get_text(), name)

    def test_the_preview_writes_the_size_as_the_list_beside_it_does(self):
        """GTK's list of files says "1.0 MB" of a file of a million
        bytes, and the preview under it said "976.6 KiB"."""
        path = os.path.join(self._unlisted_folder('sized'), 'million.cbz')
        with open(path, 'wb') as book:
            book.write(b'PK\x03\x04'.ljust(1000000, b'\x00'))
        self._select(path)
        wait_for(lambda: self.dialog._namelabel.get_text() == 'million.cbz',
                 seconds=10)
        # GLib.format_size() is what GtkFileChooserWidget writes the
        # sizes in its list with.
        self.assertEqual(GLib.format_size(1000000),
                         self.dialog._sizelabel.get_text())

    def test_under_the_preview_a_picture_says_its_size_in_pixels(self):
        path = get_testfile_path('images', 'blue.png')
        self._select(path)
        self.assertTrue(wait_for(
            lambda: self.dialog._detailslabel.get_text() == '100x100 px',
            seconds=10), repr(self.dialog._detailslabel.get_text()))


class _Library(Gtk.Window):

    """The library window, as far as its file chooser asks."""

    #: The collection the library is showing.
    SHOWN = 7

    def __init__(self):
        super().__init__()
        self.added = []
        self.collection_area = types.SimpleNamespace(
            get_current_collection=lambda: self.SHOWN)

    def add_books(self, paths, collection):
        self.added.append((paths, collection))


class LibraryFileChooserTest(MainWindowLaterTest):

    def setUp(self):
        super().setUp()
        self.open_main_window()
        self.library = _Library()
        pump()
        self._module = file_chooser_library_dialog

    def tearDown(self):
        self._module.close_library_filechooser_dialog()
        self.library.destroy()
        super().tearDown()

    def _open(self):
        self._module.open_library_filechooser_dialog(self.library)
        pump()
        return self._module._library_filechooser_dialog

    def test_takes_no_filter_out_of_the_chooser(self):
        """GTK 4.22's remove_filter() frees the filter it takes out while
        the chooser's own list and PyGObject still refer to it; the
        chooser took out "All files", and the next garbage collection
        crashed MComix with a segmentation fault."""
        with unittest.mock.patch.object(Gtk.FileChooserWidget,
                                        'remove_filter') as remove:
            self._open()
        remove.assert_not_called()

    def test_all_files_is_not_offered(self):
        names = [f.get_name() for f in self._open().list_filters()]
        self.assertEqual(names[0], 'All archives')
        self.assertNotIn('All files', names)

    def test_it_opens_on_all_archives(self):
        self.assertEqual(self._open().filechooser.get_filter().get_name(),
                         'All archives')

    def test_a_remembered_filter_it_does_not_have_opens_all_archives(self):
        for remembered in (0, 999):
            prefs['last filter in library filechooser'] = remembered
            self.assertEqual(
                self._open().filechooser.get_filter().get_name(),
                'All archives')
            self._module.close_library_filechooser_dialog()
            pump()

    def test_books_go_into_the_collection_on_show(self):
        dialog = self._open()
        dialog.files_chosen(['/books/one.cbz'])
        pump()
        self.assertEqual([(['/books/one.cbz'], _Library.SHOWN)],
                         self.library.added)

    def test_the_filter_books_were_added_with_is_the_one_it_opens_on(self):
        """The index was written into the list without "All files" and
        read back from the list with it, so the chooser opened on the
        filter before the one last used - or, after "All archives", on
        "All files", which is not in the chooser at all."""
        for position in range(3):
            dialog = self._open()
            chosen = dialog.list_filters()[position]
            dialog.filechooser.set_filter(chosen)
            dialog.files_chosen(['/books/one.cbz'])
            pump()
            self.assertEqual(
                self._open().filechooser.get_filter().get_name(),
                chosen.get_name())
            self._module.close_library_filechooser_dialog()
            pump()

    def _books_in_folder(self, filter_name):
        """What adding a folder of books finds under <filter_name>."""
        folder = os.path.join(self.tmp_dir, 'books')
        os.makedirs(os.path.join(folder, 'deeper'))
        os.makedirs(os.path.join(folder, '.Trash-1000'))
        for name in ('LOUD.CBZ', 'quiet.cbz', 'rar.cbr', 'seven.CB7',
                     os.path.join('deeper', 'more.cbz'), 'notes.txt',
                     os.path.join('.Trash-1000', 'thrown-away.cbz')):
            with open(os.path.join(folder, name), 'wb') as book:
                book.write(b'PK\x03\x04')
        dialog = self._open()
        chosen, = [f for f in dialog.list_filters()
                   if f.get_name() == filter_name]
        found = dialog.collect_files_from_subdir(
            folder, chosen, dialog.should_open_recursive())
        return sorted(os.path.relpath(path, folder) for path in found)

    def test_a_folder_added_as_zip_archives_brings_its_zip_books(self):
        """Python's mimetypes, which the walk asked, reads the system's
        mime.types files; one of them here calls .cbz a RAR comic.  So
        LOUD.CBZ, whose upper-case name no "*.cbz" matched, was left
        behind, although the chooser listed it under that filter."""
        self.assertEqual(
            ['LOUD.CBZ', os.path.join('deeper', 'more.cbz'), 'quiet.cbz'],
            self._books_in_folder('ZIP archives'))

    def test_a_name_in_capitals_is_taken_where_its_type_is_not_known(self):
        """GIO on Windows has no MIME type for .cbz or .cb7, so there the
        filter's own rules decide, and "*.cbz" matched lower case only:
        the chooser and the walk over a folder both left LOUD.CBZ out."""
        dialog = self._open()
        for filter_name, name in (('ZIP archives', 'LOUD.CBZ'),
                                  ('7z archives', 'seven.CB7'),
                                  ('All archives', 'LOUD.CBZ')):
            with self.subTest(filter_name=filter_name):
                chosen, = [f for f in dialog.list_filters()
                           if f.get_name() == filter_name]
                info = Gio.FileInfo()
                info.set_display_name(name)
                info.set_content_type('application/octet-stream')
                self.assertTrue(chosen.match(info))

    def test_a_folder_added_as_rar_archives_brings_no_zip_books(self):
        self.assertEqual(['rar.cbr'],
                         self._books_in_folder('RAR archives'))

    def test_a_folder_added_as_all_archives_brings_every_book(self):
        self.assertEqual(
            ['LOUD.CBZ', os.path.join('deeper', 'more.cbz'), 'quiet.cbz',
             'rar.cbr', 'seven.CB7'],
            self._books_in_folder('All archives'))


class FileDetailsTest(MComixTest):

    """What the file chooser's preview says about a file, below its name
    and size."""

    def setUp(self):
        super().setUp()
        self.asked = refuse_passwords(self)

    def test_a_picture_gives_its_size_in_pixels(self):
        self.assertEqual('100x100 px', file_chooser_base_dialog.file_details(
            get_testfile_path('images', 'blue.png')))

    def test_a_book_gives_its_page_count_and_kind(self):
        """The four pictures, not the comment beside them."""
        self.assertEqual('4 pages, ZIP archive',
                         file_chooser_base_dialog.file_details(
                             NORMAL_ZIP))

    def test_a_book_whose_listing_is_encrypted_gives_its_kind_alone(self):
        """Its names cannot be read without the password, which the
        preview does not ask for."""
        details = file_chooser_base_dialog.file_details(
            get_testfile_path('archives', 'EncryptedHeader.7z'))
        self.assertEqual([], self.asked)
        self.assertNotIn('page', details)

    def test_an_encrypted_book_whose_names_are_readable_is_counted(self):
        """A zip wants the password for its pages but not for its names,
        and was given its kind alone, as a book with an encrypted listing
        is."""
        self.assertEqual('4 pages, ZIP archive',
                         file_chooser_base_dialog.file_details(
                             get_testfile_path('archives', 'Encrypted.zip')))
        self.assertEqual([], self.asked)

    def test_a_file_mcomix_does_not_read_gives_nothing(self):
        path = os.path.join(self.tmp_dir, 'notes.txt')
        with open(path, 'w') as notes:
            notes.write('nothing to see')
        self.assertEqual('', file_chooser_base_dialog.file_details(path))

# vim: expandtab:sw=4:ts=4

""" A window that actually starts, with its parts where they belong.

Most of the suite exercises pieces in isolation; nothing else builds the
real window, which is where a whole class of start-up regressions hides.
"""

import contextlib
import io
import datetime
import errno
import json
import os
import pickle
import shutil
import sys
import tarfile
import threading
import zipfile
import time
import unittest.mock
import warnings

from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk
from PIL import Image

from . import (MComixTest, MainWindowLaterTest, NORMAL_ZIP, children,
               close_a_main_window, copy_rar_set, descendants, drawn_page,
               encoded,
               fresh_bookmarks_store, get_testfile_path,
               held_by_another_process, hold_open, line_art_png,
               prompts_over, pump, sample_pages, visible_prompts, wait_for,
               windows_refusal)

from mcomix import archive_packer
from mcomix import bookmark_backend
from mcomix import constants
from mcomix import osd
from mcomix import page_rotations
from mcomix import page_marks
from mcomix import reading_directions
from mcomix import dialog as dialog_module
from mcomix import edit_dialog
from mcomix import file_chooser_simple_dialog as simple_chooser
from mcomix import image_tools
from mcomix import keybindings
from mcomix import layout
from mcomix import file_actions
from mcomix import file_mover
from mcomix import file_provider
from mcomix import main
from mcomix import message_dialog
from mcomix import rename_dialog
from mcomix import shrink_dialog
from mcomix import tools
from mcomix import ui
from mcomix import widgets
from mcomix import openwith
from mcomix import webp_dialog
from mcomix import preferences_dialog
from mcomix import theme
from mcomix.archive import archive_base
from mcomix.archive import password as archive_password
from mcomix.dialog import Response
from mcomix.library import backend, main_dialog
from mcomix.preferences import prefs


def _descriptors_on(path):
    """The descriptors this process holds open on the file at <path>.

    Windows moves and replaces no file that is open; Linux does both,
    so this is how a test here sees what would fail there.
    """
    wanted = os.stat(path)
    held = []
    for fd in os.listdir('/proc/self/fd'):
        try:
            found = os.stat(os.path.join('/proc/self/fd', fd))
        except OSError:
            continue
        if (found.st_dev, found.st_ino) == (wanted.st_dev, wanted.st_ino):
            held.append(fd)
    return held


def _popup_model(window):
    """The model of <window>'s right-click menu, which is built when
    the menu is first opened."""
    window.uimanager.ready_popup()
    return window.uimanager.popup.get_menu_model()


class MainWindowTest(MComixTest):

    def setUp(self):
        super().setUp()
        self.prepare_main_window()
        prefs['show toolbar'] = True
        prefs['show menubar'] = True
        self.open_main_window(open_path=NORMAL_ZIP)
        self._pump()

    def tearDown(self):
        # Only terminate_program() stops the worker threads; without it the
        # interpreter will not exit.  It leaves the window itself behind,
        # and a GTK4 toplevel that is never destroyed goes on taking part
        # in the display's layout - the next test's window came out with
        # nothing allocated to it.
        self.close_main_window(2000)
        super().tearDown()

    def _pump(self, rounds=2000):
        pump(rounds)

    def test_a_book_moved_keeps_the_password_typed_for_it(self):
        """As it keeps its marks and its place in the library: the move
        reopens it, and asked again as if it were another book."""
        handler = self.window.filehandler
        book = os.path.join(self.tmp_dir, 'Secret.zip')
        shutil.copy(get_testfile_path('archives', 'Encrypted.zip'), book)
        destination = os.path.join(self.tmp_dir, 'moved')
        os.makedirs(destination)
        asked = []

        def ask(archive, on_password):
            asked.append(archive)
            on_password('password')

        def opened():
            return (not handler.file_loading
                    and self.window.imagehandler.page_is_available())

        with unittest.mock.patch.object(archive_password, 'ask_for_password', ask):
            handler.open_file(book)
            self.assertTrue(wait_for(opened, seconds=20))
            self.window.file_actions.move_current_file(destination)
            self.assertTrue(wait_for(opened, seconds=20))
            self._pump()
        self.assertEqual(os.path.join(destination, 'Secret.zip'),
                         handler.get_path_to_base())
        self.assertEqual([book], asked)
        self.assertIsNone(archive_password.remembered(book))

    def test_a_quit_that_cannot_write_its_files_still_ends(self):
        """A full disk or a read-only home made the first write raise
        out of terminate_program(), before it closed the book or waited
        for anything: the window went and the process stayed."""
        self.assertTrue(wait_for(lambda: self.window.filehandler.file_loaded))
        refused = PermissionError(13, 'Permission denied')
        with unittest.mock.patch.object(
                self.window.filehandler, 'write_fileinfo_file',
                side_effect=refused), \
                unittest.mock.patch.object(
                    main.preferences, 'write_preferences_file',
                    side_effect=refused), \
                unittest.mock.patch.object(
                    main.bookmark_backend.BookmarksStore, 'write_bookmarks_file',
                    side_effect=refused) as bookmarks, \
                unittest.mock.patch.object(
                    main.keybindings.keybinding_manager(self.window), 'save',
                    side_effect=refused) as keys:
            self.window.terminate_program()
        bookmarks.assert_called_once_with()
        keys.assert_called_once_with()
        self.assertFalse(self.window.filehandler.file_loaded)

    def test_the_window_lets_go_of_the_focus_before_its_surface(self):
        # See DialogTest's test of the same name: the text field holding
        # the focus on Windows only stops filtering the window's
        # messages if it loses the focus while the surface is there.
        entry = Gtk.Entry()
        self.window.statusbar.append(entry)
        entry.grab_focus()
        self.assertIs(self.window.get_focus().get_parent(), entry)
        focus_when_unrealized = []
        entry.connect('unrealize', lambda _entry: focus_when_unrealized.append(
            self.window.get_focus()))
        # tearDown() destroys the window, after this test has run.
        self.addCleanup(self.assertEqual, focus_when_unrealized, [None])

    @staticmethod
    def _children(widget):
        return list(children(widget))

    def test_the_bookmark_key_is_the_keybinding_managers(self):
        """CTRL+D was a Gtk.Shortcut of the bookmarks menu's own, which the
        Shortcuts tab did not list and could not change.  It is now an
        action of the keybinding manager, and the menu shows its key."""
        self.assertTrue(wait_for(
            lambda: self.window.filehandler.file_loaded,
            seconds=10))
        store = bookmark_backend.BookmarksStore
        manager = keybindings.keybinding_manager(self.window)
        manager.execute(keybindings.parse_accelerator('<Control>d'))
        self.assertEqual(1, len(store.get_bookmarks()))
        self._pump()
        fixed = self.window.uimanager.bookmarks.model.get_item_link(
            0, 'section')
        accelerator = fixed.get_item_attribute_value(0, 'accel')
        self.assertIsNotNone(accelerator, 'the menu shows no key')
        self.assertEqual(keybindings.parse_accelerator('<Control>d'),
                         keybindings.parse_accelerator(
                             accelerator.get_string()))

    def test_pitch_black_paints_the_page_area_black(self):
        # Whatever colour the preference holds, or the picture suggests.
        prefs['colour scheme'] = theme.BLACK
        self.window.set_bg_colour([0.5, 0.5, 0.5, 1.0])
        self.assertEqual(self.window.get_bg_colour(), [0.0, 0.0, 0.0, 1.0])

    def test_the_tool_bar_has_its_buttons(self):
        buttons = [item for item in self._children(self.window.toolbar)
                   if isinstance(item, Gtk.Button)]
        self.assertTrue(buttons, 'the tool bar is empty')
        self.assertTrue(all(button.get_visible() for button in buttons),
                        'a tool bar of hidden buttons collapses to nothing')

    def test_every_tool_bar_button_answers_to_an_action(self):
        for button in self._children(self.window.toolbar):
            if not isinstance(button, Gtk.Button):
                continue
            self.assertIsNotNone(button.get_action_name(),
                                 'a tool bar button does nothing')

    def test_every_page_layout_has_its_tool_bar_button(self):
        """Double page and manga mode had one, continuous mode none."""
        actions = {button.get_action_name()
                   for button in self._children(self.window.toolbar)
                   if isinstance(button, Gtk.Button)}
        for name in ('double_page', 'manga_mode', 'continuous_mode'):
            self.assertIn(ui.Actions.PREFIX + '.' + ui._gio_name(name),
                          actions)

    def test_the_continuous_mode_icon_is_in_the_icon_theme(self):
        theme = Gtk.IconTheme.get_for_display(self.window.get_display())
        self.assertTrue(theme.has_icon('view-continuous-symbolic'))

    def test_the_slideshow_button_keeps_its_icon_while_it_changes_it(self):
        """Starting and stopping a slideshow put an icon of the default
        size, full colour rather than symbolic, in place of the tool
        bar's own: Gtk.Button.set_icon_name() replaces the button's child
        with an image of its own."""
        button = self.window.uimanager.slideshow_button
        icon = button.get_child()
        action = self.window.actiongroup.get_action('slideshow')
        for running, name in ((True, 'media-playback-stop-symbolic'),
                              (False, 'media-playback-start-symbolic')):
            action.set_active(running)
            self.assertIs(button.get_child(), icon)
            self.assertEqual(icon.get_icon_name(), name)
            self.assertEqual(icon.get_icon_size(), Gtk.IconSize.LARGE)

    def test_the_tool_bar_takes_up_room(self):
        # It was packed, and its buttons were not shown, so it came out
        # seven pixels tall and looked like it had gone.
        self.window.toolbar.set_visible(True)
        wait_for(lambda: self.window.toolbar.get_height() > 20)
        self.assertGreater(self.window.toolbar.get_height(), 20)

    def test_the_menu_bar_has_its_menus(self):
        self.assertTrue(self._children(self.window.menubar),
                        'the menu bar is empty')

    def test_the_context_menu_is_not_open_to_begin_with(self):
        # A visible Gtk.PopoverMenu is an open one: it holds an input
        # grab, so keys and clicks go nowhere, and on Wayland it is an
        # xdg_popup that GTK asks the compositor for and then waits on -
        # which held up the window for tens of seconds.
        self.assertFalse(self.window.popup.get_visible(),
                         'the context menu is open before anyone asked')
        self.assertTrue(self.window.menubar.get_visible(),
                        'the menu bar should be shown')

    def test_a_window_border_goes_around_what_it_holds(self):
        # A margin on a toplevel falls outside the part of the surface
        # it paints, so it comes out as a transparent strip along the
        # edges rather than as a border.
        window = Gtk.Window()
        child = Gtk.Box()
        window.set_child(child)
        widgets.set_border(window, 6)
        self.assertEqual(window.get_margin_top(), 0)
        self.assertEqual(window.get_margin_end(), 0)
        self.assertEqual(child.get_margin_top(), 6)
        self.assertEqual(child.get_margin_end(), 6)
        window.destroy()

    def test_a_resized_canvas_says_so(self):
        # A window's default size is what it asked for rather than what
        # it was given, so watching that missed every resize the
        # compositor made and the pages kept their old scale.
        canvas = self.window.page_area
        resized = []
        canvas.connect('resized', lambda *args: resized.append(1))
        canvas.allocate(max(1, canvas.get_width() - 120),
                        max(1, canvas.get_height() - 80), -1, None)
        wait_for(lambda: bool(resized), seconds=3)
        self.assertTrue(resized, 'a resized canvas said nothing')

    def test_being_told_of_a_resize_redraws_the_pages(self):
        drawn = []
        self.window.draw_image = lambda *a, **k: drawn.append(1)
        self.window.event_handler.resize_event(self.window.page_area)
        self.assertTrue(drawn, 'a resize did not redraw the pages')

    def test_hiding_a_toggle_widget_goes_through_its_own_set_visible(self):
        """Gtk.Widget.show() and hide() reach the same C function that
        Gtk.Widget.set_visible() does, but without passing through a
        Python override of it. ThumbnailSidebar has such an override, and
        that is where the thumbnail thread is started and stopped, so a
        sidebar hidden with hide() went on updating."""
        sidebar = self.window.thumbnailsidebar
        # _should_toggle_be_visible() holds the sidebar back until the
        # archive has pages, and that happens on a worker thread. Without
        # waiting for it the sidebar never appears, and then hiding it is
        # not a change of visibility at all - which passes for the wrong
        # reason before the fix and fails for the wrong reason after it.
        self.assertTrue(
            wait_for(lambda: self.window.filehandler.file_loaded
                     and self.window.imagehandler.get_number_of_pages() > 0),
            'the test archive never finished loading')
        prefs['show thumbnails'] = True
        self.window._update_toggles_visibility()
        self._pump()
        self.assertTrue(sidebar.get_visible(), 'the sidebar never appeared')

        seen = []
        original = type(sidebar).set_visible
        type(sidebar).set_visible = lambda widget, visible: (
            seen.append(visible), original(widget, visible))[1]
        try:
            prefs['show thumbnails'] = False
            self.window._update_toggles_visibility()
            self._pump()
        finally:
            type(sidebar).set_visible = original
        self.assertEqual([False], seen,
                         'the sidebar was hidden behind its own back')
        self.assertFalse(sidebar.get_visible())

    def test_minimizing_the_window_does_not_raise(self):
        """The View menu and a keybinding both reach MainWindow.minimize().

        It called self.iconify(), which is what GTK3 named this; GTK4
        renamed it to minimize() and MainWindow.minimize() shadows that,
        so the working call was hidden behind a broken one.
        """
        self.assertFalse(hasattr(Gtk.Window, 'iconify'),
                         'GTK grew iconify() back; this test is stale')
        # A Gio action hands its callback the action and the parameter.
        self.window.minimize(None, None)
        self._pump()

    def test_quitting_keeps_the_hide_all_preference(self):
        """Nothing unsets 'hide all' on the way out.

        terminate_program() used to clear it when a hide_all_forced flag
        was set, which is how entering fullscreen once forced the
        preference on. Nothing forces it since the toggle rework, so the
        preference is the user's alone and has to survive a quit.
        """
        prefs['hide all'] = True
        self.window.terminate_program()
        self.assertTrue(prefs['hide all'],
                        "quitting turned the user's 'hide all' off")

    def test_the_window_does_not_shadow_the_widget_size_accessor(self):
        """get_size() on the window is Gtk.Widget's, not MComix' own.

        Gtk.Widget.get_size() takes an orientation and answers with the
        allocation along it. MComix' accessor takes nothing and answers
        with a pair, so while it was called get_size() as well the GTK
        one was unreachable on the window.
        """
        self.assertEqual(self.window.get_size(Gtk.Orientation.HORIZONTAL),
                         self.window.get_width())
        self.assertEqual(self.window.get_size(Gtk.Orientation.VERTICAL),
                         self.window.get_height())
        self.assertEqual(self.window.get_window_size(),
                         (self.window.get_width(), self.window.get_height()))

    def test_saving_a_page_opens_a_chooser(self):
        """It is MComix' own chooser, so it follows MComix' theme.

        A Gtk.FileDialog asks the desktop for a chooser, which is drawn
        by the file chooser portal where one is installed - another
        program, which nothing MComix states about its colours reaches.

        What the user picks is left out: the answer comes back through
        a callback that only the real chooser can fire.
        """
        target_dir = self._save_folder()
        prefs['path of last saved in filechooser'] = target_dir

        # There is nothing to save until the page has been extracted.
        handler = self.window.imagehandler
        self.assertTrue(
            wait_for(lambda: handler.get_path_to_page(
                handler.get_current_page()) is not None),
            'the first page never arrived')

        self.window.file_actions.extract_page()
        self._pump()
        dialog = self._the_save_dialog()
        try:
            self.assertIsInstance(dialog, dialog_module.Dialog,
                                  'the chooser is not one MComix paints')
            with warnings.catch_warnings():
                # Gtk.FileChooserWidget is what MComix' own chooser is
                # built around, and reading it back is deprecated with
                # the rest of the interface.
                warnings.simplefilter('ignore', DeprecationWarning)
                self.assertEqual(dialog.filechooser.get_current_name(),
                                 '01-ZIP-Normal_01-JPG-Indexed.jpg')
                # GTK asks for the folder on a thread and takes it as
                # the current one only when the answer comes back.
                self.assertTrue(wait_for(
                    lambda: widgets.chooser_folder(dialog.filechooser)
                    == target_dir), widgets.chooser_folder(
                        dialog.filechooser))
        finally:
            dialog.destroy()
            self._pump()

    def test_deleting_a_file_asks_before_it_does_and_defaults_to_cancel(self):
        """The dialog deletes a file from the disk, so Enter must answer
        it with the button that does nothing."""
        copied = os.path.join(self.tmp_dir, 'delete-me.zip')
        shutil.copyfile(NORMAL_ZIP, copied)
        self.window.filehandler.open_file(copied)
        self._pump()
        self.window.file_actions.delete()
        self._pump()
        dialogs = prompts_over(self.window)
        self.assertEqual(1, len(dialogs), 'nothing asked before deleting')
        dialog = dialogs[0]
        try:
            cancel = dialog.get_widget_for_response(dialog_module.Response.CANCEL)
            deletes = dialog.get_widget_for_response(dialog_module.Response.OK)
            self.assertIsNotNone(cancel, 'the dialog offers no way out')
            self.assertIs(dialog.get_default_widget(), cancel,
                          'Enter would delete the file')
            # Red is for what cannot be taken back; what goes to the
            # trash can be.
            self.assertTrue(deletes.has_css_class('suggested-action'),
                            'the deleting button is drawn as an ordinary one')
            self.assertFalse(deletes.has_css_class('destructive-action'))
        finally:
            # Never answered: answering it would delete the copy, and a
            # dialog left standing is answered by the next test that
            # goes looking for one.
            dialog.destroy()
            self._pump()
        self.assertTrue(os.path.isfile(copied), 'the file was deleted anyway')

    def test_the_action_says_what_the_colours_do(self):
        """The enhance dialog sets the enhancer directly, so the action
        and the enhancer can fall out of step; changing the action then
        has to bring them together rather than invert whatever the
        enhancer happened to hold."""
        action = self.window.actiongroup.get_action('invert_color')
        self.assertFalse(action.get_active())
        # What ticking "Invert colours" in the enhance dialog does.
        self.window.enhancer.invert_color = True
        action.set_active(True)
        self._pump()
        self.assertTrue(self.window.enhancer.invert_color,
                        'the action says inverted and the pages are not')
        self.assertTrue(prefs['invert color'])
        action.set_active(False)
        self._pump()
        self.assertFalse(self.window.enhancer.invert_color)
        self.assertFalse(prefs['invert color'])

    def test_asking_for_fullscreen_leaves_the_menu_item_usable(self):
        """change_fullscreen() used to make the item insensitive and rely
        on notify::fullscreened to put it back.  Nothing else re-enables
        it - 'fullscreen' is not one of the toggle actions
        update_toggles_sensitivity() walks - so wherever the request is
        not granted, the item stayed greyed out for the rest of the
        session.  Under a bare X server with no window manager, which is
        what this suite runs on, the property never changes and the
        notification never arrives at all."""
        action = self.window.actiongroup.get_action('fullscreen')
        self.assertTrue(action.get_sensitive(),
                        'the item was not usable to begin with')

        action.set_active(True)
        self._pump()

        self.assertTrue(action.get_sensitive(),
                        'asking for fullscreen greyed the item out for good')

    def test_the_size_to_go_back_to_is_never_a_fullscreen_one(self):
        """The saved size is what the window is given at the next start
        and what leaving fullscreen restores, so recording the screen it
        was filling would make fullscreen permanent.  close_program()
        knew that and asked; save_window_geometry() now knows it itself,
        for every caller."""
        # A size no window can really be, so that the assertion cannot
        # pass by happening to match the window this test was given.
        prefs['window width'] = -1
        prefs['window height'] = -1
        with unittest.mock.patch.object(type(self.window), 'is_fullscreen',
                                        return_value=True):
            self.window.save_window_geometry()

        self.assertEqual((-1, -1),
                         (prefs['window width'], prefs['window height']))

    def test_the_size_is_saved_when_the_window_is_not_fullscreen(self):
        prefs['window width'] = -1
        prefs['window height'] = -1
        self.window.save_window_geometry()

        self.assertEqual(self.window.get_window_size(),
                         (prefs['window width'], prefs['window height']))

    # -- Filling the screen and hiding everything --------------------------

    _TOGGLES = ('menubar', 'scrollbar', 'statusbar', 'thumbnails', 'toolbar')

    def _toggles_usable(self):
        return {name: self.window.actiongroup.get_action(name).get_sensitive()
                for name in self._TOGGLES}

    def _state_changes_to(self, fullscreen):
        """Tell the window it has filled the screen, or stopped, as the
        notification from the window manager does; the bare X server
        the suite runs on has none to grant the request."""
        with unittest.mock.patch.object(type(self.window), 'is_fullscreen',
                                        return_value=fullscreen):
            self.window.event_handler.window_state_event(self.window, None)

    def _popup_labels(self):
        """The labels the right-click menu shows, opened over the page."""
        hold_open(self.window.popup)
        # A click into a window that had lost the focus only raises it.
        self.window.was_out_of_focus = False
        self.window.event_handler.mouse_press_event(
            self._Click(3), 1, 10, 10)
        self._pump()
        try:
            popup = self.window.popup
            return [widget.get_text()
                    for widget in (popup, *descendants(popup))
                    if isinstance(widget, Gtk.Label) and widget.is_drawable()]
        finally:
            self.window.popup.popdown()
            self._pump()

    def test_the_title_page_toggle_is_half_of_the_preference(self):
        """Books disagree about whether the cover stands alone, and the
        preferences dialog was the only way to change it (upstream
        feature request 132): the View menu's toggle sets and clears the
        title page half of "Show only one page where appropriate" and
        leaves the wide-page half as it is."""
        key = 'virtual double page for fitting images'
        toggle = self.window.actiongroup.get_action('title_page_alone')
        prefs[key] = constants.SHOW_DOUBLE_AS_ONE_WIDE
        toggle.show_active(False)
        with unittest.mock.patch.object(self.window, 'draw_image') as drawn:
            toggle.set_active(True)
        self.assertEqual(constants.SHOW_DOUBLE_AS_ONE_TITLE
                         | constants.SHOW_DOUBLE_AS_ONE_WIDE, prefs[key])
        drawn.assert_called_once_with()
        toggle.set_active(False)
        self.assertEqual(constants.SHOW_DOUBLE_AS_ONE_WIDE, prefs[key])

    def test_the_title_page_toggle_follows_the_preferences_dialog(self):
        toggle = self.window.actiongroup.get_action('title_page_alone')
        toggle.show_active(False)
        preferences_dialog.open_dialog(None, self.window)
        self._pump()
        try:
            dialog = preferences_dialog._dialog
            chooser = unittest.mock.Mock()
            chooser.get_value.return_value = constants.SHOW_DOUBLE_AS_ONE_TITLE
            dialog._double_page_changed_cb(chooser)
            self.assertTrue(toggle.get_active())
        finally:
            preferences_dialog._close_dialog()
            self._pump()

    def test_the_menu_offers_a_way_out_of_fullscreen_only_there(self):
        """The only way out with the mouse was View, two levels down in
        the right-click menu (upstream feature requests 86 and 135)."""
        leave = self.window.actiongroup.get_action('leave_fullscreen')
        self.assertFalse(leave.get_sensitive())
        self.assertNotIn('Leave fullscreen', self._popup_labels())

        self._state_changes_to(True)
        self.assertTrue(leave.get_sensitive())
        self.assertIn('Leave fullscreen', self._popup_labels())

        fullscreen = self.window.actiongroup.get_action('fullscreen')
        fullscreen.show_active(True)
        with unittest.mock.patch.object(self.window, 'unfullscreen') as out:
            leave.activate()
            self._pump()
        out.assert_called_once_with()
        self.assertFalse(fullscreen.get_active())

        self._state_changes_to(False)
        self.assertFalse(leave.get_sensitive())

    def test_hide_all_leaves_the_bars_it_hides_unusable(self):
        """Hidden by "hide all", a bar's own item could not show it, so
        each is greyed out until "hide all" is turned off again."""
        hide_all = self.window.actiongroup.get_action('hide_all')
        hide_all.set_active(True)
        self._pump()
        self.assertEqual({name: False for name in self._TOGGLES},
                         self._toggles_usable())
        hide_all.set_active(False)
        self._pump()
        self.assertEqual({name: True for name in self._TOGGLES},
                         self._toggles_usable())

    def test_filling_the_screen_hides_all_where_that_is_asked_for(self):
        prefs['hide all in fullscreen'] = True
        with unittest.mock.patch.object(self.window, 'draw_image') as drawn:
            self._state_changes_to(True)
        self.assertTrue(self.window.was_fullscreen)
        self.assertEqual({name: False for name in self._TOGGLES},
                         self._toggles_usable())
        drawn.assert_called_once_with()
        drawn = self._draws_on_going_back(restored=False)
        self.assertFalse(self.window.was_fullscreen)
        self.assertEqual({name: True for name in self._TOGGLES},
                         self._toggles_usable())
        # The size it went back to is the size it had, so there is no
        # resize to redraw it.
        self.assertEqual([unittest.mock.call()], drawn)

    def _draws_on_going_back(self, restored):
        """Leave fullscreen, with restore_window_geometry() answering
        <restored>, and return the redraws asked for once the windowing
        system had finished putting the window back.

        Only those: in the same turns of the main loop a page the
        extractor hands over late is redrawn, and so is a page area the
        returning bars made smaller, and how many of those land there
        depends on how fast the machine is (the Windows runner met both).
        """
        drawn = []
        ran = []
        idle = self.window._restore_geometry_idle

        def counted():
            before = len(self.window.draw_image.call_args_list)
            try:
                return idle()
            finally:
                ran.append(True)
                drawn.extend(self.window.draw_image.call_args_list[before:])

        with unittest.mock.patch.object(
                self.window, 'restore_window_geometry',
                return_value=restored), \
                unittest.mock.patch.object(self.window, 'draw_image'), \
                unittest.mock.patch.object(
                    self.window, '_restore_geometry_idle', counted):
            self._state_changes_to(False)
            self._pump()
        self.assertEqual([True], ran, 'the size was never given back')
        return drawn

    def _bars_shown(self, fullscreen):
        """Which of the menu bar, the status bar and the tool bar the
        window shows, in fullscreen or out of it."""
        with unittest.mock.patch.object(type(self.window), 'is_fullscreen',
                                        return_value=fullscreen):
            self.window._update_toggles_visibility()
        return {'menubar': self.window.menubar.get_visible(),
                'statusbar': self.window.statusbar.get_visible(),
                'toolbar': self.window.toolbar.get_visible()}

    def test_in_fullscreen_the_bars_follow_hide_all_in_fullscreen(self):
        """"Hide all" is the answer outside fullscreen only; inside
        it, "hide all in fullscreen" is."""
        for preference in ('show menubar', 'show statusbar', 'show toolbar'):
            prefs[preference] = True
        shown = {'menubar': True, 'statusbar': True, 'toolbar': True}
        hidden = {'menubar': False, 'statusbar': False, 'toolbar': False}
        prefs['hide all'] = True
        prefs['hide all in fullscreen'] = False
        self.assertEqual(hidden, self._bars_shown(False))
        self.assertEqual(shown, self._bars_shown(True))
        prefs['hide all'] = False
        prefs['hide all in fullscreen'] = True
        self.assertEqual(shown, self._bars_shown(False))
        self.assertEqual(hidden, self._bars_shown(True))

    def test_going_back_to_a_new_size_leaves_the_redraw_to_the_resize(self):
        self._state_changes_to(True)
        self.assertEqual([], self._draws_on_going_back(restored=True))

    def test_going_back_waits_for_the_windowing_system_to_finish(self):
        """On Windows the notification that fullscreen has ended comes
        from inside GDK's unfullscreen, before the window is maximized
        again, and a maximize() asked for from there crashed MComix on
        Windows 11.  The size is given back once the main loop turns."""
        self._state_changes_to(True)
        with unittest.mock.patch.object(
                self.window, 'restore_window_geometry',
                return_value=True) as restored:
            self._state_changes_to(False)
            restored.assert_not_called()
            self._pump()
            restored.assert_called_once_with()

    def test_fullscreen_again_before_the_size_is_given_back_keeps_it(self):
        """Back in fullscreen before the idle ran, the window is not
        resized out from under it."""
        self._state_changes_to(True)
        with unittest.mock.patch.object(
                self.window, 'restore_window_geometry',
                return_value=True) as restored:
            self._state_changes_to(False)
            with unittest.mock.patch.object(type(self.window),
                                            'is_fullscreen',
                                            return_value=True):
                self._pump()
        restored.assert_not_called()

    def test_a_notification_that_changes_nothing_is_let_pass(self):
        """Both notify::fullscreened and notify::maximized arrive, and
        the second finds the change already dealt with."""
        self._state_changes_to(True)
        with unittest.mock.patch.object(self.window, 'draw_image') as drawn:
            self._state_changes_to(True)
        drawn.assert_not_called()
        self._state_changes_to(False)

    def test_save_and_quit_keeps_the_window_size(self):
        """It is the entry that promises to put the reader back where
        they were, and it went straight to terminate_program(), which
        writes the configuration files without asking the window how
        large it is.  Plain Quit and the window's own close button both
        go through close_program(), which does ask."""
        prefs['window width'] = -1
        prefs['window height'] = -1
        with unittest.mock.patch.object(type(self.window),
                                        'terminate_program'):
            self.window.save_and_terminate_program()

        self.assertEqual(self.window.get_window_size(),
                         (prefs['window width'], prefs['window height']))
        self.assertTrue(prefs['previous quit was quit and save'],
                        'the preference the next start reads was not set')

    def test_showing_a_toggle_as_on_does_not_run_it(self):
        """What the start-up sync needs: the state moves, the colours
        are left alone because they are already what it says."""
        action = self.window.actiongroup.get_action('invert_color')
        action.show_active(True)
        self._pump()
        self.assertTrue(action.get_active())
        self.assertFalse(self.window.enhancer.invert_color,
                         'showing the state inverted the pages as well')

    @staticmethod
    def _save_folder():
        """A folder to save pages into, made under the data directory."""
        target_dir = os.path.join(constants.DATA_DIR, 'saved')
        os.makedirs(target_dir, exist_ok=True)
        return target_dir

    def _the_save_dialog(self):
        """The one save chooser this window has open."""
        dialogs = self._save_dialogs()
        self.assertEqual(1, len(dialogs), 'no save dialog was opened')
        return dialogs[0]

    def _save_dialogs(self):
        """Every save chooser this window has standing open.

        Whose it is matters: the suite is sharded, and a chooser
        another test left on screen is a toplevel like any other.
        """
        return [window for window in Gtk.Window.list_toplevels()
                if isinstance(window, simple_chooser.SimpleFileChooserDialog)
                and window.get_transient_for() is self.window]

    def test_where_a_saved_page_went_is_remembered(self):
        """The folder for the next save is the one the page went into.

        It used to be read off the chooser widget, which a
        Gtk.FileDialog has none of, and which answered None whenever the
        pick was not a local folder - putting None in the preference.
        """
        target_dir = self._save_folder()
        elsewhere = os.path.join(constants.DATA_DIR, 'saved-elsewhere')
        os.makedirs(elsewhere, exist_ok=True)
        prefs['path of last saved in filechooser'] = target_dir
        prefs['store last saved in directory'] = True

        handler = self.window.imagehandler
        self.assertTrue(
            wait_for(lambda: os.path.exists(
                handler.get_path_to_page(handler.get_current_page()) or '')),
            'the first page was never extracted')
        source = handler.get_path_to_page(handler.get_current_page())

        # What Gtk.FileDialog would have called back with, had the user
        # walked out of the folder it opened in and saved there.
        target = os.path.join(elsewhere, 'page.jpg')
        self.window.file_actions._save_page_to(source, target)

        self.assertTrue(os.path.exists(target), 'the page was not written')
        self.assertEqual(prefs['path of last saved in filechooser'],
                         elsewhere)

    def _save_first_page(self, target_dir):
        """Ask to save the first page into <target_dir>, and answer with
        the one chooser that opened."""
        prefs['path of last saved in filechooser'] = target_dir
        handler = self.window.imagehandler
        # Not merely there: the extractor makes the file before it
        # writes into it, and says it is available once it is written.
        self.assertTrue(wait_for(lambda: handler.page_is_available(1)),
                        'the first page was never extracted')
        self.window.file_actions.extract_page()
        self._pump()
        dialog = self._the_save_dialog()
        self.addCleanup(dialog.destroy)
        return dialog

    def test_a_name_taken_in_the_folder_is_offered_with_a_number(self):
        target_dir = self._save_folder()
        for name in ('01-ZIP-Normal_01-JPG-Indexed.jpg',
                     '01-ZIP-Normal_01-JPG-Indexed (1).jpg'):
            with open(os.path.join(target_dir, name), 'wb'):
                pass
        dialog = self._save_first_page(target_dir)
        self.assertEqual('01-ZIP-Normal_01-JPG-Indexed (2).jpg',
                         dialog.save_name)

    def test_the_page_is_written_where_the_chooser_answers(self):
        target_dir = self._save_folder()
        dialog = self._save_first_page(target_dir)
        target = os.path.join(target_dir, 'kept.jpg')
        dialog.files_chosen([target])
        self._pump()
        self.assertEqual(
            os.path.getsize(self.window.imagehandler.get_path_to_page(1)),
            os.path.getsize(target))
        self.assertEqual([], self._save_dialogs(),
                         'the chooser was left standing')

    def test_a_save_that_was_cancelled_writes_nothing(self):
        target_dir = self._save_folder()
        dialog = self._save_first_page(target_dir)
        with unittest.mock.patch.object(
                self.window.file_actions, '_save_page_to') as saved:
            dialog.files_chosen([])
        self._pump()
        saved.assert_not_called()
        self.assertEqual([], os.listdir(target_dir))
        self.assertEqual([], self._save_dialogs(),
                         'the chooser was left standing')

    def test_the_right_click_menu_offers_to_save_a_page(self):
        """It offered every other thing the File menu does, but not the
        one that needs a page picked out - which is the one only it can
        do, since it is opened on the page it means."""
        self.assertIn('win.extract-page-popup',
                      self._menu_actions(_popup_model(self.window)))

    # -- Picking a page out, and deleting it ------------------------------

    def _pages(self):
        return list(self.window.imagehandler._image_files or [])

    def _quietly(self):
        """Delete a page without the prompt that offers to save."""
        return unittest.mock.patch.object(self.window.file_actions,
                                          'offer_to_save')

    def _remove_first_page_quietly(self):
        """Pick out the first page and remove it, with no prompt to
        save."""
        self.window.select_page(1)
        with self._quietly():
            self.window.file_actions.delete_page()
        self._pump()

    def _remove_second_page(self):
        """Once the book is listed, pick out page 2 and remove it, and
        let the prompt that offers to save come up."""
        self._ready()
        self.window.select_page(2)
        self.window.file_actions.delete_page()
        self._pump()

    def _swap_the_first_two(self):
        """Swap pages 1 and 2, with no prompt to save."""
        with self._quietly():
            self.assertTrue(self.window.file_actions.swap_pages(1, 2))

    def _destination(self):
        """A folder of the test's own to move a book into."""
        destination = os.path.join(self.tmp_dir, 'destination')
        os.makedirs(destination)
        return destination

    def _first_page_out(self):
        """Wait, once the book is ready, for page 1 to be out of the
        archive, and return its path.  The listing says the page is
        there before the extractor has written the file: a save without
        the wait failed about one run in eight."""
        self._ready()
        self.assertTrue(
            wait_for(lambda: self.window.imagehandler.page_is_available(1),
                     seconds=20),
            'page 1 never came out of the archive')
        return self.window.imagehandler.get_path_to_page(1)

    def _deleted_movable_book(self):
        """Delete a book of the test's own as a confirmed Delete does,
        and return the path it had."""
        source = self._movable_book()
        self.window.file_actions._delete_answered(Response.OK, source)
        self._pump()
        self.assertFalse(os.path.exists(source))
        return source

    def _double_click_watching_fullscreen(self):
        """Double-click the ready book's page, and return the stand-in
        for the fullscreen action's activate(), which saw it."""
        self._ready()
        fullscreen = self.window.actiongroup.get_action('fullscreen')
        with unittest.mock.patch.object(fullscreen, 'activate') as activate:
            self._double_click()
        return activate

    def _dragged_to(self, state, x, y):
        """Move the pointer to (x, y) with <state> held, and return each
        (dx, dy) the view was scrolled by."""
        scrolled = []
        with unittest.mock.patch.object(
                self.window, 'scroll',
                side_effect=lambda dx, dy: scrolled.append((dx, dy))):
            self.window.event_handler.mouse_move_event(
                self._Motion(state), x, y)
        return scrolled

    def _prompts_closed_afterwards(self):
        """The message dialogs over the window, each destroyed once the
        test is done."""
        dialogs = prompts_over(self.window)
        self.addCleanup(self._pump)
        for dialog in dialogs:
            self.addCleanup(dialog.destroy)
        return dialogs

    def _ready(self):
        """Wait until the book has been listed, and say what it holds."""
        self.assertTrue(
            wait_for(lambda: self.window.imagehandler
                     .get_number_of_pages() > 2, seconds=20),
            'the fixture archive never listed its pages')
        return self._pages()

    def _open_a_copy(self):
        """Open a copy of the fixture archive, Book.cbz in the test's
        folder, and return its path once its pages are listed."""
        source = os.path.join(self.tmp_dir, 'Book.cbz')
        shutil.copy(NORMAL_ZIP, source)
        self.window.filehandler.open_file(source)
        self.assertTrue(
            wait_for(lambda: self.window.imagehandler
                     .get_number_of_pages() > 2, seconds=20),
            'the copied archive never listed its pages')
        return source

    def _selected_images(self):
        """The page widgets drawn with the picked-out outline."""
        return [index for index, image in enumerate(self.window.images)
                if image.has_css_class(self.window._SELECTED_CLASS)]

    def test_no_page_is_picked_out_to_begin_with(self):
        self.assertEqual(self.window.selected_pages, set())
        self.assertEqual(self._selected_images(), [])

    def test_picking_a_page_out_outlines_the_widget_showing_it(self):
        self._ready()
        self.window.select_page(1)
        self.assertEqual(self.window.selected_pages, {1})
        self.assertEqual(self._selected_images(), [0])

    def test_picking_out_the_page_already_picked_out_puts_it_back(self):
        """The way out of a selection made by mistake."""
        self._ready()
        self.window.select_page(1)
        self.window.select_page(1)
        self.assertEqual(self.window.selected_pages, set())
        self.assertEqual(self._selected_images(), [])

    def test_a_page_that_is_not_there_is_not_picked_out(self):
        self.window.select_page(999)
        self.assertEqual(self.window.selected_pages, set())

    def test_more_than_one_page_can_be_picked_out(self):
        """The point of picking pages out while reading is to gather
        them up and deal with them together at the end."""
        self._ready()
        self.window.select_page(1)
        self.window.select_page(3)
        self.assertEqual(self.window.selected_pages, {1, 3})

    def test_the_menu_puts_back_every_page_picked_out(self):
        """Only a second CTRL and click on each page put it back, one
        page at a time."""
        self._ready()
        self.window.select_page(1)
        self.window.select_page(3)
        action = self.window.actiongroup.get_action('unpick_pages')
        self.assertTrue(action.get_sensitive())
        action.activate()
        self.assertEqual(self.window.selected_pages, set())
        self.assertEqual(self._selected_images(), [])

    def test_escape_leaves_fullscreen(self):
        fullscreen = self.window.actiongroup.get_action('fullscreen')
        fullscreen.set_active(True)
        keybindings.keybinding_manager(self.window).execute(
            keybindings.parse_accelerator('Escape'))
        self.assertFalse(fullscreen.get_active())

    def test_a_number_key_runs_that_command_of_open_with(self):
        """Counted over the commands alone: a separator is no command a
        key could run."""
        prefs['openwith commands'] = [
            ('First', 'first', '', False), ('-', '', '', False),
            ('Second', 'second', '', False)]
        with unittest.mock.patch.object(openwith.OpenWithCommand,
                                        'execute', autospec=True) as run:
            self.window.event_handler._execute_command(1)
            self.assertEqual(['Second'],
                             [call.args[0].get_label()
                              for call in run.call_args_list])
            self.window.event_handler._execute_command(2)
            self.assertEqual(1, run.call_count)

    def test_the_scroll_left_key_scrolls_left_by_the_key_step(self):
        prefs['number of pixels to scroll per key event'] = 17
        with unittest.mock.patch.object(self.window.event_handler,
                                        'scroll_with_flipping') as scrolled:
            self.window.event_handler._scroll_left()
        scrolled.assert_called_once_with(-17, 0)

    def test_turning_the_page_keeps_the_pages_picked_out(self):
        """Pages are picked out as they go by and dealt with at the end
        of the book, so a page turn cannot be what forgets them."""
        self._ready()
        self.window.select_page(1)
        self.window.set_page(2)
        self._pump()
        self.assertEqual(self.window.selected_pages, {1})
        self.assertEqual(self._selected_images(), [],
                         'a page not on screen was outlined')
        self.window.set_page(1)
        self._pump()
        self.assertEqual(self._selected_images(), [0],
                         'the page came back without its outline')

    def test_the_outline_waits_for_the_page_it_belongs_to(self):
        """The page widgets show the page turned from until the new one
        is drawn, from an idle; outlined at the turn, the last page
        picked out was outlined round the page End was pressed on."""
        self._ready()
        last = self.window.imagehandler.get_number_of_pages()
        self.window.select_page(last)
        self.window.select_page(1)
        self.window.last_page()
        self.assertEqual(self._selected_images(), [],
                         'the page turned from was outlined')
        self._pump()
        self.assertEqual(self._selected_images(), [0])
        self.window.first_page()
        self.assertEqual(self._selected_images(), [],
                         'the page turned from was outlined')
        self._pump()
        self.assertEqual(self._selected_images(), [0])

    def test_closing_the_book_puts_every_picked_out_page_back(self):
        self._ready()
        self.window.select_page(1)
        self.window.filehandler.close_file()
        self._pump()
        self.assertEqual(self.window.selected_pages, set())

    class _Click:

        """What a Gtk.GestureClick tells a handler about a click.

        The two handlers ask a gesture for the button and the modifiers
        and nothing else, and a Gdk.Event cannot be built from Python to
        give a real one.
        """

        def __init__(self, button, state=0):
            self._button = button
            self._state = state

        def get_current_button(self):
            return self._button

        def get_current_event_state(self):
            return self._state

        def get_widget(self):
            return None

    class _Scroll:

        """What a Gtk.EventControllerScroll tells a handler about a scroll.

        The handler asks the controller for the modifiers and nothing
        else; the deltas arrive as arguments.
        """

        def __init__(self, state=0, time=0):
            self._state = state
            self._time = time

        def get_current_event_state(self):
            return self._state

        def get_current_event_time(self):
            return self._time

    #: A motion controller tells a handler the same as a scroll one.
    _Motion = _Scroll

    def _click(self, state=0):
        """Click the middle of the first page, and say where that was."""
        boxes = self.window.layout.get_content_boxes()
        self.assertTrue(boxes, 'no page was laid out to click on')
        (left, top), (wide, high) = boxes[0].get_position(), boxes[0].get_size()
        x, y = left + wide / 2, top + high / 2
        # A click into a window that had lost the focus raises it rather
        # than reaching the page, and every test window shares one
        # display: whichever of them the display last gave the focus to,
        # this one is being clicked on purpose.
        self.window.was_out_of_focus = False
        handler = self.window.event_handler
        handler.mouse_press_event(self._Click(1), 1, x, y)
        handler.mouse_release_event(self._Click(1, state), 1, x, y)
        self._pump()
        return x, y

    def _refocus(self):
        """Take the focus from the window and give it back, as a click
        into it from another window does before the click itself."""
        self.window.lost_focus()
        self.window.gained_focus()

    def _wheel(self, delta_x, delta_y, state=0):
        self.window.event_handler.scroll_wheel_event(
            self._Scroll(state), delta_x, delta_y)
        self._pump()

    def _press(self, button):
        """Press <button> over the top left corner of the page area."""
        self.window.was_out_of_focus = False
        self.window.event_handler.mouse_press_event(
            self._Click(button), 1, 0, 0)

    def test_the_back_thumb_button_turns_back_a_page(self):
        """Button 8 is the one a mouse marks "back", and the page before
        this one is the only back a book has."""
        self._ready()
        self.window.set_page(3)
        self._pump()
        self._press(8)
        self._pump()
        self.assertEqual(2, self.window.imagehandler.get_current_page())

    def test_the_forward_thumb_button_shows_the_osd_panel(self):
        """Button 9 carries what the keybindings page documented on
        button 4 for years, which GDK never reported as a press."""
        self._ready()
        self.window.osd.clear()
        self._press(9)
        self.assertIsNotNone(self.window.osd._last_osd_rect,
                             'the OSD panel was not put on the page')
        self.window.osd.clear()

    def test_a_sideways_wheel_turn_obeys_the_flip_with_wheel_preference(self):
        """Every other wheel direction stops turning pages when the
        preference is off, and sideways has to as well."""
        self._ready()
        prefs['flip with wheel'] = False
        self._wheel(1, 0)
        self.assertEqual(self.window.imagehandler.get_current_page(), 1)
        self._wheel(-1, 0)
        self.assertEqual(self.window.imagehandler.get_current_page(), 1)

    #: What scroll_wheel_event() can dispatch to, and so what the tests
    #: below watch for.  Asserted by name rather than by what the page
    #: does, because whether a page can be scrolled at all depends on the
    #: room the window was allocated, which varies between runs.
    _WHEEL_TARGETS = ('scroll_with_flipping', '_smart_scroll_up',
                      '_smart_scroll_down', '_next_page_with_protection',
                      '_previous_page_with_protection')

    def _wheel_dispatch(self, delta_x, delta_y, state=0):
        """Return what one wheel turn reached, as (name, args) pairs."""
        handler = self.window.event_handler
        reached = []
        with contextlib.ExitStack() as patches:
            for name in self._WHEEL_TARGETS:
                patches.enter_context(unittest.mock.patch.object(
                    handler, name,
                    side_effect=lambda *args, _name=name: reached.append(
                        (_name, args)) or False))
            for name in ('manual_zoom_in', 'manual_zoom_out'):
                patches.enter_context(unittest.mock.patch.object(
                    self.window, name,
                    side_effect=lambda _name=name, **_: reached.append(
                        (_name, ()))))
            handler.scroll_wheel_event(self._Scroll(state), delta_x, delta_y)
        return reached

    def test_the_wheel_scrolls_the_page_and_turns_it_at_the_end(self):
        prefs['smart scroll'] = False
        pixels = prefs['number of pixels to scroll per mouse wheel event']
        self.assertEqual([('scroll_with_flipping', (0, pixels))],
                         self._wheel_dispatch(0, 1))
        self.assertEqual([('scroll_with_flipping', (0, -pixels))],
                         self._wheel_dispatch(0, -1))

    def test_the_wheel_scrolls_smartly_when_the_preference_says_so(self):
        prefs['smart scroll'] = True
        pixels = prefs['number of pixels to scroll per mouse wheel event']
        self.assertEqual([('_smart_scroll_down', (pixels,))],
                         self._wheel_dispatch(0, 1))
        self.assertEqual([('_smart_scroll_up', (pixels,))],
                         self._wheel_dispatch(0, -1))

    def test_a_smart_scroll_step_is_capped_by_the_wheel_or_the_percentage(self):
        """The wheel gives its pixels as the cap; the space bar gives
        none, and "smart scroll percentage" of the visible area caps it."""
        self._ready()
        handler = self.window.event_handler
        prefs['smart scroll percentage'] = 0.5
        width, height = self.window.get_visible_area_size()
        for small_step, cap in ((7, [7, 7]), (None, [0.5 * width, 0.5 * height])):
            with self.subTest(small_step=small_step), \
                    unittest.mock.patch.object(
                        self.window.layout, 'scroll_smartly',
                        return_value=0) as scrolled:
                handler._smart_scrolling(small_step, False)
            self.assertEqual(cap, scrolled.call_args.args[0])

    def _smart_steps_over_a_spread(self, steps, backwards=False):
        """What <steps> smart scrolling steps do: where the view is
        after each, or the page turn it asked for."""
        handler = self.window.event_handler
        done = []
        with unittest.mock.patch.object(handler, '_flip_page') as flipped, \
                unittest.mock.patch.object(
                    self.window, 'update_layout_position'), \
                unittest.mock.patch.object(
                    self.window, 'update_viewport_position'), \
                unittest.mock.patch.object(
                    self.window, 'displayed_page_count', return_value=2), \
                unittest.mock.patch.object(
                    self.window, 'get_visible_area_size',
                    return_value=(200, 100)):
            for _ in range(steps):
                handler._smart_scrolling(None, backwards)
                if flipped.called:
                    done.append('turn %+d' % flipped.call_args.args[0])
                    flipped.reset_mock()
                else:
                    done.append(self.window.layout.get_viewport_box()
                                .get_position()[1])
        return done

    def _spread_that_scrolls_down_only(self):
        self._ready()
        spread = layout.FiniteLayout(
            [[100, 300], [100, 300]], [False, False], (200, 100),
            constants.MANGA_ORIENTATION, 0, False,
            constants.DISTRIBUTION_AXIS, constants.ALIGNMENT_AXIS)
        spread.scroll_to_predefined((constants.SCROLL_TO_START,) * 2,
                                    constants.FIRST_INDEX)
        self.window.layout = spread
        prefs['smart scroll percentage'] = 1.0
        prefs['flip with wheel'] = True
        prefs['number of key presses before page turn'] = 3
        return self.window.event_handler

    def test_a_wide_page_alone_in_double_page_mode_counts_as_a_spread(self):
        """One picture of two facing pages is what double page mode
        shows alone, and it is read as the two pages it holds."""
        def laid_out(name):
            self.window.filehandler.open_file(
                get_testfile_path('images', name))
            self.assertTrue(wait_for(
                lambda: self.window.imagehandler.get_number_of_pages() > 2
                and os.path.basename(
                    self.window.imagehandler.get_path_to_page() or '') == name
                and not self.window._waiting_for_redraw
                and len(self.window.layout.get_content_boxes()) == 1,
                seconds=20), name)
            return self.window.layout.spread_pages

        self.assertIsNone(laid_out('landscape-no-exif.png'),
                          'read twice with one page to a view')
        self.window.actiongroup.get_action('double_page').activate()
        try:
            self.assertEqual(2, laid_out('landscape-no-exif.png'))
        finally:
            prefs['default double page'] = False

    def test_space_reads_the_second_page_of_a_spread_before_turning(self):
        """Two pages side by side that fit the window's width scroll
        down only, and the bottom of the first was followed by the next
        spread (upstream feature request 124)."""
        handler = self._spread_that_scrolls_down_only()
        handler._scroll_protection = False
        self.assertEqual([100, 200, 0, 100, 200, 'turn +1'],
                         self._smart_steps_over_a_spread(6))
        self.assertEqual([100, 0, 200, 100, 0, 'turn -1'],
                         self._smart_steps_over_a_spread(6, backwards=True))

    def test_the_wheel_waits_before_the_second_page_as_before_a_turn(self):
        handler = self._spread_that_scrolls_down_only()
        handler._scroll_protection = True
        self.assertEqual([100, 200, 200, 200, 0, 100, 200, 200, 200,
                          'turn +1'],
                         self._smart_steps_over_a_spread(10))

    def test_the_second_page_is_read_where_the_wheel_turns_no_pages(self):
        handler = self._spread_that_scrolls_down_only()
        handler._scroll_protection = False
        prefs['flip with wheel'] = False
        self.assertEqual([100, 200, 0, 100, 200, 200],
                         self._smart_steps_over_a_spread(6))

    def test_control_and_the_wheel_zooms_rather_than_scrolling(self):
        for smart in (False, True):
            prefs['smart scroll'] = smart
            self.assertEqual(
                [('manual_zoom_out', ())],
                self._wheel_dispatch(0, 1, Gdk.ModifierType.CONTROL_MASK))
            self.assertEqual(
                [('manual_zoom_in', ())],
                self._wheel_dispatch(0, -1, Gdk.ModifierType.CONTROL_MASK))

    def test_a_turn_towards_the_right_follows_how_the_book_reads(self):
        """_left_right_page_progress() is what the ALT and arrow bindings
        reach, and its docstring used to say the opposite of what it does:
        a positive count goes forward in a book read left to right, and
        back in manga mode, because the reader is asking for the page in a
        direction on screen."""
        handler = self.window.event_handler
        turned = []
        with unittest.mock.patch.object(
                handler, '_flip_page',
                side_effect=lambda pages, **kwargs: turned.append(pages)):
            for manga in (False, True):
                self.window.is_manga_mode = manga
                handler._left_right_page_progress(1)
        self.assertEqual([1, -1], turned)

    def test_ctrl_and_an_arrow_turn_one_page_the_way_the_arrow_points(self):
        """CTRL with PageDown or PageUp turns a single page in double page
        mode; with the arrows it did nothing (upstream feature request
        134).  The plain arrows turn the page the way they point, forward
        to the left in manga mode, and so do these."""
        manager = keybindings.keybinding_manager(self.window)
        handler = self.window.event_handler
        turned = []
        with unittest.mock.patch.object(
                handler, '_flip_page',
                side_effect=lambda pages, **kwargs: turned.append(
                    (pages, kwargs.get('single_step')))):
            for manga in (False, True):
                self.window.is_manga_mode = manga
                for key in ('<Control>Right', '<Control>Left'):
                    manager.execute(keybindings.parse_accelerator(key))
        self.assertEqual([(1, True), (-1, True), (-1, True), (1, True)],
                         turned)

    def test_shift_alt_and_an_arrow_turn_ten_pages_the_way_it_points(self):
        """ALT and an arrow turn the page the way the arrow points, and
        SHIFT+ALT and an arrow turned ten pages forward on Right and back
        on Left whichever way the book reads (upstream bug 57).  The
        page keys still go forward and back."""
        manager = keybindings.keybinding_manager(self.window)
        turned = []
        # The window's, not the handler's: the page keys were registered
        # with the handler's _flip_page itself, which a patch of the
        # attribute does not reach.
        with unittest.mock.patch.object(
                self.window, 'flip_page',
                side_effect=lambda pages, **kwargs: turned.append(pages)):
            for manga in (False, True):
                self.window.is_manga_mode = manga
                for key in ('<Shift><Alt>Right', '<Shift><Alt>Left',
                            '<Shift>Page_Down', '<Shift>Page_Up'):
                    manager.execute(keybindings.parse_accelerator(key))
        self.assertEqual([10, -10, 10, -10, -10, 10, 10, -10], turned)

    def test_a_sideways_turn_scrolls_across_either_way(self):
        """Sideways scrolls across, and turns the page at the side;
        which way the turn goes depends on the book, which
        scroll_with_flipping() works out."""
        pixels = prefs['number of pixels to scroll per mouse wheel event']
        for manga in (False, True):
            self.window.is_manga_mode = manga
            self.assertEqual([('scroll_with_flipping', (pixels, 0))],
                             self._wheel_dispatch(1, 0))
            self.assertEqual([('scroll_with_flipping', (-pixels, 0))],
                             self._wheel_dispatch(-1, 0))

    def test_a_diagonal_turn_is_read_as_a_vertical_one(self):
        """A wheel reporting both axes at once is the vertical one:
        read sideways, a diagonal nudge on a page that fits the window
        would turn it and jump the book about."""
        prefs['smart scroll'] = False
        pixels = prefs['number of pixels to scroll per mouse wheel event']
        self.assertEqual([('scroll_with_flipping', (0, pixels))],
                         self._wheel_dispatch(1, 1))

    def _wheel_turns(self, times):
        """How many of the wheel turns down at event <times> turned the
        page, on a page with nothing left to scroll."""
        prefs['smart scroll'] = False
        turned = []
        with unittest.mock.patch.object(
                self.window, 'flip_page',
                side_effect=lambda pages, **kwargs: turned.append(pages)), \
                unittest.mock.patch.object(self.window, 'scroll',
                                           return_value=False), \
                unittest.mock.patch.object(self.window, 'is_scrollable',
                                           return_value=False):
            for when in times:
                self.window.event_handler.scroll_wheel_event(
                    self._Scroll(time=when), 0, 1)
        return len(turned)

    def test_the_wheel_is_ignored_for_a_moment_after_it_turns_the_page(self):
        """A wheel that spins on by itself turned page after page
        (upstream bug 36)."""
        prefs['wheel pause after page turn'] = 300
        # 1000 turns, 1100 and 1299 are ignored, 1300 turns, 1350 is
        # ignored, 1700 turns.
        self.assertEqual(
            3, self._wheel_turns((1000, 1100, 1299, 1300, 1350, 1700)))

    def test_without_a_pause_every_turn_of_the_wheel_turns_the_page(self):
        prefs['wheel pause after page turn'] = 0
        self.assertEqual(4, self._wheel_turns((1000, 1001, 1002, 1003)))

    def test_a_page_that_fits_turns_on_every_notch_by_default(self):
        prefs['wheel pause after page turn'] = 0
        prefs['number of key presses before page turn'] = 3
        self.assertEqual(6, self._wheel_turns(range(1000, 1006)))

    def test_the_steps_can_be_counted_on_a_page_that_fits_as_well(self):
        """A wheel that turns several notches at a time went through a
        page that fits the window per notch (upstream bug 145)."""
        prefs['wheel pause after page turn'] = 0
        prefs['number of key presses before page turn'] = 3
        prefs['steps also when page fits'] = True
        self.assertEqual(2, self._wheel_turns(range(1000, 1006)))

    def test_the_pause_holds_across_the_event_clock_wrapping_round(self):
        prefs['wheel pause after page turn'] = 300
        self.assertEqual(1, self._wheel_turns((2**32 - 100, 50)))

    def test_a_wheel_event_that_reports_no_movement_does_nothing(self):
        self.assertEqual([], self._wheel_dispatch(0, 0))

    def test_the_wheel_is_left_alone_while_the_lens_is_held(self):
        """The middle button shows the magnifying lens, and the wheel
        belongs to whatever is under it then."""
        self.assertEqual(
            [], self._wheel_dispatch(0, 1, Gdk.ModifierType.BUTTON2_MASK))

    def test_a_sideways_wheel_turn_reads_the_other_way_in_manga_mode(self):
        self._ready()
        prefs['flip with wheel'] = True
        self.window.is_manga_mode = True
        self._wheel(-1, 0)
        self.assertEqual(self.window.imagehandler.get_current_page(), 2)

    def test_resorting_an_archive_keeps_the_page_that_was_shown(self):
        """Changing how an archive's files are sorted reopens it, and it
        came back at the same page number - which, sorted the other way,
        is another picture.  A directory's files are sorted the same
        way and came back at the picture that was shown."""
        self._ready()
        handler = self.window.imagehandler
        self.window.set_page(2)
        self._pump()
        shown = os.path.basename(handler.get_path_to_page(2))
        prefs['sort archive order'] = constants.SORT_DESCENDING
        self.window.filehandler.refresh_file()
        self.assertTrue(wait_for(
            lambda: not self.window.filehandler.file_loading
            and handler.get_number_of_pages() > 2
            and handler.page_is_available(), seconds=20))
        page = handler.get_current_page()
        self.assertEqual(shown,
                         os.path.basename(handler.get_path_to_page(page)))
        self.assertNotEqual(2, page)

    def test_the_page_a_book_was_left_on_follows_its_picture(self):
        """Where a book was left is kept by page number, and sorting the
        archive the other way made that number name another picture."""
        self._ready()
        handler = self.window.imagehandler
        filehandler = self.window.filehandler
        filehandler.last_read_page.set_enabled(True)
        path = filehandler.get_path_to_base()
        self.window.set_page(2)
        self._pump()
        shown = os.path.basename(handler.get_path_to_page(2))
        filehandler.close_file()
        self._pump()
        prefs['sort archive order'] = constants.SORT_DESCENDING
        prefs['stored dialog choices'][
            message_dialog.RememberedDialog.RESUME_FROM_LAST_READ_PAGE] = \
            Response.YES
        filehandler.open_file(path)
        self.assertTrue(wait_for(
            lambda: not filehandler.file_loading
            and handler.get_number_of_pages() > 2
            and handler.page_is_available(), seconds=20))
        page = handler.get_current_page()
        self.assertEqual(shown,
                         os.path.basename(handler.get_path_to_page(page)))

    def test_the_last_file_is_kept_with_the_file_of_its_page(self):
        """"Automatically open the last viewed file" reopened it at the
        page number, which names another picture once the archive is
        sorted the other way."""
        self._ready()
        prefs['auto load last file'] = True
        self.window.set_page(2)
        self._pump()
        self.window.terminate_program()
        self.assertEqual(2, prefs['page of last file'])
        self.assertEqual('images/02-JPG-RGB.jpg',
                         prefs['member of last file'])

    def test_the_reading_position_is_stored_once_the_pages_stop(self):
        """It was stored on closing the book and on quitting only, so a
        crash or a kill lost the session's reading (upstream feature
        request 47)."""
        prefs['auto load last file'] = True
        self._ready()
        path = self.window.imagehandler.get_real_path()
        self.window.set_page(3)
        self._pump()
        self.assertTrue(self.window._position_source.running,
                             'nothing is waiting to store the page')
        self.assertIsNone(self.window.filehandler.last_read_page
                          .get_page(path), 'stored before the pages stopped')
        self.window._keep_reading_position()
        self.assertEqual(3, self.window.filehandler.last_read_page
                         .get_page(path))
        self.assertEqual(path, prefs['path to last file'])
        self.assertEqual(3, prefs['page of last file'])

    def test_a_run_of_page_turns_waits_for_the_last(self):
        self._ready()
        self.window.set_page(2)
        self._pump()
        # A start drops the wait under way (TimerTest), so a second
        # start is the wait counted again from the second turn.
        timer = self.window._position_source
        with unittest.mock.patch.object(timer, 'start',
                                        wraps=timer.start) as started:
            self.window.set_page(3)
            self._pump()
        self.assertEqual(1, started.call_count,
                         'the second turn did not restart the wait')
        self.assertTrue(timer.running)

    def test_the_status_bar_knows_the_path_to_copy(self):
        self._ready()
        self.assertEqual(self.window.imagehandler.get_real_path(),
                         self.window.statusbar._path)

    def test_a_page_of_an_archive_is_dated_as_the_archive_records_it(self):
        """As an image viewer would date the picture: the page unpacked
        from the archive is only as old as the unpacking (upstream
        feature request 94)."""
        source = self._movable_book()
        member = self.window.filehandler.page_member(1)
        with zipfile.ZipFile(source) as archive:
            recorded = archive.getinfo(member).date_time
        self.window._update_page_information()
        self.assertEqual(time.strftime('%Y-%m-%d, %H:%M:%S', recorded + (0, 0, -1)),
                         self.window.statusbar._date)

    def test_an_archive_that_records_no_date_is_dated_by_its_file(self):
        source = self._movable_book()
        when = time.mktime((2024, 5, 6, 7, 8, 9, 0, 0, -1))
        os.utime(source, (when, when))
        with unittest.mock.patch.object(
                self.window.filehandler._extractor, 'member_date',
                return_value=None):
            self.window._update_page_information()
        self.assertEqual('2024-05-06, 07:08:09', self.window.statusbar._date)

    def test_two_pictures_of_a_folder_are_dated_each(self):
        paths = self._folder_book(2)
        for day, path in enumerate(paths, 1):
            when = time.mktime((2024, 5, day, 12, 0, 0, 0, 0, -1))
            os.utime(path, (when, when))
        self.assertEqual('2024-05-01, 12:00:00 \u00b7 2024-05-02, 12:00:00',
                         self.window._modified_status(True))
        self.window.is_manga_mode = True
        self.assertEqual('2024-05-02, 12:00:00 \u00b7 2024-05-01, 12:00:00',
                         self.window._modified_status(True))

    def test_moving_the_mouse_in_fullscreen_offers_the_way_out(self):
        """The menu bar and the tool bar are hidden there, and the
        right-click menu was the only way out for a reader holding only
        the mouse (upstream feature requests 86 and 135)."""
        self._ready()
        offer = self.window.leave_fullscreen_button
        button = offer.widget
        controller = unittest.mock.Mock()
        controller.get_current_event_state.return_value = 0
        move = self.window.event_handler.mouse_move_event
        move(controller, 10.0, 10.0)
        self.assertFalse(button.get_visible(),
                         'offered in a window, which has its tool bar')
        with unittest.mock.patch.object(self.window, 'is_fullscreen',
                                        return_value=True):
            move(controller, 11.0, 10.0)
            self.assertTrue(button.get_visible())
            # It lies over the page area and takes no keys from it.
            self.assertIs(button.get_parent(),
                          self.window.page_area.get_parent())
            self.assertFalse(button.get_focusable())
            # The pointer resting on the button keeps it.
            offer._entered(None, 1.0, 1.0)
            offer._time_up()
            self.assertTrue(button.get_visible())
            offer._left(None)
            offer._time_up()
            self.assertFalse(button.get_visible(),
                             'still there after the pointer came to rest')
            move(controller, 12.0, 10.0)
            with unittest.mock.patch.object(ui.Action, 'activate',
                                            autospec=True) as activated:
                button.emit('clicked')
            self.assertEqual(
                'win.leave-fullscreen',
                activated.call_args.args[0].detailed('win')[0])
            self.assertFalse(button.get_visible())
            move(controller, 13.0, 10.0)
            self.assertTrue(button.get_visible())
        # Back in a window, by whatever way.
        offer.update()
        self.assertFalse(button.get_visible())
        self.assertFalse(offer._timer.running, 'a timer left running')

    def test_a_motion_without_a_move_leaves_the_pointer_hidden(self):
        """A motion can reach a pointer at rest, at the point it rests on,
        once the pointer and the Leave fullscreen button have hidden
        themselves.  Answering it brought both back at once, and they
        hid and came back every two seconds (issue 73)."""
        self._ready()
        offer = self.window.leave_fullscreen_button
        cursor = self.window.cursor_handler
        controller = unittest.mock.Mock()
        controller.get_current_event_state.return_value = 0
        move = self.window.event_handler.mouse_move_event

        def hidden_pointer():
            drawn = self.window.page_area.get_cursor()
            return drawn is not None and drawn.get_name() == 'none'

        with unittest.mock.patch.object(self.window, 'is_fullscreen',
                                        return_value=True):
            move(controller, 40.0, 30.0)
            self.assertTrue(offer.widget.get_visible())
            self.assertFalse(hidden_pointer())
            # Both timers run out, as they would two seconds on.
            offer._timer.stop()
            offer._hide()
            cursor._timer.stop()
            cursor._on_timeout()
            self.assertTrue(hidden_pointer())
            move(controller, 40.0, 30.0)
            self.assertFalse(offer.widget.get_visible(),
                             'the button came back with no move')
            self.assertTrue(hidden_pointer(),
                            'the pointer came back with no move')
            self.assertFalse(cursor._timer.running)
            # A move brings both back.
            move(controller, 41.0, 30.0)
            self.assertTrue(offer.widget.get_visible())
            self.assertFalse(hidden_pointer())
            offer.update()

    def test_the_button_waits_as_long_as_the_preference_says(self):
        """The Leave fullscreen button stays as long as the pointer does,
        and for good at 0, until another delay is set."""
        self._ready()
        offer = self.window.leave_fullscreen_button
        with unittest.mock.patch.object(self.window, 'is_fullscreen',
                                        return_value=True):
            prefs['pointer hide delay'] = 0
            offer.pointer_moved()
            self.assertTrue(offer.widget.get_visible())
            self.assertFalse(offer._timer.running, 'a wait at 0')
            prefs['pointer hide delay'] = 1500
            offer.delay_changed()
            self.assertTrue(offer._timer.running,
                                 'a new delay left the button for good')
            offer.update()

    def _counter_in_fullscreen(self, wanted):
        prefs['page counter'] = wanted
        pages = len(self._ready())
        with unittest.mock.patch.object(self.window, 'is_fullscreen',
                                        return_value=True):
            self.window.set_page(3)
            self._pump()
        return pages

    def test_fullscreen_can_show_the_page_number_in_a_corner(self):
        """The status bar is hidden in fullscreen, and the OSD comes on
        Tab only (upstream feature request 81)."""
        pages = self._counter_in_fullscreen(osd.PageCounter.ALWAYS)
        self.assertEqual('3 / %d' % pages, self.window.page_counter.text())
        draw = self.window.page_area._overlays['page counter']
        draw(Gtk.Snapshot())

    def test_the_page_number_is_off_unless_asked_for(self):
        self._counter_in_fullscreen(osd.PageCounter.NEVER)
        self.assertNotIn('page counter', self.window.page_area._overlays)

    def test_the_page_number_goes_with_fullscreen(self):
        self._counter_in_fullscreen(osd.PageCounter.ALWAYS)
        with unittest.mock.patch.object(self.window, 'is_fullscreen',
                                        return_value=False):
            self.window.page_counter.update()
        self.assertNotIn('page counter', self.window.page_area._overlays)
        self.assertEqual('', self.window.page_counter.text())

    def test_the_page_number_can_go_after_a_page_turn(self):
        """As CDisplayEx shows it: on a page turn, for a few seconds
        (the comment of 2026-10-09 on upstream feature request 81)."""
        pages = self._counter_in_fullscreen(osd.PageCounter.AFTER_TURN)
        counter = self.window.page_counter
        self.assertEqual('3 / %d' % pages, counter.text())
        self.assertTrue(counter._timer.running)

        counter._hide()
        self.assertNotIn('page counter', self.window.page_area._overlays)
        self.assertEqual('', counter.text())

        # The same pages drawn again, as a zoom draws them, leave it off.
        with unittest.mock.patch.object(self.window, 'is_fullscreen',
                                        return_value=True):
            counter.update()
            self.assertEqual('', counter.text())
            self.window.set_page(4)
            self._pump()
        self.assertEqual('4 / %d' % pages, counter.text())
        self.assertTrue(counter._timer.running)

    def test_the_time_can_stand_beside_the_page_number(self):
        """Fullscreen hides the desktop's clock: the counter can carry
        the time, and one that stays puts the next minute on it."""
        prefs['page counter clock'] = True
        pages = self._counter_in_fullscreen(osd.PageCounter.ALWAYS)
        counter = self.window.page_counter
        page, now = counter.text().split('   ')
        self.assertEqual('3 / %d' % pages, page)
        self.assertRegex(now, r'^\d{1,2}:\d\d')
        self.assertTrue(counter._clock.running)
        with unittest.mock.patch.object(self.window, 'is_fullscreen',
                                        return_value=False):
            counter.update()
        self.assertFalse(counter._clock.running)

    def test_the_time_of_day_has_no_seconds(self):
        when = GLib.DateTime.new_local(2026, 12, 6, 21, 5, 42)
        self.assertIn(osd.time_of_day(when), ('21:05', '9:05 PM'))

    def test_the_page_number_stays_unless_it_is_to_go(self):
        self._counter_in_fullscreen(osd.PageCounter.ALWAYS)
        self.assertFalse(self.window.page_counter._timer.running)

    def test_leaving_fullscreen_stops_the_timer(self):
        """A timer left running would hold the window after it closed."""
        self._counter_in_fullscreen(osd.PageCounter.AFTER_TURN)
        self.window.page_counter.update()
        self.assertFalse(self.window.page_counter._timer.running)

    def test_the_animation_speed_steps_and_stops_at_its_ends(self):
        """] and [ (upstream feature request 11)."""
        shown = []
        with unittest.mock.patch.object(self.window.osd, 'show',
                                        shown.append):
            for _ in range(5):
                self.window.faster_animation()
            self.assertEqual(4.0, self.window.animation_speed)
            for _ in range(3):
                self.window.slower_animation()
        self.assertEqual(0.5, self.window.animation_speed)
        self.assertEqual([0.5, 0.5], [image._speed
                                      for image in self.window.images])
        self.assertEqual('Animation speed: 0.5\u00d7', shown[-1])

    def test_a_random_page_is_never_the_one_on_screen(self):
        """Upstream feature request 96."""
        pages = len(self._ready())
        offered = []
        with unittest.mock.patch(
                'mcomix.main.random.choice',
                side_effect=lambda choices: offered.append(choices) or choices[-1]):
            self.window.random_page()
        self._pump()
        self.assertEqual(list(range(2, pages + 1)), offered[0])
        self.assertEqual(pages, self._page())

    def test_a_random_archive_is_another_in_the_folder(self):
        """Upstream feature request 121."""
        for name in ('Earlier.cbz', 'Later.cbz'):
            shutil.copy(NORMAL_ZIP, os.path.join(self.tmp_dir, name))
        source = self._movable_book()
        offered = []
        with unittest.mock.patch(
                'mcomix.file_handler.random.choice',
                side_effect=lambda choices: offered.append(choices) or choices[0]):
            self.assertTrue(self.window.filehandler.open_random_archive())
        self._pump()
        self.assertEqual(
            sorted(os.path.join(self.tmp_dir, name)
                   for name in ('Earlier.cbz', 'Later.cbz')),
            sorted(offered[0]))
        self.assertNotEqual(source, self.window.filehandler.get_path_to_base())

    def test_no_other_archive_opens_nothing(self):
        self._movable_book()
        self.assertFalse(self.window.filehandler.open_random_archive())

    def _shuffled_folder(self):
        """The movable book and three more beside it, "Shuffle books"
        on, and random.choice() patched to take the first it is offered
        and note what that was."""
        others = []
        for name in ('a.cbz', 'b.cbz', 'c.cbz'):
            others.append(os.path.join(self.tmp_dir, name))
            shutil.copy(NORMAL_ZIP, others[-1])
        source = self._movable_book()
        self.window.actiongroup.get_action('shuffle_books').activate()
        self.assertTrue(prefs['shuffle books'])
        offered = []
        patch = unittest.mock.patch(
            'mcomix.file_handler.random.choice',
            side_effect=lambda choices: offered.append(list(choices))
            or choices[0])
        patch.start()
        self.addCleanup(patch.stop)
        return source, others, offered

    def _go(self, step):
        """Next (+1) or Previous book (-1), and the book it opened."""
        handler = self.window.filehandler
        self.assertTrue(handler.next_archive() if step > 0
                        else handler.previous_archive())
        self._ready()
        return handler.get_path_to_base()

    def test_shuffle_opens_every_other_book_once_a_round(self):
        source, others, offered = self._shuffled_folder()
        opened = [self._go(+1) for _ in others]
        self.assertEqual(sorted(others), sorted(opened))
        # Each pick was among the books this round had not opened yet.
        for picked, choices in enumerate(offered):
            self.assertEqual(len(others) - picked, len(choices))
            self.assertNotIn(source, choices)
            self.assertFalse(set(opened[:picked]) & set(choices))
        # Every book has had its turn: a new round, from the open one.
        offered.clear()
        self.assertNotEqual(opened[-1], self._go(+1))
        self.assertEqual(sorted({source, *others} - {opened[-1]}),
                         sorted(offered[0]))

    def test_shuffle_previous_goes_back_the_way_it_came(self):
        source, others, offered = self._shuffled_folder()
        first, second = self._go(+1), self._go(+1)
        offered.clear()
        self.assertEqual(first, self._go(-1))
        self.assertEqual(source, self._go(-1))
        self.assertEqual(first, self._go(+1))
        self.assertEqual(second, self._go(+1))
        self.assertEqual([], offered)
        # Before the first of them, Previous picks one not opened yet.
        self._go(-1)
        self._go(-1)
        self.assertEqual(source, self.window.filehandler.get_path_to_base())
        third = self._go(-1)
        self.assertEqual(set(others) - {first, second}, {third})

    def test_shuffle_starts_anew_from_a_book_opened_otherwise(self):
        source, others, offered = self._shuffled_folder()
        self._go(+1)
        self.window.filehandler.open_file(others[-1])
        self._ready()
        offered.clear()
        self._go(+1)
        self.assertEqual(sorted({source, *others} - {others[-1]}),
                         sorted(offered[0]))

    def test_shuffle_turns_the_page_past_the_end_into_a_random_book(self):
        source, others, offered = self._shuffled_folder()
        self.window.last_page()
        self._pump()
        self.window.flip_page(+1)
        self._ready()
        self.assertEqual(others[0], self.window.filehandler.get_path_to_base())
        self.assertEqual(1, len(offered))

    def test_shuffle_with_no_other_book_opens_nothing(self):
        self._movable_book()
        prefs['shuffle books'] = True
        self.assertFalse(self.window.filehandler.open_next_archive())
        self.assertFalse(self.window.filehandler.open_previous_archive())

    def test_quit_and_save_keeps_the_file_of_the_page(self):
        """What an older MComix reads of it - the file and the index of
        the page - comes first and is unchanged."""
        self._ready()
        self.window.set_page(2)
        self._pump()
        self.window.filehandler.write_fileinfo_file()
        with open(constants.FILEINFO_PICKLE_PATH, 'rb') as stored:
            pair = pickle.load(stored)
            member = pickle.load(stored)
        self.assertEqual([self.window.imagehandler.get_real_path(), 1], pair)
        self.assertEqual('images/02-JPG-RGB.jpg', member)

    def test_a_plain_click_turns_the_page_as_it_always_did(self):
        self._ready()
        self._click()
        self.assertEqual(self.window.imagehandler.get_current_page(), 2)
        self.assertEqual(self.window.selected_pages, set())

    def _settled(self):
        """Pump until the canvas has been allocated for what was drawn:
        its adjustments span the content it was given."""
        area = self.window.page_area

        def spans():
            self._pump()
            width, height = area.get_content_size()
            across, down = area.get_hadjustment(), area.get_vadjustment()
            return (not self.window._waiting_for_redraw
                    and across.get_upper() == max(width, across.get_page_size())
                    and down.get_upper() == max(height, down.get_page_size()))

        self.assertTrue(wait_for(spans))
        self._pump()

    def _view_middle(self):
        """The middle of the view, as a fraction of the content's size."""
        area = self.window.page_area
        x, y = area.get_position()
        width, height = area.get_content_size()
        return ((x + area.get_hadjustment().get_page_size() / 2) / width,
                (y + area.get_vadjustment().get_page_size() / 2) / height)

    def _zoomed_in_on_a_tall_page(self):
        """Page 2 of a Pepper and Carrot book, shown at manual zoom four
        steps in, once it has settled."""
        self.window.filehandler.open_file(get_testfile_path(
            'pepper-and-carrot',
            'Pepper-and-Carrot_E01_The-Potion-of-Flight.cbz'), 2)
        self.assertTrue(wait_for(
            lambda: self.window.imagehandler.get_current_page() == 2
            and self.window.imagehandler.page_is_available(), seconds=20))
        self.window.actiongroup.get_action('fit_manual_mode').activate()
        for _ in range(4):
            self.window.manual_zoom_in()
        self._settled()

    def test_a_zoom_keeps_the_middle_of_the_view_where_it_was(self):
        """Upstream feature request 74: zooming in or out jumped to
        another part of the page, the scroll position kept in pixels."""
        self._zoomed_in_on_a_tall_page()
        area = self.window.page_area
        width, height = area.get_content_size()
        self.assertGreater(height, area.get_vadjustment().get_page_size() * 2,
                           'the page does not scroll')
        area.scroll_to(width / 3, height / 2)
        self._settled()
        before = self._view_middle()
        self.window.manual_zoom_in()
        self._settled()
        self.assertNotEqual((width, height), area.get_content_size())
        after = self._view_middle()
        for was, now in zip(before, after):
            self.assertAlmostEqual(was, now, delta=0.02,
                                   msg=(before, after))

    def test_control_and_the_wheel_zoom_about_the_pointer(self):
        """The point under the pointer stays under it, as in an image
        viewer, rather than the page growing about the middle of the
        view and taking the detail aimed at away."""
        self._zoomed_in_on_a_tall_page()
        area = self.window.page_area
        width, height = area.get_content_size()
        view = (area.get_hadjustment().get_page_size(),
                area.get_vadjustment().get_page_size())
        self.assertGreater(height, view[1] * 2, 'the page does not scroll')
        area.scroll_to(width / 3, height / 2)
        self._settled()
        pointer = (view[0] / 5, view[1] * 4 / 5)

        def under_pointer():
            x, y = area.get_position()
            across, down = area.get_content_size()
            return ((x + pointer[0]) / across, (y + pointer[1]) / down)

        handler = self.window.event_handler
        for delta in (-1, 1, 1):
            before = under_pointer()
            # Moved before every turn: Xvfb's own pointer, in the middle
            # of the screen, enters the window or moves over it while
            # the redraws are pumped, and is then where the zoom is about.
            handler.mouse_move_event(self._Motion(), *pointer)
            handler.scroll_wheel_event(
                self._Scroll(Gdk.ModifierType.CONTROL_MASK), 0, delta)
            self._settled()
            self.assertNotEqual((width, height), area.get_content_size())
            after = under_pointer()
            for was, now in zip(before, after):
                self.assertAlmostEqual(was, now, delta=0.01,
                                       msg=(delta, before, after))
            width, height = area.get_content_size()

    def test_a_page_turned_by_hand_is_turned_again_when_shown_again(self):
        """Upstream feature request 32: a book read upright with its
        sideways pages turned, page by page, which were upright again
        each time they came round."""
        self._ready()
        self.window.set_page(2)
        self._pump()
        self.window.rotate_90()
        self.assertEqual(90, prefs['rotation'])
        self.window.set_page(3)
        self._pump()
        self.assertEqual(0, prefs['rotation'])
        self.window.set_page(2)
        self._pump()
        self.assertEqual(90, prefs['rotation'])
        self.window.rotate_270()
        self.window.set_page(3)
        self.window.set_page(2)
        self._pump()
        self.assertEqual(0, prefs['rotation'], 'turned back upright, forgotten')

    def test_the_turn_outlasts_the_book_being_closed(self):
        self._ready()
        self.window.set_page(2)
        self._pump()
        self.window.rotate_180()
        path = self.window.filehandler.get_path_to_base()
        self.window.filehandler.close_file()
        self._pump()
        self.window.filehandler.open_file(path, 2)
        self.assertTrue(wait_for(
            lambda: self.window.imagehandler.get_current_page() == 2
            and self.window.filehandler.file_loaded, seconds=20))
        self._pump()
        self.assertEqual(180, prefs['rotation'])

    def test_keep_transformation_turns_every_page_and_remembers_none(self):
        self._ready()
        self.window.actiongroup.get_action('keep_transformation').activate()
        self.window.set_page(2)
        self._pump()
        self.window.rotate_90()
        self.window.set_page(3)
        self._pump()
        self.assertEqual(90, prefs['rotation'])
        self.window.actiongroup.get_action('keep_transformation').activate()
        self.window.set_page(2)
        self._pump()
        self.assertEqual(0, prefs['rotation'])

    def _click_at(self, fraction):
        """A plain left click <fraction> of the way across the page area."""
        x = self.window.page_area.get_width() * fraction
        y = self.window.page_area.get_height() / 2
        self.window.was_out_of_focus = False
        handler = self.window.event_handler
        handler.mouse_press_event(self._Click(1), 1, x, y)
        handler.mouse_release_event(self._Click(1), 1, x, y)
        self._pump()

    def test_with_click_halves_the_left_half_turns_back(self):
        """Upstream feature request 103."""
        prefs['click zones'] = constants.CLICK_HALVES
        self._ready()
        self.window.set_page(3)
        self._pump()
        self._click_at(0.25)
        self.assertEqual(2, self._page())
        self._click_at(0.75)
        self.assertEqual(3, self._page())

    def test_in_manga_mode_the_halves_change_places(self):
        prefs['click zones'] = constants.CLICK_HALVES
        self._ready()
        self.window.set_page(3)
        self.window.actiongroup.get_action('manga_mode').activate()
        self._pump()
        self.assertTrue(self.window.is_manga_mode)
        self._click_at(0.75)
        self.assertEqual(2, self._page())
        self._click_at(0.25)
        self.assertEqual(3, self._page())

    def test_with_thirds_the_middle_one_toggles_fullscreen(self):
        """For touch screens (upstream feature request 91): the left
        third turns back, the right forward, the middle enters or
        leaves fullscreen."""
        prefs['click zones'] = constants.CLICK_THIRDS
        self._ready()
        self.window.set_page(3)
        self._pump()
        fullscreen = self.window.actiongroup.get_action('fullscreen')
        with unittest.mock.patch.object(fullscreen, 'activate') as activate:
            self._click_at(0.5)
            self.assertEqual(3, self._page())
            activate.assert_called_once_with()
            self._click_at(0.2)
            self.assertEqual(2, self._page())
            self._click_at(0.4)
            self.assertEqual(2, self._page())
            self._click_at(0.8)
            self.assertEqual(3, self._page())
        self.assertEqual(2, activate.call_count)

    def test_a_double_click_on_the_middle_third_toggles_once(self):
        prefs['click zones'] = constants.CLICK_THIRDS
        activate = self._double_click_watching_fullscreen()
        activate.assert_called_once_with()
        self.assertEqual(1, self._page())

    def test_without_click_halves_both_halves_turn_forward(self):
        self._ready()
        self._click_at(0.25)
        self.assertEqual(2, self._page())

    def test_a_plain_click_turns_no_page_where_that_is_turned_off(self):
        """A click to focus the window or to take hold of the page
        turned it (upstream patch 53).  SHIFT and a click is asked for
        on purpose, and still turns."""
        prefs['flip with click'] = False
        pages = len(self._ready())
        self._click()
        self.assertEqual(1, self._page())
        self._button(1, Gdk.ModifierType.SHIFT_MASK)
        self.assertEqual(min(11, pages), self._page())

    def _double_click(self):
        x = self.window.page_area.get_width() / 2
        y = self.window.page_area.get_height() / 2
        self.window.was_out_of_focus = False
        handler = self.window.event_handler
        for presses in (1, 2):
            handler.mouse_press_event(self._Click(1), presses, x, y)
            handler.mouse_release_event(self._Click(1), presses, x, y)
        self._pump()

    def test_a_double_click_toggles_fullscreen_where_a_click_does_not_turn(self):
        """As in an image viewer (upstream feature request 86); upstream
        turned it down because the first click turns the page."""
        prefs['flip with click'] = False
        activate = self._double_click_watching_fullscreen()
        activate.assert_called_once_with()
        self.assertEqual(1, self._page())

    def test_a_double_click_turns_two_pages_where_a_click_turns_one(self):
        activate = self._double_click_watching_fullscreen()
        activate.assert_not_called()
        self.assertEqual(3, self._page())

    def test_a_click_that_raises_the_window_does_not_turn_the_page(self):
        """The focus comes back before the click that brought it, and
        the release was told apart from a page turn by where the press
        before it had been, which the press into an unfocused window
        does not record: a click at the spot the last one was made,
        which is where a reader keeps clicking, turned the page."""
        self._ready()
        x, y = self._click()
        self.assertEqual(self.window.imagehandler.get_current_page(), 2)
        self._refocus()
        handler = self.window.event_handler
        handler.mouse_press_event(self._Click(1), 1, x, y)
        self._pump()
        handler.mouse_release_event(self._Click(1), 1, x, y)
        self._pump()
        self.assertEqual(self.window.imagehandler.get_current_page(), 2)

    def test_a_drag_that_raises_the_window_moves_the_view_from_its_start(self):
        """The press into an unfocused window did not record where it
        was, so the first move of the drag was measured from the click
        before it and threw the view across the page."""
        self._ready()
        x, y = self._click()
        self._refocus()
        handler = self.window.event_handler
        handler.mouse_press_event(self._Click(1), 1, x + 30, y + 20)
        self._pump()
        scrolled = self._dragged_to(Gdk.ModifierType.BUTTON1_MASK,
                                    x + 40, y + 20)
        self.assertEqual(scrolled, [(-10, 0)])

    def test_control_and_a_click_picks_the_page_out_instead(self):
        """A plain click is how a book is read, so it cannot be the
        gesture that stops on a page as well."""
        self._ready()
        self._click(Gdk.ModifierType.CONTROL_MASK)
        self.assertEqual(self.window.selected_pages, {1})
        self.assertEqual(self.window.imagehandler.get_current_page(), 1,
                         'the page was turned as well as picked out')
        self.assertEqual(self._selected_images(), [0])

    def test_control_and_a_click_on_the_page_again_puts_it_back(self):
        self._ready()
        self._click(Gdk.ModifierType.CONTROL_MASK)
        self._click(Gdk.ModifierType.CONTROL_MASK)
        self.assertEqual(self.window.selected_pages, set())

    def test_deleting_a_page_takes_it_out_of_the_book(self):
        before = self._ready()
        self.window.select_page(2)
        with self._quietly():
            self.assertTrue(self.window.file_actions.delete_page())
        self._pump()
        self.assertEqual(self._pages(), before[:1] + before[2:])
        self.assertEqual(self.window.selected_pages, set(),
                         'the page that is gone was left picked out')

    def test_deleting_takes_out_every_page_that_is_picked_out(self):
        before = self._ready()
        self.assertGreater(len(before), 3, 'the fixture has too few pages')
        self.window.select_page(1)
        self.window.select_page(3)
        with self._quietly():
            self.assertTrue(self.window.file_actions.delete_page())
        self._pump()
        self.assertEqual(self._pages(), [before[1]] + before[3:])
        # The book stands where the first page that went was, or on the
        # last page where the book now ends before it.
        self.assertEqual(self.window.imagehandler.get_current_page(), 1)
        last = len(self._pages())
        with self._quietly():
            self.assertTrue(self.window.file_actions.delete_page(last))
        self._pump()
        self.assertEqual(self.window.imagehandler.get_current_page(),
                         last - 1)

    def test_the_pages_still_picked_out_move_up_with_the_book(self):
        """Removing a page moves every page after it up, and a number
        remembered against the old listing would name another page."""
        before = self._ready()
        self.window.select_page(1)
        self.window.select_page(3)
        with self._quietly():
            self.window.file_actions.delete_page(2)
        self._pump()
        self.assertEqual(self._pages(), before[:1] + before[2:])
        self.assertEqual(self.window.selected_pages, {1, 2})
        self.assertEqual(self.window.selected_page_paths(),
                         [before[0], before[2]])

    def test_deleting_a_page_can_be_taken_back(self):
        before = self._ready()
        self.window.select_page(2)
        with self._quietly():
            self.window.file_actions.delete_page()
        self._pump()
        self.assertTrue(self.window.file_actions.undo())
        self._pump()
        self.assertEqual(self._pages(), before)
        self.assertTrue(self.window.file_actions.redo())
        self._pump()
        self.assertEqual(self._pages(), before[:1] + before[2:])

    def test_there_is_nothing_to_take_back_before_a_page_goes(self):
        self.assertFalse(self.window.file_actions.can_undo())
        self.assertFalse(self.window.file_actions.can_redo())
        self.assertFalse(self.window.file_actions.undo())
        self.assertFalse(self.window.file_actions.redo())

    def test_a_deletion_after_an_undo_leaves_nothing_to_redo(self):
        self._ready()
        with self._quietly():
            self.window.select_page(1)
            self.window.file_actions.delete_page()
            self._pump()
            self.window.file_actions.undo()
            self._pump()
            self.window.select_page(2)
            self.window.file_actions.delete_page()
        self._pump()
        self.assertFalse(self.window.file_actions.can_redo())

    def test_the_last_page_of_a_book_is_not_deleted(self):
        """A book with no pages in it is not a book, and the editor
        leaves one standing too."""
        handler = self.window.imagehandler
        self.window.pages_replaced(self._ready()[:1])
        self._pump()
        self.assertEqual(handler.get_number_of_pages(), 1)
        self.window.select_page(1)
        with self._quietly():
            self.assertFalse(self.window.file_actions.delete_page())
        self.assertEqual(handler.get_number_of_pages(), 1)

    def test_delete_removes_the_picked_out_page_rather_than_the_file(self):
        """Delete acts on a selection wherever there is one; with
        nothing picked out it still asks to remove the file."""
        before = self._ready()
        self.window.select_page(1)
        with self._quietly():
            self.window.file_actions.delete()
        self._pump()
        self.assertEqual(self._pages(), before[1:])
        self.assertEqual(prompts_over(self.window), [],
                         'it asked about the file as well')

    def _bookmark_store(self):
        """The process-wide store, which MComixTest.setUp empties."""
        return bookmark_backend.BookmarksStore

    def _delete_a_bookmarked_book(self):
        """Bookmark a page of a book of the test's own, delete the book
        as if the reader had said yes, and return the bookmark store."""
        source = self._movable_book()
        store = self._bookmark_store()
        store.add_bookmark_by_values('Movable', source, 2, 4, None,
                                     datetime.datetime(2026, 1, 1))
        self.window.file_actions._delete_answered(Response.OK, source)
        self._pump()
        return store

    def test_deleting_a_bookmarked_file_asks_about_its_bookmarks(self):
        """A bookmark is a page the reader marked, not a record of a
        file, so it is the one thing a delete does not take unasked."""
        store = self._delete_a_bookmarked_book()

        dialogs = prompts_over(self.window)
        self.assertEqual(len(dialogs), 1, 'nothing asked about the bookmark')
        self.assertEqual(len(store.get_bookmarks()), 1,
                         'the bookmark went without being asked about')
        dialogs[0].emit('response', Response.YES)
        self._pump()
        self.assertEqual(store.get_bookmarks(), [])

    def test_a_deleted_file_goes_to_the_trash(self):
        """It was unlinked: a confirmation clicked through by mistake
        cost the book for good (upstream feature request 107)."""
        self._deleted_movable_book()
        self.assertEqual(['Movable.cbz'],
                         [name.split('-', 1)[1]
                          for name in os.listdir(self.trash_dir)])

    def _refused_by_the_trash(self, source):
        """Delete <source> with a trash that will not take it, as GLib's
        will not from a bind-mounted folder or a tmpfs, and return the
        question that follows."""
        def refuse(path):
            raise GLib.Error('Trashing on system internal mounts is not '
                             'supported')

        with unittest.mock.patch.object(tools, 'move_to_trash', refuse):
            self.window.file_actions._delete_answered(Response.OK, source)
            self._pump()
        dialogs = self._prompts_closed_afterwards()
        self.assertEqual(len(dialogs), 1, 'nothing was said')
        return dialogs[0]

    def test_a_file_the_trash_refuses_is_offered_for_deleting_for_good(self):
        """The message came up with no button at all, and the file
        could not be deleted from MComix.  A file browser offers to
        delete it at once."""
        source = self._movable_book()
        dialog = self._refused_by_the_trash(source)
        self.assertTrue(os.path.isfile(source),
                        'the file went before the answer')
        self.assertEqual('Could not move "Movable.cbz" to the trash',
                         dialog._primary.get_text())
        self.assertEqual('Trashing on system internal mounts is not '
                         'supported\n\nDelete it permanently instead? It '
                         'cannot be restored.', dialog._secondary.get_text())
        keeps = dialog.get_widget_for_response(Response.CANCEL)
        deletes = dialog.get_widget_for_response(Response.OK)
        self.assertIs(dialog.get_default_widget(), keeps,
                      'Enter would delete the file for good')
        self.assertTrue(deletes.has_css_class('destructive-action'))

    def test_turning_down_the_offer_keeps_the_file(self):
        source = self._movable_book()
        dialog = self._refused_by_the_trash(source)
        with unittest.mock.patch.object(
                self.window.uimanager.recent, 'remove_path') as forgotten:
            dialog.get_widget_for_response(Response.CANCEL).emit('clicked')
            self._pump()
        self.assertTrue(os.path.isfile(source))
        forgotten.assert_not_called()
        self.assertEqual(prompts_over(self.window), [],
                         'the button did not close the message')

    def test_turning_down_the_offer_leaves_the_book_open(self):
        """The book was closed, and the next one opened, before the
        trash had been tried: turning the offer down kept the file but
        not the place in it."""
        later = os.path.join(self.tmp_dir, 'Next.cbz')
        shutil.copy(NORMAL_ZIP, later)
        source = self._movable_book()
        self.window.set_page(3)
        self._pump()
        dialog = self._refused_by_the_trash(source)
        self.assertEqual(self.window.filehandler.get_path_to_base(), source,
                         'the book was left before the answer')
        dialog.get_widget_for_response(Response.CANCEL).emit('clicked')
        self._pump()
        self.assertEqual(self.window.filehandler.get_path_to_base(), source)
        self.assertEqual(self.window.imagehandler.get_current_page(), 3)

    def test_taking_the_offer_opens_the_next_archive(self):
        later = os.path.join(self.tmp_dir, 'Next.cbz')
        shutil.copy(NORMAL_ZIP, later)
        source = self._movable_book()
        dialog = self._refused_by_the_trash(source)
        dialog.get_widget_for_response(Response.OK).emit('clicked')
        self._pump()
        self.assertFalse(os.path.exists(source))
        self.assertEqual(self.window.filehandler.get_path_to_base(), later)

    def test_deleting_an_archive_opens_the_next_in_its_folder(self):
        later = os.path.join(self.tmp_dir, 'Next.cbz')
        shutil.copy(NORMAL_ZIP, later)
        self._deleted_movable_book()
        self.assertEqual(self.window.filehandler.get_path_to_base(), later)

    def test_deleting_the_last_archive_opens_the_one_before(self):
        earlier = os.path.join(self.tmp_dir, 'Earlier.cbz')
        shutil.copy(NORMAL_ZIP, earlier)
        self._deleted_movable_book()
        self.assertEqual(self.window.filehandler.get_path_to_base(), earlier)

    def test_deleting_the_only_archive_closes_it(self):
        self._deleted_movable_book()
        self.assertFalse(self.window.filehandler.file_loaded)

    def test_taking_the_offer_deletes_the_file_and_forgets_it(self):
        source = self._movable_book()
        dialog = self._refused_by_the_trash(source)
        with unittest.mock.patch.object(
                self.window.uimanager.recent, 'remove_path') as forgotten:
            dialog.get_widget_for_response(Response.OK).emit('clicked')
            self._pump()
        self.assertFalse(os.path.exists(source))
        self.assertEqual(os.listdir(self.trash_dir)
                         if os.path.isdir(self.trash_dir) else [], [])
        forgotten.assert_called_once_with(source)

    def test_a_file_that_cannot_be_deleted_either_says_so(self):
        source = self._movable_book()
        dialog = self._refused_by_the_trash(source)
        with unittest.mock.patch.object(
                os, 'remove', side_effect=PermissionError(
                    13, 'Permission denied', source)):
            dialog.get_widget_for_response(Response.OK).emit('clicked')
            self._pump()
        self.assertTrue(os.path.isfile(source))
        said = prompts_over(self.window)
        for message in said:
            self.addCleanup(message.destroy)
        self.assertEqual([('Could not delete "Movable.cbz"',
                           'Permission denied')],
                         [(message._primary.get_text(),
                           message._secondary.get_text())
                          for message in said])
        self.assertIsNotNone(said[0].get_widget_for_response(Response.CLOSE),
                             'the message has no button')

    def test_several_files_that_cannot_be_deleted_are_counted(self):
        """The title named the first of them alone, above a text that
        listed every one."""
        paths = [os.path.join(self.tmp_dir, name)
                 for name in ('One.cbz', 'Two.cbz')]
        with unittest.mock.patch.object(
                os, 'remove', side_effect=PermissionError(
                    13, 'Permission denied')):
            deleted = self.window.file_actions.delete_files_permanently(
                paths)
        self._pump()
        self.assertEqual([], deleted)
        said = prompts_over(self.window)
        for message in said:
            self.addCleanup(message.destroy)
        self.assertEqual([('2 books could not be deleted.',
                           'One.cbz: Permission denied\n'
                           'Two.cbz: Permission denied')],
                         [(message._primary.get_text(),
                           message._secondary.get_text())
                          for message in said])

    def test_a_file_gone_before_it_is_trashed_goes_on_at_once(self):
        """Taken away from outside while the question was up: nothing
        to move, and what follows the delete still runs."""
        gone = os.path.join(self.tmp_dir, 'Gone.cbz')
        then = unittest.mock.Mock()
        with unittest.mock.patch.object(file_actions.tools,
                                        'move_to_trash') as trashed:
            self.window.file_actions._trash(gone, then)
        trashed.assert_not_called()
        then.assert_called_once_with()

    def _asked_to_delete_permanently(self, source):
        """Press Shift+Delete on <source> and return the question."""
        self.window.file_actions.delete_permanently()
        self._pump()
        dialogs = self._prompts_closed_afterwards()
        self.assertEqual(len(dialogs), 1, 'nothing was asked')
        return dialogs[0]

    def test_shift_delete_is_the_key_for_deleting_permanently(self):
        """As in a file browser."""
        manager = keybindings.keybinding_manager(self.window)
        self.assertEqual([keybindings.parse_accelerator('<Shift>Delete'),
                          keybindings.parse_accelerator('<Shift>KP_Delete')],
                         manager.get_bindings_for_action('delete_permanently'))

    def test_deleting_permanently_asks_first(self):
        source = self._movable_book()
        dialog = self._asked_to_delete_permanently(source)
        self.assertTrue(os.path.isfile(source), 'the file went unasked')
        self.assertEqual(('Delete "Movable.cbz" permanently?',
                          'It does not go to the trash and cannot be '
                          'restored.'),
                         (dialog._primary.get_text(),
                          dialog._secondary.get_text()))
        self.assertIs(dialog.get_default_widget(),
                      dialog.get_widget_for_response(Response.CANCEL),
                      'Enter would delete the file for good')
        self.assertTrue(dialog.get_widget_for_response(Response.OK)
                        .has_css_class('destructive-action'))
        self.assertIsNone(dialog.dialog_id,
                          'the answer could be given for good')

    def test_deleting_permanently_bypasses_the_trash(self):
        source = self._movable_book()
        dialog = self._asked_to_delete_permanently(source)
        with unittest.mock.patch.object(
                self.window.uimanager.recent, 'remove_path') as forgotten:
            dialog.get_widget_for_response(Response.OK).emit('clicked')
            self._pump()
        self.assertFalse(os.path.exists(source))
        self.assertFalse(os.path.isdir(self.trash_dir)
                         and os.listdir(self.trash_dir),
                         'the file went to the trash')
        forgotten.assert_called_once_with(source)
        self.assertNotEqual(self.window.filehandler.get_path_to_base(),
                            source, 'the deleted book is still open')

    def _volume_set(self):
        """A copy of the three volumes of Multivolume.rar in a folder of
        their own, opened at the first; the folder and the volumes."""
        folder = os.path.join(self.tmp_dir, 'set')
        volumes = copy_rar_set(folder)
        self.window.filehandler.open_file(volumes[0])
        self._ready()
        return folder, volumes

    def test_a_deleted_rar_set_goes_to_the_trash_whole(self):
        """The later volumes are listed nowhere, the set being one book
        under its first volume: left behind, they were never seen
        again."""
        folder, _volumes = self._volume_set()
        self.window.file_actions._delete_answered(
            Response.OK, self.window.filehandler.get_path_to_base())
        self._pump()
        self.assertEqual([], os.listdir(folder))
        self.assertEqual(['Set.part1.rar', 'Set.part2.rar', 'Set.part3.rar'],
                         sorted(name.split('-', 1)[1]
                                for name in os.listdir(self.trash_dir)))

    def test_moving_a_rar_set_moves_every_volume(self):
        folder, _volumes = self._volume_set()
        destination = self._destination()
        self.window.file_actions.move_current_file(destination)
        self._pump()
        self.assertEqual([], os.listdir(folder))
        self.assertEqual(['Set.part1.rar', 'Set.part2.rar', 'Set.part3.rar'],
                         sorted(os.listdir(destination)))
        moved = os.path.join(destination, 'Set.part1.rar')
        self.assertTrue(wait_for(
            lambda: self.window.filehandler.get_path_to_base() == moved))

    def test_the_library_moves_a_rar_set_whole(self):
        """A book that is not open, as the library's "Move to" moves
        it."""
        folder = os.path.join(self.tmp_dir, 'shelf')
        destination = os.path.join(self.tmp_dir, 'destination')
        os.makedirs(destination)
        self.window.file_actions.move_books(
            copy_rar_set(folder)[:1], destination,
            self.window)
        self._pump()
        self.assertEqual([], os.listdir(folder))
        self.assertEqual(['Set.part1.rar', 'Set.part2.rar', 'Set.part3.rar'],
                         sorted(os.listdir(destination)))

    def test_a_rar_set_deleted_permanently_goes_whole(self):
        folder, volumes = self._volume_set()
        dialog = self._asked_to_delete_permanently(volumes[0])
        dialog.get_widget_for_response(Response.OK).emit('clicked')
        self._pump()
        self.assertEqual([], os.listdir(folder))

    def test_a_read_only_book_is_deleted_permanently_on_windows(self):
        """Windows refuses to remove a file with the read-only
        attribute, which every book copied off a CD has; Explorer asks
        and deletes it, and MComix said "Could not delete"."""
        source = self._movable_book()
        os.chmod(source, 0o444)
        dialog = self._asked_to_delete_permanently(source)
        with windows_refusal('remove'), \
                unittest.mock.patch('sys.platform', 'win32'):
            dialog.get_widget_for_response(Response.OK).emit('clicked')
            self._pump()
        self.assertFalse(os.path.exists(source))

    def test_turning_down_deleting_permanently_keeps_the_file(self):
        source = self._movable_book()
        dialog = self._asked_to_delete_permanently(source)
        self._cancelled_and_left_open(dialog, source)

    def _cancelled_and_left_open(self, dialog, source):
        """Answer Cancel to the deletion question <dialog> asked about
        <source>, and see the book left as it was: its file kept and the
        book still open."""
        dialog.get_widget_for_response(Response.CANCEL).emit('clicked')
        self._pump()
        self.assertTrue(os.path.isfile(source))
        self.assertEqual(self.window.filehandler.get_path_to_base(), source,
                         'the book was closed for nothing')

    def _asked_where_the_trash_refuses(self, source):
        """Press Delete on <source> where the trash is known to refuse
        it, and return the question."""
        with unittest.mock.patch.object(tools, 'trash_refuses',
                                        return_value=True):
            self.window.file_actions.delete()
            self._pump()
        dialogs = self._prompts_closed_afterwards()
        self.assertEqual(len(dialogs), 1, 'nothing was asked')
        return dialogs[0]

    def test_where_the_trash_refuses_delete_asks_to_delete_for_good(self):
        """It offered the trash, closed the book, and only then said the
        trash had refused, with a second question."""
        source = self._movable_book()
        dialog = self._asked_where_the_trash_refuses(source)
        self.assertEqual(('Delete "Movable.cbz" permanently?',
                          'There is no trash for this folder, so it cannot '
                          'be restored.'),
                         (dialog._primary.get_text(),
                          dialog._secondary.get_text()))
        self.assertEqual(self.window.filehandler.get_path_to_base(), source,
                         'the book was closed before the answer')
        self.assertIs(dialog.get_default_widget(),
                      dialog.get_widget_for_response(Response.CANCEL),
                      'Enter would delete the file for good')
        self.assertTrue(dialog.get_widget_for_response(Response.OK)
                        .has_css_class('destructive-action'))
        self.assertIsNone(dialog.dialog_id,
                          'the answer could be given for good')

    def test_where_the_trash_refuses_yes_deletes_without_trying_it(self):
        source = self._movable_book()
        dialog = self._asked_where_the_trash_refuses(source)
        with unittest.mock.patch.object(tools, 'move_to_trash') as trash:
            dialog.get_widget_for_response(Response.OK).emit('clicked')
            self._pump()
        trash.assert_not_called()
        self.assertFalse(os.path.exists(source))
        self.assertEqual(prompts_over(self.window), [],
                         'a second question followed the first')

    def test_where_the_trash_refuses_no_leaves_the_book_open(self):
        source = self._movable_book()
        dialog = self._asked_where_the_trash_refuses(source)
        self._cancelled_and_left_open(dialog, source)

    def test_a_remembered_delete_still_asks_where_the_trash_refuses(self):
        """"Do not ask again" was said of moving to the trash."""
        prefs['stored dialog choices'][
            message_dialog.RememberedDialog.DELETE_OPENED_FILE] = Response.OK
        self.addCleanup(prefs['stored dialog choices'].pop,
                        message_dialog.RememberedDialog.DELETE_OPENED_FILE)
        source = self._movable_book()
        self._asked_where_the_trash_refuses(source)
        self.assertTrue(os.path.isfile(source), 'the file went unasked')

    def test_shift_delete_removes_the_picked_out_page_as_delete_does(self):
        """Pages are not files of their own until the book is written."""
        before = self._ready()
        self.window.select_page(1)
        with self._quietly():
            self.window.file_actions.delete_permanently()
        self._pump()
        self.assertEqual(self._pages(), before[1:])
        self.assertEqual(prompts_over(self.window), [],
                         'it asked about the file as well')

    def test_keeping_the_bookmarks_of_a_deleted_file_keeps_them(self):
        store = self._delete_a_bookmarked_book()

        dialogs = prompts_over(self.window)
        self.assertEqual(len(dialogs), 1)
        dialogs[0].emit('response', Response.NO)
        self._pump()
        self.assertEqual(len(store.get_bookmarks()), 1)

    def test_deleting_a_file_nobody_bookmarked_asks_nothing(self):
        source = self._movable_book()
        self._bookmark_store()

        self.window.file_actions._delete_answered(Response.OK, source)
        self._pump()

        self.assertEqual(prompts_over(self.window), [])

    def test_a_book_opened_behind_the_question_stays_open(self):
        """A second MComix can hand a book over while the question is
        up.  Answering it went on from the deleted book's neighbour all
        the same, in place of the book now being read."""
        source = self._movable_book()
        for name in ('Next.cbz', 'Other.cbz'):
            shutil.copy(NORMAL_ZIP, os.path.join(self.tmp_dir, name))
        other = os.path.join(self.tmp_dir, 'Other.cbz')
        self.window.filehandler.open_file(other)
        self._ready()

        self.window.file_actions._delete_answered(Response.OK, source)
        self._pump()

        self.assertFalse(os.path.exists(source), 'the file is still there')
        self.assertEqual(other, self.window.filehandler.get_path_to_base())

    def test_the_library_lets_go_of_a_book_that_was_deleted(self):
        """The library holds a record of a file; deleting the file left
        it offering a book that is not there, to be cleaned up by hand."""
        source = self._movable_book()
        library = backend.LibraryBackend()
        self.assertTrue(library.add_book(source))
        self.assertIsNotNone(library.get_book_by_path(source))

        self.window.file_actions._delete_answered(Response.OK, source)
        self._pump()

        self.assertFalse(os.path.exists(source), 'the file is still there')
        self.assertIsNone(library.get_book_by_path(source))

    def test_the_recent_list_lets_go_of_a_file_that_was_deleted(self):
        """A deleted file can never be opened again, and the entry for
        it went on standing in the recent files."""
        source = self._movable_book()
        recent_menu = self.window.uimanager.recent

        with unittest.mock.patch.object(recent_menu,
                                        'remove_path') as forgotten:
            self.window.file_actions._delete_answered(Response.OK, source)
            self._pump()

        self.assertFalse(os.path.exists(source), 'the file is still there')
        forgotten.assert_called_once_with(source)

    def _folder_book(self, count):
        """A folder of <count> pictures, opened; their paths in order."""
        folder = os.path.join(self.tmp_dir, 'folder')
        os.makedirs(folder)
        paths = []
        for number in range(1, count + 1):
            path = os.path.join(folder, '%02d.png' % number)
            shutil.copy(get_testfile_path('images', '03-PNG-RGB.png'), path)
            paths.append(path)
        self.window.filehandler.open_file(paths[0])
        self.wait_for_pages(count)
        self._pump()
        return paths

    def _shown(self):
        return self.window.imagehandler.get_path_to_page()

    def test_deleting_a_picture_of_a_folder_goes_on_to_the_next(self):
        paths = self._folder_book(4)
        self.window.set_page(2)
        self._pump()
        self.window.file_actions._delete_answered(Response.OK, paths[1])
        self.wait_for_pages(3)
        self._pump()
        self.assertFalse(os.path.exists(paths[1]))
        self.assertEqual(paths[2], self._shown())

    def test_deleting_the_last_picture_of_a_folder_goes_back_one(self):
        paths = self._folder_book(3)
        self.window.set_page(3)
        self._pump()
        self.window.file_actions._delete_answered(Response.OK, paths[2])
        self.wait_for_pages(2)
        self._pump()
        self.assertFalse(os.path.exists(paths[2]))
        self.assertEqual(paths[1], self._shown())

    def test_deleting_the_only_picture_of_a_folder_closes_it(self):
        paths = self._folder_book(1)
        self.window.file_actions._delete_answered(Response.OK, paths[0])
        self._pump()
        self.assertFalse(os.path.exists(paths[0]))
        self.assertFalse(self.window.filehandler.file_loaded)

    # -- Writing the book back over its archive ---------------------------

    def _save_prompts(self):
        return [window for window in prompts_over(self.window)
                if window.dialog_id == message_dialog.RememberedDialog
                .SAVE_EDITED_ARCHIVE]

    def test_removing_a_page_asks_whether_to_write_the_archive_again(self):
        self._remove_second_page()
        try:
            self.assertEqual(len(self._save_prompts()), 1,
                             'nothing offered to save the archive')
        finally:
            for dialog in self._save_prompts():
                dialog.destroy()
            self._pump()

    def test_the_prompt_defaults_to_leaving_the_archive_alone(self):
        """Enter must not overwrite an archive."""
        self._remove_second_page()
        try:
            prompt = self._save_prompts()[0]
            self.assertIs(prompt.get_default_widget(),
                          prompt.get_widget_for_response(Response.NO))
        finally:
            for dialog in self._save_prompts():
                dialog.destroy()
            self._pump()

    def _answer_save_prompt(self, response):
        """Remove a page, answer the prompt with <response>, and say
        whether the archive would have been written.  The book is the
        fixture itself, so the writing is not let through."""
        self._remove_second_page()
        prompts = self._save_prompts()
        self.assertEqual(1, len(prompts), 'nothing offered to save')
        with unittest.mock.patch.object(self.window.file_actions,
                                        'save_archive') as saved:
            prompts[0].response(response)
            self._pump()
        self.assertEqual([], self._save_prompts(), 'the prompt stayed up')
        return saved.called

    def test_save_in_the_prompt_writes_the_archive(self):
        self.assertTrue(self._answer_save_prompt(Response.YES))

    def test_not_now_in_the_prompt_leaves_it_alone(self):
        self.assertFalse(self._answer_save_prompt(Response.NO))

    def test_a_book_in_a_format_that_cannot_be_written_is_not_offered(self):
        """Writing in place keeps the name the file has, so it has to
        keep the format that name says."""
        self._ready()
        with unittest.mock.patch.object(self.window.filehandler,
                                        'archive_type', constants.LHA):
            self.assertIsNone(self.window.file_actions.writeable_archive_type())
            self.assertFalse(self.window.file_actions.save_archive())
            self.window.select_page(2)
            self.window.file_actions.delete_page()
            self._pump()
        self.assertEqual(self._save_prompts(), [],
                         'it offered to write a format it cannot write')

    def _page_area_cursor(self):
        """The name of the cursor drawn over the page area, or None.

        Read off the widget rather than off the cursor handler, because
        the point of the fix is that the two used to disagree: a cursor
        set with set_layout_cursor() never reached _current_cursor.
        """
        cursor = self.window.page_area.get_cursor()
        return None if cursor is None else cursor.get_name()

    def test_a_failed_save_does_not_leave_a_wait_cursor_behind(self):
        """save_archive() answers OSError and nothing else, so anything
        else that gets out of the write used to leave the whole program
        pointing at a wait cursor with no way back."""
        self._ready()
        self.assertIsNone(self._page_area_cursor(),
                          'the page area started out with a cursor set')
        with unittest.mock.patch.object(
                archive_packer, 'write_archive',
                side_effect=RuntimeError('not an OSError')):
            with self.assertRaises(RuntimeError):
                self.window.file_actions.save_archive()

        self.assertIsNone(self._page_area_cursor(),
                          'the wait cursor outlived the save')

    def test_a_save_that_fails_says_so_and_leaves_the_book(self):
        """The one failure save_archive() answers: the reader is told,
        in a dialog of its own, that the original is still there."""
        self._ready()
        path = self.window.filehandler.get_path_to_base()
        with open(path, 'rb') as book:
            before = book.read()
        with unittest.mock.patch.object(
                archive_packer, 'write_archive',
                side_effect=OSError(28, 'No space left on device')):
            self.assertFalse(self.window.file_actions.save_archive())
        self._pump()
        notices = visible_prompts()
        try:
            self.assertEqual(1, len(notices))
            self.assertEqual('The new archive could not be saved!',
                             notices[0]._primary.get_text())
        finally:
            for notice in notices:
                notice.destroy()
            self._pump()
        with open(path, 'rb') as book:
            self.assertEqual(before, book.read())
        self.assertIsNone(self._page_area_cursor())

    def test_a_save_shows_the_wait_cursor_while_it_runs(self):
        """And through the cursor handler, so that the pointer does not
        hide itself part way through - see HandSetCursorTest."""
        self._ready()
        handler = self.window.cursor_handler
        busy = []

        def watch(*args, **kwargs):
            busy.append(handler._current_cursor)
            # As write_archive() answers: the name each page was
            # written under, which is none of them here.
            return {}

        with unittest.mock.patch.object(archive_packer, 'write_archive',
                                        side_effect=watch):
            self.assertTrue(self.window.file_actions.save_archive())

        self.assertEqual([constants.WAIT_CURSOR], busy,
                         'the save ran without saying it was working')
        self.assertIsNone(self._page_area_cursor(),
                          'the wait cursor outlived the save')

    def test_nothing_outside_the_cursor_handler_sets_the_cursor(self):
        """set_layout_cursor() asks callers to go through the handler, and
        the reason is HandSetCursorTest: a cursor set behind its back is
        replaced by the hidden one when the hide timer runs out.  Four call
        sites in edit_dialog.py and three in main.py did it anyway."""
        direct = []
        for module in (main, edit_dialog):
            with open(module.__file__, encoding='utf-8') as fp:
                for number, line in enumerate(fp, 1):
                    if ('set_layout_cursor(' in line
                            and 'def set_layout_cursor' not in line
                            and not line.lstrip().startswith('#')):
                        direct.append('%s:%d' % (
                            os.path.basename(module.__file__), number))
        self.assertEqual([], direct)

    def test_a_format_other_than_zip_needs_the_preference(self):
        """A save that kept the name and changed the format would put a
        ZIP inside a file still called .cbt."""
        self._ready()
        with unittest.mock.patch.object(self.window.filehandler,
                                        'archive_type', constants.TAR):
            prefs['save archive format'] = constants.SAVE_ZIP_ONLY
            self.assertIsNone(self.window.file_actions.writeable_archive_type())
            prefs['save archive format'] = constants.SAVE_KEEP_FORMAT
            self.assertEqual(self.window.file_actions.writeable_archive_type(),
                             constants.TAR)

    def _open_a_tar(self):
        """Open a copy of the fixture tar, Book.cbt in the test's folder,
        held in the library, and return its path once its pages are
        listed."""
        source = os.path.join(self.tmp_dir, 'Book.cbt')
        shutil.copy(get_testfile_path('archives', '02-TAR-Normal.tar'),
                    source)
        self.assertTrue(backend.LibraryBackend().add_book(source))
        self.window.filehandler.open_file(source)
        self.assertTrue(
            wait_for(lambda: self.window.imagehandler
                     .get_number_of_pages() > 2, seconds=20),
            'the copied tar never listed its pages')
        return source

    def test_saving_as_a_zip_replaces_a_tar(self):
        """With "Save every archive as a ZIP", the tar is written as
        Book.cbz, which takes its place, and the book is read there."""
        source = self._open_a_tar()
        before = self.window.imagehandler.get_number_of_pages()
        actions = self.window.file_actions
        self.assertIsNone(actions.writeable_archive_type())
        prefs['save archive format'] = constants.SAVE_ALL_AS_ZIP
        self.assertEqual(constants.ZIP, actions.writeable_archive_type())
        self._remove_first_page_quietly()
        with unittest.mock.patch.object(self.window.osd, 'show') as shown:
            self.assertTrue(actions.save_archive(), 'the save failed')
        shown.assert_called_once_with('Saved as Book.cbz')
        target = os.path.join(self.tmp_dir, 'Book.cbz')
        self.assertFalse(os.path.exists(source))
        with zipfile.ZipFile(target) as written:
            pages = [name for name in written.namelist()
                     if image_tools.is_image_file(name)]
        self.assertEqual(before - 1, len(pages))
        self.assertTrue(wait_for(
            lambda: self.window.filehandler.get_path_to_base() == target
            and self.window.imagehandler.get_number_of_pages() == before - 1,
            seconds=20), 'the book was not read again where it was saved')
        self.assertFalse(actions.has_unsaved_changes())
        library = backend.LibraryBackend()
        self.assertIsNone(library.get_book_by_path(source))
        self.assertIsNotNone(library.get_book_by_path(target))

    def _save_fails(self):
        """Remove a page and save: the save fails, logs an error and
        tells the reader once."""
        self._remove_first_page_quietly()
        told = []
        with unittest.mock.patch.object(
                message_dialog.MessageDialog, 'run_async',
                lambda dialog, answered: told.append(dialog)), \
                self.assertLogs('mcomix', level='ERROR'):
            self.assertFalse(self.window.file_actions.save_archive())
        for dialog in told:
            dialog.destroy()
        self.assertEqual(1, len(told))

    def test_a_zip_that_does_not_read_back_keeps_the_tar(self):
        """The tar is removed for good once the ZIP takes its place: the
        ZIP is read back first, and dropped if it does not."""
        source = self._open_a_tar()
        prefs['save archive format'] = constants.SAVE_ALL_AS_ZIP
        failure = OSError(errno.EIO, 'the ZIP written does not read back')
        with unittest.mock.patch.object(archive_packer, 'check_zip',
                                        side_effect=failure):
            self._save_fails()
        self.assertTrue(os.path.exists(source))
        self.assertFalse(os.path.exists(os.path.join(self.tmp_dir,
                                                     'Book.cbz')))
        self.assertEqual(source, self.window.filehandler.get_path_to_base())

    def test_saving_as_a_zip_over_a_name_taken_writes_nothing(self):
        source = self._open_a_tar()
        taken = os.path.join(self.tmp_dir, 'Book.cbz')
        shutil.copy(NORMAL_ZIP, taken)
        prefs['save archive format'] = constants.SAVE_ALL_AS_ZIP
        self._save_fails()
        with open(NORMAL_ZIP, 'rb') as original, open(taken, 'rb') as file:
            self.assertEqual(original.read(), file.read())
        self.assertTrue(os.path.exists(source))
        self.assertEqual(source, self.window.filehandler.get_path_to_base())

    def test_a_book_in_volumes_is_not_saved_as_a_zip(self):
        """Only its first volume would be replaced."""
        self._ready()
        prefs['save archive format'] = constants.SAVE_ALL_AS_ZIP
        with unittest.mock.patch.object(self.window.filehandler,
                                        'archive_type', constants.RAR), \
                unittest.mock.patch.object(
                    file_actions.archive_tools, 'volume_set',
                    return_value=['a.part1.rar', 'a.part2.rar']), \
                unittest.mock.patch.object(archive_packer, 'rar_executable',
                                           return_value=None):
            self.assertIsNone(self.window.file_actions.writeable_archive_type())

    def test_a_remembered_save_does_not_write_the_book_opened_after_it(self):
        """A remembered answer comes back from the idle queue, and a key
        handled before it - Next archive, pressed straight after the
        page went - closed the book first.  The answer then wrote the
        next archive over itself with the pages of nothing: that book
        was still being listed."""
        first = os.path.join(self.tmp_dir, 'a.cbz')
        second = os.path.join(self.tmp_dir, 'b.cbz')
        for path in (first, second):
            shutil.copy(NORMAL_ZIP, path)
        with zipfile.ZipFile(second) as untouched:
            second_names = untouched.namelist()
        self.window.filehandler.open_file(first)
        self._ready()
        before = self.window.imagehandler.get_number_of_pages()
        self._remember_answer(Response.YES)

        with self._quietly():
            self.assertTrue(self.window.file_actions.delete_page(1))
        # Twice before the main loop turns: a key held down, or pressed
        # again, is handled ahead of the remembered answer.
        self.assertTrue(self.window.filehandler.next_archive())
        self.assertTrue(self.window.filehandler.next_archive())
        self._pump()
        self.assertTrue(wait_for(
            lambda: self.window.filehandler.get_path_to_base() == second
            and self.window.imagehandler.get_number_of_pages() > 2,
            seconds=20), 'the next archive was not opened')
        self._pump()

        with zipfile.ZipFile(second) as written:
            self.assertEqual(written.namelist(), second_names,
                             'the next archive was written over')
        with zipfile.ZipFile(first) as written:
            pages = [name for name in written.namelist()
                     if image_tools.is_image_file(name)]
        self.assertEqual(len(pages), before - 1,
                         'the book the page went from was not written')

    def test_saving_writes_the_book_over_the_archive_it_came_from(self):
        source = self._open_a_copy()
        before = self.window.imagehandler.get_number_of_pages()
        mode = os.stat(source).st_mode

        self._remove_first_page_quietly()
        self.assertTrue(self.window.file_actions.save_archive(), 'the save failed')

        with zipfile.ZipFile(source) as written:
            pages = [name for name in written.namelist()
                     if image_tools.is_image_file(name)]
        self.assertEqual(len(pages), before - 1,
                         'the archive on disk still holds the page')
        with zipfile.ZipFile(source) as written:
            self.assertIn('ComicInfo.xml', written.namelist(),
                          'the book was saved as a plain ZIP of pictures')
        self.assertEqual(os.stat(source).st_mode, mode,
                         'the archive came back with different permissions')

    def test_a_book_just_saved_has_nothing_left_to_save(self):
        """The archive on disk holds the book as it stands once it is
        written, so closing it has nothing to offer: it asked "Write
        again before closing?" all the same, and called the archive it
        had just written one that did not hold the changes."""
        self._open_a_copy()
        actions = self.window.file_actions
        self._remove_first_page_quietly()
        self.assertTrue(actions.has_unsaved_changes())
        self.assertTrue(actions.save_archive(), 'the save failed')
        self.assertFalse(actions.has_unsaved_changes(),
                         'the book just written is still to be saved')

        # Taking the change back after the save is a change from what
        # the archive holds now, and doing it again is none.
        self.assertTrue(actions.undo())
        self.assertTrue(actions.has_unsaved_changes())
        self.assertTrue(actions.redo())
        self.assertFalse(actions.has_unsaved_changes())

        closed = []
        with unittest.mock.patch.object(
                message_dialog.MessageDialog, 'run_async',
                lambda dialog, answered: self.fail(dialog.get_title())):
            actions.before_closing(lambda: closed.append(True))
        self.assertEqual([True], closed)

    def _changed_book(self):
        """A copied book with a page removed, and its archive written
        meanwhile by another program, which added a page."""
        source = self._open_a_copy()
        self._remove_first_page_quietly()
        with zipfile.ZipFile(source, 'a') as archive:
            archive.writestr('zz-added.png', b'not read')
        return source

    def _overwrite_prompts(self):
        return [dialog for dialog in prompts_over(self.window)
                if dialog.dialog_id is None
                and 'changed since' in dialog._primary.get_text()]

    def _answer_overwrite(self, response):
        """Save the changed book, answer the question it asks with
        <response>, and say whether it was written and what it holds."""
        source = self._changed_book()
        told = []
        self.window.file_actions.save_archive_asking(told.append)
        self._pump()
        prompts = self._overwrite_prompts()
        self.assertEqual(1, len(prompts), 'nothing asked before writing')
        self.assertIs(prompts[0].get_default_widget(),
                      prompts[0].get_widget_for_response(Response.NO),
                      'Enter writes over the other program\'s archive')
        prompts[0].response(response)
        self._pump()
        self.assertEqual([], self._overwrite_prompts())
        with zipfile.ZipFile(source) as archive:
            return told, 'zz-added.png' in archive.namelist()

    def test_an_archive_changed_meanwhile_is_not_written_over_unasked(self):
        """The book as it was opened replaced what another program had
        written into the archive since, with no word."""
        told, kept = self._answer_overwrite(Response.NO)
        self.assertEqual([False], told)
        self.assertTrue(kept, 'the other program\'s page was lost')

    def test_save_in_the_question_writes_over_it(self):
        told, kept = self._answer_overwrite(Response.YES)
        self.assertEqual([True], told)
        self.assertFalse(kept)

    def test_cancel_on_the_way_out_keeps_the_book_open(self):
        self._changed_book()
        closed = []
        self.window.file_actions._closing_answered(
            Response.YES, lambda: closed.append(True))
        self._pump()
        prompts = self._overwrite_prompts()
        self.assertEqual(1, len(prompts), 'nothing asked before writing')
        prompts[0].response(Response.NO)
        self._pump()
        self.assertEqual([], closed, 'the book closed, its changes lost')

    def test_a_book_saved_twice_is_not_asked_about_its_own_save(self):
        source = os.path.join(self.tmp_dir, 'Book.cbz')
        shutil.copy(NORMAL_ZIP, source)
        self.window.filehandler.open_file(source)
        self._ready()
        actions = self.window.file_actions
        told = []
        for page in (1, 1):
            self.window.select_page(page)
            with self._quietly():
                actions.delete_page()
            self._pump()
            actions.save_archive_asking(told.append)
            self._pump()
            self.assertEqual([], self._overwrite_prompts())
        self.assertEqual([True, True], told)

    def test_a_book_saved_leads_on_to_the_book_after_it(self):
        """Sorted newest first, the save made the book the first of its
        folder, and Next archive skipped the books that had come after
        it; sorted oldest first, it was the last, and Next archive went
        on into the next folder."""
        self.addCleanup(file_provider._SORTED_AS.clear)
        folder = os.path.join(self.tmp_dir, 'series')
        os.makedirs(folder)
        books = []
        for number in (1, 2, 3, 4):
            path = os.path.join(folder, 'Book %d.cbz' % number)
            shutil.copy(NORMAL_ZIP, path)
            # Newest first: Book 4, 3, 2, 1.
            os.utime(path, (1_000_000_000 + number, 1_000_000_000 + number))
            books.append(path)
        prefs['sort by'] = constants.SORT_LAST_MODIFIED
        handler = self.window.filehandler
        handler.open_file(books[2])
        self._ready()
        self._remove_first_page_quietly()
        self.assertTrue(self.window.file_actions.save_archive())
        self.assertEqual((2, 4), handler.get_file_number())
        self.assertTrue(handler.open_next_archive())
        self.assertTrue(wait_for(lambda: handler.file_loaded, seconds=20))
        self.assertEqual(books[1], handler.get_path_to_base())

    def test_an_archive_gone_meanwhile_is_written_back_unasked(self):
        """Ruled: an archive deleted from outside is still offered for
        writing back, and that loses nothing."""
        source = self._changed_book()
        os.unlink(source)
        self.assertFalse(self.window.filehandler.archive_changed_outside())

    @unittest.skipUnless(os.path.isdir('/proc/self/fd'),
                         'the open descriptors are read from /proc')
    def test_nothing_holds_the_archive_open_when_it_is_written_over(self):
        """Windows replaces no file that is open, and the extractor kept
        the archive open for as long as the book was: saving there failed
        with "Access is denied"."""
        self._open_a_copy()
        self._remove_first_page_quietly()
        replace = os.replace
        held = []

        def replacing(tmp_path, archive_path):
            held.extend(_descriptors_on(archive_path))
            replace(tmp_path, archive_path)

        with unittest.mock.patch.object(archive_packer.os, 'replace',
                                        replacing):
            self.assertTrue(self.window.file_actions.save_archive(),
                            'the save failed')
        self.assertEqual([], held)

    def test_saving_waits_for_the_comments_as_well_as_the_pages(self):
        """A comment is extracted like anything else in the archive.

        The packer reads every file's size before it writes it, so a
        save that waited only for the pages raised FileNotFoundError on
        a comment that was not out yet and refused the save - which
        happened whenever the reader saved soon after opening the book.
        """
        self._ready()
        asked = []
        # The packer is stubbed out: the book open here is the committed
        # fixture itself, and a save writes over the archive it came
        # from.  What the test is about is the waiting, not the writing.
        with unittest.mock.patch.object(
                self.window.filehandler, 'wait_for_files',
                side_effect=lambda paths: asked.extend(paths)), \
                unittest.mock.patch.object(file_actions.archive_packer,
                                           'write_archive'):
            self.assertTrue(self.window.file_actions.save_archive())

        comments = [self.window.filehandler.get_comment_name(number)
                    for number in range(
                        1, self.window.filehandler
                        .get_number_of_comments() + 1)]
        self.assertTrue(comments, 'the fixture holds no comment')
        for comment in comments:
            self.assertIn(comment, asked)

    def test_saving_does_not_write_the_directory_its_pages_were_in(self):
        """The fixture was packed from a folder, so it holds an entry for
        that folder.  Nothing can extract one - opening it for writing
        raises - and nothing should write one either: the packer renames
        every page into the archive root, so there is no folder left for
        the entry to stand for."""
        source = os.path.join(self.tmp_dir, 'Book.cbz')
        shutil.copy(NORMAL_ZIP, source)
        with zipfile.ZipFile(source) as original:
            self.assertTrue(
                [info.filename for info in original.infolist()
                 if info.is_dir()],
                'the fixture holds no directory entry, so this proves nothing')
        self.window.filehandler.open_file(source)
        # The book opened in setUp also has more than two pages, so the
        # page count alone is true before this one has opened at all.
        self.assertTrue(
            wait_for(lambda: self.window.filehandler.get_path_to_base()
                     == source and self.window.imagehandler
                     .get_number_of_pages() > 2, seconds=20),
            'the copied archive never opened')

        self.assertTrue(self.window.file_actions.save_archive(), 'the save failed')

        with zipfile.ZipFile(source) as written:
            self.assertEqual(
                [info.filename for info in written.infolist()
                 if info.is_dir()], [])

    def test_the_rename_key_names_the_page_being_read(self):
        """A key press carries no pointer position, so the page a menu
        was opened over earlier must not be the one it renames."""
        self._ready()
        self.window.popup_page = 3
        with unittest.mock.patch.object(self.window.file_actions,
                                        'rename_page_dialog') as asked:
            self.window.file_actions.rename_page_being_read()
        asked.assert_called_once_with(
            self.window.imagehandler.get_current_page())

    def test_the_menu_opened_beside_the_pages_renames_the_page_being_read(self):
        self._ready()
        self.window.popup_page = None
        with unittest.mock.patch.object(self.window.file_actions,
                                        'rename_page_dialog') as asked:
            self.window.file_actions.rename_popup_page()
        asked.assert_called_once_with(
            self.window.imagehandler.get_current_page())

    def test_the_rename_key_does_nothing_without_a_book(self):
        with unittest.mock.patch.object(self.window.file_actions,
                                        'rename_page_dialog') as asked, \
                unittest.mock.patch.object(
                    self.window.imagehandler, 'get_current_page',
                    return_value=0):
            self.window.file_actions.rename_page_being_read()
        asked.assert_not_called()

    # -- Closing a book whose changes have not been written ---------------

    def _forget_stored_answer(self):
        """Take back the remembered answer a test stored, which is
        written into the preferences the whole process shares."""
        prefs['stored dialog choices'].pop(
            message_dialog.RememberedDialog.SAVE_EDITED_ARCHIVE, None)

    def _remember_answer(self, response):
        prefs['stored dialog choices'][
            message_dialog.RememberedDialog.SAVE_EDITED_ARCHIVE] = \
            int(response)
        self.addCleanup(self._forget_stored_answer)

    def test_a_change_that_has_not_been_written_is_one_to_save(self):
        self._ready()
        self.assertFalse(self.window.file_actions.has_unsaved_changes())
        self._swap_the_first_two()
        self.assertTrue(self.window.file_actions.has_unsaved_changes())

    def test_a_change_taken_back_is_nothing_to_save(self):
        """The first listing the undo stack kept is the book as it was
        opened, and an undo that empties the stack is back at it."""
        self._ready()
        self._swap_the_first_two()
        self.assertTrue(self.window.file_actions.undo())
        self.assertFalse(self.window.file_actions.has_unsaved_changes())

    def test_a_page_named_what_it_is_called_already_is_nothing_to_save(self):
        """Renaming a page back to the name of its own file leaves the
        packer nothing to do differently."""
        pages = self._ready()
        own_name = os.path.basename(pages[0])
        with self._quietly():
            self.assertEqual(self.window.file_actions.rename_page(
                1, 'Cover.png'), 'Cover.png')
            self.assertEqual(self.window.file_actions.rename_page(
                1, own_name), own_name)
        self.assertEqual(self.window.file_actions.page_names(), {})
        self.assertFalse(self.window.file_actions.has_unsaved_changes())

    def test_closing_the_book_offers_to_write_the_changes_first(self):
        """The offer made at the change itself is not the last word:
        closing is what throws the change away."""
        self._ready()
        self._swap_the_first_two()
        self.window.filehandler.close_file()
        self._pump()
        try:
            self.assertEqual(len(self._save_prompts()), 1,
                             'the change was thrown away without a word')
            self.assertTrue(self.window.filehandler.file_loaded,
                            'the book closed before the question was answered')
        finally:
            self._close_prompts()

    def test_saying_yes_on_the_way_out_writes_the_archive(self):
        self._ready()
        self._swap_the_first_two()
        self._remember_answer(Response.YES)
        with unittest.mock.patch.object(self.window.file_actions,
                                        'save_archive') as written:
            self.window.filehandler.close_file()
            self._pump()
        written.assert_called_once_with()
        self.assertFalse(self.window.filehandler.file_loaded,
                         'the book stayed open after the archive was written')

    def test_saying_no_on_the_way_out_closes_the_book_as_it_is(self):
        self._ready()
        self._swap_the_first_two()
        self._remember_answer(Response.NO)
        with unittest.mock.patch.object(self.window.file_actions,
                                        'save_archive') as written:
            self.window.filehandler.close_file()
            self._pump()
        written.assert_not_called()
        self.assertFalse(self.window.filehandler.file_loaded,
                         'the book was left open')

    def test_opening_another_book_over_it_offers_to_write_it_first(self):
        self._ready()
        self._swap_the_first_two()
        self.window.filehandler.open_file(
            get_testfile_path('archives', 'double-pages-test.cbz'))
        self._pump()
        try:
            self.assertEqual(len(self._save_prompts()), 1,
                             'the book was replaced without a word')
        finally:
            self._close_prompts()

    def test_turning_past_the_end_offers_to_write_the_changes_first(self):
        """Turning past the last page opens the next archive in the
        folder, which closed the book before the question about its
        changes was asked - and closed, it had no changes to ask about,
        so they were thrown away without a word."""
        self._ready()
        prefs['auto open next archive'] = True
        self._swap_the_first_two()
        opened = self.window.filehandler.get_path_to_base()
        self.window.next_book()
        self._pump()
        try:
            self.assertEqual(len(self._save_prompts()), 1,
                             'the next book was opened without a word')
            self.assertEqual(self.window.filehandler.get_path_to_base(),
                             opened, 'the book went before the answer')
            self._save_prompts()[0].emit('response', Response.NO)
            self._pump()
            self.assertTrue(wait_for(
                lambda: self.window.filehandler.get_path_to_base()
                not in (None, opened), seconds=10),
                'the next book was not opened after the answer')
        finally:
            self._close_prompts()

    def test_turning_back_past_the_start_offers_to_write_the_changes_first(self):
        self._ready()
        prefs['auto open next archive'] = True
        self.window.filehandler.open_file(
            get_testfile_path('archives', 'double-pages-test.cbz'))
        self._ready()
        self._swap_the_first_two()
        self.window.previous_book()
        self._pump()
        try:
            self.assertEqual(len(self._save_prompts()), 1,
                             'the previous book was opened without a word')
        finally:
            self._close_prompts()

    def test_which_book_or_folder_comes_next_follows_the_two_preferences(self):
        """Past either end of a book: the next archive in the folder if
        "auto open next archive" is set, and failing that the next
        folder if "auto open next directory" is - but from an archive
        only when both are set, so that archives alone do not lead out
        of their folder."""
        for (archive_open, next_archive, next_folder, found_archive,
             archive_tried, folder_tried) in (
                (True, True, True, True, True, False),
                (True, True, True, False, True, True),
                (True, False, True, False, False, False),
                (False, False, True, False, False, True),
                (False, True, False, False, True, False)):
            prefs['auto open next archive'] = next_archive
            prefs['auto open next directory'] = next_folder
            for method, archive_step, folder_step in (
                    ('_open_next_book', 'open_next_archive',
                     'open_next_directory'),
                    ('_open_previous_book', 'open_previous_archive',
                     'open_previous_directory')):
                with self.subTest(archive_open=archive_open,
                                  next_archive=next_archive,
                                  next_folder=next_folder,
                                  found_archive=found_archive,
                                  method=method), \
                        unittest.mock.patch.object(
                            self.window.filehandler, 'archive_type',
                            'zip' if archive_open else None), \
                        unittest.mock.patch.object(
                            self.window.filehandler, archive_step,
                            return_value=found_archive) as archive, \
                        unittest.mock.patch.object(
                            self.window.filehandler, folder_step) as folder:
                    getattr(self.window, method)()
                    self.assertEqual(archive_tried, archive.called)
                    self.assertEqual(folder_tried, folder.called)

    def test_turning_past_the_end_into_a_folder_offers_to_write_first(self):
        """With no archive after it, turning past the end walks on to
        the next folder - which moved the walk before anything asked
        about the book, and then threw its changes away."""
        first = os.path.join(self.tmp_dir, 'a')
        second = os.path.join(self.tmp_dir, 'b')
        os.mkdir(first)
        os.mkdir(second)
        book = os.path.join(first, 'book.zip')
        shutil.copy(NORMAL_ZIP, book)
        shutil.copy(get_testfile_path('images', '03-PNG-RGB.png'), second)
        prefs['auto open next archive'] = True
        prefs['auto open next directory'] = True
        self.window.filehandler.open_file(book)
        self._ready()
        self._swap_the_first_two()
        self.window.next_book()
        self._pump()
        try:
            self.assertEqual(len(self._save_prompts()), 1,
                             'the next folder was opened without a word')
            self.assertEqual(self.window.filehandler.get_path_to_base(), book,
                             'the book went before the answer')
            self._save_prompts()[0].emit('response', Response.NO)
            self._pump()
            self.assertTrue(wait_for(
                lambda: self.window.filehandler.get_path_to_base() == second,
                seconds=10), 'the next folder was not opened after the answer')
        finally:
            self._close_prompts()

    def test_quitting_offers_to_write_the_changes_first(self):
        """And the window stays until the question has been answered:
        it is the window the question stands against."""
        self._ready()
        self._swap_the_first_two()
        with unittest.mock.patch.object(self.window,
                                        'terminate_program') as quit_now:
            self.assertTrue(self.window.close_program(),
                            'the window went with the question still on it')
            self._pump()
            try:
                prompts = self._save_prompts()
                self.assertEqual(len(prompts), 1, 'MComix quit without a word')
                quit_now.assert_not_called()
                prompts[0].emit('response', Response.NO)
                self._pump()
            finally:
                self._close_prompts()
            quit_now.assert_called_once_with()

    def test_the_offer_is_made_once_for_the_close_that_follows_it(self):
        """A close reaches it more than once - quitting asks, and the
        file handler it closes asks again - and one answer stands for
        the whole of it."""
        self._ready()
        self._swap_the_first_two()
        closed = []
        self.window.file_actions.before_closing(
            lambda: (closed.append('first'),
                     self.window.file_actions.before_closing(
                         lambda: closed.append('again'))))
        self._pump()
        try:
            prompts = self._save_prompts()
            self.assertEqual(len(prompts), 1)
            prompts[0].emit('response', Response.NO)
            self._pump()
            self.assertEqual(len(self._save_prompts()), 0,
                             'the same close was asked about twice')
            self.assertEqual(closed, ['first', 'again'],
                             'the close waited for an answer of its own')
        finally:
            self._close_prompts()

    def test_a_close_asked_for_meanwhile_waits_for_the_same_answer(self):
        """Next archive pressed twice came in ahead of the answer and
        closed the book under the question.  The newest close is the
        one that runs."""
        self._ready()
        self._swap_the_first_two()
        closed = []
        self.window.file_actions.before_closing(lambda: closed.append('first'))
        self.window.file_actions.before_closing(lambda: closed.append('second'))
        self._pump()
        try:
            prompts = self._save_prompts()
            self.assertEqual(len(prompts), 1,
                             'the same close was asked about twice')
            self.assertEqual(closed, [], 'a close ran before the answer')
            prompts[0].emit('response', Response.NO)
            self._pump()
            self.assertEqual(closed, ['second'])
        finally:
            self._close_prompts()

    def test_a_change_made_afterwards_is_asked_about_again(self):
        self._ready()
        self._swap_the_first_two()
        self._remember_answer(Response.NO)
        self.window.file_actions.before_closing(lambda: None)
        self._pump()
        with self._quietly():
            self.assertTrue(self.window.file_actions.swap_pages(2, 3))
        self._forget_stored_answer()
        self.window.file_actions.before_closing(lambda: None)
        self._pump()
        try:
            self.assertEqual(len(self._save_prompts()), 1,
                             'the new change was let go without a word')
        finally:
            self._close_prompts()

    # -- Leaving a book with pages still picked out -----------------------

    def _leaving_prompts(self):
        return [window for window in prompts_over(self.window)
                if window.dialog_id == message_dialog.RememberedDialog
                .REMOVE_PICKED_OUT_PAGES]

    def _close_prompts(self):
        for dialog in self._delete_prompts_open():
            dialog.destroy()
        self._pump()

    def _delete_prompts_open(self):
        return self._leaving_prompts() + self._save_prompts()

    def test_previous_book_pressed_while_the_next_opens_goes_back(self):
        """Closing the book that goes runs what waits in the main loop,
        and the reader's next key is among it.  Previous book pressed
        right after Next came in while no book was open: it found none
        to go back from, went on to the previous folder under the book
        being opened, and two books' pages came into one window."""
        folder = os.path.join(self.tmp_dir, 'shelf')
        os.makedirs(folder)
        for name in ('A.cbz', 'B.cbz', 'C.cbz'):
            shutil.copy(NORMAL_ZIP, os.path.join(folder, name))
        handler = self.window.filehandler
        handler.open_file(os.path.join(folder, 'B.cbz'))
        self._ready()
        opened = []
        real = handler._open_file

        def recording(path, *args, **kwargs):
            opened.append(os.path.basename(path))
            return real(path, *args, **kwargs)

        with unittest.mock.patch.object(handler, '_open_file', recording):
            # Waiting in the main loop as a key press would, so that
            # the close of B is what delivers it.
            GLib.idle_add(lambda: self.window.previous_book() and False)
            self.window.next_book()
            self.assertTrue(wait_for(lambda: len(opened) == 2
                                     and not handler.file_opening
                                     and handler.file_loaded, seconds=20),
                            'Previous book opened nothing: %s' % opened)
            self._pump()
        self.assertEqual(opened, ['C.cbz', 'B.cbz'])
        self.assertEqual(os.path.basename(handler.get_path_to_base()), 'B.cbz')
        self.assertEqual(self.window.imagehandler.get_number_of_pages(),
                         len(self._pages()))

    def test_leaving_a_book_offers_to_remove_the_pages_picked_out(self):
        """Pages are picked out as a book goes by so that they can be
        dealt with together, and the end of the book is where that is."""
        self._ready()
        self.window.select_page(1)
        opened = []
        self.window._leaving_book(lambda: opened.append(True))
        self._pump()
        try:
            self.assertEqual(len(self._leaving_prompts()), 1,
                             'nothing offered to remove the pages')
            self.assertEqual(opened, [],
                             'it went on to the next book before answering')
        finally:
            self._close_prompts()

    def test_leaving_with_nothing_picked_out_asks_nothing(self):
        self._ready()
        opened = []
        self.window._leaving_book(lambda: opened.append(True))
        self._pump()
        self.assertEqual(self._leaving_prompts(), [])
        self.assertEqual(opened, [True], 'it did not go on to the next book')

    def test_leaving_a_book_that_cannot_be_written_asks_nothing(self):
        """An offer to remove pages that could then not be saved would
        take the book apart for nothing."""
        self._ready()
        self.window.select_page(1)
        opened = []
        with unittest.mock.patch.object(self.window.filehandler,
                                        'archive_type', constants.LHA):
            self.window._leaving_book(lambda: opened.append(True))
            self._pump()
        self.assertEqual(self._leaving_prompts(), [])
        self.assertEqual(opened, [True])

    def test_the_leaving_prompt_defaults_to_keeping_the_pages(self):
        """Enter must not take pages out of an archive."""
        self._ready()
        self.window.select_page(1)
        self.window._leaving_book(lambda: None)
        self._pump()
        try:
            prompt = self._leaving_prompts()[0]
            self.assertIs(prompt.get_default_widget(),
                          prompt.get_widget_for_response(Response.NO))
        finally:
            self._close_prompts()

    def test_keeping_them_leaves_the_book_as_it_was(self):
        before = self._ready()
        self.window.select_page(1)
        opened = []
        self.window._leaving_answered(Response.NO, lambda: opened.append(True))
        self._pump()
        self.assertEqual(self._pages(), before)
        self.assertEqual(opened, [True])

    def test_removing_them_takes_them_out_and_writes_the_archive(self):
        source = self._open_a_copy()
        before = self.window.imagehandler.get_number_of_pages()

        self.window.select_page(1)
        self.window.select_page(2)
        opened = []
        self.window._leaving_answered(Response.YES,
                                      lambda: opened.append(True))
        self._pump()

        self.assertEqual(self.window.imagehandler.get_number_of_pages(),
                         before - 2)
        with zipfile.ZipFile(source) as written:
            pages = [name for name in written.namelist()
                     if image_tools.is_image_file(name)]
        self.assertEqual(len(pages), before - 2,
                         'the archive on disk still holds the pages')
        self.assertEqual(opened, [True], 'it did not go on to the next book')

    # -- The other buttons ------------------------------------------------

    def _button(self, button, state=0):
        """Press and release <button> over the middle of the first page."""
        (left, top), (wide, high) = (
            self.window.layout.get_content_boxes()[0].get_position(),
            self.window.layout.get_content_boxes()[0].get_size())
        x, y = left + wide / 2, top + high / 2
        self.window.was_out_of_focus = False
        handler = self.window.event_handler
        handler.mouse_press_event(self._Click(button), 1, x, y)
        handler.mouse_release_event(self._Click(button, state), 1, x, y)
        self._pump()

    def _page(self):
        return self.window.imagehandler.get_current_page()

    def _turned_to(self, page):
        self.assertTrue(
            wait_for(lambda: self._page() == page
                     and not self.window._waiting_for_redraw, seconds=10),
            'on page %d, not %d' % (self._page(), page))

    def test_a_page_marked_to_be_skipped_is_turned_past(self):
        """An advertisement or a blank side could only be taken out of
        the book, which changes the archive (upstream merge request
        10)."""
        pages = self._ready()
        self._turned_to(1)
        skip = self.window.actiongroup.get_action('skip_page_popup')
        self.window.show_page_menu(self.window.page_area, 1, 1, 2)
        self.window.uimanager.popup.popdown()
        self.assertFalse(skip.get_active())
        skip.set_active(True)
        self.assertTrue(self.window.imagehandler.is_skipped(2))
        self.assertTrue(os.path.isfile(
            os.path.join(constants.DATA_DIR, 'page_marks.json')))
        # The book itself is as it was.
        self.assertEqual(pages, self._pages())
        self.assertFalse(self.window.file_actions.has_unsaved_changes())

        self.window.flip_page(+1)
        self._turned_to(3)
        self.window.flip_page(-1)
        self._turned_to(1)
        # Going to it is passed on the way the reader went.
        self.window.set_page(2)
        self._turned_to(3)

        # The menu shows the mark, and takes it off again.
        self.window.show_page_menu(self.window.page_area, 1, 1, 2)
        self.window.uimanager.popup.popdown()
        self.assertTrue(skip.get_active())
        skip.set_active(False)
        self.assertFalse(self.window.imagehandler.is_skipped(2))
        self.window.flip_page(-1)
        self._turned_to(2)

    def test_files_handed_over_by_another_mcomix_are_opened_and_shown(self):
        """What a second MComix does with its command line where "Open
        files in the window that is already open" is set."""
        self._ready()
        book = os.path.join(self.tmp_dir, 'Handed over.cbz')
        shutil.copy(NORMAL_ZIP, book)
        with unittest.mock.patch.object(self.window, 'present') as shown:
            self.window.open_from_outside([book], 2)
        shown.assert_called_once_with()
        self.assertTrue(wait_for(
            lambda: self.window.filehandler.get_path_to_base() == book
            and self.window.imagehandler.get_current_page() == 2, seconds=20))

        # Several are one book of just those, as on the command line.
        pictures = sample_pages(2)
        with unittest.mock.patch.object(self.window, 'present'):
            self.window.open_from_outside(pictures)
        self.assertTrue(wait_for(
            lambda: self.window.imagehandler.get_image_files() == pictures,
            seconds=20))

    def test_a_page_is_made_its_book_s_cover_in_the_library(self):
        """The cover was the picture the file names pointed to and no
        other; a book whose first picture is a banner could only be
        given another by rewriting the archive (upstream feature
        request 65)."""
        self._ready()
        self._turned_to(1)
        cover = self.window.actiongroup.get_action('library_cover_popup')
        library = backend.LibraryBackend()
        path, member = self.window.filehandler.page_identity(2)

        def menu_on(page):
            self.window.show_page_menu(self.window.page_area, 1, 1, page)
            self.window.uimanager.popup.popdown()

        # Left out for a book the library does not hold.
        menu_on(2)
        self.assertFalse(cover.get_sensitive())

        self.assertTrue(library.add_book(path))
        menu_on(2)
        self.assertTrue(cover.get_sensitive())
        self.assertFalse(cover.get_active())
        cover.set_active(True)
        self.assertEqual(member, library.get_chosen_cover(path))
        # The book itself is as it was.
        self.assertFalse(self.window.file_actions.has_unsaved_changes())

        # The menu shows the tick on that page and on no other.
        menu_on(3)
        self.assertFalse(cover.get_active())
        self.assertEqual(member, library.get_chosen_cover(path))
        menu_on(2)
        self.assertTrue(cover.get_active())

        # Another page takes its place, and unticking that one goes
        # back to the cover the library guessed.
        menu_on(3)
        cover.set_active(True)
        self.assertEqual(self.window.filehandler.page_identity(3)[1],
                         library.get_chosen_cover(path))
        menu_on(3)
        cover.set_active(False)
        self.assertIsNone(library.get_chosen_cover(path))

        # A picture in a folder is no book of the library's.
        with unittest.mock.patch.object(
                self.window.filehandler, 'page_identity',
                return_value=(path, '')):
            menu_on(2)
            self.assertFalse(cover.get_sensitive())

    def test_the_page_on_screen_marked_to_be_skipped_is_left_at_once(self):
        pages = len(self._ready())
        self.window.set_page(2)
        self._turned_to(2)
        skip = self.window.actiongroup.get_action('skip_page_popup')
        # Opened on the background: the page on screen is meant.
        self.window.show_page_menu(self.window.page_area, 1, 1, None)
        self.window.uimanager.popup.popdown()
        skip.set_active(True)
        self._turned_to(3)
        self.assertTrue(self.window.imagehandler.is_skipped(2))
        # At the end of the book the search turns round, and stays in
        # the book.
        self.window.set_page(pages)
        self._turned_to(pages)
        self.window.show_page_menu(self.window.page_area, 1, 1, None)
        self.window.uimanager.popup.popdown()
        with unittest.mock.patch.object(self.window, 'next_book') as left:
            skip.set_active(True)
            self._turned_to(pages - 1)
        left.assert_not_called()

    def _views(self):
        """The pages shown together, turning forward through the book
        in double page mode."""
        handler = self.window.imagehandler
        last = handler.get_number_of_pages()
        self.assertTrue(wait_for(
            lambda: all(handler.page_is_available(page)
                        for page in range(1, last + 1)), seconds=20))
        views, page = [], 1
        while page <= last:
            alone = page == last or handler.get_virtual_double_page(page)
            views.append((page,) if alone else (page, page + 1))
            page += 1 if alone else 2
        return views

    def test_a_page_marked_to_stand_alone_puts_the_pairs_after_it_in_step(self):
        """Which pages stand side by side follows from where the pairing
        started, so a book whose spreads fell on two views stayed out of
        step to its end (the "temporary double page" of upstream merge
        request 10)."""
        self._ready()
        alone = self.window.actiongroup.get_action('page_alone_popup')
        self.assertFalse(alone.get_sensitive(),
                         'offered with one page to a view')
        self.window.actiongroup.get_action('double_page').activate()
        try:
            self.assertTrue(alone.get_sensitive())
            self.assertEqual([(1,), (2, 3), (4,)], self._views())
            self.window.show_page_menu(self.window.page_area, 1, 1, 2)
            self.window.uimanager.popup.popdown()
            self.assertFalse(alone.get_active())
            alone.set_active(True)
            self.assertTrue(self.window.imagehandler.stands_alone(2))
            self.assertEqual([(1,), (2,), (3, 4)], self._views())
            # Turning back pairs the pages as turning forward did.
            self.assertEqual(2, self.window._previous_spread(3))
            self.assertEqual(1, self.window._previous_spread(2))
            self.assertEqual(3, self.window.imagehandler.spread_start(4))
            # The menu shows the mark, and takes it off again.
            self.window.show_page_menu(self.window.page_area, 1, 1, 2)
            self.window.uimanager.popup.popdown()
            self.assertTrue(alone.get_active())
            alone.set_active(False)
            self.assertEqual([(1,), (2, 3), (4,)], self._views())
        finally:
            prefs['default double page'] = False

    def test_a_page_beside_one_to_be_skipped_stands_alone(self):
        self._ready()
        self.window.popup_page = 3
        self.window.actiongroup.get_action('skip_page_popup').set_active(True)
        prefs['default double page'] = True
        try:
            handler = self.window.imagehandler
            self.assertTrue(handler.get_virtual_double_page(2))
            self.assertTrue(handler.get_virtual_double_page(3))
            self.assertFalse(handler.get_virtual_double_page(4))
        finally:
            prefs['default double page'] = False

    def test_the_first_and_last_page_actions_go_there(self):
        pages = len(self._ready())
        self.window.set_page(2)
        self._pump()
        self.window.actiongroup.get_action('last_page').activate()
        self._pump()
        self.assertEqual(pages, self._page())
        self.window.actiongroup.get_action('first_page').activate()
        self._pump()
        self.assertEqual(1, self._page())

    def test_turning_back_from_the_first_page_goes_to_the_book_before(self):
        self._ready()
        self.window.set_page(1)
        self._pump()
        with unittest.mock.patch.object(self.window, 'previous_book') as back:
            self.window.flip_page(-1)
        back.assert_called_once_with()
        self.assertEqual(1, self._page())

    def test_leaving_fullscreen_asks_the_window_to_leave_it(self):
        action = self.window.actiongroup.get_action('fullscreen')
        with unittest.mock.patch.object(self.window, 'fullscreen') as into, \
                unittest.mock.patch.object(self.window,
                                           'unfullscreen') as out:
            action.set_active(True)
            self._pump()
            action.set_active(False)
            self._pump()
        into.assert_called_once_with()
        out.assert_called_once_with()

    def _info_panel(self):
        with unittest.mock.patch.object(self.window.osd, 'show') as shown:
            self.window.show_info_panel()
        return [call.args[0] for call in shown.call_args_list]

    def test_the_info_panel_names_the_file_its_place_and_the_page(self):
        self._ready()
        self.window.set_page(2)
        self._pump()
        number, count = self.window.filehandler.get_file_number()
        self.assertGreater(count, 1, 'the archive stands alone')
        self.assertEqual(['01-ZIP-Normal.zip\n(%d / %d)\nPage 2 / 4'
                          % (number, count)], self._info_panel())

    def test_for_loose_images_it_leaves_out_the_place_of_the_file(self):
        self._folder_book(3)
        self.assertEqual([os.path.join('folder', '01.png') + '\n\nPage 1 / 3'],
                         self._info_panel())

    def test_with_no_book_open_it_shows_nothing(self):
        self.window.filehandler.close_file()
        self._pump()
        self.assertEqual([], self._info_panel())

    def test_the_window_goes_back_to_being_maximised(self):
        prefs['window maximized'] = True
        with unittest.mock.patch.object(self.window, 'maximize') as maximize, \
                unittest.mock.patch.object(type(self.window), 'is_maximized',
                                           return_value=False):
            self.assertTrue(self.window.restore_window_geometry())
        maximize.assert_called_once_with()

    def test_a_window_that_has_its_size_already_is_left_alone(self):
        prefs['window width'], prefs['window height'] = \
            self.window.get_window_size()
        prefs['window maximized'] = self.window.is_maximized()
        with unittest.mock.patch.object(self.window,
                                        'set_default_size') as sized:
            self.assertFalse(self.window.restore_window_geometry())
        sized.assert_not_called()

    def test_the_gap_between_two_pages_is_taken_and_drawn(self):
        prefs['space between two pages'] = 7
        with unittest.mock.patch.object(self.window, 'draw_image') as drawn:
            self.window.update_space()
        self.assertEqual(7, self.window._spacing)
        drawn.assert_called_once_with()

    def test_shift_and_a_click_turns_ten_pages_or_to_the_last(self):
        pages = len(self._ready())
        self._button(1, Gdk.ModifierType.SHIFT_MASK)
        self.assertEqual(min(11, pages), self._page())

    def test_shift_and_a_right_click_turns_back_ten_or_to_the_first(self):
        pages = len(self._ready())
        self.window.set_page(pages)
        self._pump()
        self._button(3, Gdk.ModifierType.SHIFT_MASK)
        self.assertEqual(max(1, pages - 10), self._page())

    def test_alt_and_a_right_click_turns_back_a_page(self):
        self._ready()
        self.window.set_page(3)
        self._pump()
        self._button(3, Gdk.ModifierType.ALT_MASK)
        self.assertEqual(2, self._page())

    def test_the_middle_button_holds_the_lens_while_it_is_down(self):
        self._ready()
        lens = self.window.actiongroup.get_action('lens')
        self.assertFalse(lens.get_active())
        self._press(2)
        self.assertTrue(lens.get_active())
        self.window.event_handler.mouse_release_event(self._Click(2), 1, 0, 0)
        self.assertFalse(lens.get_active())

    def test_another_button_puts_the_held_lens_away(self):
        """GTK answers a second button pressed while the middle one holds
        the lens up by cancelling the middle button's click, and sends
        neither that press nor either release as such: the lens stayed up
        once both buttons were let go (upstream bug 70).  Seen with real
        buttons through xdotool; the cancel is what reaches MComix."""
        self._ready()
        lens = self.window.actiongroup.get_action('lens')
        self._press(2)
        self.assertTrue(lens.get_active())
        self.window.event_handler.mouse_cancel_event(self._Click(2), None)
        self.assertFalse(lens.get_active())

    def test_a_right_click_opens_the_menu_over_the_page_under_it(self):
        self._ready()
        hold_open(self.window.popup)
        self.window.popup_page = None
        self._button(3)
        try:
            self.assertTrue(self.window.popup.get_visible(),
                            'the menu did not open')
            self.assertEqual(1, self.window.popup_page)
            self.assertEqual(1, self._page(), 'the page was turned as well')
        finally:
            self.window.popup.popdown()
            self._pump()

    def _menubar_item(self, action):
        """The menu bar's item for win.<action>, as (model, index)."""
        def find(model):
            for index in range(model.get_n_items()):
                named = model.get_item_attribute_value(
                    index, Gio.MENU_ATTRIBUTE_ACTION, None)
                if named is not None and named.get_string() == action:
                    return model, index
                for link in (Gio.MENU_LINK_SECTION, Gio.MENU_LINK_SUBMENU):
                    child = model.get_item_link(index, link)
                    found = child is not None and find(child)
                    if found:
                        return found
            return None
        return find(self.window.uimanager.menubar.get_menu_model())

    def test_the_file_menu_offers_to_delete_permanently(self):
        """SHIFT+Delete deleted for good with no menu item to show it
        could, beside the menu's Delete."""
        found = self._menubar_item('win.delete-permanently')
        self.assertIsNotNone(found, 'no menu item')
        model, index = found
        accelerator = model.get_item_attribute_value(index, 'accel', None)
        self.assertEqual('<Shift>Delete',
                         accelerator.get_string() if accelerator else None)
        action = self.window.actiongroup.get_action('delete_permanently')
        # The book is listed on a thread of its own, and the item turns
        # sensitive once it is open.
        self._ready()
        self.assertTrue(action.get_sensitive())
        with unittest.mock.patch.object(
                self.window.file_actions,
                '_ask_to_delete_permanently') as asked:
            action.activate()
        self.assertEqual(self.window.imagehandler.get_real_path(),
                         asked.call_args.args[0])
        self.window.filehandler.close_file()
        self._pump()
        self.assertFalse(action.get_sensitive(),
                         'enabled with nothing open to delete')

    def test_the_right_click_menu_describes_the_open_book(self):
        """The properties of the page and its book were reached from the
        File menu and ALT+Return alone, not from the menu opened on the
        page."""
        self.assertIn('win.properties',
                      self._menu_actions(_popup_model(self.window)))
        self._ready()
        self.assertTrue(
            self.window.actiongroup.get_action('properties').get_sensitive())

    def test_the_open_file_is_shown_in_the_file_manager(self):
        """Nothing led from the book being read to the folder it is in
        (upstream feature request 14)."""
        self.assertIsNotNone(
            self._menubar_item('win.open-containing-folder'), 'no menu item')
        self.assertIn('win.open-containing-folder-popup',
                      self._menu_actions(_popup_model(self.window)))
        action = self.window.actiongroup.get_action('open_containing_folder')
        popup = self.window.actiongroup.get_action(
            'open_containing_folder_popup')
        self._ready()
        self.assertTrue(action.get_sensitive())
        self.assertTrue(popup.get_sensitive())
        archive = self.window.filehandler.get_path_to_base()

        def shown(run):
            with unittest.mock.patch.object(
                    file_actions.Gtk, 'FileLauncher') as launcher:
                run()
            (shown_file,), _ = launcher.new.call_args
            self.assertIs(
                self.window,
                launcher.new.return_value.open_containing_folder
                .call_args.args[0])
            return shown_file.get_path()

        self.assertEqual(archive, shown(action.activate))
        # A page of an archive is a file in a temporary folder, which
        # is not where the reader keeps the book.
        self.window.popup_page = 2
        self.assertEqual(archive, shown(popup.activate))
        # In a folder of pictures every page is a file of its own.
        # Named beside the archive: a Gio.File answers with the path as
        # the system writes it, so one spelt with "/" comes back with
        # "\\" on Windows.
        def picture(page=None):
            return os.path.join(os.path.dirname(archive), '%s.png' % page)

        with unittest.mock.patch.object(
                self.window.filehandler, 'archive_type', None), \
                unittest.mock.patch.object(
                    self.window.imagehandler, 'get_path_to_page', picture):
            self.assertEqual(picture(2), shown(popup.activate))
            self.window.popup_page = None
            self.assertEqual(picture(None), shown(popup.activate))

        self.window.filehandler.close_file()
        self._pump()
        self.assertFalse(action.get_sensitive(),
                         'enabled with nothing open to show')
        self.assertFalse(popup.get_sensitive())

    def test_a_file_manager_that_does_not_answer_is_reported(self):
        launcher = unittest.mock.Mock()
        launcher.open_containing_folder_finish.side_effect = \
            GLib.Error.new_literal(Gtk.dialog_error_quark(), 'turned down',
                                   Gtk.DialogError.DISMISSED)
        with unittest.mock.patch.object(self.window.osd, 'show') as told:
            self.window.file_actions._shown_in_folder(launcher, None)
            # Turning the portal's question down is an answer.
            told.assert_not_called()
            launcher.open_containing_folder_finish.side_effect = \
                GLib.Error.new_literal(Gtk.dialog_error_quark(),
                                       'no file manager',
                                       Gtk.DialogError.FAILED)
            self.window.file_actions._shown_in_folder(launcher, None)
        self.assertIn('no file manager', told.call_args.args[0])

    def test_the_right_click_menu_offers_to_delete_a_page(self):
        self.assertIn('win.delete-page-popup',
                      self._menu_actions(_popup_model(self.window)))

    def test_the_right_click_menu_deletes_the_page_it_was_opened_over(self):
        before = self._ready()
        self.window.popup_page = 2
        with self._quietly():
            self.window.file_actions.delete_popup_page()
        self._pump()
        self.assertEqual(self._pages(), before[:1] + before[2:])

    def test_the_right_click_menu_offers_to_copy_the_page(self):
        self.assertIn('win.copy-page-popup',
                      self._menu_actions(_popup_model(self.window)))

    def test_the_right_click_menu_copies_the_page_it_was_opened_over(self):
        """The menu bar's Copy takes the view; the popup stands on one
        page, and takes that one, as its Save As and Delete page do."""
        self._ready()
        prefs['default double page'] = False
        self.window.set_page(2)
        self._pump()
        self.window.popup_page = 2
        copied = []
        with unittest.mock.patch.object(
                self.window.clipboard, 'copy',
                side_effect=lambda text, pixbuf: copied.append((text, pixbuf))):
            self.window.clipboard.copy_popup_page()

        self.assertEqual(len(copied), 1)
        text, pixbuf = copied[0]
        self.assertEqual(text,
                         self.window.imagehandler.get_path_to_page(2))
        self.assertIsNotNone(pixbuf)

    def test_copying_from_the_background_takes_the_whole_view(self):
        """Opened on the background around the pages, the menu stands on
        no page at all, and the view is what there is to copy."""
        self._ready()
        self.window.popup_page = None
        copied = []
        with unittest.mock.patch.object(
                self.window.clipboard, 'copy',
                side_effect=lambda text, pixbuf: copied.append((text, pixbuf))):
            self.window.clipboard.copy_popup_page()

        self.assertEqual(len(copied), 1)
        self.assertEqual(copied[0][0],
                         self.window.imagehandler.get_path_to_page())

    def test_the_right_click_menu_offers_to_move_the_file(self):
        self.assertIn('moveto.other',
                      self._menu_actions(_popup_model(self.window)))

    def test_the_file_menu_offers_to_move_the_file_too(self):
        """It was in the right-click menu alone, beside Delete and the
        rest of what is done to the file in the File menu."""
        self.assertIn('moveto.other',
                      self._menu_actions(self.window.uimanager.menubar
                                         .get_menu_model()))

    # -- Moving the file, or the archive it is a page of ------------------

    def _movable_book(self):
        """A copy of the fixture archive that a test may move about."""
        source = os.path.join(self.tmp_dir, 'Movable.cbz')
        shutil.copy(NORMAL_ZIP, source)
        self.window.filehandler.open_file(source)
        self._ready()
        return source

    def test_moving_the_archive_goes_on_reading_it_where_it_landed(self):
        """The page being read comes back, which is what makes this
        different from moving the file and opening it again by hand."""
        source = self._movable_book()
        destination = self._destination()
        self.window.set_page(3)
        self._pump()

        self.window.file_actions.move_current_file(destination)
        self._pump()

        moved = os.path.join(destination, 'Movable.cbz')
        self.assertTrue(os.path.isfile(moved))
        self.assertFalse(os.path.exists(source))
        # get_path_to_base() is set as the book opens, before its pages
        # have been listed, so the page is what there is to wait for.
        self.assertTrue(wait_for(
            lambda: self.window.imagehandler.get_current_page() == 3,
            seconds=20), 'the book did not come back to the page being read')
        self.assertEqual(self.window.filehandler.get_path_to_base(), moved)

    @unittest.skipUnless(os.path.isdir('/proc/self/fd'),
                         'the open descriptors are read from /proc')
    def test_nothing_holds_the_archive_open_when_it_is_moved(self):
        """Windows moves no file that is open, and the extractor kept the
        archive open for as long as the book was: moving it failed there
        with "being used by another process"."""
        source = self._movable_book()
        destination = self._destination()
        rename = os.rename
        renamed, held = [], []

        def moving(path, target):
            renamed.append(path)
            held.extend(_descriptors_on(path))
            return rename(path, target)

        with unittest.mock.patch('os.rename', moving):
            self.window.file_actions.move_current_file(destination)
        self._pump()
        self.assertTrue(os.path.isfile(os.path.join(destination,
                                                    'Movable.cbz')))
        self.assertFalse(os.path.exists(source))
        self.assertIn(source, renamed)
        self.assertEqual([], held)

    def _held_when_deleted(self, permanently):
        """Delete the archive as MComix does on Windows, and answer with
        the descriptors that held it as it went."""
        source = self._movable_book()
        held = []
        trash, remove = tools.move_to_trash, os.remove

        def trashing(path):
            held.extend(_descriptors_on(path))
            trash(path)

        def removing(path):
            held.extend(_descriptors_on(path))
            remove(path)

        actions = self.window.file_actions
        with unittest.mock.patch.object(sys, 'platform', 'win32'), \
                unittest.mock.patch.object(tools, 'move_to_trash', trashing), \
                unittest.mock.patch.object(file_actions.os, 'remove', removing):
            actions._delete_answered(
                Response.OK, source,
                actions._remove_permanently if permanently else None)
        self._pump()
        self.assertFalse(os.path.exists(source))
        return held

    @unittest.skipUnless(os.path.isdir('/proc/self/fd'),
                         'the open descriptors are read from /proc')
    def test_nothing_holds_the_archive_open_when_it_is_trashed(self):
        """Windows neither trashes nor deletes a file that is open, and
        the extractor holds the archive open while the book is."""
        self.assertEqual([], self._held_when_deleted(permanently=False))

    @unittest.skipUnless(os.path.isdir('/proc/self/fd'),
                         'the open descriptors are read from /proc')
    def test_nothing_holds_the_archive_open_when_it_is_deleted(self):
        self.assertEqual([], self._held_when_deleted(permanently=True))

    def _move_message(self, move):
        """Run <move>, which leaves a book where it is, and answer with
        the one message that says why."""
        move()
        self._pump()
        messages = prompts_over(self.window)
        self.assertEqual(1, len(messages), 'nothing said it did not move')
        self.addCleanup(messages[0].destroy)
        return messages[0]

    def _move_refused(self, destination):
        """Move the book into <destination>, which will not take it, and
        answer with what the message that says so gives as the reason."""
        source = self.window.filehandler.get_path_to_base()
        message = self._move_message(
            lambda: self.window.file_actions.move_current_file(destination))
        self.assertTrue(os.path.isfile(source), 'the book moved all the same')
        self.assertEqual([], prefs['recent move destinations'])
        return message._secondary.get_text()

    def test_a_name_taken_in_the_destination_is_said_to_be(self):
        self._movable_book()
        destination = self._destination()
        with open(os.path.join(destination, 'Movable.cbz'), 'wb'):
            pass
        self.assertEqual('A file of that name is there already.',
                         self._move_refused(destination))

    def test_a_destination_without_room_says_how_large_the_file_is(self):
        source = self._movable_book()
        destination = self._destination()
        full = OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        with unittest.mock.patch.object(file_mover, 'move_file',
                                        side_effect=full):
            reason = self._move_refused(destination)
        self.assertEqual('There is not enough room there: the file is %s.'
                         % tools.format_byte_size(os.path.getsize(source)),
                         reason)

    def test_any_other_refusal_gives_the_system_s_own_reason(self):
        self._movable_book()
        destination = self._destination()
        denied = OSError(errno.EACCES, os.strerror(errno.EACCES))
        with unittest.mock.patch.object(file_mover, 'move_file',
                                        side_effect=denied):
            self.assertEqual(str(denied), self._move_refused(destination))

    def test_a_destination_moved_to_is_offered_next_time(self):
        self._movable_book()
        destination = self._destination()

        self.window.file_actions.move_current_file(destination)
        self._pump()

        self.assertEqual(prefs['recent move destinations'], [destination])

    def test_a_bookmark_follows_a_book_that_is_moved(self):
        """A bookmark holds the path of the file it marks, and the book
        moved out from under it: opening the bookmark afterwards said
        the file was not there."""
        source = self._movable_book()
        destination = self._destination()
        store = bookmark_backend.BookmarksStore
        store.add_bookmark_by_values('Movable', source, 2, 4, None,
                                     datetime.datetime(2026, 1, 1))

        self.window.file_actions.move_current_file(destination)
        self._pump()

        moved = os.path.join(destination, 'Movable.cbz')
        self.assertEqual([bookmark._path
                          for bookmark in store.get_bookmarks()], [moved])

    def test_what_was_said_of_its_pages_follows_a_book_that_is_moved(self):
        """A page turned upright, or marked to be skipped, is kept by
        the path of its book, and the book moved out from under it: the
        page came back on its side, and was read again."""
        source = self._movable_book()
        destination = self._destination()
        identity = self.window.filehandler.page_identity(2)
        self.assertEqual(os.path.abspath(source), identity[0])
        page_rotations.remember(*identity, 90)
        page_marks.mark(*identity, page_marks.SKIP, True)
        reading_directions.remember(identity[0], True)

        self.window.file_actions.move_current_file(destination)
        self._pump()

        moved = os.path.join(destination, 'Movable.cbz')
        self.assertEqual(90, page_rotations.rotation(moved, identity[1]))
        self.assertTrue(
            page_marks.marked(moved, identity[1], page_marks.SKIP))
        self.assertIs(True, reading_directions.direction(moved))
        # And nothing is left behind for a book that takes its place.
        self.assertEqual(0, page_rotations.rotation(*identity))
        self.assertFalse(page_marks.marked(*identity, page_marks.SKIP))
        self.assertIsNone(reading_directions.direction(identity[0]))

    def test_the_recent_list_lets_go_of_the_path_a_book_has_left(self):
        """The book is opened again where it landed, which records that.
        The entry for where it was would open nothing."""
        source = self._movable_book()
        destination = self._destination()
        recent_menu = self.window.uimanager.recent

        with unittest.mock.patch.object(recent_menu,
                                        'remove_path') as forgotten:
            self.window.file_actions.move_current_file(destination)
            self._pump()

        forgotten.assert_called_once_with(source)

    def test_the_library_follows_a_book_that_is_moved(self):
        source = self._movable_book()
        destination = self._destination()
        library = backend.LibraryBackend()
        self.assertTrue(library.add_book(source))

        self.window.file_actions.move_current_file(destination)
        self._pump()

        self.assertIsNone(library.get_book_by_path(source))
        self.assertIsNotNone(library.get_book_by_path(
            os.path.join(destination, 'Movable.cbz')))

    def test_a_book_moved_to_the_folder_it_is_in_stays_and_says_nothing(self):
        """Other folder... offers the folder the book is in, which the
        menu does not, and the move was refused there: "A file of that
        name is there already", the book's own file."""
        source = self._movable_book()
        self.window.set_page(3)
        self._pump()
        # By another path to the same folder.
        folder = os.path.join(os.path.dirname(source), '.')

        self.window.file_actions.move_current_file(folder)
        self._pump()

        self.assertEqual([], prompts_over(self.window))
        self.assertTrue(os.path.isfile(source))
        self.assertEqual(source, self.window.filehandler.get_path_to_base())
        self.assertEqual(3, self.window.imagehandler.get_current_page())
        self.assertEqual(prefs['recent move destinations'], [])

    def test_the_library_leaves_a_book_in_the_folder_it_is_moved_to(self):
        """And moves the others."""
        shelf = os.path.join(self.tmp_dir, 'shelf')
        os.makedirs(shelf)
        books = [os.path.join(shelf, 'Here.cbz'),
                 os.path.join(self.tmp_dir, 'There.cbz')]
        for book in books:
            shutil.copy(NORMAL_ZIP, book)

        self.window.file_actions.move_books(books, shelf, self.window)
        self._pump()

        self.assertEqual([], prompts_over(self.window))
        self.assertEqual(['Here.cbz', 'There.cbz'], sorted(os.listdir(shelf)))

    def test_a_name_that_is_taken_stops_the_move_and_says_so(self):
        source = self._movable_book()
        destination = self._destination()
        with open(os.path.join(destination, 'Movable.cbz'), 'wb') as handle:
            handle.write(b'not the book')

        self.window.file_actions.move_current_file(destination)
        self._pump()

        self.assertTrue(os.path.isfile(source), 'the book moved anyway')
        self.assertEqual(len(prompts_over(self.window)), 1,
                         'nothing said why the move did not happen')
        self.assertEqual(prefs['recent move destinations'], [])
        # Left standing it would be answered by the next test that goes
        # looking for a dialog.
        for dialog in prompts_over(self.window):
            dialog.destroy()
        self._pump()

    def _replace_offered(self, move, destination):
        """Run <move> into <destination>, where a file holds the book's
        name (written here unless the test has put one there), and
        return the message that offers to replace it, Cancel its
        default."""
        taken = os.path.join(destination, 'Movable.cbz')
        if not os.path.exists(taken):
            with open(taken, 'wb') as handle:
                handle.write(b'not the book')
        message = self._move_message(move)
        self.assertEqual('A file of that name is there already.',
                         message._secondary.get_text())
        self.assertIs(message.get_default_widget(),
                      message.get_widget_for_response(Response.CANCEL))
        replace = message.get_widget_for_response(Response.OK)
        self.assertTrue(replace.has_css_class('destructive-action'))
        return message

    def test_a_name_taken_by_a_file_offers_to_replace_it(self):
        """The message offered Close alone: the reader had to remove the
        file by hand and move the book again."""
        source = self._movable_book()
        destination = self._destination()
        library = backend.LibraryBackend()
        self.assertTrue(library.add_book(source))
        moved = os.path.join(destination, 'Movable.cbz')
        shutil.copy(get_testfile_path('archives', 'double-pages-test.cbz'),
                    moved)
        self.assertNotEqual(os.path.getsize(NORMAL_ZIP),
                            os.path.getsize(moved))
        self.assertTrue(library.add_book(moved))
        self.window.set_page(3)
        self._pump()
        message = self._replace_offered(
            lambda: self.window.file_actions.move_current_file(destination),
            destination)

        message.get_widget_for_response(Response.OK).emit('clicked')
        self._pump()

        self.assertFalse(os.path.exists(source))
        self.assertEqual(os.path.getsize(NORMAL_ZIP), os.path.getsize(moved))
        self.assertTrue(wait_for(
            lambda: self.window.imagehandler.get_current_page() == 3,
            seconds=20), 'the book did not come back to the page being read')
        self.assertEqual(moved, self.window.filehandler.get_path_to_base())
        # The book's own row took the path the replaced file's held.
        self.assertIsNone(library.get_book_by_path(source))
        self.assertIsNotNone(library.get_book_by_path(moved))
        self.assertEqual([destination], prefs['recent move destinations'])

    def test_cancel_leaves_the_file_that_holds_the_name(self):
        source = self._movable_book()
        destination = self._destination()
        message = self._replace_offered(
            lambda: self.window.file_actions.move_current_file(destination),
            destination)

        message.get_widget_for_response(Response.CANCEL).emit('clicked')
        self._pump()

        self.assertTrue(os.path.isfile(source))
        with open(os.path.join(destination, 'Movable.cbz'), 'rb') as handle:
            self.assertEqual(b'not the book', handle.read())

    def test_the_library_replaces_a_file_that_holds_a_book_s_name(self):
        """A book that is not open, as the library's "Move to" moves
        it."""
        source = os.path.join(self.tmp_dir, 'Movable.cbz')
        shutil.copy(NORMAL_ZIP, source)
        destination = self._destination()
        message = self._replace_offered(
            lambda: self.window.file_actions.move_books(
                [source], destination, self.window), destination)

        message.get_widget_for_response(Response.OK).emit('clicked')
        self._pump()

        self.assertFalse(os.path.exists(source))
        self.assertEqual(os.path.getsize(NORMAL_ZIP), os.path.getsize(
            os.path.join(destination, 'Movable.cbz')))

    def _move_name_asked(self, message):
        """Press Rename on the move's <message>, and return the dialog
        that asks for the name."""
        message.get_widget_for_response(Response.APPLY).emit('clicked')
        self._pump()
        dialogs = prompts_over(self.window)
        self.assertEqual(1, len(dialogs), 'nothing asked for a name')
        self.addCleanup(dialogs[0].destroy)
        return dialogs[0]

    def test_rename_moves_the_book_under_the_first_free_numbered_name(self):
        source = self._movable_book()
        destination = self._destination()
        with open(os.path.join(destination, 'Movable (1).cbz'), 'wb'):
            pass
        message = self._replace_offered(
            lambda: self.window.file_actions.move_current_file(destination),
            destination)
        dialog = self._move_name_asked(message)
        self.assertEqual('Movable (2).cbz', self._entry_of(dialog).get_text())

        dialog.get_widget_for_response(Response.OK).emit('clicked')
        self._pump()

        moved = os.path.join(destination, 'Movable (2).cbz')
        self.assertFalse(os.path.exists(source))
        self.assertEqual(os.path.getsize(NORMAL_ZIP), os.path.getsize(moved))
        with open(os.path.join(destination, 'Movable.cbz'), 'rb') as handle:
            self.assertEqual(b'not the book', handle.read())
        self.assertTrue(wait_for(
            lambda: self.window.filehandler.get_path_to_base() == moved))

    def test_the_taken_name_typed_back_offers_to_replace_the_file(self):
        """The reader who thinks better of a new name can still write
        over the file, from the dialog that asks for one."""
        source = self._movable_book()
        destination = self._destination()
        message = self._replace_offered(
            lambda: self.window.file_actions.move_current_file(destination),
            destination)
        dialog = self._move_name_asked(message)
        self._typed_in(dialog, 'Movable')
        self.assertFalse(dialog.get_widget_for_response(Response.OK)
                         .get_visible())
        self.assertFalse(dialog.get_widget_for_response(rename_dialog.SWAP)
                         .get_visible())
        replaces = dialog.get_widget_for_response(rename_dialog.REPLACE)
        self.assertTrue(replaces.get_visible())

        replaces.emit('clicked')
        self._pump()

        self.assertFalse(os.path.exists(source))
        self.assertEqual(os.path.getsize(NORMAL_ZIP), os.path.getsize(
            os.path.join(destination, 'Movable.cbz')))

    def test_the_library_moves_a_book_under_another_name(self):
        source = os.path.join(self.tmp_dir, 'Movable.cbz')
        shutil.copy(NORMAL_ZIP, source)
        destination = self._destination()
        message = self._replace_offered(
            lambda: self.window.file_actions.move_books(
                [source], destination, self.window), destination)
        dialog = self._move_name_asked(message)
        self._typed_in(dialog, 'Other')

        dialog.get_widget_for_response(Response.OK).emit('clicked')
        self._pump()

        self.assertFalse(os.path.exists(source))
        self.assertTrue(os.path.isfile(os.path.join(destination, 'Other.cbz')))

    def test_a_folder_that_holds_the_name_is_not_offered_to_be_replaced(self):
        self._movable_book()
        destination = self._destination()
        os.makedirs(os.path.join(destination, 'Movable.cbz'))
        message = self._move_message(
            lambda: self.window.file_actions.move_current_file(destination))
        self.assertIsNone(message.get_widget_for_response(Response.OK))
        # A new name is still offered, and the folder's refused there.
        dialog = self._move_name_asked(message)
        self._typed_in(dialog, 'Movable')
        for response in (Response.OK, rename_dialog.REPLACE):
            with self.subTest(response=response):
                self.assertFalse(dialog.get_widget_for_response(response)
                                 .get_visible())

    def test_a_loose_image_is_asked_a_new_name_as_a_file(self):
        """The dialog asked to rename an archive where the reader had
        moved an image."""
        self._loose_book('loose_move')
        destination = self._destination()
        with open(os.path.join(destination, '0.png'), 'wb'):
            pass
        dialog = self._move_name_asked(self._move_message(
            lambda: self.window.file_actions.move_current_file(destination)))
        self.assertEqual('Rename file?', dialog._primary.get_text())
        self.assertEqual('0 (1).png', self._entry_of(dialog).get_text())

    def _movable_changed_book(self):
        """A movable book with two pages swapped and not written."""
        source = self._movable_book()
        with zipfile.ZipFile(source) as archive:
            before = archive.namelist()
        self._swap_the_first_two()
        return source, before

    def test_a_change_not_written_is_saved_before_the_book_moves(self):
        """The offer to write the book out came once the file had moved,
        and the save then wrote to the path the file had left: a new
        archive stood where the old one was, and the one that moved
        held the pages as they were."""
        source, before = self._movable_changed_book()
        destination = self._destination()
        self._remember_answer(Response.YES)

        self.window.file_actions.move_current_file(destination)
        moved = os.path.join(destination, 'Movable.cbz')
        self.assertTrue(wait_for(
            lambda: self.window.filehandler.get_path_to_base() == moved
            and self.window.imagehandler.get_number_of_pages() > 2,
            seconds=20), 'the book did not open where it landed')
        self._pump()

        self.assertFalse(os.path.exists(source),
                         'the save wrote a new archive where it was')
        with zipfile.ZipFile(moved) as archive:
            self.assertNotEqual(before, archive.namelist(),
                                'the change was not written')

    def test_a_save_that_is_stopped_keeps_the_book_where_it_is(self):
        """Stopping the save says to keep the archive as it was, as it
        does for a close."""
        source, before = self._movable_changed_book()
        destination = self._destination()
        self._remember_answer(Response.YES)
        with unittest.mock.patch.object(
                self.window.file_actions, 'save_archive_asking',
                side_effect=lambda then: (
                    setattr(self.window.file_actions, '_save_stopped', True),
                    then(False))):
            self.window.file_actions.move_current_file(destination)
            self._pump()

        self.assertTrue(os.path.isfile(source),
                        'the book moved though the save was stopped')
        self.assertEqual(os.listdir(destination), [])

    # -- Renaming the archive being read -----------------------------------

    def _rename_book_as(self, typed):
        """Rename the open archive as if <typed> were typed and OK
        pressed, and answer with the clash the dialog was handed."""
        asked = {}

        def ask(parent, *, title, prompt, name, clash, answered):
            asked['name'] = name
            asked['clash'] = clash
            answered(Response.OK, typed)

        with unittest.mock.patch.object(rename_dialog, 'ask', ask):
            self.window.file_actions.rename_book()
        self._pump()
        return asked

    def test_renaming_the_archive_goes_on_reading_it_under_its_new_name(self):
        source = self._movable_book()
        library = backend.LibraryBackend()
        self.assertTrue(library.add_book(source))
        self.window.set_page(3)
        self._pump()

        asked = self._rename_book_as('Renamed.cbz')

        self.assertEqual(asked['name'], 'Movable.cbz')
        renamed = os.path.join(self.tmp_dir, 'Renamed.cbz')
        self.assertTrue(os.path.isfile(renamed))
        self.assertFalse(os.path.exists(source))
        self.assertTrue(wait_for(
            lambda: self.window.imagehandler.get_current_page() == 3,
            seconds=20), 'the book did not come back to the page being read')
        self.assertEqual(self.window.filehandler.get_path_to_base(), renamed)
        self.assertIsNone(library.get_book_by_path(source))
        self.assertIsNotNone(library.get_book_by_path(renamed))

    def test_renaming_a_rar_set_renames_every_volume(self):
        """The RAR reader finds each volume by the name of the one
        before: the first one renamed alone would not open, and the
        rest were listed nowhere."""
        folder, _volumes = self._volume_set()
        self._rename_book_as('Renamed')
        self.assertEqual(['Renamed.part1.rar', 'Renamed.part2.rar',
                          'Renamed.part3.rar'], sorted(os.listdir(folder)))
        renamed = os.path.join(folder, 'Renamed.part1.rar')
        self.assertTrue(wait_for(
            lambda: self.window.filehandler.get_path_to_base() == renamed
            and self.window.imagehandler.get_number_of_pages() > 0,
            seconds=20), 'the renamed set did not open')

    def test_a_rar_set_with_a_volume_s_new_name_taken_is_not_renamed(self):
        folder, volumes = self._volume_set()
        with open(os.path.join(folder, 'Renamed.part3.rar'), 'wb') as taken:
            taken.write(b'not the book')
        asked = self._rename_book_as('Renamed')
        self.assertIsNotNone(asked['clash']('Renamed'))
        self.assertIsNone(asked['clash']('Other'))
        for dialog in prompts_over(self.window):
            dialog.destroy()
        self.assertTrue(all(os.path.isfile(volume) for volume in volumes))
        self.assertFalse(os.path.exists(
            os.path.join(folder, 'Renamed.part1.rar')))

    def test_a_volume_that_will_not_be_renamed_takes_the_others_back(self):
        folder, volumes = self._volume_set()
        rename = os.rename

        def refused(source, target):
            if source == volumes[2]:
                raise PermissionError(errno.EACCES,
                                      os.strerror(errno.EACCES), source)
            rename(source, target)

        with unittest.mock.patch('os.rename', refused):
            self._rename_book_as('Renamed')
        for dialog in prompts_over(self.window):
            dialog.destroy()
        self.assertEqual(['Set.part1.rar', 'Set.part2.rar', 'Set.part3.rar'],
                         sorted(os.listdir(folder)))

    def test_a_name_without_an_extension_keeps_the_archive_s_own(self):
        self._movable_book()
        self._rename_book_as('Renamed')
        self.assertTrue(os.path.isfile(
            os.path.join(self.tmp_dir, 'Renamed.cbz')))

    def test_a_name_another_file_holds_is_flagged_and_refused(self):
        source = self._movable_book()
        taken = os.path.join(self.tmp_dir, 'Taken.cbz')
        with open(taken, 'wb') as handle:
            handle.write(b'not the book')

        with unittest.mock.patch.object(rename_dialog, 'ask') as ask:
            self.window.file_actions.rename_book()
        clash = ask.call_args.kwargs['clash']
        self.assertIsNotNone(clash('Taken'))
        self.assertFalse(clash('Taken').answers,
                         'a file outside the book cannot be swapped or replaced')
        self.assertIsNone(clash('Free'))
        self.assertIsNone(clash('Movable.cbz'))

        # Taken between the question and the answer.
        self.window.file_actions._rename_book_now(source, 'Taken.cbz')
        self._pump()
        self.assertTrue(os.path.isfile(source))
        with open(taken, 'rb') as handle:
            self.assertEqual(handle.read(), b'not the book')
        self.assertEqual(len(prompts_over(self.window)), 1,
                         'nothing said why the rename did not happen')
        for dialog in prompts_over(self.window):
            dialog.destroy()
        self._pump()

    def test_books_the_library_moves_take_their_records_along(self):
        """The book being read among them is reopened where it landed,
        at its page; the others are moved where they lie, and one whose
        name is taken at the destination stays, and is said why."""
        source = self._movable_book()
        self.window.set_page(3)
        self._pump()
        library = backend.LibraryBackend()
        destination = self._destination()
        others = []
        for name in ('Other.cbz', 'Taken.cbz'):
            other = os.path.join(self.tmp_dir, name)
            shutil.copy(NORMAL_ZIP, other)
            self.assertTrue(library.add_book(other))
            others.append(other)
        with open(os.path.join(destination, 'Taken.cbz'), 'wb') as handle:
            handle.write(b'not the book')
        self.assertTrue(library.add_book(source))
        moved = []

        def listener(*paths):
            moved.append(paths)

        library.book_moved += listener
        self.addCleanup(library.book_moved.__isub__, listener)

        self.window.file_actions.move_books(
            [source, *others], destination, self.window)
        self._pump()

        landed = os.path.join(destination, 'Movable.cbz')
        other = os.path.join(destination, 'Other.cbz')
        self.assertEqual([(others[0], other), (source, landed)], moved)
        self.assertIsNotNone(library.get_book_by_path(other))
        self.assertIsNotNone(library.get_book_by_path(landed))
        self.assertTrue(os.path.isfile(others[1]), 'a taken name moved')
        self.assertEqual(len(prompts_over(self.window)), 1,
                         'nothing said why a book did not move')
        for dialog in prompts_over(self.window):
            dialog.destroy()
        self.assertTrue(wait_for(
            lambda: self.window.imagehandler.get_current_page() == 3,
            seconds=20), 'the book did not come back to the page being read')
        self.assertEqual(self.window.filehandler.get_path_to_base(), landed)

    def test_a_book_not_being_read_is_renamed_where_it_lies(self):
        """As the library asks for it: the book being read stays open,
        and the renamed one's records follow it."""
        source = self._movable_book()
        other = os.path.join(self.tmp_dir, 'Other.cbz')
        shutil.copy(NORMAL_ZIP, other)
        library = backend.LibraryBackend()
        self.assertTrue(library.add_book(other))
        recent = self.window.uimanager.recent
        recent.add_path(other)
        # Added once GIO has read what kind of file it is.
        self.assertTrue(wait_for(lambda: recent._manager.has_item(
            Gio.File.new_for_path(other).get_uri())))

        def ask(parent, *, title, prompt, name, clash, answered):
            self.assertEqual(name, 'Other.cbz')
            answered(Response.OK, 'Renamed')

        with unittest.mock.patch.object(rename_dialog, 'ask', ask):
            self.window.file_actions.ask_to_rename_book(other, self.window)
        self._pump()

        renamed = os.path.join(self.tmp_dir, 'Renamed.cbz')
        self.assertTrue(os.path.isfile(renamed))
        self.assertFalse(os.path.exists(other))
        self.assertIsNotNone(library.get_book_by_path(renamed))
        self.assertTrue(recent._manager.has_item(
            Gio.File.new_for_path(renamed).get_uri()))
        self.assertFalse(recent._manager.has_item(
            Gio.File.new_for_path(other).get_uri()))
        self.assertEqual(self.window.filehandler.get_path_to_base(), source)

    def test_a_change_not_written_is_saved_before_the_archive_is_renamed(self):
        source, before = self._movable_changed_book()
        self._remember_answer(Response.YES)

        self._rename_book_as('Renamed.cbz')
        renamed = os.path.join(self.tmp_dir, 'Renamed.cbz')
        self.assertTrue(wait_for(
            lambda: self.window.filehandler.get_path_to_base() == renamed
            and self.window.imagehandler.get_number_of_pages() > 2,
            seconds=20), 'the book did not open under its new name')
        self._pump()

        self.assertFalse(os.path.exists(source))
        with zipfile.ZipFile(renamed) as archive:
            self.assertNotEqual(before, archive.namelist())

    def test_only_an_archive_is_offered_to_be_renamed(self):
        """A folder of images has no one file to rename."""
        action = self.window.uimanager._actions.get_action('rename_book')
        self._ready()
        self.assertTrue(action.get_sensitive())
        self.window.filehandler.open_file(
            get_testfile_path('images', '03-PNG-RGB.png'))
        self.assertTrue(wait_for(
            lambda: self.window.filehandler.file_loaded
            and self.window.filehandler.archive_type is None, seconds=20))
        self._pump()
        self.assertFalse(action.get_sensitive())

    def test_the_menus_offer_to_rename_the_archive(self):
        for menu in (self.window.uimanager.menubar.get_menu_model(),
                     _popup_model(self.window)):
            self.assertIn('win.rename-book', self._menu_actions(menu))

    def test_a_move_that_fails_leaves_the_changes_to_be_asked_about(self):
        """The answer on the way out was for a book that was leaving;
        one that stays asks again when it is closed."""
        source, before = self._movable_changed_book()
        destination = self._destination()
        with open(os.path.join(destination, 'Movable.cbz'), 'wb') as handle:
            handle.write(b'not the book')
        self._remember_answer(Response.NO)
        self.window.file_actions.move_current_file(destination)
        self._pump()
        for dialog in prompts_over(self.window):
            dialog.destroy()
        self._pump()
        self._forget_stored_answer()

        self.window.filehandler.close_file()
        self._pump()
        try:
            self.assertEqual(len(self._save_prompts()), 1,
                             'the change was thrown away without a word')
        finally:
            self._close_prompts()

    def _drag(self, start, end, state):
        """Press at <start>, move, and release at <end>, holding <state>."""
        handler = self.window.event_handler
        self.window.was_out_of_focus = False
        handler.mouse_press_event(self._Click(1), 1, *start)
        handler.mouse_release_event(self._Click(1, state), 1, *end)
        self._pump()

    def _spread_points(self):
        """The middle of each of the two pages on screen."""
        boxes = self.window.layout.get_content_boxes()
        self.assertEqual(len(boxes), 2, 'two pages are not on screen')
        scrolled_x, scrolled_y = self.window.scroll_offset()
        points = []
        for content in boxes:
            left, top = content.get_position()
            width, height = content.get_size()
            points.append((left + width / 2 - scrolled_x,
                           top + height / 2 - scrolled_y))
        return points

    def test_dragging_a_page_onto_the_other_swaps_the_two(self):
        """A spread whose halves arrived the wrong way round is put
        right by dragging one onto the other."""
        prefs['default double page'] = True
        try:
            before = self._ready()
            self.window.set_page(2)
            self.assertTrue(wait_for(
                lambda: len(self.window.layout.get_content_boxes()) == 2))
            first, second = self._spread_points()

            with self._quietly():
                self._drag(first, second, Gdk.ModifierType.CONTROL_MASK
                           | Gdk.ModifierType.SHIFT_MASK)

            self.assertEqual(self._pages(),
                             [before[0], before[2], before[1]] + before[3:])
        finally:
            prefs['default double page'] = False

    def test_a_drag_that_ends_where_it_started_swaps_nothing(self):
        prefs['default double page'] = True
        try:
            before = self._ready()
            self.window.set_page(2)
            self.assertTrue(wait_for(
                lambda: len(self.window.layout.get_content_boxes()) == 2))
            first, _second = self._spread_points()

            self._drag(first, (first[0] + 20, first[1] + 20),
                       Gdk.ModifierType.CONTROL_MASK
                       | Gdk.ModifierType.SHIFT_MASK)

            self.assertEqual(self._pages(), before)
        finally:
            prefs['default double page'] = False

    def test_a_plain_drag_still_moves_the_view(self):
        """Panning is what a drag without the modifiers does, and the
        swap must not have taken it."""
        self._ready()
        self._pump()
        scrolled = self._dragged_to(Gdk.ModifierType.BUTTON1_MASK, 10, 10)
        self.assertTrue(scrolled, 'the view did not move')

    def test_a_drag_that_swaps_does_not_move_the_view(self):
        self._ready()
        self._pump()
        scrolled = self._dragged_to(Gdk.ModifierType.BUTTON1_MASK
                                    | Gdk.ModifierType.CONTROL_MASK
                                    | Gdk.ModifierType.SHIFT_MASK, 10, 10)
        self.assertEqual(scrolled, [], 'the pages moved under the drag')

    # -- Storing the open book's PNG pages as WebP -------------------------

    def _book_of(self, pages, name='Pictures.cbz'):
        """Open a book of <pages>, a mapping of each name to its bytes,
        and answer with its path once its pages are listed."""
        path = os.path.join(self.tmp_dir, name)
        with zipfile.ZipFile(path, 'w') as book:
            for page, data in pages.items():
                book.writestr(page, data)
        self.window.filehandler.open_file(path)
        self.assertTrue(wait_for(
            lambda: self.window.filehandler.get_path_to_base() == path
            and self.window.imagehandler.get_number_of_pages()
            == len(pages), seconds=20), 'the book never listed its pages')
        self._pump()
        return path

    def _png_book(self):
        return self._book_of({'01.png': line_art_png(),
                              'art/02.png': line_art_png(size=(200, 300)),
                              '03.png': line_art_png(size=(220, 300))})

    def _store_as_webp(self, response=Response.OK, action='store_webp'):
        """Give the File menu's command <action> and answer its question
        with <response>; answer with the progress dialog once it is
        done, or None where there is none."""
        self.window.actiongroup.get_action(action).activate()
        self._pump()
        prompt, = visible_prompts()
        prompt.response(response)
        self._pump()
        return self._progress_done()

    def _progress_done(self):
        """The progress dialog of the books being written, once it is
        done, or None where there is none."""
        progress = [window for window in Gtk.Window.list_toplevels()
                    if isinstance(window, webp_dialog._ProgressDialog)]
        if not progress:
            return None
        self.addCleanup(progress[0].destroy)
        self.assertTrue(wait_for(lambda: progress[0].finished, seconds=20))
        self._pump()
        return progress[0]

    def _menu_bar_item(self, action):
        """What hides the menu bar's item for <action>, or None where
        nothing does; KeyError where the menu bar has no such item."""
        def items(model):
            for index in range(model.get_n_items()):
                found = model.get_item_attribute_value(
                    index, Gio.MENU_ATTRIBUTE_ACTION, None)
                if found is not None and found.get_string() == action:
                    hidden = model.get_item_attribute_value(
                        index, 'hidden-when', None)
                    yield hidden.get_string() if hidden else None
                links = model.iterate_item_links(index)
                while links.next():
                    yield from items(links.get_value())
        for hidden in items(self.window.menubar.get_menu_model()):
            return hidden
        raise KeyError(action)

    def test_storing_pages_as_webp_is_offered_only_where_it_applies(self):
        """For an archive with PNG pages it can write back, and left out
        of the File menu otherwise rather than greyed."""
        store = self.window.actiongroup.get_action('store_webp')
        self.assertEqual('action-disabled',
                         self._menu_bar_item('win.store-webp'))
        self._png_book()
        self.assertTrue(store.get_sensitive())
        picture = io.BytesIO()
        Image.new('RGB', (64, 64), 'white').save(picture, 'WEBP')
        self._book_of({'01.webp': picture.getvalue()}, 'Photos.cbz')
        self.assertFalse(store.get_sensitive(), 'offered with no PNG page')
        picture = io.BytesIO()
        Image.new('P', (64, 64)).save(picture, 'GIF')
        self._book_of({'01.gif': picture.getvalue()}, 'Drawn.cbz')
        self.assertTrue(store.get_sensitive(), 'not offered for a GIF page')
        picture = io.BytesIO()
        Image.new('RGB', (64, 64), 'white').save(picture, 'JPEG')
        self._book_of({'01.jpg': picture.getvalue()}, 'Scans.cbz')
        # Only where jpegtran is there to optimise it.
        self.assertEqual(archive_packer._optimises_jpegs(),
                         store.get_sensitive())
        # Nor for a book opened with a password: the command asks for none.
        path = self._png_book()
        archive_password.remember(path, 'secret')
        self.addCleanup(archive_password.forget, path)
        self.window.uimanager.set_sensitivities()
        self.assertFalse(store.get_sensitive(), 'offered for an encrypted book')

    def test_storing_pages_as_webp_goes_on_at_the_page_being_read(self):
        """The book is opened again where it was read, though the page
        is called something else now, and so are its bookmarks."""
        path = self._png_book()
        # The third page: a folder sorts after the pages beside it.
        self.window.set_page(3)
        self._pump()
        bookmark_backend.BookmarksStore.add_current_to_bookmarks()
        self._pump()

        progress = self._store_as_webp()

        self.assertTrue(progress._status.get_text().startswith(
            '1 book stored with WebP pages'))
        with zipfile.ZipFile(path) as book:
            self.assertEqual(['01.webp', '03.webp', 'art/02.webp'],
                             sorted(book.namelist()))
        self.assertTrue(wait_for(
            lambda: (self.window.imagehandler.get_path_to_page(3) or '')
            .endswith('02.webp')
            and self.window.imagehandler.get_current_page() == 3,
            seconds=20), 'the book did not come back at the page read')
        bookmark, = bookmark_backend.BookmarksStore.get_bookmarks()
        self.assertEqual('art/02.webp', bookmark._member)

    def test_repacking_goes_on_reading_the_zip_at_the_page_read(self):
        """A tar book repacked is a .cbz in its place, and the book is
        opened again there, where it was read."""
        path = os.path.join(self.tmp_dir, 'Pictures.cbt')
        with tarfile.open(path, 'w') as book:
            for number in (1, 2, 3):
                data = line_art_png(size=(200 + number, 300))
                member = tarfile.TarInfo('%02d.png' % number)
                member.size = len(data)
                book.addfile(member, io.BytesIO(data))
        self.window.filehandler.open_file(path)
        self.assertTrue(wait_for(
            lambda: self.window.imagehandler.get_number_of_pages() == 3,
            seconds=20), 'the book never listed its pages')
        self._pump()
        self.window.set_page(2)
        self._pump()
        repack = self.window.actiongroup.get_action('repack_book')
        self.assertTrue(repack.get_sensitive())

        self.assertIsNotNone(self._store_as_webp(action='repack_book'))

        zipped = os.path.join(self.tmp_dir, 'Pictures.cbz')
        self.assertTrue(zipfile.is_zipfile(zipped))
        self.assertFalse(os.path.exists(path), 'the tar is still there')
        self.assertTrue(wait_for(
            lambda: self.window.filehandler.get_path_to_base() == zipped
            and self.window.imagehandler.get_current_page() == 2,
            seconds=20), 'the book did not come back at the page read')

    def test_shrinking_goes_on_reading_the_book_shrunk(self):
        """The open book is read by the window, written once the reader
        says Shrink, and opened again at the page being read."""
        path = self._book_of({
            '01.jpg': encoded(drawn_page(1, (1000, 1500)), 'JPEG',
                              quality=95),
            '02.png': line_art_png(size=(200, 300))})
        self.window.set_page(2)
        self._pump()
        self.enterContext(unittest.mock.patch.dict(
            prefs, {'shrink page height': 600, 'shrink least share': 0}))
        self.enterContext(unittest.mock.patch.object(
            tools, 'trash_refuses', lambda path: False))
        self.enterContext(unittest.mock.patch.object(
            tools, 'move_to_trash', os.remove))

        self.window.actiongroup.get_action('shrink_pages').activate()
        self._pump()
        asked, = [window for window in Gtk.Window.list_toplevels()
                  if isinstance(window, shrink_dialog.ShrinkDialog)]
        self.addCleanup(asked.destroy)
        asked.response(shrink_dialog._FIND)
        self.assertTrue(wait_for(lambda: asked.surveyed, seconds=20))
        self._pump()
        self.assertEqual([path], asked.ticked())
        asked.response(Response.OK)
        self._pump()
        self.assertIsNotNone(self._progress_done())

        with zipfile.ZipFile(path) as book:
            self.assertIn('01.webp', book.namelist())
        self.assertTrue(wait_for(
            lambda: self.window.filehandler.get_path_to_base() == path
            and self.window.imagehandler.get_current_page() == 2,
            seconds=20), 'the book did not come back at the page read')

    def test_storing_pages_as_webp_can_be_called_off(self):
        path = self._png_book()
        with open(path, 'rb') as book:
            before = book.read()
        self.assertIsNone(self._store_as_webp(Response.CANCEL))
        with open(path, 'rb') as book:
            self.assertEqual(before, book.read())

    def test_storing_pages_as_webp_offers_to_save_changes_first(self):
        """The book is written again and opened from it: a change not
        yet written is the reader's to save or let go, as for a move."""
        path = self._png_book()
        self._swap_the_first_two()
        self._remember_answer(Response.YES)
        self._store_as_webp()
        with zipfile.ZipFile(path) as book:
            names = book.namelist()
        self.assertTrue(names, names)
        self.assertTrue(all(name.endswith('.webp')
                            for name in names if not name.endswith('.xml')),
                        names)
        self.assertFalse(self.window.file_actions.has_unsaved_changes())

    # -- Renaming a page --------------------------------------------------

    def test_renaming_a_page_gives_it_the_name_that_was_typed(self):
        self._ready()
        with self._quietly():
            self.assertEqual(
                self.window.file_actions.rename_page(1, 'Cover.png'),
                'Cover.png')
        self.assertEqual(self.window.file_actions.page_name(1), 'Cover.png')

    def test_a_name_with_no_extension_keeps_the_old_one(self):
        """What MComix and every other reader take for a page is
        decided by the extension, so a name without one keeps it."""
        self._ready()
        old = self.window.file_actions.page_name(1)
        with self._quietly():
            self.window.file_actions.rename_page(1, 'Cover')
        self.assertEqual(self.window.file_actions.page_name(1),
                         'Cover' + os.path.splitext(old)[1])

    def test_a_name_with_a_folder_in_front_of_it_is_read_as_a_name(self):
        self._ready()
        with self._quietly():
            self.window.file_actions.rename_page(1, '/books/Cover.png')
        self.assertEqual(self.window.file_actions.page_name(1), 'Cover.png')

    def test_a_name_windows_cannot_hold_is_made_one_it_can(self):
        """As the names an archive lists are when it is opened.  A ':'
        named an NTFS stream, and a page saved as 7z or RAR, written
        from a folder of the files under their names, went into the
        stream and out of the book."""
        self._ready()
        with unittest.mock.patch.object(
                archive_base.portability, 'invalid_filesystem_chars',
                return_value=r':*?"<>|'), \
                unittest.mock.patch.object(archive_base, '_DEVICES_NAMED',
                                           True), \
                self._quietly():
            self.window.file_actions.rename_page(1, 'Cover: part 1.png')
            self.window.file_actions.rename_page(2, 'con.png')
        self.assertEqual(self.window.file_actions.page_name(1),
                         'Cover_ part 1.png')
        self.assertEqual(self.window.file_actions.page_name(2), '_con.png')

    def test_a_name_that_says_nothing_renames_nothing(self):
        self._ready()
        before = self.window.file_actions.page_name(1)
        self.assertIsNone(self.window.file_actions.rename_page(1, '   '))
        self.assertIsNone(self.window.file_actions.rename_page(1, before))
        self.assertEqual(self.window.file_actions.page_name(1), before)

    def test_the_archive_is_written_with_the_name_that_was_given(self):
        source = self._movable_book()
        self._ready()
        with self._quietly():
            self.window.file_actions.rename_page(1, 'Cover.jpg')
        self.assertTrue(self.window.file_actions.save_archive())
        self._pump()

        with zipfile.ZipFile(source) as written:
            names = written.namelist()
        self.assertIn('Cover.jpg', names)
        self.assertEqual(len([name for name in names
                              if image_tools.is_image_file(name)]),
                         len(self._pages()))

    def test_closing_the_book_forgets_the_names(self):
        self._ready()
        with self._quietly():
            self.window.file_actions.rename_page(1, 'Cover.png')
        # A name that has not been written is offered to be written
        # before the book closes; this is the book closing all the same.
        self._remember_answer(Response.NO)
        self.window.filehandler.close_file()
        self._pump()
        self.assertEqual(self.window.file_actions.page_names(), {})

    def test_the_menu_offers_to_rename_the_page(self):
        self.assertIn('win.rename-page-popup',
                      self._menu_actions(_popup_model(self.window)))

    def test_the_rename_dialog_offers_the_name_with_the_stem_picked_out(self):
        """A file manager leaves the extension out of what it selects,
        so that typing replaces the name and keeps the kind."""
        self._ready()
        name = self.window.file_actions.page_name(1)

        dialog = self._rename_dialog(1)
        entry = self._entry_of(dialog)
        self.assertEqual(entry.get_text(), name)
        self.assertEqual(entry.get_selection_bounds(),
                         (0, len(os.path.splitext(name)[0])),
                         'the extension is selected as well')
        dialog.destroy()
        self._pump()

    def test_renaming_a_loose_image_renames_the_file_on_disk(self):
        """A book read as a folder of images has no archive to write,
        so the rename happens at once."""
        directory = self._loose_book('loose')

        self.assertEqual(self.window.file_actions.rename_page(1, 'Cover.png'),
                         'Cover.png')
        self._pump()

        self.assertTrue(os.path.isfile(os.path.join(directory, 'Cover.png')))
        self.assertFalse(os.path.exists(os.path.join(directory, '0.png')))
        self.assertEqual(self.window.file_actions.page_name(1), 'Cover.png')

    def test_a_loose_image_is_not_renamed_over_another_file(self):
        directory = self._loose_book('loose2')

        self.assertIsNone(self.window.file_actions.rename_page(1, '1.png'))
        self._pump()

        self.assertTrue(os.path.isfile(os.path.join(directory, '0.png')))
        self.assertEqual(len(prompts_over(self.window)), 1,
                         'nothing said why the page was not renamed')
        for dialog in prompts_over(self.window):
            dialog.destroy()
        self._pump()

    def test_a_loose_image_is_renamed_to_its_own_name_in_other_case(self):
        """On a file system that ignores case - Windows', and macOS' by
        default - the new name of a page renamed to 0.PNG from 0.png is
        there already: it is the file itself.  The rename was refused
        with "A file of that name is there already"."""
        directory = self._loose_book('case')

        def folded(path):
            """The entry that <path> names where case is ignored."""
            wanted = os.path.basename(path).casefold()
            parent = os.path.dirname(path)
            if not os.path.isdir(parent):
                return None
            for entry in os.listdir(parent):
                if entry.casefold() == wanted:
                    return os.path.join(parent, entry)
            return None

        with unittest.mock.patch(
                'os.path.lexists',
                side_effect=lambda path: folded(path) is not None), \
                unittest.mock.patch(
                    'os.path.samefile',
                    side_effect=lambda one, two: folded(one) == folded(two)):
            renamed = self.window.file_actions.rename_page(1, '0.PNG')
        self._pump()

        self.assertEqual(renamed, '0.PNG')
        self.assertEqual(sorted(os.listdir(directory)),
                         ['0.PNG', '1.png', '2.png'])
        self.assertEqual(prompts_over(self.window), [])

    # -- Renaming to a name another page holds ----------------------------

    def _loose_book(self, name, pages=3):
        """Open a directory of <pages> images, and answer with its path."""
        directory = os.path.join(self.tmp_dir, name)
        os.makedirs(directory)
        for number in range(pages):
            shutil.copy(get_testfile_path('images', '03-PNG-RGB.png'),
                        os.path.join(directory, '%d.png' % number))
        self.window.filehandler.open_file(os.path.join(directory, '0.png'))
        self.assertTrue(wait_for(
            lambda: self.window.imagehandler.get_number_of_pages() == pages,
            seconds=20), 'the folder of images never opened')
        return directory

    def _first_page_read_again(self):
        """Read the book again and draw its first page; returns the
        mock that watched image_tools.missing_image_icon meanwhile."""
        with unittest.mock.patch.object(
                image_tools, 'missing_image_icon',
                wraps=image_tools.missing_image_icon) as drawn:
            self.window.filehandler.refresh_file()
            self._pump()
            self.window.set_page(1)
            self.window.draw_image()
            self._pump()
        return drawn

    def test_a_page_that_will_not_load_is_drawn_as_large_as_a_page(self):
        """The picture for a page that would not load was drawn at 24
        pixels and shown at that size, or scaled up from it into a
        blur where small pages are enlarged; the library and the
        thumbnails drew it at the size they show it at."""
        directory = self._loose_book('broken-page', pages=2)
        with open(os.path.join(directory, '0.png'), 'wb') as damaged:
            damaged.write(b'not an image')
        prefs['stretch'] = False
        drawn = self._first_page_read_again()
        shown = self.window.images[0].get_paintable()
        height = shown.get_intrinsic_height()
        self.assertGreater(height, 200,
                           'the picture was shown at the size of an icon')
        self.assertIn(height, [call.args[1] for call in drawn.call_args_list
                               if len(call.args) == 2],
                      'the picture was scaled rather than drawn at its size')

    @unittest.skipUnless(
        any(format.get_name() == 'svg'
            for format in GdkPixbuf.Pixbuf.get_formats()),
        'without an SVG loader the picture is a square, the same turned')
    def test_a_page_that_will_not_load_turned_a_quarter_fills_its_box(self):
        """Turned, the picture is drawn on its side, as a page would be
        before it is turned, so that turning it fills the box."""
        directory = self._loose_book('broken-turned', pages=2)
        with open(os.path.join(directory, '0.png'), 'wb') as damaged:
            damaged.write(b'not an image')
        prefs['rotation'] = 90
        prefs['keep transformation'] = True
        drawn = self._first_page_read_again()
        width, height = self.window.layout.get_content_boxes()[0].get_size()
        self.assertNotEqual(width, height)
        shown = self.window.images[0].get_paintable()
        self.assertEqual((width, height), (shown.get_intrinsic_width(),
                                           shown.get_intrinsic_height()))
        # The thumbnail bar draws the picture too, at its own size and
        # from a thread of its own, so it is looked for among the calls.
        drawn_at = [call.args for call in drawn.call_args_list]
        self.assertIn((height, width), drawn_at)
        self.assertNotIn((width, height), drawn_at)

    def _rename_dialog(self, page=1):
        """Open the rename dialog on <page> and answer with it."""
        self.window.popup_page = page
        self.window.file_actions.rename_popup_page()
        self._pump()
        dialogs = prompts_over(self.window)
        self.assertEqual(len(dialogs), 1, 'nothing asked for a name')
        return dialogs[0]

    def _entry_of(self, dialog):
        """The one entry the rename dialog <dialog> holds."""
        entries = [child
                   for child in self._children(dialog.get_content_area())
                   if isinstance(child, Gtk.Entry)]
        self.assertEqual(len(entries), 1)
        return entries[0]

    def _typed_in(self, dialog, name):
        """Type <name> into the dialog's entry."""
        self._entry_of(dialog).set_text(name)

    @staticmethod
    def _warning_line(dialog):
        """The line the dialog warns on, whether or not it is shown."""
        return [child for child in dialog.get_content_area()
                if child.has_css_class('warning')]

    def test_a_name_another_page_holds_is_warned_about(self):
        """It was taken without a word, and the packer put an
        underscore in front of it when the book was written."""
        self._ready()
        held = self.window.file_actions.page_name(2)
        dialog = self._rename_dialog()
        try:
            warnings = self._warning_line(dialog)
            self.assertEqual(len(warnings), 1, 'the dialog has no warning line')
            self.assertFalse(warnings[0].get_visible(),
                             'it warned about the name the page has')
            self._typed_in(dialog, held)
            self.assertTrue(warnings[0].get_visible(),
                            'the name was taken without a word')
            told = [child for child in warnings[0]
                    if isinstance(child, Gtk.Label)]
            self.assertEqual(len(told), 1)
            self.assertIn(held, told[0].get_text())
        finally:
            dialog.destroy()
            self._pump()

    def test_a_name_another_page_holds_offers_a_swap_and_a_replace(self):
        self._ready()
        held = self.window.file_actions.page_name(2)
        dialog = self._rename_dialog()
        try:
            renames = dialog.get_widget_for_response(Response.OK)
            swaps = dialog.get_widget_for_response(
                rename_dialog.SWAP)
            replaces = dialog.get_widget_for_response(
                rename_dialog.REPLACE)
            self.assertTrue(renames.get_visible())
            self.assertFalse(swaps.get_visible())
            self.assertFalse(replaces.get_visible())

            self._typed_in(dialog, held)
            self.assertFalse(renames.get_visible(),
                             'it still offered to take a name twice over')
            self.assertTrue(swaps.get_visible())
            self.assertTrue(replaces.get_visible())
            self.assertIs(dialog.get_default_widget(),
                          dialog.get_widget_for_response(Response.CANCEL),
                          'Enter would have written a page over')

            self._typed_in(dialog, 'Cover.png')
            self.assertTrue(renames.get_visible(),
                            'the warning outlived the name that earned it')
            self.assertFalse(swaps.get_visible())
            self.assertFalse(self._warning_line(dialog)[0].get_visible())
        finally:
            dialog.destroy()
            self._pump()

    def test_swapping_the_names_gives_each_page_the_others(self):
        self._ready()
        names = self.window.file_actions
        first, second = names.page_name(1), names.page_name(2)
        with self._quietly():
            self.assertTrue(names.swap_page_names(1, second))
        self.assertEqual(names.page_name(1), second)
        self.assertEqual(names.page_name(2), first)

    def test_replacing_takes_the_page_that_held_the_name_out(self):
        """Two pages cannot both be called one name, so the page
        written over leaves the book, as an overwritten file does."""
        before = self._ready()
        names = self.window.file_actions
        held = names.page_name(2)
        with self._quietly():
            self.assertTrue(names.replace_page_named(1, held))
        self._pump()
        self.assertEqual(self._pages(), [before[0]] + before[2:])
        self.assertEqual(names.page_name(1), held)
        self.assertTrue(names.can_undo(), 'the page cannot be brought back')

    def test_a_name_no_page_holds_is_neither_swapped_nor_replaced(self):
        self._ready()
        names = self.window.file_actions
        self.assertFalse(names.swap_page_names(1, 'Nobody.png'))
        self.assertFalse(names.replace_page_named(1, 'Nobody.png'))
        self.assertEqual(names.page_names(), {})

    def test_the_dialog_answers_reach_the_swap_and_the_replace(self):
        self._ready()
        names = self.window.file_actions
        with unittest.mock.patch.object(names, 'swap_page_names') as swapped:
            names._rename_answered(rename_dialog.SWAP,
                                   1, 'Held.png')
        swapped.assert_called_once_with(1, 'Held.png')
        with unittest.mock.patch.object(names,
                                        'replace_page_named') as replaced:
            names._rename_answered(rename_dialog.REPLACE,
                                   1, 'Held.png')
        replaced.assert_called_once_with(1, 'Held.png')

    def test_a_rename_cancelled_does_nothing_and_says_it_is_not_done(self):
        self._ready()
        names = self.window.file_actions
        done = unittest.mock.Mock()
        with unittest.mock.patch.object(names, 'rename_page') as renamed:
            names._rename_answered(Response.CANCEL, 1, 'Typed.png', done)
        renamed.assert_not_called()
        done.assert_not_called()
        with unittest.mock.patch.object(names, 'rename_page',
                                        return_value='Typed.png'):
            names._rename_answered(Response.OK, 1, 'Typed.png', done)
        done.assert_called_once_with()

    def test_swapping_the_names_of_a_loose_book_renames_both_files(self):
        """A book read as a folder of images has no archive to write,
        so both files change their names at once - through a third
        name, neither file being written over."""
        directory = self._loose_book('swap-names')
        names = self.window.file_actions
        self.assertTrue(names.swap_page_names(1, '1.png'))
        self._pump()
        self.assertEqual(self._pages()[:2],
                         [os.path.join(directory, '1.png'),
                          os.path.join(directory, '0.png')])
        for name in ('0.png', '1.png', '2.png'):
            self.assertTrue(os.path.isfile(os.path.join(directory, name)),
                            '%s is gone' % name)
        self.assertEqual(
            [name for name in os.listdir(directory)
             if not name.endswith('.png')], [],
            'the name a file was put aside under was left behind')

    def _swap_failing_at(self, directory, failing):
        """Swap the names of the first two pages while the first rename
        for which <failing> says True raises, and return what is left."""
        rename = os.rename
        failed = []

        def _rename(source, target):
            if not failed and failing(source, target):
                failed.append(source)
                raise PermissionError(13, 'Permission denied', source)
            rename(source, target)

        with self._quietly(), \
                unittest.mock.patch('os.rename', _rename):
            self.assertFalse(
                self.window.file_actions.swap_page_names(1, '1.png'))
        self._assert_told_once()
        return sorted(os.listdir(directory))

    def _assert_told_once(self):
        """Assert that one message said why the name did not change,
        and close it.  The log alone had said so, and a reader renaming
        a page in a folder they may not write to saw nothing happen."""
        self._pump()
        dialogs = prompts_over(self.window)
        self.assertEqual(len(dialogs), 1,
                         'nothing said why the name did not change')
        for dialog in dialogs:
            dialog.destroy()
        self._pump()

    def test_a_swap_whose_last_rename_fails_puts_both_files_back(self):
        """The file put aside went back only when its own name was free,
        and the page's file was only moved off that name afterwards, so
        it stayed under the name it was put aside under."""
        directory = self._loose_book('swap-fails-last')
        before = sorted(os.listdir(directory))
        left = self._swap_failing_at(
            directory,
            lambda source, target: source.endswith('.mcomix-swap'))
        self.assertEqual(before, left)

    def test_a_swap_whose_second_rename_fails_puts_both_files_back(self):
        directory = self._loose_book('swap-fails-second')
        before = sorted(os.listdir(directory))
        left = self._swap_failing_at(
            directory,
            lambda source, target: source.endswith('0.png'))
        self.assertEqual(before, left)

    def test_a_swap_whose_first_rename_fails_leaves_both_files_alone(self):
        directory = self._loose_book('swap-fails-first')
        before = sorted(os.listdir(directory))
        pages = self._pages()
        left = self._swap_failing_at(
            directory,
            lambda source, target: target.endswith('.mcomix-swap'))
        self.assertEqual(before, left)
        self.assertEqual(pages, self._pages())

    def test_a_replace_that_fails_puts_the_page_it_took_out_back(self):
        """The page that held the name is taken out to make room; a
        rename the file system refuses leaves the name where it was,
        so the page comes back."""
        directory = self._loose_book('replace-fails')
        before = sorted(os.listdir(directory))
        pages = self._pages()
        refused = PermissionError(13, 'Permission denied')
        with self._quietly(), \
                unittest.mock.patch('os.replace', side_effect=refused):
            self.assertFalse(
                self.window.file_actions.replace_page_named(1, '1.png'))
        self._assert_told_once()
        self.assertEqual(before, sorted(os.listdir(directory)))
        self.assertEqual(pages, self._pages())

    def test_a_rename_the_file_system_refuses_renames_nothing(self):
        directory = self._loose_book('rename-fails')
        before = sorted(os.listdir(directory))
        refused = PermissionError(13, 'Permission denied')
        with unittest.mock.patch('os.rename', side_effect=refused):
            self.assertIsNone(
                self.window.file_actions.rename_page(1, 'Cover.png'))
        self._assert_told_once()
        self.assertEqual(before, sorted(os.listdir(directory)))
        self.assertEqual('0.png', self.window.file_actions.page_name(1))

    def test_replacing_a_page_of_a_loose_book_writes_over_the_file(self):
        directory = self._loose_book('replace-names')
        names = self.window.file_actions
        self.assertTrue(names.replace_page_named(1, '1.png'))
        self._pump()
        self.assertFalse(os.path.exists(os.path.join(directory, '0.png')),
                         'the page kept its own file as well')
        self.assertEqual(sorted(os.listdir(directory)), ['1.png', '2.png'])
        self.assertEqual(self._pages(),
                         [os.path.join(directory, '1.png'),
                          os.path.join(directory, '2.png')])

    def _held_open_once(self, name):
        """A stand-in for os.<name> that Windows' answer to a file
        something has open refuses once, before it renames."""
        real = getattr(os, name)
        answers = [held_by_another_process()]

        def rename(source, target):
            if answers:
                raise answers.pop()
            real(source, target)
        return unittest.mock.patch('os.' + name, side_effect=rename)

    def test_a_page_held_open_for_a_moment_is_still_replaced(self):
        """The thumbnail bar reads the pages again as the page whose
        name is taken leaves the book, and Windows refuses to rename a
        file that is being read: the Windows CI failed the test above
        on it, logging "being used by another process"."""
        directory = self._loose_book('replace-held')
        with self._held_open_once('replace'):
            self.assertTrue(
                self.window.file_actions.replace_page_named(1, '1.png'))
        self._pump()
        self.assertEqual(sorted(os.listdir(directory)), ['1.png', '2.png'])

    def test_a_page_held_open_for_a_moment_is_still_renamed(self):
        directory = self._loose_book('rename-held')
        with self._held_open_once('rename'):
            self.assertIsNotNone(
                self.window.file_actions.rename_page(1, 'Cover.png'))
        self._pump()
        self.assertEqual(sorted(os.listdir(directory)),
                         ['1.png', '2.png', 'Cover.png'])

    # -- Swapping two pages -----------------------------------------------

    def test_marking_a_page_and_another_swaps_the_two(self):
        """Two pages change places in the book being read; the archive
        on disk is not touched until it is saved."""
        before = self._ready()
        with self._quietly():
            self.window.mark_for_swap(1)
            self.assertEqual(self.window.swap_page, 1)
            self.window.mark_for_swap(3)
        self._pump()

        self.assertIsNone(self.window.swap_page, 'the mark stayed behind')
        self.assertEqual(self._pages(),
                         [before[2], before[1], before[0]] + before[3:])

    def test_marking_the_marked_page_again_takes_the_mark_off(self):
        before = self._ready()
        self.window.mark_for_swap(2)
        self.window.mark_for_swap(2)
        self._pump()

        self.assertIsNone(self.window.swap_page)
        self.assertEqual(self._pages(), before, 'the book changed anyway')

    def test_a_swap_can_be_undone(self):
        before = self._ready()
        with self._quietly():
            self.window.mark_for_swap(1)
            self.window.mark_for_swap(2)
        self._pump()
        self.assertNotEqual(self._pages(), before)

        self.window.file_actions.undo()
        self._pump()
        self.assertEqual(self._pages(), before)

    def test_a_page_picked_out_goes_with_it_when_it_is_swapped(self):
        """A page is picked out for its file, not for its number."""
        before = self._ready()
        self.window.select_page(1)
        with self._quietly():
            self.window.file_actions.swap_pages(1, 3)
        self._pump()

        self.assertEqual(self.window.selected_pages, {3})
        self.assertEqual(self.window.selected_page_paths(), [before[0]])

    def test_a_swap_with_a_page_that_is_not_there_changes_nothing(self):
        before = self._ready()
        self.assertFalse(self.window.file_actions.swap_pages(1, 99))
        self.assertFalse(self.window.file_actions.swap_pages(2, 2))
        self._pump()
        self.assertEqual(self._pages(), before)

    def test_the_mark_is_drawn_on_the_page_it_stands_on(self):
        self._ready()
        self.window.set_page(1)
        self._pump()
        self.window.mark_for_swap(1)
        self._pump()

        self.assertTrue(self.window.images[0].has_css_class(
            main.MainWindow._MARKED_CLASS), 'the mark is not drawn')
        self.window.mark_for_swap(1)
        self._pump()
        self.assertFalse(self.window.images[0].has_css_class(
            main.MainWindow._MARKED_CLASS), 'the mark is still drawn')

    def test_closing_the_book_forgets_the_mark(self):
        self._ready()
        self.window.mark_for_swap(2)
        self.window.filehandler.close_file()
        self._pump()
        self.assertIsNone(self.window.swap_page)

    def test_control_and_shift_and_a_click_mark_the_page_under_it(self):
        """Ctrl and a click picks a page out; Ctrl, Shift and a click
        marks it to be swapped. The point of the test is that the one
        gesture is not read as the other."""
        self._ready()

        self._click(Gdk.ModifierType.CONTROL_MASK
                    | Gdk.ModifierType.SHIFT_MASK)

        self.assertEqual(self.window.swap_page, 1)
        self.assertEqual(self.window.selected_pages, set(),
                         'it picked the page out as well')
        self.assertEqual(self.window.imagehandler.get_current_page(), 1,
                         'the page was turned as well as marked')

    # -- The right-click menu from the keyboard ---------------------------

    def test_the_context_menu_action_opens_the_menu_over_the_page(self):
        """With the menu bar hidden the popup is the only menu there is,
        and it opened for a right click and nothing else.  A key press
        carries no position, so the page it acts on is the one on
        screen."""
        self._ready()
        self.window.set_page(2)
        self._pump()
        self.assertFalse(self.window.popup.get_visible())
        hold_open(self.window.popup)

        self.window.event_handler._open_popup_menu()
        self._pump()

        self.assertTrue(self.window.popup.get_visible(),
                        'the menu did not open')
        self.assertEqual(self.window.popup_page,
                         self.window.imagehandler.get_current_page())
        self.window.popup.popdown()
        self._pump()

    def test_the_context_menu_is_bound_to_the_keys_that_ask_for_one(self):
        manager = keybindings.keybinding_manager(self.window)
        self.assertEqual(
            [Gtk.accelerator_name(*binding)
             for binding in manager.get_bindings_for_action('popup_menu')],
            ['Menu', '<Shift>F10'])

    # -- Saving a page out of the book ------------------------------------

    def test_a_page_that_could_not_be_saved_says_so(self):
        """A copy that failed was logged and nothing more, so the reader
        was left with a dialog that had closed and no page where they
        had asked for one."""
        self._ready()
        page = self.window.imagehandler.get_path_to_page(1)
        self.assertIsNotNone(page)
        # Whether the page is out of the archive does not matter here:
        # the folder it would be copied into is not there either way.
        before = prefs['path of last saved in filechooser']
        # A folder that is not there: the copy raises, as it would on a
        # folder that cannot be written to or has no room left.
        target = os.path.join(self.tmp_dir, 'nowhere', 'page.png')

        self.window.file_actions._save_page_to(page, target)
        self._pump()

        self.assertEqual(len(prompts_over(self.window)), 1,
                         'nothing said why the page was not saved')
        self.assertEqual(prefs['path of last saved in filechooser'], before,
                         'a save that failed moved where the next starts')
        for dialog in prompts_over(self.window):
            dialog.destroy()
        self._pump()

    def test_a_page_saved_over_a_file_held_for_a_moment_is_saved(self):
        """Windows refuses to replace a file something has open, and a
        virus scanner reads the copy just written: the save failed at
        the first refusal, where every other rename tries again."""
        page = self._first_page_out()
        target = os.path.join(self.tmp_dir, 'page.png')
        with open(target, 'wb') as old:
            old.write(b'old')
        refusal = held_by_another_process()
        replace = os.replace
        answers = [refusal]

        def held_once(source, destination):
            if answers:
                raise answers.pop()
            replace(source, destination)
        with unittest.mock.patch('os.replace', side_effect=held_once), \
                unittest.mock.patch('time.sleep'):
            self.window.file_actions._save_page_to(page, target)
        self._pump()
        self.assertEqual([], prompts_over(self.window))
        self.assertEqual(os.path.getsize(page), os.path.getsize(target))

    def test_a_page_saved_where_there_is_no_room_says_how_large_it_is(self):
        page = self._first_page_out()
        full = OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        with unittest.mock.patch.object(file_actions.shutil, 'copy2',
                                        side_effect=full):
            self.window.file_actions._save_page_to(
                page, os.path.join(self.tmp_dir, 'saved.png'))
        self._pump()
        dialogs = prompts_over(self.window)
        self.assertEqual(1, len(dialogs),
                         'nothing said why the page was not saved')
        self.addCleanup(dialogs[0].destroy)
        self.assertEqual('There is not enough room there: the file is %s.'
                         % tools.format_byte_size(os.path.getsize(page)),
                         dialogs[0]._secondary.get_text())

    def test_a_save_the_disk_cannot_finish_leaves_the_old_file_whole(self):
        """The copy went straight onto the name asked for: a disk that
        filled part way left half a picture there, and the file the
        reader had agreed to replace was gone as well."""
        page = self._first_page_out()
        folder = os.path.join(self.tmp_dir, 'target')
        os.mkdir(folder)
        target = os.path.join(folder, 'saved.png')
        with open(target, 'wb') as old:
            old.write(b'what was there')

        def half_a_copy(source, destination):
            with open(destination, 'wb') as half:
                half.write(b'half')
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))

        with unittest.mock.patch.object(file_actions.shutil, 'copy2',
                                        side_effect=half_a_copy):
            self.window.file_actions._save_page_to(page, target)
        self._pump()
        dialogs = prompts_over(self.window)
        self.assertEqual(1, len(dialogs))
        self.addCleanup(dialogs[0].destroy)
        self.assertEqual(os.listdir(folder), ['saved.png'],
                         'half a copy was left behind')
        with open(target, 'rb') as kept:
            self.assertEqual(kept.read(), b'what was there')

    def test_a_page_that_was_saved_says_nothing(self):
        page = self._first_page_out()
        target = os.path.join(self.tmp_dir, 'saved.png')

        self.window.file_actions._save_page_to(page, target)
        self._pump()

        self.assertTrue(os.path.isfile(target))
        self.assertEqual(prompts_over(self.window), [])

    def test_the_right_click_menu_offers_the_archive_editor(self):
        """The editor was on the Edit menu and nowhere else, so a reader
        with the menu bar hidden - which the right-click menu is there
        for - had no way to reach it at all."""
        self.assertIn('win.edit-archive',
                      self._menu_actions(_popup_model(self.window)))

    def test_the_right_click_menu_saves_the_page_it_was_opened_over(self):
        """Save As on the menu bar offers both pages of a double page,
        one chooser after the other, because nothing says which of them
        is meant.  The right-click menu was opened on one of them."""
        target_dir = self._save_folder()
        prefs['path of last saved in filechooser'] = target_dir

        handler = self.window.imagehandler
        self.assertTrue(
            wait_for(lambda: handler.get_path_to_page(2) is not None),
            'the second page never arrived')

        self.window.popup_page = 2
        self.window.file_actions.extract_popup_page()
        self._pump()
        dialog = self._the_save_dialog()
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('ignore', DeprecationWarning)
                self.assertEqual(dialog.filechooser.get_current_name(),
                                 '01-ZIP-Normal_02-JPG-RGB.jpg')
        finally:
            dialog.destroy()
            self._pump()

    def test_which_page_a_click_landed_on_is_answered_by_where_it_was(self):
        """Two pages stand side by side in double page mode, and only
        where the click was says which of them the menu is about."""
        prefs['default double page'] = True
        try:
            # The archive is listed on a worker thread, and set_page()
            # clamps to the pages counted so far.
            self.assertTrue(
                wait_for(lambda:
                         self.window.imagehandler.get_number_of_pages() > 1),
                'the archive was never listed')
            # The first page of an archive stands alone, as its cover.
            self.window.set_page(2)
            self.assertTrue(
                wait_for(lambda: len(self.window.layout.get_content_boxes())
                         == 2),
                'the second page was never laid out')
            boxes = self.window.layout.get_content_boxes()
            # The pages are placed on the layout as a whole; a click
            # gives its coordinates on the part of it that shows.
            scrolled_x, scrolled_y = self.window.scroll_offset()
            for offset, content in enumerate(boxes):
                left, top = content.get_position()
                width, height = content.get_size()
                self.assertEqual(
                    self.window.page_at(left + width / 2 - scrolled_x,
                                        top + height / 2 - scrolled_y),
                    2 + offset)
            # The background around the pages is no page at all.
            widest = max(box.get_position()[0] + box.get_size()[0]
                         for box in boxes)
            self.assertIsNone(self.window.page_at(widest + 100 - scrolled_x,
                                                  -scrolled_y))
        finally:
            prefs['default double page'] = False

    def test_the_page_count_on_screen_is_how_many_pages_are_shown(self):
        """displayed_page_count() sizes every caller that asks for what
        is on screen - the pixbufs to draw, the page numbers in the
        title, the colour read off the pages - so it has to agree with
        the page widgets that are really visible."""
        self.assertTrue(
            wait_for(lambda:
                     self.window.imagehandler.get_number_of_pages() > 1),
            'the archive was never listed')

        def shown():
            return sum(image.get_visible() for image in self.window.images)

        # The first page of an archive stands alone, as its cover.
        self.assertFalse(self.window.displayed_double())
        self.assertEqual(1, self.window.displayed_page_count())
        self.assertTrue(wait_for(lambda: shown() == 1),
                        'the cover was never the only page on screen')

        prefs['default double page'] = True
        try:
            self.window.set_page(2)
            self.assertTrue(self.window.displayed_double())
            self.assertEqual(2, self.window.displayed_page_count())
            self.assertTrue(wait_for(lambda: shown() == 2),
                            'the second page was never shown beside the first')
        finally:
            prefs['default double page'] = False

        self.window.draw_image()
        self.assertEqual(1, self.window.displayed_page_count())
        self.assertTrue(wait_for(lambda: shown() == 1),
                        'the second page was never taken off screen')

    def test_manga_mode_numbers_a_double_page_in_reading_order(self):
        """The status bar lists the file names, the sizes and the
        resolutions of a double page right to left in manga mode.  The
        page numbers in the same bar, and in the window title, are the
        same two pages and are listed the same way round."""
        self.assertTrue(
            wait_for(lambda:
                     self.window.imagehandler.get_number_of_pages() > 2),
            'the archive was never listed')
        prefs['default double page'] = True
        try:
            self.window.set_page(2)
            self.assertTrue(
                wait_for(lambda: self.window.imagehandler.
                         get_path_to_page(3) is not None),
                'the second page never arrived')

            self.window.is_manga_mode = False
            self.window._update_page_information()
            self.assertEqual('2,3 / 4', self.window.statusbar.get_page_number())
            self.assertIn('[2,3 / 4]', self.window.get_title())

            self.window.is_manga_mode = True
            self.window._update_page_information()
            self.assertEqual('3,2 / 4', self.window.statusbar.get_page_number())
            self.assertIn('[3,2 / 4]', self.window.get_title())
            self.assertEqual(
                ' \u00b7 '.join(reversed(
                    [os.path.basename(self.window.imagehandler
                                      .get_path_to_page(page))
                     for page in (2, 3)])),
                self.window.statusbar._filename,
                'the file names and the page numbers disagree on the order')
        finally:
            self.window.is_manga_mode = False
            prefs['default double page'] = False

    @staticmethod
    def _menu_actions(model):
        """Every action the menu <model> and its submenus address."""
        actions = []
        for index in range(model.get_n_items()):
            action = model.get_item_attribute_value(
                index, Gio.MENU_ATTRIBUTE_ACTION, None)
            if action is not None:
                actions.append(action.get_string())
            for link in (Gio.MENU_LINK_SECTION, Gio.MENU_LINK_SUBMENU):
                child = model.get_item_link(index, link)
                if child is not None:
                    actions.extend(
                        MainWindowTest._menu_actions(child))
        return actions

    def _popup_top_level(self, model=None):
        """The items of the right-click menu's <model>, its own where
        None, in order: for each its action (None for a submenu that
        has none) and what hides it."""
        if model is None:
            model = _popup_model(self.window)
        items = []
        for number in range(model.get_n_items()):
            section = model.get_item_link(number, Gio.MENU_LINK_SECTION)
            for index in range(section.get_n_items()):
                action = section.get_item_attribute_value(
                    index, Gio.MENU_ATTRIBUTE_ACTION, None)
                hidden = section.get_item_attribute_value(
                    index, 'hidden-when', None)
                items.append((action.get_string() if action else None,
                              hidden.get_string() if hidden else None))
        return items

    def _page_submenu(self):
        """The model of the right-click menu's Page submenu."""
        model = _popup_model(self.window)
        for number in range(model.get_n_items()):
            section = model.get_item_link(number, Gio.MENU_LINK_SECTION)
            for index in range(section.get_n_items()):
                action = section.get_item_attribute_value(
                    index, Gio.MENU_ATTRIBUTE_ACTION, None)
                if action and action.get_string() == 'win.menu-page-popup':
                    return section.get_item_link(index, Gio.MENU_LINK_SUBMENU)
        self.fail('no Page submenu')

    def test_the_right_click_menu_leads_with_the_page_it_was_opened_on(self):
        """It opened with three submenus of the menu bar, and what can
        be done to the page stood eleven items down (upstream feature
        requests 98 and 105).  Those nine items then made the top level
        long, so they are a submenu of their own, first in the menu."""
        actions = [action for action, _ in self._popup_top_level()]
        self.assertEqual(['win.leave-fullscreen', 'win.menu-page-popup'],
                         actions[:2])
        self.assertEqual(
            [('win.copy-page-popup', 'action-disabled'),
             ('win.extract-page-popup', 'action-disabled'),
             ('win.rename-page-popup', 'action-disabled'),
             ('win.write-turn-popup', 'action-disabled'),
             ('win.skip-page-popup', 'action-disabled'),
             ('win.page-alone-popup', 'action-disabled'),
             ('win.library-cover-popup', 'action-disabled'),
             ('win.remove-bookmark-popup', 'action-disabled'),
             ('win.unpick-pages', 'action-disabled'),
             ('win.delete-page-popup', 'action-disabled')],
            self._popup_top_level(self._page_submenu()),
            'the submenu leaves out what cannot be done to the page, '
            'as the top level does')
        self.assertNotIn('win.copy-page-popup', actions)

    def test_deleting_the_page_stands_apart_in_the_right_click_menu(self):
        """It stood between "Save rotation to file" and "Skip this
        page", a slip of the pointer from either."""
        model = self._page_submenu()
        sections = [model.get_item_link(number, Gio.MENU_LINK_SECTION)
                    for number in range(model.get_n_items())]
        alone = [section for section in sections
                 if section.get_n_items() == 1
                 and section.get_item_attribute_value(
                     0, Gio.MENU_ATTRIBUTE_ACTION, None) is not None
                 and section.get_item_attribute_value(
                     0, Gio.MENU_ATTRIBUTE_ACTION, None).get_string()
                 == 'win.delete-page-popup']
        self.assertEqual(1, len(alone))

    def test_the_right_click_menu_leaves_out_what_cannot_be_done(self):
        """A greyed item says the menu could do it somewhere else; this
        menu is opened on what it acts on."""
        for action, hidden in self._popup_top_level():
            if action is not None:
                self.assertEqual('action-disabled', hidden, action)
        # A submenu keeps every item in its place, greyed or not: Go,
        # after Page.
        model = _popup_model(self.window)
        go = model.get_item_link(1, Gio.MENU_LINK_SECTION).get_item_link(
            1, Gio.MENU_LINK_SUBMENU)
        self.assertEqual('win.next-page',
                         go.get_item_link(0, Gio.MENU_LINK_SECTION)
                         .get_item_attribute_value(
                             0, Gio.MENU_ATTRIBUTE_ACTION, None).get_string())
        self.assertIsNone(go.get_item_link(0, Gio.MENU_LINK_SECTION)
                          .get_item_attribute_value(0, 'hidden-when', None))

        group = self.window.actiongroup
        page_items = ('copy_page_popup', 'extract_page_popup',
                      'rename_page_popup', 'delete_page_popup',
                      'skip_page_popup')
        self._ready()
        for name in page_items:
            self.assertTrue(group.get_action(name).get_sensitive(), name)
        # Nothing is picked out, so nothing can be put back.
        unpick = group.get_action('unpick_pages')
        self.assertFalse(unpick.get_sensitive())
        self.window.select_page(2)
        self.assertTrue(unpick.get_sensitive())
        self.window.clear_selection()
        self.assertFalse(unpick.get_sensitive())
        # And with no book there is no page to act on.
        self.window.filehandler.close_file()
        self._pump()
        for name in page_items + ('edit_archive', 'close',
                                  'open_containing_folder_popup'):
            self.assertFalse(group.get_action(name).get_sensitive(), name)

    def test_the_popup_menu_opens_its_submenus_as_menus_of_their_own(self):
        """A sliding Gtk.PopoverMenu keeps every submenu page in one
        stack and is as wide as the widest item on any of them, so the
        eight short entries of the top level were laid out to fit
        "Previous archive" and its accelerator, three pages down: 292
        pixels where its own entries want 162.
        """
        self.assertEqual(self.window.uimanager.popup.props.flags,
                         Gtk.PopoverMenuFlags.NESTED)

    def test_p_pauses_and_resumes_the_animated_page(self):
        """Upstream feature request 11.  A still page beside it, in
        double page mode, has nothing to pause and is left alone."""
        image, still = self.window.images
        self.addCleanup(image.clear)
        self.addCleanup(still.clear)
        image.show_pixbuf(image_tools.load_pixbuf(
            get_testfile_path('images', 'animated.gif')))
        still.show_pixbuf(image_tools.load_pixbuf(
            get_testfile_path('images', '03-PNG-RGB.png')))
        manager = keybindings.keybinding_manager(self.window)
        manager.execute(keybindings.parse_accelerator('p'))
        self.assertTrue(image.is_paused())
        self.assertFalse(still.is_animating())
        manager.execute(keybindings.parse_accelerator('p'))
        self.assertFalse(image.is_paused())

    def test_quitting_does_not_wait_for_the_page_that_is_animating(self):
        """An animated page is decoded by a daemon thread which runs
        until the page it draws is replaced or cleared.  Quitting waited
        for every live thread, and it clears no page, so an MComix
        showing an animation never got as far as leaving.
        """
        pixbuf = image_tools.load_pixbuf(
            get_testfile_path('images', 'animated.gif'))
        image = self.window.images[0]
        image.show_pixbuf(pixbuf)
        self.assertIsNotNone(image._worker, 'nothing is decoding the page')
        # Stop the decoder anyway if quitting does wait for it, so that a
        # regression fails this test rather than hanging the whole suite.
        # Stopping the playback is what asks the thread to go, and it is
        # the one part of the widget another thread may touch.
        watchdog = threading.Timer(10.0, image._playback.stop)
        # And nothing waits for the watchdog itself, which is a thread
        # like any other and would be the next thing quitting waits for.
        watchdog.daemon = True
        watchdog.start()
        started = time.monotonic()
        try:
            self.window.terminate_program()
        finally:
            watchdog.cancel()
        waited = time.monotonic() - started
        # Leave nothing decoding behind: a thread that outlives its test
        # goes on drawing frames for the rest of the run, and is joined
        # by whatever quits next.
        image.clear()
        self.assertLess(waited, 5.0,
                        'quitting waited for the animation to end')

    def test_the_window_holds_the_expected_parts(self):
        for part in (self.window.menubar, self.window.toolbar,
                     self.window.statusbar, self.window.thumbnailsidebar):
            self.assertIsNotNone(part.get_parent(),
                                 '%r was never packed' % part)

    def test_the_window_answers_gtks_own_question_about_fullscreen(self):
        # A property of the same name shadowed Gtk.Window.is_fullscreen(),
        # so calling the method GTK4 provides raised TypeError: the
        # property had already answered with a bool.
        self.assertIs(False, self.window.is_fullscreen())

    def test_the_cursor_of_the_page_area_is_set_through_its_own_method(self):
        # set_cursor() is Gtk.Widget's in GTK4 and puts the cursor on the
        # widget it is called on; MComix wants it on the page area, which
        # is what set_layout_cursor() says.
        cursor = Gdk.Cursor.new_from_name('wait', None)
        self.window.set_layout_cursor(cursor)
        self.assertIs(cursor, self.window.page_area.get_cursor())
        self.window.set_layout_cursor(None)
        self.assertIsNone(self.window.page_area.get_cursor())

    # -- What a pending redraw does with a later scroll --------------------
    #
    # draw_image() coalesces redraws onto one idle callback.  It used to
    # drop the whole call, scroll destination and all, so a page turn
    # landing on the redraw some toggled widget had scheduled opened
    # wherever the page before it had been left.

    def _watch_scrolls(self):
        """Collect what _draw_image() asks the layout to scroll to."""
        self.assertTrue(wait_for(
            lambda: self.window.imagehandler.page_is_available(),
            seconds=20))
        scrolls = []
        self.window.scroll_to_predefined = (
            lambda destination, index=None:
            scrolls.append((tuple(destination), index)))
        return scrolls

    def test_a_pending_redraw_does_not_swallow_a_scroll_destination(self):
        scrolls = self._watch_scrolls()
        self.window.draw_image()
        self.window.draw_image(scroll_to=constants.SCROLL_TO_END)
        self._pump()
        self.assertEqual([((constants.SCROLL_TO_END,) * 2,
                           constants.LAST_INDEX)], scrolls)

    def test_the_last_scroll_destination_asked_for_is_the_one_used(self):
        scrolls = self._watch_scrolls()
        self.window.draw_image(scroll_to=constants.SCROLL_TO_END)
        self.window.draw_image(scroll_to=constants.SCROLL_TO_START)
        self._pump()
        self.assertEqual([((constants.SCROLL_TO_START,) * 2,
                           constants.FIRST_INDEX)], scrolls)

    def test_a_scroll_destination_is_not_used_again_by_the_next_redraw(self):
        scrolls = self._watch_scrolls()
        self.window.draw_image(scroll_to=constants.SCROLL_TO_END)
        self._pump()
        self.window.draw_image()
        self._pump()
        self.assertEqual(1, len(scrolls))

    def test_a_redraw_while_a_page_is_coming_keeps_where_it_opens(self):
        """The destination waited with the page, and any redraw in the
        meantime - a resize, a toggled statusbar - replaced it with
        none, so the page opened where the one before had been left."""
        self.assertTrue(wait_for(
            self.window.imagehandler.page_is_available,
            seconds=10))
        self._pump()
        with unittest.mock.patch.object(
                self.window.imagehandler, 'page_is_available',
                return_value=False):
            self.window.draw_image(scroll_to=constants.SCROLL_TO_END)
            self._pump()
            self.window.draw_image()
            self._pump()
        with unittest.mock.patch.object(
                self.window, 'scroll_to_predefined') as scrolled:
            self.window._page_available(
                self.window.imagehandler.get_current_page())
            self._pump()
        self.assertTrue(scrolled.called, 'the arriving page was not scrolled')
        self.assertEqual((constants.SCROLL_TO_END,) * 2,
                         tuple(scrolled.call_args[0][0]))


class StartLogTest(MComixTest):

    """The debug log of a start, read to tell which step of a slow one
    took the time: a Windows start spent ten seconds between loading
    the archive handlers and "Started", where nothing was logged."""

    def test_showing_the_window_and_measuring_the_bar_are_logged(self):
        self.prepare_main_window()
        with self.assertLogs('mcomix', 'DEBUG') as logged:
            window = main.MainWindow()
            main.set_main_window(window)
            self.addCleanup(main.set_main_window, None)
            self.addCleanup(window.destroy)
            self.addCleanup(window.terminate_program)
            pump()
        messages = [record.getMessage() for record in logged.records]
        steps = [message for message in messages
                 if message.startswith('Showing the main window')
                 or message.startswith('Drawing with ')
                 or message.startswith('Measuring the status bar')
                 or message.startswith('The status bar is ')]
        self.assertEqual(4, len(steps), messages)
        self.assertRegex(
            steps[0], r'^Showing the main window \(\d+\.\d s of CPU so far\)$')
        self.assertRegex(steps[1], r'^Drawing with \w*Renderer$')
        self.assertRegex(steps[3], r'^The status bar is \d+ pixels high$')


class RestartTest(MComixTest):

    """Starting MComix again, which is how a new language is shown."""

    def setUp(self):
        super().setUp()
        self.prepare_main_window()
        self.open_main_window()
        # What restart_program() has to get right is the order: the path
        # and the page are read while the file is still open, because
        # terminate_program() closes the file handler. These answer as a
        # closed handler would once the program has been closed.
        self.closed = []
        self.window.imagehandler.get_real_path = (
            lambda: None if self.closed else '/books/one.cbz')
        self.window.imagehandler.get_current_page = (
            lambda: 0 if self.closed else 7)
        self.window.close_program = lambda: self.closed.append('closed')
        pump()

    def tearDown(self):
        self.close_main_window()
        super().tearDown()

    def test_it_carries_the_book_and_its_page_over(self):
        with unittest.mock.patch.object(main.process,
                                        'launch_mcomix') as launch:
            self.window.restart_program()
        self.assertEqual(['closed'], self.closed)
        launch.assert_called_once_with('/books/one.cbz', 7, None)

    def test_the_program_is_closed_before_the_new_one_starts(self):
        """Two MComix writing the configuration files at once is a race
        of its own; closing first keeps them apart, and is also what
        writes the geometry the new window comes up with."""
        order = []
        self.window.close_program = lambda: order.append('closed')
        with unittest.mock.patch.object(
                main.process, 'launch_mcomix',
                side_effect=lambda *args: order.append('launched')):
            self.window.restart_program()
        self.assertEqual(['closed', 'launched'], order)


class PageMenuSubmenusTest(MComixTest):

    """The right-click menu leaves out what it cannot do, and that goes
    for its submenus: with no book open there is nothing to move and
    nothing to open with another program.

    Its items were hidden by their disabled actions; "Move to" and
    "Open with" open submenus, had no action to be hidden by, and stood
    in the menu of an empty window.
    """

    SUBMENUS = ('menu_page_popup', 'menu_move_to_popup',
                'menu_open_with_popup')

    def setUp(self):
        super().setUp()
        self.open_main_window_on_a_book()
        self.window.present()
        pump()

    def tearDown(self):
        self.window.popup.popdown()
        pump()
        self.close_main_window()
        super().tearDown()

    def _labels(self):
        """The text of every label the open menu shows."""
        popup = self.window.popup
        return [widget.get_text() for widget in (popup, *descendants(popup))
                if isinstance(widget, Gtk.Label) and widget.get_mapped()]

    def _shown(self):
        hold_open(self.window.popup)
        self.window.show_page_menu(self.window.page_area, 30, 30, None)
        self.assertTrue(wait_for(self.window.popup.get_mapped))
        pump()
        return self._labels()

    def _names(self):
        actions = self.window.uimanager._actions
        return [actions.label(name).replace('_', '')
                for name in self.SUBMENUS]

    def test_with_a_book_open_both_are_offered(self):
        shown = self._shown()
        for name in self._names():
            self.assertIn(name, shown)

    def test_with_no_book_open_neither_is(self):
        self.window.filehandler.close_file()
        pump()
        shown = self._shown()
        self.assertTrue(shown, 'the menu shows nothing at all')
        for name in self._names():
            self.assertNotIn(name, shown)

    def test_they_are_back_when_a_book_is_opened_again(self):
        self.window.filehandler.close_file()
        pump()
        self.window.filehandler.open_file(NORMAL_ZIP)
        self.wait_for_pages()
        shown = self._shown()
        for name in self._names():
            self.assertIn(name, shown)

    def test_a_submenu_still_opens(self):
        """The item is hidden by an action, and an item with an action
        is usually one that runs it: this one goes on opening its
        submenu, and the book stays open."""
        before = self._shown()
        wanted = self._names()[0]
        popup = self.window.popup
        called = [widget for widget in (popup, *descendants(popup))
                  if isinstance(widget, Gtk.Label) and widget.get_mapped()
                  and widget.get_text() == wanted]
        button = called[-1] if called else None
        while button is not None \
                and button.__gtype__.name != 'GtkModelButton':
            button = button.get_parent()
        self.assertIsNotNone(button, 'no item is called %r' % wanted)
        button.activate()
        self.assertTrue(wait_for(
            lambda: len(self._labels()) > len(before)),
            'activating the item opened nothing')
        self.assertTrue(self.window.filehandler.file_loaded)


class RestartOnABookTest(MComixTest):

    """What a restart hands the new MComix to open: what reopens the
    page on screen, which for a picture is not always the picture."""

    def setUp(self):
        super().setUp()
        self.prepare_main_window()
        self.window = None

    def tearDown(self):
        if self.window is not None:
            self.window.terminate_program()
            self.window.destroy()
        main.set_main_window(None)
        pump()
        super().tearDown()

    def _reading(self, path, pages, page):
        self.open_main_window(open_path=path)
        handler = self.window.imagehandler
        self.assertTrue(wait_for(
            lambda: self.window.filehandler.file_loaded
            and handler.get_number_of_pages() == pages, seconds=20),
            handler.get_number_of_pages())
        self.window.set_page(page)
        pump()

    def _restarted_with(self):
        self.window.close_program = lambda: None
        with unittest.mock.patch.object(main.process,
                                        'launch_mcomix') as launch:
            self.window.restart_program()
        return launch.call_args.args

    def test_a_folder_read_with_its_folders_is_reopened_as_that(self):
        """The fourth page of the tree is the first picture of its
        own folder: handed over by itself it opened that folder, at a
        page four that folder does not have."""
        prefs['open folder tree as one book'] = True
        series = os.path.join(self.tmp_dir, 'Series')
        picture = get_testfile_path('images', '01-JPG-Indexed.jpg')
        for name in ('Volume 1/1.jpg', 'Volume 1/2.jpg', 'Volume 1/3.jpg',
                     'Volume 2/1.jpg', 'Volume 2/2.jpg'):
            path = os.path.join(series, *name.split('/'))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            shutil.copy(picture, path)
        self._reading(series, 5, 4)
        self.assertEqual((series, 4, 'Volume 2/1.jpg'),
                         self._restarted_with())

    def test_an_archive_is_reopened_at_the_file_of_its_page(self):
        """By its name, which finds the page however the archive is
        sorted by the time it is opened again."""
        archive = NORMAL_ZIP
        self._reading(archive, 4, 3)
        self.assertEqual((archive, 3, 'images/03-PNG-RGB.png'),
                         self._restarted_with())

    def test_a_picture_in_a_folder_is_reopened_as_itself(self):
        folder = os.path.join(self.tmp_dir, 'Pictures')
        os.makedirs(folder)
        picture = get_testfile_path('images', '01-JPG-Indexed.jpg')
        for name in ('1.jpg', '2.jpg'):
            shutil.copy(picture, os.path.join(folder, name))
        self._reading(os.path.join(folder, '1.jpg'), 2, 2)
        self.assertEqual((os.path.join(folder, '2.jpg'), 2, None),
                         self._restarted_with())


class WhatAPageCarriesThroughASaveTest(MComixTest):

    """A book written back over its archive has its pages numbered
    anew, and what is kept by a page's name in the archive follows it.

    The book is a copy of the four-page test archive: page 1 a JPEG,
    page 2 a JPEG, pages 3 and 4 PNGs, all under "images/".
    """

    def setUp(self):
        super().setUp()
        self.prepare_main_window()
        fresh_bookmarks_store()
        self.book = os.path.join(self.tmp_dir, 'book.zip')
        shutil.copyfile(NORMAL_ZIP, self.book)
        self.open_main_window(open_path=self.book)
        self.handler = self.window.filehandler
        self._opened(4)

    def tearDown(self):
        self.close_main_window()
        fresh_bookmarks_store()
        super().tearDown()

    def _opened(self, pages):
        images = self.window.imagehandler
        self.assertTrue(wait_for(
            lambda: self.handler.file_loaded
            and images.get_number_of_pages() == pages
            and all(images.page_is_available(page)
                    for page in range(1, pages + 1)), seconds=20),
            images.get_number_of_pages())

    def _identity(self, page):
        return self.handler.page_identity(page)

    def _save_without(self, page):
        actions = self.window.file_actions
        self.assertTrue(actions.remove_pages({page}))
        self.assertTrue(actions.save_archive())

    def _reopened(self, pages):
        self.window.file_actions.forget_changes()
        # Left at its first page, so that nothing asks whether to go on
        # reading from where it was left.
        self.window.set_page(1)
        self.handler.open_file(self.book)
        self._opened(pages)

    def _skipped(self):
        images = self.window.imagehandler
        return [page for page in range(1, images.get_number_of_pages() + 1)
                if images.is_skipped(page)]

    def test_the_pages_are_called_what_the_archive_now_calls_them(self):
        self.assertEqual('images/03-PNG-RGB.png', self.handler.page_member(3))
        self._save_without(1)
        self.assertEqual(['1 - book.jpg', '2 - book.png', '3 - book.png'],
                         [self.handler.page_member(page)
                          for page in (1, 2, 3)])
        self.assertEqual(2, self.handler.page_of_member('2 - book.png'))
        self.assertIsNone(
            self.handler.page_of_member('images/03-PNG-RGB.png'))
        self._reopened(3)
        self.assertEqual(['1 - book.jpg', '2 - book.png', '3 - book.png'],
                         [self.handler.page_member(page)
                          for page in (1, 2, 3)])

    def test_a_mark_stays_on_its_page(self):
        """Marked by the name it had, the page was no longer skipped
        once the book had been written and opened again."""
        page_marks.mark(*self._identity(3), page_marks.SKIP, True)
        self._save_without(1)
        self.assertEqual([2], self._skipped())
        self._reopened(3)
        self.assertEqual([2], self._skipped())
        self.assertFalse(page_marks.marked(
            self.book, 'images/03-PNG-RGB.png', page_marks.SKIP))

    def test_a_second_save_does_not_hand_it_to_another_page(self):
        """Written twice, the third page of the book as it came is
        called first "2 - book.png" and then "1 - book.png", and the
        fourth takes the name it left."""
        page_marks.mark(*self._identity(3), page_marks.SKIP, True)
        self._save_without(1)
        self._save_without(1)
        self.assertEqual([1], self._skipped())
        self._reopened(2)
        self.assertEqual([1], self._skipped())

    def test_the_mark_of_a_page_taken_out_goes_with_it(self):
        page_marks.mark(*self._identity(1), page_marks.SKIP, True)
        self._save_without(1)
        self.assertEqual([], self._skipped())
        self.assertFalse(page_marks.any_marked(self.book, page_marks.SKIP))

    def test_a_turn_stays_on_its_page(self):
        page_rotations.remember(*self._identity(4), 90)
        self._save_without(2)
        self.assertEqual([0, 0, 90], [page_rotations.rotation(
            *self._identity(page)) for page in (1, 2, 3)])
        self._reopened(3)
        self.assertEqual([0, 0, 90], [page_rotations.rotation(
            *self._identity(page)) for page in (1, 2, 3)])

    def test_a_bookmark_finds_its_page_by_the_new_name(self):
        store = bookmark_backend.BookmarksStore
        self.window.set_page(3)
        pump()
        store.add_current_to_bookmarks()
        self.assertEqual(['images/03-PNG-RGB.png'], [
            bookmark.get_member()
            for bookmark in store.bookmarks_for_path(self.book)])
        self._save_without(1)
        self.assertEqual(['2 - book.png'], [
            bookmark.get_member()
            for bookmark in store.bookmarks_for_path(self.book)])

    def test_the_cover_chosen_for_the_library_follows(self):
        library = backend.LibraryBackend()
        self.assertTrue(library.add_book(self.book))
        self.assertTrue(library.set_chosen_cover(
            self.book, 'images/03-PNG-RGB.png'))
        self._save_without(1)
        self.assertEqual('2 - book.png', library.get_chosen_cover(self.book))

    def test_the_cover_of_a_page_taken_out_is_not_another_page(self):
        """Written once the pages are numbered, and the page that takes
        the place of one taken out takes its name: the cover chosen
        stayed by that name, and was the page after it."""
        library = backend.LibraryBackend()
        self.assertTrue(library.add_book(self.book))
        self._save_without(1)
        self.assertTrue(library.set_chosen_cover(self.book, '2 - book.png'))
        self._save_without(2)
        self.assertEqual('2 - book.png', self.handler.page_member(2))
        self.assertIsNone(library.get_chosen_cover(self.book))

    def test_the_bookmark_of_a_page_taken_out_is_not_another_page_s(self):
        """It stays, as a bookmark does whose file is deleted, and goes
        by its page number rather than by a name another page has."""
        store = bookmark_backend.BookmarksStore
        self._save_without(1)
        self.window.set_page(2)
        pump()
        store.add_current_to_bookmarks()
        self.assertEqual(['2 - book.png'], [
            bookmark.get_member()
            for bookmark in store.bookmarks_for_path(self.book)])
        self._save_without(2)
        self.assertEqual('2 - book.png', self.handler.page_member(2))
        self.assertEqual([None], [
            bookmark.get_member()
            for bookmark in store.bookmarks_for_path(self.book)])

    def test_a_page_named_by_hand_keeps_what_it_carries_under_that_name(self):
        page_marks.mark(*self._identity(2), page_marks.SKIP, True)
        with unittest.mock.patch.object(self.window.file_actions,
                                        'offer_to_save'):
            self.assertEqual('title.jpg', self.window.file_actions
                             .rename_page(2, 'title'))
        self.assertTrue(self.window.file_actions.save_archive())
        self.assertEqual('title.jpg', self.handler.page_member(2))
        self.assertEqual([2], self._skipped())
        self._reopened(4)
        self.assertEqual(
            [page for page in (1, 2, 3, 4)
             if self.handler.page_member(page) == 'title.jpg'],
            self._skipped())


class ResumeAfterSaveAndQuitTest(MComixTest):

    """The next start after "Save and quit" opens the book at its page.

    The quit's half was tested - it sets the preference and keeps the
    window size - but nothing started a window afterwards to see what
    it made of the file the quit had written.
    """

    def setUp(self):
        super().setUp()
        self.prepare_main_window()

    def _window(self, path=None):
        window = main.MainWindow(open_path=path)
        main.set_main_window(window)
        self.addCleanup(close_a_main_window, window)
        return window

    @staticmethod
    def _where(window):
        page = window.imagehandler.get_current_page()
        return page, window.imagehandler.get_page_filename(page)

    def _quit_and_start_again(self, path, page):
        """Open <path> at <page>, quit as "Save and quit" leaves things,
        and start a window with no file named; what that one shows."""
        window = self._window(path)
        self.assertTrue(wait_for(
            lambda: window.imagehandler.get_number_of_pages() >= page))
        window.set_page(page)
        pump()
        left = self._where(window)
        # What save_and_terminate_program() leaves, less the quit.
        prefs['previous quit was quit and save'] = True
        window.write_config_files()
        close_a_main_window(window)

        again = self._window()
        self.assertTrue(wait_for(
            lambda: again.imagehandler.get_number_of_pages() > 0))
        pump()
        self.assertFalse(prefs['previous quit was quit and save'])
        return left, self._where(again)

    def test_an_archive_opens_at_the_page_it_was_left_on(self):
        left, again = self._quit_and_start_again(NORMAL_ZIP, 3)
        self.assertEqual((3, '03-PNG-RGB.png'), left)
        self.assertEqual(left, again)

    def test_a_directory_opens_at_the_image_it_was_left_on(self):
        left, again = self._quit_and_start_again(
            get_testfile_path('images', 'portrait-no-exif.png'), 5)
        self.assertEqual(left, again)

    def test_a_plain_quit_before_it_opens_nothing(self):
        window = self._window(NORMAL_ZIP)
        self.assertTrue(wait_for(
            lambda: window.imagehandler.get_number_of_pages() > 0))
        window.write_config_files()
        close_a_main_window(window)
        again = self._window()
        pump()
        self.assertFalse(again.filehandler.file_loaded)


class InvertedColoursAtStartUpTest(MainWindowLaterTest):

    """The action Ctrl+I inverts the colours with, on a window that
    starts with the preference already set.

    One main window at a time: building a second inside a live one hangs
    on the worker threads, so this starts its own rather than reusing
    MainWindowTest's.
    """

    def setUp(self):
        super().setUp()
        prefs['invert color'] = True
        self.open_main_window()
        pump()

    def test_the_action_starts_as_inverted_as_the_pages(self):
        """The enhancer reads the preference, so an action that started
        off would make the first Ctrl+I set the colours to what they
        already were."""
        self.assertTrue(self.window.enhancer.invert_color)
        self.assertTrue(self.window.actiongroup.get_action(
            'invert_color').get_active())


class ZoomModeAtStartUpTest(MainWindowLaterTest):

    """Which zoom modes a window passes through as it starts.

    Gtk.RadioAction only announced a change that changed something, so
    starting in manual mode - the value the radio group was built with -
    needed another mode activated first to make the callback run. The
    modes are one Gio.SimpleAction now, and activating it emits
    change-state whatever its current value is, so the detour is not
    needed; it ran change_zoom_mode() for a mode the reader had not
    asked for, wrote that mode into the preference and redrew.
    """

    def setUp(self):
        super().setUp()
        prefs['zoom mode'] = constants.ZoomMode.MANUAL
        self.seen = []
        original = main.MainWindow.change_zoom_mode

        def change_zoom_mode(window, radioaction=None, *args):
            original(window, radioaction, *args)
            self.seen.append(prefs['zoom mode'])

        main.MainWindow.change_zoom_mode = change_zoom_mode
        self.addCleanup(setattr, main.MainWindow, 'change_zoom_mode',
                        original)
        self.open_main_window()
        pump()

    def test_manual_mode_is_reached_without_passing_through_another(self):
        self.assertEqual([constants.ZoomMode.MANUAL], self.seen,
                         'starting in manual mode changed the zoom mode '
                         'more than once')

    def test_the_preference_is_the_mode_it_started_in(self):
        self.assertEqual(constants.ZoomMode.MANUAL, prefs['zoom mode'])



class StartUpOptionsTest(MComixTest):

    """What the command line and the preferences ask of a window as it
    starts: each is an action activated once, so the menus show what
    is in effect."""

    def setUp(self):
        super().setUp()
        self.prepare_main_window()

    def _start(self, **options):
        self.open_main_window(**options)
        self.addCleanup(self._close)
        pump()
        return self.window

    def _close(self):
        main_dialog._close_dialog()
        if self.window.slideshow.is_running():
            self.window.actiongroup.get_action('slideshow').activate()
        self.close_main_window()

    def _active(self, name):
        return self.window.actiongroup.get_action(name).get_active()

    def test_the_command_line_options_are_in_effect(self):
        self._start(fullscreen=True, manga_mode=True, double_page=True,
                    zoom_mode=constants.ZoomMode.WIDTH)
        for name in ('fullscreen', 'manga_mode', 'double_page'):
            with self.subTest(action=name):
                self.assertTrue(self._active(name))
        self.assertEqual(constants.ZoomMode.WIDTH, prefs['zoom mode'])

    def _written(self):
        main.preferences.write_preferences_file()
        with open(constants.PREFERENCE_PATH, encoding='utf-8') as handle:
            return json.load(handle)

    def test_the_command_line_options_are_for_this_start_alone(self):
        """"mcomix -m" once made every later start read right to left,
        and -d and -w the same for double page and the zoom: each was
        written out as the default the toggle stands for."""
        self._start(manga_mode=True, double_page=True,
                    zoom_mode=constants.ZoomMode.WIDTH)
        written = self._written()
        for name in ('default manga mode', 'default double page',
                     'zoom mode'):
            with self.subTest(preference=name):
                self.assertNotIn(name, written)

    def test_a_mode_changed_after_the_start_is_kept(self):
        self._start(zoom_mode=constants.ZoomMode.WIDTH)
        self.window.actiongroup.get_action('fit_height_mode').activate()
        pump()
        self.assertEqual(constants.ZoomMode.HEIGHT,
                         self._written()['zoom mode'])

    def test_a_slideshow_asked_for_starts_once_the_book_is_open(self):
        """"mcomix --slideshow book.cbz" started no slideshow: the action
        was activated as the window was built, while the book was still
        being read, and an action is not usable without a book open."""
        self._start(open_path=NORMAL_ZIP, is_slideshow=True)
        self.assertTrue(wait_for(lambda: self.window.filehandler.file_loaded))
        pump()
        self.assertTrue(self.window.slideshow.is_running())
        self.assertTrue(self._active('slideshow'))
        # Once: the next book opened does not start it again.
        self.window.actiongroup.get_action('slideshow').activate()
        self.window.filehandler.open_file(
            get_testfile_path('images', '03-PNG-RGB.png'))
        self.assertTrue(wait_for(lambda: self.window.filehandler.file_loaded))
        pump()
        self.assertFalse(self.window.slideshow.is_running())

    def test_a_slideshow_asked_for_with_a_picture_starts_at_once(self):
        """A picture is open by the time the window has opened it, and
        the slideshow starts then rather than waiting for a book."""
        self._start(open_path=get_testfile_path('images', '03-PNG-RGB.png'),
                    is_slideshow=True)
        self.assertTrue(self.window.filehandler.file_loaded)
        self.assertTrue(self.window.slideshow.is_running())

    def test_the_library_can_be_asked_for_at_start(self):
        self._start(show_library=True)
        self.assertIsNotNone(main_dialog.get_dialog())

    def test_the_preferences_that_are_toggles_are_shown_on(self):
        for preference in ('stretch', 'invert smart scroll',
                           'keep transformation', 'shuffle books'):
            prefs[preference] = True
        prefs['rotation'] = 90
        self._start()
        for name in ('stretch', 'invert_scroll', 'keep_transformation',
                     'shuffle_books'):
            with self.subTest(action=name):
                self.assertTrue(self._active(name))
        self.assertEqual(90, prefs['rotation'])

    def test_a_turn_is_forgotten_unless_it_is_to_be_kept(self):
        prefs['keep transformation'] = False
        prefs['rotation'] = 90
        prefs['horizontal flip'] = prefs['vertical flip'] = True
        self._start()
        self.assertEqual((0, False, False),
                         (prefs['rotation'], prefs['horizontal flip'],
                          prefs['vertical flip']))


class ResumeAtTheFileOfThePageTest(MainWindowLaterTest):

    """A "quit and save" is resumed at the file of its page, where it
    was kept, rather than at the page number."""

    def test_the_file_of_the_page_decides_over_its_number(self):
        path = NORMAL_ZIP
        with open(constants.FILEINFO_PICKLE_PATH, 'wb') as stored:
            pickle.dump([path, 1], stored)
            pickle.dump('images/03-PNG-RGB.png', stored)
        prefs['previous quit was quit and save'] = True
        self.open_main_window()
        self.assertTrue(wait_for(
            lambda: not self.window.filehandler.file_loading
            and self.window.imagehandler.page_is_available(), seconds=20))
        self.assertEqual(3, self.window.imagehandler.get_current_page())

# vim: expandtab:sw=4:ts=4

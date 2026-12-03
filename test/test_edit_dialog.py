"""The archive editor, and the Save As chooser it opens.

The note under the file list was a Gtk.FileChooser extra widget, which
GTK4 does not have: setting it raised AttributeError and took the whole
Save As branch with it.
"""

import errno
import os
import shutil
import tarfile
import unittest.mock
import zipfile

from gi.repository import Gdk, Gio, GObject, Gtk

from . import (MComixTest, MainWindowLaterTest, children, descendants,
               get_testfile_path, hold_open, prompts_over, pump,
               simple_file_chooser, take_activation_from, visible_prompts,
               wait_for)

from mcomix import archive_packer
from mcomix import archive_tools
from mcomix import constants
from mcomix import edit_dialog
from mcomix import file_chooser_simple_dialog
from mcomix import page_marks
from mcomix import thumbnail_list
from mcomix import widgets
from mcomix import message_dialog
from mcomix.dialog import Response
from mcomix.library import backend
from mcomix.preferences import prefs


class EditArchiveDialogTest(MComixTest):

    def setUp(self):
        super().setUp()
        self.open_main_window_on_a_book()
        self.dialog = edit_dialog._EditArchiveDialog(self.window)
        pump()

    def tearDown(self):
        for window in Gtk.Window.list_toplevels():
            if isinstance(window, file_chooser_simple_dialog.
                          SimpleFileChooserDialog):
                window.destroy()
        self.dialog.destroy()
        edit_dialog.close_dialog()
        self.close_main_window()
        super().tearDown()

    def test_the_buttons_end_with_the_one_that_applies(self):
        """Import, which closes nothing, came last, after Apply."""
        labels = [child.get_label()
                  for child in children(self.dialog._button_row)]
        self.assertEqual(['_Import', '_Cancel', 'Save _As', 'A_pply'], labels)
        self.assertTrue(self.dialog.get_widget_for_response(
            Response.APPLY).has_css_class('suggested-action'))

    def test_a_popup_menu_is_let_go_of_when_the_editor_closes(self):
        """A Gtk.PopoverMenu is parented to the widget it opens over,
        and GTK finalizes that widget with the menu still on it:
        "Finalizing MComixColumnListView, but it still has children
        left: GtkPopoverMenu"."""
        self._load()
        menus = [self.dialog._image_area._popup_menu,
                 self.dialog._comment_area._popup_menu]
        widgets.popup_at(menus[0], self.dialog._image_area._grid, 0, 0)
        widgets.popup_at(menus[1], self.dialog._comment_area._list, 0, 0)
        pump()
        self.assertTrue(all(menu.get_parent() is not None for menu in menus),
                        'neither menu was parented, so this proves nothing')

        self.dialog.destroy()
        pump()

        self.assertEqual([menu for menu in menus
                          if menu.get_parent() is not None], [],
                         'the editor was finalized with a menu still on it')

    # -- The editor and the book it belongs to ----------------------------

    def _editors(self):
        """Every archive editor on screen."""
        return [window for window in Gtk.Window.list_toplevels()
                if isinstance(window, edit_dialog._EditArchiveDialog)
                and window.get_visible()]

    def _editors_listening(self):
        """How many editors are still told when a book closes.

        Read off the callback list itself: a destroyed dialog is not
        collected, so one that never unsubscribed goes on answering.
        """
        callbacks = self.window.filehandler.__dict__.get('file_closed')
        if callbacks is None:
            return 0
        held = getattr(callbacks, '_CallbackList__callbacks')
        return len([1 for reference, _function in held
                    if reference is not None
                    and isinstance(reference(),
                                   edit_dialog._EditArchiveDialog)])

    def test_the_editor_closes_with_the_book_it_edits(self):
        """Its lists are one book's pages and comment files, out of a
        temporary directory that goes when the book does: a save then
        fails on files that have been cleaned up, and Apply would hand
        the window a listing of them."""
        self.assertEqual(len(self._editors()), 1, 'no editor was open')
        self.window.filehandler.close_file()
        pump()
        self.assertEqual(self._editors(), [],
                         'the editor stood over a book that had gone')

    def test_the_editor_that_closed_is_not_the_one_the_menu_opens(self):
        """open_dialog() presents the editor it holds, so an editor that
        closed itself has to be let go of or the menu presents a window
        that is not there."""
        edit_dialog._dialog = self.dialog
        try:
            self.window.filehandler.close_file()
            pump()
            self.assertIsNone(edit_dialog._dialog)
        finally:
            edit_dialog._dialog = None

    def test_a_closed_editor_stops_hearing_about_books(self):
        self.assertEqual(self._editors_listening(), 1,
                         'the editor is not listening at all')
        self.dialog.destroy()
        pump()
        self.assertEqual(self._editors_listening(), 0,
                         'a closed editor would answer the next book too')

    def _apply(self, listing=None):
        """Press Apply, the editor's pages being <listing> where given,
        and let the window take them."""
        if listing is not None:
            self.dialog._image_area.get_file_listing = lambda: listing
        self.dialog._response(self.dialog, Response.APPLY)
        pump()

    def _edited(self):
        """Take a page out in the editor, which nothing else knows of."""
        self._load()
        self.assertGreater(self.dialog._image_area._grid.model.get_n_items(), 1,
                           'the fixture has too few pages')
        self.dialog._image_area._grid.select_only(0)
        self.dialog._image_area._remove_pages()
        self.assertTrue(self.dialog.changes_not_applied())

    def _closing_prompts(self):
        """The question asked before a book the editor is working on
        closes, as opposed to the offer to write the archive."""
        return [window for window in Gtk.Window.list_toplevels()
                if isinstance(window, message_dialog.MessageDialog)
                and window.get_widget_for_response(Response.NO) is not None
                and window.dialog_id is None]

    def test_the_editors_work_is_asked_about_before_the_book_closes(self):
        """What the editor holds cannot be written from anywhere else
        once the book has gone, so this is the one question on the way
        out that can stop the close."""
        self._edited()
        edit_dialog._dialog = self.dialog
        try:
            self.window.filehandler.close_file()
            pump()
            prompts = self._closing_prompts()
            self.assertEqual(len(prompts), 1,
                             'the editor was emptied without a word')
            self.assertTrue(self.window.filehandler.file_loaded,
                            'the book closed before the question was answered')
            prompts[0].emit('response', Response.NO)
            pump()
            self.assertTrue(self.window.filehandler.file_loaded,
                            'the book closed although the reader said no')
        finally:
            edit_dialog._dialog = None
            for prompt in self._closing_prompts():
                prompt.destroy()
            pump()

    def test_letting_the_book_go_closes_it(self):
        self._edited()
        edit_dialog._dialog = self.dialog
        try:
            self.window.filehandler.close_file()
            pump()
            prompts = self._closing_prompts()
            self.assertEqual(len(prompts), 1)
            prompts[0].emit('response', Response.YES)
            pump()
            self.assertFalse(self.window.filehandler.file_loaded,
                             'the book was kept although the reader let it go')
        finally:
            edit_dialog._dialog = None
            for prompt in self._closing_prompts():
                prompt.destroy()
            pump()

    def test_an_editor_holding_nothing_new_is_not_asked_about(self):
        self._load()
        edit_dialog._dialog = self.dialog
        try:
            self.assertFalse(self.dialog.changes_not_applied())
            self.window.filehandler.close_file()
            pump()
            self.assertEqual(self._closing_prompts(), [],
                             'it asked about an editor with nothing in it')
            self.assertFalse(self.window.filehandler.file_loaded)
        finally:
            edit_dialog._dialog = None

    def test_a_listing_handed_to_the_window_is_no_longer_held(self):
        self._edited()
        self._apply()
        self.assertFalse(self.dialog.changes_not_applied(),
                         'the window has the listing, so the editor is not '
                         'the only place it lives')

    def test_a_change_made_after_applying_is_held_again(self):
        self._edited()
        self._apply()
        self.dialog._image_area._grid.select_only(0)
        self.dialog._image_area._remove_pages()
        self.assertTrue(self.dialog.changes_not_applied())

    def test_a_comment_renamed_and_not_saved_is_held(self):
        """Apply hands the window the pages alone, so a name given to a
        comment file lives in the editor until the book is written."""
        self._load()
        rows = list(self.dialog._comment_area._list.each_row())
        self.assertTrue(rows, 'the fixture holds no comment file')
        self.dialog._comment_area._give_name(rows[0], 'Notes.txt')
        self.assertTrue(self.dialog.changes_not_applied())

    def test_quitting_asks_once_and_not_again_from_the_quit_itself(self):
        """close_program() asks, and terminate_program() closes the
        book under it: a question raised from there would stand with
        the main loop already gone."""
        self._edited()
        edit_dialog._dialog = self.dialog
        try:
            with unittest.mock.patch.object(self.window,
                                            'terminate_program') as quit_now:
                self.window.close_program()
                pump()
                prompts = self._closing_prompts()
                self.assertEqual(len(prompts), 1, 'MComix quit without a word')
                prompts[0].emit('response', Response.YES)
                pump()
            quit_now.assert_called_once_with()

            self.window.terminate_program()
            pump()
            self.assertEqual(self._closing_prompts(), [],
                             'the quit itself asked a second time')
            self.assertIsNone(edit_dialog._dialog,
                              'the editor outlived the program')
        finally:
            edit_dialog._dialog = None
            for prompt in self._closing_prompts():
                prompt.destroy()
            pump()

    def test_a_page_with_no_path_is_left_out_of_the_image_area(self):
        """The page count is read once and the paths one at a time, so a
        book closed in between leaves pages that answer with no path at
        all - and os.path.basename() does not take None."""
        area = self.dialog._image_area
        handler = self.window.imagehandler
        pages = handler.get_number_of_pages()
        self.assertGreater(pages, 1, 'the fixture archive has too few pages')
        real = handler.get_path_to_page

        def gone(page=None):
            return None if page == 1 else real(page)

        handler.get_path_to_page = gone
        try:
            area.fetch_images()
        finally:
            handler.get_path_to_page = real

        self.assertEqual(len(area.get_file_listing()), pages - 1,
                         'the page with no path was not left out')

    def test_a_page_arriving_after_the_editor_closed_leaves_it_closed(self):
        """cleanup() stops the thumbnailing thread, and the
        page_available listener's refresh() starts it again: a page
        extracted afterwards put a destroyed editor back to work, for as
        long as Python had not collected it."""
        area = self.dialog._image_area
        self.dialog.destroy()
        pump()
        self.assertTrue(area._grid._updates_stopped,
                        'cleanup() left the thumbnailer running')

        handler = self.window.imagehandler
        # page_available() refuses a page it has already announced.
        handler._available_images.discard(0)
        handler.page_available(1)
        pump()

        self.assertTrue(area._grid._updates_stopped,
                        'a closed editor was put back to work')

    def test_pages_let_out_together_ask_the_editor_once(self):
        """The sidebar's cost again: one refresh of every empty cell per
        page let out, while the editor was open on a book still being
        unpacked."""
        area = self.dialog._image_area
        pump()
        with unittest.mock.patch.object(area._grid, 'refresh') as refresh:
            for page in range(1, self.window.imagehandler.get_number_of_pages() + 1):
                area._on_page_available(page)
            self.assertEqual(refresh.call_count, 0)
            self.assertTrue(wait_for(lambda: refresh.call_count > 0))
            self.assertFalse(area._grid._refresh_source.running)
        self.assertEqual(refresh.call_count, 1)

    def test_a_refresh_pending_when_the_editor_closes_is_dropped(self):
        """Run after the close, it would clear the flag stop_update()
        set, as a page arriving afterwards did."""
        area = self.dialog._image_area
        area._on_page_available(1)
        timer = area._grid._refresh_source
        self.assertTrue(timer.running)
        self.dialog.destroy()
        pump()
        self.assertFalse(timer.running)
        self.assertTrue(area._grid._updates_stopped)

    def test_a_failed_load_gives_the_window_its_cursor_back(self):
        """The wait cursor is set on the main window rather than on the
        editor, so anything getting out of the loading left the whole
        program pointing at it, with an editor that could neither save
        nor import."""
        def refuse():
            raise OSError(5, 'Input/output error')

        with unittest.mock.patch.object(self.dialog._image_area,
                                        'fetch_images', refuse):
            with self.assertRaises(OSError):
                self.dialog._load_original_files()
        pump()
        self.assertIsNone(self.window.page_area.get_cursor(),
                          'the window was left pointing at a wait cursor')
        self.assertTrue(self.dialog._save_button.get_sensitive())
        self.assertTrue(self.dialog._import_button.get_sensitive())

    def test_a_load_that_finishes_leaves_no_cursor_behind_either(self):
        self._load()
        self.assertIsNone(self.window.page_area.get_cursor())
        self.assertTrue(self.dialog._save_button.get_sensitive())

    def test_a_save_that_will_not_fit_is_refused_before_it_starts(self):
        """The packer unwinds from a disk that fills up under it, but
        only after writing until it does.  All of the new archive has to
        fit beside the old one, which does not give its room up until it
        has been replaced."""
        target = os.path.join(self.tmp_dir, 'saved.cbz')
        standing = len(prompts_over(self.window))
        real = shutil.disk_usage

        def nearly_full(path):
            usage = real(path)
            return usage.__class__(usage.total, usage.used, 1)

        with unittest.mock.patch('shutil.disk_usage', nearly_full):
            self.dialog._pack_archive(target)
        pump()

        try:
            self.assertEqual(len(prompts_over(self.window)), standing + 1,
                             'the failure was not reported')
            self.assertFalse(os.path.exists(target))
            self.assertEqual([name for name in os.listdir(self.tmp_dir)
                              if archive_tools.is_working_file(name)], [],
                             'a temporary archive was written anyway')
        finally:
            for dialog in prompts_over(self.window):
                dialog.destroy()
            pump()

    def test_a_save_that_fits_is_not_refused(self):
        target = os.path.join(self.tmp_dir, 'saved.cbz')
        self._load()
        self.dialog._pack_archive(target)
        pump()
        self.assertTrue(os.path.exists(target), 'the archive was not written')

    def test_a_save_that_fails_partway_says_so_and_lets_go(self):
        """Only the temporary file was guarded.  A failure at the rename
        over the old archive, or at the permissions on the new one,
        escaped into the signal handler that asked for the save and left
        the dialog insensitive under a wait cursor."""
        target = os.path.join(self.tmp_dir, 'saved.cbz')
        standing = len(prompts_over(self.window))

        def refuse(*args, **kwargs):
            raise OSError(13, 'Permission denied')

        with unittest.mock.patch('os.rename', refuse), \
                unittest.mock.patch('os.replace', refuse):
            self.dialog._pack_archive(target)
        pump()

        try:
            self.assertEqual(len(prompts_over(self.window)), standing + 1,
                             'the failure was not reported')
            self.assertFalse(os.path.exists(target),
                             'a broken archive was left under the real name')
            self.assertEqual([name for name in os.listdir(self.tmp_dir)
                              if archive_tools.is_working_file(name)], [],
                             'the temporary archive was left behind')
        finally:
            # A dialog left standing is answered by whichever test goes
            # looking for one next.
            for dialog in prompts_over(self.window):
                dialog.destroy()
            pump()

    # -- Applying the edited listing --------------------------------------

    def test_applying_shows_the_page_that_is_first_in_the_new_order(self):
        """The pixbufs the handler is holding stand against the page
        numbers of the listing that was there before, so a book whose
        pages have been reordered must not be drawn from them."""
        self._load()
        listing = list(self.dialog._image_area.get_file_listing())
        self.assertGreater(len(listing), 1, 'the fixture has too few pages')
        handler = self.window.imagehandler
        # Every page of this archive is the same one-pixel picture, so
        # the pixbuf read for the old page 1 can only be told from a
        # fresh one by identity - which is the whole question here.
        stale = handler._get_pixbuf(0)

        reordered = list(reversed(listing))
        self._apply(reordered)

        self.assertEqual(handler._image_files, reordered)
        self.assertEqual(handler.get_current_page(), 1)
        self.assertIsNot(handler._get_pixbuf(0), stale,
                         'page 1 was drawn from the pixbuf read for the '
                         'page that used to be first')

    def test_applying_a_removal_redraws_the_book_it_shortened(self):
        """Applying went through set_page(1), which returns early when
        it is asked for the page that is current already - page 1, as
        often as not - so nothing was drawn or counted again and the
        window went on describing the book that had just been replaced.
        """
        listing = self._three_pages_or_more()
        handler = self.window.imagehandler
        self.assertEqual(handler.get_current_page(), 1,
                         'the book does not start where this test needs it')

        kept = listing[:-1]
        self._apply(kept)

        self.assertEqual(handler.get_number_of_pages(), len(kept))
        self.assertIn('/ %d]' % len(kept), self.window.get_title(),
                      'the title still counts the pages that were removed')
        self.assertEqual(self.window.statusbar.get_page_number(),
                         '1 / %d' % len(kept))

    def test_an_applied_change_is_written_when_the_book_is_left(self):
        """Apply hands the window the editor's listing, and the window
        held it against nothing: leaving the book, even with "Write
        again before closing" answered Save for good, wrote nothing."""
        self._load()
        listing = self.window.imagehandler.get_image_files()
        self.assertFalse(self.window.file_actions.has_unsaved_changes())
        self._apply(listing[1:])
        self.assertTrue(self.window.file_actions.has_unsaved_changes(),
                        'the applied listing is not held as a change')
        self.assertTrue(self.window.file_actions.undo())
        self.assertEqual(self.window.imagehandler.get_image_files(), listing)

    def test_applying_the_book_as_it_is_is_no_change(self):
        self._load()
        self._apply(self.window.imagehandler.get_image_files())
        self.assertFalse(self.window.file_actions.has_unsaved_changes())

    def test_applying_a_book_with_no_pages_left_leaves_the_window_alone(self):
        """There is no page to move to, and applying an edit was not
        asked to close the file."""
        self._load()
        self._apply([])
        self.assertEqual(self.window.imagehandler.get_number_of_pages(), 0)

    # -- Taking a change back ---------------------------------------------

    def _shortcut(self, accelerator):
        """The dialog's Gtk.Shortcut for <accelerator>, if it has one."""
        wanted = Gtk.ShortcutTrigger.parse_string(accelerator).to_string()
        for controller in self.dialog.observe_controllers():
            if not isinstance(controller, Gtk.ShortcutController):
                continue
            for index in range(controller.get_n_items()):
                shortcut = controller.get_item(index)
                if shortcut.get_trigger().to_string() == wanted:
                    return shortcut
        return None

    def _press(self, accelerator):
        """Do what pressing <accelerator> over the dialog does."""
        shortcut = self._shortcut(accelerator)
        self.assertIsNotNone(shortcut, '%s is not bound' % accelerator)
        return shortcut.get_action().activate(
            Gtk.ShortcutActionFlags(0), self.dialog, None)

    def _save_as_chooser(self):
        """Answer the editor with Save as; the chooser that opens."""
        self.dialog._response(self.dialog, constants.RESPONSE_SAVE_AS)
        pump()
        return simple_file_chooser()

    def _pages(self):
        return list(self.dialog._image_area.get_file_listing())

    def _load(self):
        """Load the book's pages into the editor, as opening it does."""
        self.dialog._load_original_files()
        pump()

    def _first_page_removed(self):
        """Load the pages and remove the first; return them as they were
        before."""
        self._load()
        before = self._pages()
        self.dialog._image_area._grid.select_only(0)
        self.dialog._image_area._remove_pages()
        return before

    def _three_pages_or_more(self):
        """Load the pages and return them, once sure there are enough to
        pick some out and leave some."""
        self._load()
        listing = self._pages()
        self.assertGreater(len(listing), 2, 'the fixture has too few pages')
        return listing

    def test_control_z_takes_a_removal_back(self):
        self._load()
        before = self._pages()
        self.assertGreater(len(before), 1, 'the fixture has too few pages')
        grid = self.dialog._image_area._grid
        grid.select_only(0)
        self.dialog._image_area._remove_pages()
        self.assertEqual(self._pages(), before[1:])

        self._press('<Control>z')
        self.assertEqual(self._pages(), before)

    def test_control_y_makes_an_undone_removal_again(self):
        before = self._first_page_removed()
        self._press('<Control>z')

        self._press('<Control>y')
        self.assertEqual(self._pages(), before[1:])

    def test_control_shift_z_redoes_as_control_y_does(self):
        before = self._first_page_removed()
        self._press('<Control>z')

        self._press('<Control><Shift>z')
        self.assertEqual(self._pages(), before[1:])

    def _popup_actions(self, model):
        """Every action the popup <model> addresses, in order."""
        actions = []
        for index in range(model.get_n_items()):
            action = model.get_item_attribute_value(index, 'action', None)
            if action is not None:
                actions.append(action.get_string())
            section = model.get_item_link(index, 'section')
            if section is not None:
                actions.extend(self._popup_actions(section))
        return actions

    def test_the_page_menu_names_what_the_keyboard_could_already_do(self):
        """Selecting every page, undoing and redoing were reachable only
        by Ctrl+A, Ctrl+Z and Ctrl+Y, and the editor has no menu bar to
        name them on: nothing said they were there at all."""
        self.assertEqual(
            self._popup_actions(
                self.dialog._image_area._popup_menu.get_menu_model()),
            ['imagearea.rename', 'imagearea.save', 'imagearea.copy',
             'imagearea.paste', 'imagearea.remove',
             'imagearea.select-all', 'imagearea.undo', 'imagearea.redo'])

    def test_the_comment_menu_names_undo_and_redo_too(self):
        self.assertEqual(
            self._popup_actions(
                self.dialog._comment_area._popup_menu.get_menu_model()),
            ['commentarea.rename', 'commentarea.remove',
             'commentarea.undo', 'commentarea.redo'])

    def test_the_keyboard_opens_the_page_menu(self):
        """The editor has no menu bar, and its popup was reachable with
        the pointer alone.  A GTK4 widget has no popup-menu signal, so
        the two keys that asked for one through it are heard by the
        area itself, as the library's areas hear them."""
        area = self.dialog._image_area
        hold_open(area._popup_menu)
        for keyval, state in ((Gdk.KEY_Menu, Gdk.ModifierType(0)),
                              (Gdk.KEY_F10, Gdk.ModifierType.SHIFT_MASK)):
            self.assertFalse(area._popup_menu.get_visible())
            self.assertEqual(Gdk.EVENT_STOP,
                             area._key_press(None, keyval, 0, state))
            pump()
            self.assertTrue(area._popup_menu.get_visible(),
                            'the menu did not open for %s'
                            % Gdk.keyval_name(keyval))
            area._popup_menu.popdown()
            pump()

    def test_the_keyboard_opens_the_comment_menu(self):
        area = self.dialog._comment_area
        hold_open(area._popup_menu)
        self.assertEqual(Gdk.EVENT_STOP,
                         area._key_press(None, Gdk.KEY_F10, 0,
                                         Gdk.ModifierType.SHIFT_MASK))
        pump()
        self.assertTrue(area._popup_menu.get_visible())
        area._popup_menu.popdown()
        pump()

    def test_f10_on_its_own_is_left_to_gtk_in_the_editor(self):
        area = self.dialog._image_area
        self.assertEqual(Gdk.EVENT_PROPAGATE,
                         area._key_press(None, Gdk.KEY_F10, 0,
                                         Gdk.ModifierType(0)))
        self.assertFalse(area._popup_menu.get_visible())

    def test_the_page_menu_offers_to_rename_a_page(self):
        self.assertIn(
            'imagearea.rename',
            self._popup_actions(
                self.dialog._image_area._popup_menu.get_menu_model()))

    def test_renaming_from_the_editor_names_the_page_the_window_holds(self):
        """The editor and the window are the same book: a name given
        here is the name the page is written under either way."""
        self._load()
        grid = self.dialog._image_area._grid
        self.assertTrue(grid.model.get_n_items() > 1,
                        'the fixture has too few pages')
        grid.select_only(0)

        # The offer to write the archive again is another dialog, and
        # what it asks about is not this test's business.
        with unittest.mock.patch.object(self.window.file_actions,
                                        'offer_to_save'):
            self.dialog._image_area._rename_page()
            pump()

        dialogs = [window for window in Gtk.Window.list_toplevels()
                   if isinstance(window, message_dialog.MessageDialog)]
        self.assertEqual(len(dialogs), 1, 'nothing asked for a name')
        entries = [child for child in children(dialogs[0].get_content_area())
                   if isinstance(child, Gtk.Entry)]
        self.assertEqual(len(entries), 1)
        entries[0].set_text('Cover.png')
        with unittest.mock.patch.object(self.window.file_actions,
                                        'offer_to_save'):
            dialogs[0].emit('response', Response.OK)
            pump()

        self.assertEqual(self.window.file_actions.page_name(1), 'Cover.png')
        self.assertEqual(grid.get_item(0).tooltip, 'Cover.png',
                         'the thumbnail still shows the old name')

    def test_a_page_is_saved_from_the_page_menu(self):
        """The editor's menu had no Save page as, which the main
        window's has: its chooser stands over the editor, and the page
        selected is what is copied."""
        self._load()
        grid = self.dialog._image_area._grid
        grid.select_only(1)
        page = grid.get_item(1).uid
        target = os.path.join(self.tmp_dir, 'saved.png')
        asked = []

        def answer(chooser, on_paths):
            asked.append(chooser.get_transient_for())
            on_paths([target])

        with unittest.mock.patch.object(
                file_chooser_simple_dialog.SimpleFileChooserDialog,
                'run_async', answer):
            self.dialog._image_area._save_page()
            pump()
        self.assertEqual([self.dialog], asked)
        with open(page, 'rb') as original, open(target, 'rb') as saved:
            self.assertEqual(original.read(), saved.read())

    def test_pages_dropped_from_another_program_go_in_where_dropped(self):
        """A page dragged from another MComix's editor is a file that
        one deletes when its book closes: what is added is a copy, and
        one undo takes the whole drop back."""
        self._load()
        before = self._pages()
        other = os.path.join(self.tmp_dir, 'other')
        os.makedirs(os.path.join(other, 'a'))
        sources = [os.path.join(other, os.path.basename(before[0])),
                   os.path.join(other, 'a', os.path.basename(before[0]))]
        for source in sources:
            shutil.copyfile(before[0], source)
        junk = os.path.join(other, 'notes.bin')
        with open(junk, 'wb') as handle:
            handle.write(b'not a picture')

        self.assertTrue(self.dialog._image_area._files_dropped(
            sources + [junk], 1))
        pages = self._pages()
        self.assertEqual(len(before) + 2, len(pages))
        self.assertEqual(before[:1] + before[1:], pages[:1] + pages[3:])
        copies = pages[1:3]
        self.assertEqual(2, len(set(copies)), 'one copy over the other')
        for copy in copies:
            self.assertFalse(copy.startswith(other))
        shutil.rmtree(other)
        for copy in copies:
            with open(copy, 'rb') as page, open(before[0], 'rb') as original:
                self.assertEqual(original.read(), page.read())

        self.assertTrue(self.dialog.undo())
        self.assertEqual(before, self._pages())

    def test_a_drop_of_nothing_to_import_changes_nothing(self):
        self._load()
        before = self._pages()
        junk = os.path.join(self.tmp_dir, 'notes.bin')
        with open(junk, 'wb') as handle:
            handle.write(b'not a picture')
        self.assertFalse(self.dialog._image_area._files_dropped([junk], 0))
        self.assertEqual(before, self._pages())
        self.assertFalse(self.dialog.undo(), 'an empty change to undo')

    def test_the_copies_dropped_in_go_when_the_book_closes(self):
        source = os.path.join(self.tmp_dir, 'x.png')
        shutil.copyfile(get_testfile_path('images', 'blue.png'), source)
        copy = self.window.filehandler.keep_copy(source)
        self.assertTrue(os.path.isfile(copy))
        self.window.filehandler.close_file()
        self.assertTrue(wait_for(lambda: not os.path.exists(copy)),
                        'the copy outlived its book')

    def test_a_drag_offers_the_pages_selected_or_the_one_dragged(self):
        self._load()
        pages = self._pages()
        self.assertGreater(len(pages), 2, 'the fixture has too few pages')
        handler = self.window.filehandler
        self.assertTrue(wait_for(
            lambda: all(handler.file_is_available(page) for page in pages)))
        area = self.dialog._image_area
        area._grid.select_positions([0, 2])
        offered = area._files_to_drag(2)
        self.assertEqual([os.path.basename(pages[0]),
                          os.path.basename(pages[2])],
                         [os.path.basename(path) for path in offered])
        # Not the pages' own files, which a program moving them would
        # take from the book; their pictures all the same.
        for page, path in zip((pages[0], pages[2]), offered):
            self.assertNotEqual(page, path)
            with open(page, 'rb') as one, open(path, 'rb') as other:
                self.assertEqual(one.read(), other.read())
        self.assertEqual([os.path.basename(pages[1])],
                         [os.path.basename(path)
                          for path in area._files_to_drag(1)])
        # Not unpacked yet, a page has no file to copy.
        with unittest.mock.patch.object(handler, 'file_is_available',
                                        return_value=False):
            self.assertEqual([], area._files_to_drag(1))

    def _dragged_out(self, positions, moved, reordered):
        """Drag the pages at <positions> out, and end the drag as
        <moved> and <reordered> say; the files offered."""
        handler = self.window.filehandler
        pages = self._pages()
        self.assertTrue(wait_for(
            lambda: all(handler.file_is_available(page) for page in pages)))
        area = self.dialog._image_area
        area._grid.select_positions(positions)
        offered = area._files_to_drag(positions[0])
        self.assertEqual(len(positions), len(offered))
        area._files_drag_ended(moved, reordered)
        return offered

    def test_pages_moved_away_leave_the_book_with_an_undo(self):
        self._load()
        before = self._pages()
        self.assertGreater(len(before), 2, 'the fixture has too few pages')
        self._dragged_out([0, 2], True, False)
        self.assertEqual([before[1]] + before[3:], self._pages())
        for page in before:
            self.assertTrue(os.path.isfile(page),
                            'a page\'s own file went with the move')
        self.assertTrue(self.dialog.undo())
        self.assertEqual(before, self._pages())

    def test_a_drag_copied_from_leaves_its_copies_and_pages(self):
        """A file manager may copy a file after the drop has ended."""
        self._load()
        before = self._pages()
        offered = self._dragged_out([1], False, False)
        self.assertEqual(before, self._pages())
        for path in offered:
            self.assertTrue(os.path.isfile(path))
        self.assertFalse(self.dialog.undo(), 'a change to undo')

    def test_a_reordering_drops_the_copies_it_made(self):
        self._load()
        offered = self._dragged_out([0, 1], False, True)
        for path in offered:
            self.assertFalse(os.path.exists(path))

    def _clipboard(self, value=None, gtype=None):
        """A clipboard of the test's own holding <value> as a <gtype>,
        in place of the display's: every xdist worker shares one X
        clipboard."""
        test = self

        class Clipboard:
            content = None

            def set_content(self, provider):
                self.content = provider

            def get_formats(self):
                return Gdk.ContentFormats.new_for_gtype(
                    gtype or GObject.TYPE_NONE)

            def read_value_async(self, read, priority, cancellable,
                                 callback, *data):
                test.assertEqual(Gdk.FileList, read)
                callback(self, None, *data)

            def read_texture_async(self, cancellable, callback, *data):
                callback(self, None, *data)

            def read_value_finish(self, result):
                return value

            read_texture_finish = read_value_finish

        clipboard = Clipboard()
        return clipboard, unittest.mock.patch.object(
            widgets, 'display', return_value=unittest.mock.Mock(
                get_clipboard=lambda: clipboard))

    def test_pages_copied_go_on_the_clipboard_as_files(self):
        self._load()
        pages = self._pages()
        handler = self.window.filehandler
        self.assertTrue(wait_for(
            lambda: all(handler.file_is_available(page) for page in pages)))
        area = self.dialog._image_area
        area._grid.select_positions([0, 2])
        clipboard, patched = self._clipboard()
        listed = []
        made = Gdk.FileList.new_from_list

        def new_from_list(files):
            listed.append([copy.get_path() for copy in files])
            return made(files)

        # PyGObject cannot read a value back out of a provider.
        with patched, unittest.mock.patch.object(
                Gdk.FileList, 'new_from_list', new_from_list):
            self.assertEqual(Gdk.EVENT_STOP, area._key_press(
                None, Gdk.KEY_c, 0, Gdk.ModifierType.CONTROL_MASK))
        self.assertTrue(clipboard.content.ref_formats().contain_gtype(
            Gdk.FileList))
        copied, = listed
        self.assertEqual([os.path.basename(pages[0]),
                          os.path.basename(pages[2])],
                         [os.path.basename(path) for path in copied])
        self.assertNotIn(pages[0], copied, 'the page\'s own file')
        self.assertEqual(pages, self._pages())

    def test_files_pasted_go_in_after_the_page_selected(self):
        self._load()
        before = self._pages()
        source = os.path.join(self.tmp_dir, 'x.png')
        shutil.copyfile(get_testfile_path('images', 'blue.png'), source)
        files = Gdk.FileList.new_from_list([Gio.File.new_for_path(source)])
        area = self.dialog._image_area
        area._grid.select_only(0)
        clipboard, patched = self._clipboard(files, Gdk.FileList)
        with patched:
            self.assertEqual(Gdk.EVENT_STOP, area._key_press(
                None, Gdk.KEY_v, 0, Gdk.ModifierType.CONTROL_MASK))
        pages = self._pages()
        self.assertEqual(len(before) + 1, len(pages))
        self.assertEqual(before[:1] + before[1:], pages[:1] + pages[2:])
        self.assertEqual('x.png', os.path.basename(pages[1]))
        self.assertNotEqual(source, pages[1], 'not a copy of its own')
        self.assertTrue(self.dialog.undo())
        self.assertEqual(before, self._pages())

    def test_a_picture_pasted_goes_in_at_the_end_as_a_png(self):
        """Such as a page Copy page put on the clipboard."""
        self._load()
        before = self._pages()
        texture = Gdk.Texture.new_from_filename(
            get_testfile_path('images', 'blue.png'))
        area = self.dialog._image_area
        area._grid.selection.unselect_all()
        clipboard, patched = self._clipboard(texture, Gdk.Texture)
        with patched:
            area._paste()
        pages = self._pages()
        self.assertEqual(before, pages[:-1])
        with open(pages[-1], 'rb') as pasted:
            self.assertEqual(b'\x89PNG', pasted.read(4))
        self.assertEqual(texture.get_width(),
                         Gdk.Texture.new_from_filename(pages[-1]).get_width())

    def test_nothing_to_paste_changes_nothing(self):
        self._load()
        before = self._pages()
        clipboard, patched = self._clipboard('text', str)
        with patched:
            self.dialog._image_area._paste()
        self.assertEqual(before, self._pages())
        self.assertFalse(self.dialog.undo(), 'a change to undo')

    def test_a_copy_kept_to_offer_is_a_link_where_the_disk_allows(self):
        source = os.path.join(self.tmp_dir, 'x.png')
        shutil.copyfile(get_testfile_path('images', 'blue.png'), source)
        handler = self.window.filehandler
        copy = handler.keep_copy(source, link=True)
        with open(source, 'rb') as one, open(copy, 'rb') as other:
            self.assertEqual(one.read(), other.read())
        if os.stat(source).st_dev == os.stat(os.path.dirname(copy)).st_dev:
            self.assertTrue(os.path.samefile(source, copy))
        with unittest.mock.patch('os.link', side_effect=OSError):
            copy = handler.keep_copy(source, link=True)
        self.assertFalse(os.path.samefile(source, copy))
        handler.forget_copies([copy, source])
        self.assertFalse(os.path.exists(copy))
        self.assertTrue(os.path.isfile(source), 'not a copy of its own')

    def test_f2_asks_for_a_name_for_the_page_selected(self):
        """The key a file manager renames with, on the list that shows
        the pages: the menu's rename was the only way to reach it."""
        self._load()
        area = self.dialog._image_area
        area._grid.select_only(0)
        with unittest.mock.patch.object(area, '_rename_page') as asked:
            self.assertEqual(
                area._key_press(None, Gdk.KEY_F2, 0, Gdk.ModifierType(0)),
                Gdk.EVENT_STOP)
        asked.assert_called_once_with()

    def test_a_right_click_on_a_page_picks_it_and_opens_the_menu(self):
        self._load()
        area = self.dialog._image_area
        area._grid.select_only(0)
        hold_open(area._popup_menu)
        with unittest.mock.patch.object(area._grid, 'position_at',
                                        return_value=1):
            area._button_press(None, 1, 10.0, 10.0)
        pump()
        try:
            self.assertEqual([1], area._grid.get_selected_positions())
            self.assertTrue(area._popup_menu.get_visible())
        finally:
            area._popup_menu.popdown()
            pump()

    def test_a_right_click_on_a_page_gives_it_the_keyboard_focus(self):
        """The arrow keys go on from the page with the focus, which a
        right click left on the page clicked before."""
        self._right_click_on_the_second_page()

    def test_so_it_does_in_a_window_not_active(self):
        """GTK moves the focus by itself only in the active window."""
        self._right_click_on_the_second_page(take_activation=True)

    def _right_click_on_the_second_page(self, take_activation=False):
        self.dialog._load_original_files()
        self.dialog.present()
        pump()
        area = self.dialog._image_area
        area._grid.grab_focus()
        area._grid.select_only(0)
        for _each in range(10):
            pump()
        if take_activation:
            self.assertTrue(take_activation_from(self, self.dialog))
        with unittest.mock.patch.object(area._grid, 'position_at',
                                        return_value=1), \
                unittest.mock.patch.object(widgets, 'popup_at'):
            area._button_press(None, 1, 10.0, 10.0)
        for _each in range(10):
            pump()
        self.assertEqual(1, self._focused_page(area._grid))
        # GTK 4.22 reports a critical, gtk_root_get_focus on no root,
        # when a window is destroyed with the focus in a grid view's
        # cell; it does so without the right click too.
        self.dialog.set_focus(None)

    def _focused_page(self, grid):
        """The position of the page whose cell holds the focus."""
        cell = self.dialog.get_focus()
        while cell is not None and cell.get_parent() is not grid:
            cell = cell.get_parent()
        if cell is None:
            return None
        for widget in (cell, *descendants(cell)):
            if isinstance(widget, thumbnail_list._ThumbnailCell):
                return widget.position
        return None

    def test_a_right_click_on_a_page_already_picked_keeps_the_others(self):
        self._load()
        area = self.dialog._image_area
        area._grid.select_all()
        hold_open(area._popup_menu)
        with unittest.mock.patch.object(area._grid, 'position_at',
                                        return_value=1):
            area._button_press(None, 1, 10.0, 10.0)
        pump()
        try:
            self.assertEqual(list(range(area._grid.model.get_n_items())),
                             area._grid.get_selected_positions())
        finally:
            area._popup_menu.popdown()
            pump()

    def test_a_right_click_between_pages_does_nothing(self):
        self._load()
        area = self.dialog._image_area
        area._grid.select_only(0)
        with unittest.mock.patch.object(area._grid, 'position_at',
                                        return_value=-1):
            area._button_press(None, 1, 10.0, 10.0)
        pump()
        self.assertEqual([0], area._grid.get_selected_positions())
        self.assertFalse(area._popup_menu.get_visible())

    def _assert_the_key_removes_the_first_page(self, key):
        """<key> on the page list, the first page selected, is handled
        and takes that page out."""
        self._load()
        before = self._pages()
        area = self.dialog._image_area
        area._grid.select_only(0)
        self.assertEqual(Gdk.EVENT_STOP, area._key_press(
            None, key, 0, Gdk.ModifierType(0)))
        self.assertEqual(before[1:], self._pages())

    def test_the_delete_key_takes_the_selected_pages_out(self):
        self._assert_the_key_removes_the_first_page(Gdk.KEY_Delete)

    def test_the_keypad_delete_removes_the_page_too(self):
        self._assert_the_key_removes_the_first_page(Gdk.KEY_KP_Delete)

    def test_with_nothing_or_two_selected_there_is_nothing_to_act_on(self):
        """Removing needs a page picked out, and renaming exactly one."""
        self._load()
        before = self._pages()
        area = self.dialog._image_area
        # A removal of nothing is no change: the redo of what was undone
        # before it is still there to be had.
        area._grid.select_only(0)
        area._remove_pages()
        area._undo()
        area._grid.unselect_all()
        area._remove_pages()
        self.assertEqual(before, self._pages())
        area._redo()
        self.assertEqual(before[1:], self._pages())
        area._undo()
        area._grid.select_all()
        with unittest.mock.patch.object(
                self.window.file_actions, 'rename_page_dialog') as asked:
            area._rename_page()
        asked.assert_not_called()

    def test_the_page_menu_selects_every_page(self):
        self._load()
        grid = self.dialog._image_area._grid
        self.assertGreater(grid.model.get_n_items(), 1,
                           'the fixture has too few pages')
        grid.unselect_all()

        self.dialog._image_area._select_all()
        pump()

        self.assertEqual(grid.get_selected_positions(),
                         list(range(grid.model.get_n_items())))

    def test_the_page_menu_takes_a_removal_back(self):
        before = self._first_page_removed()
        self.assertEqual(self._pages(), before[1:])

        self.dialog._image_area._undo()

        self.assertEqual(self._pages(), before)

    def test_the_page_menu_makes_an_undone_removal_again(self):
        before = self._first_page_removed()
        self.dialog._image_area._undo()

        self.dialog._image_area._redo()

        self.assertEqual(self._pages(), before[1:])

    def test_undoing_what_was_never_changed_is_not_an_error(self):
        self._load()
        before = self._pages()
        self.assertFalse(self.dialog.undo())
        self.assertFalse(self.dialog.redo())
        self.assertEqual(self._pages(), before)

    def test_a_change_after_an_undo_leaves_nothing_to_redo(self):
        """The undone change is not one the editor can arrive at any
        more: the listing went somewhere else instead."""
        self._load()
        area = self.dialog._image_area
        area._grid.select_only(0)
        area._remove_pages()
        self.dialog.undo()

        area._grid.select_only(1)
        area._remove_pages()
        self.assertFalse(self.dialog.redo())

    def test_a_closed_editor_lets_go_of_its_thumbnails(self):
        """A closed editor is never collected - GTK 4 no longer disposes
        the widgets of a destroyed window, and the handlers they hold
        keep the dialog alive - so it has to drop its pages' entries,
        each with a thumbnail, and the undo snapshots that hold them."""
        self._load()
        grid = self.dialog._image_area._grid
        self.assertGreater(grid.store.get_n_items(), 0)
        grid.select_only(0)
        self.dialog._image_area._remove_pages()
        self.dialog.undo()
        self.assertTrue(self.dialog._redone)
        self.dialog.destroy()
        self.assertEqual(grid.store.get_n_items(), 0)
        self.assertEqual((self.dialog._undone, self.dialog._redone), ([], []))

    def test_an_undone_page_keeps_the_thumbnail_that_was_made_for_it(self):
        """A snapshot is the entries themselves, not their paths."""
        self._load()
        grid = self.dialog._image_area._grid
        first = grid.get_item(0)
        grid.select_only(0)
        self.dialog._image_area._remove_pages()
        self.dialog.undo()
        self.assertIs(grid.get_item(0), first)

    def test_a_reordering_drag_can_be_undone(self):
        self._load()
        before = self._pages()
        self.assertGreater(len(before), 2, 'the fixture has too few pages')
        self.assertTrue(self.dialog._image_area._grid.move_item(0, 2))
        self.assertNotEqual(self._pages(), before)

        self.dialog.undo()
        self.assertEqual(self._pages(), before)

    def test_an_import_is_one_change_however_many_files_it_added(self):
        self._load()
        pages = self._pages()
        added = []
        for name in ('imported-1.png', 'imported-2.png'):
            path = os.path.join(self.tmp_dir, name)
            with open(get_testfile_path('images', '03-PNG-RGB.png'), 'rb') \
                    as source, open(path, 'wb') as copy:
                copy.write(source.read())
            added.append(path)
        self.dialog._import_files(added)
        self.assertEqual(self._pages(), pages + added)

        self.assertTrue(self.dialog.undo())
        self.assertEqual(self._pages(), pages)

    def test_importing_nothing_is_not_a_change_to_undo(self):
        self._load()
        self.dialog._import_files([os.path.join(self.tmp_dir, 'not there')])
        self.assertFalse(self.dialog.undo())

    def test_removing_a_comment_file_can_be_undone(self):
        area = self.dialog._comment_area
        before = area.get_file_listing()
        self.assertTrue(before, 'the fixture archive has no comment file')

        area._list.select_only(0)
        area._remove_file()
        self.assertEqual(area.get_file_listing(), before[1:])

        self._press('<Control>z')
        self.assertEqual(area.get_file_listing(), before)

    # -- The pages picked out in the window --------------------------------

    def test_the_editor_opens_with_the_windows_pages_picked_out(self):
        """The pages the reader picked out are the ones the editor was
        opened to do something about."""
        self.window.select_page(2)
        self._load()
        listing = self.dialog._image_area.get_file_listing()
        self.assertEqual(self.dialog._image_area.selected_paths(),
                         [listing[1]])

    def test_closing_the_editor_picks_its_pages_out_in_the_window(self):
        self._three_pages_or_more()
        self.dialog._image_area._grid.select_positions([0, 2])
        self.dialog.destroy()
        pump()
        self.assertEqual(self.window.selected_pages, {1, 3})

    def test_applying_keeps_the_editors_pages_picked_out(self):
        """The listing is a new one, so the numbers are new too: what
        was picked out is carried over by its file rather than by where
        it stood."""
        listing = self._three_pages_or_more()
        self.dialog._image_area._grid.select_positions([2])
        self._apply(list(reversed(listing)))
        self.assertEqual(self.window.selected_page_paths(), [listing[2]])

    # -- Which format a save writes ---------------------------------------

    def test_a_save_is_a_cbz_unless_the_reader_asks_otherwise(self):
        self.assertEqual(self.dialog._save_format(),
                         (constants.ZIP, '.cbz'))

    def test_a_save_can_keep_the_format_the_book_was_opened_in(self):
        """A ZIP saved back as a ZIP keeps the extension it had, rather
        than being renamed to the one MComix would have given it."""
        prefs['save archive format'] = constants.SAVE_KEEP_FORMAT
        self.assertEqual(self.dialog._save_format(),
                         (constants.ZIP, '.zip'))
        chooser = self._save_as_chooser()
        self.assertEqual(chooser.save_name, '01-ZIP-Normal.zip')
        self.assertIsNone(chooser._note,
                          'the format is the one that was opened, so '
                          'there is nothing to say about it')

    def test_a_format_that_cannot_be_written_is_still_saved_as_a_cbz(self):
        """Nothing makes an LHA out of a book."""
        prefs['save archive format'] = constants.SAVE_KEEP_FORMAT
        with unittest.mock.patch.object(self.dialog.file_handler,
                                        'archive_type', constants.LHA):
            self.assertEqual(self.dialog._save_format(),
                             (constants.ZIP, '.cbz'))

    def test_saving_every_archive_as_a_zip_comes_first(self):
        """A tar, which MComix writes, is still saved as a ZIP, under
        the name it takes as one."""
        prefs['save archive format'] = constants.SAVE_ALL_AS_ZIP
        for name, offered in (('Book.cbt', 'Book.cbz'),
                              ('Book.tar.gz', 'Book.zip')):
            with self.subTest(name), \
                    unittest.mock.patch.object(
                        self.dialog.file_handler, 'archive_type',
                        constants.TAR), \
                    unittest.mock.patch.object(
                        self.dialog.file_handler, 'get_path_to_base',
                        lambda name=name: os.path.join(self.tmp_dir, name)):
                self.assertEqual(self.dialog._save_format(),
                                 (constants.ZIP, offered[-4:]))
                chooser = self._save_as_chooser()
                self.assertEqual(chooser.save_name, offered)
                self.assertEqual(chooser._note.get_text(),
                                 'Archives are stored as ZIP files.')
                chooser.destroy()
                pump()

    def test_saving_every_archive_as_a_zip_offers_a_zip_its_own_name(self):
        """A ZIP is one already: Save as offered "Book.cbz" for
        "Book.zip", which wrote a copy of the book beside it."""
        prefs['save archive format'] = constants.SAVE_ALL_AS_ZIP
        self.assertEqual(self.dialog._save_format(),
                         (constants.ZIP, '.zip'))
        chooser = self._save_as_chooser()
        self.assertEqual(chooser.save_name, '01-ZIP-Normal.zip')
        self.assertIsNone(chooser._note,
                          'the book is a ZIP and stays one, so there is '
                          'nothing to say about it')

    def _tar_book(self):
        """Open a tar of the test book's pages, and the editor on it."""
        book = os.path.join(self.tmp_dir, 'Book.cbt')
        with tarfile.open(book, 'w') as tar:
            for number, name in enumerate(('02-JPG-RGB.jpg',
                                           '03-PNG-RGB.png'), 1):
                tar.add(get_testfile_path('images', name),
                        arcname='%02d.%s' % (number, name[-3:]))
        self.dialog.destroy()
        edit_dialog.close_dialog()
        self.window.filehandler.open_file(book)
        self.wait_for_pages()
        self.dialog = edit_dialog._EditArchiveDialog(self.window)
        pump()
        return book

    def test_saving_every_archive_as_a_zip_replaces_the_book(self):
        """A tar saved as the ZIP Save as offers, "Book.cbz" for
        "Book.cbt", was written beside it, leaving the book twice;
        "Always a ZIP, replacing other formats" replaces it, as saving
        from the window does."""
        prefs['save archive format'] = constants.SAVE_ALL_AS_ZIP
        book = self._tar_book()
        target = os.path.join(self.tmp_dir, self._save_as_chooser().save_name)
        self.assertEqual(target, os.path.join(self.tmp_dir, 'Book.cbz'))
        self.dialog._pack_archive(target)
        pump()
        self.assertFalse(os.path.exists(book), 'the tar is still there')
        with zipfile.ZipFile(target) as saved:
            self.assertEqual(2, len([name for name in saved.namelist()
                                     if name.endswith(('.jpg', '.png'))]),
                             saved.namelist())
        self.assertEqual(target, self.window.filehandler.get_path_to_base())

    def test_a_zip_saved_under_another_name_is_a_copy(self):
        """Any name but the one the book takes as a ZIP is a new file,
        as Save as always writes, and so is one of another format."""
        for chosen, name in ((constants.SAVE_ALL_AS_ZIP, 'Other.cbz'),
                             (constants.SAVE_ZIP_ONLY, 'Book.cbz')):
            with self.subTest(name):
                prefs['save archive format'] = chosen
                book = self._tar_book()
                target = os.path.join(self.tmp_dir, name)
                self.dialog._pack_archive(target)
                pump()
                self.assertTrue(os.path.exists(book))
                self.assertTrue(os.path.exists(target))
                os.unlink(target)

    def test_a_zip_that_does_not_read_back_leaves_the_book(self):
        prefs['save archive format'] = constants.SAVE_ALL_AS_ZIP
        book = self._tar_book()
        target = os.path.join(self.tmp_dir, 'Book.cbz')
        standing = len(prompts_over(self.window))
        with unittest.mock.patch.object(
                archive_packer, 'check_zip',
                side_effect=OSError(errno.EIO, 'bad CRC')):
            self.dialog._pack_archive(target)
            pump()
        try:
            self.assertEqual(len(prompts_over(self.window)), standing + 1,
                             'the failure was not reported')
            self.assertTrue(os.path.exists(book))
            self.assertFalse(os.path.exists(target))
        finally:
            for dialog in prompts_over(self.window):
                dialog.destroy()
            pump()

    def test_a_format_is_only_offered_where_its_program_is_installed(self):
        """A 7z needs 7-Zip and a RAR needs rar, neither of which
        MComix installs; unrar, which is what a RAR is read with, only
        ever reads."""
        prefs['save archive format'] = constants.SAVE_KEEP_FORMAT
        for archive_type, finder, found in (
                (constants.SEVENZIP, 'szip_executable', '/usr/bin/7z'),
                (constants.RAR, 'rar_executable', '/usr/bin/rar')):
            with unittest.mock.patch.object(self.dialog.file_handler,
                                            'archive_type', archive_type):
                with unittest.mock.patch.object(archive_packer, finder,
                                                lambda: None):
                    self.assertEqual(self.dialog._save_format(),
                                     (constants.ZIP, '.cbz'))
                with unittest.mock.patch.object(archive_packer, finder,
                                                lambda found=found: found):
                    self.assertEqual(self.dialog._save_format(),
                                     (archive_type, '.zip'))

    def test_a_page_thumbnail_is_turned_as_the_page_is_shown(self):
        """The editor's thumbnails stood a page with an Exif rotation
        the way the file stores it, not the way MComix shows it."""
        path = get_testfile_path('images', 'landscape-exif-270-rotation.jpg')
        pixbuf = self.dialog._image_area._generate_thumbnail(path)
        self.assertGreater(pixbuf.get_width(), pixbuf.get_height())

    def test_the_question_before_overwriting_takes_clicks(self):
        """The editor is modal, and its Save as chooser sits under its
        grab.  The question asked before a file is replaced was put to
        the main window, not modal: it was drawn, but a click on OK went
        nowhere and the archive was never written.  It has to belong to
        the chooser and be modal itself to be answerable."""
        self.assertTrue(self.dialog.get_modal())
        target = os.path.join(self.tmp_dir, 'taken.cbz')
        with open(target, 'wb') as handle:
            handle.write(b'already here')
        packed = []
        with unittest.mock.patch.object(self.dialog, '_pack_archive',
                                        packed.append):
            chooser = self._save_as_chooser()
            # A Save chooser's file is its folder and the name typed in,
            # and the folder changes once GTK has listed it.  On GitHub's
            # runner (b227b832) the five seconds this waited for that ran
            # out unnoticed: OK found nothing chosen and asked nothing.
            # The folder and the name are set apart, as a reader sets
            # them, and the wait is checked.
            widgets.set_chooser_folder(chooser.filechooser, self.tmp_dir)
            chooser.filechooser.set_current_name('taken.cbz')
            self.assertTrue(wait_for(
                lambda: widgets.chooser_paths(chooser.filechooser)
                == [target], seconds=20), 'the chooser never chose it')
            chooser.response(Response.OK)
            pump()
            questions = visible_prompts()
            self.assertEqual(len(questions), 1, 'nothing asked')
            question = questions[0]
            self.assertIs(question.get_transient_for(), chooser)
            self.assertTrue(question.get_modal())
            self.assertEqual(packed, [], 'written before the answer')

            question.emit('response', Response.OK)
            pump()
        self.assertEqual(packed, [target])

    def test_save_as_opens_a_chooser_saying_what_it_writes(self):
        chooser = self._save_as_chooser()
        self.assertIsNotNone(chooser)
        self.assertEqual(chooser._note.get_text(),
                         'Archives are stored as ZIP files.')

    def test_save_as_offers_the_archive_under_a_name_of_its_own(self):
        chooser = self._save_as_chooser()
        self.assertEqual(chooser.save_name, '01-ZIP-Normal.cbz')

    def test_import_opens_a_chooser_without_a_note(self):
        self.dialog._response(self.dialog, constants.RESPONSE_IMPORT)
        pump()
        chooser = simple_file_chooser()
        self.assertIsNotNone(chooser)
        self.assertIsNone(chooser._note)


class SavedArchiveContentsTest(MainWindowLaterTest):

    """What a saved archive holds besides its pages.

    An archive carries more than the pictures MComix draws and the
    comments it reads: a ComicInfo.xml, an OPF, a JSON sidecar.  The
    editor writes a new archive out of what it was given, so anything
    the file handler does not hand over is dropped the moment a book is
    saved.
    """

    def setUp(self):
        super().setUp()
        self.source = os.path.join(self.tmp_dir, 'Book.cbz')
        page = get_testfile_path('images', '03-PNG-RGB.png')
        with zipfile.ZipFile(self.source, 'w', zipfile.ZIP_DEFLATED) as book:
            for number in (1, 2, 3):
                book.write(page, 'pages/%02d.png' % number)
            book.writestr('ComicInfo.xml',
                          '<ComicInfo><Series>S</Series></ComicInfo>')
            book.writestr('metadata.json', '{"series": "S"}')
            book.writestr('info.txt', 'read me')
            book.writestr('extra/notes.md', 'notes')
            book.writestr('__MACOSX/._notes.md', 'junk')
            # Beside the page, as bsdtar and zip on macOS leave them.
            book.writestr('pages/._01.png', 'junk')
            book.writestr('._info.txt', 'junk')
        self.open_main_window(open_path=self.source)
        self.wait_for_pages()
        self.dialog = edit_dialog._EditArchiveDialog(self.window)
        pump()

    def test_a_save_ends_with_a_picture_imported_from_another_drive(self):
        """On Windows os.path.relpath() raises ValueError for two paths
        on different drives.  A picture imported from D: into a book
        unpacked on C: was asked for its name within the archive after
        the archive had been written, and the error left the editor on
        screen, insensitive, for good."""
        imported = os.path.join(self.tmp_dir, 'elsewhere', 'imported.png')
        os.makedirs(os.path.dirname(imported))
        shutil.copy(get_testfile_path('images', '03-PNG-RGB.png'), imported)
        if not self.dialog._image_area.get_file_listing():
            self.dialog._load_original_files()
            pump()
        self.dialog._import_files([imported])
        pump()
        real = os.path.relpath

        def relpath(path, start=os.curdir):
            if os.path.abspath(path) == imported:
                raise ValueError("path is on mount 'D:', start on mount 'C:'")
            return real(path, start)

        with unittest.mock.patch('os.path.relpath', side_effect=relpath), \
                unittest.mock.patch.object(edit_dialog,
                                           'close_dialog') as closed:
            self.dialog._pack_archive(self.source)
            pump()
        closed.assert_called_once_with()
        with zipfile.ZipFile(self.source) as saved:
            self.assertEqual(
                len([name for name in saved.namelist()
                     if name.endswith('.png')]), 4)

    def tearDown(self):
        self.dialog.destroy()
        edit_dialog.close_dialog()
        super().tearDown()

    def _saved(self):
        """Save the book under a new name, and say what is in it."""
        target = os.path.join(self.tmp_dir, 'Saved.cbz')
        self.dialog._pack_archive(target)
        pump()
        with zipfile.ZipFile(target) as saved:
            return sorted(saved.namelist())

    def _skipped_names(self):
        """The names of the pages of the open book marked to be passed
        over, as the store has them."""
        return sorted(name for name in (
            'pages/01.png', 'pages/02.png', 'pages/03.png',
            '1 - Book.png', '2 - Book.png', '3 - Book.png')
            if page_marks.marked(self.source, name, page_marks.SKIP))

    def test_saved_over_the_open_book_a_mark_stays_on_its_page(self):
        """The pages are numbered anew by any save, and the editor's
        followed nothing: the second page was skipped until the book
        was next opened, and not after."""
        page_marks.mark(self.source, 'pages/02.png', page_marks.SKIP, True)
        self.dialog._pack_archive(self.source)
        pump()
        self.assertEqual(['2 - Book.png'], self._skipped_names())
        self.assertEqual('2 - Book.png',
                         self.window.filehandler.page_member(2))
        self.assertTrue(self.window.imagehandler.is_skipped(2))

    def test_with_webp_pages_a_mark_follows_its_page_to_the_new_name(self):
        """Stored as a WebP, a page is called something else again: what
        is kept by its name has to find it under that one, from the
        editor and from the main window alike."""
        prefs['png pages as webp when saving'] = True
        page_marks.mark(self.source, 'pages/02.png', page_marks.SKIP, True)
        self.dialog._pack_archive(self.source)
        pump()
        with zipfile.ZipFile(self.source) as saved:
            self.assertEqual(['1 - Book.webp', '2 - Book.webp',
                              '3 - Book.webp'],
                             sorted(name for name in saved.namelist()
                                    if name.endswith('.webp')))
        self.assertTrue(page_marks.marked(self.source, '2 - Book.webp',
                                          page_marks.SKIP))
        self.assertEqual('2 - Book.webp',
                         self.window.filehandler.page_member(2))
        self.assertTrue(self.window.imagehandler.is_skipped(2))

        page_marks.mark(self.source, '3 - Book.webp', page_marks.SKIP, True)
        self.assertTrue(self.window.file_actions.save_archive())
        # The book's files are still the PNGs it was unpacked to: made
        # WebPs again, its pages keep their names.
        self.assertTrue(page_marks.marked(self.source, '3 - Book.webp',
                                          page_marks.SKIP))
        self.assertEqual('3 - Book.webp',
                         self.window.filehandler.page_member(3))

    def test_saved_under_another_name_the_open_book_keeps_its_own(self):
        page_marks.mark(self.source, 'pages/02.png', page_marks.SKIP, True)
        self._saved()
        self.assertEqual(['pages/02.png'], self._skipped_names())
        self.assertEqual('pages/02.png',
                         self.window.filehandler.page_member(2))
        self.assertFalse(page_marks.any_marked(
            os.path.join(self.tmp_dir, 'Saved.cbz'), page_marks.SKIP))

    def test_saved_over_another_book_the_library_is_told(self):
        """That book's cover and size are no longer what they were."""
        with unittest.mock.patch.object(backend.LibraryBackend(),
                                        'book_rewritten') as told:
            self._saved()
        told.assert_called_once_with(
            os.path.join(self.tmp_dir, 'Saved.cbz'))

    def test_saved_with_its_date_kept_the_open_book_is_not_taken_for_changed(
            self):
        prefs['keep dates when saving'] = True
        os.utime(self.source, (1_000_000_000, 1_100_000_000))
        self.window.filehandler._archive_stamp = \
            self.window.filehandler._stamp(self.source)
        self.dialog._pack_archive(self.source)
        pump()
        self.assertEqual(1_100_000_000, int(os.stat(self.source).st_mtime))
        self.assertFalse(self.window.filehandler.archive_changed_outside())
        # What was unpacked is under the old names, and is not kept.
        self.assertFalse(self.window.filehandler._pages_as_unpacked)

    def test_the_pages_are_there_under_the_names_the_editor_gives_them(self):
        self.assertEqual([name for name in self._saved()
                          if name.endswith('.png')],
                         ['1 - Saved.png', '2 - Saved.png', '3 - Saved.png'])

    def test_a_metadata_file_is_not_dropped(self):
        self.assertIn('metadata.json', self._saved())

    def test_a_carried_file_keeps_the_directory_it_was_in(self):
        self.assertIn('extra/notes.md', self._saved())

    def test_the_files_the_finder_leaves_behind_are_still_left_behind(self):
        """They are not part of the book, which is why they are left out
        of the pages as well."""
        self.assertEqual([name for name in self._saved()
                          if '__MACOSX' in name], [])

    def test_the_files_a_mac_leaves_beside_the_pages_are_no_pages(self):
        """An AppleDouble file of a zip made with zip or bsdtar on macOS
        sorted first, so page 1 was a picture that could not be read."""
        self.assertEqual(3, self.window.imagehandler.get_number_of_pages())
        self.assertEqual([name for name in self._saved()
                          if os.path.basename(name).startswith('._')], [])

    def test_a_comment_file_is_written_once_and_not_carried_as_well(self):
        self.assertEqual(self._saved().count('ComicInfo.xml'), 1)

    def test_a_comment_file_is_saved_under_the_name_it_was_given(self):
        """The name a comment is renamed to in the editor is the name
        the save writes it under, as a page's is."""
        area = self.dialog._comment_area
        rows = [row.name for row in area._list.each_row()]
        self.assertIn('info.txt', rows, 'the fixture holds no comment file')
        area._list.select_only(rows.index('info.txt'))
        with unittest.mock.patch.object(
                edit_dialog.edit_comment_area.rename_dialog, 'ask') as asked:
            area._rename_file()
        asked.call_args.kwargs['answered'](Response.OK, 'Notes.txt')

        saved = self._saved()
        self.assertIn('Notes.txt', saved)
        self.assertNotIn('info.txt', saved)


# vim: expandtab:sw=4:ts=4

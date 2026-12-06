"""The thumbnail sidebar, which makes its thumbnails as they come on screen.

It was a Gtk.TreeView of cell renderers, all deprecated in GTK 4.10, and
had to be asked which rows were visible - a question it answered with
None until it had been laid out, so a timer asked again up to forty
times. A Gtk.ListView binds a row when it comes on screen, and that is
now what says which thumbnails to make.
"""

import datetime
import os
import unittest.mock


from gi.repository import Gdk, GdkPixbuf, GLib, Gtk

from . import MComixTest, get_testfile_path, pump, wait_for

from mcomix import constants
from mcomix import thumbbar
from mcomix import bookmark_backend
from mcomix import theme
from mcomix import widgets
from mcomix.preferences import prefs


class ThumbnailSidebarTest(MComixTest):

    def setUp(self):
        super().setUp()
        prefs['show thumbnails'] = True
        self.open_main_window_on_a_book()
        self.sidebar = self.window.thumbnailsidebar

    def tearDown(self):
        # Only terminate_program() stops the worker threads, and a GTK4
        # toplevel that is never destroyed goes on taking part in the
        # display's layout.
        self.close_main_window(2000)
        super().tearDown()

    def _pages(self):
        return self.window.imagehandler.get_number_of_pages()

    def _items(self):
        store = self.sidebar._list.store
        return [store.get_item(index) for index in range(store.get_n_items())]

    def test_there_is_a_row_for_every_page(self):
        self.sidebar.load_thumbnails()
        self.assertEqual(len(self._items()), self._pages())

    def test_the_rows_are_numbered_from_one(self):
        self.sidebar.load_thumbnails()
        self.assertEqual([item.uid for item in self._items()],
                         list(range(1, self._pages() + 1)))

    def test_a_thumbnail_is_made_for_what_is_on_screen(self):
        # The point of the port: nothing asks which rows are visible.
        # Binding a row is the question and the answer at once.
        self.sidebar.load_thumbnails()
        wait_for(lambda: any(item.thumbnail is not None
                             for item in self._items()), seconds=20)
        made = [item for item in self._items() if item.thumbnail is not None]
        self.assertTrue(made, 'no thumbnail was made for the visible rows')

    def test_a_thumbnail_is_a_texture_of_the_size_that_was_asked_for(self):
        self.sidebar.load_thumbnails()
        self.assertTrue(wait_for(
            lambda: self._items()[0].thumbnail is not None,
            seconds=20))
        thumbnail = self._items()[0].thumbnail
        # The border adds two pixels to the size the preference names.
        limit = self.sidebar._pixbuf_size
        self.assertLessEqual(max(thumbnail.get_width(),
                                 thumbnail.get_height()), limit)

    def test_the_frame_is_as_wide_as_the_preference_says(self):
        """The black frame round each thumbnail is the preference's
        width, and none at all at 0."""
        for frame in (0, 3):
            with self.subTest(frame=frame):
                prefs['thumbnail border width'] = frame
                self.sidebar.resize()
                self.assertEqual(
                    self.sidebar._thumbnail_size + 2 * frame,
                    self.sidebar._list._thumbnail_width)
                made = []
                self.assertTrue(wait_for(
                    lambda: made.append(self.sidebar._generate_thumbnail(1))
                    or made[-1] is not None, seconds=20))
                corner = made[-1].get_pixels()[:4]
                if frame:
                    self.assertEqual(b'\x00\x00\x00\xff', corner)
                else:
                    self.assertNotEqual(b'\x00\x00\x00\xff', corner)

    def test_clearing_drops_every_row(self):
        self.sidebar.load_thumbnails()
        self.assertTrue(self._items())
        self.sidebar.clear()
        self.assertEqual(self._items(), [])

    def test_loading_twice_does_not_double_the_rows(self):
        self.sidebar.load_thumbnails()
        self.sidebar.load_thumbnails()
        self.assertEqual(len(self._items()), self._pages())

    def test_the_selected_row_follows_the_page(self):
        self.sidebar.load_thumbnails()
        self.window.set_page(2)
        wait_for(lambda: self.sidebar._list.get_selected_row() == 1,
                 seconds=20)
        self.assertEqual(self.sidebar._list.get_selected_row(), 1)

    def test_activating_a_row_turns_to_that_page(self):
        self.sidebar.load_thumbnails()
        self.sidebar._row_activated(self.sidebar._list, 2)
        wait_for(lambda: self.window.imagehandler.get_current_page() == 3,
                 seconds=20)
        self.assertEqual(self.window.imagehandler.get_current_page(), 3)

    def test_a_single_click_on_a_thumbnail_turns_to_that_page(self):
        """The Gtk.TreeView this was activated a row on a single click.

        A Gtk.ListView waits for the second one unless it is told to,
        so the first click on a thumbnail only highlighted it.
        """
        self.assertTrue(self.sidebar._list.get_single_click_activate())

    def test_the_highlight_goes_back_to_the_page_being_read(self):
        """Activating on a single click makes GTK select on hover too.

        The highlight is what says which page is being read, so the
        pointer crossing the sidebar must not leave it somewhere else.
        """
        self.sidebar.load_thumbnails()
        self.window.set_page(2)
        self.assertTrue(wait_for(
            lambda: self.sidebar._list.get_selected_row() == 1,
            seconds=20))
        # What hovering the last row does.
        last = self._pages() - 1
        self.assertGreater(last, 1)
        self.sidebar._list.select_row(last, scroll=False)
        self.assertEqual(self.sidebar._list.get_selected_row(), last)
        motion = [controller for controller
                  in self.sidebar._list.observe_controllers()
                  if isinstance(controller, Gtk.EventControllerMotion)]
        self.assertEqual(len(motion), 1)
        motion[0].emit('leave')
        self.assertEqual(self.sidebar._list.get_selected_row(), 1)

    def _hover(self, row):
        """What the pointer over <row> does: it selects it."""
        self.sidebar._list.select_row(row, scroll=False)

    def test_a_thumbnail_dragged_away_offers_its_page(self):
        self.sidebar.load_thumbnails()
        self._hover(2)
        offered = []
        content = widgets.content
        with unittest.mock.patch.object(
                widgets, 'content', side_effect=lambda gtype, value:
                offered.append(value) or content(gtype, value)):
            provider = self.sidebar._drag_prepare(unittest.mock.Mock(), 0, 0)
        self.assertEqual([self.window.imagehandler.get_path_to_page(3)],
                         [value.get_path() for value in offered])
        # As a file manager reads it: offered as a GLocalFile, the file
        # was nothing GTK could hand another program.
        self.assertTrue(provider.ref_formats().union_serialize_mime_types()
                        .contain_mime_type('text/uri-list'))

    def test_a_thumbnail_dragged_carries_its_picture(self):
        """The drag's icon is the thumbnail being dragged.  Asking the
        sidebar's list for its item raised AttributeError: the list
        view had no model, only the grid of the library did."""
        self.sidebar.load_thumbnails()
        self.assertTrue(wait_for(
            lambda: self._items()[0].thumbnail is not None,
            seconds=20))
        self._hover(0)
        source = unittest.mock.Mock()
        self.sidebar._drag_begin(source, None)
        source.set_icon.assert_called_once_with(
            self._items()[0].thumbnail, -5, -5)

    def test_a_click_that_brings_the_window_back_turns_no_page(self):
        """The click that gives MComix the focus again is claimed before
        the row can take it as a choice of page."""
        gesture = unittest.mock.Mock()
        self.window.was_out_of_focus = True
        self.sidebar._mouse_press_event(gesture, 1, 0, 0)
        gesture.set_state.assert_called_once_with(
            Gtk.EventSequenceState.CLAIMED)
        gesture.reset_mock()
        self.window.was_out_of_focus = False
        self.sidebar._mouse_press_event(gesture, 1, 0, 0)
        gesture.set_state.assert_not_called()

    def _click(self, state, pressed=1, released=None):
        """Press on the row of page <pressed> and let go on the row of
        <released>, the same one unless said, with <state> held."""
        self.window.was_out_of_focus = False
        gesture = unittest.mock.Mock()
        gesture.get_current_button.return_value = Gdk.BUTTON_PRIMARY
        gesture.get_current_event_state.return_value = state
        rows = {page: self.sidebar._list.row_of(page)
                for page in (pressed, released or pressed)}
        with unittest.mock.patch.object(self.sidebar._list, 'position_at',
                                        return_value=rows[pressed]):
            self.sidebar._mouse_press_event(gesture, 1, 0, 0)
        with unittest.mock.patch.object(
                self.sidebar._list, 'position_at',
                return_value=rows[released or pressed]):
            self.sidebar._mouse_release_event(gesture, 1, 0, 0)
        return gesture

    def test_ctrl_and_a_click_picks_a_thumbnails_page_out_and_turns_nothing(self):
        self.assertTrue(wait_for(lambda: self._items()))
        gesture = self._click(Gdk.ModifierType.CONTROL_MASK, 2)
        gesture.set_state.assert_called_once_with(
            Gtk.EventSequenceState.CLAIMED)
        self.assertEqual({2}, self.window.selected_pages)
        self.assertEqual(1, self.window.imagehandler.get_current_page())
        self._click(Gdk.ModifierType.CONTROL_MASK, 2)
        self.assertEqual(set(), self.window.selected_pages)

    def test_ctrl_shift_and_two_clicks_swap_two_thumbnails_pages(self):
        self.assertTrue(wait_for(lambda: self._items()))
        swap = Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK
        self._click(swap, 2)
        self.assertEqual(2, self.window.swap_page)
        with unittest.mock.patch.object(self.window.file_actions,
                                        'swap_pages') as swapped:
            self._click(swap, 3)
        swapped.assert_called_once_with(2, 3)
        self.assertIsNone(self.window.swap_page)

    def test_ctrl_shift_and_a_drag_swaps_two_thumbnails_pages(self):
        self.assertTrue(wait_for(lambda: self._items()))
        swap = Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.SHIFT_MASK
        with unittest.mock.patch.object(self.window.file_actions,
                                        'swap_pages') as swapped:
            self._click(swap, 1, 3)
        swapped.assert_called_once_with(1, 3)
        self.assertIsNone(self.window.swap_page)

    def test_ctrl_and_a_drag_picks_nothing_out(self):
        self.assertTrue(wait_for(lambda: self._items()))
        self._click(Gdk.ModifierType.CONTROL_MASK, 1, 3)
        self.assertEqual(set(), self.window.selected_pages)

    def test_a_plain_click_is_left_to_the_row(self):
        self.assertTrue(wait_for(lambda: self._items()))
        gesture = self._click(Gdk.ModifierType(0), 2)
        gesture.set_state.assert_not_called()
        self.assertEqual(set(), self.window.selected_pages)

    def test_page_numbers_are_shown_only_when_the_preference_says_so(self):
        prefs['show page numbers on thumbnails'] = False
        self.sidebar.toggle_page_numbers_visible()
        self.assertFalse(self.sidebar._list._labels_visible)
        prefs['show page numbers on thumbnails'] = True
        self.sidebar.toggle_page_numbers_visible()
        self.assertTrue(self.sidebar._list._labels_visible)

    def test_a_sidebar_shown_after_the_file_makes_its_thumbnails(self):
        """Hiding the sidebar stops it making thumbnails, and showing it
        again has to start it.

        The rows are set while it is hidden - a page change does that -
        so load_thumbnails() has nothing left to do and never cleared
        the flag, and hiding does not unbind the cells that were on
        screen, so nothing ever asked for their thumbnails again. The
        sidebar stayed empty until the next archive was opened.

        The preference is what the redraw reads to decide whether the
        sidebar is shown, which is how the user reaches this.
        """
        self.sidebar.load_thumbnails()
        self.assertTrue(wait_for(
            lambda: any(item.thumbnail is not None
                        for item in self._items()),
            seconds=20))

        prefs['show thumbnails'] = False
        self.window.draw_image()
        pump()
        self.assertFalse(self.sidebar.get_visible())
        for item in self._items():
            item.thumbnail = None

        prefs['show thumbnails'] = True
        self.window.draw_image()
        pump()
        wait_for(lambda: any(item.thumbnail is not None
                             for item in self._items()), seconds=20)
        self.assertTrue(
            [item for item in self._items() if item.thumbnail is not None],
            'the sidebar made no thumbnails after being shown again')

    def test_resizing_keeps_the_page_on_screen_selected(self):
        self.sidebar.load_thumbnails()
        self.window.set_page(3)
        self.assertTrue(wait_for(
            lambda: self.sidebar._list.get_selected_row() == 2,
            seconds=20))
        prefs['thumbnail size'] = prefs['thumbnail size'] * 2
        self.sidebar.resize()
        self.assertEqual(self.sidebar._list.get_selected_row(), 2)

    def test_resizing_reloads_at_the_new_size(self):
        self.sidebar.load_thumbnails()
        prefs['thumbnail size'] = prefs['thumbnail size'] * 2
        self.sidebar.resize()
        self.assertEqual(self.sidebar._list._thumbnail_width,
                         self.sidebar._pixbuf_size)
        self.assertEqual(len(self._items()), self._pages())

    # -- Pages picked out and marked ----------------------------------------
    #
    # They are outlined in the main view only while they are on screen:
    # a page picked out and turned past was shown nowhere at all.  The
    # thumbnail bar outlines them as the main view does.

    def _outlined(self, css_class):
        """The pages whose thumbnails carry <css_class>, among those on
        screen."""
        return sorted(cell.position + 1
                      for cell in self.sidebar._list._each_cell()
                      if cell.position >= 0
                      and cell.picture.has_css_class(css_class))

    def _ready(self):
        self.sidebar.load_thumbnails()
        self.assertTrue(wait_for(
            lambda: len(list(self.sidebar._list._each_cell()))
            >= self._pages(),
            seconds=20))
        pump()

    def _faint(self):
        return sorted(cell.position + 1
                      for cell in self.sidebar._list._each_cell()
                      if cell.position >= 0
                      and cell.picture.get_opacity() < 1)

    def test_a_page_to_be_skipped_keeps_a_faint_thumbnail(self):
        """The thumbnail is where the mark is taken off again, so the
        page stays in the list."""
        self._ready()
        self.assertEqual([], self._faint())
        toggle = unittest.mock.Mock()
        for marked, faint in ((True, [2]), (False, [])):
            toggle.get_active.return_value = marked
            self.window.popup_page = 2
            self.window.change_skip_page(toggle)
            pump()
            self.assertEqual(faint, self._faint())
            self.assertEqual(self._pages(),
                             len(list(self.sidebar._list._each_cell())))

    def test_a_page_picked_out_is_outlined_in_the_sidebar(self):
        self._ready()
        self.window.select_page(2)
        self.window.select_page(3)
        self.window.set_page(1)
        pump()
        self.assertEqual([2, 3], self._outlined(theme.PICKED_OUT_CLASS))
        self.window.clear_selection()
        self.assertEqual([], self._outlined(theme.PICKED_OUT_CLASS))

    def test_a_page_turn_leaves_the_thumbnails_styled_as_they_were(self):
        """What the bar outlines does not depend on the page on screen,
        and styling every cell again cost each turn about a millisecond
        in a book of sixty pages.  A cell bound again is still styled:
        GTK 4.14 binds the row it selects once more on a turn."""
        self._ready()
        self.window.select_page(3)
        pump()
        restyle = unittest.mock.Mock(wraps=self.sidebar._list.restyle)
        with unittest.mock.patch.object(self.sidebar._list, 'restyle',
                                        restyle):
            self.window.set_page(2)
            pump()
        self.assertEqual(2, self.window.imagehandler.get_current_page())
        restyle.assert_not_called()
        self.assertEqual([3], self._outlined(theme.PICKED_OUT_CLASS))

    def test_the_page_marked_to_swap_is_outlined_in_the_sidebar(self):
        self._ready()
        self.window.mark_for_swap(3)
        pump()
        self.assertEqual([3], self._outlined(theme.MARKED_CLASS))

    def _no_bookmarks(self):
        """The store, which MComixTest.setUp empties; this window's
        bookmarks menu attached it to this window."""
        return bookmark_backend.BookmarksStore

    def _badged(self):
        return [item.uid for item in self._items() if item.badge is not None]

    def _bookmark(self, page):
        store = self._no_bookmarks()
        self.window.set_page(page)
        pump()
        store.add_current_to_bookmarks()
        return store

    def test_a_bookmarked_page_has_a_badge_in_the_sidebar(self):
        self._ready()
        store = self._bookmark(2)
        self.assertEqual([2], self._badged())
        store.remove_bookmark(store.get_bookmarks()[0])
        self.assertEqual([], self._badged())

    def test_a_page_bookmarked_before_the_sidebar_was_filled_has_its_badge(self):
        self._bookmark(3)
        self._ready()
        self.assertEqual([3], self._badged())

    def test_a_bookmark_of_another_book_puts_no_badge_here(self):
        store = self._no_bookmarks()
        self._ready()
        store.add_bookmark_by_values(
            'other', get_testfile_path('archives', '02-TAR-Normal.tar'), 2,
            4, constants.TAR, datetime.datetime.now())
        self.assertEqual([], self._badged())

    def _bookmarked_before_a_move(self, store):
        """Fill the sidebar, and bookmark page 2 of the open book where
        its folder used to be.  Returns the book and that folder."""
        self._ready()
        book = self.window.filehandler.get_path_to_base()
        before = os.path.join(self.tmp_dir, 'before')
        store.add_bookmark_by_values(
            'moved', os.path.join(before, os.path.basename(book)), 2,
            self._pages(), constants.ZIP, datetime.datetime.now())
        return book, before

    def test_a_bookmark_relocated_to_this_book_has_its_badge(self):
        """Bookmarked where its folder used to be, the book is open
        from where the folder is now; told so, the bookmarks are this
        book's, and the sidebar showed none until one was next added
        or removed."""
        store = self._no_bookmarks()
        book, before = self._bookmarked_before_a_move(store)
        self.assertEqual([], self._badged())
        self.assertEqual(1, store.relocate(before, os.path.dirname(book)))
        self.assertEqual([2], self._badged())
        self.assertEqual(1, store.relocate(os.path.dirname(book), before))
        self.assertEqual([], self._badged())

    def test_clearing_the_bookmarks_takes_their_badges_off(self):
        self._ready()
        store = self._bookmark(2)
        self.assertEqual([2], self._badged())
        store.clear_bookmarks()
        self.assertEqual([], self._badged())

    def test_a_released_sidebar_hears_no_more_of_the_bookmarks(self):
        store = self._no_bookmarks()
        book, before = self._bookmarked_before_a_move(store)
        self.sidebar.release()
        store.add_bookmark_by_values(
            'here', book, 3, self._pages(), constants.ZIP,
            datetime.datetime.now())
        self.assertEqual(1, store.relocate(before, os.path.dirname(book)))
        self.assertEqual([], self._badged())

    def _menu_for(self, page):
        """Open the page menu for <page>, as a right click does, and
        close it again at the end of the test."""
        self.addCleanup(self.window.popup.popdown)
        self.window.show_page_menu(self.window.page_area, 1, 1, page)
        return self.window.actiongroup.get_action('remove_bookmark_popup')

    def test_the_page_menu_offers_to_remove_the_bookmark_of_its_page(self):
        self._ready()
        store = self._bookmark(2)
        self.window.set_page(1)
        pump()
        self.assertFalse(self._menu_for(1).get_sensitive())
        self.assertFalse(self._menu_for(None).get_sensitive())
        action = self._menu_for(2)
        self.assertTrue(action.get_sensitive())
        action.activate()
        self.assertEqual([], store.get_bookmarks())
        self.assertEqual([], self._badged())

    def test_removing_one_page_s_bookmark_keeps_the_others(self):
        self._ready()
        store = self._bookmark(3)
        # Added as it stands: a second one through the menu would ask
        # whether to replace the first.
        store.add_bookmark_by_values(
            'kept', store.get_bookmarks()[0].get_path(), 2, self._pages(),
            constants.ZIP, datetime.datetime.now())
        self._menu_for(3).activate()
        self.assertEqual([2], self._badged())

    def test_a_right_click_on_a_thumbnail_opens_the_menu_for_its_page(self):
        self._ready()
        gesture = unittest.mock.Mock()
        with unittest.mock.patch.object(self.sidebar._list, 'position_at',
                                        return_value=2), \
                unittest.mock.patch.object(self.window,
                                           'show_page_menu') as shown:
            self.sidebar._menu_click(gesture, 1, 10, 20)
        shown.assert_called_once_with(self.sidebar._list, 10, 20, 3)

    def test_a_right_click_beside_the_thumbnails_opens_nothing(self):
        self._ready()
        with unittest.mock.patch.object(self.sidebar._list, 'position_at',
                                        return_value=-1), \
                unittest.mock.patch.object(self.window,
                                           'show_page_menu') as shown:
            self.sidebar._menu_click(unittest.mock.Mock(), 1, 10, 20)
        shown.assert_not_called()

    def test_pages_let_out_together_ask_the_list_once(self):
        """Every refresh hands the worker threads an order for each
        empty row on screen, nearly all for pages still in the archive;
        one per page kept the main thread busy for over a second while
        a 200-page book opened."""
        self.sidebar.load_thumbnails()
        pump()
        with unittest.mock.patch.object(self.sidebar._list,
                                        'refresh') as refresh:
            for page in range(1, self._pages() + 1):
                self.sidebar._on_page_available(page)
            self.assertEqual(refresh.call_count, 0,
                             'refreshed before the pages had all landed')
            self.assertTrue(wait_for(lambda: refresh.call_count > 0))
            # And nothing left to ask a second time.
            self.assertFalse(self.sidebar._list._refresh_source.running)
        self.assertEqual(refresh.call_count, 1)

    def test_a_refresh_pending_when_the_book_closes_is_dropped(self):
        self.sidebar.load_thumbnails()
        pump()
        self.sidebar._on_page_available(1)
        timer = self.sidebar._list._refresh_source
        self.assertTrue(timer.running)
        self.sidebar.clear()
        self.assertFalse(timer.running)


class BookmarkBadgeTest(MComixTest):

    """The badge is drawn from its SVG, and left off where there is no
    SVG loader to draw it with."""

    def setUp(self):
        super().setUp()
        thumbbar._bookmark_badge.cache_clear()
        self.addCleanup(thumbbar._bookmark_badge.cache_clear)

    @unittest.skipUnless(
        any(format.get_name() == 'svg'
            for format in GdkPixbuf.Pixbuf.get_formats()),
        'gdk-pixbuf has no SVG loader')
    def test_it_is_drawn_at_the_height_asked_for(self):
        badge = thumbbar._bookmark_badge(24)
        self.assertIsInstance(badge, Gdk.Texture)
        self.assertEqual(24, badge.get_height())

    def test_without_an_svg_loader_there_is_none(self):
        def unknown(*args):
            raise GLib.Error('no loader for SVG')

        with unittest.mock.patch.object(GdkPixbuf.Pixbuf,
                                        'new_from_file_at_size', unknown):
            self.assertIsNone(thumbbar._bookmark_badge(24))

# vim: expandtab:sw=4:ts=4

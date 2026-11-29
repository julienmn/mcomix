"""The grid widget behind the archive editor and the library.

This is what a Gtk.IconView was. Two of the things that view did for
itself are hand-written here and so are worth pinning: selecting more
than one entry, which is the Gtk.MultiSelection the model is wrapped in,
and reordering by dragging, which is a drag source and a drop target on
every cell.
"""

import os
import unittest
import unittest.mock

from gi.repository import Gdk, Gio, Graphene, Gtk

from . import MComixTest, pump, solid_pixbuf, wait_for, wait_frames

from mcomix import thumbnail_list
from mcomix import widgets

#: How many frames a test lets go by for the grid to lay itself out and
#: scroll.
FRAMES = 6


class ThumbnailGridViewTest(MComixTest):

    NAMES = ('one', 'two', 'three', 'four', 'five')

    def setUp(self):
        super().setUp()
        self.asked = []
        self.view = thumbnail_list.ThumbnailGridView()
        self.view.generate_thumbnail = self._generate
        self.view.set_thumbnail_size(48)
        self.scroller = Gtk.ScrolledWindow()
        self.scroller.set_child(self.view)
        self.window = self.window_holding(self.scroller, (400, 400))
        self.view.set_items(
            thumbnail_list.ThumbnailItem(name, tooltip=name)
            for name in self.NAMES)
        self._settle()

    def tearDown(self):
        self.view.stop_update()
        super().tearDown()

    def _generate(self, uid):
        self.asked.append(uid)
        return solid_pixbuf(32, 48, 0x336699ff, has_alpha=True)

    def _settle(self):
        for _ in range(20):
            pump()
            self.scroller.allocate(400, 400, -1, None)

    def _order(self):
        return [item.uid for item in self.view.each_item()]

    # -- What is in it ----------------------------------------------------

    def test_the_entries_are_the_ones_that_were_set(self):
        self.assertEqual(self._order(), list(self.NAMES))

    def test_an_entry_can_be_added_to_the_end(self):
        self.view.append_item(thumbnail_list.ThumbnailItem('six'))
        self.assertEqual(self._order(), list(self.NAMES) + ['six'])

    def test_a_thumbnail_is_asked_for(self):
        # A worker thread asks, once the cells are bound; under load it
        # has not always been reached by the time setUp() is done.
        self.assertTrue(wait_for(lambda: self.asked),
                        'nothing was asked for at all')

    # -- Reordering -------------------------------------------------------

    def test_moving_an_entry_later_puts_it_where_it_was_dropped(self):
        self.assertTrue(self.view.move_item(0, 2))
        self.assertEqual(self._order(),
                         ['two', 'three', 'one', 'four', 'five'])

    def test_moving_an_entry_earlier_puts_it_where_it_was_dropped(self):
        self.assertTrue(self.view.move_item(3, 1))
        self.assertEqual(self._order(),
                         ['one', 'four', 'two', 'three', 'five'])

    def test_moving_an_entry_onto_itself_changes_nothing(self):
        self.assertFalse(self.view.move_item(2, 2))
        self.assertEqual(self._order(), list(self.NAMES))

    def test_moving_from_or_to_nowhere_changes_nothing(self):
        self.assertFalse(self.view.move_item(-1, 2))
        self.assertFalse(self.view.move_item(0, len(self.NAMES)))
        self.assertEqual(self._order(), list(self.NAMES))

    def test_a_drop_carrying_something_else_is_refused(self):
        cell = next(iter(self.view._each_cell()))
        self.assertFalse(
            self.view._reorder_drop(None, 'text/plain:0', 0.0, 0.0, cell))
        self.assertFalse(
            self.view._reorder_drop(None, 'application/x-mcomix-thumbnail'
                                    '-position:nowhere', 0.0, 0.0, cell))
        self.assertEqual(self._order(), list(self.NAMES))

    def test_the_drag_carries_the_position_it_started_from(self):
        cell = next(iter(self.view._each_cell()))
        provider = self.view._reorder_prepare(None, 0.0, 0.0, cell)
        self.assertIsNotNone(provider)

    # -- Files dragged out and dropped in ---------------------------------

    def test_the_drag_carries_the_files_named_for_the_entry(self):
        cell = next(iter(self.view._each_cell()))
        asked = []

        def files(position):
            asked.append(position)
            return ['/nowhere/one.png'] if position == 0 else []

        self.view.files_to_drag = files
        provider = self.view._reorder_prepare(None, 0.0, 0.0, cell)
        self.assertEqual([cell.position], asked)
        self.assertTrue(provider.ref_formats().contain_gtype(Gdk.FileList))
        self.assertTrue(provider.ref_formats().contain_gtype(str),
                        'the drag no longer reorders')

    def test_a_drag_with_no_files_named_carries_none(self):
        cell = next(iter(self.view._each_cell()))
        for files in (None, lambda position: []):
            with self.subTest(files=files):
                self.view.files_to_drag = files
                provider = self.view._reorder_prepare(None, 0.0, 0.0, cell)
                self.assertFalse(
                    provider.ref_formats().contain_gtype(Gdk.FileList))

    def _controllers(self, widget, kind):
        controllers = widget.observe_controllers()
        return [controllers.get_item(i)
                for i in range(controllers.get_n_items())
                if isinstance(controllers.get_item(i), kind)]

    def test_a_drag_carrying_files_copies_or_moves_them(self):
        """A copy unless SHIFT is held; and a reordering is still a
        move, which the cells take and show the move cursor for, where
        a target that took copies too made a copy of it."""
        self.view.set_reorderable(True)
        self.view.files_to_drag = lambda position: []
        cell = next(iter(self.view._each_cell()))
        self.view._decorate_cell(cell)
        self.assertEqual(Gdk.DragAction.MOVE | Gdk.DragAction.COPY,
                         self._controllers(cell, Gtk.DragSource)[-1]
                         .get_actions())
        self.assertEqual(Gdk.DragAction.MOVE,
                         self._controllers(cell, Gtk.DropTarget)[-1]
                         .get_actions())

    def test_files_dropped_may_be_moved_here(self):
        self.view.accept_dropped_files(lambda paths, position: True)
        self.assertEqual(Gdk.DragAction.COPY | Gdk.DragAction.MOVE,
                         self._controllers(self.view, Gtk.DropTarget)[-1]
                         .get_actions())

    def test_a_drag_says_whether_its_files_were_moved_away(self):
        """A move this view's own cells took is a reordering; any other
        took the files."""
        ended = []
        self.view.files_drag_ended = \
            lambda moved, reordered: ended.append((moved, reordered))
        cell = next(iter(self.view._each_cell()))
        self.view._reorder_prepare(None, 0.0, 0.0, cell)
        self.view._files_drag_end(None, None, True)
        self.view._reorder_prepare(None, 0.0, 0.0, cell)
        self.view._files_drag_end(None, None, False)
        self.view._reorder_prepare(None, 0.0, 0.0, cell)
        self.assertTrue(self.view._move_dragged(0, 2))
        self.view._files_drag_end(None, None, True)
        # The next drag is no reordering until it is dropped on a cell.
        self.view._files_drag_end(None, None, True)
        self.assertEqual([(True, False), (False, False), (False, True),
                          (True, False)], ended)

    def _drop(self, local):
        drop = unittest.mock.Mock()
        drop.get_drag.return_value = unittest.mock.Mock() if local else None
        drop.get_actions.return_value = Gdk.DragAction.COPY
        drop.get_formats.return_value = \
            Gdk.ContentFormats.new_for_gtype(Gdk.FileList)
        return drop

    def test_files_are_taken_from_another_program_only(self):
        """A drag of the view's own is a reordering, which its cells
        take."""
        target = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
        self.assertTrue(self.view._files_accept(target, self._drop(False)))
        self.assertFalse(self.view._files_accept(target, self._drop(True)))

    def test_files_dropped_are_handed_over_with_the_entry_dropped_on(self):
        dropped = []
        self.view.accept_dropped_files(
            lambda paths, position: dropped.append((paths, position)) or True)
        cell = [cell for cell in self.view._each_cell()
                if cell.position == 2][0]
        found, point = cell.compute_point(self.view, Graphene.Point().init(2, 2))
        self.assertTrue(found)
        paths = [os.path.join(self.tmp_dir, name) for name in ('x.png', 'y.png')]
        files = Gdk.FileList.new_from_list(
            [Gio.File.new_for_path(path) for path in paths])
        self.assertTrue(self.view._files_drop(None, files, point.x, point.y))
        self.assertEqual([(paths, 2)], dropped)

        # Below the last entry, they go at the end.
        self.view._files_drop(None, files, 2.0, 399.0)
        self.assertEqual(len(self.NAMES), dropped[-1][1])

    def test_an_entry_can_be_put_in_before_another(self):
        self.view.insert_item(1, thumbnail_list.ThumbnailItem('new'))
        self.view.insert_item(99, thumbnail_list.ThumbnailItem('last'))
        self.assertEqual(['one', 'new', 'two', 'three', 'four', 'five',
                          'last'], self._order())

    def test_a_cell_says_where_it_sits_now_not_where_it_was_bound(self):
        """GTK does not bind a cell again for entries removed before it,
        so a position remembered from the last bind was as many places
        along as there were entries removed - which is where the archive
        editor's right click and its reordering drag both landed."""
        self.view.remove_positions([0, 1])
        self._settle()
        self.assertEqual(self._order(), ['three', 'four', 'five'])
        self.assertEqual([cell.position for cell in self.view._each_cell()],
                         [0, 1, 2])

    def test_a_drop_after_a_removal_lands_on_the_cell_it_was_made_on(self):
        self.view.remove_positions([0, 1])
        self._settle()
        cell = next(iter(self.view._each_cell()))
        self.assertTrue(self.view._reorder_drop(
            None, 'application/x-mcomix-thumbnail-position:2',
            0.0, 0.0, cell))
        self.assertEqual(self._order(), ['five', 'three', 'four'])

    def test_a_cell_showing_nothing_sits_nowhere(self):
        cell = next(iter(self.view._each_cell()))
        self.view.clear()
        self._settle()
        self.assertEqual(cell.position, -1)

    # -- Selection --------------------------------------------------------

    def test_nothing_is_selected_to_begin_with(self):
        self.assertEqual(self.view.get_selected_positions(), [])

    def test_selecting_one_entry_deselects_the_rest(self):
        self.view.select_only(1)
        self.view.select_only(3)
        self.assertEqual(self.view.get_selected_positions(), [3])

    def test_more_than_one_entry_can_be_selected(self):
        self.view.selection.select_item(0, True)
        self.view.selection.select_item(2, False)
        self.assertEqual(self.view.get_selected_positions(), [0, 2])

    def test_the_selected_entries_come_back_in_order(self):
        self.view.selection.select_item(3, True)
        self.view.selection.select_item(1, False)
        self.assertEqual([item.uid for item in self.view.get_selected_items()],
                         ['two', 'four'])

    def test_unselecting_leaves_nothing_selected(self):
        self.view.selection.select_item(0, True)
        self.view.unselect_all()
        self.assertEqual(self.view.get_selected_positions(), [])

    # -- Removal ----------------------------------------------------------

    def test_removing_several_entries_removes_those_and_no_others(self):
        # remove_positions() collects the items before it drops any of
        # them: removing the first would otherwise shift every position
        # after it and take the wrong ones.
        self.view.remove_positions([0, 2, 4])
        self.assertEqual(self._order(), ['two', 'four'])

    def test_removing_nothing_removes_nothing(self):
        self.view.remove_positions([])
        self.assertEqual(self._order(), list(self.NAMES))

    def test_removing_a_position_that_is_not_there_is_ignored(self):
        self.view.remove_positions([99, -1, 1])
        self.assertEqual(self._order(),
                         ['one', 'three', 'four', 'five'])

    def test_clearing_empties_the_grid(self):
        self.view.clear()
        self.assertEqual(self._order(), [])

    # -- Sorting ----------------------------------------------------------

    @staticmethod
    def _by_uid():
        return Gtk.CustomSorter.new(
            lambda left, right, data: (left.uid > right.uid)
            - (left.uid < right.uid))

    def test_a_sorter_decides_the_order_the_entries_are_shown_in(self):
        self.view.set_sorter(self._by_uid())
        self.assertEqual(self._order(), sorted(self.NAMES))

    def test_taking_the_sorter_away_restores_the_order_they_were_added_in(self):
        self.view.set_sorter(self._by_uid())
        self.view.set_sorter(None)
        self.assertEqual(self._order(), list(self.NAMES))

    def test_a_position_means_where_an_entry_is_shown_not_where_it_is_kept(self):
        self.view.set_sorter(self._by_uid())
        # 'five' sorts first; it was added fifth.
        self.assertEqual(self.view.get_item(0).uid, 'five')

    def test_removing_by_position_removes_what_is_shown_there(self):
        self.view.set_sorter(self._by_uid())
        # Sorted: five, four, one, three, two.
        self.view.remove_positions([0, 2])
        self.assertEqual(self._order(), ['four', 'three', 'two'])

    def test_the_selected_entries_are_read_in_shown_order_too(self):
        self.view.set_sorter(self._by_uid())
        self.view.selection.select_item(0, True)
        self.view.selection.select_item(1, False)
        self.assertEqual([item.uid for item in self.view.get_selected_items()],
                         ['five', 'four'])


class MovingAScrolledEntryTest(MComixTest):

    """Moving the entry that has the focus, far down a long grid.

    A click or a drag gives the entry under the pointer the keyboard
    focus, and taking the focused entry out of the model makes GTK focus
    another and scroll to it - back to page one of the archive editor,
    or, with the view put back afterwards, a blink of the scroll bar and
    the pages.
    """

    def setUp(self):
        super().setUp()
        self.view = thumbnail_list.ThumbnailGridView()
        self.view.generate_thumbnail = lambda uid: None
        self.view.set_thumbnail_size(48)
        self.view.set_reorderable(True)
        scroller = Gtk.ScrolledWindow()
        scroller.set_child(self.view)
        self.window = Gtk.Window()
        self.window.set_default_size(300, 300)
        self.window.set_child(scroller)
        self.window.present()
        self.view.set_items(thumbnail_list.ThumbnailItem(uid)
                            for uid in range(200))
        self._settle()
        self.adjustment = scroller.get_vadjustment()
        self.adjustment.set_value(self.adjustment.get_upper() / 2)
        self._settle()

    def tearDown(self):
        self.view.release()
        self.window.destroy()
        super().tearDown()

    def _settle(self):
        # The scroll happens when the view is next laid out, which is a
        # frame away rather than an idle one.
        self.assertTrue(wait_frames(self.window, FRAMES))

    def _focused_cell(self):
        cells = [cell for cell in self.view._each_cell()
                 if cell.get_mapped()
                 and cell.compute_bounds(self.window)[1].get_y() > 0]
        cell = min(cells, key=lambda cell: cell.position)
        # The cell's list item is what a click focuses.
        cell.get_parent().grab_focus()
        return cell.position

    def test_the_view_stays_where_the_entry_was_dropped(self):
        """Not only in the end: a view that scrolled away and was put
        back a frame later blinked, the scroll bar and the pages with
        it."""
        position = self._focused_cell()
        before = self.adjustment.get_value()
        scrolled = []
        self.adjustment.connect(
            'value-changed',
            lambda adjustment: scrolled.append(adjustment.get_value()))

        self.assertTrue(self.view.move_item(position, position + 4))
        self._settle()

        self.assertEqual(self.adjustment.get_value(), before)
        self.assertEqual(scrolled, [])

    def test_the_moved_entry_keeps_the_focus(self):
        position = self._focused_cell()
        moved = self.view.get_item(position)

        self.view.move_item(position, position + 4)
        self._settle()

        focused = self.window.get_focus()
        self.assertIsNotNone(focused)
        self.assertIs(self.view.get_item(focused.get_first_child().position),
                      moved)

    def _drag_held_at(self, y):
        """A drag over the view, held <y> pixels from its top."""
        motion = self.view._drag_motion
        self.enterContext(unittest.mock.patch.object(
            motion, 'get_drop', return_value=object()))
        self.view._drag_moved(motion, 10.0, y)

    def test_a_drag_held_near_an_edge_scrolls_the_view(self):
        """The mouse wheel cannot, while a drag holds the pointer: an
        entry could be dropped only on what was in sight."""
        self._drag_held_at(self.view.get_height() - 2)
        before = self.adjustment.get_value()
        self.assertTrue(wait_for(
            lambda: self.adjustment.get_value() > before + 50, seconds=10),
            'held at the bottom edge, the view did not scroll down')
        self._drag_held_at(2)
        lower = self.adjustment.get_value()
        self.assertTrue(wait_for(
            lambda: self.adjustment.get_value() < lower - 50, seconds=10),
            'held at the top edge, the view did not scroll up')

    def test_a_drag_in_the_middle_or_gone_scrolls_nothing(self):
        self._drag_held_at(self.view.get_height() / 2)
        before = self.adjustment.get_value()
        self._settle()
        self.assertEqual(before, self.adjustment.get_value())
        self.assertTrue(self.view._autoscroll_tick)
        # The drag ends without saying it has left: the drop is gone.
        self.view._drag_motion.get_drop.return_value = None
        self._settle()
        self.assertEqual(0, self.view._autoscroll_tick)

    def test_the_step_grows_towards_the_edge(self):
        step = widgets.autoscroll_step
        self.assertEqual(0.0, step(150, 300))
        self.assertLess(step(0, 300), step(30, 300))
        self.assertLess(step(30, 300), 0.0)
        self.assertGreater(step(299, 300), step(270, 300))
        self.assertGreater(step(270, 300), 0.0)
        self.assertEqual(-widgets.AUTOSCROLL_STEP, step(-5, 300))
        self.assertEqual(widgets.AUTOSCROLL_STEP, step(305, 300))
        self.assertEqual(0.0, step(0, 0))

# vim: expandtab:sw=4:ts=4

"""The helpers for widgets whose API changed in GTK4.

popup_at() is the one with something to get wrong: a Gtk.Menu was
popped up at the pointer with an event, and a Gtk.PopoverMenu is
parented to a widget and pointed at a rectangle in that widget's
coordinates - which is not the widget the pointer was over.
"""

import unittest.mock

from gi.repository import Gdk, Gio, Gtk

from . import MComixTest, children, pump, wait_for

from mcomix import widgets


class PopupAtTest(MComixTest):

    def setUp(self):
        super().setUp()
        model = Gio.Menu()
        model.append('Something', 'app.something')
        self.popover = Gtk.PopoverMenu.new_from_model(model)
        self.window = Gtk.Window()
        self.window.set_default_size(400, 300)
        # Undecorated, or on Windows, where GTK draws the title bar
        # itself, the box would begin that much further down.
        self.window.set_decorated(False)
        self.inner = Gtk.Box()
        self.inner.set_margin_start(50)
        self.inner.set_margin_top(30)
        self.inner.set_hexpand(True)
        self.inner.set_vexpand(True)
        self.window.set_child(self.inner)
        self.window.present()
        self._settle()

    def tearDown(self):
        self.popover.popdown()
        # Nothing in the window unparents a popover it did not add, and
        # GTK warns when a widget is finalized with one still attached.
        if self.popover.get_parent() is not None:
            self.popover.unparent()
        self.window.destroy()
        pump()
        super().tearDown()

    def _settle(self):
        for _ in range(20):
            pump()
            self.window.allocate(400, 300, -1, None)

    def test_a_popover_laid_out_as_a_menu_is_not_changed_when_it_opens(self):
        """GTK 4.14 crashed twice inside set_position() on the main
        window's popup, made as it opened over a mapped window; laid out
        where it is built, the popover is left as it is."""
        widgets.lay_out_as_menu(self.popover)
        self.assertEqual(Gtk.PositionType.RIGHT, self.popover.get_position())
        self.assertFalse(self.popover.get_has_arrow())
        self.assertEqual(Gtk.Align.START, self.popover.get_valign())
        self.popover.set_parent(self.inner)
        with unittest.mock.patch.object(
                Gtk.Popover, 'set_position') as set_position, \
                unittest.mock.patch.object(
                    Gtk.Popover, 'set_has_arrow') as set_has_arrow, \
                unittest.mock.patch.object(
                    Gtk.Widget, 'set_valign') as set_valign:
            widgets.popup_at(self.popover, self.inner, 20.0, 40.0)
        set_position.assert_not_called()
        set_has_arrow.assert_not_called()
        set_valign.assert_not_called()

    def test_it_points_at_the_place_the_pointer_was(self):
        self.popover.set_parent(self.inner)
        widgets.popup_at(self.popover, self.inner, 20.0, 40.0)
        area = self.popover.get_pointing_to()[1]
        self.assertEqual((area.x, area.y), (20, 40))

    def test_a_point_in_another_widget_is_translated_to_the_parent(self):
        """The main window's popup is parented to the window and pointed
        at by the layout area inside it, which starts further down and
        further in: untranslated, the menu opened away from the pointer.
        """
        self.popover.set_parent(self.window)
        widgets.popup_at(self.popover, self.inner, 20.0, 40.0)
        area = self.popover.get_pointing_to()[1]
        self.assertEqual((area.x, area.y), (70, 70))

    def test_it_parents_the_popover_where_it_has_none(self):
        widgets.popup_at(self.popover, self.inner, 10.0, 10.0)
        self.assertIs(self.popover.get_parent(), self.inner)

    def test_the_menu_opens_from_the_pointer_rather_than_around_it(self):
        """A popover is centred over what it points at and put above it,
        which is right for a bubble and wrong for a menu: the pointer
        ended up in the middle of it.  Beside the point, its top there:
        below it, GTK would not slide a tall menu up, and cut it to the
        room below the pointer instead."""
        widgets.popup_at(self.popover, self.inner, 10.0, 10.0)
        self.assertEqual(self.popover.get_valign(), Gtk.Align.START)
        self.assertEqual(self.popover.get_position(),
                         Gtk.PositionType.RIGHT)
        self.assertFalse(self.popover.get_has_arrow())

    def test_it_opens_once_the_main_loop_has_turned(self):
        """GTK puts the lines between a menu's sections in from an idle,
        and a menu measured before them scrolled by their height."""
        widgets.popup_at(self.popover, self.inner, 10.0, 10.0)
        self.assertFalse(self.popover.get_visible())
        self.assertTrue(wait_for(self.popover.get_visible))


class EmptyTest(MComixTest):

    """empty(), which is what a box is cleared with in GTK4."""

    def _children(self, box):
        return list(children(box))

    def test_every_child_comes_out(self):
        box = Gtk.Box.new(Gtk.Orientation.VERTICAL, 0)
        for _ in range(4):
            box.append(Gtk.Label())
        self.assertEqual(len(self._children(box)), 4)
        widgets.empty(box)
        self.assertEqual(self._children(box), [])

    def test_a_box_that_is_already_empty_stays_that_way(self):
        box = Gtk.Box.new(Gtk.Orientation.VERTICAL, 0)
        widgets.empty(box)
        self.assertEqual(self._children(box), [])

    def test_what_comes_out_can_go_somewhere_else(self):
        """A child that is removed is unparented rather than destroyed."""
        box = Gtk.Box.new(Gtk.Orientation.VERTICAL, 0)
        label = Gtk.Label(label='Something')
        box.append(label)
        widgets.empty(box)
        self.assertIsNone(label.get_parent())
        other = Gtk.Box.new(Gtk.Orientation.VERTICAL, 0)
        other.append(label)
        self.assertEqual(self._children(other), [label])


class _Reorderable(widgets.DragReorderable, Gtk.Box):

    _REORDER_TYPE = 'application/x-mcomix-test-position'

    def __init__(self):
        super().__init__()
        self.moved = []

    def _move_dragged(self, source, destination):
        self.moved.append((source, destination))
        return True


class DragReorderableTest(MComixTest):

    def _cell(self, position):
        cell = Gtk.Label()
        cell.position = position
        return cell

    def _controllers(self, cell):
        controllers = cell.observe_controllers()
        return {type(controllers.get_item(i))
                for i in range(controllers.get_n_items())}

    def test_a_cell_gets_a_drag_and_a_drop_only_once_reordering_is_on(self):
        view = _Reorderable()
        cell = self._cell(0)
        self.assertIsNone(view._add_reorder_controllers(cell))
        self.assertFalse({Gtk.DragSource, Gtk.DropTarget}
                         & self._controllers(cell))
        view.set_reorderable(True)
        self.assertIsInstance(view._add_reorder_controllers(cell),
                              Gtk.DragSource)
        self.assertLessEqual({Gtk.DragSource, Gtk.DropTarget},
                             self._controllers(cell))

    def test_a_drag_from_one_cell_dropped_on_another_moves_the_first(self):
        view = _Reorderable()
        # PyGObject reads no value back out of a Gdk.ContentProvider,
        # so the one it is made from is what is read.
        with unittest.mock.patch.object(
                Gdk.ContentProvider, 'new_for_value',
                side_effect=lambda value: value):
            value = view._reorder_prepare(None, 0.0, 0.0, self._cell(3))
        self.assertEqual('application/x-mcomix-test-position:3', value)
        self.assertTrue(
            view._reorder_drop(None, value, 0.0, 0.0, self._cell(1)))
        self.assertEqual([(3, 1)], view.moved)

    def test_a_drop_of_anything_else_moves_nothing(self):
        view = _Reorderable()
        for value in ('text/plain:0',
                      'application/x-mcomix-test-position:nowhere', 7):
            with self.subTest(value=value):
                self.assertFalse(
                    view._reorder_drop(None, value, 0.0, 0.0, self._cell(1)))
        self.assertEqual([], view.moved)

    def test_a_cell_takes_only_a_drag_of_this_process(self):
        """Another program's drag is left to the view under the cell,
        which may want the files it carries."""
        target = Gtk.DropTarget.new(
            str, Gdk.DragAction.MOVE | Gdk.DragAction.COPY)
        drop = unittest.mock.Mock()
        drop.get_actions.return_value = Gdk.DragAction.COPY
        drop.get_formats.return_value = Gdk.ContentFormats.new_for_gtype(str)
        drop.get_drag.return_value = unittest.mock.Mock()
        self.assertTrue(widgets.DragReorderable._reorder_accept(target, drop))
        drop.get_drag.return_value = None
        self.assertFalse(widgets.DragReorderable._reorder_accept(target, drop))

    def test_a_drag_from_another_program_moves_nothing(self):
        """The position is plain text, which a cell would take from
        any program: dropped from a second MComix, it moved this view's
        entry at the position named."""
        view = _Reorderable()
        target = unittest.mock.Mock()
        target.get_current_drop.return_value.get_drag.return_value = None
        self.assertFalse(view._reorder_drop(
            target, 'application/x-mcomix-test-position:3', 0.0, 0.0,
            self._cell(1)))
        self.assertEqual([], view.moved)

        # The same drop, started here, moves the entry.
        target.get_current_drop.return_value.get_drag.return_value = \
            unittest.mock.Mock()
        self.assertTrue(view._reorder_drop(
            target, 'application/x-mcomix-test-position:3', 0.0, 0.0,
            self._cell(1)))
        self.assertEqual([(3, 1)], view.moved)


class MenuClickTest(MComixTest):

    """Which mouse button a menu item was reached with.

    A Gio menu item hands its action nothing but its target, and GTK4
    activates an item on whichever button was pressed, so the middle
    click that opens a recent file in an MComix of its own is told from
    a plain one by the press that comes before the activation.
    """

    def setUp(self):
        super().setUp()
        entries = Gio.Menu()
        entries.append('Something', 'app.something')
        submenu = Gio.Menu()
        submenu.append_submenu('More', entries)
        self.model = Gio.Menu()
        self.model.append_submenu('Menu', submenu)
        self.window = Gtk.Window()
        self.menubar = Gtk.PopoverMenuBar.new_from_model(self.model)
        self.window.set_child(self.menubar)
        self.window.set_visible(True)
        pump()
        self.addCleanup(self.window.destroy)
        # A press left over from another test would be handed to the
        # first one here that asks.
        widgets.take_middle_click()

    def _watches(self):
        return [popover for popover in widgets._menu_popovers(self.menubar)
                if any(isinstance(controller, widgets._MenuClickGesture)
                       for controller in popover.observe_controllers())]

    def _popovers(self):
        return list(widgets._menu_popovers(self.menubar))

    def test_every_popover_is_watched_submenus_included(self):
        """A Gtk.PopoverMenu is a Gtk.Native with a surface of its own,
        so a press in a submenu reaches neither the window nor the
        popover the submenu hangs off: each needs its own watch."""
        self.assertGreater(len(self._popovers()), 1,
                           'the menu has no submenu to watch')
        widgets.watch_menu_clicks(self.menubar)
        self.assertEqual(self._watches(), self._popovers())

    def test_watching_twice_leaves_one_watch(self):
        """The menus are rebuilt whenever an accelerator changes, and
        the popovers that survive it must not collect a gesture each
        time."""
        widgets.watch_menu_clicks(self.menubar)
        widgets.watch_menu_clicks(self.menubar)
        for popover in self._popovers():
            gestures = [controller
                        for controller in popover.observe_controllers()
                        if isinstance(controller, widgets._MenuClickGesture)]
            self.assertEqual(len(gestures), 1)

    def test_a_new_model_is_watched_as_well(self):
        widgets.watch_menu_clicks(self.menubar)
        self.menubar.set_menu_model(self.model)
        pump()
        widgets.watch_menu_clicks(self.menubar)
        self.assertEqual(self._watches(), self._popovers())

    def test_nothing_is_a_middle_click_until_one_happens(self):
        self.assertFalse(widgets.take_middle_click())

    def test_a_middle_press_is_reported_once(self):
        """Taken rather than read: an item activated from the keyboard
        has no press of its own, and would otherwise be handed the
        answer belonging to the last one."""
        widgets._menu_button_pressed(Gdk.BUTTON_MIDDLE)
        self.assertTrue(widgets.take_middle_click())
        self.assertFalse(widgets.take_middle_click())

    def test_another_button_clears_what_a_middle_press_set(self):
        widgets._menu_button_pressed(Gdk.BUTTON_MIDDLE)
        widgets._menu_button_pressed(Gdk.BUTTON_PRIMARY)
        self.assertFalse(widgets.take_middle_click())

    def test_a_key_pressed_in_a_menu_clears_a_middle_press(self):
        """A middle press on an entry that does nothing is taken by no
        action: the entry picked next with the keys is no middle click.
        """
        widgets.watch_menu_clicks(self.menubar)
        popover = self._popovers()[0]
        keys, = [controller for controller in popover.observe_controllers()
                 if isinstance(controller, widgets._MenuKeyWatch)]
        widgets._menu_button_pressed(Gdk.BUTTON_MIDDLE)
        keys.emit('key-pressed', Gdk.KEY_Return, 36, 0)
        self.assertFalse(widgets.take_middle_click())

    def test_the_right_button_is_not_the_middle_one(self):
        widgets._menu_button_pressed(Gdk.BUTTON_SECONDARY)
        self.assertFalse(widgets.take_middle_click())


class MenuKeyTest(MComixTest):

    """The keys that ask a widget for its context menu.

    A GTK3 widget was told by its popup-menu signal, which GTK emitted
    for the menu key and for Shift+F10 alike.  A GTK4 widget hears the
    keys itself, and the port heard only one of them.
    """

    def test_the_menu_key_asks_for_the_menu(self):
        self.assertTrue(widgets.menu_key(Gdk.KEY_Menu,
                                         Gdk.ModifierType(0)))

    def test_shift_and_f10_ask_for_the_menu(self):
        self.assertTrue(widgets.menu_key(Gdk.KEY_F10,
                                         Gdk.ModifierType.SHIFT_MASK))

    def test_f10_on_its_own_does_not(self):
        # F10 alone opens the menu bar, which is GTK's to answer.
        self.assertFalse(widgets.menu_key(Gdk.KEY_F10,
                                          Gdk.ModifierType(0)))

    def test_another_modifier_with_either_key_does_not(self):
        for keyval in (Gdk.KEY_Menu, Gdk.KEY_F10):
            self.assertFalse(widgets.menu_key(
                keyval, Gdk.ModifierType.CONTROL_MASK
                | Gdk.ModifierType.SHIFT_MASK))

    def test_a_lock_key_is_not_a_modifier_here(self):
        # Caps Lock and the pointer buttons are not part of what an
        # accelerator is compared on, and must not hide the shortcut.
        self.assertTrue(widgets.menu_key(
            Gdk.KEY_F10,
            Gdk.ModifierType.SHIFT_MASK | Gdk.ModifierType.LOCK_MASK))


class ListKeyTest(MComixTest):

    """The keys the editor's lists and the library's collections answer
    to, each calling the one thing it asks for."""

    def _pressed(self, keyval, state=Gdk.ModifierType(0)):
        called = []
        handled = widgets.list_key(
            keyval, state, *(lambda name=name: called.append(name)
                             for name in ('remove', 'rename', 'popup')))
        return handled, called

    def test_each_key_calls_its_own(self):
        shift = Gdk.ModifierType.SHIFT_MASK
        for keyval, state, wanted in (
                (Gdk.KEY_Delete, Gdk.ModifierType(0), 'remove'),
                (Gdk.KEY_KP_Delete, Gdk.ModifierType(0), 'remove'),
                (Gdk.KEY_F2, Gdk.ModifierType(0), 'rename'),
                (Gdk.KEY_Menu, Gdk.ModifierType(0), 'popup'),
                (Gdk.KEY_F10, shift, 'popup')):
            with self.subTest(Gdk.keyval_name(keyval)):
                self.assertEqual((True, [wanted]),
                                 self._pressed(keyval, state))

    def test_any_other_key_is_left_to_the_widget(self):
        for keyval in (Gdk.KEY_F10, Gdk.KEY_BackSpace, Gdk.KEY_a):
            with self.subTest(Gdk.keyval_name(keyval)):
                self.assertEqual((False, []), self._pressed(keyval))


class TimerTest(MComixTest):

    """Timer, the one wait at a time that the delayed hides share."""

    def setUp(self):
        super().setUp()
        self.done = []
        self.timer = widgets.Timer(lambda: self.done.append(True))
        self.addCleanup(self.timer.stop)

    def _done_within(self, seconds):
        """Whether the timer has done its work <seconds> from now:
        pump() returns at once while a wait is not due yet."""
        return wait_for(lambda: self.done, seconds)

    def test_what_it_waits_for_is_done_once(self):
        self.timer.start(10)
        self.assertTrue(self.timer.running)
        self.assertTrue(self._done_within(5))
        self.assertFalse(self.timer.running)
        self.done.clear()
        self.assertFalse(self._done_within(0.1))

    def test_starting_again_counts_from_then(self):
        """The first wait is dropped, not left to run out beside the
        second."""
        self.timer.start(10)
        self.timer.start(60000)
        self.assertFalse(self._done_within(0.1))
        self.assertTrue(self.timer.running)

    def test_a_wait_stopped_does_nothing(self):
        self.timer.start(10)
        self.timer.stop()
        self.assertFalse(self.timer.running)
        self.assertFalse(self._done_within(0.1))

    def test_no_delay_starts_no_wait(self):
        """"pointer hide delay" at 0 keeps the pointer: nothing hides."""
        self.timer.start(10)
        self.timer.start(0)
        self.assertFalse(self.timer.running)
        self.assertFalse(self._done_within(0.1))

# vim: expandtab:sw=4:ts=4

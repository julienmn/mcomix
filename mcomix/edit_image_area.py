"""edit_image_area.py - The area of the editing archive window that displays images."""

import os
import weakref
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk

from mcomix import log
from mcomix import widgets
from mcomix import image_tools
from mcomix import preview
from mcomix import i18n
from mcomix import thumbnail_list
from mcomix import thumbnail_tools
from mcomix.i18n import _

from collections.abc import Iterable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mcomix import edit_dialog as edit_dialog_module
    from mcomix import main


#: The name a picture pasted into the editor is given; the page is
#: named after the book when the archive is written.
_PASTED_NAME = 'pasted.png'


class _ImageArea(Gtk.ScrolledWindow, widgets.Releasable):

    """The area used for displaying and handling image files."""

    def __init__(self, edit_dialog: "edit_dialog_module._EditArchiveDialog",
                 window: "main.MainWindow") -> None:
        super().__init__()

        self._window = window
        self._editor = weakref.ref(edit_dialog)

        # As every other preview in MComix, as large as this screen
        # wants it.
        self._thumbnail_size = preview.scaled(128, self)
        # Made with the screen's pixels and drawn at the window's, on the
        # main window's screen: the editor opens over it, and is put
        # away before a move to another screen would matter.
        self._made_size = round(self._thumbnail_size * window.device_scale())

        # An entry's uid is the full path to its image, which is what
        # the thumbnailer takes; its tooltip is the basename.
        self._grid = thumbnail_list.ThumbnailGridView()
        self._grid.generate_thumbnail = self._generate_thumbnail
        self._grid.set_thumbnail_size(self._thumbnail_size)
        self._grid.device_scale = window.device_scale()
        self._grid.set_reorderable(True)
        self._grid.about_to_reorder = lambda: self._edit_dialog.record_change()
        # Pages dragged to another MComix's editor, or a file manager,
        # are copied there, or moved with SHIFT held; pages and pictures
        # dropped from them are added.
        self._grid.files_to_drag = self._files_to_drag
        self._grid.files_drag_ended = self._files_drag_ended
        #: The entries the drag under way carries, and the copies of
        #: their files it offers.
        self._dragged: list[thumbnail_list.ThumbnailItem] = []
        self._drag_copies: list[str] = []
        self._grid.accept_dropped_files(self._files_dropped)
        clicks = Gtk.GestureClick()
        clicks.set_button(3)
        clicks.connect('pressed', self._button_press)
        self._grid.add_controller(clicks)

        keys = Gtk.EventControllerKey()
        keys.connect('key-pressed', self._key_press)
        self._grid.add_controller(keys)
        self.set_child(self._grid)

        self._thumbnailer = thumbnail_tools.Thumbnailer(store_on_disk=False,
                                                        size=(self._made_size,
                                                              self._made_size))

        self._window.imagehandler.page_available += self._on_page_available

        self._popup_menu = self._create_popup_menu()

    def release(self) -> None:
        """Take the image area actions out, once the window is closed.

        GTK holds an inserted action group, and each action holds a
        handler that is a method of this area: a cycle through C that
        Python's collector cannot see, which kept the area - and the
        thumbnails it shows - alive after the window had gone.
        """
        self.insert_action_group('imagearea', None)
        # And the grid: it holds a method of this area in turn, which
        # makes another such cycle for as long as the area is its parent.
        self.set_child(None)

    @property
    def _edit_dialog(self) -> "edit_dialog_module._EditArchiveDialog":
        """The editor this area is part of.

        Held weakly: GTK holds the area for as long as the editor's
        widgets stand, which is for good once the editor is closed, and
        a plain reference would then keep the editor, and every page it
        shows, alive with it.
        """
        editor = self._editor()
        assert editor is not None, 'the editor is gone'
        return editor

    def _create_popup_menu(self) -> Gtk.PopoverMenu:
        """Build the right-click menu for the page list.

        Selecting every page, undoing and redoing were the keyboard's
        alone - Ctrl+A is Gtk.GridView's own binding and Ctrl+Z and
        Ctrl+Y the dialog's - and this menu is the only place the editor
        has to name them, so nothing said they were there.
        """
        actions = Gio.SimpleActionGroup()
        for name, activated in (('rename', self._rename_page),
                                ('save', self._save_page),
                                ('copy', self._copy_pages),
                                ('paste', self._paste),
                                ('remove', self._remove_pages),
                                ('select-all', self._select_all),
                                ('undo', self._undo),
                                ('redo', self._redo)):
            action = Gio.SimpleAction.new(name, None)
            action.connect('activate', activated)
            actions.add_action(action)
        self.insert_action_group('imagearea', actions)

        model = Gio.Menu()
        pages = Gio.Menu()
        pages.append(_('Re_name page...'), 'imagearea.rename')
        pages.append(_('_Save page as...'), 'imagearea.save')
        pages.append(_('_Copy pages'), 'imagearea.copy')
        pages.append(_('_Paste'), 'imagearea.paste')
        pages.append(_('Remove from archive'), 'imagearea.remove')
        pages.append(_('Select _All'), 'imagearea.select-all')
        model.append_section(None, pages)
        history = Gio.Menu()
        history.append(_('_Undo'), 'imagearea.undo')
        history.append(_('_Redo'), 'imagearea.redo')
        model.append_section(None, history)
        return widgets.context_menu(model)

    def _save_page(self, *args: object) -> None:
        """Ask where to save a copy of the page that is selected, as
        Save page as does in the main window: one page, as for a rename,
        the one the menu was opened over.  A page imported from disk is
        saved from where it lies."""
        items = self._grid.get_selected_items()
        if len(items) != 1:
            return
        path = items[0].uid
        assert isinstance(path, str)
        self._window.file_actions.save_page_as(path, self._edit_dialog)

    def _rename_page(self, *args: object) -> None:
        """Ask what to call the page that is selected.

        One page: a name belongs to one file, and a menu opened over a
        page selects it, so the one under the pointer is the one meant.
        The window's own rename is what does it, since the name it
        gives is the name this editor writes the page under as well.
        """
        items = self._grid.get_selected_items()
        if len(items) != 1:
            return
        path = items[0].uid
        assert isinstance(path, str)
        pages = self._window.imagehandler.get_image_files()
        if path not in pages:
            return
        page = pages.index(path) + 1
        self._window.file_actions.rename_page_dialog(
            page, self._edit_dialog, lambda: self._rename_done(items[0], page))

    def _rename_done(self, item: thumbnail_list.ThumbnailItem,
                     page: int) -> None:
        """Show the name the page has been given on its thumbnail."""
        item.tooltip = i18n.to_unicode(
            self._window.file_actions.page_name(page))
        self._grid.refresh_item(item)

    def _select_all(self, *args: object) -> None:
        self._grid.select_all()

    def _undo(self, *args: object) -> None:
        self._edit_dialog.undo()

    def _redo(self, *args: object) -> None:
        self._edit_dialog.redo()

    def fetch_images(self) -> None:
        """Load all the images in the archive or directory."""
        items = []
        for page in range(1, self._window.imagehandler.get_number_of_pages() + 1):
            path = self._window.imagehandler.get_path_to_page(page)
            # The page count is read once and the paths one at a time,
            # so a book that is closed in between - which empties the
            # list both of them answer from - leaves pages with no path
            # at all.  There is nothing to show for one of those.
            if path is not None:
                items.append(self._item_for(path))
        self._grid.set_items(items)

    @staticmethod
    def _item_for(path: str) -> thumbnail_list.ThumbnailItem:
        name = i18n.to_unicode(os.path.basename(path))
        return thumbnail_list.ThumbnailItem(path, tooltip=name)

    def _generate_thumbnail(self, uid: str) -> "GdkPixbuf.Pixbuf | None":
        assert isinstance(uid, str)
        path = uid
        try:
            if not self._window.filehandler.file_is_available(path):
                return None
        except KeyError:
            # Not a page from the current archive, ignore.
            pass
        pixbuf = self._thumbnailer.thumbnail(path)
        if pixbuf is not None:
            pixbuf = image_tools.turned_as_shown(pixbuf, path)
        if pixbuf is None:
            pixbuf = image_tools.missing_image_icon(self._made_size,
                                                    self._made_size)
        return pixbuf

    def add_extra_image(self, path: str, position: int | None = None) -> None:
        """Add an imported image (at <path>) to the end of the image
        list, or before the page at <position>."""
        if position is None:
            self._grid.append_item(self._item_for(path))
        else:
            self._grid.insert_item(position, self._item_for(path))

    def _files_to_drag(self, position: int) -> list[str]:
        """The files a drag from the page at <position> offers another
        program: every page selected, where it is one of them, or that
        page alone.  A page not unpacked yet is left out: there is no
        file to copy until there is.

        Each is a link to the page's file, or a copy of it, that the
        book keeps until it closes: a file manager that moves the file
        it is given takes that, and leaves the page's own file to the
        book, which the editor may still have to write or put back.
        """
        if self._grid.selection.is_selected(position):
            items = self._grid.get_selected_items()
        else:
            item = self._grid.get_item(position)
            items = [item] if item is not None else []
        self._dragged, self._drag_copies = self._copies_of(items)
        return self._drag_copies

    def _copies_of(self, items: list[thumbnail_list.ThumbnailItem]
                   ) -> tuple[list[thumbnail_list.ThumbnailItem], list[str]]:
        """The entries of <items> whose files are there, and a link to
        each file or a copy of it (FileHandler.keep_copy())."""
        paths: list[str] = []
        dragged = []
        for item in items:
            path = item.uid
            assert isinstance(path, str)
            try:
                ready = self._window.filehandler.file_is_available(path)
            except KeyError:
                # Imported: a file of its own, there or not.
                ready = os.path.isfile(path)
            if not ready:
                continue
            try:
                paths.append(self._window.filehandler.keep_copy(
                    path, link=True))
            except OSError as error:
                log.warning(_('! Could not read %s'), path)
                log.debug('%s', error)
                continue
            dragged.append(item)
        return dragged, paths

    def _copy_pages(self, *args: object) -> None:
        """Put the pages selected on the clipboard, as files for another
        MComix's editor or a file manager to paste: links to them, or
        copies, as a drag offers."""
        items, paths = self._copies_of(self._grid.get_selected_items())
        if not paths:
            return
        widgets.display().get_clipboard().set_content(
            Gdk.ContentProvider.new_for_value(Gdk.FileList.new_from_list(
                [Gio.File.new_for_path(path) for path in paths])))

    def _paste(self, *args: object) -> None:
        """Add the files on the clipboard, or the picture, after the
        last page selected, or at the end where none is."""
        selected = self._grid.get_selected_positions()
        position = max(selected) + 1 if selected \
            else self._grid.model.get_n_items()
        clipboard = widgets.display().get_clipboard()
        formats = clipboard.get_formats()
        if formats.contain_gtype(Gdk.FileList):
            clipboard.read_value_async(Gdk.FileList, GLib.PRIORITY_DEFAULT,
                                       None, self._files_pasted, position)
        elif formats.contain_gtype(Gdk.Texture):
            clipboard.read_texture_async(None, self._picture_pasted, position)

    def _files_pasted(self, clipboard: Gdk.Clipboard,
                      result: Gio.AsyncResult, position: int) -> None:
        try:
            files = clipboard.read_value_finish(result)
        except GLib.Error as error:
            log.debug('Nothing pasted: %s', error.message)
            return
        if self._editor() is None or not isinstance(files, Gdk.FileList):
            return
        paths = [path for path in
                 (pasted.get_path() for pasted in files.get_files())
                 if path is not None]
        if paths:
            self._edit_dialog.import_dropped(paths, position)

    def _picture_pasted(self, clipboard: Gdk.Clipboard,
                        result: Gio.AsyncResult, position: int) -> None:
        """A picture copied as one, such as a page MComix's own Copy page
        put there, goes in as a PNG of its own."""
        try:
            texture = clipboard.read_texture_finish(result)
        except GLib.Error as error:
            log.debug('Nothing pasted: %s', error.message)
            return
        if self._editor() is None or texture is None:
            return
        try:
            path = self._window.filehandler.kept_path(_PASTED_NAME)
        except OSError as error:
            log.warning('%s', error)
            return
        if texture.save_to_png(path):
            self._edit_dialog.import_kept([path], position)

    def _files_drag_ended(self, moved: bool, reordered: bool) -> None:
        """Take the pages out that another program moved away, with an
        undo; and after a reordering, drop the copies of their files
        that nothing was given.  Any other drag leaves its copies to the
        book, for a program that copies a file after its drop."""
        dragged, copies = self._dragged, self._drag_copies
        self._dragged, self._drag_copies = [], []
        if reordered:
            self._window.filehandler.forget_copies(copies)
        if not moved or not dragged:
            return
        positions = [position for position, item
                     in enumerate(self._grid.each_item())
                     if any(item is gone for gone in dragged)]
        if positions:
            self._edit_dialog.record_change()
            self._grid.remove_positions(positions)

    def _files_dropped(self, paths: list[str], position: int) -> bool:
        return self._edit_dialog.import_dropped(paths, position)

    def get_file_listing(self) -> list[str]:
        """Return a list with the full paths to all the images, in order."""
        return [item.uid for item in self._grid.each_item()]

    def selected_paths(self) -> list[str]:
        """The file of every page picked out here, in the order shown."""
        return [item.uid for item in self._grid.get_selected_items()]

    def select_paths(self, paths: "Iterable[str]") -> None:
        """Pick out the pages whose files are <paths>, and no others."""
        wanted = set(paths)
        self._grid.select_positions(
            position for position, item in enumerate(self._grid.each_item())
            if item.uid in wanted)

    def snapshot(self) -> list[thumbnail_list.ThumbnailItem]:
        """The entries as they stand, for the dialog's undo.

        The entries themselves rather than their paths: an entry carries
        the thumbnail that was made for it, so putting one back does not
        make it again.
        """
        return list(self._grid.each_item())

    def restore(self, items: list[thumbnail_list.ThumbnailItem]) -> None:
        """Show <items>, from a snapshot(), and nothing else."""
        self._grid.set_items(items)

    def _remove_pages(self, *args: object) -> None:
        """Remove the currently selected pages from the list."""
        positions = self._grid.get_selected_positions()
        if not positions:
            return
        self._edit_dialog.record_change()
        self._grid.remove_positions(positions)

    def _button_press(self, gesture: Gtk.GestureClick, n_press: int,
                      x: float, y: float) -> None:
        """Handle mouse button presses on the thumbnail area."""
        position = self._grid.position_at(x, y)
        if position < 0:
            return

        if position not in self._grid.get_selected_positions():
            # With the focus, which a right click leaves where it was:
            # the arrow keys after the menu went on from the page
            # clicked before.
            self._grid.select_and_focus(position)

        widgets.popup_at(self._popup_menu, self._grid, x, y)

    def _key_press(self, controller: Gtk.EventControllerKey, keyval: int,
                   keycode: int, state: Gdk.ModifierType) -> bool:
        """Handle key presses on the thumbnail area.

        F2 is the rename the list's own menu offers: one page, the one
        selected.  The menu names what the keyboard can do with the
        pages, and was reachable with the pointer alone; from the
        keyboard it opens at the corner of the view, which has no
        position of its own to open at.  CTRL+C and CTRL+V copy and
        paste pages, as the menu's Copy and Paste do.
        """
        if state & Gdk.ModifierType.CONTROL_MASK and not state & (
                Gdk.ModifierType.SHIFT_MASK | Gdk.ModifierType.ALT_MASK):
            key = Gdk.keyval_to_lower(keyval)
            if key == Gdk.KEY_c:
                self._copy_pages()
                return Gdk.EVENT_STOP
            if key == Gdk.KEY_v:
                self._paste()
                return Gdk.EVENT_STOP
        if widgets.list_key(
                keyval, state, self._remove_pages, self._rename_page,
                lambda: widgets.popup_at(self._popup_menu, self._grid, 0, 0)):
            return Gdk.EVENT_STOP
        return Gdk.EVENT_PROPAGATE

    # The pages are reordered by dragging. Gtk.IconView did that for
    # itself; a Gtk.GridView does not, so every cell carries a drag
    # source and a drop target of its own. See ThumbnailGridView.

    def cleanup(self) -> None:
        """Stop making thumbnails, stop listening for pages, and drop
        the entries.

        A page extracted after the editor has closed would otherwise
        reach _on_page_available(), whose refresh clears the flag
        stop_update() sets and puts the worker thread back to work for a
        dialog that is gone; a refresh still to come is dropped by the
        grid's stop_update() itself.

        Nothing here goes by itself, because a closed editor is never
        collected: GTK 4 no longer disposes the widgets of a destroyed
        window, and the Python handlers they hold keep the dialog alive.
        callback.CallbackList's weak reference to this area never dies,
        and the entries, each with its thumbnail, would stay with it:
        every editor opened would keep a thumbnail of every page it had
        shown.
        """
        self._window.imagehandler.page_available -= self._on_page_available
        self._grid.clear()

    def _on_page_available(self, page: int) -> None:
        """ Called whenever a new page is ready for display. """
        self._grid.refresh_soon()

# vim: expandtab:sw=4:ts=4

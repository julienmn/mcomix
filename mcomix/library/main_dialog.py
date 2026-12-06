"""main_dialog.py - The library window itself.

The window that holds the other three areas of the library - the
collection tree, the grid of covers and the control strip - in a grid,
and owns the backend they all read through.  It is also what adds books
to the library, through the progress dialog, and what opens one in the
main window.
"""

import os
from gi.repository import Gdk, Gio, GLib, Gtk, Pango

from mcomix.preferences import prefs
from mcomix import bookmark_backend
from mcomix import constants
from mcomix import file_actions
from mcomix import i18n
from mcomix import page_marks
from mcomix import page_rotations
from mcomix import reading_directions
from mcomix import tools
from mcomix import file_chooser_library_dialog
from mcomix import status
from mcomix import widgets
from mcomix.library import backend as library_backend
from mcomix.library import backend_types
from mcomix.library import folder_watcher
from mcomix.library import book_area as library_book_area
from mcomix.library import collection_area as library_collection_area
from mcomix.library import control_area as library_control_area
from mcomix.library import add_progress_dialog as library_add_progress_dialog
from mcomix.i18n import _

from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mcomix import file_handler as file_handler_module
    from mcomix import main

_dialog: "_LibraryDialog | None" = None


class _LibraryDialog(Gtk.Window):

    """The library window, and the backend the areas in it read through.

    Opening one opens the library database: LibraryBackend() hands out
    the one connection there is, and close() closes it again.
    """

    def __init__(self, window: "main.MainWindow",
                 file_handler: "file_handler_module.FileHandler") -> None:
        super().__init__()
        widgets.drop_focus_when_closed(self)

        self.main_window = window
        #: The window the covers' questions are asked over.
        self.window: Gtk.Window = self
        #: The covers are managed here: dragged between collections,
        #: added to, searched.  Not so where the main window shows them.
        self.manages = True

        self.set_default_size(prefs['lib window width'],
                              prefs['lib window height'])
        self.set_title(_('Library'))
        self.connect('close-request', self.close)

        keys = Gtk.EventControllerKey()
        keys.connect('key-pressed', self._key_press_event)
        self.add_controller(keys)
        # As every MComix dialog does: GTK never disposes a closed
        # window's widgets, and what they hold would keep this one alive.
        self.connect_after('unrealize', widgets.release)

        self.filter_string: str | None = None
        #: The reading state the covers are narrowed to, beside the search.
        self.read_state = backend_types.ReadState.ANY
        self._file_handler = file_handler
        # Gtk.Statusbar is deprecated as of GTK 4.10; the one message this
        # ever shows is a label's worth.
        self._statusbar = Gtk.Label()
        self._statusbar.set_xalign(0)
        # One line, as a status bar's: a message that names a long
        # folder is cut short, not let widen the window past the
        # screen, and is whole in the tooltip.
        self._statusbar.set_ellipsize(Pango.EllipsizeMode.END)
        self.backend = library_backend.LibraryBackend()
        self.book_area = library_book_area._BookArea(self)
        self.control_area = library_control_area._ControlArea(self)
        self.collection_area = library_collection_area._CollectionArea(self)

        self.backend.watchlist.files_found += self._follow_moved
        self.backend.watchlist.new_files_found += self._new_files_found
        self.backend.watchlist.scan_finished += self._scan_finished
        #: The files of the scan reporting that _follow_moved() took for
        #: books moved there, which are not new.
        self._followed: set[str] = set()
        #: How many scans are walking the watch list right now.  The
        #: watch list dialog can start one while the one the library
        #: opened with is still running, and the pointer goes back to
        #: normal when the last of them is over, not the first.
        self._scans_running = 0
        #: Watches the watched folders while the window is open.
        self._watcher = folder_watcher.FolderWatcher(self.scan_for_new_files)
        # Whichever way the window goes: close() stops it too, but
        # _close_dialog() destroys the window without close(), and a
        # monitor left running would scan a closed database.  GTK 4
        # emits 'destroy' only when the window is disposed, which the
        # watcher's own references put off; destroying it unrealizes it
        # at once.
        self.connect('unrealize', self._stop_watching)
        self.watch_folders()

        grid = Gtk.Grid()
        for child, column, row, width, height, hexpand, vexpand in (
                (self.collection_area, 0, 0, 1, 1, False, True),
                (self.book_area,       1, 0, 1, 1, True,  True),
                (self.control_area,    0, 1, 2, 1, True,  False),
        ):
            child.set_hexpand(hexpand)
            child.set_vexpand(vexpand)
            grid.attach(child, column, row, width, height)

        if prefs['show statusbar']:
            self._statusbar.set_hexpand(False)
            self._statusbar.set_vexpand(False)
            grid.attach(self._statusbar, 0, 2, 2, 1)

        self.set_child(grid)
        self.book_area.select_open_book()
        self.set_visible(True)
        self.present()

    def open_book(self, books: Sequence[int],
                  keep_library_open: bool = False,
                  among_shown: bool = True) -> None:
        """Open the books whose ids are in <books>, in the main window.

        More than one is opened as a book of its own pages, in the order
        given.  One is opened among the books shown, in the order shown,
        which Next and Previous archive walk rather than its folder;
        unless <among_shown> is False, when it is opened as a book opened
        by hand is, among its folder's.  The library window hides itself
        unless <keep_library_open> says otherwise.
        """

        # get_book_path() answers None for a book that is no longer in
        # the library, which is nothing to hand the file handler.
        paths = [path for path in map(self.backend.get_book_path, books)
                 if path is not None]

        if not keep_library_open:
            self.set_visible(False)

        self.main_window.present()

        if len(paths) > 1:
            self._file_handler.open_file(paths)
        elif len(paths) == 1:
            self._file_handler.open_file(
                paths[0],
                listed=self.book_area.shown_paths() if among_shown else None)

    def scan_for_new_files(self) -> None:
        """ Start scanning for new files from the watch list. """

        if self.backend.watchlist.get_watchlist():
            self.set_status_message(_("Scanning for new books…"))
            self._scans_running += 1
            self.set_busy(True)
            self.backend.watchlist.scan_for_new_files()

    def watch_folders(self) -> None:
        """Watch the folders of the watch list for books arriving, as
        it now stands, where the scan at the library's opening is on;
        watch nothing where it is off.  A book copied in while the
        library is open is then added as the scan at its opening would
        have added it."""
        if prefs['scan for new books on library startup']:
            self._watcher.start([(entry.directory, entry.recursive) for entry
                                 in self.backend.watchlist.get_watchlist()])
        else:
            self._watcher.stop()

    def _stop_watching(self, *args: object) -> None:
        self._watcher.stop()

    def _scan_finished(self) -> None:
        """Bound to the watch list's scan_finished: a walk is over.

        Whether it found anything is _new_files_found()'s business; this
        is only about the pointer, which has been saying the library is
        working since the scan started and may not stop while a second
        scan is still going.
        """
        self._scans_running = max(0, self._scans_running - 1)
        if not self._scans_running:
            self.set_busy(False)

    def set_busy(self, busy: bool) -> None:
        """Show the wait pointer over the library window, or stop.

        The main window has a cursor handler, but it draws on the page
        area of that window, which a reader looking at the library is
        not looking at.  A pointer over this window is this window's to
        set, and it goes back to inheriting whatever the widget under it
        asks for rather than to a cursor of its own.
        """
        self.set_cursor(Gdk.Cursor.new_from_name('wait', None)
                        if busy else None)

    def _new_files_found(self, filelist: Sequence[str],
                         watchentry: "backend_types._WatchListEntry") -> None:
        """Called when the scan has walked <watchentry>'s folder, with
        the books found there that the library lacks.  Brings the
        library up to the folder as it stands: what moved within it is
        followed, what was deleted from it removed, what is new added.
        """

        filelist, removed = self._follow_and_remove(filelist, watchentry)
        parts = []
        if filelist:
            # A watch list entry that has been removed keeps its
            # directory but no longer names a collection, and one that
            # files its books in none names the default collection,
            # whose id is None.
            collection = watchentry.collection
            added, not_added = self.add_books(
                filelist, None if collection is None else collection.id)
            self.backend.watchlist.refused(not_added)
            # A book that could not be added is new again at the next
            # scan, and was reported as added at every one of them.
            refused = frozenset(not_added)
            filelist = [path for path in filelist if path not in refused]
        else:
            added, not_added = 0, []
        if added:
            if added == 1:
                message = _("Added new book '%(bookname)s' "
                            "from folder '%(directory)s'.")
            else:
                # Only ever two or more, but that is not one form in
                # every language: Polish says "2 nowe książki" and
                # "5 nowych książek".
                message = i18n.get_translation().ngettext(
                    "Added %(count)d new book from folder '%(directory)s'.",
                    "Added %(count)d new books from folder '%(directory)s'.",
                    added)
            parts.append(message % {
                'directory': watchentry.directory, 'count': added,
                'bookname': os.path.basename(filelist[0])})
        if not_added:
            parts.append(library_add_progress_dialog.not_added_message(
                not_added))
        if not parts:
            parts.append(_("No new books found in folder '%s'.")
                         % watchentry.directory)
        if removed:
            parts.append(i18n.get_translation().ngettext(
                'Removed %d book from the library.',
                'Removed %d books from the library.',
                removed) % removed)
        self.set_status_message(' '.join(parts))

    def _follow_moved(self, filelist: Sequence[str]) -> None:
        """Follow the books moved to <filelist>, the files a scan found
        new in every watched folder, from wherever the library had them.

        A book whose file is missing, and whose name and size one file
        found has and no other missing book or found file has, was
        moved: from one watched folder to another, or from a drive to
        another.  Taken out of its folder and added again where it went,
        it lost its collections, bookmarks and the page it was left at;
        and while its old folder was empty, the library kept it as on a
        drive not connected, beside the book added anew.
        """
        self._followed = set()
        found: dict[tuple[str, int], list[str]] = {}
        for path in filelist:
            try:
                size = os.path.getsize(path)
            except OSError:
                continue
            found.setdefault((os.path.basename(path), size), []).append(path)
        # One transaction for the lot, as in _follow_and_remove().
        with self.backend.transaction():
            for (name, size), targets in found.items():
                if len(targets) != 1 \
                        or self.backend.get_book_by_path(targets[0]):
                    continue
                books = self.backend.books_missing_named(name, size)
                if len(books) == 1:
                    file_actions.follow_book(books[0][1], targets[0])
                    self._followed.add(targets[0])

    def _follow_and_remove(
            self, filelist: Sequence[str],
            watchentry: "backend_types._WatchListEntry"
    ) -> tuple[list[str], int]:
        """Take out of the library the books gone from <watchentry>'s
        folder, and say which of <filelist>, the books found there that
        the library lacks, are still new, and how many were removed.

        A book missing whose name and size one found has, and no other
        missing or found book has, was moved or renamed within the
        folder: it follows, and keeps its collections, cover, bookmarks
        and the page it was left at.  Of the others, those that may be
        on a drive not connected are kept (books_missing_from()).
        """
        # Taken already for a book moved there from elsewhere.
        filelist = [path for path in filelist if path not in self._followed]
        missing = self.backend.books_missing_from(watchentry.directory,
                                                  watchentry.recursive)
        if not missing:
            return list(filelist), 0
        found: dict[tuple[str, int], list[str]] = {}
        for path in filelist:
            try:
                size = os.path.getsize(path)
            except OSError:
                continue
            found.setdefault((os.path.basename(path), size), []).append(path)
        alike: dict[tuple[str, int], list[tuple[int, str, bool]]] = {}
        for book, path, size, gone in missing:
            alike.setdefault((os.path.basename(path), size), []).append(
                (book, path, gone))
        followed: set[str] = set()
        removing: list[int] = []
        # One transaction for the lot.  The connection commits every
        # statement by itself otherwise, and a folder of books moved
        # within the watched one follows a book at a time: 2,000 books
        # took 16.9 s, nearly all of it in fsync, against 52 ms this way.
        with self.backend.transaction():
            for key, books in alike.items():
                targets = found.get(key, [])
                if len(books) == 1 and len(targets) == 1:
                    file_actions.follow_book(books[0][1], targets[0])
                    followed.add(targets[0])
                else:
                    removing.extend(book for book, path, gone in books
                                    if gone)
            for book in removing:
                self.backend.remove_book(book)
        if removing:
            GLib.idle_add(self.book_area.display_covers,
                          self.collection_area.get_current_collection())
        return ([path for path in filelist if path not in followed],
                len(removing))

    def set_status_message(self, message: str) -> None:
        """Set a specific message on the statusbar, replacing whatever was
        there earlier.
        """
        message = i18n.to_unicode(message)
        self._statusbar.set_text(' ' * status.Statusbar.SPACING + message)
        self._statusbar.set_tooltip_text(message or None)

    def close(self, *args: object) -> None:
        """Close the library and do required cleanup tasks."""
        if self.get_width() and self.get_height():
            prefs['lib window width'] = self.get_width()
            prefs['lib window height'] = self.get_height()
        self._watcher.stop()
        self.backend.watchlist.files_found -= self._follow_moved
        self.backend.watchlist.new_files_found -= self._new_files_found
        self.backend.watchlist.scan_finished -= self._scan_finished
        self.book_area.close()
        file_chooser_library_dialog.close_library_filechooser_dialog()
        _close_dialog()

    def add_books(self, paths: Sequence[str],
                  collection: int | None = None) -> tuple[int, list[str]]:
        """Add the books at <paths> to the library, and file them in
        <collection>.  Say how many were added, and which of <paths>
        could not be.

        None files them in no collection, and so do the collections a
        book is not filed in by hand: "All books", which holds every
        book anyway, "Recent", which holds the books that have been
        read, and "Bookmarks", which holds those a bookmark is in.
        """
        if collection in constants.COLLECTIONS_BUILT_IN:
            collection = None
        adding = library_add_progress_dialog._AddLibraryProgressDialog(
            self, paths, collection)
        return adding.added, adding.not_added

    def relocate_books(self, old_folder: str, new_folder: str) -> int:
        """Follow the books of <old_folder>, which was moved or renamed
        outside MComix, to <new_folder>, and say how many of the
        library's that was, here and in the status bar.

        Everything that names a book by its path follows: the library,
        with the folders it watches and the covers it keeps, the
        bookmarks, the marks and turns given to pages, and the
        direction a book was set to read in.  The last four need not be
        of a book the library holds.
        """
        moved = self.backend.relocate(old_folder, new_folder)
        bookmark_backend.BookmarksStore.relocate(old_folder, new_folder)
        page_marks.relocate(old_folder, new_folder)
        page_rotations.relocate(old_folder, new_folder)
        reading_directions.relocate(old_folder, new_folder)
        self.set_status_message(_('Books relocated: %d') % moved)
        if moved:
            GLib.idle_add(self.book_area.display_covers,
                          self.collection_area.get_current_collection())
        return moved

    def _key_press_event(self, controller: Gtk.EventControllerKey,
                         keyval: int, keycode: int,
                         state: Gdk.ModifierType) -> bool:
        """Escape hides the library; CTRL+W closes it, as the window's
        close button does; CTRL+F goes to the search field.  In a search
        field that holds text, Escape empties it first, as a search
        field does elsewhere."""

        if keyval == Gdk.KEY_Escape:
            focus = self.get_focus()
            entry = self.control_area.search_entry
            if focus is not None and (focus is entry or focus.is_ancestor(entry)) \
                    and self.control_area.clear_search():
                return Gdk.EVENT_STOP
            self.set_visible(False)
            return Gdk.EVENT_STOP
        if state & Gdk.ModifierType.CONTROL_MASK:
            key = Gdk.keyval_to_lower(keyval)
            if key == Gdk.KEY_w:
                self.close()
                return Gdk.EVENT_STOP
            if key == Gdk.KEY_f:
                self.control_area.search_entry.grab_focus()
                return Gdk.EVENT_STOP
        return Gdk.EVENT_PROPAGATE


def get_dialog() -> "_LibraryDialog | None":
    """The library window, while there is one.

    It is there from the time it is opened until it is closed; hidden
    with Escape, it is still there, and opening it shows it again.
    """
    return _dialog


def open_dialog(action: Gio.SimpleAction, window: "main.MainWindow") -> None:
    """ Shows the library window. """
    global _dialog

    if _dialog is None:
        _dialog = _LibraryDialog(window, window.filehandler)
    else:
        _dialog.book_area.select_open_book()
        _dialog.present()

    if prefs['scan for new books on library startup']:
        _dialog.scan_for_new_files()


def _close_dialog(*args: object) -> None:
    global _dialog

    if _dialog is not None:
        _dialog.destroy()
        _dialog = None
        tools.garbage_collect()

# vim: expandtab:sw=4:ts=4

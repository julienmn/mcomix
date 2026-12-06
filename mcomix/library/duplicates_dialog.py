"""duplicates_dialog.py - "Find duplicates...", in the library.

Looks for copies among the books the library shows - the whole library
under "All books", or a collection, or what a search found - and lists
them in groups, each with how sure it is that they are copies.

The books are read first, a few pages each (mcomix.library.fingerprint),
which in a large library takes minutes: what was read is kept in the
library, so that the next search reads only the books added or changed
since.  How far it is shows in a bar, and Stop ends the reading and
compares what was read; closing the window ends the comparing too.

Each book is shown with its cover, name, folder, size, pages and the
size of its first page.  In each group one copy is marked to keep - the
one of most pages, then of the largest pages, then the smallest file -
and the others are ticked, which the reader may change.  The books
ticked are then selected in the library, where every command for books
selected is at hand, or removed from it; a book is opened by activating
its row.  What a group's books are is left to the reader to see: none
is removed, let alone deleted, without being asked for.

Where asked for, the books whose covers alone look the same are listed
too, joined to the groups of their copies, none of them ticked: another
volume behind the same picture as likely as a copy whose pages after
the cover were taken out.
"""

import os
import threading

from gi.repository import GdkPixbuf, Gio, GLib, Gtk, Pango

from mcomix import i18n
from mcomix import image_tools
from mcomix import message_dialog
from mcomix import tools
from mcomix import widgets
from mcomix.dialog import Dialog, Response
from mcomix.i18n import _
from mcomix.library import duplicates
from mcomix.library import fingerprint
from mcomix.preferences import prefs

from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mcomix.library.backend import _LibraryBackend

#: How often the progress is brought up to date, in milliseconds.
_TICK_MS = 250

#: The side of the square a cover is shrunk to fit, in pixels.
_COVER_SIDE = 64

#: How large the window opens, in pixels.
_SIZE = (560, 520)

#: What answers "Select in Library".
_SELECT = Response.ACCEPT

#: What answers "Remove from Library".
_REMOVE = Response.REJECT

#: What answers "Put All in a Collection".
_COLLECT = Response.APPLY

#: What answers "Remove and move to the trash", and "Delete
#: permanently": numbers of MComix's own, GTK's being below zero.
_TRASH = 1
_DELETE = 2

#: What the books ticked are removed with, from the "Remove" button's
#: menu: the library covers' own entries.
_REMOVALS: tuple[tuple[Callable[[], str], int], ...] = (
    (lambda: _('Remove from the _library'), _REMOVE),
    (lambda: _('_Remove and move to the trash'), _TRASH),
    (lambda: _('Delete permanently'), _DELETE))

#: What removes books (id to path) from the library with their files,
#: asking over the window given and calling back once they have left it.
_Removal = Callable[[Mapping[int, str], Gtk.Window, Callable[[], None]],
                    None]

#: What each likeness is called over its group.
_LIKENESS = {
    duplicates.Likeness.SAME_FILE: lambda: _('The same file'),
    duplicates.Likeness.SAME_PAGES: lambda: _('The same pages packed again'),
    duplicates.Likeness.SIMILAR: lambda: _('Pages that look the same'),
    duplicates.Likeness.SAME_COVER: lambda: _('Covers that look the same'),
}


class DuplicatesDialog(Dialog):

    """How far the reading of the books is, with a Stop button; the
    groups of copies once they are found."""

    stays_until_destroyed = True

    def __init__(self, parent: Gtk.Window, backend: "_LibraryBackend",
                 books: Mapping[int, str],
                 open_book: Callable[[int], None],
                 select: Callable[[list[str]], None],
                 remove: Callable[[list[int]], None],
                 trash: _Removal, delete: _Removal,
                 collected: Callable[[int], None]) -> None:
        """Look for copies among <books> (id to path), with what is
        kept in <backend>.  <open_book> opens a book by its id,
        <select> selects books in the library by their paths,
        <remove> removes books from it by their ids, <trash> and
        <delete> with their files, to the trash or for good, and
        <collected> is told the collection the books found were put
        in."""
        super().__init__(title=_('Duplicates'), transient_for=parent,
                         destroy_with_parent=True)
        self._backend = backend
        self._books = dict(books)
        self._open_book = open_book
        self._select = select
        self._remove = remove
        self._trash = trash
        self._delete = delete
        self._collected = collected
        #: Set by Stop: no other book is read.
        self._stop = threading.Event()
        #: Set as the window goes: nothing more is done at all.
        self._closing = threading.Event()
        # Written by the thread, read by the tick.
        self._done = 0
        self._total = 0
        self._comparing = False
        #: How many books are read, once the thread knows: all but the
        #: other ways in to a file through a symbolic link.
        self._searched = len(self._books)
        #: The groups found, each book with its tick, once they are.
        self._ticks: dict[int, Gtk.CheckButton] = {}
        #: The book of each row listed.
        self._row_books: dict[Gtk.ListBoxRow, int] = {}
        #: Whether each book listed is ticked to begin with: all but the
        #: copy to keep.
        self._recommended: dict[int, bool] = {}
        #: The books of each group listed, by the group's place.
        self._members: list[list[int]] = []
        #: The ticks of each group last changed by hand, by its place.
        self._by_hand: dict[int, dict[int, bool]] = {}
        #: Set while the window ticks books itself, not the reader.
        self._ticking = False
        #: The "Remove" button, once the groups are shown.
        self._removing: Gtk.MenuButton | None = None
        #: What the search found, once it has.
        self._result: duplicates.Found | None = None
        self._found: Mapping[int, fingerprint.Fingerprint] = {}
        self._covers: Mapping[int, GdkPixbuf.Pixbuf | None] = {}
        #: What the status says of a search stopped short, or nothing.
        self._stopped = ''
        #: The books gone from the library while the window was open.
        self._left: set[int] = set()
        #: "Tick Recommended" and "Untick All", and the groups listed,
        #: once there are any.
        self._ticking_buttons: Gtk.Widget | None = None
        self._listing: Gtk.Widget | None = None
        #: Whether the search is done, or stopped, and the groups shown.
        self.finished = False

        self.add_buttons(_('_Stop'), Response.CANCEL)
        self.set_default_response(Response.CANCEL)
        self.set_default_size(*_SIZE)
        widgets.set_border(self, 12)
        self.connect('response', self._response)

        self._box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._by_cover = Gtk.CheckButton.new_with_mnemonic(
            _('Also list books whose _covers alone look the same'))
        self._by_cover.set_tooltip_text(_(
            'Such books may be another volume or edition behind the same '
            'picture, so none of them is ticked.'))
        self._by_cover.set_active(prefs['duplicates by cover'])
        self._by_cover.connect('toggled', self._by_cover_toggled)
        self._box.append(self._by_cover)
        self._status = Gtk.Label(xalign=0, wrap=True,
                                 wrap_mode=Pango.WrapMode.WORD_CHAR)
        self._bar = Gtk.ProgressBar(show_text=True)
        self._box.append(self._status)
        self._box.append(self._bar)
        widgets.pack(self.get_content_area(), self._box, True, True, 0)

        self._tick = GLib.timeout_add(_TICK_MS, self._show_progress)
        self._show_progress()
        # On unrealize, not destroy: see webp_dialog.
        self.connect('unrealize', lambda dialog: dialog._close())
        self._thread = threading.Thread(target=self._run,
                                        name='duplicates')
        self._thread.start()
        self.set_visible(True)

    def _close(self) -> None:
        self._stop.set()
        self._closing.set()

    def _run(self) -> None:
        """Read the books and compare them; on the thread."""
        others = duplicates.other_ways_in(self._books)
        books = {book: path for book, path in self._books.items()
                 if book not in others}
        self._searched = len(books)
        found = fingerprint.update(
            books, self._backend.fingerprints(),
            self._backend.store_fingerprint, self._stop, self._progress,
            prefs['max threads'])
        self._comparing = True
        result = duplicates.search(found, self._digest, self._closing)
        covers = {book: self._cover(book)
                  for group in result.with_covers for book in group.books
                  if not self._closing.is_set()}
        GLib.idle_add(self._finished, result, found, covers)

    def _progress(self, done: int, total: int) -> None:
        self._done, self._total = done, total

    def _digest(self, book: int,
                made: fingerprint.Fingerprint) -> bytes | None:
        """The hash of the whole file of <book>, made and kept unless
        it was before; on the thread."""
        if made.digest is not None:
            return made.digest
        try:
            digest = fingerprint.digest(self._books[book], self._closing)
        except OSError:
            return None
        if digest is not None:
            self._backend.store_digest(book, made, digest)
        return digest

    def _cover(self, book: int) -> GdkPixbuf.Pixbuf | None:
        """The cover of <book> as small as a row shows it; on the
        thread, since it may read the book."""
        cover = self._backend.get_book_cover(book)
        if cover is None:
            return None
        return image_tools.fit_in_rectangle(cover, _COVER_SIDE, _COVER_SIDE)

    def _show_progress(self) -> bool:
        if self._comparing:
            self._status.set_text(_('Comparing the books…'))
            self._bar.pulse()
        else:
            count = self._total or len(self._books)
            self._status.set_text(i18n.get_translation().ngettext(
                'Reading %(done)d of %(count)d book',
                'Reading %(done)d of %(count)d books',
                count) % {'done': self._done, 'count': count})
            self._bar.set_fraction(self._done / count if count else 1.0)
        return GLib.SOURCE_CONTINUE

    def ticked(self) -> list[int]:
        """The books ticked, in the order they are listed."""
        return [book for book, tick in self._ticks.items()
                if tick.get_active()]

    def _response(self, dialog: Dialog, response: int) -> None:
        if response in (_SELECT, _REMOVE, _TRASH, _DELETE, _COLLECT):
            self._drop_changed()
        if response == _SELECT:
            self._select([self._books[book] for book in self.ticked()])
            self.destroy()
        elif response == _REMOVE:
            self._ask_to_remove()
        elif response in (_TRASH, _DELETE):
            self._ask_to_delete(response)
        elif response == _COLLECT:
            self._collect()
        elif self._thread.is_alive():
            self._stop.set()
            self.set_response_sensitive(Response.CANCEL, False)
        else:
            self.destroy()

    def _drop_changed(self) -> None:
        """Take out of what can be ticked the books listed whose place
        in the library changed while the window was open, as it does not
        keep the library from changing: a book removed there, or moved.
        A book's id is handed out again to the next book added, which
        would otherwise be removed in its place."""
        changed = [book for book in self._ticks
                   if self._backend.get_book_path(book) != self._books[book]]
        if changed:
            self._gone(changed)

    def _collect(self) -> None:
        """Put every book still listed, ticked or not, into the
        collection "Duplicates", made where there is none, so the copies
        can be gone through in the library after the window is closed.
        A book already in it stays there once."""
        if not self._ticks:
            return
        name = _('Duplicates')
        held = self._backend.get_collection_by_name(name)
        collection = held.id if held is not None \
            else self._backend.add_collection(name)
        if collection is None:
            return
        for book in self._ticks:
            self._backend.add_book_to_collection(book, collection)
        self._collected(collection)

    def _ask_to_remove(self) -> None:
        books = self.ticked()
        if not books:
            return
        prompt = message_dialog.MessageDialog(self, modal=True)
        prompt.set_text(
            i18n.get_translation().ngettext(
                'Remove %d book from the library?',
                'Remove %d books from the library?', len(books))
            % len(books),
            _('Their files are left where they are.'))
        prompt.add_confirmation_buttons(_('_Cancel'), Response.CANCEL,
                                        _('_Remove'), Response.OK)

        def answered(response: int) -> None:
            if response != Response.OK:
                return
            self._remove(books)
            self._gone(books)
        prompt.run_async(answered)

    def _ask_to_delete(self, response: int) -> None:
        """Remove the books ticked from the library, and their files to
        the trash or, with _DELETE, for good, asked as the covers ask."""
        books = self.ticked()
        if not books:
            return
        ask = self._trash if response == _TRASH else self._delete
        ask({book: self._books[book] for book in books}, self,
            lambda: self._gone(books))

    def _gone(self, books: Sequence[int]) -> None:
        """Take <books>, gone from the library, out of what can be
        ticked."""
        self._left.update(books)
        for book in books:
            tick = self._ticks.pop(book, None)
            row = None if tick is None else tick.get_ancestor(Gtk.ListBoxRow)
            if row is not None:
                row.set_sensitive(False)
        self._update_buttons()

    def _update_buttons(self) -> None:
        ticked = bool(self.ticked())
        self.set_response_sensitive(_SELECT, ticked)
        if self._removing is not None:
            self._removing.set_sensitive(ticked)

    def _toggled(self, book: int) -> None:
        """Keep the ticks of <book>'s group as the reader left them, for
        "Tick Recommended" to give back."""
        if not self._ticking:
            place = self._group_of(book)
            self._by_hand[place] = {
                other: self._ticks[other].get_active()
                for other in self._members[place] if other in self._ticks}
        self._update_buttons()

    def _group_of(self, book: int) -> int:
        return next(place for place, members in enumerate(self._members)
                    if book in members)

    def tick_recommended(self) -> None:
        """Tick every copy but the one to keep, except in a group whose
        ticks the reader changed: that gets back what was ticked there
        last by hand, which "Untick All" does not take away."""
        self._set_ticks(lambda place, book: self._by_hand.get(
            place, self._recommended).get(book, self._recommended[book]))

    def untick_all(self) -> None:
        self._set_ticks(lambda place, book: False)

    def _set_ticks(self, ticked: Callable[[int, int], bool]) -> None:
        self._ticking = True
        try:
            for place, members in enumerate(self._members):
                for book in members:
                    tick = self._ticks.get(book)
                    if tick is not None:
                        tick.set_active(ticked(place, book))
        finally:
            self._ticking = False
        self._update_buttons()

    def _finished(self, result: duplicates.Found,
                  found: Mapping[int, fingerprint.Fingerprint],
                  covers: Mapping[int, GdkPixbuf.Pixbuf | None]) -> bool:
        """Put the groups up in the progress' place, once the thread
        is done."""
        GLib.source_remove(self._tick)
        self._thread.join()
        self.finished = True
        self._result, self._found, self._covers = result, found, covers
        self._bar.set_visible(False)
        # Not every book left out was stopped short: one whose file is
        # gone, or damaged past reading, is left out of a whole search.
        if self._stop.is_set() and len(found) < self._searched:
            self._stopped = i18n.get_translation().ngettext(
                'Stopped with %d book not yet read.',
                'Stopped with %d books not yet read.',
                self._searched - len(found)) % (
                    self._searched - len(found))
        self._show_groups()

        stop = self.get_widget_for_response(Response.CANCEL)
        if stop is not None:
            stop.set_label(_('_Close'))
            stop.set_use_underline(True)
            self.set_response_sensitive(Response.CANCEL, True)
            if result.with_covers:
                row = stop.get_parent()
                for label, response in (
                        (_('_Select in Library'), _SELECT),
                        (_('Put All in a Collection'), _COLLECT)):
                    button = self.add_button(label, response)
                    if isinstance(row, Gtk.Box):
                        row.reorder_child_after(button, None)
                if isinstance(row, Gtk.Box):
                    self._removing = self._removal_button()
                    row.insert_child_after(
                        self._removing,
                        self.get_widget_for_response(_COLLECT))
                self._update_buttons()
        return GLib.SOURCE_REMOVE

    def _by_cover_toggled(self, button: Gtk.CheckButton) -> None:
        prefs['duplicates by cover'] = button.get_active()
        if self._result is not None:
            self._show_groups()

    def _show_groups(self) -> None:
        """List the groups found, those of books whose covers alone
        look the same too where asked for, in place of those listed
        before: the ticks start again as recommended."""
        assert self._result is not None
        groups = self._result.with_covers if self._by_cover.get_active() \
            else self._result.groups
        if not groups:
            text = _('No copies found.')
        else:
            text = i18n.get_translation().ngettext(
                '%d group of copies found.', '%d groups of copies found.',
                len(groups)) % len(groups)
        self._status.set_text(' '.join(filter(None, (text, self._stopped))))

        for shown in (self._ticking_buttons, self._listing):
            if shown is not None:
                self._box.remove(shown)
        self._ticking_buttons = self._listing = None
        self._ticks.clear()
        self._row_books.clear()
        self._recommended.clear()
        self._members.clear()
        self._by_hand.clear()
        if groups:
            self._ticking_buttons = self._tick_buttons()
            self._box.append(self._ticking_buttons)
            listed = Gtk.Box(orientation=Gtk.Orientation.VERTICAL,
                             spacing=12)
            for group in groups:
                listed.append(self._group(group, self._found, self._covers))
            self._listing = Gtk.ScrolledWindow(
                hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
            self._listing.set_child(listed)
            self._box.append(self._listing)
        self._update_buttons()

    def _tick_buttons(self) -> Gtk.Widget:
        """"Tick Recommended" and "Untick All", over the groups."""
        box = Gtk.Box(spacing=6)
        recommended = Gtk.Button.new_with_mnemonic(_('Tick _Recommended'))
        recommended.set_tooltip_text(_(
            'Tick every copy but the one to keep. A group whose ticks '
            'were changed by hand gets back the ticks given it.'))
        recommended.connect('clicked', lambda button: self.tick_recommended())
        box.append(recommended)
        none = Gtk.Button.new_with_mnemonic(_('_Untick All'))
        none.connect('clicked', lambda button: self.untick_all())
        box.append(none)
        return box

    def _removal_button(self) -> Gtk.MenuButton:
        """"Remove", whose menu removes the books ticked from the
        library, and their files with them where asked, as the entries
        of the covers' own "Remove" menu do."""
        respond = Gio.SimpleAction.new('respond', GLib.VariantType.new('i'))
        respond.connect('activate', lambda action, target:
                        self.response(target.get_int32()))
        actions = Gio.SimpleActionGroup()
        actions.add_action(respond)
        self.insert_action_group('duplicates', actions)
        menu = Gio.Menu()
        for label, response in _REMOVALS:
            menu.append_item(widgets.menu_item(
                label(), 'duplicates.respond',
                target=GLib.Variant('i', response)))
        return Gtk.MenuButton(label=_('Remove'), menu_model=menu)

    def _group(self, group: duplicates.Group,
               found: Mapping[int, fingerprint.Fingerprint],
               covers: Mapping[int, GdkPixbuf.Pixbuf | None]) -> Gtk.Widget:
        """The heading of <group> over a list of its books."""
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        heading = Gtk.Label(xalign=0)
        heading.set_markup('<b>%s</b>' % GLib.markup_escape_text(
            _LIKENESS[group.likeness]()))
        box.append(heading)
        rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        # Books whose covers alone look the same are the reader's to
        # tell apart: none is the copy to keep, none is ticked.
        alike = group.likeness != duplicates.Likeness.SAME_COVER
        kept = duplicates.to_keep(group.books, found) if alike else None
        self._members.append(list(group.books))
        for book in group.books:
            self._recommended[book] = alike and book != kept
            rows.append(self._row(book, found[book], covers.get(book),
                                  book == kept, self._recommended[book]))
        rows.connect('row-activated', self._activated)
        box.append(rows)
        return box

    def _row(self, book: int, made: fingerprint.Fingerprint,
             cover: GdkPixbuf.Pixbuf | None, kept: bool,
             ticked: bool) -> Gtk.ListBoxRow:
        """A row for <book>, marked as the one to keep where it is
        <kept>, and <ticked>; greyed out where it left the library."""
        path = self._books[book]
        line = Gtk.Box(spacing=8)
        left = book in self._left
        tick = Gtk.CheckButton(active=ticked and not left,
                               valign=Gtk.Align.CENTER)
        tick.connect('toggled', lambda button: self._toggled(book))
        if not left:
            self._ticks[book] = tick
        line.append(tick)
        picture = Gtk.Picture(can_shrink=False)
        picture.set_size_request(_COVER_SIDE, _COVER_SIDE)
        if cover is not None:
            picture.set_paintable(image_tools.pixbuf_to_texture(cover))
        line.append(picture)

        details = [i18n.get_translation().ngettext(
            '%d page', '%d pages', made.pages) % made.pages,
            tools.format_byte_size(made.size)]
        if made.samples and made.samples[0].width:
            details.append('%d × %d' % (made.samples[0].width,
                                        made.samples[0].height))
        if kept:
            details.append(_('the copy to keep'))
        text = Gtk.Label(xalign=0, hexpand=True,
                         ellipsize=Pango.EllipsizeMode.MIDDLE)
        text.set_markup('<b>%s</b>\n%s\n%s' % tuple(
            GLib.markup_escape_text(part) for part in (
                i18n.to_display_string(os.path.basename(path)),
                i18n.to_display_string(os.path.dirname(path)),
                ' · '.join(details))))
        line.append(text)
        row = Gtk.ListBoxRow(child=line, activatable=True,
                             sensitive=not left)
        self._row_books[row] = book
        return row

    def _activated(self, rows: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        self._open_book(self._row_books[row])

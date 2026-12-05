"""Joining the books the library holds twice, under two paths to one
file, as Clean up offers."""

from collections.abc import Callable
from typing import TYPE_CHECKING

from gi.repository import Gtk

from mcomix import i18n
from mcomix import message_dialog
from mcomix.dialog import Response
from mcomix.i18n import _

if TYPE_CHECKING:
    from mcomix.library import backend as library_backend


def offer_to_join(parent: Gtk.Window,
                  backend: "library_backend._LibraryBackend",
                  collection: int | None,
                  joined: Callable[[int], None]) -> None:
    """Where <collection>, or the library where it is None, holds a book
    the library holds twice, under two paths to one file, ask over
    <parent> to join each into the one stored first
    (backend.join_books()), and hand <joined> how many left.  Nothing is
    asked where there is none, and nothing done where the dialog is
    cancelled.  Clean up offers it, in the library window and over the
    main window's covers alike: such pairs are what the library kept
    before it took a link to a book for that book.

    A module of its own: the collections' module builds the sidebar's
    menu, and test_messages takes every label there for that menu's.
    """
    groups = backend.same_file_books(collection)
    if not groups:
        return
    count = sum(len(group) - 1 for group in groups)
    dialog = message_dialog.MessageDialog(parent)
    dialog.add_button(_('_Cancel'), Response.CANCEL)
    dialog.add_button(_('_Join'), Response.OK)
    dialog.set_default_response(Response.OK)
    dialog.set_text(
        _('Join books that are one file?'),
        i18n.get_translation().ngettext(
            '%d book is another path, through a link, to the file of a'
            ' book the library holds. Joining keeps the path added first,'
            ' with the collections of both and the later page read.',
            '%d books are other paths, through links, to the files of'
            ' books the library holds. Joining keeps the paths added'
            ' first, with the collections of both and the later page'
            ' read.', count) % count)

    def answered(response: int) -> None:
        if response == Response.OK:
            joined(backend.join_books(groups))

    dialog.run_async(answered)


# vim: expandtab:sw=4:ts=4

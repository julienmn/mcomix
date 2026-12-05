"""add_progress_dialog.py - What the library shows while it adds books.

A modal dialog with a progress bar and running counts, opened by
_LibraryDialog.add_books() for the whole of a batch.  The work is done
between iterations of the main loop rather than in a thread, so the Stop
button is what interrupts it.
"""

import os

from gi.repository import GLib, Gtk
from gi.repository import Pango

from mcomix.dialog import Dialog
from mcomix import archive_tools
from mcomix import i18n
from mcomix import labels
from mcomix import widgets
from mcomix.i18n import _
from mcomix.dialog import Response

from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mcomix.library import main_dialog

#: How many of the books not added the status bar names.
_NAMES_SHOWN = 3


def not_added_message(paths: Sequence[str]) -> str:
    """What the status bar says about the books at <paths>, which were
    not added: the reader is told, not only the log, and by name, since
    the book itself is what they have to look at."""
    names = ', '.join(i18n.to_display_string(os.path.basename(path))
                      for path in paths[:_NAMES_SHOWN])
    if len(paths) > _NAMES_SHOWN:
        names += ', …'
    return i18n.get_translation().ngettext(
        'Could not add %(count)d book to the library: %(names)s',
        'Could not add %(count)d books to the library: %(names)s',
        len(paths)) % {'count': len(paths), 'names': names}


class _AddLibraryProgressDialog(Dialog):

    """Dialog with a ProgressBar that adds books to the library."""

    def __init__(self, library: "main_dialog._LibraryDialog",
                 paths: Sequence[str], collection: int | None) -> None:
        """Adds the books at <paths> to the library, and also to the
        <collection>, unless it is None.
        """
        super().__init__(
            title=_('Adding books'), transient_for=library, modal=True)
        self.add_buttons(_('_Stop'), Response.CLOSE)

        self._destroy = False
        self.set_size_request(400, -1)
        self.set_resizable(False)
        widgets.set_border(self, 4)
        self.connect('response', self._response)
        self.set_default_response(Response.CLOSE)

        main_box = Gtk.Box.new(Gtk.Orientation.VERTICAL, 5)
        widgets.set_border(main_box, 6)
        widgets.pack(self.get_content_area(), main_box, False, False, 0)
        hbox = Gtk.Box.new(Gtk.Orientation.HORIZONTAL, 10)
        widgets.pack(main_box, hbox, False, False, 5)
        left_box = Gtk.Box.new(Gtk.Orientation.VERTICAL, 5)
        left_box.set_homogeneous(True)
        right_box = Gtk.Box.new(Gtk.Orientation.VERTICAL, 5)
        right_box.set_homogeneous(True)
        widgets.pack(hbox, left_box, False, False, 0)
        widgets.pack(hbox, right_box, False, False, 0)

        label = labels.BoldLabel(_('Added books:'))
        label.set_xalign(1.0)
        label.set_yalign(1.0)
        widgets.pack(left_box, label, True, True, 0)
        number_label = Gtk.Label(label='0')
        number_label.set_xalign(0)
        number_label.set_yalign(1.0)
        widgets.pack(right_box, number_label, True, True, 0)

        bar = Gtk.ProgressBar()
        widgets.pack(main_box, bar, False, False, 0)

        added_label = labels.ItalicLabel()
        added_label.set_xalign(0)
        added_label.set_width_chars(64)
        added_label.set_max_width_chars(64)
        added_label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        widgets.pack(main_box, added_label, False, False, 0)
        self.set_visible(True)

        total_paths = len(paths)
        total_added = 0
        #: How many of the books were added, and which could not be:
        #: what the caller says about the batch has to agree with the
        #: status bar's account of it.
        self.added = 0
        self.not_added: list[str] = []

        # One transaction for the whole batch. The connection commits
        # every statement by itself otherwise, and add_book() makes
        # three writes per book, so adding a directory of books spent
        # nearly all of its time in fsync: 2,000 books took 32.8s
        # against 39ms this way, on the kind of disk a library lives on.
        # Stopping part way still keeps what was added, since the
        # context manager commits on the way out either way.
        not_added = []
        with library.backend.transaction():
            for done, path in enumerate(paths, 1):

                if library.backend.add_book(path, collection):
                    total_added += 1
                    self.added = total_added

                    number_label.set_text('%d / %d' % (total_added, total_paths))
                elif not archive_tools.is_later_volume(path):
                    # A later volume is left out on purpose: its set is
                    # read through the first, so nothing is missing.
                    not_added.append(path)

                added_label.set_text(_("Adding '%s'…") % path)
                # How far through the batch, not how much of it went in:
                # a book that could not be added, or a later volume
                # left out on purpose, is still gone through.
                bar.set_fraction(done / total_paths)

                context = GLib.MainContext.default()
                while context.pending():
                    context.iteration(False)

                if self._destroy:
                    break

        self.not_added = not_added
        if not_added:
            library.set_status_message(not_added_message(not_added))
        if not self._destroy:
            self._response()

    def _response(self, *args: object) -> None:
        self._destroy = True
        self.destroy()

# vim: expandtab:sw=4:ts=4

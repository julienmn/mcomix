"""file_chooser_base_dialog.py - Custom FileChooserDialog implementations."""

import os
import tempfile
import threading
import weakref
from gi.repository import Gdk, Gio, GLib, GObject, Gtk, Pango

from collections.abc import Iterable, Iterator, Sequence
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from gi.repository import GdkPixbuf

from mcomix.preferences import prefs
from mcomix.dialog import Dialog
from mcomix import image_tools
from mcomix import archive_tools
from mcomix import labels
from mcomix import widgets
from mcomix import constants
from mcomix import log
from mcomix import preview
from mcomix import thumbnail_tools
from mcomix import message_dialog
from mcomix import file_provider
from mcomix import tools
from mcomix import theme
from mcomix import i18n
from mcomix.archive import password as archive_password
from mcomix.i18n import _
from mcomix.dialog import Response

#: How large a preview is on a screen that has nothing to say about it.
_PREVIEW_SIZE = 128
#: How wide the name and size under a preview are allowed to be.
_PREVIEW_LABEL_WIDTH = 18


def preview_size(widget: Gtk.Widget) -> tuple[int, int]:
    """Return how large a preview should be, and what to render it at.

    The size follows the screen, as every other preview in MComix does.
    What it is rendered at follows the scale factor as well: a picture
    drawn from more pixels than it is given is sharp, where one drawn
    from fewer is not.
    """
    size = preview.scaled(_PREVIEW_SIZE, widget)
    return size, size * max(1, widget.get_scale_factor())


#: How wide the places on the left are opened, which GTK4 leaves at
#: 140 - enough for "Zuletzt v..." but not for "Zuletzt verwendet".
_PLACES_WIDTH = 220

#: The formats a comic reader is asked for, before the rest.
_COMMON_ARCHIVES = ('ZIP', 'RAR', '7z', 'Tar', 'PDF')
_COMMON_IMAGES = ('JPEG', 'PNG', 'WEBP', 'GIF', 'AVIF', 'JXL', 'TIFF', 'BMP')


def file_details(path: str) -> str:
    """What the preview says about <path> below its name and size.

    A picture's size in pixels, read from its header; a book's page
    count and kind, which means listing it.  Nothing for a file MComix
    does not read, and whatever could be found out for one that fails
    part of the way.  Run off the main loop: listing a book reads it,
    and a PDF starts a process to do so.
    """
    mime = archive_tools.archive_mime_type(path)
    if mime is not None:
        details = []
        pages = _count_pages(path, mime)
        if pages is not None:
            details.append(i18n.get_translation().ngettext(
                '%d page', '%d pages', pages) % pages)
        description = archive_tools.describe(path, mime)
        if description:
            details.append(description)
        return ', '.join(details)
    if image_tools.is_image_file(path):
        try:
            width, height = image_tools.get_image_size(path)
        except Exception:
            return ''
        if width > 0 and height > 0:
            # As the properties dialog writes it.
            return '%dx%d px' % (width, height)
    return ''


def _count_pages(path: str, mime: int) -> int | None:
    """How many pages the book at <path> has, or None if it cannot be
    listed without a password or at all.

    Counted as the file handler counts them: the pictures in the book
    and in the books inside it, less what a Mac's archiver adds.
    """
    tmpdir = tempfile.mkdtemp(prefix='mcomix_preview.')
    archive = None
    try:
        # The preview is shown on the reader's behalf, not at their
        # asking, so an encrypted book is not asked the password of.
        with archive_password.never_asked() as withheld:
            archive = archive_tools.get_recursive_archive_handler(
                path, tmpdir, type=mime)
            if archive is None:
                return None
            names = archive.list_contents()
        if withheld.wanted and not names:
            # A listing that needed the password lists nothing, which is
            # not a book of no pages.  One whose names are readable -
            # a zip, which wants the password only for the pages - is
            # counted as any other.
            return None
        return len([name for name in names
                    if image_tools.is_image_file(name)
                    and not archive_tools.is_finder_file(name)])
    except Exception as error:
        log.debug('Could not count the pages of "%s": %s', path, error)
        return None
    finally:
        if archive is not None:
            archive.close()
        tools.remove_tree(tmpdir)


def _by_familiarity(names: Iterable[str], common: Sequence[str]) -> list[str]:
    """<names>, with the ones a reader expects first."""
    known = [name for name in common if name in names]
    return known + sorted(name for name in names if name not in known)


def _add_extensions(ffilter: Gtk.FileFilter, extensions: Iterable[str]) -> None:
    """Let <ffilter> take a file named with any of <extensions>, in any case.

    A pattern such as "*.cbz" is matched case by case, so a name in
    capitals got in only through its content type.  GIO on Windows has
    none for .cbz or .cb7, and the chooser there left LOUD.CBZ out, as
    did adding a folder of books to the library.  A suffix is matched
    without regard to case.
    """
    for extension in sorted(extensions):
        ffilter.add_suffix(extension)



# The functions below run on threads of their own while the preview waits,
# and hold the dialog by a weak reference: a file or a folder that is
# slow to look into kept a closed dialog alive until it had been, and
# then the idle that handed the answer over with it.

def _find_details(dialog: "weakref.ref[_BaseFileChooserDialog]",
                  path: str) -> None:
    """Find out file_details() of <path> for <dialog>."""
    details = file_details(path)
    GLib.idle_add(_details_found, dialog, path, details)


def _details_found(dialog: "weakref.ref[_BaseFileChooserDialog]",
                   path: str, details: str) -> bool:
    found = dialog()
    if found is not None:
        found._details_found(path, details)
    return GLib.SOURCE_REMOVE


def _find_folder_cover(dialog: "weakref.ref[_BaseFileChooserDialog]",
                       folder: str, pixels: int) -> None:
    """Find the first picture in <folder>, the page a folder opened as a
    book starts on, and make its thumbnail <pixels> wide for <dialog>:
    the folder may be large, or far away."""
    try:
        pictures = file_provider.OrderedFileProvider(folder).list_files(
            file_provider.FileProvider.IMAGES)
    except ValueError:
        # Gone since it was selected.
        pictures = []
    if not pictures:
        return
    thumbnailer = thumbnail_tools.Thumbnailer(size=(pixels, pixels))
    pixbuf = thumbnailer.thumbnail(pictures[0])
    GLib.idle_add(_folder_cover_found, dialog, folder, pictures[0], pixbuf,
                  len(pictures))


def _folder_cover_found(dialog: "weakref.ref[_BaseFileChooserDialog]",
                        folder: str, cover: str,
                        pixbuf: "GdkPixbuf.Pixbuf | None",
                        pages: int) -> bool:
    found = dialog()
    if found is not None:
        found._folder_cover_found(folder, cover, pixbuf, pages)
    return GLib.SOURCE_REMOVE

class _BaseFileChooserDialog(Dialog):

    """We roll our own FileChooserDialog because the one in GTK seems
    buggy with the preview widget. The <action> argument dictates what type
    of filechooser dialog we want (i.e. it is Gtk.FileChooserAction.OPEN
    or Gtk.FileChooserAction.SAVE).

    This is a base class for the _MainFileChooserDialog, the
    _LibraryFileChooserDialog and the SimpleFileChooserDialog.  It opens
    in <folder>, or wherever the last thing that was opened came from.

    Subclasses should implement a method files_chosen(paths) that will be
    called once the filechooser has done its job and selected some files.
    If the dialog was closed or Cancel was pressed, <paths> is the empty list.
    """

    _last_activated_file: str | None = None

    #: The name set_save_name() offered, which the chooser will not say
    #: again: Gtk.FileChooser.get_current_name() is deprecated with the
    #: rest of the interface.
    save_name: str | None = None

    #: Whether "All files" is the first of the filters.  A chooser that
    #: should not offer it leaves it out from the start: GTK 4.22's
    #: Gtk.FileChooserWidget.remove_filter() frees the filter it takes
    #: out while it is still referenced, and the next garbage collection
    #: crashed MComix.
    _offers_all_files = True

    def __init__(self, action: Gtk.FileChooserAction = Gtk.FileChooserAction.OPEN,
                 parent: "Gtk.Window | None" = None,
                 folder: str | None = None) -> None:
        self._action = action
        self._destroyed = False

        if action in (Gtk.FileChooserAction.OPEN,
                      Gtk.FileChooserAction.SELECT_FOLDER):
            # Picking something that is there already, whether it is a
            # file or the folder holding one, is an Open either way.
            title = _('Open')
            buttons = (_('_Cancel'), Response.CANCEL,
                       _('_Open'), Response.OK)

        else:
            title = _('Save')
            buttons = (_('_Cancel'), Response.CANCEL,
                       _('_Save'), Response.OK)

        if parent is None:
            # This dialog maps itself at the end of construction, so a
            # transient parent set afterwards comes too late: GTK warns
            # about the dialog it mapped without one.
            from mcomix import main
            parent = main.main_window()
        super().__init__(title=title, transient_for=parent)
        #: The buttons, wherever they ended up.
        self._buttons: list[Gtk.Button] = []
        #: What set_note() says under the file list, once there is one.
        self._note: "Gtk.Label | None" = None
        #: Whether the chooser's filter menu has been moved aside.
        self._filter_moved = False

        #: The search box and the list of files, where the arrow keys
        #: are made to lead from one into the other.
        self._search: "Gtk.SearchEntry | None" = None
        self._listing: "Gtk.ColumnView | None" = None
        #: One-format filters, held back so the groups can come first:
        #: the name, the mime types and the extensions each was built for.
        self._pending_filters: list[tuple[str, Iterable[str], Sequence[str]]] = []
        self.filechooser = Gtk.FileChooserWidget(action=action)
        # The preview sits beside the list rather than inside it, so the
        # dialog wants more height than width.
        self.filechooser.set_size_request(640, 560)
        self.filechooser.add_css_class(theme.EMBEDDED_CHOOSER_CLASS)
        # GTK4 has no set_preview_widget(): the chooser holds nothing of
        # ours, so the preview goes beside it.
        chooser_row = Gtk.Box.new(Gtk.Orientation.HORIZONTAL, 10)
        widgets.pack(chooser_row, self.filechooser, True, True, 0)
        widgets.pack(self.get_content_area(), chooser_row, True, True, 0)
        widgets.set_border(self, 4)
        widgets.set_border(self.filechooser, 6)
        self.connect('response', self._response)
        # A GTK4 Gtk.FileChooserWidget has no file-activated signal, so a
        # click gesture on the widget is what hears a double click.
        activate = Gtk.GestureClick()
        activate.set_button(1)
        activate.connect('pressed', self._activated)
        self.filechooser.add_controller(activate)

        self._walk_from_search_into_the_list()

        widgets.pack(chooser_row, self._build_preview_column(),
                     False, False, 0)

        # And no update-preview signal to hear either, so ask it what is
        # selected every so often.  It is one property read; the timer
        # goes when the dialog does.
        self._previewed: str | None = None
        self._preview_timer: int | None = GLib.timeout_add(200, self._poll_preview)
        # 'unrealize', not 'destroy': GTK4 emits the latter when the last
        # reference to the window goes rather than when it is destroyed,
        # and the timer's own method holds one, so 'destroy' would never
        # come and the timer would poll a closed chooser for the rest of
        # the session.  Nothing here hides the dialog, which is the other
        # thing that unrealizes a window.
        self.connect('unrealize', self._stop_previewing)

        self.place_buttons(buttons)
        # Only once the pane has been laid out; a position set before
        # that is forgotten.
        self.connect('map', self._widen_the_places)

        if self._offers_all_files:
            self.add_filter(_('All files'), [], ['*'])

        try:
            current_file = self._current_file()
            # The file chosen last is part of the file history, and is
            # forgotten with it.
            last_file = self.__class__._last_activated_file \
                if prefs['store recent file info'] else None

            # Where the caller said, if it said.  It has to be settled
            # here rather than afterwards: the chooser loads whatever
            # folder it was given asynchronously, and a folder set once
            # that is under way is lost when the load finishes.
            if folder is not None:
                widgets.set_chooser_folder(self.filechooser, folder)
            # If a file is currently open, use its path
            elif current_file and os.path.exists(current_file):
                widgets.set_chooser_folder(self.filechooser,
                                           os.path.dirname(current_file))
            # If no file is open, use the last stored file
            elif (last_file and os.path.exists(last_file)):
                widgets.set_chooser_file(self.filechooser, last_file)
            # If no file was stored yet, fall back to preferences
            elif os.path.isdir(prefs['path of last browsed in filechooser']):
                if prefs['store recent file info']:
                    widgets.set_chooser_folder(
                        self.filechooser,
                        prefs['path of last browsed in filechooser'])
                else:
                    widgets.set_chooser_folder(self.filechooser,
                                               constants.HOME_DIR)

        except Exception as ex:  # E.g. broken prefs values.
            log.debug(ex)

        self.set_visible(True)

    def _build_preview_column(self) -> Gtk.Box:
        """The column beside the file list: the preview and, under it,
        the name, size and details of the file selected."""
        self._preview_size, self._preview_pixels = preview_size(self)
        preview_box = Gtk.Box.new(Gtk.Orientation.VERTICAL, 10)
        preview_box.set_size_request(self._preview_size + 22, -1)
        # The preview and what it says about the file sit together in
        # the middle of the column, rather than filling it.
        preview_box.set_valign(Gtk.Align.CENTER)
        widgets.set_border(preview_box, 6)
        # A Gtk.Image draws whatever it is given at an icon size; a
        # picture draws it at its own.
        self._preview_image = Gtk.Picture()
        self._preview_image.set_size_request(self._preview_size,
                                             self._preview_size)
        # A picture scales what it holds to whatever room it is given,
        # which blurs a thumbnail and makes it grow and shrink with the
        # dialog.  SCALE_DOWN never draws above the real size, and the
        # alignments keep the box from handing it any more room.
        self._preview_image.set_content_fit(Gtk.ContentFit.SCALE_DOWN)
        self._preview_image.set_halign(Gtk.Align.CENTER)
        self._preview_image.set_valign(Gtk.Align.CENTER)
        widgets.pack(preview_box, self._preview_image, False, False, 0)

        pango_scale_small = (1 / 1.2)

        self._namelabel = labels.FormattedLabel(weight=Pango.Weight.BOLD,
                                                scale=pango_scale_small)
        self._namelabel.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        widgets.pack(preview_box, self._namelabel, False, False, 0)

        self._sizelabel = labels.FormattedLabel(scale=pango_scale_small)
        self._sizelabel.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        widgets.pack(preview_box, self._sizelabel, False, False, 0)

        # A picture's size in pixels, a book's page count and kind.
        self._detailslabel = labels.FormattedLabel(scale=pango_scale_small)
        self._detailslabel.set_ellipsize(Pango.EllipsizeMode.END)
        widgets.pack(preview_box, self._detailslabel, False, False, 0)
        #: The file the details were found out for, and what they are.
        self._details: tuple[str, str] | None = None

        # An ellipsized label still asks for room enough for all of its
        # text, so the column - and with it the file list beside it -
        # moved every time the name under the preview changed.  Holding
        # the labels to a width stops that.
        for label in (self._namelabel, self._sizelabel, self._detailslabel):
            label.set_max_width_chars(_PREVIEW_LABEL_WIDTH)
            label.set_width_chars(_PREVIEW_LABEL_WIDTH)
        return preview_box

    def _widen_the_places(self, *args: object) -> None:
        """Give the places on the left room for their own names.

        GTK4 puts the sidebar in a Gtk.Paned and opens it at a fixed
        position, which cuts "Zuletzt verwendet" down to "Zuletzt v...".
        The sidebar knows how wide it would like to be; the pane can be
        opened there instead, and dragged from there afterwards.
        """
        paned = cast('Gtk.Paned | None',
                     self._descendant(self.filechooser, Gtk.Paned))
        if paned is None:
            return
        places = paned.get_start_child()
        if places is None:
            return
        # Neither the sidebar nor the names in it say how wide they
        # would like to be - both ellipsize, so both ask for what they
        # can be squeezed to - so open the pane wide enough for a name
        # instead, and leave it draggable from there.
        if paned.get_position() < _PLACES_WIDTH:
            GLib.idle_add(paned.set_position, _PLACES_WIDTH)

    def place_buttons(self, buttons: "Sequence[str | int]") -> None:
        """Put <buttons> - label, response, label, response - in the row
        the chooser keeps its filter menu in.

        GTK4's Gtk.FileChooserWidget holds that menu in a Gtk.ActionBar
        of its own and a Gtk.Dialog holds its buttons in another, so the
        two came out on separate rows, one above the other.  That bar is
        an ordinary Gtk.ActionBar, so the buttons can join it and the
        filter can move to its other end, which is where a file dialog
        has always put the two.

        Nothing in the API promises that bar is there, so if it cannot
        be found the buttons go back in the dialog's own row.
        """
        # A window keeps its default widget without a reference, and
        # takes it back from a button that leaves only at its next
        # frame; the OK button about to be dropped would be freed while
        # still the default, and set_default_widget() below told it it
        # no longer was - GTK 4.14 warned "g_object_notify: assertion
        # 'G_IS_OBJECT (object)' failed" or crashed.
        if self.get_default_widget() in self._buttons:
            self.set_default_widget(None)
        for button in self._buttons:
            parent = button.get_parent()
            if parent is not None:
                bar = button.get_ancestor(Gtk.ActionBar)
                if bar is not None:
                    bar.remove(button)
                elif isinstance(parent, Gtk.Box):
                    parent.remove(button)
        self._buttons = []

        # The arguments come in pairs, which a sequence cannot say: to
        # the checker every one of them is a label or a response.
        pairs = [(label, response)
                 for label, response in zip(buttons[::2], buttons[1::2])
                 if isinstance(label, str) and isinstance(response, int)]
        bar = self._filter_action_bar()
        if bar is None:
            for label, response in pairs:
                self._buttons.append(self.add_button(label, response))
            self.set_default_response(Response.OK)
            return

        # pack_end() puts each new child nearer the start of the end
        # group, so the last one named ends up furthest left.
        for label, response in reversed(pairs):
            button = Gtk.Button(label=label, use_underline=True)
            button.connect('clicked', self._button_clicked, response)
            bar.pack_end(button)
            self._buttons.append(button)
            if response == Response.OK:
                button.add_css_class('suggested-action')
                self.set_default_widget(button)
        bar.set_revealed(True)
        # The dialog's own row of buttons, below what it holds, is left
        # empty, and an empty row still took the spacing above it: the
        # room under the chooser was half as high again as above it.
        row = self.get_content_area().get_next_sibling()
        if isinstance(row, Gtk.Box) and row.get_first_child() is None:
            row.set_visible(False)

    def _button_clicked(self, _button: Gtk.Button, response: int) -> None:
        self.response(response)

    def _filter_action_bar(self) -> "Gtk.ActionBar | None":
        """The chooser's own action bar, with its filter moved aside."""
        menu = self._descendant(self.filechooser, Gtk.DropDown)
        if menu is None:
            return None
        bar = menu.get_ancestor(Gtk.ActionBar)
        packed = menu.get_parent()
        if bar is None or packed is None:
            return None
        if not self._filter_moved:
            # The filter is packed at the end, where the buttons belong;
            # move it to the other one, once.
            try:
                bar.remove(packed)
                bar.pack_start(packed)
            except Exception:
                return None
            self._filter_moved = True
        return bar

    @staticmethod
    def _descendant(widget: Gtk.Widget, kind: type) -> "Gtk.Widget | None":
        """The first child of <widget> that is a <kind>, at any depth.

        Not one inside a popover: what a menu or a dropdown holds hangs
        off the widget rather than standing in it, and the chooser has a
        search box and a list of its own inside the filter dropdown.
        """
        child = widget.get_first_child()
        while child is not None:
            if isinstance(child, kind):
                return child
            if not isinstance(child, Gtk.Popover):
                found = _BaseFileChooserDialog._descendant(child, kind)
                if found is not None:
                    return found
            child = child.get_next_sibling()
        return None

    def set_note(self, text: str) -> None:
        """Say <text> under the file list.

        Gtk.FileChooser.set_extra_widget() is what said it up to GTK3.
        GTK4 has no such thing - the call raised AttributeError rather
        than showing anything - so the note belongs to the dialog around
        the chooser instead.
        """
        if self._note is None:
            self._note = Gtk.Label()
            self._note.set_xalign(0)
            widgets.pack(self.get_content_area(), self._note,
                         False, False, 6)
        self._note.set_text(text)

    def _walk_from_search_into_the_list(self) -> None:
        """Let the arrow keys carry on from the search box into the list.

        Typing in a Gtk.FileChooserWidget searches, and what it finds is
        listed under the box being typed into - but the arrows stay in
        the box, so the only way to a result is the mouse.  Down goes to
        the first one, and up from there comes back to the box.
        """
        self._search = cast('Gtk.SearchEntry | None',
                            self._descendant(self.filechooser, Gtk.SearchEntry))
        self._listing = cast('Gtk.ColumnView | None',
                             self._descendant(self.filechooser, Gtk.ColumnView))
        if self._search is None or self._listing is None:
            return

        for widget, pressed in ((self._search, self._into_the_list),
                                (self._listing, self._back_to_the_search)):
            keys = Gtk.EventControllerKey()
            # Before the widget's own handling, which would otherwise
            # take the arrow key for itself.
            keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
            keys.connect('key-pressed',
                         lambda _c, keyval, _code, _state, answer=pressed:
                         answer(keyval))
            widget.add_controller(keys)

    def _into_the_list(self, keyval: int) -> bool:
        """Down out of the search box: the first thing it found."""
        if self._listing is None or keyval not in (Gdk.KEY_Down,
                                                   Gdk.KEY_KP_Down):
            return False
        # A Gtk.SelectionModel is a Gio.ListModel as well, whatever the
        # introspection data says of it.
        model = cast("Gio.ListModel[GObject.Object] | None",
                     self._listing.get_model())
        if model is None or not model.get_n_items():
            return False
        self._listing.grab_focus()
        cast(Gtk.SelectionModel, model).select_item(0, True)
        return True

    def _back_to_the_search(self, keyval: int) -> bool:
        """Up off the top of the list: back to the search box."""
        if self._search is None or self._listing is None \
                or keyval not in (Gdk.KEY_Up, Gdk.KEY_KP_Up):
            return False
        model = self._listing.get_model()
        if model is None:
            return False
        # Only off the top: anywhere else up is the row above, which is
        # what the list does with it itself.
        selected = model.get_selection()
        if selected.is_empty() or selected.get_minimum() != 0:
            return False
        self._search.grab_focus()
        return True

    def list_filters(self) -> list[Gtk.FileFilter]:
        """The filters the chooser offers, in the order they were added.

        Gtk.FileChooser.list_filters() is get_filters() in GTK4, and it
        answers with a Gio.ListModel rather than a list.
        """
        model = self.filechooser.get_filters()
        return [filter for filter in
                (model.get_item(index) for index in range(model.get_n_items()))
                if filter is not None]

    def add_filter(self, name: str, mimes: Iterable[str],
                   patterns: Iterable[str] = (),
                   extensions: Iterable[str] = ()) -> Gtk.FileFilter:
        """Add a filter, called <name>, for each mime type in <mimes>,
        each pattern in <patterns> and each of <extensions> to the
        filechooser.
        """
        ffilter = Gtk.FileFilter()
        for mime in mimes:
            ffilter.add_mime_type(mime)
        for pattern in patterns:
            ffilter.add_pattern(pattern)
        _add_extensions(ffilter, extensions)

        ffilter.set_name(name)
        self.filechooser.add_filter(ffilter)
        return ffilter

    def add_archive_filters(self) -> None:
        """Offer the archive formats, everything before one format."""
        self._add_group(_('All archives'), _('%s archives'),
                        archive_tools.get_supported_formats(),
                        _COMMON_ARCHIVES)

    def add_image_filters(self) -> None:
        """Offer the image formats, everything before one format."""
        self._add_group(_('All images'), _('%s images'),
                        image_tools.get_supported_formats(),
                        _COMMON_IMAGES)

    def _add_group(self, everything: str, one: str,
                   supported_formats: dict[str, tuple[set[str], set[str]]],
                   common: Sequence[str]) -> None:
        """Add a filter for all of <supported_formats> and one for each.

        The list was in alphabetical order, which put ANI, APM and APNG
        ahead of JPEG and PNG - true, and no use to anyone looking for a
        comic.  The formats a reader actually opens come first now, in
        the order below, and the rest follow alphabetically after them.
        """
        ffilter = Gtk.FileFilter()
        ffilter.set_name(everything)
        self.filechooser.add_filter(ffilter)
        for name in _by_familiarity(supported_formats, common):
            mime_types, extensions = supported_formats[name]
            self._pending_filters.append(
                (one % name, mime_types, sorted(extensions)))
            for mime in mime_types:
                ffilter.add_mime_type(mime)
            _add_extensions(ffilter, extensions)

    def add_pending_filters(self) -> None:
        """Add the one-format filters held back while the groups were
        being offered, so that every "All ..." comes first."""
        for name, mimes, extensions in self._pending_filters:
            self.add_filter(name, mimes, extensions=extensions)
        self._pending_filters = []

    @staticmethod
    def _matches(ffilter: "Gtk.FileFilter | None", path: str) -> bool:
        """Whether the chooser would list <path> under <ffilter>.

        The filter itself is asked, rather than rules kept beside it:
        those were matched against Python's mimetypes, which reads the
        system's mime.types files, and one of them calls .cbz a RAR
        comic.  The content type is guessed from the name alone, so
        that a walk over a large folder opens none of its files.
        """
        if ffilter is None:
            return True
        name = os.path.basename(path)
        info = Gio.FileInfo()
        info.set_display_name(GLib.filename_display_name(name))
        info.set_content_type(Gio.content_type_guess(name, None)[0])
        return ffilter.match(info)

    def collect_files_from_subdir(self, path: str, filter: "Gtk.FileFilter | None",
                                  recursive: bool = False) -> Iterator[str]:
        """Yield the files under <path> that <filter> accepts.

        Only the files directly in <path>, unless <recursive> is set.
        """

        for root, dirs, files in tools.walk_outside_trash(path):
            for file in files:
                full_path = os.path.join(root, file)
                if self._matches(filter, full_path):
                    yield full_path

            if not recursive:
                break

    def set_save_name(self, name: str) -> None:
        """Offer <name> as the name to save under."""
        self.save_name = name
        self.filechooser.set_current_name(name)

    def should_open_recursive(self) -> bool:
        return False

    def folder_opens_as_itself(self, folder: str,
                               ffilter: "Gtk.FileFilter | None") -> bool:
        """Whether <folder>, the one thing chosen, is handed on as the
        folder rather than as the files in it that <ffilter> shows."""
        return False

    def _activated(self, gesture: Gtk.GestureClick, n_press: int,
                   x: float, y: float) -> None:
        """Confirm the dialog when a file is double clicked."""
        if (n_press == 2 and self._on_a_row_of_the_list(x, y)
                and self.filechooser.get_file() is not None):
            self._response(self, Response.OK)

    def _on_a_row_of_the_list(self, x: float, y: float) -> bool:
        """Whether a point of the chooser lies on a row of its list.

        The gesture that hears a double click is on the whole chooser,
        so it hears one on a place in the sidebar or beside the rows as
        well, where get_file() answers with what was selected before or,
        when saving, the folder on show and the name typed.  A chooser
        whose list could not be found has only that gesture to go by.
        """
        if self._listing is None:
            return True
        widget = self.filechooser.pick(x, y, Gtk.PickFlags.DEFAULT)
        while widget is not None and widget is not self._listing:
            # Its class is private, so it goes by its CSS name.
            if widget.get_css_name() == 'row':
                return widget.is_ancestor(self._listing)
            widget = widget.get_parent()
        return False

    def _response(self, widget: Gtk.Widget, response: int) -> None:
        """Work out what was chosen and hand it to files_chosen().

        A directory among the chosen paths is walked for the files it
        holds, so what goes out is files, unless folder_opens_as_itself()
        says the one directory chosen goes out.  Anything but OK is an
        empty list, and a Save that would overwrite goes through a
        confirmation first, so files_chosen() may be called from the
        answer to that rather than from here.
        """
        if response == Response.OK:
            chosen = widgets.chooser_paths(self.filechooser)
            if not chosen:
                return

            if self._action == Gtk.FileChooserAction.SELECT_FOLDER:
                # A folder is what was asked for, so what was chosen is
                # the answer rather than somewhere to look for one.
                self._files_accepted(chosen, chosen[0])
                return

            # Collect files, if necessary also from subdirectories
            filter = self.filechooser.get_filter()
            paths = []
            for path in chosen:
                if (len(chosen) == 1 and os.path.isdir(path)
                        and self.folder_opens_as_itself(path, filter)):
                    paths.append(path)
                elif os.path.isdir(path):
                    subdir_files = list(self.collect_files_from_subdir(path, filter,
                                                                       self.should_open_recursive()))
                    file_provider.FileProvider.sort_files(subdir_files)
                    paths.extend(subdir_files)
                else:
                    paths.append(path)

            # GTK4 has no Gtk.FileChooser.set_do_overwrite_confirmation(),
            # so the confirmation is ours to ask for.
            first_path = chosen[0]
            if (self._action == Gtk.FileChooserAction.SAVE and
                    not os.path.isdir(first_path) and
                    os.path.exists(first_path)):

                # Over the chooser and modal, like the chooser itself:
                # a chooser opened from a modal window - the archive
                # editor's Save as - sits under that window's grab, and
                # a question put to the main window instead would be
                # drawn but take no clicks.
                overwrite_dialog = message_dialog.MessageDialog(
                    self, modal=True, buttons=Gtk.ButtonsType.OK_CANCEL)
                overwrite_dialog.set_text(
                    _("A file named '%s' already exists. Do you want to replace it?")
                    % os.path.basename(first_path),
                    _('Replacing it will overwrite its contents.'))

                # The answer arrives after the response signal has been
                # emitted, too late to stop it, so the chooser is left
                # standing and the save is finished from the answer:
                # declining does nothing more.
                def overwrite_answered(answer: int) -> None:
                    if answer == Response.OK:
                        self._files_accepted(paths, first_path)

                overwrite_dialog.run_async(overwrite_answered)
                return

            self._files_accepted(paths, first_path)

        else:
            self.files_chosen([])
            self._destroyed = True

    def files_chosen(self, paths: list[str]) -> None:
        """Called with the paths that were chosen, or with an empty list
        when the dialog was cancelled.  Subclasses implement it."""
        raise NotImplementedError('Subclasses must override files_chosen.')

    def _files_accepted(self, paths: list[str], first_path: str) -> None:
        """Hand the chosen <paths> on, once nothing is left to confirm."""
        # Neither the folder nor the file is kept if the user chose not
        # to keep a file history.
        if prefs['store recent file info']:
            prefs['path of last browsed in filechooser'] = \
                widgets.chooser_folder(self.filechooser) or constants.HOME_DIR
            self.__class__._last_activated_file = first_path
        else:
            prefs['path of last browsed in filechooser'] = \
                constants.HOME_DIR
            self.__class__._last_activated_file = None
        self.files_chosen(paths)
        self._destroyed = True

    def _poll_preview(self) -> bool:
        """Notice a change of selection, which nothing announces."""
        selected = self.filechooser.get_file()
        path = selected.get_path() if selected is not None else None
        if path != self._previewed:
            self._previewed = path
            self._update_preview()
        return GLib.SOURCE_CONTINUE

    def _stop_previewing(self, *args: object) -> None:
        if self._preview_timer is not None:
            GLib.source_remove(self._preview_timer)
            self._preview_timer = None

    def _update_preview(self, *args: object) -> None:
        path = self._previewed

        if path and os.path.isfile(path):
            thumbnailer = thumbnail_tools.Thumbnailer(
                size=(self._preview_pixels, self._preview_pixels),
                archive_support=True)
            thumbnailer.thumbnail_finished += self._preview_thumbnail_finished
            thumbnailer.thumbnail(path, threaded=True)
            thread = threading.Thread(target=_find_details,
                                      args=(weakref.ref(self), path))
            thread.name += '-preview-details'
            thread.daemon = True
            thread.start()
        else:
            self._clear_preview()
            if path and os.path.isdir(path):
                thread = threading.Thread(
                    target=_find_folder_cover,
                    args=(weakref.ref(self), path, self._preview_pixels))
                thread.name += '-preview-folder'
                thread.daemon = True
                thread.start()

    def _clear_preview(self) -> None:
        """Show no preview, and nothing under it."""
        self._preview_image.set_paintable(None)
        self._namelabel.set_text('')
        self._sizelabel.set_text('')
        self._detailslabel.set_text('')

    def _folder_cover_found(self, folder: str, cover: str,
                            pixbuf: "GdkPixbuf.Pixbuf | None",
                            pages: int) -> bool:
        """Preview <folder> by its first picture <cover>, if <folder> is
        still what is selected."""
        if self._destroyed or folder != self._previewed:
            return GLib.SOURCE_REMOVE
        if pixbuf is None:
            pixbuf = image_tools.missing_image_icon(self._preview_pixels,
                                                    self._preview_pixels)
        else:
            pixbuf = image_tools.add_border(
                image_tools.turned_as_shown(pixbuf, cover), 1)
        self._preview_image.set_paintable(image_tools.pixbuf_to_texture(pixbuf))
        self._namelabel.set_text(os.path.basename(folder))
        self._sizelabel.set_text('')
        self._detailslabel.set_text(i18n.get_translation().ngettext(
            '%d page', '%d pages', pages) % pages)
        return GLib.SOURCE_REMOVE

    def _details_found(self, path: str, details: str) -> bool:
        """Keep what was found out about <path>, and show it if <path> is
        the file the preview is showing."""
        if self._destroyed or path != self._previewed:
            return GLib.SOURCE_REMOVE
        self._details = (path, details)
        if self._namelabel.get_text() == os.path.basename(path):
            self._detailslabel.set_text(details)
        return GLib.SOURCE_REMOVE

    def _preview_thumbnail_finished(self, filepath: str,
                                    pixbuf: "GdkPixbuf.Pixbuf | None") -> None:
        """ Called when the thumbnailer has finished creating
        the thumbnail for <filepath>. """

        if self._destroyed:
            return

        # What is being previewed is what the poll last saw selected.
        if self._previewed and self._previewed == filepath:

            if pixbuf is None and not (image_tools.is_image_file(filepath)
                                       or archive_tools.is_archive_file(filepath)):
                # Not something MComix reads, which "All files" lists.
                self._clear_preview()
                return

            if pixbuf is None:
                # A picture or a book whose thumbnail could not be made
                # is shown as the library and the thumbnail bar show it,
                # rather than as though nothing were selected.
                pixbuf = image_tools.missing_image_icon(self._preview_pixels,
                                                        self._preview_pixels)
            else:
                pixbuf = image_tools.add_border(
                    image_tools.turned_as_shown(pixbuf, filepath), 1)
            self._preview_image.set_paintable(
                image_tools.pixbuf_to_texture(pixbuf))
            self._namelabel.set_text(os.path.basename(filepath))
            # What was found out about this file, if it came first; what
            # comes later is set by _details_found().
            self._detailslabel.set_text(
                self._details[1] if self._details is not None
                and self._details[0] == filepath else '')
            try:
                size = tools.format_byte_size(os.stat(filepath).st_size)
            except OSError:
                # Gone since it was selected.
                size = ''
            self._sizelabel.set_text(size)

    def _current_file(self) -> str | None:
        """The book that is open, or None if none is."""
        # Deferred: main reaches this module through
        # file_chooser_simple_dialog, so it cannot be imported at the
        # top of it.
        from mcomix import main
        window = main.main_window()
        return None if window is None else window.filehandler.get_path_to_base()

# vim: expandtab:sw=4:ts=4

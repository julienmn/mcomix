"""pageselect.py - The dialog window for the page selector."""

from gi.repository import Gdk, Gtk

from mcomix.dialog import Dialog
from mcomix import comicinfo
from mcomix import image_tools
from mcomix import widgets
from mcomix.preferences import prefs
from mcomix.worker_thread import WorkerThread
from mcomix import callback
from mcomix.i18n import _
from mcomix.dialog import Response

from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from gi.repository import GdkPixbuf
    from mcomix import main


class Pageselector(Dialog):

    """The Pageselector takes care of the popup page selector
    """

    #: The size it opens at until it has been given one: room for a
    #: preview of a page rather than a thumbnail's worth.
    _DEFAULT_SIZE = (320, 420)

    def __init__(self, window: "main.MainWindow") -> None:
        self._window = window
        super().__init__(
            title=_('Go to page'), transient_for=window,
            modal=True, destroy_with_parent=True)
        # Cancel first and the default last, as in every other dialog.
        self.add_buttons(_('_Cancel'), Response.CANCEL,
                         _('_Go'), Response.OK)
        self.set_default_response(Response.OK)
        self.connect('response', self._response)

        self._number_of_pages = self._window.imagehandler.get_number_of_pages()

        self._selector_adjustment = Gtk.Adjustment(value=self._window.imagehandler.get_current_page(),
                                                   lower=1, upper=self._number_of_pages,
                                                   step_increment=1, page_increment=1)

        page_selector = Gtk.Scale.new(Gtk.Orientation.VERTICAL,
                                      self._selector_adjustment)
        page_selector.set_draw_value(False)
        page_selector.set_digits(0)

        self._page_spinner = Gtk.SpinButton.new(self._selector_adjustment, 0.0, 0)
        self._page_spinner.connect('changed', self._page_text_changed)
        self._page_spinner.set_activates_default(True)
        self._page_spinner.set_numeric(True)
        # GTK 4.24's spin button spends the first Enter after a number is
        # typed on taking the number in, and only a second one reaches
        # Go.  Here the number typed is the page to go to, so one Enter
        # takes it in and goes.
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect('key-pressed', self._enter_pressed)
        self._page_spinner.add_controller(keys)
        pages_label = Gtk.Label(label=_(' of %s') % self._number_of_pages)
        pages_label.set_xalign(0)

        # A Gtk.Image draws whatever it is given at an icon size; a
        # picture draws it at its own.
        self._image_preview = Gtk.Picture()
        # Not enlarged past its own size, as the thumbnail bar's are not.
        self._image_preview.set_content_fit(Gtk.ContentFit.SCALE_DOWN)
        self._image_preview.set_size_request(
            prefs['thumbnail size'], prefs['thumbnail size'])

        # -1 until the dialog has been resized once.
        width, height = prefs['pageselector width'], prefs['pageselector height']
        self.set_size_request(width if width > 0 else self._DEFAULT_SIZE[0],
                              height if height > 0 else self._DEFAULT_SIZE[1])

        # Group preview image and page selector next to each other
        preview_box = Gtk.Box.new(Gtk.Orientation.HORIZONTAL, 0)
        widgets.set_border(preview_box, 5)
        preview_box.set_spacing(5)
        widgets.pack(preview_box, self._image_preview, True, True, 0)
        widgets.pack(preview_box, page_selector, False, False, 0)
        # Below them, group selection spinner and current page label
        selection_box = Gtk.Box.new(Gtk.Orientation.HORIZONTAL, 0)
        widgets.set_border(selection_box, 5)
        widgets.pack(selection_box, self._page_spinner, True, True, 0)
        widgets.pack(selection_box, pages_label, False, False, 0)

        # The chapters the book names, where it names any, to go to by
        # their titles; hidden until then.
        self._chapters: list[tuple[str, int]] = []
        self._chapter_list = Gtk.StringList()
        self._chapter_selector = Gtk.DropDown.new(self._chapter_list, None)
        widgets.set_border(self._chapter_selector, 5)
        self._chapter_selector.set_visible(False)
        #: Set while the list follows the page, which is no choice made.
        self._following_page = False
        #: Where the book's ComicInfo.xml is extracted to, while the
        #: chapters wait for it to come out; None otherwise.
        self._awaited_comicinfo: str | None = None

        widgets.pack(self.get_content_area(), preview_box, True, True, 0)
        widgets.pack(self.get_content_area(), self._chapter_selector,
                     False, False, 0)
        widgets.pack(self.get_content_area(), selection_box, False, False, 0)
        self.set_visible(True)

        self.connect_while_open(self._selector_adjustment, 'value-changed',
                                self._cb_value_changed)

        # Set focus on the input box.
        self._page_spinner.select_region(0, -1)
        self._page_spinner.grab_focus()

        # Currently displayed thumbnail page.
        self._thumbnail_page = 0
        self._thread = WorkerThread(self._generate_thumbnail, name='preview')
        # The worker is not a daemon, so whatever ends this dialog has to
        # stop it - not only the buttons.  Anything else leaves a thread
        # that terminate_program() then waits for at exit.  'unrealize',
        # not 'destroy': GTK4 emits the latter when the last reference to
        # the window goes rather than when it is destroyed, and the
        # worker holds one for as long as it runs, so 'destroy' would
        # not come before it had stopped.  Nothing here hides the dialog,
        # which is the other thing that unrealizes a window.
        self.connect('unrealize', self._stop_thumbnailing)
        # A window says how large it is through its default size
        # properties.  Connected last, after everything the handler
        # reaches has been built.
        self.connect('notify::default-width', self._size_changed_cb)
        self.connect('notify::default-height', self._size_changed_cb)
        self._update_thumbnail(int(self._selector_adjustment.props.value))
        self._window.imagehandler.page_available += self._page_available
        self._window.filehandler.file_available += self._file_available
        self._look_for_chapters()
        self._chapter_selector.connect('notify::selected',
                                       self._chapter_chosen)
        # Choosing the chapter the list already shows changes nothing
        # the drop-down tells of, and is how the start of the chapter
        # being read is gone back to: the list in its popup says so.
        for row_list in self._lists_in(self._chapter_selector):
            row_list.connect('activate', self._chapter_row_activated)

    @staticmethod
    def _lists_in(widget: Gtk.Widget) -> list[Gtk.ListView]:
        """The list views inside <widget>, at any depth."""
        found: list[Gtk.ListView] = []
        child = widget.get_first_child()
        while child is not None:
            if isinstance(child, Gtk.ListView):
                found.append(child)
            found += Pageselector._lists_in(child)
            child = child.get_next_sibling()
        return found

    def _chapter_row_activated(self, row_list: Gtk.ListView,
                               position: int) -> None:
        if position == self._chapter_selector.get_selected():
            self._chapter_chosen()

    def _look_for_chapters(self) -> None:
        """List the chapters the book's ComicInfo.xml names, asking for
        the file first where it is not out yet."""
        filehandler = self._window.filehandler
        carried = comicinfo.carried(filehandler.get_member_names())
        if carried is None:
            return
        path = carried[0]
        if not filehandler.file_is_available(path):
            self._awaited_comicinfo = path
            filehandler.ask_for_files([path])
            return
        self._awaited_comicinfo = None
        self._chapters = comicinfo.chapters(path, self._number_of_pages)
        if not self._chapters:
            return
        self._following_page = True
        try:
            self._chapter_list.splice(0, self._chapter_list.get_n_items(),
                                      [title for title, _page in self._chapters])
            self._follow_page()
        finally:
            self._following_page = False
        self._chapter_selector.set_visible(True)

    def _file_available(self, paths: Sequence[str]) -> None:
        if self._awaited_comicinfo is not None \
                and self._awaited_comicinfo in paths:
            self._look_for_chapters()

    def _follow_page(self) -> None:
        """Show the chapter the page chosen is in: the last to start at
        or before it, or the first before the first has begun."""
        if not self._chapters:
            return
        page = int(self._selector_adjustment.props.value)
        current = 0
        for index, (_title, start) in enumerate(self._chapters):
            if start <= page:
                current = index
        if self._chapter_selector.get_selected() != current:
            self._following_page = True
            try:
                self._chapter_selector.set_selected(current)
            finally:
                self._following_page = False

    def _chapter_chosen(self, *args: object) -> None:
        if self._following_page:
            return
        index = self._chapter_selector.get_selected()
        if 0 <= index < len(self._chapters):
            self._selector_adjustment.set_value(self._chapters[index][1])

    def _cb_value_changed(self, *args: object) -> None:
        """ Called whenever the spinbox value changes. Updates the preview thumbnail. """
        page = int(self._selector_adjustment.props.value)
        if page != self._thumbnail_page:
            self._update_thumbnail(page)
        self._follow_page()

    def _size_changed_cb(self, *args: object) -> None:
        # Window cannot be scaled down unless the size request is reset
        self.set_size_request(-1, -1)
        # Store dialog size
        prefs['pageselector width'] = self.get_width() or prefs['pageselector width']
        prefs['pageselector height'] = self.get_height() or prefs['pageselector height']

        self._update_thumbnail(int(self._selector_adjustment.props.value))

    def _page_text_changed(self, control: Gtk.SpinButton,
                           *args: object) -> None:
        """ Called when the page selector has been changed. Used to instantly update
            the preview thumbnail when entering page numbers by hand. """
        if control.get_text().isdigit():
            page = int(control.get_text())
            if page > 0 and page <= self._number_of_pages:
                control.set_value(page)

    #: The keys that answer the dialog from the page number.
    _ENTER_KEYS = (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_ISO_Enter)

    def _enter_pressed(self, controller: Gtk.EventControllerKey,
                       keyval: int, keycode: int,
                       state: Gdk.ModifierType) -> bool:
        """Go to the page typed, past the last page to the last one."""
        if keyval not in self._ENTER_KEYS:
            return Gdk.EVENT_PROPAGATE
        self.response(Response.OK)
        return Gdk.EVENT_STOP

    def _stop_thumbnailing(self, *args: object) -> None:
        self._thread.stop()
        self._window.filehandler.file_available -= self._file_available

    def _response(self, widget: Gtk.Widget, event: int,
                  *args: object) -> None:
        if event == Response.OK:
            # A number typed is taken only when the field loses the
            # focus or Enter is pressed: Go reached by its access key,
            # Alt+G, does neither, and a number past the last page,
            # which typing leaves alone, would have been dropped.
            self._page_spinner.update()
            self._window.jump_to_page(int(self._selector_adjustment.props.value))

        self._window.imagehandler.page_available -= self._page_available
        self.destroy()

    def _update_thumbnail(self, page: int) -> None:
        """ Trigger a thumbnail update. """
        # The picture's size in the screen's pixels, which is what the
        # preview is made with.
        scale = self._window.device_scale()
        width = round(self._image_preview.get_width() * scale)
        height = round(self._image_preview.get_height() * scale)
        self._thumbnail_page = page
        self._thread.clear_orders()
        self._thread.append_order((page, width, height, scale))

    def _generate_thumbnail(self, params: tuple[int, int, int, float]) -> None:
        """ Generate the preview thumbnail for the page selector.
        A page that is not available yet has no thumbnail, and the
        preview is then left empty. """
        page, width, height, scale = params

        pixbuf = self._window.imagehandler.get_thumbnail(page,
                                                         width=width, height=height, nowait=True)
        self._thumbnail_finished(page, pixbuf, scale)

    @callback.Callback
    def _thumbnail_finished(self, page: int,
                            pixbuf: "GdkPixbuf.Pixbuf | None",
                            scale: float = 1) -> None:
        # Don't bother if we changed page in the meantime.
        if page == self._thumbnail_page:
            # get_thumbnail() answers None for a page that has not been
            # extracted yet, which is nothing to make a texture of.
            self._image_preview.set_paintable(
                widgets.at_scale(image_tools.pixbuf_to_texture(pixbuf), scale)
                if pixbuf is not None else None)

    def _page_available(self, page: int) -> None:
        if page == int(self._selector_adjustment.props.value):
            self._update_thumbnail(page)

# vim: expandtab:sw=4:ts=4

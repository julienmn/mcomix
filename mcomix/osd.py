""" osd.py - Onscreen display showing currently opened file. """

import textwrap

from gi.repository import GLib, Graphene, Gtk
from gi.repository import Pango, PangoCairo

from mcomix import image_tools
from mcomix import status
from mcomix import widgets
from mcomix.i18n import _
from mcomix.preferences import prefs

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import cairo
    from mcomix import main


def _black_box(snapshot: Gtk.Snapshot, rect: tuple[int, int, int, int],
               alpha: float) -> "cairo.Context[cairo.Surface]":
    """Fill <rect> of <snapshot> black, <alpha> opaque, and return the
    cairo context, bounded by <rect>, for what goes on the box."""
    bounds = Graphene.Rect()
    bounds.init(*rect)
    cr = snapshot.append_cairo(bounds)
    black = image_tools.RGBA_BLACK
    cr.set_source_rgba(black.red, black.green, black.blue, alpha)
    cr.rectangle(*rect)
    cr.fill()
    return cr


class OnScreenDisplay:

    """ The OSD shows information such as currently opened file, archive and
    page in a black box drawn on the bottom end of the screen.

    The OSD will automatically be erased after TIMEOUT seconds.
    """

    TIMEOUT = 3

    #: What the OSD is called among the canvas' overlays.
    _OVERLAY = 'osd'

    def __init__(self, window: "main.MainWindow") -> None:
        #: MainWindow
        self._window = window
        #: Stores the last rectangle that was used to render the OSD
        self._last_osd_rect: tuple[int, int, int, int] | None = None
        #: The wait before the OSD is cleared away.
        self._timer = widgets.Timer(self.clear)

    def show(self, text: str) -> None:
        """ Shows the OSD on the lower portion of the image window. """

        # Determine text to draw
        text = self._wrap_text(text)
        layout = self._window.page_area.create_pango_layout(text)

        # Set up font information
        font = layout.get_context().get_font_description()
        if font is None:
            # A context that describes no font of its own: there is
            # still one to scale, it is simply the default.
            font = Pango.FontDescription()
        font.set_weight(Pango.Weight.BOLD)
        layout.set_alignment(Pango.Alignment.CENTER)

        # Scale font to fit within the screen size
        max_width, max_height = self._window.get_visible_area_size()
        self._scale_font(font, layout, max_width)

        # Calculate surrounding box
        layout_width, layout_height = layout.get_pixel_size()
        offset_x, offset_y = self._window.scroll_offset()
        pos_x = max(int(max_width // 2) - int(layout_width // 2) +
                    int(offset_x), 0)
        pos_y = max(int(max_height) - int(layout_height * 1.1) +
                    int(offset_y), 0)

        rect = (pos_x - 10, pos_y - 20,
                layout_width + 20, layout_height + 20)

        self._draw_osd(layout, rect)

        self._last_osd_rect = rect
        self._timer.start(OnScreenDisplay.TIMEOUT * 1000)

    def clear(self) -> None:
        """ Removes the OSD. """
        self._timer.stop()
        self._clear_osd()

    def _wrap_text(self, text: str, width: int = 70) -> str:
        """Break <text> into lines of at most <width> characters.

        Each line is wrapped on its own so that the blank lines between
        the fields of the OSD survive: textwrap.wrap() answers an empty
        list for an empty string, which would run the fields together.
        """
        parts = text.split('\n')
        result = []

        for part in parts:
            if part:
                result.extend(textwrap.wrap(part, width))
            else:
                result.append(part)

        return "\n".join(result)

    def _clear_osd(self) -> None:
        """ Take the OSD off the pages again. """

        if not self._last_osd_rect:
            return

        self._window.page_area.set_overlay(self._OVERLAY, None)
        self._last_osd_rect = None

    def _scale_font(self, font: Pango.FontDescription, layout: Pango.Layout,
                    max_width: int) -> None:
        """Set the font of <layout> to the largest size the text fits at.

        Sizes are tried from 10 points to 60 inclusive in steps of five,
        and the first one wider than <max_width> ends the search with
        the size before it put back.  A size can only be tried by laying
        the text out at it, so <font> and <layout> are both left holding
        the answer.
        """

        SIZE_MIN, SIZE_MAX = 10, 60
        for font_size in range(SIZE_MIN, SIZE_MAX + 1, 5):
            old_size = font.get_size()
            font.set_size(font_size * Pango.SCALE)
            layout.set_font_description(font)

            if layout.get_pixel_size()[0] > max_width:
                font.set_size(old_size)
                layout.set_font_description(font)
                break

    def _draw_osd(self, layout: Pango.Layout,
                  rect: tuple[int, int, int, int]) -> None:
        """Draw the text of <layout> in white on a black box at <rect>."""

        # The canvas draws the OSD over the pages, with cairo from the
        # snapshot, and works out for itself what that damages.
        def draw(snapshot: Gtk.Snapshot) -> None:
            cr = _black_box(snapshot, rect, 1.0)
            extents = layout.get_extents()[0]
            white = image_tools.RGBA_WHITE
            cr.set_source_rgb(white.red, white.green, white.blue)
            cr.translate(rect[0] + extents.x / Pango.SCALE,
                         rect[1] + extents.y / Pango.SCALE)
            PangoCairo.update_layout(cr, layout)
            PangoCairo.show_layout(cr, layout)

        self._window.page_area.set_overlay(self._OVERLAY, draw)

def time_of_day(now: GLib.DateTime) -> str:
    """The hour and minute of <now>, on a twelve-hour clock with AM or
    PM where the language writes one, on a 24-hour clock elsewhere: the
    locale's own time format carries the seconds too."""
    if now.format('%p'):
        return now.format('%-I:%M %p') or ''
    return now.format('%H:%M') or ''


class PageCounter:

    """The pages on screen and the book's length, in the corner of the
    view while the window fills the screen (upstream feature request
    81), where the status bar is hidden and the OSD only comes on Tab.

    Drawn as an overlay on the canvas, which draws overlays after
    moving them by how far the view is scrolled: the position is worked
    out at each draw, from the scroll offset then, so the counter stays
    in the corner as the page scrolls under it.
    """

    #: What the counter is called among the canvas' overlays.
    _OVERLAY = 'page counter'
    #: Pixels between the counter and the edges of the view.
    _MARGIN = 12
    #: Seconds the counter stays after a page turn, where it is set to go.
    TIMEOUT = 3
    #: What 'page counter' says: never, always, or after a page turn.
    NEVER, ALWAYS, AFTER_TURN = 0, 1, 2

    def __init__(self, window: "main.MainWindow") -> None:
        self._window = window
        #: The pages the counter last showed, the time left out.
        self._pages = ''
        self._text = ''
        self._shown = False
        self._timer = widgets.Timer(self._hide)
        #: Puts the next minute on a counter that stays.
        self._clock = widgets.Timer(lambda: self.update(again=True))

    def update(self, again: bool = False) -> None:
        """Show the counter, or take it away, as the window now asks.

        Where 'page counter' is AFTER_TURN, it shows when the pages on
        screen change and goes again TIMEOUT seconds later, as CDisplayEx
        does it (the comment of 2026-10-09 on feature request 81); a
        redraw of the same pages does not bring it back.  <again> shows
        it whatever it said before, for the preferences that change.
        """
        window = self._window
        pages = window.pages_read() if window.filehandler.file_loaded \
            else []
        if not (prefs['page counter'] != self.NEVER and pages
                and window.is_fullscreen()):
            self._pages = self._text = ''
            self._hide()
            return
        text = status.format_page_number(
            pages, window.imagehandler.get_number_of_pages())
        if text == self._pages and not again:
            return
        self._pages = text
        self._clock.stop()
        now = GLib.DateTime.new_now_local() \
            if prefs['page counter clock'] else None
        if now is not None:
            text = '%s   %s' % (text, time_of_day(now))
            if prefs['page counter'] == self.ALWAYS:
                self._clock.start(
                    (60 - now.get_second()) * 1000
                    - now.get_microsecond() // 1000)
        self._text = text
        layout = window.page_area.create_pango_layout(text)
        window.page_area.set_overlay(
            self._OVERLAY, lambda snapshot: self._draw(snapshot, layout))
        self._shown = True
        if prefs['page counter'] == self.AFTER_TURN:
            self._timer.start(self.TIMEOUT * 1000)
        else:
            self._timer.stop()

    def text(self) -> str:
        """What the counter says, or nothing while it is not shown."""
        return self._text if self._shown else ''

    def _hide(self) -> None:
        """Take the counter off the page, keeping what it said, so that
        the same pages drawn again do not put it back."""
        self._timer.stop()
        self._clock.stop()
        self._shown = False
        self._window.page_area.set_overlay(self._OVERLAY, None)

    def _draw(self, snapshot: Gtk.Snapshot, layout: Pango.Layout) -> None:
        """Draw <layout>, white on a dark box, in the lower right corner
        of what is on screen now."""
        width, height = layout.get_pixel_size()
        view_width, view_height = self._window.get_visible_area_size()
        offset_x, offset_y = self._window.scroll_offset()
        pad = 6
        rect = (int(offset_x) + view_width - width - 2 * pad - self._MARGIN,
                int(offset_y) + view_height - height - 2 * pad - self._MARGIN,
                width + 2 * pad, height + 2 * pad)
        cr = _black_box(snapshot, rect, 0.6)
        white = image_tools.RGBA_WHITE
        cr.set_source_rgb(white.red, white.green, white.blue)
        cr.move_to(rect[0] + pad, rect[1] + pad)
        PangoCairo.update_layout(cr, layout)
        PangoCairo.show_layout(cr, layout)


class LeaveFullscreenButton:

    """A button in the corner of the view that leaves fullscreen, there
    while the mouse moves and for a moment after (upstream feature
    requests 86 and 135).

    The menu bar and the tool bar are hidden while the window fills the
    screen, which left a reader holding only the mouse with the
    right-click menu as the one way out.  The button comes and goes with
    the pointer: it stays as long after the mouse rests as the pointer
    does, the preference "pointer hide delay", and for good at 0.
    """

    #: Pixels between the button and the edges of the view.
    _MARGIN = 12

    def __init__(self, window: "main.MainWindow") -> None:
        self._window = window
        self._timer = widgets.Timer(self._time_up)
        #: Whether the pointer is on the button, which keeps it there.
        self._inside = False
        button = Gtk.Button.new_from_icon_name('view-restore-symbolic')
        button.set_tooltip_text(_('Leave fullscreen'))
        button.add_css_class('osd')
        button.add_css_class('circular')
        button.set_halign(Gtk.Align.END)
        button.set_valign(Gtk.Align.START)
        button.set_margin_top(self._MARGIN)
        button.set_margin_end(self._MARGIN)
        # The keys are the page area's, and a click on the button must
        # not take them from it.
        button.set_focusable(False)
        button.set_focus_on_click(False)
        button.set_visible(False)
        button.connect('clicked', self._clicked)
        motion = Gtk.EventControllerMotion()
        motion.connect('enter', self._entered)
        motion.connect('leave', self._left)
        button.add_controller(motion)
        #: The button, for the window to lay over the page area.
        self.widget = button

    def pointer_moved(self) -> None:
        """Show the button for a while, where there is a fullscreen to
        leave."""
        if not self._window.is_fullscreen():
            return
        self.widget.set_visible(True)
        self._timer.start(prefs['pointer hide delay'])

    def delay_changed(self) -> None:
        """Start the shown button's wait again under the new delay, so
        that one kept for good by 0 goes once there is a delay."""
        if self.widget.get_visible() and not self._inside:
            self.pointer_moved()

    def update(self) -> None:
        """Take the button away once the window no longer fills the
        screen."""
        if not self._window.is_fullscreen():
            self._hide()

    def release(self) -> None:
        """Stop the timer, for a window that is going."""
        self._timer.stop()

    def _clicked(self, button: Gtk.Button) -> None:
        self._hide()
        self._window.actiongroup.get_action('leave_fullscreen').activate()

    def _entered(self, controller: Gtk.EventControllerMotion,
                 x: float, y: float) -> None:
        self._inside = True

    def _left(self, controller: Gtk.EventControllerMotion) -> None:
        self._inside = False
        # The pointer is over the page again or outside the window, and
        # only the first of the two would say so.
        self.pointer_moved()

    def _time_up(self) -> None:
        if not self._inside:
            self._hide()

    def _hide(self) -> None:
        self._timer.stop()
        self._inside = False
        self.widget.set_visible(False)

# vim: expandtab:sw=4:ts=4

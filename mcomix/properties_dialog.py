"""properties_dialog.py - Properties dialog that displays information about the archive/file."""

from gi.repository import Gtk
import os
import time
import stat
import sys
try:
    import pwd
    _has_pwd = True
except ImportError:
    # Running on non-Unix machine.
    _has_pwd = False

from mcomix.dialog import Dialog
from mcomix import comicinfo
from mcomix import i18n
from mcomix import log
from mcomix import archive_tools
from mcomix import properties_page
from mcomix import widgets
from mcomix import tools
from mcomix.i18n import _
from mcomix.dialog import Response

from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mcomix import main


class _PropertiesDialog(Dialog):

    def __init__(self, window: "main.MainWindow") -> None:

        super().__init__(title=_('Properties'), transient_for=window)
        self.add_buttons(_('_Close'), Response.CLOSE)

        self._window = window
        self.set_default_size(500, 430)
        self.set_default_response(Response.CLOSE)
        notebook = Gtk.Notebook()
        widgets.set_border(self, 4)
        widgets.set_border(notebook, 6)
        widgets.pack(self.get_content_area(), notebook, True, True, 0)

        self._notebook = notebook
        self._archive_page = properties_page._Page()
        self._image_page = properties_page._Page()
        notebook.append_page(self._image_page, Gtk.Label(label=_('Image')))
        #: Where the archive's ComicInfo.xml is extracted to, while the
        #: Archive page is waiting for it to come out; None otherwise.
        self._awaited_comicinfo: str | None = None
        self._update_archive_page()
        self._window.page_changed += self._on_page_change
        self._window.filehandler.file_opened += self._on_book_change
        self._window.filehandler.file_closed += self._on_book_change
        self._window.filehandler.file_available += self._on_file_available
        self._window.imagehandler.page_available += self._on_page_available
        # 'unrealize' rather than 'destroy', which GTK4 emits only when
        # the last reference to the window goes - whenever Python's
        # collector gets round to it, not when the window is closed.
        self.connect('unrealize', self._stop_following)

        self.set_visible(True)

    def _stop_following(self, *args: object) -> None:
        """Stop hearing about the book, which a closed dialog shows nothing of.

        The callbacks hold the dialog only weakly, but a destroyed dialog
        is not collected, and one left listening would go on reading
        every page turned and every book opened, once for each time it
        had been opened.
        """
        self._window.page_changed -= self._on_page_change
        self._window.filehandler.file_opened -= self._on_book_change
        self._window.filehandler.file_closed -= self._on_book_change
        self._window.filehandler.file_available -= self._on_file_available
        self._window.imagehandler.page_available -= self._on_page_available

    def _on_page_change(self) -> None:
        self._update_image_page()

    def _on_book_change(self) -> None:
        self._update_archive_page()

    def _on_file_available(self, paths: Sequence[str]) -> None:
        """Describe the archive again once its ComicInfo.xml is out."""
        if self._awaited_comicinfo is not None and self._awaited_comicinfo in paths:
            self._update_archive_page()

    def _on_page_available(self, page_number: int) -> None:
        if page_number == 1:
            self._update_page_image(self._archive_page, 1)
        current_page_number = self._window.imagehandler.get_current_page()
        if current_page_number == page_number:
            self._update_image_page()

    def _offer_archive_page(self, offer: bool) -> None:
        """Show or hide the Archive tab, and the tabs with it.

        A loose image is in no archive, so the page stood empty; with
        only the Image page left there is nothing to choose between, so
        the tabs go as well and the dialog is what it is about.
        """
        shown = self._notebook.page_num(self._archive_page)
        if offer and shown == -1:
            self._notebook.insert_page(self._archive_page,
                                       Gtk.Label(label=_('Archive')), 0)
        elif not offer and shown != -1:
            self._notebook.remove_page(shown)
        self._notebook.set_show_tabs(self._notebook.get_n_pages() > 1)

    def _update_archive_page(self) -> None:
        self._update_image_page()
        page = self._archive_page
        page.reset()
        self._awaited_comicinfo = None
        window = self._window
        self._offer_archive_page(window.filehandler.archive_type is not None)
        if window.filehandler.archive_type is None:
            return
        # In case it's not ready yet, bump the cover extraction
        # in front of the queue.
        path = window.imagehandler.get_path_to_page(1)
        if path is not None:
            window.filehandler.ask_for_files([path])
        self._update_page_image(page, 1)
        filename = window.filehandler.get_pretty_current_filename()
        page.set_filename(filename)
        path = window.filehandler.get_path_to_base()
        pages = window.imagehandler.get_number_of_pages()
        comments = window.filehandler.get_number_of_comments()
        ngettext = i18n.get_translation().ngettext
        main_info = (
            ngettext('%d page', '%d pages', pages) % pages,
            ngettext('%d comment', '%d comments', comments) % comments,
            archive_tools.describe(path or '', window.filehandler.archive_type)
        )
        page.set_main_info(main_info)
        if path is not None:
            self._update_page_secondary_info(page, path, self._described())

    def _described(self) -> list[tuple[str, str]]:
        """The rows the archive's ComicInfo.xml adds to the Archive page.

        Nothing until the file is out of the archive.  Rather than hold
        the dialog up while it is extracted, it is asked for at the front
        of the queue and the page is described again when it arrives.
        """
        filehandler = self._window.filehandler
        carried = comicinfo.carried(filehandler.get_member_names())
        if carried is None:
            return []
        path = carried[0]
        if not filehandler.file_is_available(path):
            self._awaited_comicinfo = path
            filehandler.ask_for_files([path])
            return []
        return comicinfo_rows(comicinfo.describe(path))

    def _update_image_page(self) -> None:
        page = self._image_page
        page.reset()
        window = self._window
        if not window.imagehandler.page_is_available():
            return
        self._update_page_image(page)
        path = window.imagehandler.get_path_to_page()
        if path is None:
            # A page that is available has a file behind it; this is
            # what says so to a reader as well as to the checker.
            return
        filename = os.path.basename(path)
        page.set_filename(filename)
        width, height = window.imagehandler.get_size()
        main_info = (
            '%dx%d px' % (width, height),
            window.imagehandler.get_mime_name() or '',
        )
        page.set_main_info(main_info)
        self._update_page_secondary_info(page, path)

    def _update_page_image(self, page: properties_page._Page,
                           page_number: int | None = None) -> None:
        if not self._window.imagehandler.page_is_available(page_number):
            return
        # 128 of the window's pixels, made with the screen's.
        scale = self._window.device_scale()
        side = round(128 * scale)
        thumb = self._window.imagehandler.get_thumbnail(page_number,
                                                        width=side, height=side)
        if thumb is None:
            # The page is there but its thumbnail could not be made.
            return
        page.set_thumbnail(thumb, scale)

    def _update_page_secondary_info(
            self, page: properties_page._Page, location: str,
            described: Sequence[tuple[str, str]] = ()) -> None:
        """Fill the rows under the page's main box: what <described>
        says about the comic, then where the file at <location> is and
        what the file system knows of it.
        """
        page.set_secondary_info([*described, *file_rows(location)])


def comicinfo_rows(
        described: Sequence[tuple[str, str]]) -> list[tuple[str, str]]:
    """The rows for what comicinfo.describe() read from a ComicInfo.xml,
    under the labels a reader knows them by.

    The library's book properties show a book's ComicInfo.xml in the
    same rows.
    """
    labels = {
        'Series': _('Series'),
        # TRANSLATORS: Which issue of its series a comic is, as the
        # archive's ComicInfo.xml gives it.
        'Number': _('Number'),
        'Title': _('Title'),
        'Writer': _('Writer'),
        # TRANSLATORS: Which volume of its series a comic is, as the
        # archive's ComicInfo.xml gives it.
        'Volume': _('Volume'),
        'Year': _('Year'),
        # TRANSLATORS: Who drew the comic: ComicInfo.xml's Penciller.
        'Penciller': _('Artist'),
        'Publisher': _('Publisher'),
        # TRANSLATORS: What kind of story a comic is (crime, romance,
        # science fiction), as the archive's ComicInfo.xml gives it.
        'Genre': _('Genre'),
        # TRANSLATORS: The keywords an archive's ComicInfo.xml gives a
        # comic.
        'Tags': _('Tags'),
        # TRANSLATORS: Who appears in a comic, as the archive's
        # ComicInfo.xml lists them.
        'Characters': _('Characters'),
        # TRANSLATORS: Which ages a comic is for ("Teen", "Adults Only
        # 18+"), as the archive's ComicInfo.xml gives it.
        'AgeRating': _('Age rating'),
        # TRANSLATORS: What happens in a comic, in a paragraph, as the
        # archive's ComicInfo.xml gives it.
        'Summary': _('Summary'),
    }
    return [(labels[field], text) for field, text in described]


def _through_link(path: str) -> bool:
    """Whether <path>, or a folder it lies in, is a symbolic link or a
    Windows junction: whether its file is somewhere else.  A drive
    letter mapped to a network share is neither, though
    os.path.realpath() writes it as the share's path."""
    while True:
        if os.path.islink(path) or os.path.isjunction(path):
            return True
        parent = os.path.dirname(path)
        if parent == path:
            return False
        path = parent


def file_rows(location: str) -> list[tuple[str, str]]:
    """Where the file at <location> is and what the file system knows
    of it, as rows for a properties page: its folder, the file a link
    leads to where it was reached through one, then its size, its dates
    and, outside Windows, its permissions and owner.  The folder alone
    where the file cannot be read.

    A hard link is not told apart: each name of the file is as much
    the file as any other, and finding the others would mean searching
    the whole file system.

    The library's book properties describe a book's file by the same
    rows.
    """
    rows = [
        (_('Location'), i18n.to_display_string(i18n.to_unicode(os.path.dirname(location)))),
    ]
    if _through_link(os.path.abspath(location)):
        rows.append((_('Link target'), i18n.to_display_string(
            i18n.to_unicode(os.path.realpath(location)))))
    try:
        stats = os.stat(location)
    except OSError as error:
        log.debug('Could not stat "%s": %s', location, error)
        return rows
    # The number where there is no name for it: a file brought from
    # another system may belong to a user this one does not know.
    uid = str(stats.st_uid)
    if _has_pwd:
        try:
            uid = pwd.getpwuid(stats.st_uid).pw_name
        except KeyError:
            pass
    rows.extend((
        (_('Size'), tools.format_byte_size(stats.st_size)),
        (_('Accessed'), time.strftime('%Y-%m-%d, %H:%M:%S',
                                      time.localtime(stats.st_atime))),
        (_('Modified'), time.strftime('%Y-%m-%d, %H:%M:%S',
                                      time.localtime(stats.st_mtime))),
    ))
    # Windows keeps neither: os.stat() there gives every file the
    # owner 0, and permission bits made up from the read-only
    # attribute alone, which said nothing true.
    if sys.platform != 'win32':
        rows.extend((
            # As ls -l writes them; oct() wrote Python's own "0o644".
            (_('Permissions'), stat.filemode(stats.st_mode)),
            (_('Owner'), uid)
        ))
    return rows

# vim: expandtab:sw=4:ts=4

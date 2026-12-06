"""webp_dialog.py - "Make pages smaller without loss...", in the library and
the main window's File menu.

The library's command may be given a few books or the whole of a large library,
which takes hours.  So it asks first, saying how many books will be
written again; shows how far it is over all of them and within the one
being written, how much room it has saved and about how long is left;
can be stopped, which keeps every book already done and leaves the one
being written as it was; and ends with a summary that counts the books
left alone by reason rather than naming thousands of them.  "Save Log"
then writes out every book by what became of it, with the files left
out of a book for being damaged and why each failure failed.

It keeps one width whatever the name of the book being written, and
the summary wraps and scrolls, so that neither a long name nor a long
list of failures pushes the window, and its buttons, off the screen.

The books are written one at a time on a thread of their own, each
with its pages encoded in parallel (mcomix.webp_books).  What is kept
by the name of a page - bookmarks, marks, turns, the chosen cover, the
page a book was left at - is the caller's to bring along, on the main
thread as soon as each book is written, so a stop or a crash later loses
none of it.
"""

import collections
import concurrent.futures
import errno
import math
import os
import shutil
import tempfile
import threading
import time

from gi.repository import GLib, Gtk, Pango

from mcomix import archive_packer
from mcomix import constants
from mcomix import file_chooser_simple_dialog
from mcomix import i18n
from mcomix import log
from mcomix import message_dialog
from mcomix import page_shrink
from mcomix import tools
from mcomix import webp_books
from mcomix import widgets
from mcomix.dialog import Dialog, Response
from mcomix.i18n import _
from mcomix.preferences import prefs

from collections.abc import Callable, Sequence

#: How often the progress is brought up to date, in milliseconds.
_TICK_MS = 250

#: How long the books must have been worked on before a time left is
#: guessed, in seconds: the first books say little about the rest.
_GUESS_AFTER = 10.0

#: The most books named in the summary as not written for a failure.
_FAILURES_NAMED = 10

#: How wide the window is, in pixels, and how many characters its text
#: asks for at most: what it holds wraps or is cut short to fit.
_WIDTH = 480
_CHARACTERS = 40

#: How high the summary grows before it scrolls, in pixels.
_SUMMARY_HEIGHT = 320

#: How many books are written at once.  A book's pages are made several
#: at once, a thread for each processor, but its last ones are made
#: with the processors idle beside them, and its unpacking and packing
#: take one: the next book is begun meanwhile.  Over eight books of 24
#: pages shrunk on 24 processors, one at a time took 16.5 s, two 12.2 s
#: and three 11.4 s; over four of 96 pages, 25.4 s and 22.3 s; eight of
#: 24 PNG pages made lossless WebP, 63.0 s and 59.3 s.
_BOOKS_AT_ONCE = 2

#: The share of the free room in the folder books are unpacked in that
#: the books being written at once may take.  The folder is often a
#: tmpfs, in memory: a repack of many large books at once would fill it.
_UNPACK_SHARE = 0.5

#: What _ProgressDialog._write() answers with for a book: what was done
#: to it, why it was left alone, or None where it failed; the error that
#: says why; whether a file in it could not be read.
_Written = tuple["webp_books.Converted | str | None", str, bool]

#: What answers "Save Log".
_SAVE_LOG = Response.APPLY

#: What answers "Select Books with Errors".
_SELECT = Response.ACCEPT


def offer(parent: Gtk.Window, books: Sequence[str],
          written: "Callable[[str, webp_books.Converted], None]",
          open_book: Callable[[], "str | None"] = lambda: None,
          start: "Callable[[Callable[[], None]], None]" = lambda run: run(),
          finished: Callable[[], None] = lambda: None,
          select: "Callable[[list[str]], None] | None" = None,
          repack: bool = False, chain: bool = False) -> None:
    """Ask whether to store the PNG pages of <books> as WebP, and do it
    if the reader says yes; with <repack>, whether to write each of them
    again as a ZIP instead (webp_books.convert()).

    <written> is called on the main thread with the path of each book
    written again and what was done to it.  <open_book> answers with
    the path of a book to leave alone - the one the main window reads,
    where the library asks.  Once the reader has said yes, <start> is
    given what starts the work, to call when the books are ready to be
    read, or never.  <finished> is called on the main thread once the
    work has ended, however it ended.  Where <select> is given, the
    summary offers to show the books it found faults in, and it is
    called with their paths.

    With <chain>, as the library asks, the question offers the other
    step too: repacking as a ZIP besides making pages smaller without
    loss, or that besides repacking, ticked to begin with where the
    preference that does it when saving is on, for this run only.
    """
    count = len(books)
    if not count:
        return
    dialog = message_dialog.MessageDialog(parent, modal=True)
    ngettext = i18n.get_translation().ngettext
    if repack:
        dialog.set_text(
            ngettext('Repack %d book as a ZIP?',
                     'Repack %d books as ZIP?', count) % count,
            _('Each book is written again as a ZIP, with every file in it '
              'as it was: pages already compressed are stored, the rest '
              'compressed. A RAR, 7z or tar book is replaced by the ZIP, '
              'named .cbz in place of .cbr, .cb7 or .cbt, and .zip in place '
              'of any other extension. A ZIP is replaced where that makes it '
              'smaller or faster to read.'))
        do = _('_Repack')
    else:
        dialog.set_text(
            ngettext('Make the pages of %d book smaller?',
                     'Make the pages of %d books smaller?', count) % count,
            _('Each book is written again, with every PNG or GIF page that '
              'is smaller as a lossless WebP and every JPEG page optimised '
              'without loss. Some other comic readers cannot show WebP '
              'pages.'))
        do = _('_Make Smaller')
    # Left alone by default: the archive written over, or removed for its
    # ZIP, would take with it what can still be got out of the file.
    without_damaged = Gtk.CheckButton(
        label=_('Also write books that have damaged files, leaving those '
                'files out'),
        active=prefs['write without damaged files'])
    dialog.get_content_area().append(without_damaged)
    other = None
    if chain:
        other = lossless_tick() if repack else repack_tick()
        dialog.get_content_area().append(other)
    dialog.add_confirmation_buttons(_('_Cancel'), Response.CANCEL,
                                    do, Response.OK)
    chained = False

    def run() -> None:
        _ProgressDialog(parent, list(books), open_book, written, finished,
                        select, repack=repack or chained,
                        without_damaged=prefs['write without damaged files'],
                        lossless=not repack or chained)

    def answered(response: int) -> None:
        nonlocal chained
        if response == Response.OK:
            prefs['write without damaged files'] = without_damaged.get_active()
            chained = other is not None and other.get_active()
            start(run)
    dialog.run_async(answered)


def lossless_tick() -> Gtk.CheckButton:
    """"Also make the pages smaller without loss", ticked where saving
    does it ('png pages as webp when saving')."""
    return Gtk.CheckButton(
        label=_('Also make the pages smaller without loss'),
        active=prefs['png pages as webp when saving'])


def repack_tick() -> Gtk.CheckButton:
    """"Also repack each book as a ZIP", ticked where saving does it
    ('save archive format' always a ZIP)."""
    return Gtk.CheckButton(
        label=_('Also repack each book as a ZIP'),
        active=prefs['save archive format'] == constants.SAVE_ALL_AS_ZIP)


def write(parent: Gtk.Window, books: list[str],
          open_book: Callable[[], "str | None"],
          written: "Callable[[str, webp_books.Converted], None]",
          finished: Callable[[], None],
          select: "Callable[[list[str]], None] | None" = None,
          shrink: "page_shrink.Shrink | None" = None,
          trash: bool = True, lossless: bool = False,
          repack: bool = False,
          refused: webp_books.Refused = webp_books.Refused.LEAVE) -> None:
    """Write <books> again, showing how far it is, as offer() does once
    the reader has said yes; with the pages over the limit of <shrink>
    shrunk, where it is given (mcomix.shrink_dialog), instead of made
    smaller without loss, and with <lossless> and <repack> the other
    pages made smaller without loss and the book repacked as a ZIP too.
    <refused> is as webp_books.convert() takes it."""
    _ProgressDialog(parent, books, open_book, written, finished, select,
                    shrink, repack=repack, trash=trash,
                    lossless=lossless if shrink is not None else None,
                    refused=refused)


def left_line(reason: str, count: int) -> str:
    """The summary's line for <count> books left alone for <reason>."""
    return i18n.get_translation().ngettext(
        '%(count)d book left as it was: %(reason)s',
        '%(count)d books left as they were: %(reason)s',
        count) % {'count': count, 'reason': reason}


#: What a write fails with once the disk has no room left for it, or the
#: reader's quota none: every book after it would fail the same way.
_NO_ROOM = frozenset((errno.ENOSPC, getattr(errno, 'EDQUOT', errno.ENOSPC)))


def stopped_line(count: int) -> str:
    """The summary's line for <count> books a stop left unread."""
    return i18n.get_translation().ngettext(
        'Stopped with %d book not yet looked at',
        'Stopped with %d books not yet looked at', count) % count


class _ProgressDialog(Dialog):

    """How far the books are, with a Stop button; the summary once
    they are done."""

    stays_until_destroyed = True

    def __init__(self, parent: Gtk.Window, books: list[str],
                 open_book: Callable[[], "str | None"],
                 written: "Callable[[str, webp_books.Converted], None]",
                 finished: Callable[[], None],
                 select: "Callable[[list[str]], None] | None" = None,
                 shrink: "page_shrink.Shrink | None" = None,
                 repack: bool = False,
                 without_damaged: bool = False,
                 trash: bool = True,
                 lossless: "bool | None" = None,
                 refused: webp_books.Refused = webp_books.Refused.LEAVE
                 ) -> None:
        super().__init__(title=_('Shrinking pages') if shrink is not None
                         else _('Repacking books as ZIP') if repack
                         else _('Making pages smaller'),
                         transient_for=parent, modal=True,
                         destroy_with_parent=True)
        self._shrink = shrink
        self._repack = repack
        self._lossless = lossless
        self._without_damaged = without_damaged
        self._trash = trash
        self._refused = refused
        self._books = books
        self._open_book = open_book
        self._written = written
        self._finished_with = finished
        self._select = select
        self._stop = threading.Event()
        # Written by the thread, read by the tick; a read between two
        # writes is a moment out of date, nothing worse.
        #: The books handed over, and how far each book is.
        self._index = 0
        self._fractions = [0.0] * len(books)
        # Kept on the main thread, from what the thread hands over.
        #: The books written, each with what was done to it.
        self._stored: list[tuple[str, webp_books.Converted]] = []
        self._saved = 0
        self._left: dict[str, list[str]] = {}
        #: The books left alone because their file could not be read.
        self._unreadable: set[str] = set()
        #: The books that could not be written, each with why.
        self._failed: list[tuple[str, str]] = []
        #: Whether the books stopped at one there was no room to write.
        self._disk_full = False
        self._started = time.monotonic()
        #: Whether the books are done, or stopped, and the summary shown.
        self.finished = False

        self.add_buttons(_('_Stop'), Response.CANCEL)
        self.set_default_response(Response.CANCEL)
        # Not resizable, so that it takes the height of what it shows;
        # the width is held where it is by the text asking for no more.
        self.set_size_request(_WIDTH, -1)
        self.set_resizable(False)
        widgets.set_border(self, 12)
        self.connect('response', self._response)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._book = Gtk.Label(xalign=0, max_width_chars=_CHARACTERS)
        self._book.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self._bar = Gtk.ProgressBar(show_text=True)
        self._status = Gtk.Label(xalign=0, yalign=0, wrap=True,
                                 wrap_mode=Pango.WrapMode.WORD_CHAR,
                                 max_width_chars=_CHARACTERS)
        summary = Gtk.ScrolledWindow(
            hscrollbar_policy=Gtk.PolicyType.NEVER,
            propagate_natural_height=True,
            max_content_height=_SUMMARY_HEIGHT)
        summary.set_child(self._status)
        for widget in (self._book, self._bar, summary):
            box.append(widget)
        widgets.pack(self.get_content_area(), box, True, True, 0)

        self._tick = GLib.timeout_add(_TICK_MS, self._show_progress)
        self._show_progress()
        # Closed with the library: stop.  On unrealize, not destroy, which
        # GTK 4 emits again where the wrapper is finally collected - at
        # the interpreter's exit, which a Python handler then crashes.
        self.connect('unrealize', lambda dialog: dialog._stop.set())
        self._thread = threading.Thread(target=self._run,
                                        name='webp-books')
        self._thread.start()
        self.set_visible(True)

    def _books_at_once(self) -> int:
        """How many books are written at once.  A repack alone makes no
        page: each book takes one processor, to unpack, check and pack
        it, so one per processor are written at once.  Over eight books
        of 24 JPEG pages on 24 processors (at 0cc5708a), from 7z one at
        a time took 11.4 s, two 5.5 s, four 3.0 s and eight 1.7 s; from
        RAR 10.3, 5.1, 2.9 and 2.0 s.  Anything else makes pages, a
        thread for each processor already: _BOOKS_AT_ONCE."""
        if self._shrink is None and self._repack and not self._lossless:
            return tools.thread_count(0)
        return _BOOKS_AT_ONCE

    @staticmethod
    def _unpack_room() -> "int | None":
        """How many bytes the books being written at once may take
        between them, by their size: a share of the room in the folder
        they are unpacked in, or None where that cannot be told."""
        try:
            free = shutil.disk_usage(archive_packer.working_folder()
                                     or tempfile.gettempdir()).free
        except OSError:
            return None
        return int(free * _UNPACK_SHARE)

    def _run(self) -> None:
        """Write the books, _books_at_once() at a time while they fit in
        _unpack_room(), and hand each over in the order given; on the
        thread.  The next book is begun as soon as any is done, so that
        a large one does not hold the others up."""
        books = iter(enumerate(self._books))
        at_once = self._books_at_once()
        room = self._unpack_room()
        writing: collections.deque[
            tuple[str, int, "concurrent.futures.Future[_Written | None]"]] \
            = collections.deque()
        drawn: "tuple[int, str] | None" = None
        with concurrent.futures.ThreadPoolExecutor(
                max(1, min(at_once, len(self._books))),
                thread_name_prefix='webp-book') as pool:

            def begin_more() -> None:
                # None begun once stopped or the disk is full: the books
                # after are left unread.
                nonlocal drawn
                while not (self._stop.is_set() or self._disk_full):
                    running = [(size, future) for _path, size, future
                               in writing if not future.done()]
                    if len(running) >= at_once:
                        return
                    if drawn is None:
                        drawn = next(books, None)
                        if drawn is None:
                            return
                    index, path = drawn
                    try:
                        size = os.path.getsize(path)
                    except OSError:
                        size = 0
                    # One book is begun however large it is.
                    if running and room is not None \
                            and sum(taken for taken, _future in running) \
                            + size > room:
                        return
                    writing.append((path, size,
                                    pool.submit(self._write, index, path)))
                    drawn = None

            begin_more()
            while writing:
                running = [future for _path, _size, future in writing
                           if not future.done()]
                if not writing[0][2].done():
                    concurrent.futures.wait(
                        running, return_when=concurrent.futures.FIRST_COMPLETED)
                while writing and writing[0][2].done():
                    path, _size, future = writing.popleft()
                    written = future.result()
                    self._index += 1
                    # A book written beside the one stopped is handed
                    # over all the same: it is no longer what it was.
                    if written is not None:
                        GLib.idle_add(self._book_done, path, *written)
                begin_more()
        GLib.idle_add(self._finished)

    def _write(self, index: int, path: str) -> "_Written | None":
        """Write the book at <path>, the <index>th, and answer with what
        _book_done() is to be told of it; None once stopped first.  On a
        thread of the pool."""
        # The book written, why it was left alone, or None where it could
        # not be written, for the error that says why.
        outcome: "webp_books.Converted | str | None"
        error = ''
        unreadable = False

        def progress(fraction: float) -> None:
            self._fractions[index] = fraction
        try:
            open_book = self._open_book()
            if open_book is not None and \
                    os.path.abspath(open_book) == os.path.abspath(path):
                raise webp_books.Skipped(_('open in the main window'))
            outcome = webp_books.convert(path, self._stop, progress,
                                         self._shrink, self._repack,
                                         self._without_damaged,
                                         self._trash, self._lossless,
                                         self._refused)
        except archive_packer.Cancelled:
            return None
        except webp_books.Skipped as reason:
            outcome = str(reason)
            unreadable = reason.damaged
            log.info('Left "%s" as it was: %s',
                     i18n.to_display_string(path), reason)
        except OSError as failure:
            outcome, error = None, str(failure)
            log.warning(_('! Could not save the archive %(archivefile)s: '
                          '%(error)s'),
                        {'archivefile': path, 'error': failure})
            # Each book after it would be unpacked only to fail the same
            # way, filling the folder it is unpacked in too.
            if failure.errno in _NO_ROOM:
                self._disk_full = True
        except Exception as failure:
            # A fault of MComix's own: uncaught, it ended the thread, and
            # the window waited for the books ever after, Stop and all.
            # The book is as it was (convert() writes over it only once
            # all of it is written).
            outcome, error = None, str(failure) or type(failure).__name__
            log.error('Could not write "%s"', i18n.to_display_string(path),
                      exc_info=failure)
        finally:
            self._fractions[index] = 1.0
        return outcome, error, unreadable

    def _book_done(self, path: str,
                   outcome: "webp_books.Converted | str | None",
                   error: str, unreadable: bool = False) -> bool:
        if isinstance(outcome, webp_books.Converted):
            self._written(path, outcome)
            self._stored.append((path, outcome))
            self._saved += outcome.before - outcome.after
        elif outcome is not None:
            self._left.setdefault(outcome, []).append(path)
            if unreadable:
                self._unreadable.add(path)
        else:
            self._failed.append((path, error))
        return GLib.SOURCE_REMOVE

    def _disk_full_line(self) -> str:
        """Why the books stopped, and what makes room."""
        if self._shrink is not None and self._trash and self._stored:
            # A book moved to the trash keeps its room on the disk.
            return _('The disk is full. The books as they were are in the '
                     'trash, which holds their room until it is emptied.')
        return _('The disk is full.')

    def _done_line(self) -> str:
        count = len(self._stored)
        ngettext = i18n.get_translation().ngettext
        if self._shrink is None and self._repack and self._saved < 0:
            # A 7z, say, compresses better than a ZIP of the same files.
            line = ngettext('%(count)d book repacked as ZIP, %(size)s larger',
                            '%(count)d books repacked as ZIP, %(size)s larger',
                            count)
            return line % {'count': count,
                           'size': GLib.format_size(-self._saved)}
        if self._shrink is not None:
            line = ngettext('%(count)d book shrunk, %(size)s smaller',
                            '%(count)d books shrunk, %(size)s smaller', count)
        elif self._repack:
            line = ngettext('%(count)d book repacked as ZIP, %(size)s smaller',
                            '%(count)d books repacked as ZIP, %(size)s smaller',
                            count)
        else:
            line = ngettext(
                '%(count)d book stored with WebP pages, %(size)s smaller',
                '%(count)d books stored with WebP pages, %(size)s smaller',
                count)
        return line % {'count': count, 'size': GLib.format_size(self._saved)}

    def _damaged(self) -> list[tuple[str, webp_books.Converted]]:
        """The books written without the files in them that could not
        be read."""
        return [(path, converted) for path, converted in self._stored
                if converted.left_out]

    def _damaged_line(self, count: int) -> str:
        return i18n.get_translation().ngettext(
            '%d book stored without its damaged files',
            '%d books stored without their damaged files', count) % count

    def _kept(self) -> dict[str, list[str]]:
        """The books whose originals were moved to a trash folder MComix
        made, by that folder."""
        kept: dict[str, list[str]] = {}
        for path, converted in self._stored:
            if converted.kept_in is not None:
                kept.setdefault(converted.kept_in, []).append(path)
        return kept

    def _kept_line(self, folder: str, count: int) -> str:
        return i18n.get_translation().ngettext(
            '%(count)d original moved to %(folder)s',
            '%(count)d originals moved to %(folder)s', count) % {
                'count': count, 'folder': i18n.to_display_string(folder)}

    def faulty(self) -> list[str]:
        """The books found at fault, in the order they were given: those
        that could not be written, those written without their damaged
        files, and those that could not be read at all."""
        found = self._unreadable.union(
            path for path, _error in self._failed)
        found.update(path for path, _converted in self._damaged())
        return [path for path in self._books if path in found]

    def _not_looked_at(self) -> list[str]:
        """The books a stop left before they were looked at."""
        seen = {path for path, _converted in self._stored}
        seen.update(path for path, _error in self._failed)
        for paths in self._left.values():
            seen.update(paths)
        return [path for path in self._books if path not in seen]

    def _left_by_reason(self) -> list[tuple[str, list[str]]]:
        """The books left alone by why, the most common reason first."""
        return sorted(self._left.items(), key=lambda item: -len(item[1]))

    def _show_progress(self) -> bool:
        count = len(self._books)
        handed = self._index
        # Named: the first book not yet done.
        index = min(handed, count - 1)
        self._book.set_text('%d / %d · %s' % (
            index + 1, count, i18n.to_display_string(
                os.path.basename(self._books[index]))))
        done = (handed + sum(self._fractions[handed:])) / count
        self._bar.set_fraction(done)
        status = self._done_line()
        elapsed = time.monotonic() - self._started
        if elapsed >= _GUESS_AFTER and done > 0:
            minutes = math.ceil(elapsed * (1 - done) / done / 60)
            status += '\n' + i18n.get_translation().ngettext(
                'About %d minute left', 'About %d minutes left',
                minutes) % minutes
        self._status.set_text(status)
        return GLib.SOURCE_CONTINUE

    def _response(self, dialog: Dialog, response: int) -> None:
        if response == _SAVE_LOG:
            self._ask_where_to_save_the_log()
        elif response == _SELECT and self._select is not None:
            self._select(self.faulty())
            self.destroy()
        elif self._thread.is_alive():
            self._stop.set()
            self.set_response_sensitive(Response.CANCEL, False)
        else:
            self.destroy()

    def _finished(self) -> bool:
        """Put the summary up in the progress' place, once the thread
        is done."""
        GLib.source_remove(self._tick)
        self._thread.join()
        lines = [self._done_line()]
        damaged = self._damaged()
        if damaged:
            lines.append(self._damaged_line(len(damaged)))
        for folder, paths in self._kept().items():
            lines.append(self._kept_line(folder, len(paths)))
        for reason, paths in self._left_by_reason():
            lines.append(left_line(reason, len(paths)))
        # One to a line: joined, a few long names made one line wider
        # than the screen.
        for path, _error in self._failed[:_FAILURES_NAMED]:
            lines.append(_('Could not be written: %s')
                         % i18n.to_display_string(os.path.basename(path)))
        if len(self._failed) > _FAILURES_NAMED:
            lines.append('…')
        left = len(self._not_looked_at())
        if left:
            lines.append(stopped_line(left))
        if self._disk_full:
            lines.append(self._disk_full_line())
        self._book.set_visible(False)
        self.finished = True
        self._bar.set_fraction(1.0 if not left else self._bar.get_fraction())
        self._status.set_text('\n'.join(lines))
        stop = self.get_widget_for_response(Response.CANCEL)
        if stop is not None:
            stop.set_label(_('_Close'))
            stop.set_use_underline(True)
            # Before Close, which stays the button at the end.
            save = self.add_button(_('_Save Log…'), _SAVE_LOG)
            row = stop.get_parent()
            if isinstance(row, Gtk.Box):
                row.reorder_child_after(save, None)
            if self._select is not None and self.faulty():
                select = self.add_button(_('Collect Books with _Errors'),
                                         _SELECT)
                if isinstance(row, Gtk.Box):
                    row.reorder_child_after(select, save)
        self.set_response_sensitive(Response.CANCEL, True)
        self._finished_with()
        return GLib.SOURCE_REMOVE

    def log_text(self) -> str:
        """Every book, under what became of it: the lines of the summary,
        each followed by the books it counts, in full, and with why a
        book could not be written or which of its files were left
        out."""
        def book(path: str) -> str:
            return '  ' + i18n.to_display_string(path)

        sections = [[self._done_line()]
                    + [book(path) for path, _converted in self._stored]]
        damaged = self._damaged()
        if damaged:
            section = [self._damaged_line(len(damaged))]
            for path, converted in damaged:
                section.append(book(path))
                section.extend(
                    '    - %s: %s' % (i18n.to_display_string(name), why)
                    for name, why in converted.left_out.items())
            sections.append(section)
        for folder, paths in self._kept().items():
            sections.append([self._kept_line(folder, len(paths))]
                            + [book(path) for path in paths])
        for reason, paths in self._left_by_reason():
            sections.append([left_line(reason, len(paths))]
                            + [book(path) for path in paths])
        for path, error in self._failed:
            sections.append([_('Could not be written: %s')
                             % i18n.to_display_string(path),
                             '    ' + error])
        left = self._not_looked_at()
        if left:
            sections.append([stopped_line(len(left))]
                            + [book(path) for path in left])
        if self._disk_full:
            sections.append([self._disk_full_line()])
        return '\n\n'.join('\n'.join(section) for section in sections) + '\n'

    def _ask_where_to_save_the_log(self) -> None:
        chooser = file_chooser_simple_dialog.SimpleFileChooserDialog(
            Gtk.FileChooserAction.SAVE, self,
            folder=prefs['path of last saved in filechooser'])
        chooser.set_title(_('Save the log as'))
        chooser.set_save_name(time.strftime(
            'mcomix-shrink-%Y-%m-%d-%H%M.txt' if self._shrink is not None
            else 'mcomix-repack-%Y-%m-%d-%H%M.txt' if self._repack
            else 'mcomix-webp-%Y-%m-%d-%H%M.txt'))

        def chosen(paths: list[str]) -> None:
            chooser.destroy()
            if paths:
                self.save_log(paths[0])
        chooser.run_async(chosen)

    def save_log(self, path: str) -> None:
        """Write log_text() to <path>, or say why it could not be."""
        try:
            with tools.atomic_write(path) as file:
                file.write(self.log_text())
        except OSError as error:
            dialog = message_dialog.MessageDialog(
                self, buttons=Gtk.ButtonsType.CLOSE)
            dialog.set_text(_('Could not save "%(file)s" to "%(directory)s"')
                            % {'file': os.path.basename(path),
                               'directory': os.path.dirname(path)},
                            str(error))
            dialog.run_async(lambda response: None)
            return
        prefs['path of last saved in filechooser'] = os.path.dirname(path)

# vim: expandtab:sw=4:ts=4

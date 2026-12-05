import os
import sys

# Useful to be able to run the current testsuite with another MComix version.
mcomix_path = os.environ.get('MCOMIXPATH', None)
if mcomix_path is not None:
    sys.path.insert(0, mcomix_path)

# Keep the test windows off the user's own desktop.

# GTK connects to Wayland whenever WAYLAND_DISPLAY is set, whatever
# DISPLAY says, so running the suite under xvfb-run isolated nothing:
# every window it opened went to the real compositor, where the user's
# mouse and keyboard reach it - and where the compositor, rather than the
# test, decides whether a window is mapped and how large it comes out.
# Pin the backend to the X server DISPLAY names, which is the one
# xvfb-run started.  Not on Windows, whose GTK has no X11 backend, and
# where Wine hands its own DISPLAY down to the programs it runs.

if os.environ.get('DISPLAY') and sys.platform != 'win32':
    os.environ['GDK_BACKEND'] = 'x11'
    os.environ.pop('WAYLAND_DISPLAY', None)

# On Xvfb, which has no DRI3, GTK turns GL down (Mesa has only llvmpipe to
# offer there) and takes its Vulkan renderer, on whatever Vulkan device the
# machine has. Setting one up and tearing it down for every test window
# costs over a quarter of the suite's time, and its unrealize has aborted
# an xdist worker on a GSK assertion. The tests check what MComix draws, not
# how GSK composites it, so the cairo renderer does; a renderer named in the
# environment is kept.
os.environ.setdefault('GSK_RENDERER', 'cairo')

# Make sure the GTK version MComix targets is selected before any module
# pulls in gi.repository; mcomix.run does this for the application itself.

import gi

gi.require_version('PangoCairo', '1.0')
gi.require_version('Gtk', '4.0')
gi.require_version('Gdk', '4.0')
gi.require_version('GdkPixbuf', '2.0')

# Pin the temporary directory GLib hands out.

# GLib caches the answer to g_get_tmp_dir() the first time anything asks
# and never looks at the environment again.  GTK4 decodes images through
# glycin, which unpacks into a file there, so whichever directory is
# current when the first image is decoded is the one every later decode
# uses.  MComixTest gives each test a temporary directory of its own and
# removes it afterwards, which left the second test onwards decoding into
# a deleted directory: every gdk-pixbuf load failed and quietly fell back
# to PIL.  Give GLib a directory that outlives any single test, and pin it
# now, before a test can point the environment somewhere shorter-lived.

import atexit
import contextlib
import copy
import gc
import io
import json
import shutil
import stat
import tempfile
import threading
import time
import traceback
import weakref
import zipfile

_TMP_ROOT = os.path.join(os.path.dirname(__file__), 'tmp')
os.makedirs(_TMP_ROOT, exist_ok=True)
_SESSION_TMPDIR = tempfile.mkdtemp(dir=_TMP_ROOT, prefix='session.')
os.environ['TMPDIR'] = os.environ['TEMP'] = os.environ['TMP'] = _SESSION_TMPDIR
tempfile.tempdir = _SESSION_TMPDIR
atexit.register(shutil.rmtree, _SESSION_TMPDIR, True)

# Keep the user's own GTK settings and stylesheet out of the suite.  GTK
# reads settings.ini and gtk.css from GLib's user config directory, which
# GLib caches the first time anything asks, before a test can point the
# environment at a home of its own.  A gtk.css that defined
# accent_bg_color let a test pass here that failed on every runner,
# whose GTK defines no such colour.
os.environ['XDG_CONFIG_HOME'] = os.path.join(_SESSION_TMPDIR, 'config')

# The data directory as well: constants resolves the library, the
# bookmarks and the last pages from it once, when it is imported, so a
# test that repoints none of them, or not all, reaches this one and not
# the reader's own.  A test of the bookmarks collection that did not
# repoint the bookmarks emptied the bookmarks of whoever ran the suite.
# On Windows the folder is under APPDATA.
os.environ['XDG_DATA_HOME'] = os.path.join(_SESSION_TMPDIR, 'data')
os.environ['APPDATA'] = os.path.join(_SESSION_TMPDIR, 'AppData', 'Roaming')

from gi.repository import GdkPixbuf, GLib, Gtk

assert GLib.get_tmp_dir() == _SESSION_TMPDIR, GLib.get_tmp_dir()
assert GLib.get_user_config_dir() == os.environ['XDG_CONFIG_HOME'], \
    GLib.get_user_config_dir()

if sys.platform == 'win32':
    # A Desktop that lasts as long as the process.  GTK's places sidebar
    # hands g_filename_to_uri() whatever GLib finds for the Desktop, and
    # GLib asks Windows, which reads it as %USERPROFILE%\Desktop and
    # answers nothing for a folder that does not exist.  Each test points
    # USERPROFILE at a home of its own and makes a Desktop there (setUp()
    # below), but a test process kept warning "g_filename_to_uri:
    # assertion 'filename != NULL' failed" from its file choosers after
    # its first tests, reloading GLib's cache per test (f1dc1715) or not:
    # whichever caches the answer - GLib, or the shell's known folders -
    # holds a Desktop from the first lookup, which, inside a test's home,
    # is gone once that test is.  The first lookup is made here, of one
    # that stays.
    os.environ['USERPROFILE'] = os.path.join(_SESSION_TMPDIR, 'profile')
    os.makedirs(os.path.join(os.environ['USERPROFILE'], 'Desktop'))
    GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DESKTOP)

# Pin the recent files store the same way, and for the same reason.

# Gtk.RecentManager's default reads the data directory once, when it is
# first asked for, and writes there for the rest of the process.  Built
# inside the temporary home of whichever test opened a window first, it
# went on writing into a directory later tests had already removed:
# every change raised "Attempting to store changes into
# .../recently-used.xbel, but failed" (29 and 17 of them in two runs at
# 2e91651f), and a write that landed between the listing and the rmdir
# of that removal left the whole test directory behind with "Directory
# not empty".  This store is in the session's own directory, which lasts
# as long as the process, and every test is handed it in place of the
# default.
_RECENT_STORE = Gtk.RecentManager(
    filename=os.path.join(_SESSION_TMPDIR, 'recent.xbel'))
Gtk.RecentManager.get_default = staticmethod(lambda: _RECENT_STORE)

# Keep every test off the session bus.  A slideshow asks the desktop to
# leave the screen on (mcomix/screen_saver.py), and a test that starts
# one would ask the desktop of whoever runs the suite.  The bus never
# answers here; test_screen_saver.py puts one of its own in this place.

from mcomix import screen_saver

screen_saver._session_bus = lambda ready: None

# Pin multiprocessing's temporary directory the same way.  It is worked
# out once per process, the first time a manager or a forkserver needs a
# socket, and it would otherwise land in the directory MComixTest gives
# the first such test: named after the test, that made the socket's path
# too long for AF_UNIX on Python 3.12 and 3.13, where the socket is a
# file, and it is removed when that test ends.

import multiprocessing.util

multiprocessing.util.get_temp_dir()

# Configure locale.

import locale

locale.setlocale(locale.LC_ALL, '')

# Since some of MComix' modules depend on gettext being installed for _(),
# add such a function here that simply returns the string passed into it.

import builtins

if '_' not in builtins.__dict__:
    builtins.__dict__['_'] = str

# Enable debug logging to make post-mortem analysis easier.

from mcomix import log

log.setLevel('DEBUG')


# The cyclic garbage collector is run by whichever thread happens to set
# it off, and a GTK object it frees is finalised on that thread.  Under
# PyGObject 3.46 and GTK 4.14 - the floors job on GitHub - a thumbnail
# worker that set it off took its xdist worker down, with "Fatal Python
# error: Aborted" and the worker's stack "Garbage-collecting".  So the
# suite runs the collector itself, on the main thread, between tests,
# and never lets a worker thread start it.  Every test would triple the
# time the suite takes; every so many costs next to nothing.
gc.disable()
_COLLECT_EVERY = 25
_tests_since_collecting = 0


def _collect_garbage_now_and_then():
    """Run the collector on the main thread every _COLLECT_EVERY tests."""
    global _tests_since_collecting
    _tests_since_collecting += 1
    if _tests_since_collecting >= _COLLECT_EVERY:
        _tests_since_collecting = 0
        gc.collect()


class PumpNeverIdle(UserWarning):
    """A pump() that stopped with events still pending.

    On Windows the tests of a window took twelve seconds each where
    Linux takes a fraction of one: the main context there always has
    something pending, so every pump() ran all of its turns.  Warned
    with the calling line, like WaitGaveUp.
    """


#: The main windows close_a_main_window() has closed, so that a second
#: close, the cleanup open_main_window() registers, does nothing.
_closed_windows = weakref.WeakSet()


def close_a_main_window(window, rounds=4000):
    """Close <window>, a main window, as MComix does when it quits, and
    let what that queued run, for up to <rounds> rounds of the main
    loop.  A window closed already is left as it is."""
    from mcomix import main
    if window in _closed_windows:
        return
    _closed_windows.add(window)
    stuck = _quit_without_waiting_for_good(window)
    window.destroy()
    main.set_main_window(None)
    pump(rounds)
    if stuck:
        raise AssertionError(
            'quitting waited %d s for threads that never ended, stopped '
            'now: %s' % (QUIT_JOIN_SECONDS, ', '.join(stuck)))


#: How long a test's threads, stopped, are given to end before the test
#: is failed for leaving them running.
THREAD_END_SECONDS = 2.0

#: How long close_a_main_window() lets quitting wait for one thread.
QUIT_JOIN_SECONDS = 20


def _where_it_waits(thread):
    """The innermost frames of <thread>'s stack, as file:line function,
    so that a thread quitting waited for in vain says what holds it:
    one test's leftover fails another, and the run that showed it may
    not show it again."""
    frame = sys._current_frames().get(thread.ident)
    if frame is None:
        return 'nothing: it has ended'
    return ' < '.join(
        '%s:%d %s' % (os.path.basename(entry.filename), entry.lineno,
                      entry.name)
        for entry in reversed(traceback.extract_stack(frame)[-6:]))


def _quit_without_waiting_for_good(window):
    """window.terminate_program(), which waits for every thread that is
    not a daemon; and answer with the names of those it waited for in
    vain.  A pool of worker threads that an earlier test opened and
    never stopped waits for orders for good, and quitting waited for it
    until the CI cancelled the whole run, its failures unreported.  So
    a thread still running after QUIT_JOIN_SECONDS is named, and its
    pool, if it is a WorkerThread's, let go.  The seconds are for the
    whole quit, not each thread: the Windows CI's dumps showed eight
    such threads at a time, each waited for in turn, so every close
    took minutes and the run its full hour."""
    import time
    import unittest.mock
    from mcomix.worker_thread import WorkerThread
    join = threading.Thread.join
    caller = threading.current_thread()
    stuck = []
    deadline = time.monotonic() + QUIT_JOIN_SECONDS

    def bounded_join(thread, timeout=None):
        if timeout is not None or threading.current_thread() is not caller:
            return join(thread, timeout)
        join(thread, max(0.0, deadline - time.monotonic()))
        if thread.is_alive():
            stuck.append('%s, waiting in %s' % (
                thread.name, _where_it_waits(thread)))
            pool = getattr(getattr(thread, '_target', None), '__self__', None)
            if isinstance(pool, WorkerThread):
                pool.retire()
                join(thread, QUIT_JOIN_SECONDS)

    with unittest.mock.patch.object(threading.Thread, 'join', bounded_join):
        window.terminate_program()
    return stuck


def pump(rounds=4000, seconds=1.0):
    """Let the main loop run through whatever is pending.

    GTK4 has no Gtk.events_pending()/Gtk.main_iteration_do(); the main
    context they stood for is still there.  At most <rounds> turns and
    <seconds>: a context that never runs dry would otherwise hold every
    caller for all of its turns.
    """
    import time
    from gi.repository import GLib
    context = GLib.MainContext.default()
    deadline = time.monotonic() + seconds
    turns = 0
    while context.pending():
        if turns >= rounds or time.monotonic() > deadline:
            import warnings
            warnings.warn('still busy after %d turns' % turns,
                          PumpNeverIdle, stacklevel=2)
            break
        context.iteration(False)
        turns += 1


def collect_garbage():
    """Free everything nothing holds any more: collect, let the main
    loop run what letting go queued (GTK drops some references from an
    idle), and collect what that let go in turn.  For a test that
    asserts an object was freed."""
    gc.collect()
    pump()
    gc.collect()


def hold_open(popover):
    """Keep <popover> open whatever the other xdist workers do.

    Every worker draws on the one X server xvfb-run started, and an
    autohide popover closes when its window loses the focus, which
    another worker's window takes whenever it is presented: a test that
    opened a menu and looked a main loop turn later found it closed in
    about one run in two when 24 copies ran under coverage.  What the
    tests ask is whether MComix opened the menu, which does not depend
    on it hiding itself.
    """
    popover.set_autohide(False)


class WaitGaveUp(UserWarning):
    """A wait_for() that ran out of time.

    Warned rather than raised: a caller that asserts what wait_for()
    answers fails anyway, and one that does not has still spent all of
    <seconds>.  pytest's summary of warnings then says which waits did,
    by the line that called them, which is where a slow suite on a slow
    system spends its time.
    """


def keep_focus_within(window):
    """Mark the widgets around <window>'s focus widget as holding the
    focus, as they are in a window the reader types into.

    Every worker draws on the one X server xvfb-run started.  When
    another worker's window takes the keyboard there, GTK takes the
    focus-within state and the focus children off this one's widgets,
    and a list then moves no focus: Gtk.ListBase.scroll_to() with Gtk.ListScrollFlags.FOCUS
    grabs the focus only in a list that has that state.  A test of
    where the focus goes failed in about one suite run in seven for it.
    Call this right before the step that moves the focus, with no pump
    of the main loop in between.
    """
    widget = window.get_focus()
    while widget is not None:
        widget.set_state_flags(Gtk.StateFlags.FOCUS_WITHIN, False)
        parent = widget.get_parent()
        if parent is not None:
            # What get_focus_child() answers goes with the state.
            parent.set_focus_child(widget)
        widget = parent


def focused_row(window):
    """The row a column list's cell under <window>'s focus widget
    shows, or None: the focus widget, then its children and theirs,
    depth first."""
    focus = window.get_focus()
    stack = [focus]
    while stack:
        widget = stack.pop()
        if widget is None:
            continue
        row = getattr(widget, 'row', None)
        if row is not None:
            return row
        stack.append(widget.get_first_child())
        if widget is not focus:
            stack.append(widget.get_next_sibling())
    return None


def wait_for(predicate, seconds=5):
    """Run the main loop until <predicate> holds, or time runs out.

    Draining what is pending is not enough to see a GTK4 widget laid
    out or drawn: both happen when the frame clock next ticks, which
    takes time rather than turns of the loop.
    """
    import time
    from gi.repository import GLib
    context = GLib.MainContext.default()
    # So that iteration() always has something to come back from.
    heartbeat = GLib.timeout_add(10, lambda: GLib.SOURCE_CONTINUE)
    try:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if predicate():
                return True
            context.iteration(True)
        held = predicate()
        if not held:
            import warnings
            warnings.warn('gave up waiting after %s s' % seconds,
                          WaitGaveUp, stacklevel=2)
        return held
    finally:
        GLib.source_remove(heartbeat)


def remove_when_let_go(path):
    """Remove the file <path>, running the main loop while Windows
    refuses to (WinError 32): the window and the thumbnail bar read a
    page as its book opens, and Windows removes no file that is open.
    Say whether it went within wait_for()'s time."""
    def removed():
        try:
            os.remove(path)
        except PermissionError:
            return False
        return True
    return wait_for(removed)


def wait_frames(widget, frames=3, seconds=5):
    """Run the main loop until <widget>'s frame clock has ticked
    <frames> times, and say whether it did within <seconds>.

    For what GTK does at a frame rather than when the loop is idle: a
    new style, a layout, a paint.  A tick comes before the frame's
    layout and paint, so after <frames> ticks the frames before the last
    are whole.  Counted on the clock rather than slept out, a wait as
    long as the frames take and no longer, on a fast system or a slow
    one.  <widget> has to be on screen: one that is not has no clock.
    """
    ticks = []

    def tick(widget, clock):
        ticks.append(clock.get_frame_counter())
        return GLib.SOURCE_CONTINUE if len(ticks) < frames \
            else GLib.SOURCE_REMOVE
    widget.add_tick_callback(tick)
    return wait_for(lambda: len(ticks) >= frames, seconds=seconds)


def take_activation_from(test, window):
    """Present a window of the test's own, so that <window> is no longer
    the active one, and wait until it is not.

    GTK moves the focus by itself only in the active window, and the
    suite's workers share one display, where any of their windows may
    take the activation from another's: a test that moves the focus
    meets this state now and then.  This makes it certain.
    """
    from gi.repository import Gtk
    other = Gtk.Window()
    other.set_default_size(100, 100)

    def destroy():
        other.destroy()
        pump()

    test.addCleanup(destroy)
    if window.get_modal():
        # GTK on Windows hands the activation straight back to a modal
        # window when another of the program's windows takes it; a modal
        # window over it is the one that may.
        other.set_transient_for(window)
        other.set_modal(True)
    other.present()
    return wait_for(lambda: not window.is_active())


# Use a custom testcase class:
# - isolate tests: do not use or modify the user current
#   configuration for MComix (preferences, library, ...)
# - make sure MComix state is reset before each test

import unittest

from mcomix import callback
from mcomix import constants
from mcomix import preferences
from mcomix import tools
from mcomix.preferences import prefs

#: Where the test that is running keeps what it moves to the trash;
#: MComixTest.setUp() sets it.
_test_trash: list[str] = []


def _move_to_test_trash(path: str) -> None:
    """Move <path> into the running test's own trash folder.

    MComix moves deleted books to the trash with Gio.File.trash(), and
    GLib finds the trash through the data directory it read when the
    process started - the real ~/.local/share, whatever a test points
    XDG_DATA_HOME at - or, for a file on another file system, through a
    .Trash folder at the top of that file system.  Either is outside
    the test's home, so no test may reach it: every test gets this
    instead, and a test asks its trash folder what arrived.
    """
    if not _test_trash:
        raise GLib.Error('no test is running to keep %s' % path)
    os.makedirs(_test_trash[0], exist_ok=True)
    try:
        shutil.move(path, os.path.join(
            _test_trash[0], '%d-%s' % (len(os.listdir(_test_trash[0])),
                                       os.path.basename(path))))
    except OSError as error:
        # Gio.File.trash() raises GLib.Error, as for a file that is
        # not there.
        raise GLib.Error(str(error))


tools.move_to_trash = _move_to_test_trash

#: tools.trash_refuses() as MComix has it, for the tests of it.
real_trash_refuses = tools.trash_refuses
# Whether GLib would refuse a test's file depends on where the checkout
# and the home folder are mounted on the machine running the suite, and
# the test trash above takes anything; a test that wants the refusal
# foreseen patches this.
tools.trash_refuses = lambda path: False

# Start the way run.py starts.

# GLib.set_prgname() is what names the program to GLib: the window class
# is taken from it, and so is the application name a recent files entry
# is registered under.  run.py sets it before it builds a window; the
# suite builds windows without run.py, so nothing set it, and every
# recorded book raised "Attempting to add ... to the list of recently
# used resources, but no name of the application that is registering it
# was defined" - 337 of them in one run at 1dbe0a91.

GLib.set_prgname(constants.APPNAME)

#: The preferences as MComix defines them, kept aside so that every test
#: can start from them.  Deep, because several of them hold a container -
#: and one of those containers is a constant of MComix' own.
default_prefs = copy.deepcopy(dict(prefs))


#: What Windows answers when a directory is removed while a file in it
#: is still open: the file is gone from nobody's view until the last
#: handle on it closes, and the directory is not empty until then.
_ERROR_DIR_NOT_EMPTY = 145


class RemovalWaited(UserWarning):
    """A test directory that Windows would not let go of at once.

    Warned, like WaitGaveUp, so that pytest's summary of warnings says
    which tests waited for which of their folders, and for how long:
    a handle something still holds on a folder costs the test up to
    five seconds of retrying before it is removed.
    """


def _removal_waited(path, seconds):
    import warnings
    inside = os.path.relpath(path, _TMP_ROOT).split(os.sep, 1)[1:]
    warnings.warn('waited %d s to remove %s' % (round(seconds), ''.join(inside) or '.'),
                  RemovalWaited)


def _make_writable_and_retry(function, path, error):
    """Let shutil.rmtree() remove what Windows keeps it from removing.

    A file a test made read-only, which Windows refuses to delete where
    POSIX asks only whether the directory holding it may be written;
    and a directory a file chooser was watching, which GTK lets go of
    from the main loop after the chooser is gone.
    """
    if isinstance(error, PermissionError):
        os.chmod(path, stat.S_IWRITE)
        function(path)
        return
    if getattr(error, 'winerror', None) != _ERROR_DIR_NOT_EMPTY:
        raise error
    start = time.monotonic()
    deadline = start + 5
    while True:
        gc.collect()
        pump(100)
        try:
            function(path)
            _removal_waited(path, time.monotonic() - start)
            return
        except OSError as again:
            if (getattr(again, 'winerror', None) != _ERROR_DIR_NOT_EMPTY
                    or time.monotonic() > deadline):
                raise
        time.sleep(0.02)


def wait_for_deletions():
    """Let the threads that write into or remove from the test's own
    directory finish.

    Closing a book removes its temporary directory, which lies in the
    test's own, from a thread FileHandler.thread_delete() started, and a
    file chooser's preview of a book does the same with what it unpacked
    the book into.  Python 3.12's shutil.rmtree() raises FileNotFoundError
    for an entry such a thread removed first, so the test's removal and
    theirs may not overlap.  A preview of a folder stores the thumbnail of
    its first picture, and one stored while the test's directory is being
    removed leaves a folder rmtree() cannot remove.
    """
    for thread in threading.enumerate():
        if thread.name.endswith(('-delete', '-preview-details',
                                 '-preview-folder', '-thumbnailer')):
            thread.join(10)


def refuse_passwords(test):
    """Answer every password MComix asks for, for the rest of <test>, as
    Cancel does, and return the list the archives asked about are added
    to, in order.  No dialog is shown."""
    from unittest import mock
    from mcomix.archive import password as archive_password
    asked = []

    def ask(archive, on_password):
        asked.append(archive)
        on_password(None)

    patcher = mock.patch.object(
        archive_password, 'ask_for_password', ask)
    patcher.start()
    test.addCleanup(patcher.stop)
    return asked


def children(widget):
    """Every direct child of <widget>, in order: GTK 4 has no
    Gtk.Container to list them, and each widget walks its own."""
    child = widget.get_first_child()
    while child is not None:
        yield child
        child = child.get_next_sibling()


def menu_keys(model):
    """The key each item of the menu <model>, its sections and its
    submenus shows, by the name of the item's action; items without an
    action or a key are left out."""
    keys = {}
    for index in range(model.get_n_items()):
        action = model.get_item_attribute_value(index, 'action', None)
        accel = model.get_item_attribute_value(index, 'accel', None)
        if action is not None and accel is not None:
            keys[action.get_string()] = accel.get_string()
        links = model.iterate_item_links(index)
        while links.next():
            keys.update(menu_keys(links.get_value()))
    return keys


def label_texts(widget):
    """Every label's text under <widget>, depth first."""
    return [child.get_text() for child in descendants(widget)
            if isinstance(child, Gtk.Label)]


def descendants(widget):
    """Every widget under <widget>, depth first in the order GTK keeps
    them, <widget> itself left out."""
    for child in children(widget):
        yield child
        yield from descendants(child)


def pixel(pixbuf, x, y):
    """The pixel at <x>, <y> of <pixbuf>, one value per channel."""
    channels = pixbuf.get_n_channels()
    offset = y * pixbuf.get_rowstride() + x * channels
    return tuple(pixbuf.get_pixels()[offset:offset + channels])


def solid_pixbuf(width, height, colour, has_alpha=False):
    """A pixbuf of <width> by <height> pixels all of <colour>, as
    Pixbuf.fill() takes it (0xRRGGBBAA).  Pixbuf.new() alone leaves its
    memory as it found it."""
    pixbuf = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, has_alpha, 8,
                                  width, height)
    pixbuf.fill(colour)
    return pixbuf


def visible_prompts():
    """Every message dialog on screen."""
    from gi.repository import Gtk
    from mcomix import message_dialog
    return [window for window in Gtk.Window.list_toplevels()
            if isinstance(window, message_dialog.MessageDialog)
            and window.get_visible()]


def prompts_over(window):
    """Every message dialog standing over <window>, shown or not yet."""
    from gi.repository import Gtk
    from mcomix import message_dialog
    return [dialog for dialog in Gtk.Window.list_toplevels()
            if isinstance(dialog, message_dialog.MessageDialog)
            and dialog.get_transient_for() is window]


def simple_file_chooser():
    """The SimpleFileChooserDialog on screen, if one is open, else
    None."""
    from gi.repository import Gtk
    from mcomix import file_chooser_simple_dialog
    for window in Gtk.Window.list_toplevels():
        if isinstance(window,
                      file_chooser_simple_dialog.SimpleFileChooserDialog):
            return window
    return None


def notebook_tabs(notebook):
    """The labels of <notebook>'s tabs, in order."""
    return [notebook.get_tab_label_text(notebook.get_nth_page(index))
            for index in range(notebook.get_n_pages())]


class FolderDialogStub:

    """Stands in for the Gtk.FileDialog a folder is chosen in, answering
    with <folder>, or raising as a dismissed one does when <folder> is
    None."""

    def __init__(self, folder):
        self._folder = folder

    def select_folder_finish(self, result):
        from gi.repository import Gio, GLib
        if self._folder is None:
            raise GLib.Error('dismissed')
        return Gio.File.new_for_path(self._folder)


class StubFileHandler:
    """A file handler with no book, and the two signals a menu listens
    to; set file_loaded to say a book is open."""

    file_loaded = False
    archive_type = None

    @callback.Callback
    def file_opened(self):
        pass

    @callback.Callback
    def file_closed(self):
        pass


def held_by_another_process():
    """The error Windows raises for a file another process holds open:
    a sharing violation, winerror 32."""
    held = PermissionError(13, 'The process cannot access the file '
                           'because it is being used by another process')
    held.winerror = 32
    return held


def remove_own_styles():
    """Take MComix' own stylesheet (theme.show_own_styles()) off the
    display again: it is shared by every test that runs after this one
    in the same worker."""
    from gi.repository import Gdk, Gtk
    from mcomix import theme
    if theme._own_styles is not None:
        Gtk.StyleContext.remove_provider_for_display(
            Gdk.Display.get_default(), theme._own_styles)
        theme._own_styles = None


def skip_without_render_nodes():
    """Skip the test where PyGObject cannot hand a render node to Python.

    A render node is a fundamental type, and PyGObject hands those to
    Python only from 3.48 on: 3.46, the floor, raises "No means to
    translate argument or return value for 'GskTextNode'".  MComix
    itself never reads a render node, so only this way of looking at
    what was painted is out of reach there.
    """
    if gi.version_info < (3, 48):
        raise unittest.SkipTest('PyGObject %s cannot read render nodes'
                                % gi.__version__)


def skip_unless_rar_reads(test):
    """Skip <test> where neither libunrar nor an unrar program is here."""
    from mcomix.archive import rar, rar_external
    if not (rar.RarArchive.is_available()
            or rar_external.RarArchive.is_available()):
        test.skipTest('nothing here reads RAR')


def copy_rar_set(directory, stem='Set', width=1, parts=(1, 2, 3)):
    """Copy the volumes <parts> of test/files' RAR set packed in three
    into <directory>, made if missing, as <stem>.partN.rar with N
    padded to <width>; answer their paths in that order."""
    os.makedirs(directory, exist_ok=True)
    names = []
    for part in parts:
        name = os.path.join(directory,
                            '%s.part%s.rar' % (stem, str(part).zfill(width)))
        shutil.copy(get_testfile_path(
            'archives', 'Multivolume.part%d.rar' % part), name)
        names.append(name)
    return names


@contextlib.contextmanager
def replace_held_once():
    """Patch os.replace to refuse once as Windows does while another
    process holds the file (a sharing violation, winerror 32), and to
    replace after; yields the refusals still to come, empty once that
    one was raised."""
    from unittest import mock
    replace = os.replace
    refusals = [held_by_another_process()]

    def refused_once(*args, **kwargs):
        if refusals:
            raise refusals.pop()
        return replace(*args, **kwargs)

    with mock.patch('os.replace', refused_once):
        yield refusals


def process_name(test):
    """This process's name as the kernel keeps it (Linux only), given
    back after <test> for a test that lets MComix rename it."""
    def read():
        with open('/proc/self/comm', encoding='utf-8') as comm:
            return comm.read().rstrip('\n')
    name = read()

    def restore():
        with open('/proc/self/comm', 'w', encoding='utf-8') as comm:
            comm.write(name)
    test.addCleanup(restore)
    return read


@contextlib.contextmanager
def mounted_at(*folders):
    """os.path.ismount() answering that a drive is mounted at each of
    <folders> while the folder is there, and at the root of the file
    system, and nowhere else: drives plugged in and out.  Yields the set
    of folders; take one out to unmount its drive and leave its folder
    behind."""
    from unittest import mock
    mounts = {os.path.abspath(folder) for folder in folders}

    def ismount(path):
        path = os.path.abspath(path)
        return os.path.dirname(path) == path or (
            path in mounts and os.path.isdir(path))
    with mock.patch('os.path.ismount', ismount):
        yield mounts


def windows_refusal(name):
    """A patch of os.<name>, remove or unlink, that refuses a read-only
    file as Windows does, and removes any other."""
    from unittest import mock
    function = getattr(os, name)

    def refusing(path, *, dir_fd=None):
        if not os.stat(path, dir_fd=dir_fd).st_mode & 0o200:
            raise PermissionError(13, 'Access is denied', path)
        function(path, dir_fd=dir_fd)
    return mock.patch('os.' + name, side_effect=refusing)


def fresh_bookmarks_store():
    """Have the bookmarks store read its file again, which for a test
    that has just been given its own directories is no file at all.

    The store is one for the process and reads the file once, when it
    is imported.  The bookmarks a test added were there for every later
    test on the worker, as was the window of a test that never closed
    one through terminate_program(): a real window built later was not
    taken, the store having one, and its bookmarks went on opening in a
    window that had been destroyed.

    Its listeners go too.  "store.add_bookmark += listener" keeps the
    list it adds to in the store's own attributes, which __init__()
    does not touch, so a covers area an earlier test left alive went on
    hearing every bookmark added after it: drawing "Bookmarks" anew
    from the idle queue, it opened the library of a test that had none
    ("left the library database open").
    """
    backend = sys.modules.get('mcomix.bookmark_backend')
    if backend is not None:
        store = backend.BookmarksStore
        store.__init__()
        from mcomix import callback
        for name, value in list(vars(store).items()):
            if isinstance(value, callback.CallbackList):
                delattr(store, name)


class MComixTest(unittest.TestCase):

    #: Global state setUp() overwrites and tearDown() has to put back.
    OVERRIDDEN_ENVIRONMENT = ('HOME', 'XDG_DATA_HOME', 'XDG_CONFIG_HOME',
                              'USERPROFILE', 'APPDATA', 'LOCALAPPDATA',
                              'TMPDIR', 'TEMP', 'TMP')

    #: constants resolves these once, at import time, so setting the
    #: environment above is not enough to keep tests off the real
    #: configuration - they have to be repointed as well.
    REDIRECTED_PATHS = ('HOME_DIR', 'CONFIG_DIR', 'DATA_DIR', 'CACHE_DIR',
                        'THUMBNAIL_PATH',
                        'LIBRARY_DATABASE_PATH', 'LASTPAGE_DATABASE_PATH',
                        'LIBRARY_COVERS_PATH', 'LIBRARY_COVERS_SIZED_PATH',
                        'PREFERENCE_PATH',
                        'KEYBINDINGS_CONF_PATH', 'BOOKMARK_PICKLE_PATH',
                        'FILEINFO_PICKLE_PATH', 'LIBRARY_LIST_PATH',
                        'PREFERENCE_PICKLE_PATH')

    def setUp(self):
        name = '.'.join((
            self.__module__.split('.')[-1],
            self.__class__.__name__,
            self._testMethodName))
        self.tmp_dir = tempfile.mkdtemp(dir=_TMP_ROOT, prefix='%s.' % name)
        # The passwords typed this session are the process's: one typed
        # in an earlier test would answer the next test's prompt.
        from mcomix.archive import password as archive_password
        archive_password._remembered.clear()
        #: What the test moved to the trash: see _move_to_test_trash().
        self.trash_dir = os.path.join(self.tmp_dir, 'trash')
        _test_trash[:] = [self.trash_dir]
        self._saved_environ = {var: os.environ.get(var)
                               for var in self.OVERRIDDEN_ENVIRONMENT}
        self._saved_tempdir = tempfile.tempdir
        self._saved_paths = {name: getattr(constants, name)
                             for name in self.REDIRECTED_PATHS}
        # Put all of that back from a cleanup rather than from
        # tearDown(), because cleanups run in the reverse of the order
        # they were registered in: whatever the test itself registers -
        # closing a window it opened, and with it the writes
        # terminate_program() makes - then runs while the paths below
        # still point into the temporary home.  Undoing the redirection
        # in tearDown() put the real paths back first, and a window
        # closed from addCleanup wrote the reader's own bookmarks and
        # file information into their data directory.
        self.addCleanup(self._restore)
        # PyGObject prints an exception raised in a signal handler or a
        # main loop callback and carries on, so the test whose code
        # raised it passed.  Collect them instead, and check once the
        # cleanups below have pumped the main loop for the last time.
        self._callback_errors = []
        self.addCleanup(setattr, sys, 'excepthook', sys.excepthook)
        sys.excepthook = self._callback_raised
        self.addCleanup(self._nothing_raised_in_a_callback)
        # Registered after _restore so that it runs before it, once the
        # test's own tearDown and cleanups have closed what they opened.
        self.addCleanup(self._no_thread_left_running,
                        set(threading.enumerate()))
        self.addCleanup(self._no_window_left_on_screen)
        self.addCleanup(self._no_library_left_open)
        # The recent files store is one for the process, so what a test
        # puts in it would otherwise be there for the next one.
        try:
            _RECENT_STORE.purge_items()
        except GLib.Error:
            # Nothing to purge, which GTK reports as an error.
            pass
        # So is the file the last file chooser was answered with, which
        # the next chooser opens on and starts to preview: a test that
        # chose the test archive left every later chooser on the worker
        # selecting it, and whatever the preview found out about it
        # arriving in the middle of the next test.  It is written on the
        # class of the chooser that was answered, so every subclass
        # holds its own.
        chooser = sys.modules.get('mcomix.file_chooser_base_dialog')
        if chooser is not None:
            classes = [chooser._BaseFileChooserDialog]
            while classes:
                cls = classes.pop()
                if '_last_activated_file' in vars(cls):
                    cls._last_activated_file = None
                classes.extend(cls.__subclasses__())
        # Change storage directories.
        home_dir = os.path.join(self.tmp_dir, 'home')
        os.mkdir(home_dir)
        os.environ['HOME'] = home_dir
        os.environ['XDG_DATA_HOME'] = os.path.join(home_dir, 'data')
        os.environ['XDG_CONFIG_HOME'] = os.path.join(home_dir, 'config')
        # Windows reads none of the three: os.path.expanduser() takes the
        # profile folder from USERPROFILE, and MComix' settings are under
        # APPDATA.  Without these the tests reached the real profile.
        os.environ['USERPROFILE'] = home_dir
        if sys.platform == 'win32':
            # Windows finds the Desktop as %USERPROFILE%\Desktop and
            # answers nothing for one that does not exist; GTK's places
            # sidebar hands that nothing to g_filename_to_uri(), and
            # every file chooser warned twice.  GLib looks the folder up
            # once per process and keeps the answer, which is the first
            # test's home or none; it is asked again for this one.
            os.mkdir(os.path.join(home_dir, 'Desktop'))
            GLib.reload_user_special_dirs_cache()
        os.environ['APPDATA'] = os.path.join(home_dir, 'AppData', 'Roaming')
        os.environ['LOCALAPPDATA'] = os.path.join(home_dir, 'AppData', 'Local')
        # Create and setup temporary directory.
        temp_dir = os.path.join(self.tmp_dir, 'tmp')
        os.mkdir(temp_dir)
        os.environ['TMPDIR'] = os.environ['TEMP'] = os.environ['TMP'] = temp_dir
        # Make sure tempfile module uses the correct directory.
        tempfile.tempdir = temp_dir
        # Point the paths constants resolved at import time into the
        # temporary home as well.
        constants.HOME_DIR = home_dir
        constants.CONFIG_DIR = os.path.join(home_dir, 'config', 'mcomix')
        constants.DATA_DIR = os.path.join(home_dir, 'data', 'mcomix')
        constants.CACHE_DIR = os.path.join(home_dir, 'cache', 'mcomix')
        constants.THUMBNAIL_PATH = os.path.join(home_dir, 'cache', 'thumbnails', 'normal')
        constants.LIBRARY_DATABASE_PATH = os.path.join(constants.DATA_DIR, 'library.db')
        constants.LASTPAGE_DATABASE_PATH = os.path.join(constants.DATA_DIR, 'lastreadpage.db')
        constants.LIBRARY_COVERS_PATH = os.path.join(constants.DATA_DIR, 'library_covers')
        constants.LIBRARY_COVERS_SIZED_PATH = os.path.join(constants.CACHE_DIR, 'library_covers_sized')
        constants.PREFERENCE_PATH = os.path.join(constants.CONFIG_DIR, 'preferences.conf')
        constants.KEYBINDINGS_CONF_PATH = os.path.join(constants.CONFIG_DIR, 'keybindings.conf')
        constants.BOOKMARK_PICKLE_PATH = os.path.join(constants.DATA_DIR, 'bookmarks.pickle')
        constants.FILEINFO_PICKLE_PATH = os.path.join(constants.DATA_DIR, 'file.pickle')
        constants.LIBRARY_LIST_PATH = os.path.join(constants.DATA_DIR, 'library_list.json')
        constants.PREFERENCE_PICKLE_PATH = os.path.join(constants.CONFIG_DIR, 'preferences.pickle')
        fresh_bookmarks_store()
        # The keybinding manager is one for the process too, and holds
        # the window it was built with: left as it was, a test's window
        # would take the one of the test that built a window first on
        # this worker, and its menus would tell that window's keys.
        keybindings = sys.modules.get('mcomix.keybindings')
        if keybindings is not None:
            keybindings._manager = None
        # Reset preferences to default, and with them the baseline a
        # write is measured against: a test starts as an instance that
        # has just read a file holding exactly the defaults.
        prefs.clear()
        # A copy, so that a test reaching inside a preference that holds
        # a container changes its own copy rather than what every later
        # test starts from.
        prefs.update(copy.deepcopy(default_prefs))
        preferences._as_read = copy.deepcopy(default_prefs)
        # The folders a file chooser starts in default to the home
        # directory, which preferences read from constants at import
        # time as well: a chooser with nothing open to start from would
        # otherwise list the reader's own home.
        for key, value in default_prefs.items():
            if value == self._saved_paths['HOME_DIR']:
                prefs[key] = preferences._as_read[key] = home_dir
        # Resetting them is not changing them, and a write left over
        # from an earlier test is not this one's to make.
        preferences.cancel_scheduled_write()

    def extracted(self, archive, name):
        """What <archive> extracts <name> as, into the test's folder
        "out"."""
        destination = os.path.join(self.tmp_dir, 'out')
        archive.extract(name, destination)
        with open(os.path.join(destination, name), 'rb') as member:
            return member.read()

    def make_user_directories(self):
        """Make the configuration, data and thumbnail directories under
        the test's home, as a reader's MComix has them.

        setUp() points constants at them without making them, so that a
        test of what MComix does where they are missing can have them
        missing; a test that opens a book or builds the main window
        makes them first.
        """
        for directory in (constants.CONFIG_DIR, constants.DATA_DIR,
                          constants.THUMBNAIL_PATH):
            os.makedirs(directory, exist_ok=True)

    def prepare_main_window(self):
        """Make the user's directories and load the icons, as MComix
        does before it builds its main window; for a test that builds
        one itself, or a dialog that shows MComix' icons."""
        from mcomix import icons
        self.make_user_directories()
        icons.load_icons()

    def window_holding(self, child, size=None):
        """Present a window of the test's own holding <child>, <size>
        (width, height) by default, and return it once the main loop has
        turned.  It is destroyed after the test, and the loop turned
        again."""
        window = Gtk.Window()
        if size is not None:
            window.set_default_size(*size)
        window.set_child(child)
        window.present()
        pump()

        def destroy():
            window.destroy()
            pump()

        self.addCleanup(destroy)
        return window

    def open_main_window(self, **options):
        """Build the main window as self.window, with <options> as
        MainWindow takes them, and name it the one main.main_window()
        answers with, as run.py does. close_main_window() undoes both.

        A cleanup closes the window too, where nothing closed it before:
        unittest skips tearDown() when setUp() fails, and a window built
        there was left with its worker threads running.  They are not
        daemons, so the next test's close, which waits for every such
        thread, waited for them for good: the Windows CI hung at 42 %
        after a few setUp() errors.  The cleanup holds the window weakly,
        for the tests that watch it freed.
        """
        from mcomix import main
        self.window = main.MainWindow(**options)
        main.set_main_window(self.window)
        held = weakref.ref(self.window)

        def close():
            window = held()
            if window is not None:
                close_a_main_window(window)

        self.addCleanup(close)
        return self.window

    def wait_for_pages(self, count=None):
        """Wait for the book open in self.window to have its pages
        listed, which a worker thread does after the book is opened:
        any pages, or as many as count."""
        self.assertTrue(wait_for(
            lambda: (self.window.imagehandler.get_number_of_pages() > 0
                     if count is None else
                     self.window.imagehandler.get_number_of_pages() == count),
            seconds=20))

    def turn_page(self, step=+1):
        """Turn self.window <step> pages on, wait until the page it
        turned to can be drawn, and let the main loop deliver what the
        turn set off."""
        self.window.flip_page(step)
        self.assertTrue(wait_for(self.window.imagehandler.page_is_available))
        pump()

    def open_main_window_on_a_book(self):
        """Open the main window on test/files' 01-ZIP-Normal.zip, as
        MComix started with it, over the user's directories made and the
        icons loaded; return once the archive's pages are listed, which
        a worker thread does after the window is built."""
        self.prepare_main_window()
        self.open_main_window(open_path=NORMAL_ZIP)
        self.wait_for_pages()

    def close_main_window(self, rounds=4000):
        """Close self.window, the main window the test built, as MComix
        does when it quits, and let what that queued run, for up to
        <rounds> rounds of the main loop.

        terminate_program() comes before destroy(): it stops the worker
        threads, which are not daemons, and which destroying the window
        alone leaves waiting.
        """
        close_a_main_window(self.window, rounds)

    def _no_window_left_on_screen(self):
        """Fail the test that leaves a window up, rather than a later one.

        A dialog left on screen is found by the next test on the same
        worker that goes looking for a dialog, which then counts it or
        answers it, and fails over a window it never opened.  Which
        test that is depends on how xdist shared the suite out.
        """
        if 'gi.repository.Gtk' not in sys.modules:
            return
        from gi.repository import Gtk
        pump()
        left = [window for window in Gtk.Window.list_toplevels()
                if window.get_visible()]
        # What each says, read before it goes: a dialog that shows up
        # only now and then is told by its text, not its class.
        named = ['%s %r' % (type(window).__name__,
                            ' / '.join(text for text in label_texts(window)
                                       if text)[:200])
                 for window in left]
        for window in left:
            window.destroy()
        pump()
        _collect_garbage_now_and_then()
        if left:
            self.fail('left on screen: %s' % ', '.join(named))

    def _no_thread_left_running(self, before):
        """Fail the test that leaves a thread running that is not a
        daemon, rather than a later one.

        Such a thread - a pool of workers never stopped, a job that
        never ends - keeps MComix from quitting, and the next test on
        the same worker to close a main window waited for it and failed
        over a thread it never started.  One stopped but not yet ended
        is given a moment to end.
        """
        from mcomix.worker_thread import WorkerThread
        deadline = time.monotonic() + THREAD_END_SECONDS
        left = []
        for thread in threading.enumerate():
            if thread in before or thread.daemon:
                continue
            thread.join(max(0.0, deadline - time.monotonic()))
            if thread.is_alive():
                left.append('%s, waiting in %s'
                            % (thread.name, _where_it_waits(thread)))
                pool = getattr(getattr(thread, '_target', None),
                               '__self__', None)
                if isinstance(pool, WorkerThread):
                    pool.retire()
        if left:
            self.fail('left running: %s' % '; '.join(left))

    def _callback_raised(self, kind, value, trace):
        """Keep what PyGObject would have printed and gone on from."""
        self._callback_errors.append((kind, value, trace))

    def _nothing_raised_in_a_callback(self):
        """Fail the test during which a callback raised an exception."""
        if self._callback_errors:
            self.fail('raised in a callback:\n' + ''.join(
                ''.join(traceback.format_exception(kind, value, trace))
                for kind, value, trace in self._callback_errors))

    def _no_library_left_open(self):
        """Fail the test that leaves the library database open.

        LibraryBackend() hands out one backend per process, opened on
        the database under the temporary home of whichever test asked
        first; a MainWindow asks as it is built, and only
        terminate_program() closes it.  Left open, it went to the next
        test on the same worker that asked for the library, pointing at
        a database whose directory had been removed, and every write
        there failed with "attempt to write a readonly database".
        """
        backend = sys.modules.get('mcomix.library.backend')
        if backend is None or backend._backend is None:
            return
        backend._backend.close()
        self.fail('left the library database open')

    def _restore(self):
        # Nothing this test changed is worth writing after it, and the
        # directory it would be written into is about to be gone.
        preferences.cancel_scheduled_write()
        # Before the paths go back to the reader's own: a thumbnail a
        # thread stores afterwards would go into their thumbnail store.
        wait_for_deletions()
        # Restore the global state setUp() changed. Leaving tempfile.tempdir
        # pointing into the temporary directory removed below would break
        # every later test that creates a temporary file of its own.
        for var, value in self._saved_environ.items():
            if value is None:
                os.environ.pop(var, None)
            else:
                os.environ[var] = value
        tempfile.tempdir = self._saved_tempdir
        for name, value in self._saved_paths.items():
            setattr(constants, name, value)
        # Leave the temporary directory behind for post-mortem analysis
        # when the test did not pass.
        if not self._test_failed():
            shutil.rmtree(self.tmp_dir, onexc=_make_writable_and_retry)

    def _test_failed(self):
        """Return True if the running test has already failed.

        There is no public API for this. Python 3.11 dropped the
        _resultForDoCleanups attribute this used to be read from, so go
        through the (private) outcome object instead where available.
        """
        result = getattr(getattr(self, '_outcome', None), 'result', None)
        if result is None:
            result = getattr(self, '_resultForDoCleanups', None)

        if hasattr(result, '_excinfo'):
            # When running under pytest.
            return any(exc.typename != 'XFailed'
                       for exc in result._excinfo or ())

        # When running under plain unittest.
        problems = list(getattr(result, 'failures', ())) + \
            list(getattr(result, 'errors', ()))
        return any(test.id() == self.id() for test, _traceback in problems)


class MainWindowLaterTest(MComixTest):

    """A test that opens the main window itself, if at all, over the
    user's directories made and the icons loaded; the window is closed
    after the test."""

    def setUp(self):
        super().setUp()
        self.prepare_main_window()
        self.window = None

    def tearDown(self):
        if self.window is None:
            pump()
        else:
            self.close_main_window()
        super().tearDown()


class MainWindowOpenTest(MainWindowLaterTest):

    """A test with the main window open, as it is when MComix has
    started with no book."""

    def setUp(self):
        super().setUp()
        self.open_main_window()
        pump()


class PageStoreCases:

    """What every store of things kept for single pages does: mixed
    into an MComixTest whose <store> is the module (page_marks,
    page_rotations), with _keep(book, page) keeping something for a
    page and _kept(book, page) saying whether something is kept."""

    store = None

    def _keep(self, book, page):
        raise NotImplementedError

    def _kept(self, book, page):
        raise NotImplementedError

    def _stored(self):
        """What the store's file holds, read again from the disk."""
        with open(self.store._store.path(), encoding='utf-8') as fd:
            return json.load(fd)

    def _read_again(self):
        self.store._store.forget()

    def test_it_is_read_back_from_the_file(self):
        self._keep('/books/a.cbz', 'p02.jpg')
        self._read_again()
        self.assertTrue(self._kept('/books/a.cbz', 'p02.jpg'))

    def test_it_follows_a_book_that_is_moved(self):
        self._keep('/books/a.cbz', 'p02.jpg')
        self.store.follow('/books/a.cbz', '/shelf/a.cbz')
        self._read_again()
        self.assertTrue(self._kept('/shelf/a.cbz', 'p02.jpg'))
        self.assertFalse(self._kept('/books/a.cbz', 'p02.jpg'))
        # A book nothing was said of leaves the file as it is.
        self.store.follow('/books/b.cbz', '/shelf/b.cbz')
        self.assertEqual(['/shelf/a.cbz'], list(self._stored()))

    def test_it_follows_a_folder_of_books_that_is_moved(self):
        old = os.path.abspath(os.path.join(os.sep, 'books'))
        new = os.path.abspath(os.path.join(os.sep, 'shelf'))
        inside = os.path.join(old, 'sub', 'a.cbz')
        outside = os.path.abspath(os.path.join(os.sep, 'books-old', 'b.cbz'))
        self._keep(inside, 'p02.jpg')
        self._keep(outside, 'p02.jpg')
        self.assertEqual(1, self.store.relocate(old, new))
        self._read_again()
        self.assertTrue(self._kept(os.path.join(new, 'sub', 'a.cbz'), 'p02.jpg'))
        self.assertFalse(self._kept(inside, 'p02.jpg'))
        self.assertTrue(self._kept(outside, 'p02.jpg'))
        self.assertEqual(0, self.store.relocate(old, new))

    def test_it_follows_pages_renamed_by_a_book_written_again(self):
        """The pages swap names at once; a page that keeps its name keeps
        what is kept for it, what is kept for a page the book no longer
        holds goes, and a book left with nothing leaves the file."""
        self._keep('/books/a.cbz', 'p01.jpg')
        self._keep('/books/a.cbz', 'p03.jpg')
        self._keep('/books/a.cbz', 'p04.jpg')
        self.store.rename_pages(
            '/books/a.cbz', {'p01.jpg': 'p02.jpg', 'p02.jpg': 'p01.jpg'},
            ['p01.jpg', 'p02.jpg', 'p04.jpg'])
        self._read_again()
        self.assertFalse(self._kept('/books/a.cbz', 'p01.jpg'))
        self.assertTrue(self._kept('/books/a.cbz', 'p02.jpg'))
        self.assertFalse(self._kept('/books/a.cbz', 'p03.jpg'))
        self.assertTrue(self._kept('/books/a.cbz', 'p04.jpg'))
        self.store.rename_pages('/books/a.cbz', {}, ['p05.jpg'])
        self.assertEqual({}, self._stored())


def session_tmp_dir():
    """A temporary directory that lasts as long as the test run.

    For what a test cannot take with it: a GObject that keeps writing to
    a file after the test that made it has passed, and whose own
    directory is removed the moment it does.
    """
    return _SESSION_TMPDIR


def line_art_png(size=(240, 320), mode='RGB', **options):
    """The bytes of a PNG of lines on white, which compresses as a page
    of line art does: its lossless WebP is smaller.  <options> go to
    Pillow's save()."""
    import io
    from PIL import Image, ImageDraw
    picture = Image.new(mode, size, 'white')
    draw = ImageDraw.Draw(picture)
    for step in range(0, size[0], 12):
        draw.line((step, 0, size[0] - step, size[1]), fill='black', width=2)
    buffer = io.BytesIO()
    picture.save(buffer, 'PNG', **options)
    return buffer.getvalue()


def drawn_page(seed, size=(600, 900)):
    """A page of panels drawn at random from <seed>, as a Pillow image:
    another seed, as good as surely another page."""
    import random
    from PIL import Image, ImageDraw
    chance = random.Random(seed)
    page = Image.new('RGB', size, 'white')
    draw = ImageDraw.Draw(page)
    width, height = size
    for _ in range(12):
        left, top = chance.randrange(width), chance.randrange(height)
        box = (left, top, left + chance.randrange(40, width // 2),
               top + chance.randrange(40, height // 2))
        colour = tuple(chance.randrange(256) for _ in range(3))
        if chance.random() < 0.5:
            draw.rectangle(box, fill=colour, outline='black', width=3)
        else:
            draw.ellipse(box, fill=colour, outline='black', width=3)
    return page


def encoded(picture, format, **options):
    """The bytes of the Pillow image <picture> saved as <format>, with
    <options> to its save()."""
    data = io.BytesIO()
    picture.save(data, format, **options)
    return data.getvalue()


def stop_on_the_second(window, reads, go):
    """Stop the work of <window>, a window with a Stop button, once a
    second book is being read (<reads> lists those begun) and held until
    <go> is set; then let it go on, and wait until <window> shows what
    it found."""
    assert wait_for(lambda: len(reads) == 2)
    window.response(Gtk.ResponseType.CANCEL)
    go.set()
    assert wait_for(lambda: window.finished, seconds=20)
    assert len(reads) == 2, reads


def damage_member(path, name):
    """Change the bytes of the file <name> in the ZIP at <path>, stored
    with no extra field, so that its checksum fails."""
    with zipfile.ZipFile(path) as book:
        info = book.getinfo(name)
    with open(path, 'r+b') as book:
        # Past the local header: 30 bytes, the name, no extra field.
        book.seek(info.header_offset + 30 + len(name) + 40)
        book.write(b'damaged')


# Helper to get path to testsuite sample files.

def sample_pages(count=3):
    """The paths of the first <count> of three pictures under
    test/files/images: an indexed JPEG, an RGB JPEG and an RGB PNG."""
    return [get_testfile_path('images', name)
            for name in ('01-JPG-Indexed.jpg', '02-JPG-RGB.jpg',
                         '03-PNG-RGB.png')[:count]]


def described_book(path, comicinfo=None):
    """Zip the first two of sample_pages() into <path> under their own
    names, with <comicinfo> as the book's ComicInfo.xml where one is
    given; answer <path>."""
    import zipfile
    with zipfile.ZipFile(path, 'w') as book:
        for page in sample_pages(2):
            book.write(page, os.path.basename(page))
        if comicinfo is not None:
            book.writestr('ComicInfo.xml', comicinfo)
    return path


def get_testfile_path(*components):
    return str(os.path.join(os.path.dirname(__file__), 'files', *components))


#: The book most tests open: an archive of pictures, test/files'
#: 01-ZIP-Normal.zip.
NORMAL_ZIP = get_testfile_path('archives', '01-ZIP-Normal.zip')


#: For a test of a file name that is not UTF-8.  Windows keeps names in
#: UTF-16, so the bytes such a test makes a name of cannot name a file
#: there, and os.fsdecode() refuses them.
posix_byte_names = unittest.skipIf(
    sys.platform == 'win32', 'Windows file names are UTF-16, not bytes')

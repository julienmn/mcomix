"""The harness every other test is built on.

MComixTest points a dozen paths MComix resolved at import time into a
temporary home, and nothing else keeps the suite off the reader's own
configuration.  Where that redirection is undone therefore matters as
much as that it happens: a test that closes its window from a cleanup -
which is where a window opened mid-test belongs, since a failing
assertion skips the rest of the body - had that cleanup run after the
real paths were back, and MComix wrote its bookmarks and its file
information into the reader's data directory.
"""

import os
import tempfile
import threading
import time
import unittest.mock

from gi.repository import GLib, Gtk

from . import MComixTest, close_a_main_window, session_tmp_dir, wait_for

from mcomix import constants
from mcomix import preferences
from mcomix import worker_thread
from mcomix.preferences import prefs


class RedirectionTest(MComixTest):

    """Where MComix writes while a test, and its cleanups, are running."""

    def test_the_paths_point_into_the_temporary_home(self):
        for name in self.REDIRECTED_PATHS:
            path = getattr(constants, name)
            self.assertTrue(path.startswith(self.tmp_dir),
                            '%s is %s, outside the temporary home'
                            % (name, path))

    def test_the_program_has_the_name_run_py_gives_it(self):
        """GLib takes the window class and the name a recent files entry
        is registered under from the program name, which run.py sets
        before it builds a window.  The suite builds them without
        run.py, and every book it recorded raised "no name of the
        application that is registering it was defined"."""
        self.assertEqual(GLib.get_prgname(), constants.APPNAME)
        self.assertEqual(GLib.get_application_name(), constants.APPNAME)

    def test_the_recent_files_store_outlives_every_test(self):
        """Gtk.RecentManager's default reads the data directory once and
        writes there for the rest of the process, so one built inside a
        test's temporary home goes on writing into a directory the next
        test has removed - which GTK reports on every change, and which
        races the removal itself."""
        store = Gtk.RecentManager.get_default()
        self.assertTrue(store.props.filename.startswith(session_tmp_dir()),
                        'the recent files store is at %s, which goes with '
                        'this test' % store.props.filename)

    def test_a_file_chooser_starts_out_in_the_temporary_home(self):
        """The folders a chooser starts in default to the home
        directory, which preferences took from constants at import time
        just as the paths above were, so a chooser with no book open to
        start from listed the reader's own home."""
        for key in ('path of last browsed in filechooser',
                    'path of last saved in filechooser'):
            self.assertTrue(prefs[key].startswith(self.tmp_dir),
                            '%s is %s, outside the temporary home'
                            % (key, prefs[key]))
            self.assertEqual(preferences._as_read[key], prefs[key],
                             'resetting %s would be written as a change'
                             % key)

    def test_a_cleanup_still_writes_into_the_temporary_home(self):
        """Cleanups run in the reverse of the order they were added in,
        so one a test registers must run before the harness undoes the
        redirection it registered first."""
        self.addCleanup(self._paths_are_still_redirected,
                        {name: getattr(constants, name)
                         for name in self.REDIRECTED_PATHS})

    def _paths_are_still_redirected(self, during_the_test):
        for name, path in during_the_test.items():
            self.assertEqual(getattr(constants, name), path,
                             '%s was put back before the cleanups ran' % name)

    def test_a_cleanup_still_has_the_temporary_directory(self):
        """It is removed once the cleanups are done, so that a cleanup
        writing a file has somewhere to write it."""
        self.addCleanup(self._temporary_directory_is_still_there)

    def _temporary_directory_is_still_there(self):
        self.assertTrue(os.path.isdir(self.tmp_dir),
                        '%s was removed before the cleanups ran'
                        % self.tmp_dir)

    def test_the_temporary_directory_is_where_tempfile_puts_things(self):
        self.assertTrue(
            tempfile.gettempdir().startswith(self.tmp_dir),
            'tempfile hands out %s' % tempfile.gettempdir())


class MainWindowClosedTest(MComixTest):

    """The main window a test opens is closed after it, even where
    nothing in the test closes it."""

    def test_a_window_no_tear_down_closes_still_stops_its_threads(self):
        """As where setUp() fails after it opened the window: unittest
        then skips tearDown(), which is what closes it, but still runs
        the cleanups.  Left running, the window's worker threads, which
        are not daemons, kept the next test's close waiting for good."""
        before = set(threading.enumerate())
        # Registered first, so it runs after the window's own cleanup.
        self.addCleanup(self._no_worker_thread_left, before)
        self.open_main_window_on_a_book()

    def test_a_pool_nothing_stopped_fails_the_close_instead_of_hanging(self):
        """A thumbnail list a failed test never stopped leaves its
        worker threads waiting for orders, and the next close of a main
        window in that process, which waits for every thread that is not
        a daemon, waited for them until the Windows CI cancelled the run
        and its failures went unreported."""
        window = self.open_main_window()
        pool = worker_thread.WorkerThread(lambda order: None, name='left')
        pool.append_order(1)
        self.assertTrue(wait_for(lambda: pool._threads
                                 and pool._in_hand == 0))
        threads = list(pool._threads)
        with unittest.mock.patch(__package__ + '.QUIT_JOIN_SECONDS', 0.1), \
                self.assertRaisesRegex(AssertionError, 'left'):
            close_a_main_window(window)
        for thread in threads:
            thread.join(5)
            self.assertFalse(thread.is_alive())

    def test_the_wait_for_stuck_pools_is_one_for_the_whole_close(self):
        """Each pool left running was waited for in turn, its full
        QUIT_JOIN_SECONDS, so eight of them made every close in that
        process take minutes and the Windows run its full hour."""
        window = self.open_main_window()
        pools = [worker_thread.WorkerThread(lambda order: None,
                                            name='left%d' % n)
                 for n in range(4)]
        for pool in pools:
            pool.append_order(1)
        self.assertTrue(wait_for(lambda: all(
            pool._threads and pool._in_hand == 0 for pool in pools)))
        started = time.monotonic()
        with unittest.mock.patch(__package__ + '.QUIT_JOIN_SECONDS', 0.5), \
                self.assertRaisesRegex(AssertionError, 'left3'):
            close_a_main_window(window)
        self.assertLess(time.monotonic() - started, 1.5)

    def test_a_quit_waited_for_in_vain_says_where_the_thread_waits(self):
        """The thread is often not the failing test's own, and the run
        that showed it may not show it again: the message has to say
        what holds it."""
        window = self.open_main_window()
        pool = worker_thread.WorkerThread(lambda order: None, name='left')
        pool.append_order(1)
        self.assertTrue(wait_for(lambda: pool._threads
                                 and pool._in_hand == 0))
        with unittest.mock.patch(__package__ + '.QUIT_JOIN_SECONDS', 0.1), \
                self.assertRaisesRegex(AssertionError,
                                       r'left, waiting in .*wait .*_run'):
            close_a_main_window(window)

    def _no_worker_thread_left(self, before):
        self.assertEqual(
            [thread.name for thread in threading.enumerate()
             if thread not in before and not thread.daemon], [])


class WindowLeftOnScreenTest(MComixTest):

    def test_a_window_left_up_is_named_with_what_it_says(self):
        """A dialog that shows up only now and then is told by its
        text: its class alone left the cause of a failure unknown."""
        from mcomix import message_dialog
        dialog = message_dialog.MessageDialog()
        dialog.set_text('A question only this test asks')
        dialog.present()
        with self.assertRaisesRegex(
                AssertionError,
                "left on screen: MessageDialog '.*A question only this "
                "test asks"):
            self._no_window_left_on_screen()
        self.assertFalse(dialog.get_visible())


class ThreadLeftRunningTest(MComixTest):

    """A test that leaves a thread running fails itself, as one that
    leaves a window up does: the next test on the same worker to close
    a main window waited for it, and failed over a thread it never
    started."""

    def test_a_pool_left_running_fails_the_test_that_started_it(self):
        before = set(threading.enumerate())
        pool = worker_thread.WorkerThread(lambda order: None, name='left')
        pool.append_order(1)
        self.assertTrue(wait_for(lambda: pool._threads
                                 and pool._in_hand == 0))
        threads = list(pool._threads)
        with unittest.mock.patch(__package__ + '.THREAD_END_SECONDS', 0.1), \
                self.assertRaisesRegex(AssertionError,
                                       r'left running: .*-left, waiting in'):
            self._no_thread_left_running(before)
        # And it is stopped, so that it fails no later test.
        for thread in threads:
            thread.join(5)
            self.assertFalse(thread.is_alive())

    def test_a_thread_about_to_end_is_given_time_to(self):
        before = set(threading.enumerate())
        threading.Thread(target=time.sleep, args=(0.2,),
                         name='ending').start()
        self._no_thread_left_running(before)

# vim: expandtab:sw=4:ts=4

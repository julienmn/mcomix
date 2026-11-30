"""The log MComix writes to its standard output."""

import faulthandler
import io
import logging
import os
import signal
import sys
import tempfile
import threading
import unittest
import unittest.mock

# Imported for what it does: it sets the 'mcomix' logger's handler up.
import mcomix.log  # noqa: F401


class LogTest(unittest.TestCase):

    def test_a_path_that_is_not_utf_8_is_written_as_escapes(self):
        """A name on disk that is not UTF-8 reaches Python with lone
        surrogates, and standard output encodes strictly: every line
        naming such a path came out as a "--- Logging error ---"
        traceback in place of the line."""
        stream = io.TextIOWrapper(io.BytesIO(), encoding='utf-8',
                                  errors='strict', write_through=True)
        handler = logging.StreamHandler(stream)
        handler.setFormatter(
            logging.getLogger('mcomix').handlers[0].formatter)
        record = logging.LogRecord('mcomix', logging.WARNING, __file__, 1,
                                   'extracting from %s', ('B\udcfccher.cbz',),
                                   None)
        handler.handle(record)
        written = stream.buffer.getvalue().decode('utf-8')
        self.assertIn('B\\udcfccher.cbz', written)


class LogFileTest(unittest.TestCase):

    """-o FILE, the log a build without a console - MComix.exe on
    Windows - is read by; and what nothing caught, which Python writes
    to a standard error such a build does not have."""

    def setUp(self):
        self.logger = logging.getLogger('mcomix')
        self.handlers = list(self.logger.handlers)
        self.addCleanup(setattr, self.logger, 'handlers', self.handlers)
        self.addCleanup(self.logger.setLevel, self.logger.level)
        self.logger.setLevel(logging.DEBUG)
        fd, self.path = tempfile.mkstemp(suffix='.log')
        os.close(fd)
        self.addCleanup(os.unlink, self.path)
        self.addCleanup(self._close_file_handlers)

    def _close_file_handlers(self):
        for handler in self.logger.handlers:
            if isinstance(handler, logging.FileHandler):
                handler.close()

    def _written(self):
        for handler in self.logger.handlers:
            handler.flush()
        with open(self.path, encoding='utf-8') as fp:
            return fp.read()

    @unittest.skipUnless(hasattr(signal, 'SIGUSR1'), 'Windows has no SIGUSR1')
    def test_sigusr1_writes_where_every_thread_is_into_the_file(self):
        """A MComix that has stopped answering leaves no traceback of
        its own: a reader sends it SIGUSR1 for the bug report, and the
        thread it waits on is seldom the one that hangs, so every
        thread is written, the parked ones too."""
        mcomix.log.log_to_file(self.path)
        mcomix.log.dump_threads_on_signal()
        self.addCleanup(faulthandler.unregister, signal.SIGUSR1)
        release = threading.Event()
        parked = threading.Event()

        def parked_for_good():
            parked.set()
            release.wait(20)
        thread = threading.Thread(target=parked_for_good)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(release.set)
        self.assertTrue(parked.wait(10))
        os.kill(os.getpid(), signal.SIGUSR1)
        written = self._written()
        self.assertIn('test_sigusr1_writes_where_every_thread_is_into_the_file',
                      written)
        self.assertIn('parked_for_good', written)

    def test_the_log_goes_to_the_file_as_well(self):
        with open(self.path, 'w') as fp:
            fp.write('the log of the time before\n')
        mcomix.log.log_to_file(self.path)
        mcomix.log.debug('Page %d is available', 1)
        written = self._written()
        self.assertNotIn('the time before', written)
        self.assertRegex(written, r'DEBUG: Page 1 is available')

    def test_a_line_carries_the_time_to_the_millisecond(self):
        """The steps of a start are logged as they begin, and most of
        them take less than a second: to the second, a log of a slow
        start could not say which step took the time."""
        mcomix.log.log_to_file(self.path)
        mcomix.log.debug('Started')
        self.assertRegex(self._written(),
                         r'^\d\d:\d\d:\d\d\.\d{3} \[MainThread\] DEBUG: Started$')

    def _logging_uncaught(self):
        """Log to self.path what nothing catches, in any thread, until
        the test ends."""
        self.addCleanup(setattr, sys, 'excepthook', sys.excepthook)
        self.addCleanup(setattr, threading, 'excepthook', threading.excepthook)
        mcomix.log.log_to_file(self.path)
        mcomix.log.log_uncaught_exceptions()

    def test_what_nothing_caught_is_logged_with_its_traceback(self):
        self._logging_uncaught()
        try:
            raise TypeError("Couldn't find foreign struct converter")
        except TypeError as error:
            sys.excepthook(type(error), error, error.__traceback__)
        try:
            raise ValueError('in a worker')
        except ValueError as error:
            thread = threading.Thread(name='extract')
            threading.excepthook(threading.ExceptHookArgs(
                (type(error), error, error.__traceback__, thread)))
        written = self._written()
        self.assertIn('ERROR: Uncaught exception\nTraceback', written)
        self.assertIn("TypeError: Couldn't find foreign struct converter",
                      written)
        self.assertIn('Uncaught exception in thread extract\nTraceback',
                      written)
        self.assertIn('ValueError: in a worker', written)

    def test_an_interrupt_and_a_thread_that_exits_are_not_logged(self):
        self._logging_uncaught()
        # Ctrl+C goes where Python sends it: a line on standard error.
        with unittest.mock.patch.object(sys, '__excepthook__') as python:
            sys.excepthook(KeyboardInterrupt, KeyboardInterrupt(), None)
        python.assert_called_once()
        threading.excepthook(threading.ExceptHookArgs(
            (SystemExit, SystemExit(0), None, threading.Thread())))
        self.assertEqual('', self._written())

# vim: expandtab:sw=4:ts=4

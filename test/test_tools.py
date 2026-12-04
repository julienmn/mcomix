import functools
import itertools
import ntpath
import os
import random
import shutil
import stat
import subprocess
import sys
import tempfile
import types
import unittest
import unittest.mock
import warnings
from unittest import mock

from . import replace_held_once, windows_refusal

from mcomix import tools
from mcomix.archive import rar


class TestCompileRotations(unittest.TestCase):

    """The one rotation a series of them amounts to."""

    def test_rotations_that_fit_in_a_turn_are_added_up(self) -> None:
        self.assertEqual(tools.compile_rotations(90, 180), 270)
        self.assertEqual(tools.compile_rotations(0, 90), 90)
        self.assertEqual(tools.compile_rotations(90), 90)
        self.assertEqual(tools.compile_rotations(), 0)

    def test_a_full_turn_and_more_comes_back_into_range(self) -> None:
        """Each rotation was brought into range on its way in, but the
        running total was not, so anything adding up to a full turn or
        more came out as an angle no other caller accepts: four turns of
        90 degrees left the preference at 360, and 270 with 180 gave 450
        where angle_to_gdkpixbuf_rotation() raises."""
        self.assertEqual(tools.compile_rotations(270, 90), 0)
        self.assertEqual(tools.compile_rotations(270, 180), 90)
        self.assertEqual(tools.compile_rotations(270, 270), 180)
        self.assertEqual(tools.compile_rotations(180, 180), 0)
        self.assertEqual(tools.compile_rotations(90, 90, 90, 90), 0)

    def test_turning_ninety_degrees_four_times_comes_back_to_where_it_began(self) -> None:
        rotation = 0
        for _turn in range(4):
            rotation = tools.compile_rotations(rotation, 90)
        self.assertEqual(rotation, 0)

    def test_every_answer_is_one_a_rotation_can_be_asked_for(self) -> None:
        for first in (0, 90, 180, 270):
            for second in (0, 90, 180, 270):
                self.assertIn(tools.compile_rotations(first, second),
                              (0, 90, 180, 270))


class TestAxisMaps(unittest.TestCase):

    """remap_axes() and the order that undoes it."""

    def test_the_inverse_undoes_the_remapping(self) -> None:
        """MComix only ever swaps two axes, and a swap is its own
        inverse, so this went unnoticed: inverse_axis_map() returned the
        order it was given rather than the one that reverses it."""
        for order in ((0, 1), (1, 0), (0, 2, 1), (1, 2, 0), (2, 0, 1),
                      (3, 0, 1, 2)):
            vector = list('abcd'[:len(order)])
            remapped = tools.remap_axes(vector, order)
            self.assertEqual(
                tools.remap_axes(remapped, tools.inverse_axis_map(order)),
                vector, 'order %r did not come back' % (order,))

    def test_the_inverse_of_a_swap_is_the_swap(self) -> None:
        self.assertEqual(tools.inverse_axis_map((0, 1)), [0, 1])
        self.assertEqual(tools.inverse_axis_map((1, 0)), [1, 0])


class TestAlphanumericSort(unittest.TestCase):
    def test_numbers_are_ordered_naturally(self) -> None:
        lst = ['10.jpg', '2.jpg']
        tools.alphanumeric_sort(lst)
        self.assertListEqual(lst, ['2.jpg', '10.jpg'])

    def test_sort_with_mixed_number_and_string_files(self) -> None:
        lst = ['text_2.jpg', '2_text.jpg']
        tools.alphanumeric_sort(lst)
        self.assertListEqual(lst, ['2_text.jpg', 'text_2.jpg'])

    def test_sort_creates_strict_order(self) -> None:
        lst = ['Comic 001-01.jpg', 'Comic 001-00.jpg', 'zCover.jpg', 'Comic 001-03.jpg']
        tools.alphanumeric_sort(lst)
        self.assertListEqual(lst, ['Comic 001-00.jpg', 'Comic 001-01.jpg', 'Comic 001-03.jpg', 'zCover.jpg'])


    def test_a_digit_that_is_not_a_number_is_sorted_as_text(self) -> None:
        """str.isdigit() is true of the superscripts and the circled
        numbers, which int() refuses: a page named "m\u00b2" made the sort
        raise ValueError, and the book could not be listed at all."""
        lst = ['page 1\u00b23.jpg', '10.jpg', '2.jpg']
        tools.alphanumeric_sort(lst)
        self.assertListEqual(lst, ['2.jpg', '10.jpg', 'page 1\u00b23.jpg'])


    def test_the_order_does_not_depend_on_the_order_listed(self) -> None:
        """Names that differ only in case or in leading zeros compared
        equal, and the sort kept them in whatever order the directory
        or the archive listed them: all 24 orders of these four came
        out as 24 different sorts."""
        names = ['Page1.jpg', 'page1.jpg', 'page01.jpg', 'PAGE001.jpg']
        sorts = set()
        for listed in itertools.permutations(names):
            lst = list(listed)
            tools.alphanumeric_sort(lst)
            sorts.add(tuple(lst))
        self.assertEqual(1, len(sorts), sorts)

    def test_numbers_still_come_before_the_case_of_a_name(self) -> None:
        lst = ['page10.jpg', 'Page2.jpg', 'page2.jpg']
        tools.alphanumeric_sort(lst)
        self.assertListEqual(lst, ['Page2.jpg', 'page2.jpg', 'page10.jpg'])

    def test_the_key_orders_names_as_comparing_them_run_by_run_does(self) -> None:
        """The key is a tuple Python compares by itself; the order is
        the one of comparing the runs of two names one by one, a run of
        digits against a run of anything else as text, and the names
        themselves where the runs are all the same."""
        def runs(name: str) -> list[int | str]:
            return [int(run) if run.isdecimal() else run
                    for run in tools.NUMERIC_REGEXP.findall(name.lower())]

        def before(left_name: str, right_name: str) -> bool:
            for left, right in itertools.zip_longest(
                    runs(left_name), runs(right_name), fillvalue=''):
                if isinstance(left, int) and isinstance(right, int):
                    if left != right:
                        return left < right
                elif str(left) != str(right):
                    return str(left) < str(right)
            return left_name < right_name

        alphabet = list('0123456789aAzZ .-_/(~:') + [
            '²', '٣', 'é', 'É', '①', '１']
        chooser = random.Random(1234)

        def name() -> str:
            return ''.join(chooser.choice(alphabet)
                           for _ in range(chooser.randint(0, 7)))

        for _ in range(3000):
            left = name()
            right = (left[:chooser.randint(0, len(left))] + name()
                     if chooser.random() < 0.3 else name())
            expected = sorted([left, right], key=functools.cmp_to_key(
                lambda a, b: before(b, a) - before(a, b)))
            got = [left, right]
            tools.alphanumeric_sort(got)
            self.assertEqual(expected, got)
            self.assertEqual(
                before(left, right),
                tools.natural_key(left) < tools.natural_key(right),
                (left, right))

class TestAtomicWrite(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp_dir, 'preferences.conf')

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp_dir)

    def test_old_content_is_readable_until_write_finished(self) -> None:
        # Several instances quitting at once (e.g. by "pkill mcomix") used to
        # truncate each other's config files, leaving the next started
        # instance with an unparsable file and thus default settings.
        with open(self.path, 'w') as file:
            file.write('old')

        with tools.atomic_write(self.path) as file:
            file.write('new')
            with open(self.path, 'r') as concurrent_reader:
                self.assertEqual(concurrent_reader.read(), 'old')

        with open(self.path, 'r') as file:
            self.assertEqual(file.read(), 'new')
        self.assertListEqual(os.listdir(self.tmp_dir), ['preferences.conf'])

    def test_failed_write_keeps_old_content(self) -> None:
        with open(self.path, 'wb') as file:
            file.write(b'old')

        with self.assertRaises(RuntimeError):
            with tools.atomic_write(self.path, binary=True) as file:
                file.write(b'new')
                raise RuntimeError('write failed')

        with open(self.path, 'rb') as file:
            self.assertEqual(file.read(), b'old')
        self.assertListEqual(os.listdir(self.tmp_dir), ['preferences.conf'])

    @unittest.skipIf(sys.platform == 'win32',
                     'a name this long under the test folder passes MAX_PATH')
    def test_a_name_nearly_as_long_as_a_name_can_be(self) -> None:
        # The temporary file began with the whole name, which took it
        # past the 255 bytes a file system allows a name.
        self.path = os.path.join(self.tmp_dir, 'x' * 250)
        with tools.atomic_write(self.path) as file:
            file.write('new')
        self.assertListEqual(os.listdir(self.tmp_dir), ['x' * 250])

    def test_a_file_held_open_for_a_moment_is_still_written(self) -> None:
        """Windows refuses to replace a file something has open, and a
        virus scanner opens the file just written: the preferences, the
        key bindings or a book's kept direction were lost until the
        next write."""
        with replace_held_once() as refusals:
            with tools.atomic_write(self.path) as file:
                file.write('new')
        self.assertEqual([], refusals, 'the write never met the refusal')
        with open(self.path) as file:
            self.assertEqual(file.read(), 'new')
        self.assertListEqual(os.listdir(self.tmp_dir), ['preferences.conf'])

    def test_text_is_written_as_utf8_whatever_the_locale(self) -> None:
        """The stores that keep a book's path, read back as UTF-8, were
        written in the locale's encoding: under a Windows code page or
        LC_ALL=C a name it has no character for raised
        UnicodeEncodeError, and one it had was written so it could not
        be read back, dropping everything kept."""
        script = ('import sys\n'
                  'from mcomix import tools\n'
                  'with tools.atomic_write(sys.argv[1]) as file:\n'
                  '    file.write("Ast\\xe9rix \\u8868\\u7d19")\n')
        environment = dict(os.environ, LC_ALL='C', PYTHONUTF8='0',
                           PYTHONCOERCECLOCALE='0', PYTHONIOENCODING='')
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        environment['PYTHONPATH'] = os.pathsep.join(
            filter(None, (root, environment.get('PYTHONPATH'))))
        subprocess.run([sys.executable, '-c', script, self.path],
                       env=environment, check=True, timeout=60,
                       capture_output=True)
        with open(self.path, encoding='utf-8') as file:
            self.assertEqual(file.read(), 'Ast\xe9rix \u8868\u7d19')

    @unittest.skipIf(sys.platform == 'win32', 'symbolic links need privileges')
    def test_a_linked_file_stays_linked(self) -> None:
        """Settings kept elsewhere and linked into place, as dotfile
        managers do: the new file was renamed over the link, so the
        link was gone and what it pointed at never changed again."""
        kept = os.path.join(self.tmp_dir, 'dotfiles')
        os.makedirs(kept)
        target = os.path.join(kept, 'preferences.conf')
        with open(target, 'w') as file:
            file.write('old')
        os.symlink(target, self.path)

        with tools.atomic_write(self.path) as file:
            file.write('new')

        self.assertTrue(os.path.islink(self.path))
        with open(target, 'r') as file:
            self.assertEqual(file.read(), 'new')
        self.assertListEqual(os.listdir(kept), ['preferences.conf'])


class TestDiskSpelling(unittest.TestCase):

    """A path as the file system spells it, where case does not matter
    to the file system.  Tried here on whatever this one is, with case
    taken to be blind."""

    def setUp(self) -> None:
        self.tmp_dir = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp_dir)
        self.book = os.path.join(self.tmp_dir, 'Comics', 'Vol1.cbz')
        os.makedirs(os.path.dirname(self.book))
        with open(self.book, 'wb'):
            pass
        patcher = unittest.mock.patch.object(tools, '_CASE_BLIND', True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_each_name_is_spelled_as_its_folder_lists_it(self) -> None:
        typed = os.path.join(self.tmp_dir, 'COMICS', 'vol1.CBZ')
        self.assertEqual(self.book, tools.disk_spelling(typed))

    def test_a_path_spelled_right_stays(self) -> None:
        self.assertEqual(self.book, tools.disk_spelling(self.book))

    def test_a_relative_path_is_made_absolute(self) -> None:
        saved = os.getcwd()
        os.chdir(self.tmp_dir)
        self.addCleanup(os.chdir, saved)
        self.assertEqual(self.book, tools.disk_spelling(
            os.path.join('comics', 'VOL1.cbz')))

    def test_what_is_not_there_stays_as_it_was_given(self) -> None:
        typed = os.path.join(self.tmp_dir, 'COMICS', 'gone', 'Vol1.cbz')
        self.assertEqual(os.path.join(self.tmp_dir, 'Comics', 'gone',
                                      'Vol1.cbz'),
                         tools.disk_spelling(typed))

    @unittest.skipIf(sys.platform in ('win32', 'darwin'),
                     'the file system takes the two names for one file')
    def test_two_names_differing_only_in_case_are_not_guessed(self) -> None:
        with open(os.path.join(self.tmp_dir, 'Comics', 'VOL1.cbz'), 'wb'):
            pass
        typed = os.path.join(self.tmp_dir, 'Comics', 'vol1.cbz')
        self.assertEqual(typed, tools.disk_spelling(typed))
        self.assertEqual(self.book, tools.disk_spelling(self.book))

    @unittest.skipIf(sys.platform != 'win32', 'a drive letter is Windows')
    def test_the_drive_letter_is_upper_case(self) -> None:
        drive, rest = os.path.splitdrive(self.book)
        self.assertEqual(self.book,
                         tools.disk_spelling(drive.lower() + rest.upper()))


@unittest.skipIf(sys.platform == 'win32', 'the XDG directories are for Unix')
class TestXdgDirectories(unittest.TestCase):

    """Where the settings, the library and the thumbnails go.

    The base directory specification says a variable that is empty, or
    that names a relative path, is to be ignored in favour of the
    default.  An empty one was taken as it was: $XDG_CONFIG_HOME set to
    nothing put MComix' settings in a directory called mcomix under
    whatever directory it was started from."""

    CASES = (
        (tools.get_config_directory, 'XDG_CONFIG_HOME', ('.config', 'mcomix')),
        (tools.get_data_directory, 'XDG_DATA_HOME', ('.local/share', 'mcomix')),
        (tools.get_cache_directory, 'XDG_CACHE_HOME', ('.cache', 'mcomix')),
        (tools.get_thumbnail_directory, 'XDG_CACHE_HOME',
         ('.cache', 'thumbnails', 'normal')),
    )

    def _with(self, variable, value, function):
        saved = os.environ.get(variable)
        if value is None:
            os.environ.pop(variable, None)
        else:
            os.environ[variable] = value
        try:
            return function()
        finally:
            if saved is None:
                os.environ.pop(variable, None)
            else:
                os.environ[variable] = saved

    def test_an_unset_empty_or_relative_variable_is_ignored(self):
        home = os.path.expanduser('~')
        for function, variable, default in self.CASES:
            for value in (None, '', 'relative/dir'):
                with self.subTest(variable=variable, value=value):
                    self.assertEqual(os.path.join(home, *default),
                                     self._with(variable, value, function))

    def test_an_absolute_variable_is_used(self):
        for function, variable, default in self.CASES:
            with self.subTest(variable=variable):
                self.assertEqual(
                    os.path.join('/somewhere', *default[1:]),
                    self._with(variable, '/somewhere', function))


class TestWindowsDirectories(unittest.TestCase):

    """Where the settings, the library and the thumbnails go on Windows,
    checked here with ntpath's expandvars, which is what os.path is
    there: posixpath's leaves %APPDATA% as it is."""

    def test_everything_goes_into_mcomix_under_appdata(self):
        roaming = '/Users/reader/AppData/Roaming'
        with mock.patch.object(sys, 'platform', 'win32'), \
                mock.patch.object(os.path, 'expandvars', ntpath.expandvars), \
                mock.patch.dict(os.environ, {'APPDATA': roaming}):
            self.assertEqual(os.path.join(roaming, 'MComix'),
                             tools.get_config_directory())
            self.assertEqual(os.path.join(roaming, 'MComix'),
                             tools.get_data_directory())
            self.assertEqual(os.path.join(roaming, 'MComix'),
                             tools.get_cache_directory())
            self.assertEqual(
                os.path.join(roaming, 'MComix', '.thumbnails', 'normal'),
                tools.get_thumbnail_directory())
            # The profile itself, where the choosers open: the MComix
            # folder in it is where the settings were before %APPDATA%,
            # and is moved away at the first start.
            self.assertEqual(os.path.expanduser('~'),
                             tools.get_home_directory())


class TestThreadCount(unittest.TestCase):

    """The automatic setting of the two thread preferences."""

    def _available(self, count):
        """Patch whichever call thread_count() asks for the processors
        this process may run on, so that it answers <count>."""
        if sys.version_info >= (3, 13):
            return unittest.mock.patch.object(
                os, 'process_cpu_count', return_value=count)
        return unittest.mock.patch.object(
            os, 'sched_getaffinity', return_value=set(range(count)),
            create=True)

    def test_a_chosen_number_is_kept(self):
        for chosen in (1, 3, 16):
            with self.subTest(chosen=chosen), self._available(24):
                self.assertEqual(chosen, tools.thread_count(chosen))

    def test_zero_is_one_thread_for_each_processor(self):
        for available in (1, 2, 8, 24):
            with self.subTest(available=available), \
                    self._available(available):
                self.assertEqual(available, tools.thread_count(0))

    def test_zero_follows_the_processors_however_many(self):
        with self._available(256):
            self.assertEqual(256, tools.thread_count(0))

    def test_zero_is_one_thread_where_the_count_is_unknown(self):
        if sys.version_info < (3, 13):
            self.skipTest('os.process_cpu_count() is new in Python 3.13')
        with self._available(None):
            self.assertEqual(1, tools.thread_count(0))

    def _memory(self, gigabytes):
        return unittest.mock.patch.object(
            tools, 'physical_memory',
            return_value=None if gigabytes is None else gigabytes * 2**30)

    def test_threads_that_cost_memory_take_a_sixteenth_of_it(self):
        """A thread with a process of its own, as the PDF reader's
        have, cost 3 GB for one book when there was one per
        processor."""
        # 9 GB holds four and a half: a pool takes whole threads.
        for gigabytes, expected in ((8, 4), (9, 4), (16, 8), (64, 24)):
            with self.subTest(gigabytes=gigabytes), self._available(24), \
                    self._memory(gigabytes):
                count = tools.thread_count(0, 128 * 2**20)
                self.assertIs(int, type(count))
                self.assertEqual(expected, count)

    def test_threads_that_cost_more_than_the_share_still_get_one(self):
        with self._available(24), self._memory(1):
            self.assertEqual(1, tools.thread_count(0, 2**30))

    def test_threads_that_cost_nothing_follow_the_processors_alone(self):
        with self._available(24), self._memory(1):
            self.assertEqual(24, tools.thread_count(0))

    def test_an_unknown_memory_leaves_the_processors(self):
        with self._available(24), self._memory(None):
            self.assertEqual(24, tools.thread_count(0, 128 * 2**20))

    def test_a_chosen_number_is_kept_whatever_each_thread_costs(self):
        with self._available(24), self._memory(1):
            self.assertEqual(20, tools.thread_count(20, 2**30))


class TestPhysicalMemory(unittest.TestCase):

    def test_this_machine_says_how_much_it_has(self):
        """The real call, on Windows as well: the structure handed to
        GlobalMemoryStatusEx is only ever checked against Windows
        itself, a stand-in fills in whatever it is given."""
        memory = tools.physical_memory()
        self.assertIsNotNone(memory)
        self.assertGreater(memory, 2**20)

    def test_an_unanswered_question_is_no_answer(self):
        with unittest.mock.patch.object(os, 'sysconf', return_value=-1, create=True):
            if sys.platform != 'win32':
                self.assertIsNone(tools.physical_memory())

    def _windows(self, answer, total):
        """Ask as Windows is asked, with GlobalMemoryStatusEx answering
        <answer> and filling in <total> bytes."""
        def global_memory_status(pointer):
            pointer._obj.ullTotalPhys = total
            return answer
        windll = unittest.mock.Mock()
        windll.kernel32.GlobalMemoryStatusEx.side_effect = global_memory_status
        with unittest.mock.patch.object(sys, 'platform', 'win32'), \
                unittest.mock.patch('ctypes.windll', windll, create=True):
            return tools.physical_memory()

    def test_windows_is_asked_for_its_memory_status(self):
        self.assertEqual(16 * 2**30, self._windows(1, 16 * 2**30))

    def test_a_windows_call_that_fails_is_no_answer(self):
        self.assertIsNone(self._windows(0, 16 * 2**30))


class TestFormatsToRegex(unittest.TestCase):

    """The archive and image extensions are matched by a pattern built
    once, when archive_tools and image_tools are imported, so a test of
    those modules never builds it again."""

    FORMATS = {'ZIP': (('application/zip',), ('cbz', 'zip')),
               'RAR': (('application/x-rar',), ('cbr', 'r.ar'))}

    def test_an_extension_at_the_end_of_a_name_matches_in_any_case(self):
        pattern = tools.formats_to_regex(self.FORMATS)
        for name, extension in (('book.cbz', 'cbz'), ('Book.CBR', 'CBR'),
                                ('a.b.zip', 'zip'), ('x.r.ar', 'r.ar')):
            with self.subTest(name=name):
                match = pattern.search(name)
                self.assertIsNotNone(match)
                self.assertEqual(extension, match.group(1))

    def test_nothing_else_matches(self):
        """Not a MIME type, not an extension inside the name or without
        its dot, and not a dot in an extension taken as any character."""
        pattern = tools.formats_to_regex(self.FORMATS)
        for name in ('book.application/zip', 'book.cbz.txt', 'bookcbz',
                     'x.rxar', 'book.cb'):
            with self.subTest(name=name):
                self.assertIsNone(pattern.search(name))


class TestNumberOfDigits(unittest.TestCase):

    def test_zero_has_one_digit(self):
        """log10 of it would raise."""
        self.assertEqual(1, tools.number_of_digits(0))
        self.assertEqual(3, tools.number_of_digits(-120))


@unittest.skipIf(sys.platform == 'win32', 'Windows foresees no refusal')
class TestTrashRefuses(unittest.TestCase):

    """Whether GLib's trash will take a file, found out without trying:
    a file in a folder bind-mounted from another partition was offered
    to the trash, refused, and only then offered for deleting for good,
    once the book had been closed.

    GLib is stood in for by both shapes its calls have had, so that the
    test does not depend on the GLib it runs on: the floors job's, 2.80,
    has only the names 2.84 deprecated."""

    def setUp(self):
        from test import real_trash_refuses
        self.trash_refuses = real_trash_refuses
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder)
        self.path = os.path.join(self.folder, 'book.cbz')
        with open(self.path, 'wb') as handle:
            handle.write(b'not really a book')

    def _mount_top(self):
        top = self.folder
        while not os.path.ismount(top):
            top = os.path.dirname(top)
        return top

    @staticmethod
    def _entry():
        """A mount entry, as GLib 2.84 hands one over."""
        entry = unittest.mock.Mock()
        entry.is_system_internal.return_value = True
        return entry

    @staticmethod
    def _glib(entry, old=False, internal=True):
        """GioUnix as GLib 2.84 has it, or as 2.80 to 2.83 had it."""
        if old:
            return types.SimpleNamespace(
                mount_at=unittest.mock.Mock(return_value=(entry, 0)),
                mount_is_system_internal=unittest.mock.Mock(
                    return_value=internal))
        return types.SimpleNamespace(
            mount_entry_at=unittest.mock.Mock(return_value=(entry, 0)))

    def _refuses(self, glib, home='/proc', portal=False):
        """Ask about the file with <glib> as GioUnix, the home folder at
        <home> (/proc is never the file's device) and GLib trashing
        through the portal or not, as <portal> says."""
        with unittest.mock.patch.object(tools, '_gio_unix',
                                        return_value=glib), \
                unittest.mock.patch.object(tools, '_trash_through_portal',
                                           return_value=portal), \
                unittest.mock.patch.object(tools.GLib, 'get_home_dir',
                                           return_value=home):
            return self.trash_refuses(self.path)

    def test_a_file_on_the_home_folder_s_device_goes_to_its_trash(self):
        glib = self._glib(self._entry())
        self.assertFalse(self._refuses(glib, home=self.folder))
        glib.mount_entry_at.assert_not_called()

    def test_a_mount_glib_counts_as_internal_has_no_trash(self):
        glib = self._glib(self._entry())
        self.assertTrue(self._refuses(glib))
        glib.mount_entry_at.assert_called_once_with(self._mount_top())

    def _refuses_where_the_mount_ends_here(self):
        """Ask with the file's folder as the top of a mount that GLib
        keeps a trash on."""
        entry = self._entry()
        entry.is_system_internal.return_value = False
        with unittest.mock.patch.object(tools, '_folders_up_the_mount',
                                        return_value=[self.folder]):
            return self._refuses(self._glib(entry))

    def test_any_other_mount_keeps_a_trash_of_its_own(self):
        self.assertFalse(self._refuses_where_the_mount_ends_here())

    def test_a_mount_whose_trash_is_taken_has_none(self):
        """By a file of its name; GLib tried to make a folder there and
        refused only then."""
        trash = os.path.join(self.folder, '.Trash-%d' % os.getuid())
        open(trash, 'wb').close()
        self.assertTrue(self._refuses_where_the_mount_ends_here())
        os.remove(trash)
        os.mkdir(trash)
        self.assertFalse(self._refuses_where_the_mount_ends_here())

    def test_a_mount_that_cannot_be_written_to_has_none(self):
        with unittest.mock.patch.object(tools.os, 'access',
                                        return_value=False):
            self.assertTrue(self._refuses_where_the_mount_ends_here())

    def test_a_trash_for_every_user_will_do(self):
        shared = os.path.join(self.folder, '.Trash')
        os.mkdir(shared)
        own = os.path.join(shared, str(os.getuid()))
        os.mkdir(own)
        taken = os.path.join(self.folder, '.Trash-%d' % os.getuid())
        open(taken, 'wb').close()
        self.assertTrue(self._refuses_where_the_mount_ends_here())
        os.chmod(shared, 0o1777)
        self.assertFalse(self._refuses_where_the_mount_ends_here())

    def test_a_mount_glib_does_not_know_has_no_trash(self):
        self.assertTrue(self._refuses(self._glib(None)))

    def test_glib_before_2_84_is_asked_by_the_old_names(self):
        entry = object()
        glib = self._glib(entry, old=True)
        self.assertTrue(self._refuses(glib))
        glib.mount_at.assert_called_once_with(self._mount_top())
        glib.mount_is_system_internal.assert_called_once_with(entry)
        # The top of the mount may be one this user cannot write in, as
        # "/" is: the file's folder stands in for it.
        with unittest.mock.patch.object(tools, '_folders_up_the_mount',
                                        return_value=[self.folder]):
            self.assertFalse(self._refuses(
                self._glib(entry, old=True, internal=False)))
        self.assertTrue(self._refuses(self._glib(None, old=True)))

    def test_without_gio_unix_nothing_is_foreseen(self):
        self.assertFalse(self._refuses(None))

    def test_in_a_sandbox_the_portal_s_refusal_is_not_foreseen(self):
        """In a Flatpak GLib trashes through the portal, outside the
        sandbox, whose mounts are not the ones read here: a folder the
        sandbox shows bind-mounted is a plain mount outside it."""
        glib = self._glib(self._entry())
        self.assertFalse(self._refuses(glib, portal=True))
        glib.mount_entry_at.assert_not_called()

    def test_glib_s_marks_of_a_sandbox_are_read_as_it_reads_them(self):
        bare = {name: value for name, value in os.environ.items()
                if name not in ('GIO_USE_PORTALS', 'SNAP')}
        for flatpak, environ, portal in (
                (False, {}, False),
                (True, {}, True),
                (False, {'GIO_USE_PORTALS': '1'}, True),
                (False, {'GIO_USE_PORTALS': '0'}, False),
                (False, {'SNAP': '/snap/mcomix/1'}, True)):
            with self.subTest(flatpak=flatpak, environ=environ), \
                    unittest.mock.patch.dict(os.environ, bare | environ,
                                             clear=True), \
                    unittest.mock.patch.object(
                        tools.os.path, 'exists',
                        lambda path, flatpak=flatpak:
                        flatpak and path == '/.flatpak-info'):
                self.assertEqual(portal, tools._trash_through_portal())

    def test_a_file_that_is_not_there_is_left_to_the_trash_to_refuse(self):
        self.path = os.path.join(self.folder, 'gone.cbz')
        self.assertFalse(self._refuses(self._glib(self._entry())))

    def test_the_glib_installed_here_answers_without_a_warning(self):
        """The calls themselves, on whichever GLib this is: a name it
        does not have, or one it deprecates, shows up here."""
        glib = tools._gio_unix()
        if glib is None:
            self.skipTest('GLib has no GioUnix here')
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            self.assertIsInstance(tools._mount_has_no_trash(glib, '/'), bool)


@unittest.skipIf(sys.platform == 'win32', 'Windows keeps a recycle bin')
class TestMadeTrash(unittest.TestCase):

    """A trash folder of MComix's making, where the trash refuses."""

    def setUp(self):
        self.top = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.top)
        self.folder = os.path.join(self.top, 'a series')
        os.mkdir(self.folder)
        self.trash = os.path.join(self.top, '.Trash-%d' % os.getuid())
        self.enterContext(unittest.mock.patch.object(
            tools, '_folders_up_the_mount',
            return_value=[self.folder, self.top]))

    def _book(self, text=b'a book'):
        path = os.path.join(self.folder, 'b\xfc 1.cbz')
        with open(path, 'wb') as book:
            book.write(text)
        return path

    def test_it_is_made_at_the_top_of_the_mount(self):
        book = self._book()
        self.assertEqual(self.trash, tools.made_trash(book))
        self.assertFalse(os.path.exists(self.trash), 'made by asking')
        self.assertEqual(self.trash, tools.move_to_made_trash(book))
        self.assertFalse(os.path.exists(book))
        self.assertEqual(0o700, stat.S_IMODE(os.stat(self.trash).st_mode))
        with open(os.path.join(self.trash, 'info',
                               'b\xfc 1.cbz.trashinfo')) as info:
            self.assertRegex(info.read(), (
                r'\A\[Trash Info\]\nPath=a%20series/b%C3%BC%201\.cbz\n'
                r'DeletionDate=\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\n\Z'))

    def test_a_name_taken_in_it_is_numbered(self):
        for text in (b'first', b'second'):
            tools.move_to_made_trash(self._book(text))
        files = os.path.join(self.trash, 'files')
        self.assertEqual(['b\xfc 1 (2).cbz', 'b\xfc 1.cbz'],
                         sorted(os.listdir(files)))
        with open(os.path.join(files, 'b\xfc 1.cbz'), 'rb') as book:
            self.assertEqual(b'first', book.read())
        self.assertEqual(2, len(os.listdir(os.path.join(self.trash, 'info'))))

    def test_it_is_made_lower_down_where_the_top_cannot_hold_it(self):
        # A link there leads somewhere else, whoever made it.
        os.symlink(self.folder, self.trash)
        book = self._book()
        self.assertEqual(os.path.join(self.folder,
                                      os.path.basename(self.trash)),
                         tools.made_trash(book))

    def test_nowhere_to_make_it_leaves_the_file(self):
        book = self._book()
        with unittest.mock.patch.object(tools.os, 'access',
                                        return_value=False):
            self.assertIsNone(tools.made_trash(book))
            with self.assertRaises(OSError):
                tools.move_to_made_trash(book)
        self.assertTrue(os.path.exists(book))

    def test_a_move_that_fails_leaves_nothing_behind(self):
        book = self._book()
        with unittest.mock.patch.object(tools.os, 'rename',
                                        side_effect=OSError('refused')), \
                self.assertRaises(OSError):
            tools.move_to_made_trash(book)
        self.assertTrue(os.path.exists(book))
        self.assertEqual([], os.listdir(os.path.join(self.trash, 'info')))


class TestRemoveTree(unittest.TestCase):

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, True)

    def test_a_read_only_file_is_removed_with_its_folder(self):
        """The UnRAR library extracts a file of a RAR made on Windows
        read-only, where it was; the book's temporary folder stayed."""
        tree = os.path.join(self.folder, 'book')
        os.makedirs(os.path.join(tree, 'inner'))
        for name in ('page.png', os.path.join('inner', 'page.png')):
            path = os.path.join(tree, name)
            with open(path, 'wb') as page:
                page.write(b'page')
            os.chmod(path, 0o444)
        with windows_refusal('unlink'):
            tools.remove_tree(tree)
        self.assertFalse(os.path.exists(tree))

    def test_a_read_only_file_is_removed_on_windows(self):
        """As Explorer removes it, once the reader has asked."""
        path = os.path.join(self.folder, 'book.cbz')
        with open(path, 'wb') as book:
            book.write(b'book')
        os.chmod(path, 0o444)
        with windows_refusal('remove'), \
                unittest.mock.patch('sys.platform', 'win32'):
            tools.remove_file(path)
        self.assertFalse(os.path.exists(path))

    def test_the_refusal_is_raised_when_the_attribute_cannot_change(self):
        """Not the error os.chmod() gave: Windows' "cannot find the
        file" replaced "Permission denied" in the message the window
        shows."""
        path = os.path.join(self.folder, 'book.cbz')
        refusal = PermissionError(13, 'Permission denied', path)
        with unittest.mock.patch('os.remove', side_effect=refusal), \
                unittest.mock.patch('os.chmod', side_effect=FileNotFoundError(
                    2, 'The system cannot find the file specified', path)), \
                unittest.mock.patch('sys.platform', 'win32'):
            with self.assertRaises(PermissionError) as raised:
                tools.remove_file(path)
        self.assertIs(refusal, raised.exception)

    def test_a_file_refused_elsewhere_is_left_as_it_was(self):
        """Off Windows a refusal is the folder's, and the file keeps
        its mode."""
        path = os.path.join(self.folder, 'book.cbz')
        with open(path, 'wb') as book:
            book.write(b'book')
        os.chmod(path, 0o444)
        refusal = PermissionError(13, 'Permission denied', path)
        with unittest.mock.patch('os.remove', side_effect=refusal), \
                unittest.mock.patch('sys.platform', 'linux'):
            with self.assertRaises(PermissionError):
                tools.remove_file(path)
        self.assertEqual(0o444, os.stat(path).st_mode & 0o777)

    def test_a_folder_that_is_not_there_is_nothing_to_remove(self):
        tools.remove_tree(os.path.join(self.folder, 'gone'))

    def test_what_cannot_be_removed_is_left_without_a_word(self):
        tree = os.path.join(self.folder, 'held')
        os.makedirs(tree)
        with open(os.path.join(tree, 'page.png'), 'wb'):
            pass
        with unittest.mock.patch(
                'os.unlink', side_effect=PermissionError(13, 'held')):
            tools.remove_tree(tree)
        self.assertTrue(os.path.isdir(tree))

    def test_the_read_only_pages_of_a_rar_made_on_windows_are_removed(self):
        if not rar.RarArchive.is_available():
            self.skipTest('no UnRAR library')
        archive = rar.RarArchive(os.path.join(
            os.path.dirname(__file__), 'files', 'archives',
            'ReadOnlyFromWindows.rar'))
        tree = os.path.join(self.folder, 'book')
        os.makedirs(tree)
        try:
            names = list(archive.iter_contents())
            for name in names:
                archive.extract(name, tree)
        finally:
            archive.close()
        self.assertEqual(['01.png', '02.png'], sorted(os.listdir(tree)))
        tools.remove_tree(tree)
        self.assertFalse(os.path.exists(tree))

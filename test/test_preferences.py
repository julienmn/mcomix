import ast
import copy
import glob
import json
import os
import shutil
import pickle
import stat
import sys
from collections.abc import Sequence
from unittest import mock

from gi.repository import GdkPixbuf

from . import MComixTest, default_prefs, wait_for

from mcomix import constants
from mcomix import preferences
from mcomix.preferences import prefs
from mcomix.preferences import _FORMAT_VERSION_KEY


def _sources():
    """Every module of MComix, as a path."""
    found = []
    for pattern in ('mcomix/*.py', 'mcomix/archive/*.py',
                    'mcomix/archive/native_pdf/*.py', 'mcomix/library/*.py'):
        found.extend(sorted(glob.glob(os.path.join(constants.BASE_PATH, pattern))))
    return found


def _table_keys(tree):
    """The keys of the two tables in preferences.py that name every
    preference: the TypedDict describing them and the defaults.

    They are what the test asks about, so a name that appears only there
    is a name nothing uses.
    """
    keys = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            for key in node.keys:
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    keys.add(id(key))
    return keys


def _named_in_the_source():
    """Every string the source of MComix holds, bar the two tables."""
    named = {}
    for path in _sources():
        tree = ast.parse(open(path, encoding='utf-8').read())
        skip = _table_keys(tree) if os.path.basename(path) == 'preferences.py' else set()
        for node in ast.walk(tree):
            if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and id(node) not in skip):
                named.setdefault(node.value, []).append(
                    '%s:%d' % (os.path.relpath(path, constants.BASE_PATH), node.lineno))
    return named


class ReadPreferencesFileTest(MComixTest):

    def setUp(self) -> None:
        super().setUp()
        os.makedirs(constants.CONFIG_DIR, exist_ok=True)
        self.path = constants.PREFERENCE_PATH
        self.broken = '%s.broken' % self.path

    def _write(self, text) -> None:
        with open(self.path, 'w') as config_file:
            config_file.write(text)

    def test_reads_stored_values(self) -> None:
        self._write(json.dumps({'lens size': 123}))
        preferences.read_preferences_file()
        self.assertEqual(prefs['lens size'], 123)

    def test_ignores_keys_it_does_not_know(self) -> None:
        self._write(json.dumps({'lens size': 123, 'no such preference': 1}))
        preferences.read_preferences_file()
        self.assertNotIn('no such preference', prefs)

    def test_moves_an_unparsable_file_aside(self) -> None:
        self._write('this is not json')
        preferences.read_preferences_file()
        self.assertFalse(os.path.exists(self.path))
        self.assertTrue(os.path.isfile(self.broken))

    def test_moves_aside_a_file_that_holds_no_preferences(self) -> None:
        """JSON of another shape - a list, a string, a number - stopped
        MComix with AttributeError before it had a window."""
        for text in ('[1]', '"abc"', '42'):
            with self.subTest(text=text):
                self._write(text)
                preferences.read_preferences_file()
                self.assertFalse(os.path.exists(self.path))
                with open(self.broken) as broken:
                    self.assertEqual(text, broken.read())

    def test_a_value_of_the_wrong_type_is_not_taken_in(self) -> None:
        """Typed in by hand, it was taken in as it was, to reach code
        that could do nothing with it."""
        default = prefs['lens size']
        for value in ('big', None, 1.5, True):
            with self.subTest(value=value):
                self._write(json.dumps({'lens size': value,
                                        'lens magnification': 3}))
                preferences.read_preferences_file()
                self.assertEqual(default, prefs['lens size'])
                # The rest of the file is read all the same; a whole
                # number is a float's value, as JSON writes one.
                self.assertEqual(3, prefs['lens magnification'])

    def test_a_zoom_step_of_the_wrong_type_is_not_taken_in(self) -> None:
        default = prefs['zoom step']
        for value in ('2', None, True):
            with self.subTest(value=value):
                self._write(json.dumps({'zoom step': value}))
                preferences.read_preferences_file()
                self.assertEqual(default, prefs['zoom step'])

    def test_a_colour_of_the_wrong_length_is_not_taken_in(self) -> None:
        default = list(prefs['bg colour'])
        self._write(json.dumps({'config format version':
                                preferences.CONFIG_FORMAT_VERSION,
                                'bg colour': [1.0]}))
        preferences.read_preferences_file()
        self.assertEqual(default, prefs['bg colour'])

    def test_every_default_is_of_the_type_it_is_declared_to_be(self) -> None:
        """A default that did not pass would be written out, and the
        next start would refuse it."""
        for key, value in preferences._DEFAULTS.items():
            with self.subTest(key=key):
                self.assertTrue(preferences._fits(value, key))

    def test_replaces_an_older_broken_file(self) -> None:
        with open(self.broken, 'w') as old:
            old.write('older breakage')
        self._write('this is not json either')
        preferences.read_preferences_file()
        with open(self.broken) as broken:
            self.assertEqual(broken.read(), 'this is not json either')

    def test_keeps_a_file_it_only_failed_to_open(self) -> None:
        # A file that cannot be read right now is not a corrupt file.
        self._write(json.dumps({'lens size': 123}))
        os.chmod(self.path, 0)
        try:
            if os.access(self.path, os.R_OK):
                self.skipTest('cannot make the file unreadable (running as root?)')
            preferences.read_preferences_file()
        finally:
            os.chmod(self.path, stat.S_IRUSR | stat.S_IWUSR)
        self.assertTrue(os.path.isfile(self.path))
        self.assertFalse(os.path.exists(self.broken))

    def test_reads_and_removes_the_legacy_pickle(self) -> None:
        with open(constants.PREFERENCE_PICKLE_PATH, 'wb') as legacy:
            pickle.dump(constants.VERSION, legacy, pickle.HIGHEST_PROTOCOL)
            pickle.dump({'lens size': 321}, legacy, pickle.HIGHEST_PROTOCOL)
        preferences.read_preferences_file()
        self.assertEqual(prefs['lens size'], 321)
        self.assertFalse(os.path.exists(constants.PREFERENCE_PICKLE_PATH))


class MigratePreferencesTest(MComixTest):

    """A file written by an older MComix is brought forward on the next
    start, and kept as it was before anything rewrites it."""

    #: The near-black grey MComix has always defaulted to, in the 16-bit
    #: components colours were stored as before format version 1.
    OLD_DEFAULT = [5000, 5000, 5000]

    def setUp(self) -> None:
        super().setUp()
        os.makedirs(constants.CONFIG_DIR, exist_ok=True)
        self.path = constants.PREFERENCE_PATH
        self.backup = '%s.v0' % self.path

    def _write(self, stored) -> None:
        with open(self.path, 'w') as config_file:
            json.dump(stored, config_file)

    def test_colours_become_rgba_components(self) -> None:
        self._write({'bg colour': self.OLD_DEFAULT,
                     'thumb bg colour': [65535, 0, 32768]})
        preferences.read_preferences_file()
        for component in prefs['bg colour']:
            self.assertLessEqual(component, 1.0)
        self.assertAlmostEqual(prefs['bg colour'][0], 5000 / 65535)
        self.assertEqual(len(prefs['bg colour']), 4)
        self.assertAlmostEqual(prefs['thumb bg colour'][0], 1.0)
        self.assertAlmostEqual(prefs['thumb bg colour'][1], 0.0)
        self.assertAlmostEqual(prefs['thumb bg colour'][3], 1.0)

    def test_the_old_file_is_kept(self) -> None:
        self._write({'bg colour': self.OLD_DEFAULT, 'lens size': 222})
        preferences.read_preferences_file()
        self.assertTrue(os.path.isfile(self.backup))
        with open(self.backup) as backup:
            self.assertEqual(json.load(backup)['bg colour'], self.OLD_DEFAULT)

    def test_an_existing_backup_is_not_overwritten(self) -> None:
        self._write({'bg colour': self.OLD_DEFAULT})
        with open(self.backup, 'w') as backup:
            backup.write('the original, from an earlier upgrade')
        preferences.read_preferences_file()
        with open(self.backup) as backup:
            self.assertEqual(backup.read(), 'the original, from an earlier upgrade')

    def test_a_current_file_is_left_alone(self) -> None:
        current = {preferences._FORMAT_VERSION_KEY: preferences.CONFIG_FORMAT_VERSION,
                   'bg colour': [0.5, 0.25, 0.125, 1.0]}
        self._write(current)
        preferences.read_preferences_file()
        self.assertEqual(prefs['bg colour'], [0.5, 0.25, 0.125, 1.0])
        self.assertEqual([], glob.glob(glob.escape(self.path) + '.v*'),
                         'nothing was migrated, so nothing should be backed up')

    def test_the_version_is_stored_so_it_only_migrates_once(self) -> None:
        self._write({'bg colour': self.OLD_DEFAULT})
        preferences.read_preferences_file()
        self.assertEqual(prefs[preferences._FORMAT_VERSION_KEY],
                         preferences.CONFIG_FORMAT_VERSION)
        preferences.write_preferences_file()
        migrated = list(prefs['bg colour'])
        preferences.read_preferences_file()
        self.assertEqual(prefs['bg colour'], migrated,
                         'a second read must not divide the colour again')

    def test_the_misspelt_delete_answer_is_renamed(self) -> None:
        """Up to format version 2 the prompt that deletes the opened
        file stored its answer under "delete-opend-file"; a file holding
        that name would be asked again for good."""
        self._write({'stored dialog choices': {'delete-opend-file': -5}})
        preferences.read_preferences_file()
        self.assertEqual(prefs['stored dialog choices'],
                         {'delete-opened-file': -5})

    def test_the_rename_reaches_a_file_that_is_already_at_version_1(self) -> None:
        """Format version 1 is this branch's own and never was released,
        but files at it exist all the same - anyone running from this
        branch has one - so the rename is a step of its own rather than
        an addition to the step before it."""
        self._write({preferences._FORMAT_VERSION_KEY: 1,
                     'stored dialog choices': {'delete-opend-file': -5}})
        preferences.read_preferences_file()
        self.assertEqual(prefs['stored dialog choices'],
                         {'delete-opened-file': -5})

    def _read_stored(self, key, stored, version, before) -> None:
        """Read a file holding <stored> under <key>, at format <version>
        (None: from before files had one), with <key> set to <before>
        first, so that what an earlier round read is not what is read."""
        saved = {key: stored}
        if version is not None:
            saved[preferences._FORMAT_VERSION_KEY] = version
        self._write(saved)
        prefs[key] = before
        preferences.read_preferences_file()

    def test_recent_files_stored_as_a_number_keep_their_answer(self) -> None:
        """MComix before 2012 stored "never" as 0 and the two ways of
        storing as 1 and 2, and the number stayed in the file for as
        long as nobody changed the setting.  Once numbers were refused
        for a preference that holds True or False, a 0 was dropped, and
        the default - store them - took its place; a file at version 2
        can hold one too."""
        for version in (None, 2):
            for stored, kept in ((0, False), (1, True), (2, True)):
                with self.subTest(version=version, stored=stored):
                    self._read_stored('store recent file info', stored, version, not kept)
                    self.assertIs(kept, prefs['store recent file info'])

    def test_the_old_default_of_one_extraction_thread_gives_way(self) -> None:
        """One thread was the default before format 4, and MComix 3
        wrote it into every file; any other number is an answer."""
        for version in (None, 3):
            for stored, read in ((1, 0), (2, 2), (8, 8)):
                with self.subTest(version=version, stored=stored):
                    self._read_stored('max extract threads', stored, version, 0)
                    self.assertEqual(read, prefs['max extract threads'])

    def test_mcomix_3_s_default_of_three_thumbnail_threads_gives_way(self) -> None:
        """Three thumbnail threads was MComix 3's default, written into
        every file it saved; the automatic setting (0) replaces it there,
        and any other number is an answer."""
        for version in (None, 5):
            for stored, read in ((3, 0), (2, 2), (8, 8)):
                with self.subTest(version=version, stored=stored):
                    self._read_stored('max threads', stored, version, 0)
                    self.assertEqual(read, prefs['max threads'])

    def test_three_thumbnail_threads_chosen_since_is_kept(self) -> None:
        self._write({preferences._FORMAT_VERSION_KEY: 6, 'max threads': 3})
        preferences.read_preferences_file()
        self.assertEqual(3, prefs['max threads'])

    def test_one_extraction_thread_chosen_since_is_kept(self) -> None:
        self._write({preferences._FORMAT_VERSION_KEY: 4,
                     'max extract threads': 1})
        preferences.read_preferences_file()
        self.assertEqual(1, prefs['max extract threads'])

    def _read_for_its_key_moves(self, stored) -> None:
        """Read a preferences file holding <stored> into an empty
        preferences.keybinding_moves, emptied again after the test."""
        self.addCleanup(preferences.keybinding_moves.clear)
        preferences.keybinding_moves.clear()
        self._write(stored)
        preferences.read_preferences_file()

    def test_escape_quits_becomes_a_key_of_quit(self) -> None:
        """"Escape key closes program" said what a key does, which the
        key bindings say now; a file from before format 5 that had it on
        hands Escape to Quit."""
        self.addCleanup(preferences.keybinding_moves.clear)
        for stored, moves in ((True, [('quit', 'Escape', None)]),
                              (False, [])):
            with self.subTest(stored=stored):
                preferences.keybinding_moves.clear()
                self._write({_FORMAT_VERSION_KEY: 4, 'escape quits': stored})
                preferences.read_preferences_file()
                self.assertEqual(moves, [move for move in
                                         preferences.keybinding_moves
                                         if move[0] == 'quit'])
                self.assertNotIn('escape quits', prefs)

    def test_a_file_at_format_5_moves_no_key_but_the_ten_page_turns(
            self) -> None:
        self._read_for_its_key_moves({_FORMAT_VERSION_KEY: 5, 'escape quits': True})
        self.assertEqual(['previous_page_ff_dynamic', 'next_page_ff_dynamic'],
                         [move[0] for move in preferences.keybinding_moves
                          if move[2] != ''])

    def test_a_file_before_format_10_gives_the_zoom_keys_ctrl(
            self) -> None:
        """Only where the keys are free: a holder of '' takes them off
        no action."""
        self._read_for_its_key_moves({_FORMAT_VERSION_KEY: 9})
        self.assertEqual(
            [('zoom_in', '<Control>plus', ''), ('zoom_in', '<Control>equal', ''),
             ('zoom_in', '<Control>KP_Add', ''),
             ('zoom_out', '<Control>minus', ''),
             ('zoom_out', '<Control>KP_Subtract', ''),
             ('refresh_archive', 'F5', '')],
            preferences.keybinding_moves)

    def test_a_file_at_format_10_gives_f5_to_refresh(self) -> None:
        self._read_for_its_key_moves({_FORMAT_VERSION_KEY: 10})
        self.assertEqual([('refresh_archive', 'F5', '')],
                         preferences.keybinding_moves)

    def test_the_ten_page_turns_move_to_the_ones_that_follow_manga_mode(
            self) -> None:
        """SHIFT+ALT and the arrows turned ten pages forward on Right
        whichever way the book reads (upstream bug 57).  A file from
        before format 7 hands them to the actions that follow manga
        mode, from the ones that held them by default."""
        self._read_for_its_key_moves({_FORMAT_VERSION_KEY: 6})
        self.assertEqual(
            [('previous_page_ff_dynamic', '<Shift><Alt>Left',
              'previous_page_ff'),
             ('next_page_ff_dynamic', '<Shift><Alt>Right', 'next_page_ff')],
            [move for move in preferences.keybinding_moves if move[2] != ''])

    def test_a_file_at_format_11_moves_no_key(self) -> None:
        self._read_for_its_key_moves({_FORMAT_VERSION_KEY: 11})
        self.assertEqual([], preferences.keybinding_moves)

    def test_the_two_page_counter_buttons_become_one_choice(self) -> None:
        """"Show the page number in fullscreen" and the check button
        under it became one dropdown, 'page counter'."""
        for stored, read in (({'page counter in fullscreen': True}, 1),
                             ({'page counter in fullscreen': True,
                               'page counter fades': True}, 2),
                             ({'page counter in fullscreen': False,
                               'page counter fades': True}, 0),
                             ({}, 0)):
            with self.subTest(stored=stored):
                self._write({_FORMAT_VERSION_KEY: 7, **stored})
                prefs['page counter'] = 0
                preferences.read_preferences_file()
                self.assertEqual(read, prefs['page counter'])
                self.assertNotIn('page counter in fullscreen', prefs)
                self.assertNotIn('page counter fades', prefs)

    def test_the_halves_become_one_of_the_click_zones(self) -> None:
        for stored, read in ((True, 1), (False, 0)):
            with self.subTest(stored=stored):
                self._write({_FORMAT_VERSION_KEY: 8, 'click halves': stored})
                prefs['click zones'] = 0
                preferences.read_preferences_file()
                self.assertEqual(read, prefs['click zones'])
                self.assertNotIn('click halves', prefs)

    def test_hyperbolic_scaling_becomes_lanczos(self) -> None:
        """"Hyperbolic (slow)" left the choices; whoever picked it scales
        with Lanczos, the slow and sharp choice now.  A file of format 12
        holding a 3 was written by hand and keeps it."""
        for version, stored, read in ((11, 3, constants.SCALING_LANCZOS),
                                      (11, 1, 1),
                                      (12, 3, 3)):
            with self.subTest(version=version, stored=stored):
                self._write({_FORMAT_VERSION_KEY: version,
                             'scaling quality': stored})
                prefs['scaling quality'] = 2
                preferences.read_preferences_file()
                self.assertEqual(read, prefs['scaling quality'])

    def test_the_save_format_check_buttons_become_one_choice(self) -> None:
        """Saving every archive as a ZIP came before keeping the format,
        so it wins where both were on."""
        for kept, zipped, read in (
                (False, False, constants.SAVE_ZIP_ONLY),
                (True, False, constants.SAVE_KEEP_FORMAT),
                (False, True, constants.SAVE_ALL_AS_ZIP),
                (True, True, constants.SAVE_ALL_AS_ZIP)):
            with self.subTest(kept=kept, zipped=zipped):
                self._write({_FORMAT_VERSION_KEY: 12,
                             'keep archive format when saving': kept,
                             'zip when saving': zipped})
                prefs['save archive format'] = constants.SAVE_ZIP_ONLY
                preferences.read_preferences_file()
                self.assertEqual(read, prefs['save archive format'])
                self.assertNotIn('keep archive format when saving', prefs)
                self.assertNotIn('zip when saving', prefs)

    def test_a_version_that_is_not_a_number_is_taken_as_the_oldest(self) -> None:
        """The version comes out of the file like everything else in it,
        so it can be anything a hand edit or a half-written file left
        there.  Comparing that against the current version raised
        TypeError, which nothing on the way up caught: MComix would not
        start."""
        self._write({_FORMAT_VERSION_KEY: '1',
                     'bg colour': [65535, 0, 0]})
        preferences.read_preferences_file()
        # Taken for the oldest format, so the colour is converted: the
        # old near-black grey would not tell it from the default.
        self.assertEqual([1.0, 0.0, 0.0, 1.0], prefs['bg colour'])

    def test_each_step_is_for_the_files_before_its_format(self) -> None:
        """A file one format older than a step is rewritten by it, and a
        file at the step's own format, which already holds what the
        step makes, is not rewritten by it again."""
        self.addCleanup(preferences.keybinding_moves.clear)
        for step, stored, migrated in (
                (1, {'bg colour': [1, 0, 0, 1]},
                 {'bg colour': [1 / 65535, 0.0, 0.0, 1.0]}),
                (2, {'stored dialog choices': {'delete-opend-file': 1}},
                 {'stored dialog choices': {'delete-opened-file': 1}}),
                # 2, not 0 or 1, which compare equal to False and True.
                (3, {'store recent file info': 2},
                 {'store recent file info': True}),
                (8, {'page counter in fullscreen': True}, {'page counter': 1}),
                (9, {'click halves': True}, {'click zones': 1})):
            for version, wanted in ((step - 1, migrated), (step, stored)):
                with self.subTest(step=step, version=version):
                    saved = copy.deepcopy(stored)
                    saved[_FORMAT_VERSION_KEY] = version
                    preferences._migrate_preferences(saved)
                    del saved[_FORMAT_VERSION_KEY]
                    self.assertEqual(wanted, saved)
        turn = ('next_page_ff_dynamic', '<Shift><Alt>Right', 'next_page_ff')
        for version, moved in ((6, True), (7, False)):
            with self.subTest(step=7, version=version):
                preferences.keybinding_moves.clear()
                preferences._migrate_preferences({_FORMAT_VERSION_KEY: version})
                self.assertEqual(moved, turn in preferences.keybinding_moves)

    def test_a_file_without_escape_quits_gives_quit_no_key(self) -> None:
        self.addCleanup(preferences.keybinding_moves.clear)
        preferences.keybinding_moves.clear()
        preferences._migrate_preferences({_FORMAT_VERSION_KEY: 4})
        self.assertNotIn('quit',
                         [move[0] for move in preferences.keybinding_moves])

    def test_a_colour_is_told_from_rgba_components_by_its_numbers(
            self) -> None:
        """Up to four floats between 0 and 1 are RGBA already, with an
        alpha of 1 where there are three; anything else is 16-bit."""
        rgba = preferences._rgba_from_16bit_colour
        self.assertEqual([0.1, 0.2, 0.3, 0.4], rgba([0.1, 0.2, 0.3, 0.4]))
        self.assertEqual([0.5, 0.5, 0.5, 1.0], rgba([0.5, 0.5, 0.5]))
        self.assertEqual([0.5, 0.5, 0.5, 1.0],
                         rgba([0.5, 0.5, 0.5, 1.0, 'x']))
        self.assertEqual([1.0, 0.0, 0.0, 1.0], rgba([65535, 0, 0, 65535]))
        self.assertEqual([1.5 / 65535, 0.0, 0.0, 1.0], rgba([1.5, 0.0, 0.0]))

    def test_a_colour_an_older_mcomix_wrote_back_unchanged_is_kept(self) -> None:
        """MComix 3.2 reads a file this one has migrated, drops the
        format version it does not know, and writes the RGBA components
        back as they were.  Taken for 16-bit ones on the way up again,
        they were divided a second time, and the background turned
        black.  A 16-bit component was always a whole number."""
        self._write({'bg colour': [0.5, 0.25, 0.125, 1.0],
                     'thumb bg colour': [1.0, 0.0, 0.5, 1.0]})
        preferences.read_preferences_file()
        self.assertEqual(prefs['bg colour'], [0.5, 0.25, 0.125, 1.0])
        self.assertEqual(prefs['thumb bg colour'], [1.0, 0.0, 0.5, 1.0])

    def test_a_colour_that_is_not_one_falls_back_to_the_default(self) -> None:
        self._write({'bg colour': 'not a colour'})
        preferences.read_preferences_file()
        self.assertEqual(prefs['bg colour'], preferences.DEFAULT_BG_COLOUR)


class OfTypeTest(MComixTest):

    """A value read from the file is taken only where it is of the type
    the Preferences table declares for it."""

    def test_a_value_is_of_the_type_it_is(self) -> None:
        for value, annotation in (
                (['a'], list[str]), ({'a': 1}, dict[str, int]), (1, float),
                (1.5, float), (None, int | None), (2, int | None), ('a', str),
                ([['a', True]], list[Sequence[str | bool]])):
            with self.subTest(value=value, annotation=annotation):
                self.assertTrue(preferences._of_type(value, annotation))

    def test_a_value_of_another_type_is_not(self) -> None:
        for value, annotation in (
                ('ab', list[str]), ([1], list[str]), ([], dict[str, int]),
                ({'a': 'x'}, dict[str, int]), ({1: 2}, dict[str, int]),
                ('1', float), (True, float), (True, int), (1, str),
                ('x', int | None)):
            with self.subTest(value=value, annotation=annotation):
                self.assertFalse(preferences._of_type(value, annotation))


class WindowsSettingsFolderTest(MComixTest):

    """Before 2023 MComix kept its settings on Windows in the MComix
    folder of the profile; the first start since moves that folder to
    %APPDATA%, unless there is a settings folder there already."""

    def _migrate(self):
        with mock.patch.object(sys, 'platform', 'win32'):
            preferences.migrate_home_config_path()

    def test_the_old_folder_is_moved_to_where_the_settings_are_now(self):
        old = os.path.join(os.path.expanduser('~'), 'MComix')
        os.makedirs(old)
        with open(os.path.join(old, 'preferences.conf'), 'w') as kept:
            kept.write('{}')
        self.assertFalse(os.path.isdir(constants.CONFIG_DIR))
        self._migrate()
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.isfile(
            os.path.join(constants.CONFIG_DIR, 'preferences.conf')))

    def test_settings_already_there_are_not_moved_over(self):
        old = os.path.join(os.path.expanduser('~'), 'MComix')
        os.makedirs(old)
        os.makedirs(constants.CONFIG_DIR)
        self._migrate()
        self.assertTrue(os.path.isdir(old))


class DamagedFilesTest(MComixTest):

    """Preferences files that are there but hold no preferences one can
    use: each leaves the defaults, and nothing stops MComix."""

    def setUp(self) -> None:
        super().setUp()
        os.makedirs(constants.CONFIG_DIR, exist_ok=True)

    def test_a_legacy_pickle_that_does_not_load_is_passed_over(self) -> None:
        with open(constants.PREFERENCE_PICKLE_PATH, 'wb') as legacy:
            legacy.write(b'not a pickle')
        prefs['lens size'] = 321
        preferences.read_preferences_file()
        self.assertEqual(321, prefs['lens size'])

    def test_an_old_colour_that_is_no_colour_becomes_the_default(self) -> None:
        """The 16-bit colours of a file from before format version 1
        are turned into Gdk.RGBA components; what is not a colour at all
        is taken for the default rather than raising on the way up."""
        for stored in (7, 'dark grey', [1, 'two', 3]):
            with self.subTest(stored=stored):
                with open(constants.PREFERENCE_PATH, 'w') as config_file:
                    json.dump({'bg colour': stored}, config_file)
                prefs['bg colour'] = [0.5, 0.5, 0.5, 1.0]
                preferences.read_preferences_file()
                self.assertEqual(list(preferences.DEFAULT_BG_COLOUR),
                                 prefs['bg colour'])

    def test_a_file_of_something_else_is_written_over(self) -> None:
        """What another instance left in the file is kept on writing;
        a file holding JSON that is not preferences has nothing to
        keep, and is written over with this instance's."""
        with open(constants.PREFERENCE_PATH, 'w') as config_file:
            json.dump(['not', 'preferences'], config_file)
        prefs['lens size'] = 222
        preferences.write_preferences_file()
        with open(constants.PREFERENCE_PATH) as config_file:
            stored = json.load(config_file)
        self.assertEqual(222, stored['lens size'])


class WritePreferencesFileTest(MComixTest):

    def setUp(self) -> None:
        super().setUp()
        os.makedirs(constants.CONFIG_DIR, exist_ok=True)

    def test_round_trips_through_the_file(self) -> None:
        prefs['lens size'] = 222
        prefs['zoom step'] = 2
        preferences.write_preferences_file()
        prefs['lens size'] = 1
        prefs['zoom step'] = 1
        preferences.read_preferences_file()
        self.assertEqual(prefs['lens size'], 222)
        self.assertEqual(prefs['zoom step'], 2)

    def test_what_another_instance_changed_meanwhile_is_kept(self) -> None:
        """Every MComix window is a process of its own, each holding all
        of the preferences as they stood when it started.  One that wrote
        all of them back would undo everything another window changed
        while it was running, which reads as settings that do not stick.
        """
        prefs['lens size'] = 111
        prefs['thumbnail size'] = 80
        preferences.write_preferences_file()
        preferences.read_preferences_file()

        # This instance changes one preference; another changes a
        # different one and quits first.
        prefs['lens size'] = 222
        with open(constants.PREFERENCE_PATH, 'r') as config_file:
            elsewhere = json.load(config_file)
        elsewhere['thumbnail size'] = 250
        with open(constants.PREFERENCE_PATH, 'w') as config_file:
            json.dump(elsewhere, config_file)

        preferences.write_preferences_file()
        with open(constants.PREFERENCE_PATH, 'r') as config_file:
            stored = json.load(config_file)
        self.assertEqual(stored['lens size'], 222)
        self.assertEqual(stored['thumbnail size'], 250)

    def _stored(self):
        with open(constants.PREFERENCE_PATH, 'r') as config_file:
            return json.load(config_file)

    def test_a_scaling_quality_of_pillow_s_is_one_an_older_mcomix_reads(self) -> None:
        """Lanczos and Bicubic are 5 and 4, which no gdk-pixbuf
        interpolation type is: an older MComix reading them under
        "scaling quality" raised "5 is not a valid InterpType" on every
        page.  The file holds bilinear there, and the choice beside it."""
        for quality in (constants.SCALING_BICUBIC, constants.SCALING_LANCZOS):
            with self.subTest(quality=quality):
                prefs['scaling quality'] = 1
                preferences.write_preferences_file()
                prefs['scaling quality'] = quality
                preferences.write_preferences_file()
                stored = self._stored()
                self.assertEqual(GdkPixbuf.InterpType.BILINEAR,
                                 GdkPixbuf.InterpType(stored['scaling quality']))
                self.assertEqual(quality, stored['pillow scaling quality'])
                prefs['scaling quality'] = 1
                preferences.read_preferences_file()
                self.assertEqual(quality, prefs['scaling quality'])

    def test_a_scaling_quality_an_older_mcomix_chose_since_wins(self) -> None:
        prefs['scaling quality'] = 1
        preferences.write_preferences_file()
        prefs['scaling quality'] = constants.SCALING_LANCZOS
        preferences.write_preferences_file()
        older = self._stored()
        self.assertIn('pillow scaling quality', older)
        older['scaling quality'] = int(GdkPixbuf.InterpType.TILES)
        with open(constants.PREFERENCE_PATH, 'w') as config_file:
            json.dump(older, config_file)
        preferences.read_preferences_file()
        self.assertEqual(GdkPixbuf.InterpType.TILES, prefs['scaling quality'])
        # And the next write takes the stale choice out of the file.
        prefs['lens size'] = 321
        preferences.write_preferences_file()
        self.assertNotIn('pillow scaling quality', self._stored())

    def test_another_preference_written_keeps_the_pillow_choice(self) -> None:
        prefs['scaling quality'] = 1
        preferences.write_preferences_file()
        prefs['scaling quality'] = constants.SCALING_BICUBIC
        preferences.write_preferences_file()
        preferences.read_preferences_file()
        prefs['lens size'] = 321
        preferences.write_preferences_file()
        stored = self._stored()
        self.assertEqual((2, constants.SCALING_BICUBIC),
                         (stored['scaling quality'],
                          stored['pillow scaling quality']))

    def test_a_second_write_does_not_put_back_what_the_first_wrote(self) -> None:
        """What this instance has changed is measured against the file as
        it was read, and the baseline stayed there after a write.  So
        every later write carried every change this instance had ever
        made, and put each back over whatever another window had set
        since - a lens size changed an hour ago undid one changed a
        minute ago."""
        prefs['lens size'] = 222
        preferences.write_preferences_file()

        # Another window changes the same preference afterwards.
        with open(constants.PREFERENCE_PATH, 'r') as config_file:
            elsewhere = json.load(config_file)
        elsewhere['lens size'] = 333
        with open(constants.PREFERENCE_PATH, 'w') as config_file:
            json.dump(elsewhere, config_file)

        # This one changes something else, and writes again.
        prefs['thumbnail size'] = 120
        preferences.write_preferences_file()
        with open(constants.PREFERENCE_PATH, 'r') as config_file:
            stored = json.load(config_file)
        self.assertEqual(stored['thumbnail size'], 120)
        self.assertEqual(stored['lens size'], 333)

    def test_a_file_that_cannot_be_read_is_written_over(self) -> None:
        """There is nothing to merge with, and this instance's own
        preferences are a better answer than none."""
        with open(constants.PREFERENCE_PATH, 'w') as config_file:
            config_file.write('this is not json')
        prefs['lens size'] = 333
        preferences.write_preferences_file()
        with open(constants.PREFERENCE_PATH, 'r') as config_file:
            self.assertEqual(json.load(config_file)['lens size'], 333)

    def test_an_instance_that_read_nothing_writes_nothing(self) -> None:
        """Nothing in this module makes the file be read before it is
        written, and MComix is not the only thing that imports it: a
        script that builds a window and closes it again writes the
        preferences too.  With no baseline to compare against, every
        default counts as a change, and the whole default dictionary
        goes over a file full of the user's own answers.
        """
        stored = {'lens size': 250, 'stretch': True, 'colour scheme': 'black'}
        with open(constants.PREFERENCE_PATH, 'w') as config_file:
            json.dump(stored, config_file)
        # The state the module is in before read_preferences_file() runs.
        preferences._as_read = {}
        preferences.write_preferences_file()
        with open(constants.PREFERENCE_PATH, 'r') as config_file:
            written = json.load(config_file)
        del written[preferences._FORMAT_VERSION_KEY]
        self.assertEqual(written, stored)

    def test_the_file_says_which_format_it_is_in(self) -> None:
        prefs['lens size'] = 1
        preferences.write_preferences_file()
        with open(constants.PREFERENCE_PATH, 'r') as config_file:
            stored = json.load(config_file)
        self.assertEqual(stored['config format version'],
                         preferences.CONFIG_FORMAT_VERSION)


class ByNameTest(MComixTest):

    """Reading and writing a preference by a name worked out at run time.

    The preferences dialog and the menu's toggles are built over the
    names they are handed, which is the one thing the mapping's type
    cannot check: nothing tells the checker that a name in a variable is
    one of the ninety-seven there are.  These two are where that is
    checked instead.
    """

    def test_a_preference_can_be_read_by_name(self) -> None:
        self.assertEqual(prefs['thumbnail size'],
                         preferences.by_name('thumbnail size'))

    def test_a_preference_can_be_set_by_name(self) -> None:
        preferences.set_by_name('thumbnail size', 111)
        self.assertEqual(111, prefs['thumbnail size'])

    def test_reading_one_that_does_not_exist_is_an_error(self) -> None:
        self.assertRaises(KeyError, preferences.by_name, 'no such preference')

    def test_setting_one_that_does_not_exist_is_an_error(self) -> None:
        # A dict would take the new key and keep it, so a misspelled
        # name in the dialog would read as a setting that does nothing.
        self.assertRaises(KeyError, preferences.set_by_name,
                          'no such preference', 1)
        self.assertNotIn('no such preference', prefs)


class IsolationTest(MComixTest):

    def test_reaching_inside_a_preference_leaves_the_defaults_alone(self) -> None:
        """The preferences are restored from a dictionary captured when
        the suite was imported, and a preference that holds a container
        has to be restored as a copy of it: a test that reaches inside
        one - the dictionary of remembered dialog answers, say - would
        otherwise change what every later test starts from."""
        prefs['stored dialog choices']['some-dialog'] = 1
        self.assertEqual({}, default_prefs['stored dialog choices'])

    def test_a_preference_holding_a_list_is_restored_as_a_copy(self) -> None:
        """This one is a constant as well, so writing through it would
        change what MComix considers a comment file for the rest of the
        run."""
        prefs['comment extensions'].append('leaked')
        self.assertNotIn('leaked', default_prefs['comment extensions'])
        self.assertNotIn('leaked', constants.ACCEPTED_COMMENT_EXTENSIONS)

    def test_configuration_paths_point_into_the_test_directory(self) -> None:
        # A test writing to the developer's own configuration would be a
        # good deal worse than a failing test.
        for name in self.REDIRECTED_PATHS:
            path = getattr(constants, name)
            self.assertTrue(path.startswith(self.tmp_dir),
                            '%s points outside the test directory: %s'
                            % (name, path))


class WriteOnChangeTest(MComixTest):

    """A preference is written when it changes, not only at quit.

    Everything but a clean quit used to lose the lot: a crash, a kill, a
    session ending under the window.
    """

    def setUp(self) -> None:
        super().setUp()
        os.makedirs(constants.CONFIG_DIR, exist_ok=True)
        # Waiting out the coalescing delay would only be waiting for GLib.
        self.delay = preferences._WRITE_DELAY_MS
        preferences._WRITE_DELAY_MS = 10

    def tearDown(self) -> None:
        preferences._WRITE_DELAY_MS = self.delay
        super().tearDown()

    def _written(self) -> dict:
        wait_for(lambda: os.path.isfile(constants.PREFERENCE_PATH))
        with open(constants.PREFERENCE_PATH, 'r') as config_file:
            return json.load(config_file)

    def test_changing_one_writes_it(self) -> None:
        prefs['lens size'] = 234
        self.assertEqual(self._written().get('lens size'), 234)

    def test_changing_one_back_leaves_it_out(self) -> None:
        """What is written is what differs from what was read, and the
        scheduled write asks that when it runs rather than when it was
        scheduled."""
        prefs['lens size'] = 234
        prefs['lens size'] = default_prefs['lens size']
        self.assertNotIn('lens size', self._written())

    def test_writing_the_same_value_again_schedules_nothing(self) -> None:
        prefs['lens size'] = prefs['lens size']
        self.assertFalse(preferences._write_source)

    def test_a_change_inside_a_preference_is_written_when_it_says_so(self) -> None:
        """The mapping cannot see a dictionary of its own being changed;
        whoever changes one says so."""
        prefs['stored dialog choices']['resume-from-last-read-page'] = -8
        self.assertFalse(preferences._write_source)
        preferences.changed()
        self.assertEqual(self._written().get('stored dialog choices'),
                         {'resume-from-last-read-page': -8})

    def test_a_change_is_written_where_the_folder_has_gone(self) -> None:
        """The settings folder made at start-up can be gone by the time
        a change is written: removed from outside, or never made for a
        test that changes a preference.  The write raised, out of a GLib
        timeout, and the change was lost."""
        shutil.rmtree(constants.CONFIG_DIR)
        prefs['lens size'] = 234
        self.assertEqual(self._written().get('lens size'), 234)

    def test_the_scheduled_write_runs_once(self) -> None:
        """GLib removes a timeout whose callback answers False; one that
        answered True would write the file every few milliseconds."""
        with mock.patch.object(preferences, 'write_preferences_file') as write:
            self.assertFalse(preferences._write_now())
        write.assert_called_once_with()

    def test_a_change_inside_a_preference_read_from_the_file_is_written(
            self) -> None:
        """What was read is kept apart from what is changed, inner
        lists and dictionaries too, before and after each write."""
        with open(constants.PREFERENCE_PATH, 'w') as config_file:
            json.dump({'lens size': 250}, config_file)
        preferences.read_preferences_file()
        for answer in (-8, -9):
            with self.subTest(answer=answer):
                prefs['stored dialog choices'][
                    'resume-from-last-read-page'] = answer
                preferences.write_preferences_file()
                with open(constants.PREFERENCE_PATH, 'r') as config_file:
                    self.assertEqual(
                        {'resume-from-last-read-page': answer},
                        json.load(config_file)['stored dialog choices'])

    def test_a_preference_it_does_not_know_does_not_stop_the_rest(
            self) -> None:
        with open(constants.PREFERENCE_PATH, 'w') as config_file:
            json.dump({'no such preference': 1, 'lens size': 250},
                      config_file)
        preferences.read_preferences_file()
        self.assertEqual(250, prefs['lens size'])
        self.assertNotIn('no such preference', prefs)

    def test_a_value_taken_for_this_session_is_written_only_once_changed(
            self) -> None:
        """As "mcomix -m" takes manga mode: what was asked for once is
        not what the file keeps, until it is changed again, inside the
        list it is too."""
        preferences.read_preferences_file()
        prefs['bg colour'] = [0.1, 0.2, 0.3, 1.0]
        preferences.for_this_session('bg colour')
        preferences.cancel_scheduled_write()
        preferences.write_preferences_file()
        with open(constants.PREFERENCE_PATH, 'r') as config_file:
            self.assertNotIn('bg colour', json.load(config_file))
        prefs['bg colour'][0] = 0.9
        preferences.write_preferences_file()
        with open(constants.PREFERENCE_PATH, 'r') as config_file:
            self.assertEqual([0.9, 0.2, 0.3, 1.0],
                             json.load(config_file)['bg colour'])

    def test_reading_the_file_is_not_changing_it(self) -> None:
        with open(constants.PREFERENCE_PATH, 'w') as config_file:
            json.dump({'lens size': 250}, config_file)
        preferences.read_preferences_file()
        self.assertFalse(preferences._write_source)


class EveryPreferenceIsUsedTest(MComixTest):

    """A preference nothing reads is a control that does nothing.

    That has happened here: a pair of radio buttons was given a
    preference each, and the one the first button was given was read by
    nothing at all, so whatever it was set to went out with the wash.
    Both directions are checked - every preference is named somewhere,
    and every name a control is given is a preference.
    """

    #: Where a control is handed the name of the preference it stands
    #: for, and which of its arguments that name is.  Nothing else can
    #: check these: they are strings at run time, where a mistake in
    #: prefs['...'] is an error the type checker reports.
    _CONTROLS = (
        ('_create_pref_check_button', 1),
        ('_create_binary_pref_radio_buttons', 3),
        ('_create_color_button', 0),
        ('_create_pref_spinner', 0),
        ('_update_toggle_preference', 0),
        ('_should_toggle_be_visible', 0),
        ('by_name', 0),
        ('set_by_name', 0),
    )

    def test_every_preference_is_named_somewhere(self):
        named = _named_in_the_source()
        unused = sorted(key for key in preferences._DEFAULTS if key not in named)
        self.assertEqual([], unused,
                         'preferences that nothing outside the tables names')

    def test_a_control_is_never_given_a_name_that_is_not_a_preference(self):
        wanted = dict(self._CONTROLS)
        found = {}
        for path in _sources():
            tree = ast.parse(open(path, encoding='utf-8').read())
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                name = getattr(node.func, 'attr', None) or getattr(node.func, 'id', None)
                if name not in wanted:
                    continue
                index = wanted[name]
                if len(node.args) <= index:
                    continue
                argument = node.args[index]
                if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
                    found.setdefault(argument.value, []).append(
                        '%s:%d' % (os.path.relpath(path, constants.BASE_PATH),
                                   node.lineno))
        self.assertTrue(found, 'no control named a preference; have they been renamed?')
        for key, where in sorted(found.items()):
            self.assertIn(key, preferences._DEFAULTS,
                          '%s is named at %s and is not a preference'
                          % (key, ', '.join(where)))

# vim: expandtab:sw=4:ts=4

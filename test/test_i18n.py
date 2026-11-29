"""Which language the interface is in, and which way it is laid out."""

import glob
import locale
import os
import re
import subprocess
import sys
import unittest.mock

from gi.repository import Gtk

from . import MComixTest

from mcomix import constants, i18n, portability, run
from mcomix.preferences import prefs


MESSAGES_PATH = os.path.join(constants.BASE_PATH, 'mcomix', 'messages')

#: Languages written right to left, by primary subtag. The ones MComix
#: has no catalogue for belong here as well: the list is here to
#: recognise a catalogue that turns up later, not to describe the ones
#: that ship today.
RTL_LANGUAGES = frozenset((
    'ar',    # Arabic
    'arc',   # Aramaic
    'ckb',   # Central Kurdish
    'dv',    # Divehi
    'fa',    # Persian
    'he',    # Hebrew
    'ks',    # Kashmiri
    'nqo',   # N'Ko
    'ps',    # Pashto
    'sd',    # Sindhi
    'syr',   # Syriac
    'ug',    # Uyghur
    'ur',    # Urdu
    'yi',    # Yiddish
))

#: Script subtags written right to left, for the languages that are
#: written in more than one script: pa_Arab reads right to left where
#: pa does not.
RTL_SCRIPTS = frozenset(('Adlm', 'Arab', 'Hebr', 'Nkoo', 'Syrc', 'Thaa'))


class StartUpImportTest(MComixTest):

    def test_chardet_waits_until_a_guess_is_wanted(self):
        """Importing chardet took about a sixth of the time importing
        the main window took; only names and comments that are not
        UTF-8 need it."""
        home = self.tmp_dir
        environment = dict(
            os.environ, HOME=home, APPDATA=home, LOCALAPPDATA=home,
            XDG_CONFIG_HOME=home, XDG_DATA_HOME=home, XDG_CACHE_HOME=home)
        result = subprocess.run(
            [sys.executable, '-c',
             'import sys, mcomix.main; print("chardet" in sys.modules)'],
            capture_output=True, text=True, timeout=30, env=environment,
            cwd=os.path.dirname(os.path.dirname(i18n.__file__)))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual('False', result.stdout.splitlines()[-1])


class LanguageTest(MComixTest):

    """install_gettext() resolves a language from one of three sources."""

    def setUp(self):
        super().setUp()
        self._saved = (i18n._language, i18n._language_preference,
                       i18n._translation, os.environ.get('LANGUAGE'))
        self._saved_locale = portability.get_default_locale

    def tearDown(self):
        portability.get_default_locale = self._saved_locale
        (i18n._language, i18n._language_preference,
         i18n._translation, language) = self._saved
        if language is None:
            os.environ.pop('LANGUAGE', None)
        else:
            os.environ['LANGUAGE'] = language
        super().tearDown()

    def test_forced_language_wins(self):
        i18n.install_gettext('he')
        self.assertEqual('he', i18n.get_language())

    def test_preference_is_used_when_set(self):
        prefs['language'] = 'fa'
        i18n.install_gettext()
        self.assertEqual('fa', i18n.get_language())

    def test_locale_is_used_when_the_preference_is_auto(self):
        # install_gettext() reuses the name while looking for a catalogue,
        # and 'he_IL' has none: the loop runs to its end on 'he', and the
        # language must still be the locale's.
        prefs['language'] = 'auto'
        portability.get_default_locale = lambda: 'he_IL'
        i18n.install_gettext()
        self.assertEqual('he_IL', i18n.get_language())

    def test_the_preference_it_was_asked_for_is_remembered(self):
        """What the preferences dialog compares a new choice against.
        The resolved locale will not do: "auto" never equals one."""
        prefs['language'] = 'auto'
        portability.get_default_locale = lambda: 'he_IL'
        i18n.install_gettext()
        self.assertEqual('auto', i18n.get_language_preference())
        self.assertEqual('he_IL', i18n.get_language())

    def test_a_forced_language_is_what_was_asked_for(self):
        """--language overrides the preference for that run, so it is
        what the interface on screen was built from."""
        prefs['language'] = 'auto'
        i18n.install_gettext('he')
        self.assertEqual('he', i18n.get_language_preference())

    def test_a_locale_the_system_lacks_does_not_stop_startup(self):
        # The environment routinely names a locale that was never
        # generated; setlocale() answers that with locale.Error.
        prefs['language'] = 'auto'
        portability.get_default_locale = lambda: 'fr_FR'
        refused = locale.Error('unsupported locale setting')
        with unittest.mock.patch.object(locale, 'setlocale',
                                        side_effect=refused) as setlocale:
            i18n.install_gettext()
        setlocale.assert_called_once_with(locale.LC_ALL, '')
        # The C locale only decides formatting, so the language survives.
        self.assertEqual('fr_FR', i18n.get_language())

    def test_the_catalogue_of_the_language_is_loaded(self):
        """The interface is translated from the catalogue the language
        names, each context apart, and GTK is told the language."""
        i18n.install_gettext('de')
        self.assertEqual('Keine Kopien gefunden.', i18n._('No copies found.'))
        self.assertEqual('Schl_ießen', i18n.pgettext('File menu', '_Close'))
        self.assertEqual('de', os.environ['LANGUAGE'])

    def test_a_locale_takes_the_catalogue_of_its_language(self):
        prefs['language'] = 'auto'
        portability.get_default_locale = lambda: 'de_AT.UTF-8'
        i18n.install_gettext()
        self.assertEqual('Keine Kopien gefunden.', i18n._('No copies found.'))

    def test_a_language_without_a_catalogue_stays_english(self):
        i18n.install_gettext('de')
        i18n.install_gettext('xx')
        self.assertEqual('No copies found.', i18n._('No copies found.'))

    def test_rtl_languages(self):
        for language in ('he', 'fa', 'he_IL', 'fa_IR', 'he.UTF-8', 'he@quot'):
            i18n._language = language
            self.assertTrue(i18n.is_rtl_language(), language)

    def test_ltr_languages(self):
        for language in ('C', 'en', 'en_US', 'de', 'ja', 'zh_TW', 'hebrew'):
            i18n._language = language
            self.assertFalse(i18n.is_rtl_language(), language)


class LayoutDirectionTest(MComixTest):

    """The interface is laid out the way its language reads."""

    def setUp(self):
        super().setUp()
        self._saved_direction = Gtk.Widget.get_default_direction()
        self._saved_language = i18n._language

    def tearDown(self):
        Gtk.Widget.set_default_direction(self._saved_direction)
        i18n._language = self._saved_language
        super().tearDown()

    def test_a_right_to_left_language_turns_the_interface_around(self):
        Gtk.Widget.set_default_direction(Gtk.TextDirection.LTR)
        i18n._language = 'he'
        run.apply_layout_direction()
        self.assertEqual(Gtk.TextDirection.RTL,
                         Gtk.Widget.get_default_direction())

    def test_a_left_to_right_language_leaves_it_alone(self):
        Gtk.Widget.set_default_direction(Gtk.TextDirection.LTR)
        i18n._language = 'de'
        run.apply_layout_direction()
        self.assertEqual(Gtk.TextDirection.LTR,
                         Gtk.Widget.get_default_direction())


class CatalogueDirectionTest(MComixTest):

    """i18n._RTL_LANGUAGES names the catalogues that read right to left.

    That set is written out by hand, pango_language_get_direction()
    having no introspection binding, so nothing in the program tells it
    about a catalogue added afterwards. A translation into Arabic would
    be laid out left to right without a word about it anywhere, and
    only a reader of that language would ever see it."""

    def _catalogue_languages(self):
        """The languages mcomix/messages holds a catalogue for."""
        return set(
            os.path.basename(os.path.dirname(os.path.dirname(path)))
            for path in glob.glob(os.path.join(
                MESSAGES_PATH, '*', 'LC_MESSAGES', 'mcomix.po')))

    def test_every_right_to_left_catalogue_is_named(self):
        overlooked = set()
        for language in self._catalogue_languages():
            subtags = re.split(r'[-_.@]', language)
            script_reads_rtl = not RTL_SCRIPTS.isdisjoint(subtags[1:])
            if subtags[0] in RTL_LANGUAGES or script_reads_rtl:
                if subtags[0] not in i18n._RTL_LANGUAGES:
                    overlooked.add(language)
        self.assertEqual(set(), overlooked,
                         'catalogues in a language that reads right to '
                         'left which i18n._RTL_LANGUAGES leaves out, so '
                         'the interface stays laid out left to right')

    def test_nothing_is_named_without_a_catalogue(self):
        # A language nobody has translated MComix into is never the
        # interface language, so naming it here would say nothing; a
        # name that has lost its catalogue, or was misspelt, says
        # something false about what the set covers.
        catalogues = set(re.split(r'[-_.@]', language)[0]
                         for language in self._catalogue_languages())
        self.assertEqual(set(), i18n._RTL_LANGUAGES - catalogues,
                         'languages i18n._RTL_LANGUAGES names that '
                         'mcomix/messages has no catalogue for')


class CatalogueCandidatesTest(unittest.TestCase):

    """Which catalogue directories a locale name is looked for under.

    These are what gettext's private _expand_lang() gave, less the
    variants carrying a character set, which no catalogue directory
    has."""

    def test_the_candidates_for_each_kind_of_name(self):
        for name, expected in (
                ('de_DE', ['de_DE', 'de']),
                ('pt_BR', ['pt_BR', 'pt']),
                ('zh_CN.UTF-8', ['zh_CN', 'zh']),
                ('sr@latin', ['sr_RS@latin', 'sr@latin', 'sr_RS', 'sr']),
                ('C', ['C']),
                ('de_DE.UTF-8@euro', ['de_DE', 'de']),
                ('pt', ['pt_PT', 'pt']),
                ('zh', ['zh_CN', 'zh']),
                ('zh_TW.Big5', ['zh_TW', 'zh'])):
            with self.subTest(name=name):
                self.assertEqual(expected, i18n.catalogue_candidates(name))


class ToUnicodeTest(unittest.TestCase):

    """Text that says nothing of its encoding: a comment file in an
    archive, a line an archiver printed."""

    GERMAN = ('Übersetzung und Lettering von der Gruppe. Dieser Band '
              'enthält die Kapitel 1 bis 12. Größe und Qualität der Scans '
              'wurden verbessert. Viel Spaß!')
    FRENCH = ("Ce volume réunit les épisodes parus entre 1998 et 2001. "
              "Traduction française et lettrage : l'équipe. Merci à tous, "
              "à bientôt !")

    def test_text_is_passed_through(self):
        self.assertEqual('Größe', i18n.to_unicode('Größe'))

    def test_utf_8_is_read_as_utf_8(self):
        self.assertEqual(self.GERMAN,
                         i18n.to_unicode(self.GERMAN.encode('utf-8')))

    def test_text_written_by_dos_is_read_in_its_code_page(self):
        """It was read in chardet's guess, Windows-1252, where code page
        437's bytes for "Größe" read "Gr”áe"."""
        for text, encoding in ((self.GERMAN, 'cp437'),
                               (self.FRENCH, 'cp850')):
            with self.subTest(encoding=encoding):
                self.assertEqual(text, i18n.to_unicode(text.encode(encoding)))

    def test_text_written_by_windows_is_still_read_in_its_code_page(self):
        for text in (self.GERMAN, self.FRENCH):
            with self.subTest(text=text[:10]):
                self.assertEqual(text, i18n.to_unicode(text.encode('cp1252')))

    def test_text_to_bytes(self):
        self.assertEqual(b'Gr\xc3\xb6\xc3\x9fe', i18n.to_utf8('Größe'))
        self.assertEqual(b'Gr\xf6\xdfe', i18n.to_utf8(b'Gr\xf6\xdfe'))

    def test_a_name_not_in_utf_8_is_shown_with_replacement_marks(self):
        """A file name the system could not decode keeps its bytes as
        surrogates, which GTK refuses to draw."""
        self.assertEqual('Größe', i18n.to_display_string('Größe'))
        self.assertEqual('Gr\ufffd\ufffde', i18n.to_display_string(
            b'Gr\xf6\xdfe'.decode('utf-8', 'surrogateescape')))


class BestDecodingTest(unittest.TestCase):

    def test_the_largest_share_of_letters_wins(self):
        """A share, not a count: UTF-8 read as Windows-1252 makes twice
        the letters and signs, and so more letters than UTF-8 itself."""
        text = 'Größe, mañana, déjà vu'
        self.assertEqual('utf-8', i18n.best_decoding(
            [text.encode('utf-8')], ['cp1252', 'utf-8']))

    def test_a_tie_goes_to_the_one_named_first(self):
        for candidates in (['cp1252', 'latin-1'], ['latin-1', 'cp1252']):
            with self.subTest(candidates=candidates):
                self.assertEqual(candidates[0], i18n.best_decoding(
                    [b'caf\xe9'], candidates))

    def test_none_that_reads_every_item(self):
        self.assertIsNone(i18n.best_decoding([b'\xff'], ['utf-8', 'ascii']))

# vim: expandtab:sw=4:ts=4

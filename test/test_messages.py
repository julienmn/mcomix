"""The translation template against the strings the source actually marks.

A msgid that never reaches mcomix.pot cannot be translated, in any
language, however complete a catalogue looks; one that lingers after its
string is gone wastes a translator's attention. Both drift in silently,
because nothing about a stale template shows up when the program runs.
"""

import ast
import gettext
import glob
import os
import shutil
import subprocess
import unittest

from . import MComixTest

from mcomix import constants
from mcomix import ui


MESSAGES_PATH = os.path.join(constants.BASE_PATH, 'mcomix', 'messages')
TEMPLATE_PATH = os.path.join(MESSAGES_PATH, 'mcomix.pot')


def read_msgids(path):
    """The set of msgids <path> defines, ignoring obsolete entries and
    the header, whose msgid is empty."""
    msgids, parts, reading = set(), [], False
    with open(path, encoding='utf-8') as catalogue:
        for line in catalogue:
            line = line.rstrip('\n')
            if line.startswith('msgid '):
                reading, parts = True, [line[len('msgid '):]]
            elif reading and line.startswith('"'):
                parts.append(line)
            elif reading:
                msgids.add(''.join(part[1:-1] for part in parts))
                reading = False
    if reading:
        msgids.add(''.join(part[1:-1] for part in parts))
    msgids.discard('')
    return msgids


def read_catalogue(path):
    """What a compiled catalogue translates, without its header."""
    with open(path, 'rb') as catalogue:
        translations = dict(gettext.GNUTranslations(catalogue)._catalog)
    translations.pop('', None)
    return translations


@unittest.skipIf(shutil.which('xgettext') is None, 'xgettext is not installed')
class TemplateTest(MComixTest):

    """mcomix.pot names every string the source marks for translation."""

    def _extract(self):
        """The msgids xgettext finds in the source right now. The file set
        is the one docs/development.md documents.

        The header is kept, though read_msgids() drops it again: it is
        where xgettext states the encoding it wrote, and asked to omit
        it xgettext writes ASCII instead and drops what will not fit -
        a msgid of "Rotate 90° CW" comes back as "Rotate 90 CW".
        """
        extracted = os.path.join(self.tmp_dir, 'extracted.pot')
        sources = []
        for pattern in ('mcomix/*.py', 'mcomix/archive/*.py',
                        'mcomix/library/*.py'):
            sources.extend(sorted(glob.glob(
                os.path.join(constants.BASE_PATH, pattern))))
        self.assertTrue(sources, 'no sources to extract from')
        subprocess.run(
            ['xgettext', '-LPython', '-o', extracted, '--from-code=utf-8',
             '--keyword=pgettext:1c,2']
            + sources,
            check=True, capture_output=True)
        return read_msgids(extracted)

    def test_the_template_holds_every_marked_string(self):
        missing = self._extract() - read_msgids(TEMPLATE_PATH)
        self.assertEqual(set(), missing,
                         'strings the source marks that mcomix.pot lacks; '
                         'regenerate it as docs/development.md says')

    def test_the_template_holds_nothing_the_source_dropped(self):
        stale = read_msgids(TEMPLATE_PATH) - self._extract()
        self.assertEqual(set(), stale,
                         'strings in mcomix.pot the source no longer marks; '
                         'regenerate it as docs/development.md says')

    @unittest.skipIf(shutil.which('msgfmt') is None, 'msgfmt is not installed')
    def test_every_catalogue_is_compiled(self):
        """The .mo beside each .po says what the .po says.

        gettext reads the .mo and nothing reads the .po, so a
        translation that was never compiled is not a translation: it is
        a file saying what the program would have said if anyone had
        run msgfmt. The header is left out of the comparison, being
        stamped with the time it was compiled at."""
        for path in sorted(glob.glob(
                os.path.join(MESSAGES_PATH, '*', 'LC_MESSAGES', 'mcomix.po'))):
            name = os.path.relpath(path, constants.BASE_PATH)
            compiled = path[:-len('.po')] + '.mo'
            self.assertTrue(os.path.isfile(compiled),
                            '%s was never compiled' % name)
            fresh = os.path.join(self.tmp_dir, 'fresh.mo')
            subprocess.run(['msgfmt', path, '-o', fresh],
                           check=True, capture_output=True)
            self.assertEqual(read_catalogue(fresh), read_catalogue(compiled),
                             '%s is out of step with its catalogue; compile '
                             'it as docs/development.md says' % name)

    def test_every_catalogue_covers_the_template(self):
        template = read_msgids(TEMPLATE_PATH)
        for path in sorted(glob.glob(
                os.path.join(MESSAGES_PATH, '*', 'LC_MESSAGES', 'mcomix.po'))):
            missing = template - read_msgids(path)
            self.assertEqual(set(), missing,
                             '%s is behind the template; msgmerge it'
                             % os.path.relpath(path, constants.BASE_PATH))

    def test_an_ellipsis_is_one_character(self):
        """Labels and messages write "…", not three full stops, in the
        source and in every translation."""
        dotted = sorted(msgid for msgid in read_msgids(TEMPLATE_PATH)
                        if '...' in msgid)
        self.assertEqual([], dotted, 'write "…" in the source')
        for path in sorted(glob.glob(
                os.path.join(MESSAGES_PATH, '*', 'LC_MESSAGES', 'mcomix.mo'))):
            with open(path, 'rb') as compiled:
                catalogue = gettext.GNUTranslations(compiled)
            dotted = sorted(text for text in catalogue._catalog.values()
                            if isinstance(text, str) and '...' in text)
            self.assertEqual([], dotted, os.path.relpath(
                path, constants.BASE_PATH))


class MnemonicTest(MComixTest):

    """No two items of one menu answer to the same Alt key.

    Two that do are both out of reach of it: GTK moves the highlight
    from one to the other instead of activating either, so the key that
    should run a command runs nothing.  A translated menu is where this
    goes wrong, because the letters a translation offers are not the
    ones the English label did, and it has gone wrong here twice - once
    for 261 items across ten languages, and again for 30 more that crept
    back in as items were added to the menus afterwards.

    The menus are read from ui.py rather than from a window that has
    been built: a built window's labels are already translated into one
    language, and checking all 24 would mean building 24 windows.  The
    layouts are module constants, and the label each action carries is
    taken out of the _Entry() calls with ast, so the menus this checks
    are the menus the program builds.
    """

    @staticmethod
    def _label_msgids():
        """The msgid of every action's label, by action name."""
        source = os.path.join(constants.BASE_PATH, 'mcomix', 'ui.py')
        msgids = {}
        for node in ast.walk(ast.parse(
                open(source, encoding='utf-8').read())):
            if not (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id == '_Entry'
                    and isinstance(node.args[0], ast.Constant)):
                continue
            if len(node.args) < 3:
                continue
            label = node.args[2]
            if not (isinstance(label, ast.Call)
                    and isinstance(label.func, ast.Name)
                    and all(isinstance(arg, ast.Constant)
                            for arg in label.args)):
                continue
            if label.func.id == '_':
                msgids[node.args[0].value] = label.args[0].value
            elif label.func.id == 'pgettext':
                # A (context, msgid) pair, translated with its context.
                msgids[node.args[0].value] = (label.args[0].value,
                                              label.args[1].value)
        return msgids

    @classmethod
    def _menus(cls, layout, msgids, title):
        """Yield (name, [msgid, ...]) for <layout> and its submenus.

        A section is a run of items with a separator drawn round it, not
        a scope of its own - everything on one level of a menu answers
        to the same key press - so the sections are flattened.
        """
        here = []
        for item in layout:
            if item is None:
                continue
            if isinstance(item, tuple):
                name, contents = item
                here.append(name)
                yield from cls._menus(contents, msgids, name)
            else:
                here.append(item)
        yield title, [msgids[name] for name in here if name in msgids]

    #: The modules that build a menu of their own rather than through
    #: ui.py.  Each builds exactly one, and every translatable string in
    #: it that carries a mnemonic is a label of that menu, so the module
    #: is the scope - which is why a module holding dialog buttons as
    #: well, where Gtk.ButtonsType shows one set and not another, is not
    #: on this list.
    MENU_MODULES = (
        'mcomix/bookmark_menu.py',
        'mcomix/edit_image_area.py',
        'mcomix/edit_comment_area.py',
        'mcomix/library/book_area.py',
        'mcomix/library/collection_area.py',
        'mcomix/openwith_menu.py',
    )

    @classmethod
    def _module_menus(cls):
        """The menus built outside ui.py, by the module that builds one.

        ui.py names its labels in a table this can read; these modules
        write theirs where they use them, so what is collected is every
        string the module marks for translation, and the ones carrying a
        mnemonic are the menu.
        """
        found = {}
        for relative in cls.MENU_MODULES:
            path = os.path.join(constants.BASE_PATH, relative)
            labels = []
            for node in ast.walk(ast.parse(
                    open(path, encoding='utf-8').read())):
                if not (isinstance(node, ast.Call)
                        and isinstance(node.func, ast.Name)
                        and node.func.id == '_' and node.args
                        and isinstance(node.args[0], ast.Constant)
                        and isinstance(node.args[0].value, str)):
                    continue
                label = node.args[0].value
                if cls._mnemonic(label) is not None and label not in labels:
                    labels.append(label)
            found[relative] = labels
        return found

    @classmethod
    def _all_menus(cls):
        """Every menu in the program, as the msgids of its labels."""
        msgids = cls._label_msgids()
        found = {}
        for layout, title in ((ui._MENUBAR, 'menu bar'),
                              (ui._POPUP, 'right-click')):
            for name, in_menu in cls._menus(layout, msgids, title):
                # The menu bar and the right-click menu share submenus.
                found.setdefault(name, [])
                for msgid in in_menu:
                    if msgid not in found[name]:
                        found[name].append(msgid)
        found.update(cls._module_menus())
        return found

    @staticmethod
    def _mnemonic(label):
        """The letter <label> answers to, or None if it names none.

        A CJK catalogue writes the mnemonic as a trailing "(_A)", which
        needs no special case: it is the character after the underscore
        either way.
        """
        underscore = label.find('_')
        if underscore < 0 or underscore == len(label) - 1:
            return None
        return label[underscore + 1].upper()

    def test_the_menus_are_read_from_the_source(self):
        """The reading above finds menus at all, so that a change to how
        ui.py is written cannot quietly turn the test below into one
        that checks nothing."""
        menus = self._all_menus()
        self.assertIn('menu_edit', menus)
        self.assertIn('_Undo', menus['menu_edit'])
        self.assertGreater(len(menus), 8)
        self.assertTrue(all(menus.values()))
        # And the menus the modules build themselves.
        self.assertIn('_Undo', menus['mcomix/edit_image_area.py'])
        self.assertIn('_Open', menus['mcomix/library/book_area.py'])
        self.assertEqual(sorted(self.MENU_MODULES),
                         sorted(self._module_menus()))

    def test_no_translation_drops_the_mnemonic_its_label_carries(self):
        """A label with an Alt key in English has one in every language.

        The underscore is not part of the wording, so a translator who
        writes the sentence without it leaves that button or menu item
        with no key at all - reachable only with the mouse, in that
        language and nowhere else.  It is invisible from the outside:
        nothing about the program looks wrong, the key simply does
        nothing.  41 labels across 13 languages had lost theirs.
        """
        template = [msgid for msgid in read_msgids(TEMPLATE_PATH)
                    if self._mnemonic(msgid) is not None]
        self.assertTrue(template, 'no labels carry a mnemonic')
        for path in sorted(glob.glob(os.path.join(
                MESSAGES_PATH, '*', 'LC_MESSAGES', 'mcomix.mo'))):
            language = os.path.basename(os.path.dirname(os.path.dirname(path)))
            catalogue = gettext.translation(
                'mcomix', MESSAGES_PATH, languages=[language])
            with self.subTest(language=language):
                for msgid in template:
                    label = catalogue.gettext(msgid)
                    if label == msgid:
                        # Untranslated, so it still carries the English
                        # one; test_every_catalogue_covers_the_template
                        # is what watches for those.
                        continue
                    self.assertIsNotNone(
                        self._mnemonic(label),
                        '%r is translated as %r, which has no mnemonic'
                        % (msgid, label))

    def test_no_menu_has_two_items_on_one_key(self):
        menus = self._all_menus()
        languages = sorted(
            os.path.basename(os.path.dirname(os.path.dirname(path)))
            for path in glob.glob(os.path.join(
                MESSAGES_PATH, '*', 'LC_MESSAGES', 'mcomix.mo')))
        self.assertTrue(languages, 'no catalogues to check')
        for language in languages:
            catalogue = gettext.translation(
                'mcomix', MESSAGES_PATH, languages=[language])
            for menu, msgids in menus.items():
                with self.subTest(language=language, menu=menu):
                    taken = {}
                    for msgid in msgids:
                        label = (catalogue.pgettext(*msgid)
                                 if isinstance(msgid, tuple)
                                 else catalogue.gettext(msgid))
                        key = self._mnemonic(label)
                        if key is None:
                            continue
                        self.assertNotIn(
                            key, taken,
                            '%r and %r both answer to Alt+%s'
                            % (taken.get(key), label, key))
                        taken[key] = label


class CloseTest(MComixTest):

    """The File menu's Close closes the book, a dialog's Close the
    dialog.  They shared one msgid, and the Spanish, Swedish and
    Indonesian catalogues, translating the menu's, put "close file" on
    every dialog's Close button."""

    def test_a_dialog_s_close_names_no_file(self):
        for language, word in (('es', 'archivo'), ('sv', 'fil'),
                               ('id', 'berkas')):
            with self.subTest(language=language):
                catalogue = gettext.translation(
                    'mcomix', MESSAGES_PATH, languages=[language])
                self.assertNotIn(
                    word, catalogue.gettext('_Close').replace('_', ''))
                self.assertIn(word, catalogue.pgettext(
                    'File menu', '_Close').replace('_', ''))


class DialogMnemonicTest(MComixTest):

    """No two labels a dialog shows at once answer to the same Alt key.

    MnemonicTest above covers the menus, where one level of one menu is a
    scope.  A dialog is different: its buttons and its field labels are all
    on screen together, so they are one scope, and GTK answers a key two of
    them share by moving the highlight between them instead of activating
    either.

    The scopes below are written out rather than collected from the
    modules, because a module is not a scope.  message_dialog.py holds five
    button labels and Gtk.ButtonsType shows one set of them at a time;
    file_chooser_base_dialog.py has a Cancel/Open pair and a Cancel/Save
    pair, never both; and the preferences dialog has one button whose label
    switches with the tab.  Grouping by module reports all of those as
    clashes and none of them is one.
    """

    #: Every set of labels a reader can see at one time, by what to call it
    #: in a failure.
    SCOPES = {
        'bookmark dialog': ('C_lear bookmarks…', '_Remove', '_Close'),
        'archive editor': ('_Cancel', 'A_pply', 'Save _As', '_Import'),
        'enhance dialog': ('R_eset', '_Revert', '_Save', '_OK', '_Brightness:',
                           '_Contrast:', 'Sat_uration:', 'S_harpness:',
                           '_Automatically adjust contrast',
                           '_Invert image colors'),
        'file chooser, opening': ('_Cancel', '_Open'),
        'file chooser, saving': ('_Cancel', '_Save'),
        'library file chooser': ('_Cancel', '_Add'),
        'library control area': ('_Search:', '_Watch list', '_Open list'),
        'watch list': ('_Scan now', '_Close', '_Add', '_Remove',
                       'Automatically scan for new books when library is'
                       ' _opened'),
        'preferences, shortcuts tab': ('_Close', '_Reset keys'),
        'preferences, other tabs': ('_Close', 'Clear _dialog choices'),
        'message dialog, yes/no': ('_No', '_Yes'),
        'message dialog, ok/cancel': ('_Cancel', '_OK'),
        'join books': ('_Cancel', '_Join'),
        'bookmark menu': ('Add _bookmark', '_Edit bookmarks…',
                          'C_lear bookmarks…'),
        'WebP summary': ('_Save Log…', 'Collect Books with _Errors',
                         '_Close'),
        'duplicates window': ('Tick _Recommended', '_Untick All',
                              '_Select in Library', '_Close'),
    }

    @classmethod
    def _clashing_scopes(cls, translate):
        """The scopes in which <translate> puts two labels on one key."""
        clashing = {}
        for scope, msgids in cls.SCOPES.items():
            taken = {}
            for msgid in msgids:
                label = translate(msgid)
                key = MnemonicTest._mnemonic(label)
                if key is None:
                    continue
                if key in taken:
                    clashing.setdefault(scope, []).append(
                        (key, taken[key], label))
                else:
                    taken[key] = label
        return clashing

    def test_every_label_a_scope_names_is_in_the_template(self):
        """A label renamed in the source would otherwise drop out of its
        scope silently, and the scope would go on being checked with one
        label fewer."""
        template = set(read_msgids(TEMPLATE_PATH))
        missing = sorted({msgid for msgids in self.SCOPES.values()
                          for msgid in msgids} - template)
        self.assertEqual([], missing)

    def test_every_label_a_scope_names_carries_a_mnemonic(self):
        without = sorted({msgid for msgids in self.SCOPES.values()
                          for msgid in msgids
                          if MnemonicTest._mnemonic(msgid) is None})
        self.assertEqual([], without)

    def test_no_dialog_has_two_labels_on_one_key_in_english(self):
        """The English labels are the program's own, so none of this is a
        translator's to decide: Clear bookmarks shared Alt+C with Close,
        Apply shared Alt+A with Save As, and Saturation shared it with
        Automatically adjust contrast."""
        self.assertEqual({}, self._clashing_scopes(lambda msgid: msgid))

    def test_no_dialog_has_two_labels_on_one_key_in_any_translation(self):
        """Seventy-one of these were left when the test was written, in
        twenty-two languages, and they were recorded in a list of known
        clashes rather than fixed: which letter a translated label should
        answer to instead has to be a letter that language's wording
        actually contains, so it is a translator's decision and not a
        script's.  They have all been made, and a new one is a failure
        rather than something to add to a list."""
        found = {}
        for language in sorted(
                os.path.basename(os.path.dirname(os.path.dirname(path)))
                for path in glob.glob(os.path.join(
                    MESSAGES_PATH, '*', 'LC_MESSAGES', 'mcomix.mo'))):
            catalogue = gettext.translation(
                'mcomix', MESSAGES_PATH, languages=[language])
            for scope, clashes in self._clashing_scopes(
                    catalogue.gettext).items():
                found[(language, scope)] = clashes
        self.assertEqual({}, found, 'a dialog has two labels on one key')


class TermTest(unittest.TestCase):

    """A catalogue that names one thing in two ways."""

    #: Spellings each catalogue has given up for the one GTK's own catalogue
    #: for that language uses: 책갈피 for a bookmark in Korean, and סימנייה
    #: and סימניות for one and several in Hebrew.
    REJECTED = {
        'ko': ('북마크',),
        'he': ('סמניות', 'סימניה'),
    }

    def test_a_bookmark_is_named_one_way(self):
        """The Korean catalogue called the Bookmarks menu 북마크 and its
        items 책갈피, and the Hebrew one spelled the word three ways; the
        Shortcuts tab shows the group's name above its keys' titles, so
        the two spellings stood one above the other."""
        for language, spellings in self.REJECTED.items():
            translations = read_catalogue(os.path.join(
                MESSAGES_PATH, language, 'LC_MESSAGES', 'mcomix.mo')).values()
            for spelling in spellings:
                with self.subTest(language=language, spelling=spelling):
                    self.assertEqual([], [text for text in translations
                                          if spelling in text])


# vim: expandtab:sw=4:ts=4

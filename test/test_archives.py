import concurrent.futures
import errno
import hashlib
import io
import locale
import lzma
import os
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
import unittest.mock
import warnings
import zipfile
import zlib

from . import (MComixTest, NORMAL_ZIP, get_testfile_path,
               held_by_another_process, posix_byte_names)

try:
    import chardet
except ImportError:
    chardet = None

from mcomix import archive_tools
from mcomix import constants
from mcomix import process
from mcomix import tools
from mcomix.archive import (
    archive_base,
    archive_recursive,
    lha_external,
    pdf_multi,
    rar,
    rar_external,
    sevenzip_external,
    tar,
    zip,
    zip_external,
)
# Aliased: the plain name is used as a loop and parameter name below.
from mcomix.archive import password as archive_password

#: The real password prompt, which the tests below stand in for and put
#: back afterwards.
_REAL_ASK_FOR_PASSWORD = archive_password.ask_for_password


class UnsupportedFormat(Exception):

    def __init__(self, format):
        super().__init__('unsuported %s format' % format)


class UnsupportedOption(Exception):

    def __init__(self, format, option):
        super().__init__('unsuported option for %s format: %s' % (format, option))


def make_archive(outfile, contents, format='zip', solid=False, password=None, header_encryption=False):
    if os.path.exists(outfile):
        raise Exception('%s already exists' % outfile)
    cleanup = []
    try:
        outpath = os.path.abspath(outfile)
        tmp_dir = tempfile.mkdtemp(dir='test/tmp', prefix='make_archive.')
        cleanup.append(lambda: shutil.rmtree(tmp_dir))
        entry_list = []
        for name, filename in contents:
            entry_list.append(name)
            path = os.path.join(tmp_dir, name)
            if filename is None:
                os.makedirs(path)
                continue
            dir = os.path.dirname(path)
            if not os.path.exists(dir):
                os.makedirs(dir)
            shutil.copy(filename, path)
        if '7z' == format:
            cmd = ['7z', 'a']
            cmd.append('-ms=on' if solid else '-ms=off')
            if password is not None:
                cmd.append('-p' + password)
                if header_encryption:
                    cmd.append('-mhe=on')
            else:
                assert not header_encryption
            # The names go in a list file, as 7z takes a name that
            # starts with "@" for one.  The file is named by -i before
            # "--", with its whole path since 7z runs in tmp_dir: after
            # "--" 7z takes "@<list>" for a file of that name, warns it
            # is missing, and writes an empty archive.
            tmp_file = tempfile.NamedTemporaryFile(dir='test/tmp',
                                                   prefix='make_archive.',
                                                   delete=False)
            cleanup.append(lambda: os.unlink(tmp_file.name))
            for entry in entry_list:
                tmp_file.write((entry + '\n').encode(locale.getpreferredencoding()))
            tmp_file.close()
            cmd.extend(('-i@' + os.path.abspath(tmp_file.name), '--', outpath))
            entry_list = []
        elif 'lha' == format:
            assert password is None
            assert not header_encryption
            if solid:
                raise UnsupportedOption(format, 'solid')
            cmd = ['lha', 'a', outpath, '--']
        elif 'rar' == format:
            cmd = ['rar', 'a', '-r']
            cmd.append('-s' if solid else '-s-')
            if password is not None:
                if header_encryption:
                    cmd.append('-hp' + password)
                else:
                    cmd.append('-p' + password)
            else:
                assert not header_encryption
            cmd.extend(('--', outpath))
        elif format.startswith('tar'):
            assert password is None
            assert not header_encryption
            if not solid:
                raise UnsupportedOption(format, 'not solid')
            if 'tar' == format:
                compression = ''
            elif 'tar.bz2' == format:
                compression = 'j'
            elif 'tar.gz' == format:
                compression = 'z'
            elif 'tar.xz' == format:
                compression = 'J'
            else:
                raise UnsupportedFormat(format)
            cmd = ['tar', '-cv%sf' % compression, outpath, '--']
            # entry_list = [ name.replace('\\', '\\\\') for name in entry_list]
        elif 'zip' == format:
            assert not header_encryption
            if solid:
                raise UnsupportedOption(format, 'solid')
            cmd = ['zip', '-r']
            if password is not None:
                cmd.extend(['-P', password])
            cmd.extend([outpath, '--'])
        else:
            raise UnsupportedFormat(format)
        cmd.extend(entry_list)
        cwd = os.getcwd()
        cleanup.append(lambda: os.chdir(cwd))
        os.chdir(tmp_dir)
        proc = process.popen(cmd, stderr=process.PIPE)
        cleanup.append(proc.stdout.close)
        cleanup.append(proc.stderr.close)
        cleanup.append(proc.wait)
        stdout, stderr = proc.communicate()
    finally:
        for fn in reversed(cleanup):
            fn()
    if not os.path.exists(outfile):
        raise Exception('archive creation failed: %s\nstdout:\n%s\nstderr:\n%s\n' % (
            ' '.join(cmd), stdout, stderr
        ))


def md5(path):
    hash = hashlib.md5()
    hash.update(open(path, 'rb').read())
    return hash.hexdigest()


class MakeArchiveTest(MComixTest):
    """make_archive() builds an archive ArchiveFormatTest reads where
    test/files/archives lacks it, as for a variant added to the table
    below."""

    @unittest.skipIf(sys.platform == 'win32',
                     'setUpClass makes no archive on Windows')
    @unittest.skipUnless(sevenzip_external.SevenZipArchive.is_available(),
                         '7z is not installed')
    def test_a_7z_archive_holds_names_7z_reads_specially(self):
        """The names reach 7z through a list file, so that "@eh.png" is
        not taken for one."""
        names = ['-rg.jpeg', '@eh.png', '2-רדןקמא.png']
        path = os.path.join(self.tmp_dir, 'made.7z')
        make_archive(path, [
            (name, get_testfile_path('images', '03-PNG-RGB.png'))
            for name in names], format='7z')
        archive = sevenzip_external.SevenZipArchive(path)
        self.addCleanup(archive.close)
        self.assertCountEqual(names, archive.list_contents())


class ArchiveFormatTest:

    skip = None
    handler = None
    format = ''
    solid = False
    password = None
    header_encryption = False
    contents = ()
    archive = None

    @classmethod
    def _ask_password(cls, archive, on_password):
        # Stands in for the dialog, which hands the password to a callback
        # rather than returning it; the extracting thread waits either way.
        if not cls.password:
            raise Exception('asked for password on unprotected archive!')
        on_password(cls.password)

    @classmethod
    def tearDownClass(cls):
        archive_password.ask_for_password = _REAL_ASK_FOR_PASSWORD

    @classmethod
    def setUpClass(cls):
        if cls.skip is not None:
            raise unittest.SkipTest(cls.skip)
        cls.archive_path = '%s.%s' % (get_testfile_path('archives', cls.archive), cls.format)
        cls.archive_contents = {
            archive_name: filename
            for name, archive_name, filename in cls.contents
        }
        # Put back by tearDownClass: this is a module level function, so
        # leaving it replaced would follow every later test.
        archive_password.ask_for_password = cls._ask_password
        if os.path.exists(cls.archive_path):
            return
        if 'win32' == sys.platform:
            raise Exception('archive creation unsupported on Windows!')
        make_archive(cls.archive_path,
                     [(name, get_testfile_path(filename))
                      for name, archive_name, filename
                      in cls.contents],
                     format=cls.format,
                     solid=cls.solid,
                     password=cls.password,
                     header_encryption=cls.header_encryption)

    def setUp(self):
        super().setUp()
        self.dest_dir = tempfile.mkdtemp(prefix='extract.')
        self.archive = None

    def tearDown(self):
        if self.archive is not None:
            self.archive.close()
        super().tearDown()

    def test_init_not_unicode(self):
        self.assertRaises(AssertionError, self.handler, b'test')

    def test_archive(self):
        self.archive = self.handler(self.archive_path)
        self.assertEqual(self.archive.archive, self.archive_path)

    def test_list_contents(self):
        self.archive = self.handler(self.archive_path)
        contents = self.archive.list_contents()
        self.assertCountEqual(contents, list(self.archive_contents.keys()))

    def test_iter_contents(self):
        self.archive = self.handler(self.archive_path)
        self.assertCountEqual(list(self.archive.iter_contents()),
                              list(self.archive_contents.keys()))

    def test_is_solid(self):
        self.archive = self.handler(self.archive_path)
        self.archive.list_contents()
        self.assertEqual(self.solid, self.archive.is_solid())

    def test_iter_is_solid(self):
        self.archive = self.handler(self.archive_path)
        list(self.archive.iter_contents())
        self.assertEqual(self.solid, self.archive.is_solid())

    def _assert_unpacked_as_packed(self, name):
        """<name> is in dest_dir, the same as the file it was packed from."""
        path = os.path.join(self.dest_dir, name)
        self.assertTrue(os.path.isfile(path))
        extracted_md5 = md5(path)
        original_md5 = md5(get_testfile_path(self.archive_contents[name]))
        self.assertEqual((name, extracted_md5), (name, original_md5))

    def test_extract(self):
        self.archive = self.handler(self.archive_path)
        contents = self.archive.list_contents()
        self.assertCountEqual(contents, list(self.archive_contents.keys()))
        # Use out-of-order extraction to try to trip implementation.
        for name in reversed(contents):
            self.archive.extract(name, self.dest_dir)
            self._assert_unpacked_as_packed(name)

    def test_iter_extract(self):
        self.archive = self.handler(self.archive_path)
        contents = self.archive.list_contents()
        self.assertCountEqual(contents, list(self.archive_contents.keys()))
        extracted = []
        for name in self.archive.iter_extract(reversed(contents), self.dest_dir):
            extracted.append(name)
            self._assert_unpacked_as_packed(name)
        # Entries must have been extracted in the order they are listed in the archive.
        # (necessary to prevent bad performances on solid archives)
        self.assertEqual(extracted, contents)


class RecursiveArchiveCloseTest(MComixTest):

    def test_closes_an_archive_that_was_never_listed(self) -> None:
        # RecursiveArchive only learns about the main archive once listing
        # starts, so closing before that used to leave its handle open.
        path = NORMAL_ZIP
        recursive = archive_recursive.RecursiveArchive(
            zip.ZipArchive(path), tempfile.mkdtemp())
        main_archive = recursive._main_archive
        recursive.close()
        self.assertIsNone(main_archive.zip.fp)

    def test_closes_every_archive_after_listing(self) -> None:
        path = NORMAL_ZIP
        recursive = archive_recursive.RecursiveArchive(
            zip.ZipArchive(path), tempfile.mkdtemp())
        recursive.list_contents()
        recursive.close()
        self.assertIsNone(recursive._main_archive.zip.fp)


class ExtractionThreadMemoryTest(MComixTest):

    def test_a_pdf_reader_thread_carries_its_worker_process(self):
        from mcomix.archive.native_pdf import parent
        self.assertGreater(parent.FitzArchive.extraction_thread_memory, 0)

    def test_nested_archives_cost_what_the_costliest_part_does(self):
        path = NORMAL_ZIP
        recursive = archive_recursive.RecursiveArchive(
            zip.ZipArchive(path), os.path.join(self.tmp_dir, 'extracted'))
        try:
            recursive.list_contents()
            self.assertEqual(0, recursive.extraction_thread_memory)
            costly = unittest.mock.Mock(support_concurrent_extractions=True,
                                        extraction_thread_memory=7)
            recursive._archive_list.append(costly)
            recursive._check_concurrent_extraction_support()
            self.assertEqual(7, recursive.extraction_thread_memory)
            self.assertTrue(recursive.support_concurrent_extractions)
            # One part that cannot extract alongside itself speaks for
            # the whole nesting.
            recursive._archive_list.append(unittest.mock.Mock(
                support_concurrent_extractions=False,
                extraction_thread_memory=0))
            recursive._check_concurrent_extraction_support()
            self.assertFalse(recursive.support_concurrent_extractions)
        finally:
            recursive.close()


class UnreadableInnerArchiveTest(MComixTest):

    """A book holding a file named as an archive that is none: its own
    pages are still the book, and the listing is taken once."""

    def test_the_outer_pages_are_listed_and_the_inner_file_passed_over(self):
        path = os.path.join(self.tmp_dir, 'book.zip')
        with zipfile.ZipFile(path, 'w') as book:
            book.write(get_testfile_path('images', 'red.png'), 'page.png')
            book.writestr('extra.cbz', b'not an archive at all')
        recursive = archive_recursive.RecursiveArchive(
            zip.ZipArchive(path), os.path.join(self.tmp_dir, 'extracted'))
        try:
            with unittest.mock.patch.object(archive_recursive.log,
                                            'warning') as warning:
                self.assertEqual(['page.png'], recursive.list_contents())
            warning.assert_called_once()
            # Asked again, the listing already taken answers.
            with unittest.mock.patch.object(
                    recursive, '_iter_contents',
                    side_effect=AssertionError('listed twice')):
                self.assertEqual(['page.png'],
                                 list(recursive.iter_contents()))
        finally:
            recursive.close()


class MissingProgramTest(MComixTest):

    """An archive read with a program that is not installed.

    archive_tools offers such a format only where the program is there,
    so this is a program that went between being looked for and being
    asked; the handler then lists nothing and writes nothing, rather
    than running a program called None.
    """

    def test_nothing_is_listed_or_extracted(self):
        path = NORMAL_ZIP
        archive = zip_external.ZipArchive(path)
        with unittest.mock.patch.object(zip_external.ZipArchive,
                                        '_get_executable',
                                        return_value=None), \
                unittest.mock.patch.object(archive_base.process,
                                           'popen') as run:
            self.assertEqual([], archive.list_contents())
            destination = os.path.join(self.tmp_dir, 'out')
            os.makedirs(destination)
            archive.extract('images/01-JPG-Indexed.jpg', destination)
        run.assert_not_called()
        self.assertEqual([], os.listdir(destination))

    def test_a_handler_that_was_switched_off_is_never_available(self):
        self.assertFalse(archive_base.DisabledArchive.is_available())
        self.assertFalse(pdf_multi.DisabledFitzArchive.is_available())


class RarStarNameTest(MComixTest):

    """A member of a RAR named with a '*', which libunrar 7.3.2 reports
    as written and does not write: the outside unrar or 7z reads it
    instead, and with neither installed the page is left out."""

    def setUp(self):
        super().setUp()
        if 'win32' == sys.platform:
            self.skipTest('no file on Windows holds a "*" to pack')
        if not _unrar_skips_star_names(fallback=False):
            self.skipTest('this libunrar writes such a member itself')
        # foo.JPG beside *oo.JPG: either program, given the name, takes
        # it for a wildcard and prints both.
        self.path = os.path.join(self.tmp_dir, 'stars.rar')
        try:
            make_archive(self.path, (
                ('foo.JPG', get_testfile_path('images', '02-JPG-RGB.jpg')),
                ('*oo.JPG', get_testfile_path('images', '04-PNG-Indexed.png')),
            ), format='rar')
        except (UnsupportedFormat, OSError):
            self.skipTest('rar is not installed')

    def _extract(self, unrar, sevenzip):
        """The page *oo.JPG as libunrar's handler extracts it, with only
        the outside programs <unrar> and <sevenzip> said to be there:
        its MD5, or None where it was left out."""
        if unrar and not rar_external.RarArchive.is_available():
            self.skipTest('unrar is not installed')
        if sevenzip and not sevenzip_external.SevenZipArchive.is_available():
            self.skipTest('7z is not installed')
        archive = rar.RarArchive(self.path)
        destination = os.path.join(self.tmp_dir, 'out')
        with unittest.mock.patch.object(rar_external.RarArchive, 'is_available',
                                        return_value=unrar), \
                unittest.mock.patch.object(sevenzip_external.SevenZipArchive,
                                           'is_available', return_value=sevenzip):
            try:
                self.assertIn('*oo.JPG', archive.list_contents())
                archive.extract('*oo.JPG', destination)
            finally:
                archive.close()
        page = os.path.join(destination, '*oo.JPG')
        return md5(page) if os.path.isfile(page) else None

    def test_the_outside_unrar_reads_it(self):
        self.assertEqual(md5(get_testfile_path('images', '04-PNG-Indexed.png')),
                         self._extract(unrar=True, sevenzip=False))

    def test_7z_reads_it(self):
        self.assertEqual(md5(get_testfile_path('images', '04-PNG-Indexed.png')),
                         self._extract(unrar=False, sevenzip=True))

    def test_left_out_without_either(self):
        with self.assertLogs(level='WARNING'):
            self.assertIsNone(self._extract(unrar=False, sevenzip=False))


class WildcardNameTest(MComixTest):

    """A member named with a '*' or '?', which unrar and 7z take for a
    wildcard when given the name: extract() still writes that member
    alone, not every member the name matches run together."""

    # Each name after those it matches: unrar stops at a member named
    # exactly as asked, and prints only what came before it.
    _NAMES = (
        ('foo.JPG', '02-JPG-RGB.jpg'),
        ('a/foo.JPG', '01-JPG-Indexed.jpg'),
        ('f?o.JPG', '04-PNG-Indexed.png'),
        ('*oo.JPG', '03-PNG-RGB.png'),
    )

    def setUp(self):
        super().setUp()
        if 'win32' == sys.platform:
            self.skipTest('no file on Windows holds a "*" or "?" to pack')

    def _check(self, format, handler):
        if not handler.is_available():
            self.skipTest('%s is not installed' % handler.__name__)
        path = os.path.join(self.tmp_dir, 'names.' + format)
        try:
            if 'rar' == format:
                self._pack_in_order(path)
            else:
                make_archive(path, [
                    (name, get_testfile_path('images', picture))
                    for name, picture in self._NAMES], format=format)
        except (UnsupportedFormat, OSError):
            self.skipTest('%s is not installed' % format)
        archive = handler(path)
        destination = os.path.join(self.tmp_dir, 'out')
        try:
            self.assertEqual(sorted(name for name, picture in self._NAMES),
                             sorted(archive.list_contents()))
            for name, picture in self._NAMES:
                with self.subTest(name=name):
                    archive.extract(name, destination)
                    self.assertEqual(
                        md5(get_testfile_path('images', picture)),
                        md5(os.path.join(destination, name)))
        finally:
            archive.close()

    def _pack_in_order(self, path):
        """A RAR of _NAMES in their order, one member added at a time,
        each from a folder holding only it: rar orders the members of
        one run itself, and takes a wildcard among the names to add."""
        for name, picture in self._NAMES:
            folder = tempfile.mkdtemp(dir=self.tmp_dir)
            os.makedirs(os.path.join(folder, os.path.dirname(name)),
                        exist_ok=True)
            shutil.copy(get_testfile_path('images', picture),
                        os.path.join(folder, name))
            subprocess.run(['rar', 'a', '-inul', '--', path, name],
                           cwd=folder, check=True)

    def test_unrar(self):
        self._check('rar', rar_external.RarArchive)

    def test_7z_on_a_rar(self):
        self._check('rar', sevenzip_external.SevenZipArchive)

    def test_7z(self):
        self._check('7z', sevenzip_external.SevenZipArchive)


class _Listed(Exception):
    """Raised by a listing a test stands in for, to show it was asked."""


class _Started(Exception):
    """Raised by a program a test stands in for, to show it was run."""


class ExtractBeforeListingTest(MComixTest):

    """An archive read with a program, asked for a page before its
    listing.  The listing is what maps a name handed out back to the
    one the archive holds, so the archive is listed first; once it has
    been, it is not listed again.  The inherited iter_extract() reads a
    listing as it goes, so only the handlers with their own are asked
    for it."""

    HANDLERS = ((zip_external.ZipArchive, 'extract'),
                (lha_external.LhaArchive, 'extract'),
                (rar_external.RarArchive, 'extract'),
                (rar_external.RarArchive, 'iter_extract'),
                (sevenzip_external.SevenZipArchive, 'extract'),
                (sevenzip_external.SevenZipArchive, 'iter_extract'))

    def _extract(self, archive, extract):
        """Ask <archive> for one page by its method named <extract>."""
        destination = os.path.join(self.tmp_dir, 'out')
        if extract == 'iter_extract':
            list(archive.iter_extract(['a.jpg'], destination))
        else:
            archive.extract('a.jpg', destination)

    def test_an_extract_before_any_listing_lists_first(self):
        for handler, extract in self.HANDLERS:
            with self.subTest(handler=handler.__name__, extract=extract), \
                    unittest.mock.patch.object(
                        handler, '_get_executable', return_value='tool'), \
                    unittest.mock.patch.object(
                        handler, 'list_contents', side_effect=_Listed):
                archive = handler(NORMAL_ZIP)
                with self.assertRaises(_Listed):
                    self._extract(archive, extract)
                # Listed: what runs next is the program, stood in for by
                # one that cannot be started.
                archive.filenames_initialized = True
                with unittest.mock.patch.object(
                        process, 'popen', side_effect=_Started), \
                        unittest.mock.patch.object(
                            sevenzip_external.subprocess, 'run',
                            side_effect=_Started), \
                        self.assertRaises(_Started):
                    self._extract(archive, extract)


class TarCompressionTest(MComixTest):

    #: What every SolidFlat archive holds, whatever it is compressed with.
    CONTENTS = ['arg.jpeg', 'bar.jpg', 'foo.JPG', 'meh.png']

    def test_lists_a_tarball_of_each_compression(self):

        # The handler names the decompressor the magic asks for rather than
        # letting tarfile try each in turn, so each of these is read by a
        # different branch of that choice.
        for extension in ('tar', 'tar.gz', 'tar.bz2', 'tar.xz'):
            path = get_testfile_path('archives', 'SolidFlat.%s' % extension)
            archive = tar.TarArchive(path)
            try:
                self.assertEqual(sorted(archive.list_contents()),
                                 self.CONTENTS, extension)
            finally:
                archive.close()

    def test_a_listing_begun_again_lets_go_of_the_first_tarball(self):
        """A listing left partway, then another begun on the same
        handler, opened the tarball a second time and left the first
        open for good: close() only knows the latest.  The extractor
        closes a handler whose listing it stopped, so nothing does this
        today; the handler no longer depends on that."""
        path = get_testfile_path('archives', 'SolidFlat.tar')
        archive = tar.TarArchive(path)
        try:
            first = archive.iter_contents()
            next(first)
            abandoned = archive.tar
            self.assertEqual(sorted(archive.list_contents()), self.CONTENTS)
            self.assertIsNot(abandoned, archive.tar)
            self.assertTrue(abandoned.closed, 'the first tarball stayed open')
        finally:
            archive.close()


class ZipConcurrentExtractionTest(MComixTest):

    """Several extraction threads reading one ZipFile at once.

    zipfile serialises the reads of its members on a lock of its own and
    keeps a position per member, so each thread gets its own bytes; the
    extractor is let use several threads on a zip for that reason.
    """

    def test_threads_reading_one_zip_each_get_their_own_member(self):
        contents = {'%02d.bin' % n: os.urandom(64 * 1024) * 3
                    for n in range(48)}
        path = os.path.join(self.tmp_dir, 'book.zip')
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as book:
            for name, data in contents.items():
                book.writestr(name, data)
        archive = zip.ZipArchive(path)
        self.assertTrue(archive.support_concurrent_extractions)
        destination = os.path.join(self.tmp_dir, 'out')
        try:
            names = archive.list_contents()
            with concurrent.futures.ThreadPoolExecutor(8) as threads:
                list(threads.map(
                    lambda name: archive.extract(name, destination), names))
        finally:
            archive.close()
        for name, data in contents.items():
            with open(os.path.join(destination, name), 'rb') as extracted:
                self.assertEqual(data, extracted.read(), name)


class ZipSameNameTest(MComixTest):
    """A zip can hold two members of one name, and both are pages."""

    def _book(self, *members):
        path = os.path.join(self.tmp_dir, 'book.zip')
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', UserWarning)  # "Duplicate name"
            with zipfile.ZipFile(path, 'w') as book:
                for name, content, date in members:
                    book.writestr(zipfile.ZipInfo(name, date), content)
        handler = zip.ZipArchive(path)
        self.addCleanup(handler.close)
        return handler

    def test_each_page_shows_its_own_picture(self):
        handler = self._book(('a/p.jpg', b'first', (2001, 1, 1, 0, 0, 0)),
                             ('a/p.jpg', b'second', (2002, 2, 2, 0, 0, 0)),
                             ('a/q.jpg', b'other', (2003, 3, 3, 0, 0, 0)))
        names = list(handler.iter_contents())
        first, second = os.path.join('a', 'p.jpg'), os.path.join('a', 'p~2.jpg')
        self.assertEqual([first, second, os.path.join('a', 'q.jpg')], names)
        self.assertEqual(b'first', self.extracted(handler, first))
        self.assertEqual(b'second', self.extracted(handler, second))
        self.assertEqual(time.mktime((2001, 1, 1, 0, 0, 0, 0, 0, -1)),
                         handler.member_date(first))
        self.assertEqual(time.mktime((2002, 2, 2, 0, 0, 0, 0, 0, -1)),
                         handler.member_date(second))

    def test_they_read_in_the_order_they_are_stored(self):
        handler = self._book(('p.jpg', b'first', (2001, 1, 1, 0, 0, 0)),
                             ('p.jpg', b'second', (2002, 2, 2, 0, 0, 0)))
        names = list(handler.iter_contents())
        tools.alphanumeric_sort(names)
        self.assertEqual(['p.jpg', 'p~2.jpg'], names)

    def test_the_second_name_passes_over_one_that_is_taken(self):
        handler = self._book(('p.jpg', b'first', (2001, 1, 1, 0, 0, 0)),
                             ('p.jpg', b'second', (2002, 2, 2, 0, 0, 0)),
                             ('p~2.jpg', b'third', (2003, 3, 3, 0, 0, 0)))
        names = list(handler.iter_contents())
        self.assertEqual(['p.jpg', 'p~3.jpg', 'p~2.jpg'], names)
        self.assertEqual(b'second', self.extracted(handler, 'p~3.jpg'))
        self.assertEqual(b'third', self.extracted(handler, 'p~2.jpg'))

    def test_a_listing_read_twice_says_the_same(self):
        handler = self._book(('p.jpg', b'first', (2001, 1, 1, 0, 0, 0)),
                             ('p.jpg', b'second', (2002, 2, 2, 0, 0, 0)))
        self.assertEqual(handler.list_contents(), handler.list_contents())

    def test_names_that_differ_only_in_case_are_two_files(self):
        """Windows and macOS take Page1.jpg and page1.jpg for one file:
        unpacked there, the second was written over the first, and both
        pages showed the second."""
        date = (2001, 1, 1, 0, 0, 0)
        with unittest.mock.patch.object(archive_base, '_CASE_BLIND', True):
            handler = self._book(('Page1.jpg', b'upper', date),
                                 ('page1.jpg', b'lower', date))
            names = list(handler.iter_contents())
            self.assertEqual(['Page1.jpg', 'page1~2.jpg'], names)
            self.assertEqual(names, list(handler.iter_contents()))
        self.assertEqual(b'upper', self.extracted(handler, 'Page1.jpg'))
        self.assertEqual(b'lower', self.extracted(handler, 'page1~2.jpg'))

    def test_a_page_named_as_a_windows_device_is_given_another_name(self):
        """CON.jpg or aux.png is a device on Windows, never a file:
        such a page could not be unpacked there."""
        date = (2001, 1, 1, 0, 0, 0)
        with unittest.mock.patch.object(archive_base, '_DEVICES_NAMED', True):
            handler = self._book(('CON.jpg', b'one', date),
                                 ('a/aux.png', b'two', date),
                                 ('console.jpg', b'three', date))
            names = list(handler.iter_contents())
        self.assertEqual(['_CON.jpg', os.path.join('a', '_aux.png'),
                          'console.jpg'], names)
        self.assertEqual(b'one', self.extracted(handler, '_CON.jpg'))


class ZipCompressionMethodTest(MComixTest):

    """Which ZIP files Python's zipfile reads itself.  Only stored and
    deflated members were taken; a ZIP with bzip2, LZMA or Zstandard
    members, which zipfile reads too, went to 7-Zip, and where 7-Zip is
    not installed did not open at all."""

    def _book(self, method):
        path = os.path.join(self.tmp_dir, 'book-%d.zip' % method)
        with zipfile.ZipFile(path, 'w', method) as book:
            book.writestr('01.png', b'one' * 1000)
            book.writestr('02.png', b'two' * 1000)
        return path

    def _read_natively(self, method):
        path = self._book(method)
        self.assertEqual(constants.ZIP, archive_tools.archive_mime_type(path))
        archive = zip.ZipArchive(path)
        destination = os.path.join(self.tmp_dir, 'out-%d' % method)
        try:
            for name in archive.list_contents():
                archive.extract(name, destination)
        finally:
            archive.close()
        with open(os.path.join(destination, '02.png'), 'rb') as page:
            self.assertEqual(b'two' * 1000, page.read())

    def test_bzip2_members_are_read_natively(self):
        self._read_natively(zipfile.ZIP_BZIP2)

    def test_lzma_members_are_read_natively(self):
        self._read_natively(zipfile.ZIP_LZMA)

    @unittest.skipUnless(getattr(zipfile, 'ZIP_ZSTANDARD', None) is not None
                         and getattr(zipfile, 'zstd', None) is not None,
                         'this Python has no Zstandard (3.14 brought it)')
    def test_zstandard_members_are_read_natively(self):
        self._read_natively(zipfile.ZIP_ZSTANDARD)

    def test_a_method_zipfile_does_not_read_is_left_to_7_zip(self):
        """Deflate64 (method 9), which Windows' own ZIP folders write
        past 2 GB: the method in both headers of a stored member made 9."""
        path = self._book(zipfile.ZIP_STORED)
        with open(path, 'rb') as fp:
            data = bytearray(fp.read())
        for signature, offset in ((b'PK\x03\x04', 8), (b'PK\x01\x02', 10)):
            for match in re.finditer(re.escape(signature), bytes(data)):
                struct.pack_into('<H', data, match.start() + offset, 9)
        with open(path, 'wb') as fp:
            fp.write(data)
        self.assertEqual(constants.ZIP_EXTERNAL,
                         archive_tools.archive_mime_type(path))

    def test_a_python_without_bz2_leaves_bzip2_to_7_zip(self):
        path = self._book(zipfile.ZIP_BZIP2)
        with unittest.mock.patch.object(zipfile, 'bz2', None):
            self.assertEqual(constants.ZIP_EXTERNAL,
                             archive_tools.archive_mime_type(path))


def _zip_listed(path):
    """The names a zip lists, with "/" as the archive writes them: MComix
    lists them with the system's separator, and what is tested here is
    how they are decoded."""
    archive = zip.ZipArchive(path)
    try:
        return [name.replace(os.sep, '/')
                for name in archive.list_contents()]
    finally:
        archive.close()


class ZipLegacyNameTest(MComixTest):

    """Names a zip stores without its UTF-8 flag.

    zipfile reads those as code page 437, which is what the format
    once said, so a zip made by an older Linux or Mac tool - UTF-8
    names, no flag - or by Windows in another language listed its pages
    under names like "\u2229\u00ba\u00ba".
    """

    # How _legacy_zip() compresses its members.
    COMPRESSION = zipfile.ZIP_STORED

    def _legacy_zip(self, names, encoding):
        """A zip holding one tiny file per name in <names>, the names
        written in <encoding> with the UTF-8 flag left off."""
        path = os.path.join(self.tmp_dir, 'legacy.zip')
        placeholders = []
        with zipfile.ZipFile(path, 'w',
                             compression=self.COMPRESSION) as archive:
            for number, name in enumerate(names):
                length = len(name.encode(encoding))
                # One letter repeated, so that no placeholder is found
                # inside another.
                placeholder = chr(ord('A') + number) * length
                placeholders.append(placeholder)
                archive.writestr(placeholder, b'x')
        with open(path, 'rb') as fp:
            data = fp.read()
        # Not zip(): the handler module has that name here.
        for number, name in enumerate(names):
            data = data.replace(placeholders[number].encode('ascii'),
                                name.encode(encoding))
        with open(path, 'wb') as fp:
            fp.write(data)
        return path

    def _listed(self, path):
        """The names listed; SevenZipLegacyNameTest lists with 7z."""
        return _zip_listed(path)

    def test_utf_8_names_without_the_flag_are_read_as_utf_8(self):
        names = ['Übersicht.jpg', 'Café/01.jpg']
        self.assertEqual(names, self._listed(self._legacy_zip(names, 'utf-8')))

    @unittest.skipUnless(chardet, 'chardet is optional')
    def test_names_in_a_windows_code_page_are_read_in_it(self):
        names = ['表紙.jpg', '第01話/001.jpg', '第01話/002.jpg', 'あとがき.png']
        self.assertEqual(names,
                         self._listed(self._legacy_zip(names, 'shift_jis')))

    def test_names_written_by_dos_are_read_in_its_code_page(self):
        """Windows' zip folders write the DOS code page too.  chardet
        7 reads such names as Windows-1252 ("Ma¤ana", "Žrger") and does
        not consider the DOS code pages at all; chardet 6 did the same
        for these."""
        names = ['Mañana/001.jpg', 'Ärger/Seite 01.jpg', 'Größe.jpg']
        self.assertEqual(names, self._listed(self._legacy_zip(names, 'cp437')))

    @unittest.skipUnless(chardet, 'chardet is optional')
    def test_names_in_the_western_windows_code_page_are_read_in_it(self):
        """Not in code page 437 because it decodes them: "Größe" is
        "Gr÷▀e" there."""
        names = ['Größe.jpg', 'Übersicht.jpg', 'Café/01.jpg']
        self.assertEqual(names,
                         self._listed(self._legacy_zip(names, 'cp1252')))

    def test_a_page_listed_under_its_decoded_name_is_extracted(self):
        names = ['Übersicht.jpg']
        archive = zip.ZipArchive(self._legacy_zip(names, 'utf-8'))
        try:
            archive.list_contents()
            archive.extract('Übersicht.jpg', self.tmp_dir)
        finally:
            archive.close()
        with open(os.path.join(self.tmp_dir, 'Übersicht.jpg'), 'rb') as fp:
            self.assertEqual(b'x', fp.read())


class ZipUnicodePathTest(MComixTest):

    """Names a zip stores twice: in a code page, with the UTF-8 flag
    left off, and in UTF-8 in an Info-ZIP "Unicode Path" extra field.

    zipfile reads the second, so the name it hands back is already the
    right one and need not be in code page 437 at all; read back
    through code page 437 like a name without the flag, one with
    "\uff5c" in it stopped the archive from opening ("'charmap' codec
    can't encode characters").
    """

    def _zip(self, entries):
        """A zip holding one tiny file per (name, stored) in <entries>,
        the name written as the bytes <stored> with the UTF-8 flag left
        off, and in UTF-8 in a Unicode Path field unless <name> is None."""
        path = os.path.join(self.tmp_dir, 'unicode-path.zip')
        placeholders = []
        with zipfile.ZipFile(path, 'w') as archive:
            for number, (name, stored) in enumerate(entries):
                placeholder = chr(ord('A') + number) * len(stored)
                placeholders.append(placeholder)
                info = zipfile.ZipInfo(placeholder)
                if name is not None:
                    unicode_name = name.encode('utf-8')
                    info.extra = struct.pack(
                        '<HHBL', 0x7075, 5 + len(unicode_name), 1,
                        zlib.crc32(stored)) + unicode_name
                archive.writestr(info, b'x')
        with open(path, 'rb') as fp:
            data = fp.read()
        for number, (name, stored) in enumerate(entries):
            data = data.replace(placeholders[number].encode('ascii'), stored)
        with open(path, 'wb') as fp:
            fp.write(data)
        return path

    def test_a_name_outside_code_page_437_is_listed(self):
        name = '001 \uff5c \u8868\u7d19.jpg'
        self.assertEqual([name],
                         _zip_listed(self._zip([(name, b'001 _ __.jpg')])))

    def test_a_name_in_its_field_is_not_read_again_in_a_code_page(self):
        """The names without a field are Windows-1252, and the one with
        one is not read in that as well: "Gr\u00f6\u00dfe" is in code
        page 437, which made "Gr\u201d\u00e1e" of it."""
        entries = [('Gr\u00f6\u00dfe.jpg', 'Gr\u00f6\u00dfe.jpg'.encode('cp1252')),
                   (None, '\u00dcbersicht.jpg'.encode('cp1252')),
                   (None, 'Caf\u00e9.jpg'.encode('cp1252'))]
        self.assertEqual('Gr\u00f6\u00dfe.jpg',
                         _zip_listed(self._zip(entries))[0])

    def test_a_name_from_its_field_is_extracted(self):
        name = '001 \uff5c \u8868\u7d19.jpg'
        archive = zip.ZipArchive(self._zip([(name, b'001 _ __.jpg')]))
        try:
            archive.list_contents()
            archive.extract(name, self.tmp_dir)
        finally:
            archive.close()
        with open(os.path.join(self.tmp_dir, name), 'rb') as fp:
            self.assertEqual(b'x', fp.read())


@unittest.skipUnless(sevenzip_external.SevenZipArchive._find_7z_executable(),
                     '7z is not installed')
class SevenZipLegacyNameTest(ZipLegacyNameTest):

    """The same zips, compressed in a way zipfile does not read, which
    sends them to 7z.

    7z was asked for UTF-8 but passes such a name through as the bytes
    it was stored as, and the listing, decoded strictly, raised
    UnicodeDecodeError: a zip of Shift-JIS or Windows-1252 names could
    not be opened at all.
    """

    COMPRESSION = zipfile.ZIP_BZIP2

    def _handler(self, path):
        return sevenzip_external.SevenZipArchive(path)

    def _listed(self, path):
        archive = self._handler(path)
        try:
            return [name.replace(os.sep, '/')
                    for name in archive.list_contents()]
        finally:
            archive.close()

    def test_names_in_a_western_code_page_are_listed(self):
        names = ['Übersicht.jpg', 'Café.jpg']
        listed = self._listed(self._legacy_zip(names, 'cp1252'))
        self.assertEqual(2, len(listed))
        for name in listed:
            name.encode('utf-8')

    def test_a_page_listed_under_its_decoded_name_is_extracted(self):
        archive = self._handler(self._legacy_zip(['Übersicht.jpg'], 'utf-8'))
        try:
            archive.list_contents()
            archive.extract('Übersicht.jpg', self.tmp_dir)
        finally:
            archive.close()
        with open(os.path.join(self.tmp_dir, 'Übersicht.jpg'), 'rb') as fp:
            self.assertEqual(b'x', fp.read())

    def test_windows_7_zip_is_asked_for_the_bytes_of_a_name(self):
        """What 7-Zip for Windows prints, played to the handler on any
        system: a name stored without the UTF-8 flag comes back read in
        the OEM code page, until 7z is asked for ISO 8859-1, which gives
        each byte back as itself."""
        stored = 'Übersicht.jpg'.encode('utf-8')

        def listing(name, flag=''):
            return ('Path = book.zip\nType = zip\n\n----------\n'
                    'Path = %s\nSize = 1\nAttributes = A\n'
                    'Characteristics = %s\n\n' % (name, flag))

        calls = []

        def run(args, **_kwargs):
            calls.append(args)
            if sevenzip_external._BYTES_CODE_PAGE in args:
                out = listing(stored.decode('latin-1'))
            else:
                out = listing(stored.decode('cp437'))
            return subprocess.CompletedProcess(args, 0, stdout=out)

        archive = self._handler('book.zip')
        with unittest.mock.patch.object(sevenzip_external, '_WINDOWS', True), \
                unittest.mock.patch.object(sevenzip_external.subprocess, 'run', run), \
                unittest.mock.patch.object(sevenzip_external.SevenZipArchive,
                                           '_find_7z_executable', return_value='7z'):
            self.assertEqual(['Übersicht.jpg'], archive.list_contents())
            self.assertEqual(2, len(calls))
            self.assertIn(sevenzip_external._BYTES_CODE_PAGE,
                          archive._get_extract_arguments())
            self.assertEqual(stored.decode('latin-1'),
                             archive._original_filename('Übersicht.jpg'))

    def test_a_name_with_the_utf_8_flag_is_left_as_7_zip_read_it(self):
        def run(args, **_kwargs):
            return subprocess.CompletedProcess(args, 0, stdout=(
                'Path = book.zip\nType = zip\n\n----------\n'
                'Path = Übersicht.jpg\nSize = 1\nCharacteristics = UTF8\n\n'))

        archive = self._handler('book.zip')
        with unittest.mock.patch.object(sevenzip_external, '_WINDOWS', True), \
                unittest.mock.patch.object(sevenzip_external.subprocess, 'run', run), \
                unittest.mock.patch.object(sevenzip_external.SevenZipArchive,
                                           '_find_7z_executable', return_value='7z'):
            self.assertEqual(['Übersicht.jpg'], archive.list_contents())
            self.assertNotIn(sevenzip_external._BYTES_CODE_PAGE,
                             archive._get_extract_arguments())

    def test_every_page_comes_out_of_the_stream(self):
        names = ['表紙.jpg', '第01話.jpg', 'あとがき.png', '第02話.jpg']
        archive = self._handler(self._legacy_zip(names, 'shift_jis'))
        try:
            listed = archive.list_contents()
            extracted = list(archive.iter_extract(listed, self.tmp_dir))
        finally:
            archive.close()
        self.assertEqual(sorted(listed), sorted(extracted))
        for name in listed:
            with open(os.path.join(self.tmp_dir, name), 'rb') as fp:
                self.assertEqual(b'x', fp.read())


@unittest.skipUnless(sevenzip_external.SevenZipArchive._find_7z_executable(),
                     '7z is not installed')
class SevenZipTarAtLegacyPathTest(MComixTest):

    @posix_byte_names
    def test_a_tarball_at_a_path_that_is_not_utf_8_is_listed(self):
        """7z prints the archive's own path in the head of its listing,
        and the listing of a tarball tarfile cannot read, decoded
        strictly, raised UnicodeDecodeError at a Latin-1 path."""
        content = io.BytesIO()
        with tarfile.open(fileobj=content, mode='w') as archive:
            info = tarfile.TarInfo('01.png')
            info.size = 1
            archive.addfile(info, io.BytesIO(b'x'))
        path = os.fsdecode(os.path.join(os.fsencode(self.tmp_dir),
                                        'B\xfccher.tar.xz'.encode('latin-1')))
        with open(path, 'wb') as fp:
            fp.write(lzma.compress(content.getvalue(),
                                   format=lzma.FORMAT_XZ))
        archive = sevenzip_external.TarArchive(path)
        try:
            self.assertEqual(['archive.tar'], archive.list_contents())
        finally:
            archive.close()


class TarUpdatedMemberTest(MComixTest):

    """A name stored twice in a tarball, as "tar -r" leaves a page it
    updated: listed twice, both pages showed the later version."""

    def test_the_later_version_is_one_page(self):
        path = os.path.join(self.tmp_dir, 'updated.tar')
        with tarfile.open(path, 'w') as archive:
            for name, content in (('01.png', b'old'), ('02.png', b'two'),
                                  ('01.png', b'new')):
                info = tarfile.TarInfo(name)
                info.size = len(content)
                archive.addfile(info, io.BytesIO(content))
        handler = tar.TarArchive(path)
        try:
            self.assertEqual(['01.png', '02.png'], handler.list_contents())
            handler.extract('01.png', self.tmp_dir)
        finally:
            handler.close()
        with open(os.path.join(self.tmp_dir, '01.png'), 'rb') as page:
            self.assertEqual(b'new', page.read())


class TarCaseBlindTest(MComixTest):

    def test_names_that_differ_only_in_case_are_two_pages(self):
        path = os.path.join(self.tmp_dir, 'case.tar')
        with tarfile.open(path, 'w') as archive:
            for name, content in (('Page1.png', b'upper'),
                                  ('page1.png', b'lower')):
                info = tarfile.TarInfo(name)
                info.size = len(content)
                archive.addfile(info, io.BytesIO(content))
        with unittest.mock.patch.object(archive_base, '_CASE_BLIND', True):
            handler = tar.TarArchive(path)
            self.addCleanup(handler.close)
            names = handler.list_contents()
        self.assertEqual(['Page1.png', 'page1~2.png'], names)
        for name, content in (('Page1.png', b'upper'),
                              ('page1~2.png', b'lower')):
            folder = os.path.join(self.tmp_dir, name)
            handler.extract(name, folder)
            with open(os.path.join(folder, name), 'rb') as page:
                self.assertEqual(content, page.read())


class TarLegacyNameTest(MComixTest):

    """Names a tarball stores in something other than UTF-8.

    tarfile reads them as UTF-8 with the undecodable bytes kept as lone
    surrogates, which GTK refuses outright: a label or a title given
    one raised UnicodeEncodeError, and so did every log line naming the
    page.
    """

    def _tar(self, names, encoding):
        path = os.path.join(self.tmp_dir, 'legacy.tar')
        with tarfile.open(path, 'w', format=tarfile.GNU_FORMAT,
                          encoding=encoding) as archive:
            for name in names:
                info = tarfile.TarInfo(name)
                info.size = 1
                archive.addfile(info, io.BytesIO(b'x'))
        return path

    def _listed(self, path):
        archive = tar.TarArchive(path)
        try:
            return archive.list_contents()
        finally:
            archive.close()

    def test_latin_1_names_are_read_as_latin_1(self):
        names = ['Übersicht.png', 'Zwölf.png']
        self.assertEqual(names, self._listed(self._tar(names, 'latin-1')))

    @unittest.skipUnless(chardet, 'chardet is optional')
    def test_names_in_a_windows_code_page_are_read_in_it(self):
        names = ['表紙.jpg', '第01話/001.jpg', '第01話/002.jpg', 'あとがき.png']
        self.assertEqual(names, self._listed(self._tar(names, 'shift_jis')))

    def test_every_name_listed_can_be_shown(self):
        """Whatever the names were written in, what is listed is text
        GTK takes: UTF-8 without lone surrogates."""
        for encoding, names in (
                ('latin-1', ['Übersicht.png', 'Zwölf.png']),
                ('shift_jis', ['表紙.jpg', 'あとがき.png']),
                ('cp1251', ['Обзор.png', 'Страница.png'])):
            with self.subTest(encoding):
                for name in self._listed(self._tar(names, encoding)):
                    name.encode('utf-8')

    def test_a_page_listed_under_its_decoded_name_is_extracted(self):
        archive = tar.TarArchive(self._tar(['Übersicht.png'], 'latin-1'))
        try:
            archive.list_contents()
            archive.extract('Übersicht.png', self.tmp_dir)
        finally:
            archive.close()
        with open(os.path.join(self.tmp_dir, 'Übersicht.png'), 'rb') as fp:
            self.assertEqual(b'x', fp.read())


class RecursiveArchiveNestingTest(MComixTest):

    def _nested_zip(self, depth):
        """Return a zip holding one image, wrapped in <depth> more zips."""

        path = os.path.join(self.tmp_dir, 'nested-000.zip')
        with zipfile.ZipFile(path, 'w') as archive:
            archive.write(get_testfile_path('images', 'blue.png'), 'blue.png')
        for level in range(1, depth + 1):
            outer = os.path.join(self.tmp_dir, 'nested-%03u.zip' % level)
            with zipfile.ZipFile(outer, 'w') as archive:
                archive.write(path, 'inner.zip')
            path = outer
        return path

    def _list_nested(self, depth):
        destination_dir = os.path.join(self.tmp_dir, 'dest')
        os.mkdir(destination_dir)
        recursive = archive_recursive.RecursiveArchive(
            zip.ZipArchive(self._nested_zip(depth)), destination_dir)
        try:
            return recursive.list_contents(), len(recursive._archive_list)
        finally:
            recursive.close()

    def test_follows_an_archive_within_an_archive(self):

        contents, opened = self._list_nested(1)
        self.assertEqual(contents, [os.path.join('inner.zip', 'blue.png')])
        self.assertEqual(opened, 2)

    def test_an_inner_archive_held_for_a_moment_is_still_followed(self):
        """Windows refuses to move a file something has open, and a
        virus scanner reads an archive the moment it is written: the
        inner archive was then given up on."""
        refusal = held_by_another_process()
        rename = os.rename
        answers = [refusal]

        def held_once(source, destination):
            if answers:
                raise answers.pop()
            rename(source, destination)
        with unittest.mock.patch('os.rename', side_effect=held_once), \
                unittest.mock.patch('time.sleep'):
            contents, opened = self._list_nested(1)
        self.assertEqual([], answers)
        self.assertEqual(contents, [os.path.join('inner.zip', 'blue.png')])
        self.assertEqual(opened, 2)

    def test_an_inner_archive_that_cannot_be_listed_leaves_the_rest(self):
        """A tar inside a zip, cut short by a download, took the whole
        book with it: its listing raised out of the outer one, and the
        reader got "Could not read" for a book whose own pages were
        whole."""
        with open(get_testfile_path('archives', '02-TAR-Normal.tar'),
                  'rb') as whole:
            data = whole.read()
        path = os.path.join(self.tmp_dir, 'outer.zip')
        with zipfile.ZipFile(path, 'w') as archive:
            archive.write(get_testfile_path('images', 'blue.png'), '01.png')
            archive.writestr('inner.tar', data[:len(data) // 2])
        destination_dir = os.path.join(self.tmp_dir, 'dest')
        os.mkdir(destination_dir)
        recursive = archive_recursive.RecursiveArchive(
            zip.ZipArchive(path), destination_dir)
        try:
            contents = recursive.list_contents()
        finally:
            recursive.close()
        self.assertIn('01.png', contents)

    def test_stops_following_at_the_nesting_limit(self):

        # An archive that holds a copy of itself would be followed for as
        # long as there is disk to extract it to.
        depth = archive_recursive.MAX_NESTING_DEPTH + 2
        contents, opened = self._list_nested(depth)
        self.assertEqual(opened, archive_recursive.MAX_NESTING_DEPTH + 1)
        # The archive the listing stopped at is named like any other entry
        # that holds no image, and nothing below it was extracted.
        self.assertEqual(len(contents), 1)
        self.assertTrue(contents[0].endswith('inner.zip'), contents)


class RecursiveArchiveFormatTest(ArchiveFormatTest):

    base_handler = None

    def handler(self, archive):
        main_archive = self.base_handler(archive)
        return archive_recursive.RecursiveArchive(main_archive, self.dest_dir)


for name, handler, is_available, format, not_solid, solid, password, header_encryption in (
    ('7z (external)', sevenzip_external.SevenZipArchive, sevenzip_external.SevenZipArchive.is_available(), '7z', True, True, True, True),
    ('7z (external) lha', sevenzip_external.SevenZipArchive, sevenzip_external.SevenZipArchive.is_available(), 'lha', True, False, False, False),
    ('7z (external) rar', sevenzip_external.SevenZipArchive, sevenzip_external.SevenZipArchive.is_available(), 'rar', True, True, True, True),
    ('7z (external) zip', sevenzip_external.SevenZipArchive, sevenzip_external.SevenZipArchive.is_available(), 'zip', True, False, True, False),
    ('tar', tar.TarArchive, True, 'tar', False, True, False, False),
    ('tar (gzip)', tar.TarArchive, True, 'tar.gz', False, True, False, False),
    ('tar (bzip2)', tar.TarArchive, True, 'tar.bz2', False, True, False, False),
    ('rar (external)', rar_external.RarArchive, rar_external.RarArchive.is_available(), 'rar', True, True, True, True),
    ('rar (dll)', rar.RarArchive, rar.RarArchive.is_available(), 'rar', True, True, True, True),
    ('zip', zip.ZipArchive, True, 'zip', True, False, True, False),
    ('zip (external)', zip_external.ZipArchive, zip_external.ZipArchive.is_available(), 'zip', True, False, True, False),
    ('lha (external)', lha_external.LhaArchive, lha_external.LhaArchive.is_available(), 'lha', True, False, False, False),
):
    base_class_name = 'ArchiveFormat'
    base_class_name += ''.join([part.capitalize() for part in re.sub(r'[^\w]+', ' ', name).split()])
    base_class_name += '%sTest'
    base_class_dict = {
        'name': name,
        'handler': handler,
        'format': format,
    }

    skip = None
    if not is_available:
        skip = 'support for %s format with %s not available' % (format, name)
    base_class_dict['skip'] = skip

    base_class_list = []
    if not_solid:
        base_class_list.append(('', {}))
    if solid:
        base_class_list.append(('Solid', {'solid': True}))

    class_list = []

    if password:
        for variant, params in base_class_list:
            variant = variant + 'Encrypted'
            params = dict(params)
            params['password'] = 'password'
            params['contents'] = (
                ('arg.jpeg', 'arg.jpeg', 'images/01-JPG-Indexed.jpg'),
                ('foo.JPG', 'foo.JPG', 'images/04-PNG-Indexed.png'),
                ('bar.jpg', 'bar.jpg', 'images/02-JPG-RGB.jpg'),
                ('meh.png', 'meh.png', 'images/03-PNG-RGB.png'),
            )
            class_list.append((variant, params))
            if header_encryption:
                variant = variant + 'Header'
                params = dict(params)
                params['header_encryption'] = True
                class_list.append((variant, params))
    else:
        assert not header_encryption

    for sub_variant, is_supported, contents in (
        ('Flat', True, (
            ('arg.jpeg', 'arg.jpeg', 'images/01-JPG-Indexed.jpg'),
            ('foo.JPG', 'foo.JPG', 'images/04-PNG-Indexed.png'),
            ('bar.jpg', 'bar.jpg', 'images/02-JPG-RGB.jpg'),
            ('meh.png', 'meh.png', 'images/03-PNG-RGB.png'),
        )),
        ('Tree', True, (
            ('dir1/arg.jpeg', 'dir1/arg.jpeg', 'images/01-JPG-Indexed.jpg'),
            ('dir1/subdir1/foo.JPG', 'dir1/subdir1/foo.JPG', 'images/04-PNG-Indexed.png'),
            ('dir2/subdir1/bar.jpg', 'dir2/subdir1/bar.jpg', 'images/02-JPG-RGB.jpg'),
            ('meh.png', 'meh.png', 'images/03-PNG-RGB.png'),
        )),
        ('Unicode', True, (
            ('1-قفهسا.jpg', '1-قفهسا.jpg', 'images/01-JPG-Indexed.jpg'),
            ('2-רדןקמא.png', '2-רדןקמא.png', 'images/04-PNG-Indexed.png'),
            ('3-りえsち.jpg', '3-りえsち.jpg', 'images/02-JPG-RGB.jpg'),
            ('4-щжвщджл.png', '4-щжвщджл.png', 'images/03-PNG-RGB.png'),
        )),
        # Check we don't treat an entry name as an option or command line switch.
        ('OptEntry', True, (
            ('-rg.jpeg', '-rg.jpeg', 'images/01-JPG-Indexed.jpg'),
            ('--o.JPG', '--o.JPG', 'images/04-PNG-Indexed.png'),
            ('+ar.jpg', '+ar.jpg', 'images/02-JPG-RGB.jpg'),
            ('@eh.png', '@eh.png', 'images/03-PNG-RGB.png'),
        )),
        # Check an entry name is not used as glob pattern.
        ('GlobEntries', 'win32' != sys.platform, (
            ('[rg.jpeg', '[rg.jpeg', 'images/01-JPG-Indexed.jpg'),
            ('[]rg.jpeg', '[]rg.jpeg', 'images/02-JPG-RGB.jpg'),
            ('*oo.JPG', '*oo.JPG', 'images/04-PNG-Indexed.png'),
            ('?eh.png', '?eh.png', 'images/03-PNG-RGB.png'),
            # ('\\r.jpg'             , '\\r.jpg'             , 'images/blue.png'          ),
            # ('ba\\.jpg'            , 'ba\\.jpg'            , 'images/red.png'           ),
        )),
        # Same, Windows version.
        ('GlobEntries', 'win32' == sys.platform, (
            ('[rg.jpeg', '[rg.jpeg', 'images/01-JPG-Indexed.jpg'),
            ('[]rg.jpeg', '[]rg.jpeg', 'images/02-JPG-RGB.jpg'),
            ('*oo.JPG', '_oo.JPG', 'images/04-PNG-Indexed.png'),
            ('?eh.png', '_eh.png', 'images/03-PNG-RGB.png'),
            # ('\\r.jpg'             , '\\r.jpg'             , 'images/blue.png'          ),
            # ('ba\\.jpg'            , 'ba\\.jpg'            , 'images/red.png'           ),
        )),
        # Check how invalid filesystem characters are handled.
        # ('InvalidFileSystemChars', 'win32' == sys.platform, (
        #     ('a<g.jpeg'            , 'a_g.jpeg'            ,'images/01-JPG-Indexed.jpg'),
        #     ('f*o.JPG'             , 'f_o.JPG'             ,'images/04-PNG-Indexed.png'),
        #     ('b:r.jpg'             , 'b_r.jpg'             ,'images/02-JPG-RGB.jpg'    ),
        #     ('m?h.png'             , 'm_h.png'             ,'images/03-PNG-RGB.png'    ),
        # )),
    ):
        if not is_supported:
            continue
        contents = [
            [s.replace('/', os.sep) for s in names]
            for names in contents
        ]
        for variant, params in base_class_list:
            variant = variant + sub_variant
            params = dict(params)
            params['contents'] = contents
            class_list.append((variant, params))

    for variant, params in class_list:
        class_name = base_class_name % variant
        class_dict = dict(base_class_dict)
        class_dict.update(params)
        class_dict['archive'] = variant
        globals()[class_name] = type(class_name, (ArchiveFormatTest, MComixTest), class_dict)
        class_name = 'Recursive' + class_name
        class_dict = dict(class_dict)
        class_dict['base_handler'] = class_dict['handler']
        del class_dict['handler']
        globals()[class_name] = type(class_name, (RecursiveArchiveFormatTest, MComixTest), class_dict)


# Custom tests for recursive archives support.

class RecursiveArchiveFormatRedAndBluesTest(RecursiveArchiveFormatTest):

    @classmethod
    def setUpClass(cls):
        skip = None
        if not cls.is_available:
            raise unittest.SkipTest('support for archive format not available')
        if not os.path.exists(cls.archive_path):
            skip = 'archive is missing: %s' % cls.archive_path
        if skip is not None:
            raise unittest.SkipTest(skip)
        cls.archive_contents = {
            archive_name.replace('/', os.sep): get_testfile_path(filename)
            for archive_name, filename in cls.contents}


class RecursiveArchiveFormatTarRedAndBluesTest(RecursiveArchiveFormatRedAndBluesTest, MComixTest):

    base_handler = tar.TarArchive
    is_available = True
    archive_path = get_testfile_path('archives', 'red_and_blues.tar')
    contents = (
        ('red_and_blues.7z/blues.rar/blue0.png', 'images/blue.png'),
        ('red_and_blues.7z/blues.rar/blue1.png', 'images/blue.png'),
        ('red_and_blues.7z/blues.rar/blue2.png', 'images/blue.png'),
        ('red_and_blues.7z/red.png', 'images/red.png'),
        ('red_and_blues.rar/blues.7z/blue0.png', 'images/blue.png'),
        ('red_and_blues.rar/blues.7z/blue1.png', 'images/blue.png'),
        ('red_and_blues.rar/blues.7z/blue2.png', 'images/blue.png'),
        ('red_and_blues.rar/red.png', 'images/red.png'),
    )
    solid = True


class RecursiveArchiveFormat7zRedAndBluesTest(RecursiveArchiveFormatRedAndBluesTest, MComixTest):

    base_handler = sevenzip_external.SevenZipArchive
    is_available = rar.RarArchive.is_available()
    archive_path = get_testfile_path('archives', 'red_and_blues.7z')
    contents = (
        ('blues.rar/blue0.png', 'images/blue.png'),
        ('blues.rar/blue1.png', 'images/blue.png'),
        ('blues.rar/blue2.png', 'images/blue.png'),
        ('red.png', 'images/red.png'),
    )
    solid = True


class RecursiveArchiveFormatExternalRarRedAndBluesTest(RecursiveArchiveFormatRedAndBluesTest, MComixTest):

    base_handler = rar_external.RarArchive
    is_available = rar_external.RarArchive.is_available()
    archive_path = get_testfile_path('archives', 'red_and_blues.rar')
    contents = (
        ('blues.7z/blue0.png', 'images/blue.png'),
        ('blues.7z/blue1.png', 'images/blue.png'),
        ('blues.7z/blue2.png', 'images/blue.png'),
        ('red.png', 'images/red.png'),
    )
    solid = True


class RecursiveArchiveFormatExternalRarEmbeddedRedAndBluesRarTest(RecursiveArchiveFormatExternalRarRedAndBluesTest):

    archive_path = get_testfile_path('archives', 'embedded_red_and_blues_rar.rar')
    contents = (
        ('red_and_blues.rar/blues.7z/blue0.png', 'images/blue.png'),
        ('red_and_blues.rar/blues.7z/blue1.png', 'images/blue.png'),
        ('red_and_blues.rar/blues.7z/blue2.png', 'images/blue.png'),
        ('red_and_blues.rar/red.png', 'images/red.png'),
    )


class RecursiveArchiveFormatRarRedAndBluesTest(RecursiveArchiveFormatExternalRarRedAndBluesTest):

    base_handler = rar.RarArchive
    is_available = rar.RarArchive.is_available()


class RecursiveArchiveFormatRarEmbeddedRedAndBluesRarTest(RecursiveArchiveFormatExternalRarEmbeddedRedAndBluesRarTest):

    base_handler = rar.RarArchive
    is_available = rar.RarArchive.is_available()


class RecursiveArchiveFormat7zExternalTarXzTest(RecursiveArchiveFormatTest, MComixTest):

    base_handler = sevenzip_external.TarArchive
    is_available = sevenzip_external.TarArchive.is_available()
    solid = True
    format = 'tar.xz'
    archive = 'SolidFlat'
    contents = (
        ('arg.jpeg', os.path.join('archive.tar', 'arg.jpeg'), 'images/01-JPG-Indexed.jpg'),
        ('foo.JPG', os.path.join('archive.tar', 'foo.JPG'), 'images/04-PNG-Indexed.png'),
        ('bar.jpg', os.path.join('archive.tar', 'bar.jpg'), 'images/02-JPG-RGB.jpg'),
        ('meh.png', os.path.join('archive.tar', 'meh.png'), 'images/03-PNG-RGB.png'),
    )


xfail_list = [
    # No password support when using some external tools.
    ('ZipExternalEncrypted', 'test_extract'),
    ('ZipExternalEncrypted', 'test_iter_extract'),
    # Lhasa, which is what 'lha' is on current distributions, prints a
    # question mark for every byte of a member name it cannot represent,
    # so non-ASCII names cannot be listed, let alone extracted.
    ('LhaExternalUnicode', 'test_extract'),
    ('LhaExternalUnicode', 'test_iter_extract'),
    ('LhaExternalUnicode', 'test_iter_contents'),
    ('LhaExternalUnicode', 'test_list_contents'),
]

def _unrar_skips_star_names(fallback=True) -> bool:
    """Whether libunrar's handler leaves out a member whose name holds a
    '*': with <fallback> false, whether the library itself does.

    Since 7.3.2 the library reports success for such a member and writes
    nothing, the same with a destination name, a destination folder, or
    the data handed to the callback; the handler then has the outside
    unrar or 7z read it, where one is installed.  Windows lists the
    member as '_oo.JPG', since no file there can hold a '*', and the
    build it loads follows RARLAB's releases, so it is asked as well. """
    if not rar.RarArchive.is_available():
        return False
    archive = rar.RarArchive(get_testfile_path('archives', 'GlobEntries.rar'))
    name = archive._replace_invalid_filesystem_chars('*oo.JPG')
    with tempfile.TemporaryDirectory() as dest_dir, \
            unittest.mock.patch.object(
                archive, '_extract_elsewhere',
                wraps=archive._extract_elsewhere if fallback else None):
        try:
            archive.extract(name, dest_dir)
        finally:
            archive.close()
        return not os.path.isfile(os.path.join(dest_dir, name))


if _unrar_skips_star_names():
    xfail_list.extend([
        ('RarDllGlobEntries', 'test_iter_extract'),
        ('RarDllGlobEntries', 'test_extract'),
        ('RarDllSolidGlobEntries', 'test_iter_extract'),
        ('RarDllSolidGlobEntries', 'test_extract'),
    ])

if 'win32' == sys.platform:
    xfail_list.extend([
        # Not supported by 7z executable...
        ('7zExternalLhaUnicode', 'test_iter_contents'),
        ('7zExternalLhaUnicode', 'test_list_contents'),
        ('7zExternalLhaUnicode', 'test_iter_extract'),
        ('7zExternalLhaUnicode', 'test_extract'),
        # Unicode not supported by unrar.
        ('RarExternalUnicode', 'test_iter_contents'),
        ('RarExternalUnicode', 'test_list_contents'),
        ('RarExternalUnicode', 'test_iter_extract'),
        ('RarExternalUnicode', 'test_extract'),
        ('RarExternalSolidUnicode', 'test_iter_contents'),
        ('RarExternalSolidUnicode', 'test_list_contents'),
        ('RarExternalSolidUnicode', 'test_iter_extract'),
        ('RarExternalSolidUnicode', 'test_extract'),
    ])


class ExternalExecutableContractTest(MComixTest):

    """The base class builds a command line out of what these return.

    iter_contents() and extract() spell it as
    [executable] + arguments + [archive], so the arguments have to
    arrive as a list: a bare string would be concatenated character by
    character, and anything else raises TypeError. The base class
    declared all three of the methods that produce them as returning
    None, which said neither.
    """

    HANDLERS = (lha_external.LhaArchive, rar_external.RarArchive,
                sevenzip_external.SevenZipArchive, zip_external.ZipArchive)

    def _handler(self, klass):
        # Nothing here reads the archive; it only has to be a path.
        return klass(NORMAL_ZIP)

    def test_an_executable_is_named_or_reported_missing(self):
        for klass in self.HANDLERS:
            executable = self._handler(klass)._get_executable()
            self.assertTrue(executable is None or isinstance(executable, str),
                            '%s named %r as its executable'
                            % (klass.__name__, executable))

    def test_the_arguments_are_lists_a_command_can_be_built_from(self):
        for klass in self.HANDLERS:
            handler = self._handler(klass)
            # The arguments are built only once the program has been
            # found, and asking for them before raises; this machine
            # need not have unrar or lha for their shape to be checked.
            handler._get_executable = lambda: 'program'
            for name in ('_get_list_arguments', '_get_extract_arguments'):
                arguments = getattr(handler, name)()
                self.assertIsInstance(
                    arguments, list,
                    '%s.%s() returned %r' % (klass.__name__, name, arguments))


def _expect_failure(klass, attr):
    """Mark the <attr> test of <klass> as an expected failure.

    unittest.expectedFailure() flags the function object handed to it and
    returns it unchanged, so marking a method inherited from
    ArchiveFormatTest would mark it for every other archive format class
    as well. Wrap it in a fresh function first. """

    method = getattr(klass, attr)

    def expected_to_fail(self, *args, **kwargs):
        return method(self, *args, **kwargs)

    expected_to_fail.__name__ = attr
    expected_to_fail.__doc__ = method.__doc__
    setattr(klass, attr, unittest.expectedFailure(expected_to_fail))


# Expected failures.
for test, attr in xfail_list:
    for name in (
        'ArchiveFormat%sTest' % test,
        'RecursiveArchiveFormat%sTest' % test,
    ):
        if name in globals():
            _expect_failure(globals()[name], attr)


class DirectoryEntryTest(MComixTest):

    """A directory an archive records is not a member anything extracts.

    Every archive format keeps an entry for each directory its files are
    in, and the four fixtures below were packed from a folder, so each
    holds one for "images" beside the five files under it.  Offering
    that entry in the listing had the extractor try to write it: opening
    a directory for writing raises IsADirectoryError, which was caught
    and logged with a traceback on every archive packed that way, which
    is most of them.  The generated fixtures the tests above build are
    all flat, which is why none of them saw it.
    """

    #: The five members each fixture really holds.
    #: As MComix lists them: with the system's separator.
    MEMBERS = [os.path.join('images', name) for name in (
        '01-JPG-Indexed.jpg', '02-JPG-RGB.jpg', '03-PNG-RGB.png',
        '04-PNG-Indexed.png', 'Comment.txt')]

    #: Which handler to read which fixture with.  The externally driven
    #: handlers read more than the format they are named after, and each
    #: works the listing out differently, so each pairing is its own case.
    CASES = (
        ('zip', zip.ZipArchive, '01-ZIP-Normal.zip'),
        ('tar', tar.TarArchive, '02-TAR-Normal.tar'),
        ('rar (dll)', rar.RarArchive, '03-RAR-Normal.rar'),
        ('rar (external)', rar_external.RarArchive, '03-RAR-Normal.rar'),
        ('7z (external)', sevenzip_external.SevenZipArchive, '04-7Z-Normal.7z'),
        ('7z (external) zip', sevenzip_external.SevenZipArchive,
         '01-ZIP-Normal.zip'),
        ('7z (external) rar', sevenzip_external.SevenZipArchive,
         '03-RAR-Normal.rar'),
    )

    def test_the_directory_the_pages_are_in_is_not_a_member(self):
        for name, handler, fixture in self.CASES:
            with self.subTest(handler=name, archive=fixture):
                if not handler.is_available():
                    self.skipTest('%s is not available' % name)
                archive = handler(get_testfile_path('archives', fixture))
                try:
                    self.assertCountEqual(archive.list_contents(),
                                          self.MEMBERS)
                finally:
                    archive.close()


def _stored_rar(path, members):
    """Write a RAR 4 archive to <path> holding <members>, (name, bytes)
    pairs, stored, under exactly those names: rar itself will not write
    one with "../" in its name.  A third item is the block's flags."""

    def block(body):
        return struct.pack('<H', zlib.crc32(body) & 0xffff) + body

    out = b'Rar!\x1a\x07\x00' + block(
        b'\x73' + struct.pack('<HH', 0, 13) + bytes(6))
    for name, data, *flags in members:
        encoded = name.encode('utf-8')
        out += block(b'\x74' + struct.pack('<HH', flags[0] if flags else 0x8000,
                                           32 + len(encoded))
                     + struct.pack('<IIBIIBBHI', len(data), len(data), 3,
                                   zlib.crc32(data), 0x5a210000, 29, 0x30,
                                   len(encoded), 0o100644)
                     + encoded) + data
    out += block(b'\x7b' + struct.pack('<HH', 0x4000, 7))
    with open(path, 'wb') as archive:
        archive.write(out)


@unittest.skipUnless(rar.RarArchive.is_available(), 'libunrar is not here')
class RarLibraryMemberNameTest(MComixTest):

    def _opened(self, members):
        """A RAR of <members>, as _stored_rar() takes them, opened by
        libunrar; its handler and the names that lists."""
        book = os.path.join(self.tmp_dir, 'book.rar')
        _stored_rar(book, members)
        handler = rar.RarArchive(book)
        self.addCleanup(handler.close)
        return handler, list(handler.iter_contents())

    def test_a_name_cannot_write_outside_the_destination(self):
        handler, names = self._opened([('../../escaped.txt', b'out'),
                                       ('page.jpg', b'in')])
        destination = os.path.join(self.tmp_dir, 'a', 'b', 'destination')
        os.makedirs(destination)
        self.assertEqual(['escaped.txt', 'page.jpg'], names)
        for name in names:
            handler.extract(name, destination)
        self.assertFalse(os.path.exists(
            os.path.join(self.tmp_dir, 'a', 'escaped.txt')))
        with open(os.path.join(destination, 'escaped.txt'), 'rb') as landed:
            self.assertEqual(b'out', landed.read())

    def _refused(self, free):
        """What extracting a page raises when libunrar answers "Write
        error" and the folder has <free> bytes left."""
        handler, names = self._opened([('page.jpg', b'a picture')])
        self.assertEqual(['page.jpg'], names)
        real = handler._unrar.RARProcessFileW

        def process(handle, mode, path, name):
            if name is None:
                return real(handle, mode, path, name)
            return rar.RarArchive._ErrorCode.ERAR_EWRITE

        usage = shutil.disk_usage(self.tmp_dir)._replace(free=free)
        with unittest.mock.patch.object(handler._unrar, 'RARProcessFileW',
                                        process), \
                unittest.mock.patch('shutil.disk_usage',
                                    return_value=usage), \
                self.assertRaises(Exception) as raised:
            handler.extract('page.jpg', self.tmp_dir)
        return raised.exception

    def test_a_write_refused_by_a_full_folder_says_there_is_no_room(self):
        """libunrar answers "Write error" whatever stopped the write, so
        a CBR unpacked into a full folder showed every page missing and
        nothing said why, as the other formats do since e4e173ae."""
        error = self._refused(free=len(b'a picture') - 1)
        self.assertIsInstance(error, OSError)
        self.assertEqual(error.errno, errno.ENOSPC)

    def test_a_write_refused_where_there_is_room_stays_a_write_error(self):
        error = self._refused(free=len(b'a picture'))
        self.assertIsInstance(error, rar.UnrarException)

    def _extracted(self, names, handler):
        """What each of <names> holds once extracted, each to a folder of
        its own, so that one landing on another could not hide."""
        pictures = {}
        for number, name in enumerate(names):
            folder = os.path.join(self.tmp_dir, 'out%d' % number)
            handler.extract(name, folder)
            with open(os.path.join(folder, name), 'rb') as landed:
                pictures[name] = landed.read()
        return pictures

    def test_two_members_of_one_listed_name_each_keep_their_picture(self):
        handler, names = self._opened([('a.jpg', b'first'),
                                       ('../a.jpg', b'second'),
                                       ('a.jpg', b'third'),
                                       ('b.jpg', b'fourth')])
        self.assertEqual(['a.jpg', 'a~2.jpg', 'a~3.jpg', 'b.jpg'], names)
        expected = {'a.jpg': b'first', 'a~2.jpg': b'second',
                    'a~3.jpg': b'third', 'b.jpg': b'fourth'}
        self.assertEqual(expected, self._extracted(names, handler))
        # Out of order: the handle goes back to the start of the archive,
        # and the names have to come out the same on the second pass.
        self.assertEqual(expected, self._extracted(names[::-1], handler))
        self.assertEqual(names, list(handler.iter_contents()))

    def test_names_that_differ_only_in_case_each_keep_their_picture(self):
        with unittest.mock.patch.object(archive_base, '_CASE_BLIND', True):
            handler, names = self._opened([('Page1.jpg', b'upper'),
                                           ('page1.jpg', b'lower')])
            self.assertEqual(['Page1.jpg', 'page1~2.jpg'], names)
            self.assertEqual({'Page1.jpg': b'upper', 'page1~2.jpg': b'lower'},
                             self._extracted(names, handler))

    def test_a_later_member_keeps_a_name_the_earlier_ones_left_free(self):
        handler, names = self._opened([('a.jpg', b'first'),
                                       ('a.jpg', b'second'),
                                       ('a~2.jpg', b'third')])
        self.assertEqual(3, len(set(names)))
        self.assertEqual({b'first', b'second', b'third'},
                         set(self._extracted(names, handler).values()))

    def test_the_rest_of_a_member_from_a_volume_before_takes_no_name(self):
        handler, names = self._opened([('a.jpg', b'rest', 0x8001),
                                       ('a.jpg', b'whole')])
        self.assertEqual(['a.jpg'], names)
        self.assertEqual({'a.jpg': b'whole'}, self._extracted(names, handler))


class FitNameTest(unittest.TestCase):

    LONG = '\u6f2b\u753b' * 60

    def test_a_name_that_fits_is_left_alone(self):
        name = 'a' * 251 + '.jpg'
        self.assertEqual(name, archive_base.fit_name(name))

    def test_a_name_too_long_fits_and_keeps_its_extension(self):
        fitted = archive_base.fit_name(self.LONG + '.jpg')
        self.assertLessEqual(len(fitted.encode('utf-8')), 255)
        self.assertTrue(fitted.endswith('.jpg'))
        self.assertTrue(fitted.startswith(self.LONG[:40]))

    def test_the_same_name_comes_out_the_same_and_two_stay_two(self):
        one, other = self.LONG + 'a.jpg', self.LONG + 'b.jpg'
        self.assertEqual(archive_base.fit_name(one), archive_base.fit_name(one))
        self.assertNotEqual(archive_base.fit_name(one),
                            archive_base.fit_name(other))

    def test_pages_stay_in_order(self):
        names = ['%s %d.jpg' % (self.LONG, page) for page in (9, 10, 11, 100)]
        fitted = [archive_base.fit_name(name) for name in names]
        shuffled = list(reversed(fitted))
        tools.alphanumeric_sort(shuffled)
        self.assertEqual(fitted, shuffled)

    def test_a_dot_far_from_the_end_is_no_extension(self):
        fitted = archive_base.fit_name('a.' + 'b' * 300)
        self.assertLessEqual(len(fitted.encode('utf-8')), 255)
        self.assertTrue(fitted.startswith('a.bbb'))

    def test_bytes_no_encoding_could_read_still_fit(self):
        fitted = archive_base.fit_name('\udcff' * 200 + '.jpg')
        self.assertLessEqual(
            len(fitted.encode('utf-8', 'surrogatepass')), 255)


@unittest.skipIf(sys.platform == 'win32',
                 'a name this long also passes the limit on a whole path')
class LongMemberNameTest(MComixTest):
    """A name no file can have still has to come out as a page."""

    PAGE = '\u6f2b\u753b' * 60 + '.jpg'
    FOLDER = 'd' * 300
    CONTENT = b'the page'

    def _reads_back(self, handler):
        self.addCleanup(handler.close)
        names = list(handler.iter_contents())
        self.assertEqual(1, len(names))
        for part in names[0].split(os.sep):
            self.assertLessEqual(len(part.encode('utf-8')), 255)
        destination = os.path.join(self.tmp_dir, 'destination')
        handler.extract(names[0], destination)
        with open(os.path.join(destination, names[0]), 'rb') as page:
            self.assertEqual(self.CONTENT, page.read())

    def _zip(self):
        path = os.path.join(self.tmp_dir, 'book.zip')
        with zipfile.ZipFile(path, 'w') as book:
            book.writestr(self.FOLDER + '/' + self.PAGE, self.CONTENT)
        return path

    def _rar(self):
        path = os.path.join(self.tmp_dir, 'book.rar')
        _stored_rar(path, [(self.PAGE, self.CONTENT)])
        return path

    def test_zip(self):
        self._reads_back(zip.ZipArchive(self._zip()))

    def test_tar(self):
        path = os.path.join(self.tmp_dir, 'book.tar')
        with tarfile.open(path, 'w') as book:
            info = tarfile.TarInfo(self.FOLDER + '/' + self.PAGE)
            info.size = len(self.CONTENT)
            book.addfile(info, io.BytesIO(self.CONTENT))
        self._reads_back(tar.TarArchive(path))

    @unittest.skipUnless(rar.RarArchive.is_available(), 'libunrar is not here')
    def test_rar_by_its_library(self):
        self._reads_back(rar.RarArchive(self._rar()))

    @unittest.skipUnless(rar_external.RarArchive.is_available(), 'no unrar here')
    def test_rar_by_unrar(self):
        self._reads_back(rar_external.RarArchive(self._rar()))

    @unittest.skipUnless(sevenzip_external.SevenZipArchive.is_available(),
                         'no 7z here')
    def test_zip_by_7z(self):
        self._reads_back(sevenzip_external.SevenZipArchive(self._zip()))

    @unittest.skipUnless(zip_external.ZipArchive.is_available(), 'no unzip here')
    def test_zip_by_unzip(self):
        self._reads_back(zip_external.ZipArchive(self._zip()))


class MultiVolumeRarTest(MComixTest):

    """A book packed in volumes: Multivolume.part1.rar to part3.rar,
    made with "rar a -m0 -v4k" of four test images, of which 02.jpg and
    03.jpg are each split across two volumes."""

    #: What each page was packed from.
    PAGES = (('01.png', ('images', 'red.png')),
             ('02.jpg', ('images', 'landscape-no-exif.jpg')),
             ('03.jpg', ('images', 'portrait-no-exif.jpg')),
             ('04.png', ('images', 'blue.png')))

    CASES = (
        ('rar (dll)', rar.RarArchive),
        ('rar (external)', rar_external.RarArchive),
        ('7z (external)', sevenzip_external.SevenZipArchive),
    )

    def test_every_page_is_listed_once_and_read_whole(self):
        names = [name for name, source in self.PAGES]
        for label, handler in self.CASES:
            with self.subTest(handler=label):
                if not handler.is_available():
                    self.skipTest('%s is not available' % label)
                archive = handler(get_testfile_path(
                    'archives', 'Multivolume.part1.rar'))
                destination = tempfile.mkdtemp(dir=self.tmp_dir)
                try:
                    self.assertEqual(names, archive.list_contents())
                    self.assertEqual(
                        names, list(archive.iter_extract(names, destination)))
                finally:
                    archive.close()
                for name, source in self.PAGES:
                    with open(os.path.join(destination, name), 'rb') as got, \
                            open(get_testfile_path(*source), 'rb') as packed:
                        self.assertEqual(packed.read(), got.read(), name)


class EmptyMemberTest(MComixTest):

    """SolidEmptyMember.rar, made with "rar a -s" of 01.png, an empty
    Comment.txt and 02.png: a solid archive is unpacked in one pass,
    and a member of no bytes is a file all the same."""

    CASES = (
        ('rar (dll)', rar.RarArchive),
        ('rar (external)', rar_external.RarArchive),
        ('7z (external)', sevenzip_external.SevenZipArchive),
    )

    def test_an_empty_member_is_extracted_as_an_empty_file(self):
        for label, handler in self.CASES:
            with self.subTest(handler=label):
                if not handler.is_available():
                    self.skipTest('%s is not available' % label)
                archive = handler(get_testfile_path(
                    'archives', 'SolidEmptyMember.rar'))
                destination = tempfile.mkdtemp(dir=self.tmp_dir)
                try:
                    names = archive.list_contents()
                    self.assertCountEqual(
                        ['01.png', 'Comment.txt', '02.png'], names)
                    self.assertCountEqual(
                        names, archive.iter_extract(names, destination))
                finally:
                    archive.close()
                self.assertEqual(0, os.path.getsize(
                    os.path.join(destination, 'Comment.txt')))
                with open(os.path.join(destination, '02.png'), 'rb') as got, \
                        open(get_testfile_path('images', 'blue.png'),
                             'rb') as packed:
                    self.assertEqual(packed.read(), got.read())


class ListingParserTest(MComixTest):

    """The line parsers of the handlers that drive an outside program.

    Each of these listings names an entry on one line and says what it
    is on a later one, so the parser holds a name back until the next
    entry begins.  They are exercised here line by line rather than
    through an archive, because the one format with no fixture holding a
    directory - lha - cannot be packed on this machine: the lha in
    Debian and Arch is Lhasa, which only unpacks.
    """

    def _parse(self, archive, lines):
        """Every name <archive>'s parser returns for <lines>."""
        names = []
        for line in lines:
            name = archive._parse_list_output_line(line)
            if name is not None:
                names.append(name)
        pending = archive._flush_pending_entry()
        if pending is not None:
            names.append(pending)
        return names

    def test_7z_keeps_the_directory_out_and_the_last_file_in(self):
        archive = sevenzip_external.SevenZipArchive('unused.7z')
        self.assertEqual(self._parse(archive, [
            'Listing archive: unused.7z',
            '----------',
            'Path = images',
            'Size = 0',
            'Attributes = D_ drwxr-xr-x',
            '',
            'Path = images/page.png',
            'Size = 140',
            'Attributes = A_ -rw-r--r--',
        ]), ['images/page.png'])

    def test_7z_takes_an_entry_with_no_attributes_for_a_file(self):
        """Not every format 7z reads records any."""
        archive = sevenzip_external.SevenZipArchive('unused.7z')
        self.assertEqual(self._parse(archive, [
            '----------',
            'Path = page.png',
            'Size = 140',
        ]), ['page.png'])

    def test_rar_keeps_the_directory_out_and_the_last_file_in(self):
        archive = rar_external.RarArchive('unused.rar')
        self.assertEqual(self._parse(archive, [
            'Details: RAR 5',
            '        Name: images',
            '        Type: Directory',
            '  Attributes: ...D...',
            '        Name: images/page.png',
            '        Type: File',
            '        Size: 140',
        ]), ['images/page.png'])

    def test_rar_keeps_a_file_of_no_size(self):
        """A comment file in the fixtures is empty, and is still a member."""
        archive = rar_external.RarArchive('unused.rar')
        self.assertEqual(self._parse(archive, [
            'Details: RAR 5',
            '        Name: images/Comment.txt',
            '        Type: File',
            '        Size: 0',
        ]), ['images/Comment.txt'])

    def test_lha_keeps_the_directory_out(self):
        archive = lha_external.LhaArchive('unused.lha')
        self.assertEqual(self._parse(archive, [
            'drwxr-xr-x  1000/1000       0 100.0% Apr 12  2015 images/',
            '-rw-------  1000/1000     332 100.0% Apr 12  2015 images/page.png',
        ]), ['images/page.png'])


class ExternalRarLocaleTest(MComixTest):

    """The names unrar lists, whatever locale MComix was started in.

    unrar writes names in the character set of the locale it runs in:
    under C every letter outside ASCII came out as '?', and under a
    Latin-1 locale the listing could not be read as UTF-8 at all."""

    @unittest.skipUnless(rar_external.RarArchive.is_available(),
                         'unrar is not installed')
    def test_names_are_listed_right_under_the_c_locale(self):
        with unittest.mock.patch.dict(os.environ,
                                      {'LANG': 'C', 'LC_ALL': 'C'}):
            archive = rar_external.RarArchive(
                get_testfile_path('archives', 'Unicode.rar'))
            names = list(archive.iter_contents())
        self.assertIn('1-قفهسا.jpg', names)
        self.assertFalse([name for name in names if '?' in name], names)

    @unittest.skipUnless(zip_external.ZipArchive.is_available(),
                         'unzip is not installed')
    @unittest.skipIf(sys.platform == 'win32',
                     "the unzip found there is MSYS2's, with no C.UTF-8")
    def test_unzip_names_are_listed_and_extracted_under_the_c_locale(self):
        """unzip is locale-bound the same way: under C it wrote each
        letter outside ASCII as #U followed by its code."""
        with unittest.mock.patch.dict(os.environ,
                                      {'LANG': 'C', 'LC_ALL': 'C'}):
            archive = zip_external.ZipArchive(
                get_testfile_path('archives', 'Unicode.zip'))
            names = list(archive.iter_contents())
            archive.extract('1-قفهسا.jpg', self.tmp_dir)
        self.assertIn('1-قفهسا.jpg', names)
        self.assertTrue(os.path.getsize(
            os.path.join(self.tmp_dir, '1-قفهسا.jpg')) > 0)

    @unittest.skipUnless(rar_external.RarArchive.is_available(),
                         'unrar is not installed')
    def test_a_file_is_extracted_by_its_name_under_the_c_locale(self):
        with unittest.mock.patch.dict(os.environ,
                                      {'LANG': 'C', 'LC_ALL': 'C'}):
            archive = rar_external.RarArchive(
                get_testfile_path('archives', 'Unicode.rar'))
            archive.list_contents()
            archive.extract('1-قفهسا.jpg', self.tmp_dir)
        extracted = os.path.join(self.tmp_dir, '1-قفهسا.jpg')
        self.assertTrue(os.path.getsize(extracted) > 0)

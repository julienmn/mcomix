"""Packing the pages of an edited archive into a new one.

The pages are renamed so that their names sort the way the editor put
them, and the files that came with them keep the names they had unless
one of the pages has taken it.
"""

import contextlib
import io
import os
import random
import shutil
import stat
import sys
import tarfile
import threading
import unittest
import unittest.mock
import zipfile
import xml.etree.ElementTree as ElementTree

from . import (NORMAL_ZIP, MComixTest, get_testfile_path, line_art_png, replace_held_once,
               sample_pages)

from mcomix import archive_packer
from mcomix import archive_tools
from mcomix import constants
from mcomix import jpeg_turn
from mcomix import log
from mcomix import tools
from mcomix.preferences import prefs


class PackerTest(MComixTest):

    def setUp(self):
        super().setUp()
        self.pages = sample_pages()
        self.comment = os.path.join(self.tmp_dir, 'comment.txt')
        with open(self.comment, 'w') as comment:
            comment.write('a comment')
        self.archive = os.path.join(self.tmp_dir, 'packed.zip')

    def _pack(self, base_name, other_files=()):
        packer = archive_packer.Packer(self.pages, list(other_files),
                                       self.archive, base_name)
        packer.pack()
        return packer.wait()

    def _names(self):
        with zipfile.ZipFile(self.archive) as packed:
            return packed.namelist()

    def test_the_pages_are_numbered_in_the_order_they_were_given(self):
        self.assertTrue(self._pack('Comic'))
        self.assertEqual(['1 - Comic.jpg', '2 - Comic.jpg', '3 - Comic.png'],
                         self._names())

    def test_a_name_with_a_per_cent_sign_in_it_is_a_name_like_any_other(self):
        # The number and the extension used to be spliced into a format
        # string that the name itself had already been spliced into, so
        # a per cent sign in the name was read as a format of its own:
        # "My%20Comic", which is what a download names a file, raised
        # ValueError out of the packer thread and left the archive open.
        self.assertTrue(self._pack('My%20Comic'))
        self.assertEqual(['1 - My%20Comic.jpg', '2 - My%20Comic.jpg',
                          '3 - My%20Comic.png'], self._names())

    def test_the_numbers_are_padded_to_sort_lexically(self):
        packer = archive_packer.Packer(self.pages * 4, [], self.archive, 'C')
        packer.pack()
        self.assertTrue(packer.wait())
        self.assertTrue(self._names()[0].startswith('01 - '))

    def test_the_other_files_keep_their_names(self):
        self.assertTrue(self._pack('Comic', [self.comment]))
        self.assertIn('comment.txt', self._names())

    def test_a_comment_file_is_written_under_the_name_it_was_given(self):
        """A comment renamed in the archive editor is written under that
        name, as a page renamed there is."""
        packer = archive_packer.Packer(
            self.pages, [self.comment], self.archive, 'Comic',
            comment_names={self.comment: 'Notes.txt'})
        packer.pack()
        self.assertTrue(packer.wait())
        self.assertIn('Notes.txt', self._names())
        self.assertNotIn('comment.txt', self._names())

    def test_a_file_whose_name_a_page_has_taken_is_moved_aside(self):
        taken = os.path.join(self.tmp_dir, '1 - Comic.jpg')
        with open(taken, 'w') as clash:
            clash.write('not a page')
        self.assertTrue(self._pack('Comic', [taken]))
        self.assertIn('_1 - Comic.jpg', self._names())

    def test_two_pages_renamed_alike_are_both_written(self):
        """A name the reader gave one page can be the number another is
        written under; the second to claim it is moved aside rather than
        the archive holding two entries of one name."""
        packer = archive_packer.Packer(
            self.pages, [], self.archive, 'Comic',
            page_names={self.pages[1]: '1 - Comic.jpg'})
        packer.pack()
        self.assertTrue(packer.wait())
        self.assertEqual(['1 - Comic.jpg', '_1 - Comic.jpg', '3 - Comic.png'],
                         self._names())

    def test_a_page_that_does_not_compress_is_stored(self):
        """Deflating a page whose bytes are compressed already saves
        next to nothing, and costs the time every time the book is
        written and read; a text file beside it is deflated."""
        page = os.path.join(self.tmp_dir, 'page.jpg')
        with open(page, 'wb') as compressed:
            compressed.write(random.Random(7).randbytes(300000))
        text = os.path.join(self.tmp_dir, 'notes.txt')
        with open(text, 'w') as notes:
            notes.write('Drawn in ink, coloured by hand. ' * 100)
        packer = archive_packer.Packer([page], [text], self.archive, 'Comic')
        packer.pack()
        self.assertTrue(packer.wait())
        with zipfile.ZipFile(self.archive) as packed:
            types = {os.path.splitext(info.filename)[1]: info.compress_type
                     for info in packed.infolist()}
        self.assertEqual(zipfile.ZIP_STORED, types['.jpg'])
        self.assertEqual(zipfile.ZIP_DEFLATED, types['.txt'])

    def test_a_page_whose_bytes_compress_is_written_compressed(self):
        """Not every image is a compressed one: a BMP or an
        uncompressed TIFF page took its whole size in the archive."""
        page = os.path.join(self.tmp_dir, 'page.bmp')
        with open(page, 'wb') as uncompressed:
            uncompressed.write(b'\0' * 100000)
        packer = archive_packer.Packer([page], [], self.archive, 'Comic')
        packer.pack()
        self.assertTrue(packer.wait())
        self.assertLess(os.path.getsize(self.archive), 10000,
                        'the page was written at its full size')

    def test_a_carried_file_keeps_the_name_it_had_in_the_archive(self):
        """The pages are renamed and the imported files are flattened,
        but a file carried over from the archive being edited is only
        there so that the new archive still holds it."""
        carried = os.path.join(self.tmp_dir, 'ComicInfo.xml')
        with open(carried, 'w') as written:
            written.write('<ComicInfo/>')
        packer = archive_packer.Packer(
            self.pages, [], self.archive, 'Comic',
            carried_files={carried: 'meta/ComicInfo.xml'})
        packer.pack()
        self.assertTrue(packer.wait())
        self.assertIn('meta/ComicInfo.xml', self._names())

    def test_a_carried_file_under_a_name_already_written_is_left_out(self):
        """The editor shows the comment files itself, so one of those is
        written from its list and must not be written again."""
        packer = archive_packer.Packer(
            self.pages, [self.comment], self.archive, 'Comic',
            carried_files={self.comment: 'comment.txt'})
        packer.pack()
        self.assertTrue(packer.wait())
        self.assertEqual(self._names().count('comment.txt'), 1)

    def test_a_page_that_is_not_there_leaves_no_half_written_archive(self):
        packer = archive_packer.Packer(self.pages + ['/no/such/page.jpg'], [],
                                       self.archive, 'Comic')
        packer.pack()
        self.assertFalse(packer.wait())
        self.assertFalse(os.path.exists(self.archive),
                         'the half-written archive was left behind')

    def test_a_clean_up_that_fails_as_well_stays_in_the_thread(self):
        """A write that fails for want of room leaves a writer whose
        closing fails the same way, and the exception from the finally
        clause went to threading.excepthook as a bare traceback."""
        writer = unittest.mock.Mock()
        writer.add.side_effect = OSError('no space left on device')
        writer.clean_up.side_effect = OSError('no space left on device')
        packer = archive_packer.Packer(self.pages, [], self.archive, 'Comic')
        with unittest.mock.patch.object(archive_packer, 'make_writer',
                                        return_value=writer), \
                unittest.mock.patch('threading.excepthook') as excepthook:
            packer.pack()
            self.assertFalse(packer.wait())
        writer.clean_up.assert_called_once_with()
        excepthook.assert_not_called()


class WriterTest(MComixTest):

    """The four formats a book can be written back into.

    MComix reads a dozen and writes what the standard library, 7-Zip and
    rar can make: a ZIP, a tar, a 7z where 7-Zip is installed and a RAR
    where rar is.
    """

    def setUp(self):
        super().setUp()
        self.pages = sample_pages(2)

    def _pack(self, name, archive_type):
        path = os.path.join(self.tmp_dir, name)
        packer = archive_packer.Packer(self.pages, [], path, 'Comic',
                                       archive_type=archive_type)
        packer.pack()
        return path, packer.wait()

    def test_a_zip_is_what_a_book_is_written_as_by_default(self):
        path, packed = self._pack('Comic.cbz', constants.ZIP)
        self.assertTrue(packed)
        with zipfile.ZipFile(path) as written:
            self.assertEqual(written.namelist(),
                             ['1 - Comic.jpg', '2 - Comic.jpg'])

    def test_a_tar_holds_the_same_entries(self):
        path, packed = self._pack('Comic.cbt', constants.TAR)
        self.assertTrue(packed)
        with tarfile.open(path) as written:
            self.assertEqual(written.getnames(),
                             ['1 - Comic.jpg', '2 - Comic.jpg'])

    def test_a_tar_is_compressed_the_way_its_name_says_it_is(self):
        """tarfile reads an xz tar as any other, so the archive type
        says only "a tar": a .tar.gz written back uncompressed would be
        a file that is not what it says it is."""
        path, packed = self._pack('Comic.tar.gz', constants.GZIP)
        self.assertTrue(packed)
        with open(path, 'rb') as written:
            self.assertEqual(written.read(2), b'\x1f\x8b', 'not gzipped')
        with tarfile.open(path, 'r:gz') as written:
            self.assertEqual(len(written.getnames()), 2)

    def test_a_tar_xz_is_compressed_with_xz(self):
        """By the xz program where it is installed, and by tarfile
        where it is not."""
        for xz in (archive_packer.xz_executable(), None):
            with self.subTest(xz=xz), unittest.mock.patch.object(
                    archive_packer, 'xz_executable', return_value=xz):
                path, packed = self._pack('Comic%s.tar.xz' % bool(xz),
                                          constants.TAR)
                self.assertTrue(packed)
                with open(path, 'rb') as written:
                    self.assertEqual(written.read(6), b'\xfd7zXZ\x00')
                with tarfile.open(path, 'r:xz') as written:
                    self.assertEqual(written.getnames(),
                                     ['1 - Comic.jpg', '2 - Comic.jpg'])

    @unittest.skipIf(archive_packer.xz_executable() is None,
                     'xz is not installed')
    def test_the_xz_program_does_the_compressing_where_it_is_there(self):
        writer = archive_packer.make_writer(
            os.path.join(self.tmp_dir, 'Comic.cbt.xz'), constants.TAR)
        try:
            self.assertIsInstance(writer, archive_packer._XzProgramTarWriter)
        finally:
            writer.clean_up()

    def test_an_xz_program_that_fails_leaves_no_archive(self):
        false = shutil.which('false')
        if false is None:
            self.skipTest('no false program')
        with unittest.mock.patch.object(archive_packer, 'xz_executable',
                                        return_value=false):
            path, packed = self._pack('Comic.tar.xz', constants.TAR)
        self.assertFalse(packed)
        self.assertFalse(os.path.exists(path))

    def test_a_tar_that_says_nothing_about_compression_has_none(self):
        path, packed = self._pack('Comic.cbt', constants.TAR)
        self.assertTrue(packed)
        with tarfile.open(path, 'r:') as written:
            self.assertEqual(len(written.getnames()), 2)

    @unittest.skipIf(archive_packer.szip_executable() is None,
                     '7-Zip is not installed')
    def test_a_7z_holds_the_same_entries(self):
        """7z names an entry after the file it is given, so the entries
        are laid out under a directory of their own and that is what it
        is pointed at."""
        path, packed = self._pack('Comic.cb7', constants.SEVENZIP)
        self.assertTrue(packed)
        listing = os.popen('7z l -ba -slt %s' % path).read()
        self.assertIn('Path = 1 - Comic.jpg', listing)
        self.assertIn('Path = 2 - Comic.jpg', listing)
        self.assertEqual([name for name in os.listdir(self.tmp_dir)
                          if archive_tools.is_working_file(name)], [],
                         'the staging directory was left behind')

    @unittest.skipIf(archive_packer.szip_executable() is None,
                     '7-Zip is not installed')
    def test_a_7z_is_written_over_the_empty_file_holding_its_name(self):
        """The editor writes under a temporary name it takes with
        mkstemp, which leaves an empty file there; 7z adds to an archive
        that is already there and refuses a file that is not one."""
        path = os.path.join(self.tmp_dir, 'Comic.cb7')
        open(path, 'wb').close()
        packer = archive_packer.Packer(self.pages, [], path, 'Comic',
                                       archive_type=constants.SEVENZIP)
        packer.pack()
        self.assertTrue(packer.wait(), '7z would not write the archive')
        self.assertIn('Path = 1 - Comic.jpg',
                      os.popen('7z l -ba -slt %s' % path).read())

    @unittest.skipIf(archive_packer.szip_executable() is None,
                     '7-Zip is not installed')
    def test_pages_that_cannot_be_linked_are_copied_to_7z(self):
        """The pages are laid out for 7z by linking them, which fails
        across file systems; they are copied then."""
        def refuse(*args):
            raise OSError(18, 'Invalid cross-device link')

        with unittest.mock.patch('os.link', side_effect=refuse):
            path, packed = self._pack('Comic.cb7', constants.SEVENZIP)
        self.assertTrue(packed)
        self.assertIn('Path = 2 - Comic.jpg',
                      os.popen('7z l -ba -slt %s' % path).read())

    def _staging_left(self):
        return [name for name in os.listdir(self.tmp_dir)
                if archive_tools.is_working_file(name)]

    def test_7z_that_is_not_installed_packs_nothing(self):
        with unittest.mock.patch.object(archive_packer._SevenZipWriter,
                                        '_executable', return_value=None):
            _path, packed = self._pack('Comic.cb7', constants.SEVENZIP)
        self.assertFalse(packed)
        self.assertEqual([], self._staging_left())

    def test_an_archiver_that_refuses_packs_nothing(self):
        with unittest.mock.patch.object(archive_packer._SevenZipWriter,
                                        '_executable',
                                        return_value='/bin/false'), \
                unittest.mock.patch.object(archive_packer.process, 'call',
                                           return_value=False):
            _path, packed = self._pack('Comic.cb7', constants.SEVENZIP)
        self.assertFalse(packed)
        self.assertEqual([], self._staging_left())

    def test_an_archive_that_cannot_be_created_packs_nothing(self):
        refused = OSError(13, 'Permission denied')
        with unittest.mock.patch.object(archive_packer, 'make_writer',
                                        side_effect=refused):
            _path, packed = self._pack('Comic.cbz', constants.ZIP)
        self.assertFalse(packed)

    @unittest.skipIf(archive_packer.rar_executable() is None,
                     'the rar program is not installed')
    def test_a_rar_holds_the_same_entries(self):
        """unrar, which is what a RAR is read with, only ever reads; the
        rar program itself makes one, and is installed by hand where it
        is installed at all."""
        path, packed = self._pack('Comic.cbr', constants.RAR)
        self.assertTrue(packed, 'rar would not write the archive')
        listing = os.popen('unrar lb %s' % path).read().split('\n')
        self.assertIn('1 - Comic.jpg', listing)
        self.assertIn('2 - Comic.jpg', listing)

    def test_a_format_that_cannot_be_written_is_written_as_a_zip(self):
        """Nothing makes an LHA, a PDF or a MOBI out of a book."""
        path, packed = self._pack('Comic.cbz', constants.LHA)
        self.assertTrue(packed)
        self.assertTrue(zipfile.is_zipfile(path))

    def test_which_formats_can_be_written(self):
        for archive_type in (constants.ZIP, constants.ZIP_EXTERNAL,
                             constants.TAR, constants.GZIP, constants.BZIP2):
            self.assertTrue(archive_packer.can_write(archive_type))
        for archive_type in (constants.LHA, constants.PDF,
                             constants.MOBI, None):
            self.assertFalse(archive_packer.can_write(archive_type))
        self.assertEqual(archive_packer.can_write(constants.SEVENZIP),
                         archive_packer.szip_executable() is not None)
        self.assertEqual(archive_packer.can_write(constants.RAR),
                         archive_packer.rar_executable() is not None)

    def test_a_program_that_is_not_installed_is_not_offered(self):
        with unittest.mock.patch.object(archive_packer, 'szip_executable',
                                        lambda: None):
            self.assertFalse(archive_packer.can_write(constants.SEVENZIP))
        with unittest.mock.patch.object(archive_packer, 'rar_executable',
                                        lambda: None):
            self.assertFalse(archive_packer.can_write(constants.RAR))


class _PackingTest(MComixTest):

    """The sample pages, and where a test packs them: packed.cbz in a
    folder of its own."""

    def setUp(self):
        super().setUp()
        self.pages = sample_pages()
        self.directory = os.path.join(self.tmp_dir, 'books')
        os.makedirs(self.directory)
        self.archive = os.path.join(self.directory, 'packed.cbz')


class CheckZipTest(_PackingTest):

    """check_zip(): a ZIP read back before the archive it replaces is
    removed for good."""

    DATA = b'page' * 64

    def setUp(self):
        super().setUp()
        with zipfile.ZipFile(self.archive, 'w', zipfile.ZIP_STORED) as made:
            made.writestr('01.png', self.DATA)

    def test_a_whole_zip_with_every_name_passes(self):
        archive_packer.check_zip(self.archive, ['01.png'])

    def test_a_name_in_a_folder_is_found_as_windows_writes_it(self):
        """"Repack as ZIP..." refused every book with a folder in it on
        Windows: it asked for sub\\02.png, and the ZIP lists sub/02.png."""
        with zipfile.ZipFile(self.archive, 'a') as made:
            made.writestr('sub/02.png', self.DATA)
        with unittest.mock.patch.object(archive_packer.os, 'sep', '\\'):
            archive_packer.check_zip(self.archive, ['01.png', 'sub\\02.png'])

    def test_a_name_it_lacks_fails(self):
        with self.assertRaises(OSError) as raised:
            archive_packer.check_zip(self.archive, ['01.png', '02.png'])
        self.assertIn('02.png', str(raised.exception))

    def test_a_member_whose_checksum_is_wrong_fails(self):
        with open(self.archive, 'rb') as file:
            data = file.read()
        at = data.index(self.DATA) + 10
        with open(self.archive, 'wb') as file:
            file.write(data[:at] + b'X' + data[at + 1:])
        with self.assertRaises(OSError) as raised:
            archive_packer.check_zip(self.archive, ['01.png'])
        self.assertIn('01.png', str(raised.exception))

    def test_a_file_cut_short_fails(self):
        with open(self.archive, 'r+b') as file:
            file.truncate(os.path.getsize(self.archive) - 30)
        with self.assertRaises(OSError):
            archive_packer.check_zip(self.archive, ['01.png'])


class WriteArchiveTest(_PackingTest):

    """write_archive(), and the ComicInfo.xml it puts in every archive.

    A book saved without one is a ZIP of pictures to every other reader,
    so one goes in; one the archive already carried is kept as it is
    unless a page added or removed has made its count wrong.
    """

    def _write(self, pages=None, carried_files=None):
        archive_packer.write_archive(
            self.archive, self.pages if pages is None else pages, [],
            carried_files=carried_files)

    def _carried(self, body, name='ComicInfo.xml'):
        """An existing ComicInfo.xml, as the file handler hands one over."""
        path = os.path.join(self.tmp_dir, 'carried.xml')
        with open(path, 'wb') as fp:
            fp.write(body)
        return {path: name}

    def _read(self, name='ComicInfo.xml'):
        with zipfile.ZipFile(self.archive) as packed:
            return packed.read(name)

    def _names(self):
        with zipfile.ZipFile(self.archive) as packed:
            return packed.namelist()

    @unittest.skipIf(sys.platform == 'win32', 'symbolic links need privileges')
    def test_a_book_saved_through_a_link_is_saved_where_the_link_points(self):
        """A book reached through a symbolic link - a reading list of
        links into the collection - was written back over the link: the
        book in the collection kept its old pages, and a copy with the
        new ones stood where the link had been."""
        shelf = os.path.join(self.tmp_dir, 'shelf')
        os.makedirs(shelf)
        book = os.path.join(shelf, 'book.cbz')
        archive_packer.write_archive(book, self.pages[:1], [])
        os.symlink(book, self.archive)

        self._write()

        self.assertTrue(os.path.islink(self.archive))
        with zipfile.ZipFile(book) as packed:
            self.assertEqual(4, len(packed.namelist()))
        self.assertEqual(['book.cbz'], os.listdir(shelf))

    def _dated(self):
        """A file dated years ago, to write the archive in place of."""
        original = os.path.join(self.tmp_dir, 'original.cbz')
        shutil.copy(NORMAL_ZIP, original)
        os.utime(original, (1_000_000_000, 1_100_000_000))
        return original

    def _modified(self, permissions_from):
        archive_packer.write_archive(self.archive, self.pages, [],
                                     permissions_from=permissions_from)
        return int(os.stat(self.archive).st_mtime)

    def test_a_save_is_dated_now_unless_asked_otherwise(self):
        self.assertGreater(self._modified(self._dated()), 1_500_000_000)

    def test_a_save_keeps_the_dates_of_the_original_where_asked(self):
        prefs['keep dates when saving'] = True
        original = self._dated()
        with unittest.mock.patch.object(archive_packer.os, 'utime',
                                        wraps=os.utime) as dated:
            self.assertEqual(1_100_000_000, self._modified(original))
        dated.assert_called_once_with(
            unittest.mock.ANY,
            ns=(1_000_000_000 * 10**9, 1_100_000_000 * 10**9))

    def test_a_new_archive_with_no_original_is_dated_now(self):
        prefs['keep dates when saving'] = True
        self.assertGreater(self._modified(None), 1_500_000_000)

    def test_dates_that_cannot_be_set_do_not_lose_the_save(self):
        prefs['keep dates when saving'] = True
        original = self._dated()
        with unittest.mock.patch.object(archive_packer.os, 'utime',
                                        side_effect=OSError('refused')), \
                self.assertLogs('mcomix', level='WARNING'):
            self.assertGreater(self._modified(original), 1_500_000_000)
        self.assertIn('ComicInfo.xml', self._names())

    def test_what_a_comicinfo_said_is_kept_when_pages_become_webps(self):
        """It is written again for the WebPs' sizes, from the one the
        book carried rather than from nothing."""
        carried = self._carried(
            b'<ComicInfo><Title>The Book</Title>'
            b'<PageCount>2</PageCount></ComicInfo>')
        written = archive_packer.write_archive(
            self.archive, self.pages, [], carried_files=carried,
            webp_pages=True)
        self.assertEqual('3 - packed.webp', written[self.pages[2]])
        root = ElementTree.fromstring(self._read())
        self.assertEqual('The Book', root.findtext('Title'))
        self.assertEqual('3', root.findtext('PageCount'))

    def test_an_archive_written_from_nothing_carries_a_comicinfo(self):
        self._write()
        self.assertIn('ComicInfo.xml', self._names())
        root = ElementTree.fromstring(self._read())
        self.assertEqual('3', root.findtext('PageCount'))

    def test_a_tar_carries_one_as_well_as_a_zip_does(self):
        """ComicInfo.xml is what a comic archive carries, whatever the
        container is: a CBT and a CB7 are read by the same programs a
        CBZ is, and the file goes in before the format is chosen."""
        self.archive = os.path.join(self.directory, 'packed.cbt')
        archive_packer.write_archive(self.archive, self.pages, [],
                                     archive_type=constants.TAR)
        with tarfile.open(self.archive) as written:
            self.assertIn('ComicInfo.xml', written.getnames())
            body = written.extractfile('ComicInfo.xml').read()
        self.assertEqual('3',
                         ElementTree.fromstring(body).findtext('PageCount'))

    def test_the_comicinfo_counts_the_pages_that_were_written(self):
        self._write(pages=self.pages[:2])
        root = ElementTree.fromstring(self._read())
        self.assertEqual('2', root.findtext('PageCount'))
        self.assertEqual(2, len(root.find('Pages').findall('Page')))

    def test_one_that_still_counts_the_pages_is_carried_untouched(self):
        body = (b'<ComicInfo><Series>S</Series>'
                b'<PageCount>3</PageCount></ComicInfo>')
        self._write(carried_files=self._carried(body))
        self.assertEqual(body, self._read())

    def test_one_a_deletion_has_invalidated_is_written_again(self):
        self._write(pages=self.pages[:2], carried_files=self._carried(
            b'<ComicInfo><Series>S</Series>'
            b'<PageCount>3</PageCount></ComicInfo>'))
        root = ElementTree.fromstring(self._read())
        self.assertEqual('2', root.findtext('PageCount'))
        self.assertEqual('S', root.findtext('Series'),
                         'the rewrite dropped what it does not describe')

    def test_a_rewritten_one_stays_where_the_archive_kept_it(self):
        """Carrying a file means carrying it where it was; a copy at the
        root would be a second ComicInfo.xml rather than the same one."""
        self._write(pages=self.pages[:1], carried_files=self._carried(
            b'<ComicInfo><PageCount>3</PageCount></ComicInfo>',
            name='meta/ComicInfo.xml'))
        self.assertEqual(['meta/ComicInfo.xml'],
                         [name for name in self._names()
                          if name.endswith('ComicInfo.xml')])
        root = ElementTree.fromstring(self._read('meta/ComicInfo.xml'))
        self.assertEqual('1', root.findtext('PageCount'))

    def test_one_that_cannot_be_read_is_written_again(self):
        """Carried but unreadable is not the same as absent."""
        self._write(carried_files={'/no/such/ComicInfo.xml': 'ComicInfo.xml'})
        root = ElementTree.fromstring(self._read())
        self.assertEqual('3', root.findtext('PageCount'))

    def test_one_handed_over_as_a_comment_is_written_again_too(self):
        """The default comment extensions take in .xml, so a book's
        ComicInfo.xml usually comes as a comment rather than as a carried
        file.  The comment was packed under that name and the rewrite
        skipped as a name already taken, so a book that had lost a page
        kept a count that still named it."""
        comment = os.path.join(self.tmp_dir, 'ComicInfo.xml')
        with open(comment, 'wb') as fp:
            fp.write(b'<ComicInfo><Series>S</Series>'
                     b'<PageCount>3</PageCount></ComicInfo>')
        archive_packer.write_archive(self.archive, self.pages[:2], [comment])
        self.assertEqual(['ComicInfo.xml'],
                         [name for name in self._names()
                          if name.lower().endswith('comicinfo.xml')])
        root = ElementTree.fromstring(self._read())
        self.assertEqual('2', root.findtext('PageCount'))
        self.assertEqual('S', root.findtext('Series'),
                         'the rewrite dropped what it does not describe')

    def test_nothing_is_left_beside_the_archive_that_was_written(self):
        self._write()
        self.assertEqual(['packed.cbz'], os.listdir(self.directory))

    def test_a_packer_that_fails_fails_the_write(self):
        """The packer runs on a thread of its own and answers whether it
        managed; a failure there has to come out of write_archive() as
        the error it raises, with nothing left behind."""
        with unittest.mock.patch.object(
                archive_packer._ZipWriter, 'add',
                side_effect=OSError(5, 'Input/output error')), \
                self.assertRaisesRegex(OSError, 'could not be packed'):
            self._write()
        self.assertEqual([], os.listdir(self.directory))

    def test_nothing_is_left_beside_an_archive_that_failed(self):
        with self.assertRaises(OSError):
            self._write(pages=self.pages + ['/no/such/page.jpg'])
        self.assertEqual([], os.listdir(self.directory))

    def test_the_old_archive_stays_when_the_new_one_cannot_take_its_place(self):
        """The old archive was deleted before the new one was renamed
        over it, and the new one was deleted as a leftover when the
        rename failed, so the book was gone from the disk."""
        self._write()
        with open(self.archive, 'rb') as fp:
            before = fp.read()
        rename, replace = os.rename, os.replace

        def _refused(real):
            def move(source, target, *args, **kwargs):
                if target == self.archive:
                    raise PermissionError(13, 'Permission denied', target)
                return real(source, target, *args, **kwargs)
            return move

        with unittest.mock.patch('os.rename', _refused(rename)), \
                unittest.mock.patch('os.replace', _refused(replace)), \
                self.assertRaises(OSError):
            self._write(pages=self.pages[:1])
        with open(self.archive, 'rb') as fp:
            self.assertEqual(before, fp.read())
        self.assertEqual(['packed.cbz'], os.listdir(self.directory))

    def test_an_archive_held_open_for_a_moment_is_still_replaced(self):
        """Windows refuses to replace a file something has open, as a
        virus scanner opens the archive just written: the save failed
        with an error for the reader to try again."""
        self._write()
        with replace_held_once() as refusals:
            self._write(pages=self.pages[:1])
        self.assertEqual(['packed.cbz'], os.listdir(self.directory))
        self.assertEqual([], refusals)

    def test_a_read_only_archive_leaves_no_temporary_file(self):
        """The new archive takes the old one's mode, and Windows neither
        replaces nor removes a read-only file: the save failed and left
        tmp.<random>.packed.cbz beside the book, where Next archive
        offered it as a book of its own."""
        self._write()
        os.chmod(self.archive, stat.S_IREAD)
        try:
            archive_packer.write_archive(self.archive, self.pages[:1], [],
                                         permissions_from=self.archive)
        except PermissionError:
            # Windows' answer: the old archive is not written over.
            pass
        finally:
            os.chmod(self.archive, stat.S_IREAD | stat.S_IWRITE)
        self.assertEqual(['packed.cbz'], os.listdir(self.directory))

    @unittest.skipIf(sys.platform == 'win32',
                     'a name this long under the test folder passes MAX_PATH')
    def test_a_book_whose_name_is_nearly_as_long_as_a_name_can_be(self):
        """The new archive was written as mcomix-tmp.<random>.<the
        book's name>, 20 bytes past the book's own name: past the 255
        a file system allows, so the save failed with "File name too
        long" over a book that was there."""
        self.archive = os.path.join(self.directory,
                                    '"%s".cbz' % ('x' * 240))
        self._write(pages=self.pages[:1])
        self._write()
        self.assertEqual([os.path.basename(self.archive)],
                         os.listdir(self.directory))
        with zipfile.ZipFile(self.archive) as archive:
            self.assertEqual(len(self.pages) + 1, len(archive.namelist()))

    def test_the_old_archive_stays_when_the_permissions_cannot_be_set(self):
        """The mode was set once the new archive had replaced the old
        one, so a failure there reported a save that had not happened
        over an archive that had already been written over."""
        self._write()
        with open(self.archive, 'rb') as fp:
            before = fp.read()

        def refuse(*args, **kwargs):
            raise PermissionError(1, 'Operation not permitted')

        with unittest.mock.patch('os.chmod', refuse), \
                self.assertRaises(OSError):
            self._write(pages=self.pages[:1])
        with open(self.archive, 'rb') as fp:
            self.assertEqual(before, fp.read())
        self.assertEqual(['packed.cbz'], os.listdir(self.directory))



class StoppingTest(_PackingTest):

    """A save is written on a thread that can be told to stop, and that
    says how far it has got.  Stopped, it leaves the archive that was
    there as it was, and nothing of its own beside it."""

    def setUp(self):
        super().setUp()
        self.go_on = threading.Event()
        add = archive_packer._ZipWriter.add

        def held_add(writer, path, name):
            self.assertTrue(self.go_on.wait(10), 'never let go on')
            add(writer, path, name)

        patcher = unittest.mock.patch.object(archive_packer._ZipWriter,
                                             'add', held_add)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.go_on.set)

    def test_a_packer_stopped_leaves_off_and_removes_what_it_wrote(self):
        packer = archive_packer.Packer(self.pages, [], self.archive, 'Comic')
        packer.pack()
        self.assertFalse(packer.finished(0.05))
        packer.stop()
        self.go_on.set()
        self.assertFalse(packer.wait())
        self.assertTrue(packer.stopped)
        self.assertLess(packer.progress()[0], 3,
                        'every file went in after the stop')
        self.assertFalse(os.path.exists(self.archive))

    def test_the_progress_counts_the_files_written_of_all_there_are(self):
        packer = archive_packer.Packer(self.pages, [], self.archive, 'Comic')
        self.assertEqual((0, 0), packer.progress())
        packer.pack()
        self.go_on.set()
        self.assertTrue(packer.wait())
        self.assertTrue(packer.finished())
        self.assertEqual((3, 3), packer.progress())

    def test_a_save_stopped_keeps_the_archive_that_was_there(self):
        self.go_on.set()
        archive_packer.write_archive(self.archive, self.pages[:1], [])
        with open(self.archive, 'rb') as fp:
            before = fp.read()
        self.go_on.clear()
        seen = []

        def stop(packer):
            seen.append(packer)
            packer.stop()
            self.go_on.set()

        with self.assertRaises(archive_packer.Cancelled):
            archive_packer.write_archive(self.archive, self.pages, [],
                                         waiting=stop)
        self.assertEqual(1, len(seen))
        self.assertTrue(seen[0].finished(), 'the packer was not waited for')
        with open(self.archive, 'rb') as fp:
            self.assertEqual(before, fp.read())
        self.assertEqual(['packed.cbz'], os.listdir(self.directory))

    def test_one_stopped_after_its_last_file_is_stopped_all_the_same(self):
        """The 7z and RAR writers do all their work in their last step,
        which cannot be broken off: a stop that comes in during it still
        means the old archive is kept."""
        self.go_on.set()
        archive_packer.write_archive(self.archive, self.pages[:1], [])
        with open(self.archive, 'rb') as fp:
            before = fp.read()

        def stop_late(packer):
            self.assertTrue(packer.finished(10))
            packer.stop()

        with self.assertRaises(archive_packer.Cancelled):
            archive_packer.write_archive(self.archive, self.pages, [],
                                         waiting=stop_late)
        with open(self.archive, 'rb') as fp:
            self.assertEqual(before, fp.read())
        self.assertEqual(['packed.cbz'], os.listdir(self.directory))

    def test_a_cancelled_save_is_no_error(self):
        """Callers tell the reader of an OSError that the archive could
        not be saved, which a save they stopped themselves was not."""
        self.assertFalse(issubclass(archive_packer.Cancelled, OSError))



def _drawing(path, **options):
    """A PNG at <path> of line_art_png(<options>); answer its path."""
    with open(path, 'wb') as file:
        file.write(line_art_png(**options))
    return path


def _needs_jpegtran(test):
    """Skip <test> where jpegtran is not installed, as on the CI."""
    if jpeg_turn._jpegtran() is None:
        test.skipTest('jpegtran is not installed')


def _pixels(path, mode='RGBA'):
    from PIL import Image
    with Image.open(path) as picture:
        return picture.convert(mode).tobytes()


class WebpPagesTest(_PackingTest):

    """A save can store the PNG pages as lossless WebPs: only where the
    WebP is smaller and decodes to the same pixels, and under a name
    ending in .webp."""

    def setUp(self):
        super().setUp()
        self.work = os.path.join(self.tmp_dir, 'work')
        os.makedirs(self.work)

    def _png(self, name='page.png', **options):
        return _drawing(os.path.join(self.tmp_dir, name), **options)

    def test_a_png_drawing_is_made_a_smaller_webp_of_the_same_pixels(self):
        png = self._png()
        webp = archive_packer.webp_instead(png, self.work, 'page.webp')
        self.assertEqual(os.path.join(self.work, 'page.webp'), webp)
        self.assertLess(os.path.getsize(webp), os.path.getsize(png))
        self.assertEqual(_pixels(png), _pixels(webp))

    def test_the_colour_of_a_transparent_pixel_is_kept(self):
        """Without exact, the encoder writes whatever compresses best
        under a pixel nobody sees - which is a pixel changed."""
        from PIL import Image
        picture = Image.new('RGBA', (64, 64), (255, 0, 0, 0))
        picture.putpixel((3, 3), (0, 255, 0, 0))
        picture.putpixel((4, 4), (0, 0, 255, 255))
        png = os.path.join(self.tmp_dir, 'clear.png')
        picture.save(png)
        webp = archive_packer.webp_instead(png, self.work, 'clear.webp')
        self.assertIsNotNone(webp)
        self.assertEqual(_pixels(png), _pixels(webp))

    def test_a_colour_profile_goes_along(self):
        from PIL import ImageCms
        profile = ImageCms.ImageCmsProfile(
            ImageCms.createProfile('sRGB')).tobytes()
        png = self._png(icc_profile=profile)
        webp = archive_packer.webp_instead(png, self.work, 'page.webp')
        from PIL import Image
        with Image.open(webp) as written:
            self.assertEqual(profile, written.info.get('icc_profile'))

    def _apng(self, name='animated.png', loop=2):
        """An animated PNG of three frames of line art on transparency,
        each moved a little, shown for 100 ms, a 30th of a second and a
        quarter of one; and its frames."""
        from PIL import Image
        frames = []
        for shift in (0, 4, 8):
            with Image.open(io.BytesIO(line_art_png(mode='RGBA'))) as frame:
                frames.append(frame.transform(
                    frame.size, Image.Transform.AFFINE, (1, 0, shift, 0, 1, 0),
                    fillcolor=(255, 255, 255, 0)))
        path = os.path.join(self.tmp_dir, name)
        frames[0].save(path, save_all=True, append_images=frames[1:],
                       duration=[100, 1000 / 30, 250], loop=loop)
        return path, frames

    def test_an_animated_png_becomes_an_animated_webp(self):
        """Every frame shows what it showed, for as long to the
        millisecond, and the animation plays as often."""
        from PIL import Image
        png, frames = self._apng()
        webp = archive_packer.webp_instead(png, self.work, 'page.webp')
        self.assertIsNotNone(webp)
        self.assertLess(os.path.getsize(webp), os.path.getsize(png))
        with Image.open(webp) as written:
            self.assertEqual(3, written.n_frames)
            self.assertEqual(2, written.info['loop'])
            for index, frame in enumerate(frames):
                written.seek(index)
                written.load()
                self.assertEqual([100, 33, 250][index],
                                 written.info['duration'])
                self.assertEqual(archive_packer._seen(frame),
                                 archive_packer._seen(written))

    def _gif(self, name='page.gif', frames=1, **options):
        """A GIF of line art at <name>, of <frames> frames each moved a
        little, saved with <options>; its path."""
        from PIL import Image
        with Image.open(io.BytesIO(line_art_png())) as art:
            pictures = [art.transform(
                art.size, Image.Transform.AFFINE, (1, 0, 4 * shift, 0, 1, 0),
                fillcolor=(255, 255, 255)).convert('P')
                for shift in range(frames)]
        path = os.path.join(self.tmp_dir, name)
        pictures[0].save(path, save_all=frames > 1,
                         append_images=pictures[1:], **options)
        return path

    def test_a_gif_is_made_a_smaller_webp_of_the_same_pixels(self):
        gif = self._gif(transparency=0)
        webp = archive_packer.webp_instead(gif, self.work, 'page.webp')
        self.assertIsNotNone(webp)
        self.assertLess(os.path.getsize(webp), os.path.getsize(gif))
        self.assertEqual(_pixels(gif), _pixels(webp))

    def test_an_animated_gif_becomes_an_animated_webp(self):
        """Every frame shows what the GIF shows, for as long; one that
        names no number of plays plays once."""
        from PIL import Image
        for options, loop in (({}, 1), ({'loop': 0}, 0), ({'loop': 3}, 3)):
            with self.subTest(options=options):
                gif = self._gif(frames=3, duration=[100, 30, 250], **options)
                webp = archive_packer.webp_instead(gif, self.work,
                                                   'page.webp')
                self.assertIsNotNone(webp)
                self.assertLess(os.path.getsize(webp), os.path.getsize(gif))
                with Image.open(webp) as written, Image.open(gif) as shown:
                    self.assertEqual(3, written.n_frames)
                    self.assertEqual(loop, written.info['loop'])
                    for index in range(3):
                        written.seek(index)
                        written.load()
                        shown.seek(index)
                        shown.load()
                        self.assertEqual([100, 30, 250][index],
                                         written.info['duration'])
                        self.assertEqual(archive_packer._seen(shown),
                                         archive_packer._seen(written))
                os.remove(webp)

    def test_a_gif_header_counts_its_frames(self):
        """From its image descriptors, past colour tables and
        extensions, without decoding a frame; a cut one counts the
        frames it has."""
        gif = self._gif(frames=3, duration=50, loop=0, comment=b'note')
        self.assertEqual((240, 320, 8, 3), archive_packer._gif_header(gif))
        with open(gif, 'rb') as file:
            data = file.read()
        cut = os.path.join(self.tmp_dir, 'cut.gif')
        for length, frames in ((13, 1), (len(data) // 2, None)):
            with self.subTest(length=length):
                with open(cut, 'wb') as file:
                    file.write(data[:length])
                width, height, depth, counted = \
                    archive_packer._gif_header(cut)
                self.assertEqual((240, 320, 8), (width, height, depth))
                if frames is None:
                    self.assertIn(counted, (1, 2))
                else:
                    self.assertEqual(frames, counted)
        self.assertIsNone(archive_packer._gif_header(self._png()))
        self.assertEqual(archive_packer._webp_cost(240, 320, 3),
                         archive_packer.webp_cost(gif))

    def _jpeg(self, name='page.jpg', **options):
        """A JPEG of line art at <name>, written with <options>; its
        path."""
        from PIL import Image
        with Image.open(io.BytesIO(line_art_png())) as art:
            path = os.path.join(self.tmp_dir, name)
            art.convert('RGB').save(path, 'JPEG', quality=90, **options)
        return path

    def test_a_jpeg_is_optimised_and_keeps_every_marker(self):
        """Its Huffman tables made for it: the pixels and the Exif are
        as they were."""
        _needs_jpegtran(self)
        from PIL import Image
        exif = Image.Exif()
        exif[0x0112] = 6
        jpeg = self._jpeg(exif=exif.tobytes())
        optimised = archive_packer.jpeg_instead(jpeg, self.work, 'page.jpg')
        self.assertEqual(os.path.join(self.work, 'page.jpg'), optimised)
        self.assertLess(os.path.getsize(optimised), os.path.getsize(jpeg))
        self.assertEqual(_pixels(jpeg, 'RGB'), _pixels(optimised, 'RGB'))
        with Image.open(optimised) as written:
            self.assertEqual(6, written.getexif()[0x0112])

    def test_a_jpeg_is_left_where_nothing_is_gained(self):
        """Written with optimised tables already, or with no jpegtran
        to optimise it."""
        for name, path, patch in (
                ('optimised', self._jpeg('done.jpg', optimize=True), None),
                ('no jpegtran', self._jpeg(), unittest.mock.patch.object(
                    jpeg_turn, '_jpegtran', return_value=None))):
            with self.subTest(name), contextlib.ExitStack() as stack:
                if patch is not None:
                    stack.enter_context(patch)
                stack.enter_context(self.assertLogs('mcomix', 'DEBUG'))
                self.assertIsNone(archive_packer.jpeg_instead(
                    path, self.work, 'page.jpg'))
                self.assertEqual([], os.listdir(self.work))

    def test_a_save_optimises_a_jpeg_page_under_its_own_name(self):
        _needs_jpegtran(self)
        jpeg = self._jpeg('photo.JPEG')
        written = archive_packer.write_archive(
            self.archive, [jpeg], [], webp_pages=True,
            page_names={jpeg: 'cover.JPEG'})
        self.assertEqual({jpeg: 'cover.JPEG'}, written)
        with zipfile.ZipFile(self.archive) as packed:
            size = packed.getinfo('cover.JPEG').file_size
        self.assertLess(size, os.path.getsize(jpeg))

    def test_an_animation_too_large_to_hold_stays_a_png(self):
        """Its frames, counted from its acTL chunk, would take more
        than a sixteenth of the memory, decoded all at once."""
        png, frames = self._apng()
        self.enterContext(unittest.mock.patch.object(
            tools, 'physical_memory',
            return_value=archive_packer._webp_cost(240, 320, 2) * 16))
        with self.assertLogs('mcomix', 'DEBUG') as logs:
            self.assertIsNone(archive_packer.webp_instead(
                png, self.work, 'page.webp'))
        self.assertIn('its 3 frames would take too much memory',
                      '\n'.join(logs.output))
        self.assertEqual([], os.listdir(self.work))

    def _png_of_gamma(self, name, gamma):
        """A drawing at <name> with a gAMA chunk of <gamma>, in
        hundred-thousandths, before its image data; its path."""
        import zlib
        path = self._png(name)
        with open(path, 'rb') as file:
            data = file.read()
        chunk = b'gAMA' + gamma.to_bytes(4, 'big')
        gama = (4).to_bytes(4, 'big') + chunk + \
            zlib.crc32(chunk).to_bytes(4, 'big')
        with open(path, 'wb') as file:
            file.write(data[:33] + gama + data[33:])
        return path

    def _kept_because(self, path):
        """What webp_instead() says of keeping <path>, which it keeps."""
        with self.assertLogs('mcomix', 'DEBUG') as logs:
            log.debug('-')
            self.assertIsNone(archive_packer.webp_instead(
                path, self.work, 'page.webp'))
        return '\n'.join(line for line in logs.output if 'Kept' in line)

    def test_a_png_of_srgb_gamma_becomes_a_webp(self):
        """sRGB's gamma, 1/2.2, is what a WebP is shown with anyway."""
        png = self._png_of_gamma('srgb.png', 45455)
        self.assertIsNotNone(archive_packer.webp_instead(
            png, self.work, 'page.webp'))

    def test_exif_goes_along(self):
        from PIL import Image
        exif = Image.Exif()
        exif[0x0112] = 6
        png = self._png()
        with Image.open(png) as picture:
            picture.save(png, exif=exif.tobytes())
        webp = archive_packer.webp_instead(png, self.work, 'page.webp')
        with Image.open(webp) as written:
            self.assertEqual(6, written.getexif()[0x0112])

    def test_a_picture_as_wide_as_a_webp_can_be_is_not_too_wide(self):
        from PIL import Image
        wide = os.path.join(self.tmp_dir, 'wide.png')
        Image.effect_noise((archive_packer._WEBP_MAX_SIDE, 2), 64) \
            .save(wide)
        with self.assertLogs('mcomix', 'DEBUG') as logs:
            log.debug('-')
            archive_packer.webp_instead(wide, self.work, 'page.webp')
        self.assertNotIn('either way', '\n'.join(logs.output))

    def test_the_memory_an_animation_may_take_is_a_share(self):
        """An animation that takes a sixteenth of the memory, and not
        more, is made a WebP; a still picture is not counted at all,
        and nor is an animation of two frames let off."""
        png, frames = self._apng()
        memory = self.enterContext(unittest.mock.patch.object(
            tools, 'physical_memory',
            return_value=archive_packer._webp_cost(240, 320, 3)
            * tools.THREAD_MEMORY_SHARE))
        self.assertIsNotNone(archive_packer.webp_instead(
            png, self.work, 'page.webp'))
        memory.return_value = 1
        self.assertIsNotNone(archive_packer.webp_instead(
            self._png(), self.work, 'still.webp'))
        two = os.path.join(self.tmp_dir, 'two.png')
        frames[0].save(two, save_all=True, append_images=frames[1:2])
        said = self._kept_because(two)
        self.assertIn('as a PNG: its 2 frames would take too much memory',
                      said)
        gif = os.path.join(self.tmp_dir, 'two.gif')
        frames[0].save(gif, save_all=True, append_images=frames[1:2])
        self.assertIn('as a GIF: its 2 frames', self._kept_because(gif))

    def test_what_optimising_a_jpeg_costs_is_counted_from_its_size(self):
        """Read from its header, and nothing for a picture that is no
        JPEG under a JPEG's name, a broken one, or one of another
        name."""
        from PIL import Image
        self.enterContext(unittest.mock.patch.object(
            archive_packer, '_optimises_jpegs', return_value=True))
        jpeg = self._jpeg()
        with Image.open(jpeg) as picture:
            width, height = picture.size
        self.assertEqual(width * height * archive_packer._JPEG_BYTES_PER_PIXEL,
                         archive_packer.webp_cost(jpeg))
        bitmap = os.path.join(self.tmp_dir, 'bitmap.jpg')
        Image.new('RGB', (32, 32)).save(bitmap, 'BMP')
        broken = os.path.join(self.tmp_dir, 'broken.jpg')
        with open(broken, 'wb') as file:
            file.write(b'\xff\xd8 and nothing more')
        text = os.path.join(self.tmp_dir, 'notes.txt')
        with open(text, 'w') as file:
            file.write('page one')
        for path in (bitmap, broken, text):
            with self.subTest(os.path.basename(path)):
                self.assertEqual(0, archive_packer.webp_cost(path))

    def test_what_a_webp_cannot_hold_stays_a_png(self):
        from PIL import Image
        deep = os.path.join(self.tmp_dir, 'deep.png')
        Image.new('I;16', (64, 64), 300).save(deep)
        gamma = self._png_of_gamma('gamma.png', 100000)
        # An APNG whose own picture is shown only where APNG is not.
        animated = os.path.join(self.tmp_dir, 'animated.png')
        frames = [Image.new('RGB', (32, 32), colour)
                  for colour in ('green', 'red', 'blue')]
        frames[0].save(animated, save_all=True, append_images=frames[1:],
                       default_image=True)
        jpeg = os.path.join(self.tmp_dir, 'page.jpg')
        Image.new('RGB', (32, 32), 'white').save(jpeg)
        tall = os.path.join(self.tmp_dir, 'tall.png')
        Image.new('L', (8, 16384), 255).save(tall)
        # Each says why, for a reader who asked for WebP pages and
        # found PNGs; a page that is no PNG is not one asked about.
        for path, reason in ((deep, '16 bits a channel'),
                             (gamma, "gamma, 1.0, is not sRGB's"),
                             (animated, 'no frame of its animation'),
                             (tall, '8x16384 pixels'),
                             (jpeg, None)):
            with self.subTest(os.path.basename(path)), \
                    self.assertLogs('mcomix', 'DEBUG') as logs:
                log.debug('-')
                self.assertIsNone(archive_packer.webp_instead(
                    path, self.work, 'page.webp'))
            said = [line for line in logs.output[1:] if 'Kept' in line]
            if reason is None:
                self.assertEqual([], said)
            else:
                self.assertEqual(1, len(said), logs.output)
                self.assertIn(path, said[0])
                self.assertIn(reason, said[0])
        self.assertEqual([], os.listdir(self.work))

    def test_a_webp_no_smaller_or_not_the_same_is_not_kept(self):
        from PIL import Image
        save = Image.Image.save

        def larger(picture, target, *args, **options):
            save(picture, target, *args, **options)
            with open(target, 'ab') as file:
                file.write(bytes(100000))

        def lossy(picture, target, *args, **options):
            options.update(lossless=False, quality=10)
            save(picture, target, *args, **options)

        # Noise, which a PNG cannot make smaller and a lossy WebP can:
        # each case is refused for its own reason.
        noise = os.path.join(self.tmp_dir, 'noise.png')
        Image.frombytes('RGB', (64, 64), os.urandom(64 * 64 * 3)).save(noise)
        for wrong, png in ((larger, self._png()), (lossy, noise)):
            with self.subTest(wrong.__name__), \
                    unittest.mock.patch.object(Image.Image, 'save', wrong):
                self.assertIsNone(archive_packer.webp_instead(
                    png, self.work, 'page.webp'))
                self.assertEqual([], os.listdir(self.work))

    def test_a_save_writes_the_png_pages_as_webps_and_says_so(self):
        drawing = self._png('drawing.png')
        pages = [self.pages[0], drawing, self.pages[2]]
        written = archive_packer.write_archive(
            self.archive, pages, [], webp_pages=True)
        self.assertEqual({pages[0]: '1 - packed.jpg',
                          drawing: '2 - packed.webp',
                          pages[2]: '3 - packed.webp'}, written)
        with zipfile.ZipFile(self.archive) as packed:
            names = packed.namelist()
            webp = os.path.join(self.tmp_dir, 'out.webp')
            with open(webp, 'wb') as file:
                file.write(packed.read('2 - packed.webp'))
            info = ElementTree.fromstring(packed.read('ComicInfo.xml'))
            size = packed.getinfo('2 - packed.webp').file_size
        self.assertEqual(['1 - packed.jpg', '2 - packed.webp',
                          '3 - packed.webp', 'ComicInfo.xml'], names)
        self.assertEqual(_pixels(drawing), _pixels(webp))
        # The size the ComicInfo.xml gives is the WebP's, not the PNG's.
        page = info.find('Pages').findall('Page')[1]
        self.assertEqual(str(size), page.get('ImageSize'))
        self.assertEqual(['packed.cbz'], os.listdir(self.directory))

    def test_without_the_option_a_png_stays_a_png(self):
        written = archive_packer.write_archive(self.archive, self.pages, [])
        self.assertEqual('3 - packed.png', written[self.pages[2]])

    def test_a_name_the_reader_gave_a_page_ends_in_webp(self):
        written = archive_packer.write_archive(
            self.archive, self.pages, [], webp_pages=True,
            page_names={self.pages[2]: 'cover.png'})
        self.assertEqual('cover.webp', written[self.pages[2]])

    def test_the_webps_are_made_at_once(self):
        """Two pages are let through only together: one at a time, the
        first would wait for the second until the barrier gave up."""
        barrier = threading.Barrier(2, timeout=10)
        made = archive_packer.webp_instead

        def together(*args):
            barrier.wait()
            return made(*args)

        pages = [self._png('a.png'), self._png('b.png')]
        with unittest.mock.patch.object(archive_packer, 'webp_instead',
                                        together), \
                unittest.mock.patch.object(archive_packer, 'webp_threads',
                                           return_value=2):
            written = archive_packer.write_archive(
                self.archive, pages, [], webp_pages=True)
        self.assertEqual(['1 - packed.webp', '2 - packed.webp'],
                         sorted(written.values()))

    def test_the_largest_page_is_made_first_and_each_counts_as_a_file(self):
        """The rough count while the WebPs are made: each page twice,
        once for its WebP, and every other file once.  How many are
        written by then is a race between the pool and the packer."""
        from PIL import Image
        small, large = (os.path.join(self.tmp_dir, name)
                        for name in ('small.png', 'large.png'))
        Image.new('RGB', (20, 20), 'red').save(small)
        Image.new('RGB', (200, 200), 'red').save(large)
        comment = os.path.join(self.tmp_dir, 'comment.txt')
        with open(comment, 'w') as file:
            file.write('a comment')
        packer = archive_packer.Packer([small, large], [comment],
                                       self.archive, 'packed',
                                       webp_pages=True)
        made = archive_packer.webp_instead
        seen = []

        def counted(path, *args):
            seen.append((os.path.basename(path), packer.progress()[1]))
            return made(path, *args)

        self.enterContext(unittest.mock.patch.object(
            archive_packer, 'webp_instead', counted))
        self.enterContext(unittest.mock.patch.object(
            archive_packer, 'webp_threads', return_value=1))
        packer.pack()
        self.assertTrue(packer.wait())
        self.assertEqual([('large.png', 5), ('small.png', 5)], seen)

    def test_a_webp_animation_is_compared_frame_by_frame(self):
        """What _webp_animation() answers with tells a WebP of other
        frames, frame times or plays from the one it wrote."""
        from PIL import Image
        png, frames = self._apng(loop=2)
        target = os.path.join(self.work, 'page.webp')
        with Image.open(png) as picture:
            same = archive_packer._webp_animation(picture, target, {})
        with Image.open(target) as webp:
            self.assertTrue(same(webp))
        durations = [100, 33, 250]
        for name, changed in (
                ('fewer frames', dict(images=frames[:2],
                                      duration=durations[:2])),
                ('plays forever', dict(loop=0)),
                ('another time', dict(duration=[100, 34, 250])),
                ('another frame', dict(images=[frames[0], frames[2],
                                               frames[1]]))):
            options = dict(images=frames, duration=durations, loop=2)
            options.update(changed)
            images = options.pop('images')
            other = os.path.join(self.work, 'other.webp')
            images[0].save(other, 'WEBP', save_all=True,
                           append_images=images[1:], lossless=True,
                           **options)
            with self.subTest(name), Image.open(other) as webp:
                self.assertFalse(same(webp))

    def test_a_frame_given_no_time_is_given_none_as_a_webp(self):
        from PIL import Image
        webp = archive_packer.webp_instead(
            get_testfile_path('images', 'no-delay.gif'), self.work,
            'page.webp')
        with Image.open(webp) as written:
            times = []
            for index in range(written.n_frames):
                written.seek(index)
                written.load()
                times.append(written.info.get('duration'))
        self.assertEqual([0] * 4, times)

    def test_what_a_webp_costs_is_its_bytes_a_pixel_and_a_frame(self):
        """A still picture 32 bytes a pixel, each frame after the
        first 4 more."""
        self.assertEqual(10 * 20 * 32, archive_packer._webp_cost(10, 20, 1))
        self.assertEqual(10 * 20 * (32 + 2 * 4),
                         archive_packer._webp_cost(10, 20, 3))

    def test_a_still_png_counts_as_one_frame(self):
        self.assertEqual(archive_packer._webp_cost(240, 320, 1),
                         archive_packer.webp_cost(self._png()))

    def _processors(self, count):
        """Have the machine seem to have <count> processors."""
        for name in ('cpu_count', 'process_cpu_count'):
            self.enterContext(unittest.mock.patch(
                'os.' + name, create=True, return_value=count))
        self.enterContext(unittest.mock.patch(
            'os.sched_getaffinity', create=True,
            return_value=set(range(count))))

    def test_a_thread_for_each_processor_and_no_more_than_pages(self):
        """However large the pages: the memory is the budget's to
        share out, page by page."""
        pages = [self._png(size=(1000, 1000))] * 5
        self._processors(64)
        self.assertEqual(5, archive_packer.webp_threads(pages))
        self._processors(2)
        self.assertEqual(2, archive_packer.webp_threads(pages))

    def test_as_many_pages_at_once_as_fit_in_the_memory_share(self):
        """Three pages' cost fits in the share: three are made at once,
        never a fourth beside them.  A fourth let through would wait at
        the barrier for two more, and be counted."""
        pages = [self._png('%d.png' % number, size=(40, 30))
                 for number in range(6)]
        cost = archive_packer.webp_cost(pages[0])
        self.enterContext(unittest.mock.patch.object(
            archive_packer.tools, 'physical_memory',
            return_value=3 * cost * archive_packer._WEBP_MEMORY_SHARE))
        self.enterContext(unittest.mock.patch.object(
            archive_packer, 'webp_threads', return_value=6))
        barrier = threading.Barrier(3, timeout=10)
        lock = threading.Lock()
        at_once = [0, 0]
        made = archive_packer.webp_instead

        def counted(*args):
            with lock:
                at_once[0] += 1
                at_once[1] = max(at_once)
            barrier.wait()
            try:
                return made(*args)
            finally:
                with lock:
                    at_once[0] -= 1

        self.enterContext(unittest.mock.patch.object(
            archive_packer, 'webp_instead', counted))
        written = archive_packer.write_archive(
            self.archive, pages, [], webp_pages=True)
        self.assertEqual(3, at_once[1])
        self.assertEqual(6, len([name for name in written.values()
                                 if name.endswith('.webp')]))

    def test_a_page_larger_than_the_share_is_made_alone(self):
        budget = archive_packer._MemoryBudget()
        stop = threading.Event()
        self.enterContext(unittest.mock.patch.object(
            archive_packer.tools, 'physical_memory',
            return_value=archive_packer._WEBP_MEMORY_SHARE * 100))
        with budget.held(1000, stop) as held:
            self.assertTrue(held, 'nothing else held, it goes ahead')
            waited = []

            def other():
                with budget.held(1, stop) as held:
                    waited.append(held)

            thread = threading.Thread(target=other)
            thread.start()
            thread.join(0.2)
            self.assertTrue(thread.is_alive(), 'a page went beside it')
            stop.set()
            thread.join(10)
        self.assertEqual([False], waited, 'a stop did not end the wait')

    def test_a_save_stopped_while_the_webps_are_made_leaves_nothing(self):
        go_on = threading.Event()
        self.addCleanup(go_on.set)
        made = archive_packer.webp_instead

        def held(*args):
            go_on.wait(10)
            return made(*args)

        def stop(packer):
            packer.stop()
            go_on.set()

        with unittest.mock.patch.object(archive_packer, 'webp_instead', held):
            with self.assertRaises(archive_packer.Cancelled):
                archive_packer.write_archive(
                    self.archive, [self._png()], [], webp_pages=True,
                    waiting=stop)
        self.assertEqual([], os.listdir(self.directory))

    def test_the_progress_counts_the_webps_as_well(self):
        packer = archive_packer.Packer(self.pages, [], self.archive, 'Comic',
                                       webp_pages=True)
        packer.pack()
        self.assertTrue(packer.wait())
        # Three made, three written.
        self.assertEqual((6, 6), packer.progress())


# vim: expandtab:sw=4:ts=4

"""The ComicInfo.xml MComix writes into the archives it saves.

Two fields go in it, PageCount and Pages, because those are the two that
describe the file rather than the comic.  An archive that already
carries one keeps it untouched unless the pages it counts are no longer
the pages being written.
"""

import os
import tempfile
import xml.etree.ElementTree as ElementTree
import zipfile

from . import MComixTest, get_testfile_path, sample_pages

from mcomix import archive_tools
from mcomix import comicinfo


class ForPagesTest(MComixTest):

    """What for_pages() writes, and when it writes nothing."""

    def setUp(self):
        super().setUp()
        self.pages = sample_pages()

    def _written(self, existing=None):
        """The root element for_pages() produces, or None."""
        document = comicinfo.for_pages(self.pages, existing)
        return None if document is None else ElementTree.fromstring(document)

    def test_a_book_with_no_metadata_gets_a_count_and_its_pages(self):
        root = self._written()
        self.assertEqual('3', root.findtext('PageCount'))
        pages = root.find('Pages').findall('Page')
        self.assertEqual(['0', '1', '2'],
                         [page.get('Image') for page in pages])

    def test_every_page_carries_the_size_it_was_written_at(self):
        pages = self._written().find('Pages').findall('Page')
        for page, path in zip(pages, self.pages):
            with self.subTest(page=page.get('Image')):
                self.assertEqual(str(os.path.getsize(path)),
                                 page.get('ImageSize'))
                self.assertTrue(int(page.get('ImageWidth')) > 0)
                self.assertTrue(int(page.get('ImageHeight')) > 0)

    def test_the_first_page_is_marked_as_the_cover(self):
        pages = self._written().find('Pages').findall('Page')
        self.assertEqual('FrontCover', pages[0].get('Type'))
        self.assertIsNone(pages[1].get('Type'))

    def test_the_document_says_it_is_a_utf_8_xml_file(self):
        document = comicinfo.for_pages(self.pages)
        self.assertTrue(document.startswith(b'<?xml '), document[:40])
        self.assertIn(b"encoding='utf-8'", document[:60])

    def test_the_root_declares_the_two_namespaces_of_the_schema(self):
        document = comicinfo.for_pages(self.pages)
        self.assertIn(b'http://www.w3.org/2001/XMLSchema-instance', document)
        self.assertIn(b'http://www.w3.org/2001/XMLSchema', document)

    def test_one_that_already_counts_these_pages_is_left_alone(self):
        """Everything in it beyond the count is worth more than a rewrite
        that could only guess at it."""
        existing = (b'<ComicInfo><Series>S</Series><PageCount>3</PageCount>'
                    b'</ComicInfo>')
        self.assertIsNone(comicinfo.for_pages(self.pages, existing))

    def test_one_that_says_nothing_about_the_pages_is_left_alone(self):
        """Something wrote it meaning to describe the comic and not the
        file, and no page was added or removed to make it wrong."""
        self.assertIsNone(comicinfo.for_pages(
            self.pages, b'<ComicInfo><Writer>W</Writer></ComicInfo>'))

    def test_a_count_a_deletion_has_invalidated_is_written_again(self):
        root = self._written(b'<ComicInfo><PageCount>7</PageCount></ComicInfo>')
        self.assertEqual('3', root.findtext('PageCount'))

    def test_a_count_that_is_no_number_is_written_again(self):
        root = self._written(
            b'<ComicInfo><PageCount>three</PageCount></ComicInfo>')
        self.assertEqual('3', root.findtext('PageCount'))

    def test_a_page_list_a_deletion_has_invalidated_is_written_again(self):
        """The count and the list can disagree, and a reader may believe
        either of them."""
        root = self._written(
            b'<ComicInfo><PageCount>3</PageCount><Pages>'
            b'<Page Image="0"/><Page Image="1"/></Pages></ComicInfo>')
        self.assertEqual(
            3, len(root.find('Pages').findall('Page')))

    def test_everything_the_rewrite_does_not_describe_is_kept(self):
        root = self._written(
            b'<ComicInfo><Series>Sandman</Series><Number>8</Number>'
            b'<PageCount>7</PageCount></ComicInfo>')
        self.assertEqual('Sandman', root.findtext('Series'))
        self.assertEqual('8', root.findtext('Number'))

    def test_the_count_is_written_in_front_of_the_page_list(self):
        """The schema is a sequence: PageCount comes before Pages in it,
        and a document that carried a list but no count would otherwise
        have the count appended after it."""
        document = comicinfo.for_pages(self.pages, (
            b'<ComicInfo><Pages><Page Image="0"/></Pages></ComicInfo>'))
        self.assertLess(document.index(b'<PageCount>'),
                        document.index(b'<Pages>'))

    def test_a_file_in_an_encoding_python_does_not_know_is_replaced(self):
        """The LookupError came out of saving the archive as well."""
        root = ElementTree.fromstring(comicinfo.for_pages(
            self.pages,
            b'<?xml version="1.0" encoding="x-unknown"?><ComicInfo/>'))
        self.assertEqual(str(len(self.pages)), root.findtext('PageCount'))

    def test_a_file_that_is_not_xml_is_replaced(self):
        root = self._written(b'this was never a ComicInfo.xml')
        self.assertEqual('3', root.findtext('PageCount'))

    def test_a_file_that_is_xml_but_not_a_comicinfo_is_replaced(self):
        root = self._written(b'<package><metadata/></package>')
        self.assertEqual('ComicInfo', root.tag)
        self.assertEqual('3', root.findtext('PageCount'))

    def test_a_page_that_cannot_be_measured_is_still_counted(self):
        """A page is written into the archive whether its header can be
        read or not, so leaving it out of the count would make the count
        the wrong one."""
        broken = os.path.join(self.tmp_dir, 'broken.jpg')
        with open(broken, 'wb') as fp:
            fp.write(b'not a picture')
        self.pages.append(broken)
        root = self._written()
        pages = root.find('Pages').findall('Page')
        self.assertEqual('4', root.findtext('PageCount'))
        self.assertEqual(4, len(pages))
        self.assertIsNone(pages[3].get('ImageWidth'))
        self.assertEqual(str(os.path.getsize(broken)),
                         pages[3].get('ImageSize'))


class CarriedTest(MComixTest):

    """Finding the ComicInfo.xml an archive was already carrying."""

    def test_nothing_is_found_where_the_archive_carried_none(self):
        self.assertIsNone(comicinfo.carried({'/tmp/a': 'cover.jpg'}))

    def test_the_name_is_matched_whatever_case_it_was_written_in(self):
        self.assertEqual(('/tmp/a', 'comicinfo.xml'),
                         comicinfo.carried({'/tmp/a': 'comicinfo.xml'}))

    def test_one_in_a_directory_of_its_own_is_found_where_it_sits(self):
        self.assertEqual(('/tmp/a', 'meta/ComicInfo.xml'),
                         comicinfo.carried({'/tmp/a': 'meta/ComicInfo.xml'}))

    def test_the_one_at_the_root_wins_over_one_further_in(self):
        self.assertEqual(
            ('/tmp/a', 'ComicInfo.xml'),
            comicinfo.carried({'/tmp/b': 'meta/ComicInfo.xml',
                               '/tmp/a': 'ComicInfo.xml'}))
        # By the name in the archive, not where it was unpacked to.
        self.assertEqual(
            ('/tmp/b', 'ComicInfo.xml'),
            comicinfo.carried({'/tmp/a': 'meta/ComicInfo.xml',
                               '/tmp/b': 'ComicInfo.xml'}))


class DescribeTest(MComixTest):

    """What describe() reads out of a ComicInfo.xml for the reader."""

    def _describe(self, document):
        path = os.path.join(self.tmp_dir, 'ComicInfo.xml')
        with open(path, 'wb') as handle:
            handle.write(document if isinstance(document, bytes)
                         else document.encode('utf-8'))
        return comicinfo.describe(path)

    def test_the_fields_come_in_the_order_a_reader_looks_for_them(self):
        self.assertEqual(
            [('Series', 'Night Watch'), ('Number', '3'),
             ('Title', 'The Long Night'), ('Writer', 'A. Writer')],
            self._describe('<ComicInfo><Writer>A. Writer</Writer>'
                           '<Title>The Long Night</Title><Number>3</Number>'
                           '<Series>Night Watch</Series></ComicInfo>'))

    def test_volume_year_artist_and_publisher_are_read_too(self):
        """Other comic readers show them; Properties showed the first
        four alone."""
        self.assertEqual(
            [('Series', 'Night Watch'), ('Volume', '2'), ('Number', '3'),
             ('Year', '1998'), ('Writer', 'A. Writer'),
             ('Penciller', 'B. Artist'), ('Publisher', 'Vertigo')],
            self._describe('<ComicInfo><Publisher>Vertigo</Publisher>'
                           '<Penciller>B. Artist</Penciller>'
                           '<Writer>A. Writer</Writer><Year>1998</Year>'
                           '<Number>3</Number><Volume>2</Volume>'
                           '<Series>Night Watch</Series></ComicInfo>'))

    def test_genre_tags_characters_age_and_summary_come_last(self):
        """What the story is and whom it is for, the summary last since
        it runs longest; an AgeRating of "Unknown", the schema's own
        default, says nothing."""
        self.assertEqual(
            [('Title', 'The Long Night'), ('Genre', 'Crime'),
             ('Tags', 'noir'), ('Characters', 'Ann, Bob'),
             ('AgeRating', 'Teen'), ('Summary', 'A city stays awake.')],
            self._describe('<ComicInfo><Summary>A city stays awake.'
                           '</Summary><AgeRating>Teen</AgeRating>'
                           '<Characters>Ann, Bob</Characters>'
                           '<Tags>noir</Tags><Genre>Crime</Genre>'
                           '<Title>The Long Night</Title></ComicInfo>'))
        self.assertEqual(
            [('Title', 'Dawn')],
            self._describe('<ComicInfo><Title>Dawn</Title>'
                           '<AgeRating>Unknown</AgeRating></ComicInfo>'))

    def test_a_field_that_is_missing_or_blank_is_left_out(self):
        self.assertEqual(
            [('Series', 'Night Watch')],
            self._describe('<ComicInfo><Series> Night Watch </Series>'
                           '<Title>   </Title></ComicInfo>'))

    def test_the_page_list_is_not_something_to_describe(self):
        self.assertEqual([], self._describe(comicinfo.for_pages(
            [get_testfile_path('images', '01-JPG-Indexed.jpg')])))

    def test_a_file_that_is_not_xml_describes_nothing(self):
        self.assertEqual([], self._describe('<ComicInfo><Series>Broken'))

    def test_a_file_in_an_encoding_python_does_not_know_describes_nothing(self):
        """expat hands the declared encoding to Python's codecs, and a
        name they do not know raised LookupError, past the ParseError
        the parsing was guarded for: the properties dialog failed on
        such a book."""
        self.assertEqual([], self._describe(
            b'<?xml version="1.0" encoding="x-unknown"?>'
            b'<ComicInfo><Series>S</Series></ComicInfo>'))

    def test_a_file_in_a_multi_byte_encoding_is_read(self):
        """expat reads UTF-8, UTF-16 and single-byte encodings, and
        refused Shift_JIS and the other encodings of several bytes a
        character with ValueError - out of describe(), on the main
        thread; the fuzzer found it (fuzz/fuzz_comicinfo.py).  Such a
        file is decoded with Python's codec."""
        for encoding, title in (('shift_jis', '進撃'), ('gb2312', '进击'),
                                ('big5', '進擊'), ('euc-kr', '진격'),
                                ('utf-7', 'Night')):
            with self.subTest(encoding):
                document = ('<?xml version="1.0" encoding="%s"?>\n'
                            '<ComicInfo><Title>%s</Title>'
                            '<Manga>YesAndRightToLeft</Manga></ComicInfo>'
                            % (encoding, title)).encode(encoding)
                self.assertEqual([('Title', title)], self._describe(document))
                self.assertTrue(comicinfo.reads_right_to_left(
                    os.path.join(self.tmp_dir, 'ComicInfo.xml')))

    def test_a_file_its_declared_codec_does_not_decode_describes_nothing(self):
        self.assertEqual([], self._describe(
            b'<?xml version="1.0" encoding="shift_jis"?>\n'
            b'<ComicInfo><Title>\x82</Title></ComicInfo>'))

    def test_a_document_that_is_not_a_comicinfo_describes_nothing(self):
        self.assertEqual([], self._describe('<Book><Series>Other</Series></Book>'))

    def test_a_file_that_cannot_be_read_describes_nothing(self):
        self.assertEqual([], comicinfo.describe(
            os.path.join(self.tmp_dir, 'missing.xml')))

    def test_a_file_too_large_to_be_metadata_is_not_read(self):
        document = b'<ComicInfo><Series>Night Watch</Series></ComicInfo>'

        def padded(size):
            # A comment that makes the file <size> bytes long.
            filler = size - len(document) - len(b'<!---->')
            return document[:-len(b'</ComicInfo>')] + b'<!--' \
                + b'x' * filler + b'--></ComicInfo>'

        self.assertEqual([], self._describe(padded(comicinfo.LARGEST + 1)))
        self.assertEqual(self._describe(document),
                         self._describe(padded(comicinfo.LARGEST)))


class ChaptersTest(MComixTest):

    """The chapters chapters() finds in a ComicInfo.xml's page list."""

    def _chapters(self, document, page_count=4):
        path = os.path.join(self.tmp_dir, 'ComicInfo.xml')
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(document)
        return comicinfo.chapters(path, page_count)

    def test_bookmarks_name_chapters_on_pages_counted_from_one(self):
        self.assertEqual(
            [('Prologue', 1), ('The Night', 3)],
            self._chapters(
                '<ComicInfo><PageCount>4</PageCount><Pages>'
                '<Page Image="2" Bookmark=" The \n Night "/>'
                '<Page Image="0" Bookmark="Prologue" Type="FrontCover"/>'
                '<Page Image="1"/><Page Image="3" Bookmark=""/>'
                '</Pages></ComicInfo>'))

    def test_the_page_entries_count_where_there_is_no_page_count(self):
        document = ('<ComicInfo><Pages><Page Image="0"/><Page Image="1"'
                    ' Bookmark="Two"/>%s</Pages></ComicInfo>')
        self.assertEqual([('Two', 2)], self._chapters(
            document % '<Page Image="2"/><Page Image="3"/>'))
        self.assertEqual([], self._chapters(document % ''))

    def test_a_file_written_for_other_pages_names_none(self):
        """Image is a position, and on another set of pages it is the
        position of another page."""
        self.assertEqual([], self._chapters(
            '<ComicInfo><PageCount>5</PageCount><Pages>'
            '<Page Image="2" Bookmark="Three"/></Pages></ComicInfo>'))

    def test_entries_past_the_book_or_without_a_position_are_left(self):
        self.assertEqual([('One', 1)], self._chapters(
            '<ComicInfo><PageCount>4</PageCount><Pages>'
            '<Page Image="0" Bookmark="One"/><Page Image="9" Bookmark="Far"/>'
            '<Page Image="-1" Bookmark="Before"/><Page Bookmark="Nowhere"/>'
            '<Page Image="x" Bookmark="Odd"/></Pages></ComicInfo>'))

    def test_the_chapters_come_in_the_order_of_their_pages(self):
        """Whatever order the entries are in, an entry the file got
        wrong among them, and up to the last page."""
        self.assertEqual(
            [('Zed', 1), ('Bee', 2), ('Ant', 4)], self._chapters(
                '<ComicInfo><PageCount>4</PageCount><Pages>'
                '<Page Image="3" Bookmark="Ant"/><Page Bookmark="Nowhere"/>'
                '<Page Image="1" Bookmark="Bee"/>'
                '<Page Image="4" Bookmark="Past"/>'
                '<Page Image="0" Bookmark="Zed"/></Pages></ComicInfo>'))

    def test_no_file_no_list_or_no_comicinfo_names_none(self):
        self.assertEqual([], self._chapters('<ComicInfo/>'))
        self.assertEqual([], self._chapters('<Other><Pages><Page Image="0"'
                                            ' Bookmark="A"/></Pages></Other>'))
        self.assertEqual([], self._chapters('not xml'))
        self.assertEqual([], comicinfo.chapters(
            os.path.join(self.tmp_dir, 'missing.xml'), 4))


class RightToLeftTest(MComixTest):

    """reads_right_to_left() takes only Manga YesAndRightToLeft for a
    comic read right to left."""

    def test_only_yes_and_right_to_left_says_so(self):
        path = os.path.join(self.tmp_dir, 'ComicInfo.xml')
        for manga, expected in (('YesAndRightToLeft', True),
                                (' YesAndRightToLeft\n', True),
                                ('Yes', False), ('No', False), (None, False)):
            with self.subTest(manga=manga):
                with open(path, 'w', encoding='utf-8') as handle:
                    handle.write('<ComicInfo><Title>T</Title>%s</ComicInfo>'
                                 % ('' if manga is None else
                                    '<Manga>%s</Manga>' % manga))
                self.assertIs(expected, comicinfo.reads_right_to_left(path))
        self.assertFalse(comicinfo.reads_right_to_left(
            os.path.join(self.tmp_dir, 'missing.xml')))


class OfBookTest(MComixTest):

    """of_book(), the ComicInfo.xml of what an ebook says of itself."""

    def _of_book(self, **fields):
        given = {'title': None, 'year': None, 'writers': (),
                 'publisher': None, 'right_to_left': False}
        document = comicinfo.of_book(**(given | fields))
        return None if document is None else ElementTree.fromstring(document)

    def test_the_fields_in_the_schema_order(self):
        root = self._of_book(title='Night Watch', year='1998',
                             writers=('Ann', 'Bob'), publisher='House',
                             right_to_left=True)
        self.assertEqual([('Title', 'Night Watch'), ('Year', '1998'),
                          ('Writer', 'Ann, Bob'), ('Publisher', 'House'),
                          ('Manga', 'YesAndRightToLeft')],
                         [(element.tag, element.text) for element in root])

    def test_the_document_says_it_is_a_utf_8_xml_file(self):
        document = comicinfo.of_book('Ünter', None, (), None, False)
        self.assertTrue(document.startswith(b"<?xml version='1.0' "
                                            b"encoding='utf-8'?>"))
        self.assertIn('Ünter'.encode('utf-8'), document)

    def test_a_year_that_is_no_number_is_left_out(self):
        root = self._of_book(title='T', year='1998-04')
        self.assertEqual(['Title'], [element.tag for element in root])

    def test_a_book_that_says_nothing_has_none(self):
        self.assertIsNone(self._of_book())
        self.assertIsNone(self._of_book(title='', publisher='', year='',
                                        bookmarks=[(0, 'Past the book')]))

    def test_the_chapters_go_in_the_page_list_with_the_count(self):
        root = self._of_book(page_count=3, bookmarks=[
            (0, 'Prologue'), (2, ' The \n Night '), (1, '  '), (3, 'Past'),
            (-1, 'Before')])
        self.assertEqual(['PageCount', 'Pages'],
                         [element.tag for element in root])
        self.assertEqual('3', root.findtext('PageCount'))
        self.assertEqual([{'Image': '0', 'Bookmark': 'Prologue'},
                          {'Image': '2', 'Bookmark': 'The Night'}],
                         [page.attrib for page in root.find('Pages')])

    def test_what_it_writes_names_the_same_chapters(self):
        path = os.path.join(self.tmp_dir, 'ComicInfo.xml')
        with open(path, 'wb') as handle:
            handle.write(comicinfo.of_book(
                None, None, (), None, False, 4, [(0, 'One'), (2, 'Three')]))
        self.assertEqual([('One', 1), ('Three', 3)],
                         comicinfo.chapters(path, 4))


class SampleComicTest(MComixTest):

    """test/files/pepper-and-carrot, the one book with real pages.

    It is Pepper&Carrot, licensed CC BY 4.0, so it may only be kept with
    its attribution: the README beside it and the ComicInfo.xml inside it
    both have to go on naming the author and the licence.
    """

    DIRECTORY = get_testfile_path('pepper-and-carrot')
    BOOK = os.path.join(DIRECTORY, 'Pepper-and-Carrot_E01_The-Potion-of-Flight.cbz')

    def test_the_book_has_its_four_pages(self):
        _mime, pages, _size = archive_tools.get_archive_info(self.BOOK)
        self.assertEqual(4, pages)

    def test_its_comicinfo_describes_the_episode(self):
        with tempfile.TemporaryDirectory() as directory:
            with zipfile.ZipFile(self.BOOK) as archive:
                path = archive.extract(comicinfo.NAME, directory)
            self.assertEqual([('Series', 'Pepper&Carrot'), ('Number', '1'),
                              ('Title', 'The Potion of Flight'),
                              ('Year', '2014'), ('Writer', 'David Revoy'),
                              ('Penciller', 'David Revoy')],
                             comicinfo.describe(path))
            with open(path, encoding='utf-8') as fp:
                document = fp.read()
        self.assertIn('Creative Commons Attribution 4.0', document)

    def test_the_readme_attributes_it(self):
        with open(os.path.join(self.DIRECTORY, 'README.md'),
                  encoding='utf-8') as fp:
            readme = fp.read()
        for required in ('David Revoy', 'CC BY 4.0',
                         'https://creativecommons.org/licenses/by/4.0/',
                         'https://www.peppercarrot.com',
                         'Changes made for MComix'):
            with self.subTest(required=required):
                self.assertIn(required, readme)

# vim: expandtab:sw=4:ts=4

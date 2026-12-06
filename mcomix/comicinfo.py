"""comicinfo.py - The ComicInfo.xml a comic archive carries.

ComicInfo.xml is the metadata file at the root of a comic archive, and
the one thing every reader of them agrees on.  MComix does not take the
pages or their order from it - those are the archive's own business -
but it reads a few of its fields to tell the reader which comic a book
is, and it writes one into the archives it saves, because an archive
saved without one has lost whatever the archive it was made from had to
say about itself, and because the page sizes in it are what lets another
reader lay a book out before it has decoded anything.

Two fields are written here, PageCount and Pages, and they are the two
that describe the file rather than the work.  The rest of the format -
the series, the writer, the year the issue came out - is about the comic,
which is not something MComix knows and not something it should guess at.
An archive that came with those fields keeps every one of them: the file
is carried through as it is, and rewritten only where a page added or
removed has made its count untrue.
"""

import os
import re
import xml.etree.ElementTree as ElementTree

from mcomix import image_tools

from collections.abc import Mapping, Sequence

#: What the file is called, and where a reader looks for it.
NAME = 'ComicInfo.xml'

#: The fields describe() reads, in the order a reader looks for them:
#: which series, which volume and issue of it, what this one is called
#: and when it came out, who wrote and drew it, and who published it;
#: then what kind of story it is, who is in it, whom it is for, and,
#: last since it runs longest, what happens in it.
DESCRIBED = ('Series', 'Volume', 'Number', 'Title', 'Year', 'Writer',
             'Penciller', 'Publisher', 'Genre', 'Tags', 'Characters',
             'AgeRating', 'Summary')

#: What the schema writes in a field nobody filled in: AgeRating is
#: "Unknown" unless set, and says nothing then.
_UNSET = {'AgeRating': 'Unknown'}

#: The most describe() reads, in bytes.  A ComicInfo.xml runs to a few
#: kilobytes even with the page list of a long book; a file far larger
#: than that is not metadata, and parsing it on the main thread would
#: hold the window up.
LARGEST = 1024 * 1024

#: The Type a reader expects to find on the first page of a book, which
#: is what it shows as the cover.
_FRONT_COVER = 'FrontCover'

#: The two namespaces the schema declares.  Every writer of these files
#: puts them on the root element whether or not anything uses them, and
#: some readers are unhappy without them.
_NAMESPACES = {
    'xmlns:xsi': 'http://www.w3.org/2001/XMLSchema-instance',
    'xmlns:xsd': 'http://www.w3.org/2001/XMLSchema',
}


def of_book(title: str | None, year: str | None, writers: Sequence[str],
            publisher: str | None, right_to_left: bool,
            page_count: int = 0,
            bookmarks: Sequence[tuple[int, str]] = ()) -> bytes | None:
    """A ComicInfo.xml of what an ebook says of itself: its title, the
    year it came out, its authors and its publisher, whether it reads
    right to left, and the chapters of its table of contents, as
    (page, title) pairs of <page_count> pages counted from zero; None
    where it says none of it.

    The KFX and EPUB handlers list one beside the pages of a book that
    carries no ComicInfo.xml of its own, since MComix reads the file for
    the book's properties, and opens a book whose file says Manga
    YesAndRightToLeft in manga mode.  The fields go in the order the
    schema puts them in.
    """
    root = ElementTree.Element('ComicInfo')
    for element, text in (('Title', title),
                          ('Year', year if year and year.isdigit() else None),
                          ('Writer', ', '.join(writers)),
                          ('Publisher', publisher)):
        if text:
            ElementTree.SubElement(root, element).text = text
    if right_to_left:
        ElementTree.SubElement(root, 'Manga').text = 'YesAndRightToLeft'
    bookmarks = [(page, ' '.join(text.split())) for page, text in bookmarks
                 if 0 <= page < page_count and text.strip()]
    if bookmarks:
        # The count is what tells a reader that the positions are this
        # book's (chapters()).
        ElementTree.SubElement(root, 'PageCount').text = str(page_count)
        pages = ElementTree.SubElement(root, 'Pages')
        for page, text in bookmarks:
            ElementTree.SubElement(pages, 'Page', Image=str(page),
                                   Bookmark=text)
    if not len(root):
        return None
    written: bytes = ElementTree.tostring(root, encoding='utf-8',
                                          xml_declaration=True)
    return written


def carried(carried_files: Mapping[str, str]) -> "tuple[str, str] | None":
    """The (path, archive name) of a ComicInfo.xml among <carried_files>.

    None where the archive carried none.  Matched on the file name,
    without regard to case, wherever in the archive it sat: a file that
    is being carried is carried where it was, and putting one at the
    root because the specification says that is where it belongs would
    leave a second copy rather than move the first.
    """
    for path, name in sorted(carried_files.items(), key=lambda entry: entry[1]):
        if os.path.basename(name).lower() == NAME.lower():
            return path, name
    return None


def reads_right_to_left(path: str) -> bool:
    """Whether the ComicInfo.xml at <path> says its comic is read right
    to left: Manga is YesAndRightToLeft.  Plain Yes says the comic is a
    manga and nothing about its direction, so it is not taken for one;
    a file that cannot be read says nothing either."""
    root = _read(path)
    return root is not None and \
        (root.findtext('Manga') or '').strip() == 'YesAndRightToLeft'


def chapters(path: str, page_count: int) -> list[tuple[str, int]]:
    """The chapters the ComicInfo.xml at <path> names, as (title, page)
    pairs in the order of their pages, pages counted from one.

    A chapter is a Page entry with a Bookmark, as ComicRack writes one
    and other readers show it.  The entries address pages by Image, a
    position in the book counted from zero, so they are believed only
    where the file counts as many pages as the book has: PageCount, or
    failing that the Page entries themselves.  A file that counts
    otherwise was written for another set of pages, and its chapters
    would land on the wrong ones.
    """
    root = _read(path)
    listed = None if root is None else root.find('Pages')
    if root is None or listed is None:
        return []
    entries = listed.findall('Page')
    counted = root.findtext('PageCount')
    try:
        count = int(counted.strip()) if counted is not None else len(entries)
    except ValueError:
        return []
    if count != page_count:
        return []
    found = []
    for entry in entries:
        title = ' '.join((entry.get('Bookmark') or '').split())
        try:
            image = int(entry.get('Image', ''))
        except ValueError:
            continue
        if title and 0 <= image < page_count:
            found.append((image + 1, title))
    # Stable, so that two chapters starting on one page keep their order.
    found.sort(key=lambda chapter: chapter[0])
    return [(title, page) for page, title in found]


def _page_element(number: int, path: str) -> ElementTree.Element:
    """The <Page> entry for the <number>th page, which is at <path>.

    Pages are counted from zero here, which is how the format counts
    them and not how MComix does.  A size that cannot be read is left
    out rather than written as zero: an attribute that is not there says
    "unknown", which is true, where a zero says the page is empty.
    """
    page = ElementTree.Element('Page')
    page.set('Image', str(number))
    try:
        page.set('ImageSize', str(os.path.getsize(path)))
    except OSError:
        pass
    width, height = image_tools.get_image_size(path)
    if width and height:
        page.set('ImageWidth', str(width))
        page.set('ImageHeight', str(height))
    if number == 0:
        page.set('Type', _FRONT_COVER)
    return page


def _describes(root: ElementTree.Element, page_count: int) -> bool:
    """Whether <root> already counts <page_count> pages.

    Both places it can say so have to agree with the book being written,
    since a reader may believe either.  A file that names no count at
    all describes any number of pages and is left alone: something wrote
    it meaning to say nothing about the pages.
    """
    counted = root.findtext('PageCount')
    if counted is not None:
        try:
            if int(counted.strip()) != page_count:
                return False
        except ValueError:
            return False
    listed = root.find('Pages')
    return listed is None or len(listed.findall('Page')) == page_count


#: The encoding an XML declaration names.
_DECLARED_ENCODING = re.compile(
    rb'\s*<\?xml\s[^>]*?encoding\s*=\s*["\']([A-Za-z0-9._-]+)["\'][^>]*\?>')


def _fromstring(document: bytes) -> ElementTree.Element:
    """The root of the XML <document>, in whatever encoding it declares.

    expat reads UTF-8, UTF-16 and the single-byte encodings, and refuses
    one of several bytes a character - Shift_JIS, GB2312, Big5, EUC-JP,
    UTF-7 - with "multi-byte encodings are not supported".  Such a
    document is decoded with Python's codec of that name, and its text
    parsed without the declaration.
    """
    try:
        return ElementTree.fromstring(document)
    except ValueError:
        declared = _DECLARED_ENCODING.match(document)
        if declared is None:
            raise
        text = document[declared.end():].decode(declared.group(1).decode('ascii'))
        return ElementTree.fromstring(text)


def _parse(existing: bytes) -> "ElementTree.Element | None":
    """The root of <existing>, or None if it is not a ComicInfo.xml.

    Anything that does not parse, or that parses into some other
    document, is not something to edit in place: it is replaced, since
    whatever it was, it was not saying how many pages the book has.
    """
    try:
        root = _fromstring(existing)
    except (ElementTree.ParseError, LookupError, ValueError):
        # LookupError: the document declares an encoding Python's codecs
        # have no name for, which expat hands on rather than refusing.
        # ValueError: one whose codec does not decode it
        # (UnicodeDecodeError), or one expat refuses with nothing
        # declared.
        return None
    return root if root.tag == 'ComicInfo' else None


def _read(path: str) -> "ElementTree.Element | None":
    """The root of the ComicInfo.xml at <path>, or None for a file that
    cannot be read, is larger than LARGEST or is not a ComicInfo.xml."""
    try:
        with open(path, 'rb') as handle:
            document = handle.read(LARGEST + 1)
    except OSError:
        return None
    if len(document) > LARGEST:
        return None
    return _parse(document)


def describe(path: str) -> list[tuple[str, str]]:
    """What the ComicInfo.xml at <path> says about the comic.

    (field, text) pairs for those of the DESCRIBED fields it fills in, in
    that order.  A field that is missing or blank is left out, and a file
    that cannot be read, is larger than LARGEST or is not a ComicInfo
    describes nothing.  The file comes out of an archive and is not to be
    trusted: ElementTree fetches no external entities, and expat 2.4.1
    and later refuse the entity expansions that would blow a small file
    up in memory.
    """
    root = _read(path)
    if root is None:
        return []
    described = []
    for field in DESCRIBED:
        text = (root.findtext(field) or '').strip()
        if text and text != _UNSET.get(field):
            described.append((field, text))
    return described


def for_pages(image_files: Sequence[str],
              existing: "bytes | None" = None) -> "bytes | None":
    """The ComicInfo.xml an archive of <image_files> should hold.

    <existing> is what the archive being replaced carried under that
    name, or None where it carried nothing.  The answer is None where
    there is nothing to write: an existing file that already counts
    these pages is left exactly as it is, because everything it holds
    beyond the count - which page is the cover, which carries a
    bookmark, who drew it - is worth more than a rewrite that could only
    guess at it.

    Where the count no longer holds, PageCount and Pages are written
    again from the pages actually being saved and every other element is
    kept where it was.  The per-page entries cannot be kept: they are
    addressed by position, and nothing here can say which of the pages
    that are left is the one an entry was written for.
    """
    root = None if existing is None else _parse(existing)
    if root is not None and _describes(root, len(image_files)):
        return None
    if root is None:
        root = ElementTree.Element('ComicInfo')
    for name, value in _NAMESPACES.items():
        root.set(name, value)

    pages = root.find('Pages')
    count = root.find('PageCount')
    if count is None:
        count = ElementTree.Element('PageCount')
        # The schema is a sequence, and PageCount comes before Pages in
        # it, so appending both to a document that had neither puts them
        # in the right order and one that already has a Pages needs the
        # count put in front of it.
        if pages is None:
            root.append(count)
        else:
            root.insert(list(root).index(pages), count)
    count.text = str(len(image_files))

    if pages is None:
        # Pages is the last element of the sequence, so the end of the
        # document is where it belongs.
        pages = ElementTree.SubElement(root, 'Pages')
    else:
        pages.clear()
    pages.extend(_page_element(number, path)
                 for number, path in enumerate(image_files))

    ElementTree.indent(root)
    # tostring() is overloaded on the encoding and typed as returning
    # Any for the one that gives bytes back, which naming the type here
    # pins down without a cast.
    document: bytes = ElementTree.tostring(root, encoding='utf-8',
                                           xml_declaration=True)
    return document

# vim: expandtab:sw=4:ts=4

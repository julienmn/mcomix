"""constants.py - Miscellaneous constants."""

import enum
import os

from mcomix import tools

APPNAME = 'MComix'
VERSION = '26.12'
#: The manual: docs/ in the tree, as GitHub Pages publishes it.
MANUAL_URL = 'https://twwn.github.io/mcomix/docs/'

HOME_DIR = tools.get_home_directory()
CONFIG_DIR = tools.get_config_directory()
DATA_DIR = tools.get_data_directory()
CACHE_DIR = tools.get_cache_directory()

BASE_PATH = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
THUMBNAIL_PATH = tools.get_thumbnail_directory()
LIBRARY_DATABASE_PATH = os.path.join(DATA_DIR, 'library.db')
LASTPAGE_DATABASE_PATH = os.path.join(DATA_DIR, 'lastreadpage.db')
LIBRARY_COVERS_PATH = os.path.join(DATA_DIR, 'library_covers')
# The library's covers as last drawn: see Thumbnailer.sized().  Named so
# on Windows too, where the cache is the data directory.
LIBRARY_COVERS_SIZED_PATH = os.path.join(CACHE_DIR, 'library_covers_sized')
PREFERENCE_PATH = os.path.join(CONFIG_DIR, 'preferences.conf')
KEYBINDINGS_CONF_PATH = os.path.join(CONFIG_DIR, 'keybindings.conf')

BOOKMARK_PICKLE_PATH = os.path.join(DATA_DIR, 'bookmarks.pickle')
FILEINFO_PICKLE_PATH = os.path.join(DATA_DIR, 'file.pickle')
# The books the library showed when the open book was picked from it.
LIBRARY_LIST_PATH = os.path.join(DATA_DIR, 'library_list.json')
# Transitional - used if json preferences are (were) absent.
PREFERENCE_PICKLE_PATH = os.path.join(CONFIG_DIR, 'preferences.pickle')


class ZoomMode(enum.IntEnum):
    BEST = 0
    WIDTH = 1
    HEIGHT = 2
    MANUAL = 3
    SIZE = 4


DOUBLE_PAGE_AUTORESIZE_SCALE, DOUBLE_PAGE_AUTORESIZE_SIZE, DOUBLE_PAGE_AUTORESIZE_FIT_SIZE = list(range(3))


class PageAxis(enum.IntEnum):
    WIDTH = 0
    HEIGHT = 1


DISTRIBUTION_AXIS, ALIGNMENT_AXIS = PageAxis.WIDTH, PageAxis.HEIGHT
NORMAL_AXES = (0, 1)
SWAPPED_AXES = (1, 0)
WESTERN_ORIENTATION = (1, 1)
MANGA_ORIENTATION = (-1, 1)
#: The most pages continuous mode stacks at once, however short they are.
CONTINUOUS_MAX_PAGES = 16
#: How wide continuous mode draws its strip, in hundredths of the view's
#: width: to begin with, at the least and the most, and by how much a
#: step of the zoom changes it.
CONTINUOUS_WIDTH_DEFAULT, CONTINUOUS_WIDTH_MIN, CONTINUOUS_WIDTH_MAX = 50, 10, 200
CONTINUOUS_WIDTH_STEP = 10
#: How many of a book's first pages are looked at to tell a book of long
#: strips, which most of them have to be: at least twice as high as wide.
CONTINUOUS_SAMPLE_PAGES = 6
#: How much one step of the reader's zoom enlarges a page, in per cent of
#: the size it stands at: what every MComix took before it was settable,
#: four steps of which double a page.
DEFAULT_ZOOM_STEP = (2 ** 0.25 - 1) * 100
SCROLL_TO_CENTER = -2
SCROLL_TO_START = -3
SCROLL_TO_END = -4
FIRST_INDEX = 0
LAST_INDEX = -1
UNION_INDEX = -2

ANIMATION_DISABLED, ANIMATION_NORMAL = list(range(2))

#: What a left click on the page turns, by where it lands ('click zones'):
#: the whole page forward; the half the book is read from back; the
#: thirds, with the middle one entering or leaving fullscreen.
CLICK_FORWARD, CLICK_HALVES, CLICK_THIRDS = list(range(3))
# The format an edited archive is saved in ('save archive format').
SAVE_ZIP_ONLY, SAVE_KEEP_FORMAT, SAVE_ALL_AS_ZIP = list(range(3))

#: The 'scaling quality' choices Pillow scales with, past the four
#: gdk-pixbuf interpolation types (0-3) the preference holds otherwise.
SCALING_BICUBIC, SCALING_LANCZOS = 4, 5

ZIP, RAR, TAR, GZIP, BZIP2, XZ, PDF, SEVENZIP, LHA, ZIP_EXTERNAL, MOBI, DJVU, KFX, EPUB, TIFF = list(range(15))
NORMAL_CURSOR, GRAB_CURSOR, WAIT_CURSOR, NO_CURSOR = list(range(4))
#: The two collections the library shows that are not rows in its
#: database.  "All books" is not a collection at all - it stands for the
#: whole library, and a book in no collection is in it - and "Recent" is
#: created by the schema itself under an id no other collection can take,
#: since the ids of real ones are assigned by SQLite and start at 1.
COLLECTION_ALL = -1
COLLECTION_RECENT = -2
#: The books a bookmark is in: read from the bookmarks, with no row.
COLLECTION_BOOKMARKS = -3
#: The collections books are listed in without being filed there, so
#: that none can be taken out of one.
COLLECTIONS_LISTED = frozenset((COLLECTION_ALL, COLLECTION_BOOKMARKS))
#: The collections the library makes itself: not renamed, removed or
#: filed into by hand.
COLLECTIONS_BUILT_IN = COLLECTIONS_LISTED | {COLLECTION_RECENT}

#: What a drag within the library carries, as the first part of the
#: text it hands over.  GTK4 has no drag target names to tell one kind
#: from another by; a drop target answers for one type, so the two say
#: which they are instead.
LIBRARY_DRAG_BOOKS = 'books'
LIBRARY_DRAG_COLLECTION = 'collection'
#: What dragged books are offered as to another MComix's window: their
#: files' URIs, a line each.  A type of its own rather than a list of
#: files, which a file manager would take, and move the books away.
BOOKS_MIME_TYPE = 'application/x-mcomix-books'
AUTOROTATE_NEVER, AUTOROTATE_WIDTH_90, AUTOROTATE_WIDTH_270, \
    AUTOROTATE_HEIGHT_90, AUTOROTATE_HEIGHT_270 = list(range(5))

RESPONSE_REVERT_TO_DEFAULT = 3
RESPONSE_REMOVE = 4
RESPONSE_IMPORT = 5
RESPONSE_SAVE_AS = 6
RESPONSE_CLEAR = 9

# These are bit field values, so only use powers of two.
STATUS_PAGE, STATUS_RESOLUTION, STATUS_PATH, STATUS_FILENAME, STATUS_FILENUMBER, STATUS_FILESIZE = \
    1, 2, 4, 8, 16, 32
STATUS_DATE = 64
SHOW_DOUBLE_AS_ONE_TITLE, SHOW_DOUBLE_AS_ONE_WIDE = 1, 2

MAX_LIBRARY_COVER_SIZE = 500
SORT_NAME, SORT_PATH, SORT_SIZE, SORT_LAST_MODIFIED, SORT_NAME_LITERAL, SORT_NAME_GLIB = 1, 2, 3, 4, 5, 6
#: The library's covers only: the order a collection was put in by hand.
SORT_HAND = 7
#: The library's covers only: when each book was last read.
SORT_LAST_READ = 8
#: The library's covers only: when each book's file was last changed.
SORT_FILE_MODIFIED = 9
#: The library's covers only: how many pages each book has.
SORT_PAGES = 10
SORT_DESCENDING, SORT_ASCENDING = 1, 2
SIZE_HUGE, SIZE_LARGE, SIZE_NORMAL, SIZE_SMALL, SIZE_TINY = MAX_LIBRARY_COVER_SIZE, 300, 250, 125, 80
RENDER_SIZE_LIMIT = 100000

ACCEPTED_COMMENT_EXTENSIONS = ['txt', 'nfo', 'xml']

ZIP_FORMATS = (
        ('application/x-zip', 'application/zip', 'application/x-zip-compressed', 'application/vnd.comicbook+zip', 'application/x-cbz'),
        ('zip', 'cbz'))
RAR_FORMATS = (
        ('application/x-rar', 'application/vnd.comicbook-rar', 'application/x-cbr'),
        ('rar', 'cbr'))
TAR_FORMATS = (
        ('application/x-tar', 'application/x-gzip', 'application/x-bzip2', 'application/x-cbt'),
        # tarfile reads an xz compressed tarball itself, without 7z.
        ('tar', 'gz', 'bz2', 'bzip2', 'cbt', 'tgz', 'tbz', 'tbz2', 'txz'))
SZIP_FORMATS = (
        ('application/x-7z-compressed', 'application/x-cb7'),
        ('7z', 'cb7', 'xz', 'lzma'))
LHA_FORMATS = (
        ('application/x-lzh', 'application/x-lha', 'application/x-lzh-compressed'),
        ('lha', 'lzh'))
PDF_FORMATS = (
        ('application/pdf', 'application/x-cbp'),
        ('pdf', 'cbp'))
MOBI_FORMATS = (
        ('application/vnd.amazon.mobi8-ebook',),
        ('azw3',))
DJVU_FORMATS = (
        ('image/vnd.djvu', 'image/x-djvu'),
        ('djvu', 'djv'))
#: shared-mime-info gives KFX books the type of AZW3 ones.
KFX_FORMATS = (
        ('application/vnd.amazon.mobi8-ebook',),
        ('kfx', 'kfx-zip'))
EPUB_FORMATS = (
        ('application/epub+zip',),
        ('epub',))

IMAGEIO_GDKPIXBUF, IMAGEIO_PIL = list(range(2))

# Default DPI for rendering.
PDF_RENDER_DPI_DEF = 72 * 4
# Maximum DPI for rendering.
PDF_RENDER_DPI_MAX = 72 * 10


class SystemThemeLightness(enum.Enum):
    """ Represents the system theme configuration for light/dark. """
    LIGHT = 0
    DARK = 1
    UNKNOWN = 2

# vim: expandtab:sw=4:ts=4

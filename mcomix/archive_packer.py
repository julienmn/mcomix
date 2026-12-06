"""archive_packer.py - Archive creation class."""

import concurrent.futures
import contextlib
import errno
import functools
import io
import os
import struct
import shutil
import tarfile
import tempfile
import zipfile
import zlib
import threading
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from typing import BinaryIO, TYPE_CHECKING

from mcomix import archive_tools
from mcomix.archive import zip as zip_archive
from mcomix import comicinfo
from mcomix import constants
from mcomix import i18n
from mcomix import log
from mcomix import page_shrink
from mcomix import portability
from mcomix import process
from mcomix import tools
from mcomix.i18n import _
from mcomix.preferences import prefs

if TYPE_CHECKING:
    from PIL import Image


#: What a PNG file starts with.
_PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'

#: What a GIF file starts with, in either version of the format.
_GIF_SIGNATURES = (b'GIF87a', b'GIF89a')

#: The widest and highest picture a WebP can hold.
_WEBP_MAX_SIDE = 16383

#: The bytes a pixel of a page costs while it is made a WebP: the PNG
#: decoded, as RGBA, the encoder's own copy and its working buffers, and
#: the WebP decoded again to compare.  Measured as the peak a process
#: grew by for one page, with Pillow 13: 27 to 33 bytes a pixel, for
#: grey and colour pages of 4.7 and 18.7 million pixels.
_WEBP_BYTES_PER_PIXEL = 32

#: The share of the physical memory the pages being made WebPs may take
#: at once, all saves together.
_WEBP_MEMORY_SHARE = 8

#: What each further frame of an animated PNG adds to that: every frame
#: is held decoded, as RGBA, while the animation is encoded.
_WEBP_BYTES_PER_FRAME = 4


def _png_header(path: str) -> "tuple[int, int, int, int] | None":
    """The width, height, bit depth and frame count of the PNG at
    <path>, or None where it is no PNG."""
    with open(path, 'rb') as file:
        head = file.read(33)
        # The IHDR chunk comes first: length, type, width, height, depth.
        if len(head) < 25 or not head.startswith(_PNG_SIGNATURE) \
                or head[12:16] != b'IHDR':
            return None
        width, height = struct.unpack('>II', head[16:24])
        return width, height, head[24], _png_frames(file)


def _png_frames(file: BinaryIO) -> int:
    """How many frames the PNG <file> is read from holds: what its acTL
    chunk says, which comes before the first IDAT, or 1."""
    file.seek(len(_PNG_SIGNATURE))
    while True:
        chunk = file.read(8)
        if len(chunk) < 8:
            return 1
        length, kind = struct.unpack('>I4s', chunk)
        if kind in (b'IDAT', b'IEND'):
            return 1
        if kind == b'acTL':
            data = file.read(4)
            return max(1, struct.unpack('>I', data)[0]) \
                if len(data) == 4 else 1
        file.seek(length + 4, os.SEEK_CUR)


def _gif_header(path: str) -> "tuple[int, int, int, int] | None":
    """The width, height, bit depth and frame count of the GIF at
    <path>, or None where it is no GIF.

    The size is its logical screen's, which every frame is drawn on;
    the frames are the image descriptors before the trailer, or before
    the file ends or stops making sense, and at least one.
    """
    with open(path, 'rb') as file:
        head = file.read(13)
        if len(head) < 13 or head[:6] not in _GIF_SIGNATURES:
            return None
        width, height, packed = struct.unpack('<HHB', head[6:11])
        _skip_colour_table(file, packed)
        frames = 0
        while True:
            kind = file.read(1)
            if kind == b',':
                descriptor = file.read(9)
                if len(descriptor) < 9:
                    break
                frames += 1
                _skip_colour_table(file, descriptor[8])
                # The LZW code size, before the image data.
                file.read(1)
            elif kind == b'!':
                # The extension's label, before its data.
                file.read(1)
            else:
                # The trailer, the end, or something no GIF holds.
                break
            if not _skip_sub_blocks(file):
                break
        return width, height, 8, max(frames, 1)


def _skip_colour_table(file: BinaryIO, packed: int) -> None:
    """Pass over the colour table the <packed> fields of a GIF's screen
    or image descriptor say follows, if any."""
    if packed & 0x80:
        file.seek(3 << ((packed & 0x07) + 1), os.SEEK_CUR)


def _skip_sub_blocks(file: BinaryIO) -> bool:
    """Pass over the data sub-blocks of a GIF from <file>, up to the
    empty one that ends them: whether it was there."""
    while True:
        size = file.read(1)
        if not size:
            return False
        if size == b'\x00':
            return True
        file.seek(size[0], os.SEEK_CUR)


def _picture_header(path: str) -> "tuple[str, tuple[int, int, int, int]] | None":
    """The format of the PNG or GIF at <path>, with what _png_header()
    or _gif_header() reads of it; None for any other file."""
    header = _png_header(path)
    if header is not None:
        return 'PNG', header
    header = _gif_header(path)
    if header is not None:
        return 'GIF', header
    return None


def may_become_webp(name: str) -> bool:
    """Whether the page <name> is of a format webp_instead() makes a
    WebP of, by its extension: a PNG or a GIF."""
    return os.path.splitext(name)[1].lower() in ('.png', '.gif')


#: The extensions of a JPEG page, which jpeg_instead() optimises.
_JPEG_EXTENSIONS = ('.jpg', '.jpeg', '.jpe', '.jfif')

#: The bytes a pixel of a JPEG page costs while it is optimised: the
#: picture decoded twice, before and after, to compare, and jpegtran's
#: coefficients.
_JPEG_BYTES_PER_PIXEL = 16


def may_shrink(name: str) -> bool:
    """Whether the page <name> is of a format a save that stores pages
    as WebP makes smaller where it can, by its extension: a PNG or GIF,
    made a WebP, or a JPEG, optimised where jpegtran is installed."""
    return may_become_webp(name) \
        or (os.path.splitext(name)[1].lower() in _JPEG_EXTENSIONS
            and _optimises_jpegs())


@functools.cache
def _optimises_jpegs() -> bool:
    """Whether jpegtran is there to optimise JPEG pages: looked for
    once, as the menus ask for every page of the open book."""
    return process.find_executable(('jpegtran',)) is not None


def jpeg_instead(path: str, directory: str, name: str) -> "str | None":
    """Write the JPEG picture at <path> again into <directory> as
    <name>, its Huffman coding made for it by jpegtran and nothing else
    changed, and answer with its path; or answer None, writing nothing,
    where jpegtran is not installed, or the result is no smaller or
    does not decode to exactly the same pixels.

    Every marker goes along - Exif, colour profile, comments - and the
    coefficients are not touched, so nothing of the picture is lost.  A
    JPEG written with optimised tables, as most cameras and editors
    write them now, comes out the same size and is left as it was.
    """
    from PIL import Image

    from mcomix import jpeg_turn

    if not jpeg_turn.is_jpeg(path):
        return None
    with open(path, 'rb') as file:
        data = file.read()
    smaller = jpeg_turn.optimised(data)
    why = None
    if smaller is None:
        why = 'jpegtran is not installed, or refused it'
    elif len(smaller) >= len(data):
        why = 'optimised, it was no smaller'
    else:
        with Image.open(io.BytesIO(data)) as before, \
                Image.open(io.BytesIO(smaller)) as after:
            if (before.mode, before.size, before.tobytes()) \
                    != (after.mode, after.size, after.tobytes()):
                why = 'optimised, it was not the same pixels'
    if why is not None or smaller is None:
        _kept_as_it_was(path, 'JPEG', why or '')
        return None
    target = os.path.join(directory, name)
    with open(target, 'wb') as file:
        file.write(smaller)
    return target


def _webp_cost(width: int, height: int, frames: int) -> int:
    """The bytes making a WebP of a PNG or GIF of <width> by <height>
    pixels and <frames> frames costs."""
    return width * height * (_WEBP_BYTES_PER_PIXEL
                             + _WEBP_BYTES_PER_FRAME * (frames - 1))


def webp_instead(path: str, directory: str, name: str) -> "str | None":
    """Write a lossless WebP of the PNG or GIF picture at <path> into
    <directory> as <name>, and answer with its path; or answer None,
    writing nothing, where that would lose anything or gain nothing.

    Kept only where it is smaller than the picture and decodes to the
    same pixels, transparent ones included.  An animated PNG or GIF
    becomes an animated WebP, kept where every frame shows the same pixels for as
    long, to the millisecond a WebP counts in, and it plays as often:
    there the colour under a wholly transparent pixel, which no one
    sees, is not kept, since the WebP animation encoder cannot.  Left
    alone: a PNG of 16 bits a channel (a WebP holds 8), one with a gamma
    other than sRGB's (a WebP has no place for it), one wider or higher
    than a WebP can be, an animated one whose first picture is no frame
    of its animation, and one whose frames would take more than a
    sixteenth of the memory to hold.  A colour profile and Exif go
    along; text a PNG carries and a GIF's comment do not.  A GIF that
    names no number of plays plays once, as browsers play one.
    """
    from PIL import Image, features

    found = _picture_header(path)
    if found is None:
        return None
    kind, (width, height, depth, frames) = found
    memory = tools.physical_memory()
    if not features.check('webp'):
        why = 'this Pillow writes no WebP'
    elif depth > 8:
        why = 'it has %d bits a channel, a WebP 8' % depth
    elif max(width, height) > _WEBP_MAX_SIDE:
        why = 'it is %dx%d pixels, a WebP at most %d either way' % (
            width, height, _WEBP_MAX_SIDE)
    elif frames > 1 and memory is not None and _webp_cost(
            width, height, frames) > memory // tools.THREAD_MEMORY_SHARE:
        why = 'its %d frames would take too much memory' % frames
    else:
        why = None
    if why is not None:
        _kept_as_it_was(path, kind, why)
        return None
    target = os.path.join(directory, name)
    with Image.open(path) as picture:
        gamma = picture.info.get('gamma')
        if picture.info.get('default_image'):
            why = 'its first picture is no frame of its animation'
        elif gamma is not None and abs(float(gamma) - 1 / 2.2) > 0.001:
            why = "its gamma, %s, is not sRGB's" % gamma
        if why is not None:
            _kept_as_it_was(path, kind, why)
            return None
        options = {key: picture.info[key]
                   for key in ('icc_profile', 'exif') if picture.info.get(key)}
        if getattr(picture, 'n_frames', 1) > 1:
            written = _webp_animation(picture, target, options)
        else:
            written = _webp_picture(picture, target, options)
    try:
        if os.path.getsize(target) >= os.path.getsize(path):
            raise ValueError('no smaller')
        with Image.open(target) as webp:
            if not written(webp):
                raise ValueError('not the same pixels')
    except ValueError as reason:
        os.remove(target)
        _kept_as_it_was(path, kind, 'the WebP was %s' % reason)
        return None
    return target


def _webp_picture(picture: "Image.Image", target: str,
                  options: "dict[str, bytes]"
                  ) -> "Callable[[Image.Image], bool]":
    """Write <picture>, a still PNG or GIF, to <target> as a lossless WebP;
    answer with what tells whether a WebP read back is the same."""
    picture.load()
    mode = 'RGBA' if picture.has_transparency_data else 'RGB'
    pixels = picture.convert(mode)
    # exact: the colour under a transparent pixel is kept as it is.
    # Lossless, quality is how hard the encoder tries.  At method 4,
    # 100 rather than Pillow's 80 makes the WebP of a page 0.6 % smaller
    # (a palette PNG's 1.1 %) for half again the time; method 6, 0.6 %
    # smaller again, takes sixteen times as long.
    pixels.save(target, 'WEBP', lossless=True, quality=100, method=4,
                exact=True, **options)

    def same(webp: "Image.Image") -> bool:
        return bool(webp.convert(mode).tobytes() == pixels.tobytes())
    return same


def _webp_animation(picture: "Image.Image", target: str,
                    options: "dict[str, bytes]"
                    ) -> "Callable[[Image.Image], bool]":
    """Write <picture>, an animated PNG or GIF, to <target> as a lossless
    animated WebP; answer with what tells whether a WebP read back has
    the same frames, shown as long, and plays as often."""
    frames = []
    durations = []
    for index in range(getattr(picture, 'n_frames', 1)):
        picture.seek(index)
        frames.append(picture.convert('RGBA'))
        # An APNG counts in fractions of a second, a GIF in hundredths,
        # a WebP in ms.
        durations.append(round(picture.info.get('duration') or 0))
    # An APNG always says how often it plays, 0 for ever; a GIF without
    # a loop extension plays once.
    loop = picture.info.get('loop', 1)
    frames[0].save(target, 'WEBP', save_all=True, append_images=frames[1:],
                   duration=durations, loop=loop, lossless=True,
                   quality=100, method=4, **options)

    def same(webp: "Image.Image") -> bool:
        if getattr(webp, 'n_frames', 1) != len(frames) \
                or webp.info.get('loop', 0) != loop:
            return False
        for index, frame in enumerate(frames):
            webp.seek(index)
            # The frame says how long it is shown once it is loaded.
            webp.load()
            if webp.info.get('duration') != durations[index] \
                    or _seen(webp) != _seen(frame):
                return False
        return True
    return same


def _seen(picture: "Image.Image") -> bytes:
    """The RGBA pixels of <picture>, each wholly transparent one made
    transparent black: what is seen of it."""
    from PIL import Image

    rgba = picture.convert('RGBA')
    shown = rgba.getchannel('A').point(lambda alpha: 255 if alpha else 0)
    return bytes(Image.composite(
        rgba, Image.new('RGBA', rgba.size), shown).tobytes())


def _kept_as_it_was(path: str, kind: str, reason: str) -> None:
    """Say at debug level why the picture at <path>, a <kind> (PNG, GIF
    or JPEG), stays as it was, for a reader who asked for WebP pages and
    finds PNGs in the archive."""
    log.debug('Kept "%s" as a %s: %s', path, kind, reason)


def webp_threads(paths: Sequence[str]) -> int:
    """How many threads make the WebPs of <paths>: one for each
    processor, and no more than there are pages.  How many of them
    work at once is the memory's to say: see _MemoryBudget."""
    return max(1, min(tools.thread_count(0), len(paths)))


def webp_cost(path: str) -> int:
    """The bytes making a WebP of the picture at <path>, or optimising
    a JPEG, costs: 0 for any other picture, which is left as it is."""
    try:
        found = _picture_header(path)
        if found is None and may_shrink(path):
            from PIL import Image
            # The size only, from the header: nothing is decoded.
            with Image.open(path) as picture:
                if picture.format != 'JPEG':
                    return 0
                width, height = picture.size
            return width * height * _JPEG_BYTES_PER_PIXEL
    except Exception:
        # Pillow refuses a broken picture with whatever it found.
        return 0
    if found is None:
        return 0
    _kind, (width, height, _depth, frames) = found
    return _webp_cost(width, height, frames)


class _MemoryBudget:

    """The memory the pages being made WebPs may take at once: a share
    of the physical memory, for every save going on together.

    It was a number of threads before, worked out for each save from its
    largest page: one large page, a spread or a cover, held every other
    page of the book to a few threads, and the processors idled.  Now a
    page waits only until its own cost fits in what is left.  A page
    costing more than the whole share waits until it is the only one.
    """

    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._used = 0

    @contextlib.contextmanager
    def held(self, cost: int, stop: threading.Event) -> Iterator[bool]:
        """Hold <cost> bytes of the share while the body runs; True
        once they are held, False where <stop> was set first."""
        memory = tools.physical_memory()
        total = memory // _WEBP_MEMORY_SHARE if memory is not None else 0
        cost = min(cost, total)
        with self._changed:
            while self._used and self._used + cost > total \
                    and not stop.is_set():
                # A save stopped meanwhile is told within the second.
                self._changed.wait(1.0)
            if stop.is_set():
                held = False
            else:
                held = True
                self._used += cost
        if not held:
            yield False
            return
        try:
            yield True
        finally:
            with self._changed:
                self._used -= cost
                self._changed.notify_all()


#: Every save's pages, made WebPs, are held to the one share.
_webp_memory = _MemoryBudget()


def webp_memory(cost: int, stop: threading.Event
                ) -> "contextlib.AbstractContextManager[bool]":
    """Hold <cost> bytes of the memory every WebP being made shares
    (_MemoryBudget.held()), for a page made outside a save: the samples
    webp_books.survey() shrinks."""
    return _webp_memory.held(cost, stop)


def working_folder() -> "str | None":
    """The folder to work on the pages of a book being written in: the
    one books are unpacked into, which is the system's temporary folder
    unless the preference "unpack folder" names another.

    Not the book's own folder, though only the new archive has to be
    written there, to take the old one's place: what is unpacked there
    is read and written again on that disk, which may be a slow one,
    and a folder the library watches sees every file of it come and go.
    """
    # Not imported at the top: file_handler imports save_progress, which
    # imports this module.
    from mcomix import file_handler
    return file_handler.unpack_folder()


class Cancelled(Exception):

    """The reader stopped a save before the archive was replaced.

    Not an OSError: nothing failed, and a caller that tells the reader
    the archive could not be saved has nothing to tell them here.  The
    archive on disk is the one that was there before.
    """


class Unchanged(Exception):

    """A write that was to store PNG pages as WebP found none worth it,
    and left the archive as it was: see write_archive()'s
    <only_converted>."""


def check_zip(path: str, names: "Iterable[str]") -> None:
    """Raise OSError (EIO) unless the ZIP at <path> lists every one of
    <names> and reads back whole, every member's checksum right.

    For a ZIP about to take the place of the archive it was made from,
    which is then removed for good: a fault in writing it, or in the
    disk under it, would otherwise be found only once the book is gone.
    Reading it back costs about what reading the book does.

    <names> are as this system writes them; the ZIP lists them with
    '/' between folders, as zipfile writes them everywhere.  Compared
    as given, every book with a folder in it failed on Windows.
    """
    wanted = {name.replace(os.sep, '/') for name in names}
    try:
        with zipfile.ZipFile(path) as written:
            missing = wanted.difference(written.namelist())
            bad = written.testzip()
    except (zipfile.BadZipFile, zipfile.LargeZipFile, EOFError,
            RuntimeError) as failure:
        raise OSError(errno.EIO, 'the ZIP written does not read back: %s'
                      % failure, path) from failure
    if missing or bad is not None:
        raise OSError(errno.EIO, 'the ZIP written does not read back: %s'
                      % (bad if bad is not None else min(missing)),
                      path)


def check_room_for(files: "Iterable[str]", archive_path: str) -> None:
    """Raise ENOSPC if <files> will not fit beside <archive_path>.

    The new archive is written under a temporary name in the directory
    the old one is in and renamed over it at the end, so all of it has
    to fit there at once: an archive being replaced does not give its
    room up until it has been.  Writing until the disk fills up and
    unwinding from there works - the packer stops and its half-written
    archive is removed - but only after minutes of writing, and with the
    disk full in the meantime.

    What the entries take once they are deflated is not known before
    they are written, so what they take now stands in for it.  For the
    pictures a book is made of that is within a per cent; a page in a
    format that is not compressed already, a BMP say, comes out about
    30% smaller, so a save is refused with that much room to spare.
    """
    needed = sum(os.path.getsize(path) for path in files)
    free = shutil.disk_usage(os.path.dirname(archive_path) or '.').free
    if needed > free:
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), archive_path)


def _add_comic_info(image_files: Sequence[str],
                    carried_files: "dict[str, str]",
                    directory: str) -> "tuple[str, bytes | None] | None":
    """Put the ComicInfo.xml an archive of <image_files> wants into
    <carried_files>, and answer with the path it was written to and
    the file it was made from, the one the archive carried (None where
    it carried none).

    None where there is nothing to write, which is the usual case for a
    book saved with its pages untouched: the file it already carries
    still counts them, and is carried on as it is.

    <carried_files> is changed in place, and the file that was there is
    replaced rather than added beside: both would go into the archive
    under the one name, and only one of them can.  That name is the one
    the archive had it under, so that a book whose metadata sat
    somewhere other than the root keeps it there.

    The temporary file goes beside the archive, where the archive's own
    temporary file goes, and the caller removes it.
    """
    was_carried = comicinfo.carried(carried_files)
    existing = None
    if was_carried is not None:
        try:
            with open(was_carried[0], 'rb') as fp:
                existing = fp.read()
        except OSError:
            # Carried but unreadable, which is not the same as absent:
            # a file whose contents cannot be read is one to write again.
            existing = b''
    document = comicinfo.for_pages(image_files, existing)
    if document is None:
        return None
    fd, path = tempfile.mkstemp(suffix='.%s' % comicinfo.NAME,
                                prefix=archive_tools.WORKING_PREFIX,
                                dir=directory)
    with os.fdopen(fd, 'wb') as fp:
        fp.write(document)
    if was_carried is None:
        carried_files[path] = comicinfo.NAME
    else:
        del carried_files[was_carried[0]]
        carried_files[path] = was_carried[1]
    return path, existing


def write_archive(archive_path: str, image_files: Sequence[str],
                  comment_files: Sequence[str],
                  carried_files: "Mapping[str, str] | None" = None,
                  archive_type: int = constants.ZIP,
                  permissions_from: "str | None" = None,
                  page_names: "Mapping[str, str] | None" = None,
                  comment_names: "Mapping[str, str] | None" = None,
                  waiting: "Callable[[Packer], None] | None" = None,
                  webp_pages: bool = False,
                  add_comic_info: bool = True,
                  only_converted: bool = False,
                  shrink: "page_shrink.Shrink | None" = None
                  ) -> dict[str, str]:
    """Write an archive of those files at <archive_path>, and answer
    with the name each page was written under, by its path.

    The pages are numbered as they are written, so nearly every one of
    them is called something else afterwards: whatever is kept by a
    page's name in the archive has to follow it there.

    Whatever is at that path already is replaced, and only once the new
    archive is whole: it is written under a temporary name in the same
    directory and renamed over the old one, which is also why the room
    for it is asked for first.  <permissions_from>, where it names a
    file that is there, is the file the new archive takes its mode from,
    so that replacing an archive does not change who may read it.
    With the preference 'keep dates when saving' it takes that file's
    modification and access dates as well.

    A ComicInfo.xml goes in as well, so that what MComix writes is a
    comic archive to every other reader and not merely a ZIP of
    pictures.  See mcomix.comicinfo for what goes in it.

    <webp_pages> has the PNG pages written as lossless WebPs where
    webp_instead() finds that loses nothing and saves room.
    <only_converted> then writes nothing where no page became one, and
    raises Unchanged: an archive rewritten only to store its pages as
    WebP is not rewritten for nothing.

    <shrink> instead has every page over its limit shrunk and written
    as a WebP where page_shrink.shrink_instead() makes one smaller; the
    rest go in as they were.  <only_converted> then works as it does
    for <webp_pages>.

    <add_comic_info> False carries what the book holds as it is,
    without writing or updating a ComicInfo.xml: for a rewrite that
    changes no page and should add nothing the reader did not ask for.

    <waiting>, where it is given, is called with the Packer once it
    has started, and returns when it likes: what it does in the
    meantime - show how far the writing is, keep the windows drawn,
    stop the Packer - is the caller's.  The Packer is waited for after
    it returns either way.

    Raises Cancelled where the Packer was stopped, Unchanged as said
    above, and OSError if
    anything on the way fails, having left nothing behind in both: everything here writes to the directory the archive is in -
    the temporary file, the rename, the permissions - and any of it can.
    """
    # Through a symbolic link to the book it stands for.
    archive_path = tools.replaced_path(archive_path)
    carried_files = dict(carried_files or {})
    comment_files = list(comment_files)
    # The default comment extensions take in .xml, so a book's
    # ComicInfo.xml usually comes as a comment.  Left there it would be
    # packed under that name before the rewrite, which the packer then
    # skips as a name already taken, and a book that lost a page would
    # keep a count that still names it.  So it is carried instead, under
    # the name a comment is packed under.
    if comicinfo.carried(carried_files) is None:
        comment = comicinfo.carried(
            {path: os.path.basename(path) for path in comment_files})
        if comment is not None:
            comment_files.remove(comment[0])
            carried_files[comment[0]] = comment[1]
    tmp_path = None
    comic_info_path = None
    written = False
    try:
        comic_info = _add_comic_info(image_files, carried_files,
                                     os.path.dirname(archive_path)) \
            if add_comic_info else None
        if comic_info is not None:
            comic_info_path = comic_info[0]
        check_room_for(list(image_files) + list(comment_files)
                       + list(carried_files), archive_path)
        # Ending as the archive's name does, which 7z and rar tell the
        # format by, and no longer: a book's name may take nearly all
        # of the 255 bytes a file system allows one.
        fd, tmp_path = tempfile.mkstemp(
            suffix=os.path.splitext(archive_path)[1],
            prefix=archive_tools.WORKING_PREFIX,
            dir=os.path.dirname(archive_path))
        # Close the open handle; the writing is the packer's.
        os.close(fd)

        packer = Packer(image_files, comment_files, tmp_path,
                        os.path.splitext(os.path.basename(archive_path))[0],
                        carried_files=carried_files,
                        archive_type=archive_type,
                        page_names=page_names,
                        comment_names=comment_names,
                        webp_pages=webp_pages,
                        only_converted=only_converted,
                        comic_info=comic_info,
                        shrink=shrink)
        packer.pack()
        try:
            if waiting is not None:
                waiting(packer)
        finally:
            packed = packer.wait()
        # Stopped after the last file went in is stopped as well: the
        # reader said not to write it, and the old archive is still
        # there to keep.
        if packer.stopped:
            raise Cancelled()
        if packer.unchanged:
            raise Unchanged()
        if not packed:
            raise OSError('the archive could not be packed')

        if permissions_from is not None and os.path.exists(permissions_from):
            original = os.stat(permissions_from)
            mode = original.st_mode
            if prefs['keep dates when saving']:
                _set_dates(tmp_path, original)
        else:
            mode = os.stat(tmp_path).st_mode

        # The mode is set before the new archive takes the old one's
        # place, so that a failure there leaves the old one untouched.
        # os.replace() rather than removing the old archive first: it
        # replaces on Windows as well, where os.rename() over a file
        # that is there fails, and a replacement that fails leaves the
        # old archive where it was.
        os.chmod(tmp_path, mode)
        # A virus scanner looks at the archive just written, and the
        # thumbnail bar or Explorer's preview may be reading the old one.
        portability.rename_once_closed(os.replace, tmp_path, archive_path)
        written = True
        return packer.page_names_written()
    finally:
        # A half-written archive under a temporary name is of no use to
        # anyone, and the packer only removes its own on a write error.
        # The ComicInfo.xml goes either way: it has been packed by then,
        # or the archive it was written for was never finished.
        for leftover in (tmp_path if not written else None, comic_info_path):
            if leftover is None or not os.path.exists(leftover):
                continue
            try:
                tools.remove_file(leftover)
            except OSError as error:
                log.error(_('! Could not remove %(file)s: %(error)s'),
                          {'file': leftover, 'error': error})


def _set_dates(path: str, original: os.stat_result) -> None:
    """Give the file at <path> the dates of <original>.  A book whose
    dates the file system will not take is saved without them."""
    try:
        os.utime(path, ns=(original.st_atime_ns, original.st_mtime_ns))
    except OSError as error:
        log.warning('Could not keep the dates of "%s": %s',
                    i18n.to_display_string(path), error)


class _Writer:

    """One archive being written, whatever format it is in.

    MComix reads a dozen archive formats and writes four: a ZIP and a
    tar, which the standard library makes; a 7z where 7-Zip is
    installed, and a RAR where rar is - unrar, which is what a RAR is
    read with, cannot create one.  A PDF, a MOBI and an LHA are not
    formats a book of pages is written back into.
    """

    def __init__(self, archive_path: str) -> None:
        self._archive_path = archive_path

    def add(self, path: str, name: str) -> None:
        """Write the file at <path> into the archive as <name>."""
        raise NotImplementedError

    def close(self) -> None:
        """Finish the archive."""
        raise NotImplementedError

    def clean_up(self) -> None:
        """Drop whatever was left over, finished or not."""


#: How much of the start of a file _deflate_pays() deflates, in bytes.
_DEFLATE_SAMPLE = 1 << 17

#: The least share by which that sample has to shrink for the file to
#: be deflated.
_DEFLATE_GAIN = 0.01

#: How much of a file zip_written_alike() reads at once, in bytes.
_READ_CHUNK = 1 << 20

#: What zipfile writes for each file besides its name, twice, and its
#: bytes: the local header (30 bytes) and the central directory's entry
#: (46); and once at the end of the ZIP (22).  Without extra fields, as
#: it writes a file of less than ZIP64_LIMIT.
_MEMBER_HEADERS = 30 + 46
_END_OF_ZIP = 22

#: The flag that says a name in a ZIP is UTF-8 (APPNOTE 4.4.4, bit 11).
_UTF8_NAME = 0x800


def _deflate_pays(path: str) -> bool:
    """Whether deflating the file at <path> makes it smaller by enough
    to be worth it.

    Judged by a sample at the fastest level, which takes about a
    millisecond: deflating all of a compressed picture costs some
    fifteen milliseconds a megabyte, and as much again each time it is
    read.  A directory, or a file that cannot be read, is left to
    zipfile, which says what is wrong with it.
    """
    try:
        with open(path, 'rb') as file:
            sample = file.read(_DEFLATE_SAMPLE)
    except OSError:
        return True
    return deflate_pays(sample)


def deflate_pays(sample: bytes) -> bool:
    """Whether a file that starts with <sample>, the first
    _DEFLATE_SAMPLE bytes of it or all of a shorter one, is deflated in
    a ZIP MComix writes (_deflate_pays())."""
    return bool(sample) and \
        len(zlib.compress(sample, 1)) <= len(sample) * (1 - _DEFLATE_GAIN)


def add_zip_extras(path: str, extras: "zip_archive.Extras") -> None:
    """Give the ZIP at <path>, written with its files under the names
    they were listed under, the comments and empty folders of <extras>,
    taken from the ZIP it was made from.  zipfile writes the ZIP's
    directory again at the end, with the comments; the files stay where
    they were written."""
    if not extras:
        return
    with zipfile.ZipFile(path, 'a') as book:
        for info in book.infolist():
            comment = extras.comments.get(info.filename)
            if comment:
                info.comment = comment
        names = set(book.namelist())
        for folder in extras.folders:
            if folder.filename not in names:
                made = zipfile.ZipInfo(folder.filename, folder.date_time)
                made.external_attr = folder.external_attr
                # Which zipfile's mkdir() reads before it sets them.
                made.CRC = made.compress_size = made.file_size = 0
                book.mkdir(made)
        # Set even when empty: it is also what has zipfile write the
        # directory again, where only the files' comments changed.
        book.comment = extras.comment


def zip_written_alike(book: zipfile.ZipFile, length: int,
                      keep_extras: bool = False) -> bool:
    """Whether writing every file of the ZIP <book>, which is <length>
    bytes long, again as _ZipWriter writes it would come out packed
    alike and no smaller: each file stored or deflated as it is now,
    and the ZIP as long as it is or longer.

    Told without writing anything, by reading each file once: its start
    says how it would be packed (deflate_pays()), and a file deflated
    is deflated again to tell its length.  Reading it to its end checks
    it against its checksum too.  False where that cannot be told: a
    folder or extra fields in it, a file or ZIP so large it would be
    written as ZIP64, or one that cannot be read whole; raises nothing
    for what zipfile cannot read but OSError.  With <keep_extras>, the
    comments and the folders that hold nothing are written again
    (add_zip_extras()) and are no reason for False.
    """
    written = _END_OF_ZIP
    try:
        members = book.infolist()
        if len(members) >= zipfile.ZIP_FILECOUNT_LIMIT \
                or (book.comment and not keep_extras):
            return False
        written += len(book.comment)
        within = zip_archive.holding_something(members)
        for member in members:
            if member.is_dir() and keep_extras \
                    and member.filename not in within \
                    and not member.extra and not member.comment:
                written += _MEMBER_HEADERS + 2 * len(
                    member.filename.encode('utf-8'))
                continue
            if member.is_dir() or member.extra \
                    or (member.comment and not keep_extras) \
                    or member.file_size * 1.05 > zipfile.ZIP64_LIMIT:
                return False
            written += len(member.comment)
            with book.open(member) as file:
                start = file.read(_DEFLATE_SAMPLE)
                deflate = deflate_pays(start)
                if member.compress_type != (zipfile.ZIP_DEFLATED if deflate
                                            else zipfile.ZIP_STORED):
                    return False
                if deflate:
                    # As zipfile deflates, at zlib's default level.
                    compressor = zlib.compressobj(
                        zlib.Z_DEFAULT_COMPRESSION, zlib.DEFLATED, -15)
                    size = len(compressor.compress(start))
                    while chunk := file.read(_READ_CHUNK):
                        size += len(compressor.compress(chunk))
                    size += len(compressor.flush())
                else:
                    size = member.file_size
                    while file.read(_READ_CHUNK):
                        pass
            name = member.filename.encode(
                'utf-8' if member.flag_bits & _UTF8_NAME else 'ascii')
            written += _MEMBER_HEADERS + 2 * len(name) + size
    except (zipfile.BadZipFile, zipfile.LargeZipFile, EOFError,
            RuntimeError, NotImplementedError, UnicodeError, ValueError,
            zlib.error):
        return False
    return written >= length


class _ZipWriter(_Writer):

    """A ZIP, which is what a CBZ is.

    A file is deflated where that makes it smaller by a share worth
    having (_deflate_pays()), and stored as it is otherwise.  A JPEG,
    PNG or WebP page is compressed already: over 120 JPEG pages of 110
    MB deflating saved 0.12%, over 32 PNG pages 0.97%, over 80 WebP
    pages nothing, while it made the book 19 times slower to write (1.7
    s against 0.09 s) and 16 times slower to read back (377 ms against
    23 ms).  A BMP or uncompressed TIFF page, a ComicInfo.xml or a
    text file is deflated, as before.
    """

    def __init__(self, archive_path: str) -> None:
        super().__init__(archive_path)
        # A file dated before 1980, which a ZIP cannot record (a tar
        # member is often dated 1970), is written as of 1980 rather
        # than failing the archive.
        self._zip = zipfile.ZipFile(archive_path, 'w', zipfile.ZIP_DEFLATED,
                                    strict_timestamps=False)

    def add(self, path: str, name: str) -> None:
        self._zip.write(path, name, compress_type=zipfile.ZIP_DEFLATED
                        if _deflate_pays(path) else zipfile.ZIP_STORED)

    def close(self) -> None:
        self._zip.close()

    def clean_up(self) -> None:
        self._zip.close()


class _TarWriter(_Writer):

    """A tar, compressed however the archive it was made from was.

    tarfile writes gzip, bzip2 and xz itself, so this needs nothing
    installed; the mode is the one the source archive's own extension
    asks for, since a .cbt that came back gzipped would no longer be
    the file it was.
    """

    def __init__(self, archive_path: str, mode: str = 'w') -> None:
        super().__init__(archive_path)
        self._tar = tarfile.open(archive_path, mode)  # type: ignore[call-overload]  # the mode is one of the write modes, which tarfile types as literals

    def add(self, path: str, name: str) -> None:
        # recursive=False: every entry is named one at a time, and a
        # directory among them would otherwise bring its whole tree.
        self._tar.add(path, name, recursive=False)

    def close(self) -> None:
        self._tar.close()

    def clean_up(self) -> None:
        self._tar.close()


class _XzProgramTarWriter(_Writer):

    """A tar.xz, compressed by the xz program on every core.

    tarfile compresses xz itself, but the standard library's lzma keeps
    to one core.  So where xz is installed - on nearly every Linux
    system, not on Windows - the tar is piped through it instead.  xz
    compresses one block per thread, so the blocks are one dictionary
    long, 8 MiB at tarfile's preset 6: a book of 110 MB took 22.1 s
    with tarfile and takes 2.1 s this way, for 0.3 % more.  The preset
    is named because xz reads XZ_OPT from the environment, and a -9
    there makes blocks longer than most books are.  What comes out is
    an ordinary .xz of several blocks, which lzma and tarfile read as
    they read any other.
    """

    def __init__(self, archive_path: str, executable: str) -> None:
        super().__init__(archive_path)
        self._out = open(archive_path, 'wb')
        try:
            self._xz = process.popen(
                [executable, '-6', '--block-size=8MiB', '-T0', '-c'],
                stdin=process.PIPE, stdout=self._out)
        except BaseException:
            self._out.close()
            raise
        assert self._xz.stdin is not None
        self._pipe = self._xz.stdin
        self._tar = tarfile.open(fileobj=self._pipe, mode='w|')

    def add(self, path: str, name: str) -> None:
        # recursive=False, as _TarWriter says.
        self._tar.add(path, name, recursive=False)

    def close(self) -> None:
        try:
            self._tar.close()
            self._pipe.close()
            if self._xz.wait() != 0:
                raise OSError('xz would not write %s' % self._archive_path)
        finally:
            self._out.close()

    def clean_up(self) -> None:
        if self._xz.poll() is None:
            self._xz.kill()
        self._xz.wait()
        for stream in (self._pipe, self._out):
            try:
                stream.close()
            except OSError:
                pass


class _StagedWriter(_Writer):

    """An archive written by a program that names entries after files.

    Neither 7z nor rar takes a name to write a file under: each names an
    entry after the file it was given.  So the entries are laid out
    under a directory of their own first, and that directory is what the
    program is pointed at.  They are linked there where the file system
    allows it, which costs nothing; a copy is what is left when it does
    not.
    """

    #: The program, and what to give it besides the archive and the
    #: directory.  Named by the classes below.
    PROGRAM = ''
    SWITCHES: tuple[str, ...] = ()

    def __init__(self, archive_path: str) -> None:
        super().__init__(archive_path)
        self._staging = tempfile.mkdtemp(
            prefix=archive_tools.WORKING_PREFIX,
            dir=os.path.dirname(archive_path))

    def add(self, path: str, name: str) -> None:
        staged = os.path.join(self._staging, name)
        os.makedirs(os.path.dirname(staged), exist_ok=True)
        try:
            os.link(path, staged)
        except OSError:
            shutil.copyfile(path, staged)

    def _executable(self) -> "str | None":
        raise NotImplementedError

    def close(self) -> None:
        executable = self._executable()
        if executable is None:
            raise OSError('%s is not installed' % self.PROGRAM)
        try:
            # Both programs add to an archive that is already there
            # rather than replacing it, and refuse a file that is not
            # one - which the empty file a caller makes to hold the name
            # is.
            if os.path.exists(self._archive_path):
                os.unlink(self._archive_path)
            if not process.call([executable, 'a', *self.SWITCHES, '--',
                                 self._archive_path, '.'],
                                workdir=self._staging):
                raise OSError('%s would not write %s'
                              % (self.PROGRAM, self._archive_path))
        finally:
            self.clean_up()

    def clean_up(self) -> None:
        tools.remove_tree(self._staging)


class _SevenZipWriter(_StagedWriter):

    """A 7z, written by the 7z program, which recurses of itself.

    LZMA2 is cut into chunks of one dictionary, 16 MB at 7z's default
    level: each chunk is compressed, and read back, by a thread of its
    own.  7z's own default of four dictionaries kept a book of 110 MB to
    two threads; one dictionary wrote it in a fifth of the time and read
    it in a sixth, for 0.07% more on a book of PNG pages.
    """

    PROGRAM = '7z'
    SWITCHES = ('-t7z', '-m0=LZMA2:c=16m', '-y')

    def _executable(self) -> "str | None":
        return szip_executable()


class _RarWriter(_StagedWriter):

    """A RAR, written by the rar program.

    -r, because rar takes a directory without descending into it
    otherwise, and a book whose pages are in one would come out empty.
    """

    PROGRAM = 'rar'
    SWITCHES = ('-r', '-y')

    def _executable(self) -> "str | None":
        return rar_executable()


def szip_executable() -> "str | None":
    """The 7z program, or None where it is not installed."""
    return process.find_executable(('7z',))


def xz_executable() -> "str | None":
    """The xz program, or None where it is not installed."""
    return process.find_executable(('xz',))


def rar_executable() -> "str | None":
    """The program that writes a RAR, or None where there is none.

    Not the one that reads them: unrar, which is what MComix extracts a
    RAR with and what a distribution ships, only ever reads.  Making one
    needs the rar program itself, which is not free software and is
    installed by hand where it is installed at all - so this is None on
    most machines, and a RAR is saved as a CBZ there.
    """
    return process.find_executable(('rar',))


#: How a tar is written back, by the extension it carries.  tarfile
#: reads an xz tar as any other, so its type says only "a tar"; writing
#: one back uncompressed under the name it had would leave a file that
#: is not what it says it is.
_TAR_MODES = {'.gz': 'w:gz', '.tgz': 'w:gz',
              '.bz2': 'w:bz2', '.tbz': 'w:bz2', '.tbz2': 'w:bz2',
              '.xz': 'w:xz', '.txz': 'w:xz', '.lzma': 'w:xz'}


def _tar_mode(archive_path: str) -> str:
    """Which of tarfile's write modes <archive_path> asks for."""
    return _TAR_MODES.get(os.path.splitext(archive_path)[1].lower(), 'w')


def can_write(archive_type: "int | None") -> bool:
    """Whether a book read as <archive_type> can be written back as one.

    ZIP and tar are written by the standard library and are always
    there.  A 7z needs the 7z program and a RAR needs rar, neither of
    which MComix installs - and unrar, which is what a RAR is read
    with, only ever reads - so those two are offered only on a machine
    that has them.
    """
    if archive_type in (constants.ZIP, constants.ZIP_EXTERNAL,
                        constants.TAR, constants.GZIP, constants.BZIP2):
        return True
    if archive_type == constants.SEVENZIP:
        return szip_executable() is not None
    if archive_type == constants.RAR:
        return rar_executable() is not None
    return False


def make_writer(archive_path: str, archive_type: int) -> _Writer:
    """The writer that makes an <archive_type> archive at <archive_path>."""
    if archive_type == constants.SEVENZIP:
        return _SevenZipWriter(archive_path)
    if archive_type == constants.RAR:
        return _RarWriter(archive_path)
    if archive_type in (constants.TAR, constants.GZIP, constants.BZIP2):
        mode = _tar_mode(archive_path)
        xz = xz_executable() if mode == 'w:xz' else None
        if xz is not None:
            return _XzProgramTarWriter(archive_path, xz)
        return _TarWriter(archive_path, mode)
    return _ZipWriter(archive_path)


class Packer:

    """One archive being written, on a thread of its own.

    pack() starts the writing and returns; wait() blocks until it is done
    and says whether it worked.  write_archive() is the caller, and it
    waits, so the thread is not left running - it is deliberately not a
    daemon, since a half-written archive is worse than a slow exit.

    In between, progress() says how many of the files are in, and
    stop() has the thread leave off before the next one, removing what
    it wrote.  A file being written is finished first, and so is the
    last step of a 7z or a RAR, which is one run of the program.

    Which formats can be written is make_writer()'s business rather than
    this class': ZIP, tar, and 7z or RAR where those programs are
    installed.
    """

    def __init__(self, image_files: Sequence[str], other_files: Sequence[str],
                 archive_path: str, base_name: str,
                 carried_files: "Mapping[str, str] | None" = None,
                 archive_type: int = constants.ZIP,
                 page_names: "Mapping[str, str] | None" = None,
                 comment_names: "Mapping[str, str] | None" = None,
                 webp_pages: bool = False,
                 only_converted: bool = False,
                 comic_info: "tuple[str, bytes | None] | None" = None,
                 shrink: "page_shrink.Shrink | None" = None
                 ) -> None:
        """Setup a Packer object to create an archive at <archive_path>.
        All files pointed to by paths in the sequences <image_files> and
        <other_files> will be included in the archive when packed.

        The files in <image_files> will be renamed on the form
        "NN - <base_name>.ext", so that the lexical ordering of their
        filenames match that of their order in the list.

        The files in <other_files> will be included as they are,
        assuming their filenames does not clash with other filenames in
        the archive, and are placed in the archive root.

        <carried_files> maps a path to the name it is written under, and
        is how the archive being edited hands over what it held besides
        its pages: a name there keeps whatever directory it was in, the
        point of carrying a file being that the archive still holds what
        it held.

        <page_names> maps the path of a page to the name the reader
        gave it, which is written instead of the "NN - <base_name>.ext"
        this would name it: a page that has been renamed is a page the
        reader has said what to call.  The rest go on being numbered,
        and a name that is taken already is given an underscore in
        front of it, as a file that came with the pages is.

        <comment_names> does the same for the files in <other_files>,
        which otherwise keep the names their own files have.

        <archive_type> is which format to write, out of the three
        can_write() answers for; anything else is a ZIP.

        <webp_pages> has every PNG page made a lossless WebP first, in
        parallel, and written as that where webp_instead() keeps it,
        its name ending in .webp; a name the reader gave it too.  The
        WebPs are made in a folder beside the archive, removed after.
        <only_converted> has nothing written where no page became a
        WebP; unchanged then says so.

        <shrink> has the pages over its limit shrunk instead, each
        written as the WebP page_shrink.shrink_instead() makes where it
        makes one, in the same way.

        <comic_info> is the ComicInfo.xml written for the archive, and
        the one it was made from: a page made a WebP has another size,
        so the file is written again once the WebPs are there.
        """
        self._image_files = image_files
        self._other_files = other_files
        self._carried_files = carried_files or {}
        self._page_names = page_names or {}
        self._comment_names = comment_names or {}
        self._archive_path = archive_path
        self._base_name = base_name
        self._archive_type = archive_type
        self._webp_pages = webp_pages
        self._only_converted = only_converted
        self._shrink = shrink
        self._unchanged = False
        # The WebP each page's file was made into, by the file's path.
        self._webps: dict[str, str] = {}
        self._comic_info = comic_info
        self._pack_thread: threading.Thread | None = None
        self._packing_successful = False
        self._stop = threading.Event()
        # Written by the thread, read by whoever shows the progress; a
        # read between two writes is a moment out of date, nothing worse.
        self._files_written = 0
        self._files_to_write = 0

    def pack(self) -> None:
        """Pack all the files in the file lists into the archive."""
        self._pack_thread = threading.Thread(target=self._thread_pack)
        self._pack_thread.name += '-pack'
        self._pack_thread.daemon = False
        self._pack_thread.start()

    def wait(self) -> bool:
        """Block until the packer thread has finished. Return True if the
        packer finished its work successfully.
        """
        if self._pack_thread is not None:
            self._pack_thread.join()

        return self._packing_successful

    def finished(self, timeout: float = 0) -> bool:
        """Whether the thread is done, having waited up to <timeout>
        seconds for it."""
        if self._pack_thread is None:
            return True
        self._pack_thread.join(timeout)
        return not self._pack_thread.is_alive()

    def stop(self) -> None:
        """Have the thread leave off before the next file."""
        self._stop.set()

    @property
    def stopped(self) -> bool:
        """Whether stop() was called."""
        return self._stop.is_set()

    @property
    def unchanged(self) -> bool:
        """Whether nothing was written because no page became a WebP
        (<only_converted>)."""
        return self._unchanged

    def progress(self) -> tuple[int, int]:
        """How many files are written, out of how many; (0, 0) before
        the thread has counted them."""
        return self._files_written, self._files_to_write

    def _files_to_pack(self) -> "Iterator[tuple[str, str]]":
        """Every file to write, as (path, the name it is written under).

        The pages come first, numbered so that their names sort the way
        they were given - except for a page the reader has renamed,
        which is written under the name they gave it - and a file that
        came with them keeps its own name, or the name the reader gave
        it, unless one of the pages has already taken that.
        """
        pages = self._pages_to_pack()
        taken = {name for _path, name in pages}
        yield from pages

        for path in self._other_files:
            name = self._comment_names.get(path, os.path.basename(path))
            while name in taken:
                name = '_%s' % name
            taken.add(name)
            yield path, name

        for path, name in self._carried_files.items():
            if name in taken:
                # The editor is showing that file under a name of its
                # own, and has already written it out.
                continue
            taken.add(name)
            yield path, name

    def _pages_to_pack(self) -> list[tuple[str, str]]:
        """Every page, as (path, the name it is written under), in the
        order of the pages: numbered, or the name the reader gave it,
        with an underscore in front of one that is taken already."""
        digits = len(str(len(self._image_files)))
        pages = []
        taken = set()
        for number, path in enumerate(self._image_files, start=1):
            extension = os.path.splitext(self._webps.get(path, path))[1]
            name = self._page_names.get(
                path, f'{number:0{digits}d} - {self._base_name}{extension}')
            if os.path.splitext(path)[1].lower() != extension.lower():
                # Made a WebP; an optimised JPEG keeps its name.
                name = os.path.splitext(name)[0] + extension
            while name in taken:
                name = '_%s' % name
            taken.add(name)
            pages.append((path, name))
        return pages

    def page_names_written(self) -> dict[str, str]:
        """The name each page is written under, by its path.  A file
        that is more than one page is written once for each, and is
        named here as the last of them."""
        return dict(self._pages_to_pack())

    def _make_webps(self, directory: str) -> None:
        """Make the WebPs of the pages, several at once, into
        <directory>; each counts as a file written, so that the
        progress goes on moving while they are made."""
        paths = list(dict.fromkeys(self._image_files))
        # The pages and the rest, counted roughly until the names are
        # given; the pages are counted twice, once for their WebP.
        self._files_to_write = 2 * len(paths) + len(self._other_files) \
            + len(self._carried_files)

        def make(number: int, path: str, cost: int) -> "str | None":
            with _webp_memory.held(cost, self._stop) as held:
                if not held or self._stop.is_set():
                    return None
                try:
                    if self._shrink is not None:
                        shrunk = page_shrink.shrink_instead(
                            path, directory, '%d.webp' % number,
                            self._shrink)
                        # A page the shrink leaves, given <webp_pages>
                        # as well, is made smaller without loss.
                        if shrunk is not None or not self._webp_pages:
                            return shrunk
                    if may_become_webp(path):
                        return webp_instead(path, directory,
                                            '%d.lossless.webp' % number)
                    # A JPEG keeps its extension.
                    return jpeg_instead(path, directory, '%d%s' % (
                        number, os.path.splitext(path)[1]))
                except Exception as error:
                    # Pillow refuses a broken PNG with whatever it
                    # found; the page is then written as it was.
                    log.debug('No WebP of "%s": %s', path, error)
                    return None

        def cost(path: str) -> int:
            if self._shrink is None:
                return webp_cost(path)
            if self._webp_pages:
                return max(webp_cost(path), page_shrink.cost(path))
            return page_shrink.cost(path)
        costs = {path: cost(path) for path in paths}
        # The largest first, so that the last page left working alone,
        # with the processors idle beside it, is a small one.
        order = sorted(enumerate(paths), key=lambda page: -costs[page[1]])
        with concurrent.futures.ThreadPoolExecutor(
                webp_threads(paths), thread_name_prefix='webp') as pool:
            futures = {pool.submit(make, number, path, costs[path]): path
                       for number, path in order}
            for future in concurrent.futures.as_completed(futures):
                webp = future.result()
                if webp is not None:
                    self._webps[futures[future]] = webp
                self._files_written += 1

    def _rewrite_comic_info(self, path: str,
                            existing: "bytes | None") -> None:
        """Write the ComicInfo.xml at <path> again, made from <existing>
        as it was before, for the pages as they are written now."""
        document = comicinfo.for_pages(
            [self._webps.get(page, page) for page in self._image_files],
            existing)
        if document is not None:
            with open(path, 'wb') as file:
                file.write(document)

    def _thread_pack(self) -> None:
        try:
            archive = make_writer(self._archive_path, self._archive_type)
        except Exception:
            log.error(_('! Could not create archive at path "%s"'),
                      self._archive_path)
            return

        webp_directory = None
        try:
            if self._webp_pages or self._shrink is not None:
                webp_directory = tempfile.mkdtemp(prefix='mcomix-webp.',
                                                  dir=working_folder())
                self._make_webps(webp_directory)
                if self._only_converted and not self._webps \
                        and not self._stop.is_set():
                    self._unchanged = True
                    return
                if self._webps and self._comic_info is not None:
                    self._rewrite_comic_info(*self._comic_info)
            files = list(self._files_to_pack())
            self._files_to_write = self._files_written + len(files)
            for path, name in files:
                if self._stop.is_set():
                    log.debug('Stopped writing "%s"', self._archive_path)
                    break
                try:
                    archive.add(self._webps.get(path, path), name)
                except Exception:
                    log.error(_('! Could not add file %(sourcefile)s '
                                'to archive %(archivefile)s, aborting…'),
                              {"sourcefile": path,
                               "archivefile": self._archive_path})
                    break
                self._files_written += 1
            else:
                archive.close()
                self._packing_successful = True
        except Exception:
            log.error(_('! Could not create archive at path "%s"'),
                      self._archive_path)
        finally:
            if webp_directory is not None:
                shutil.rmtree(webp_directory, ignore_errors=True)
            if not self._packing_successful:
                # Closing what failed to be written can fail the same
                # way, the disk being as full as it was a moment ago;
                # the failure has been logged already, and nothing joins
                # this thread to hand another exception to.
                try:
                    archive.clean_up()
                except Exception as error:
                    log.debug('Could not clean up after "%s": %s',
                              self._archive_path, error)

        if not self._packing_successful:
            # Half an archive is worse than none: the caller renames
            # whatever is there over the file being edited.
            with contextlib.suppress(OSError):
                os.remove(self._archive_path)

# vim: expandtab:sw=4:ts=4

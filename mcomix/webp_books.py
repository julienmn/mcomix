"""webp_books.py - Storing the PNG pages of books as lossless WebP.

The library's "Make pages smaller without loss..." writes each book it is given
again, with every PNG page a lossless WebP where
archive_packer.webp_instead() finds one smaller and the same pixel for
pixel.  Everything else in the archive goes back as it was, under the
name it had, and a page made a WebP changes only its extension.  That
is where it differs from a save, which numbers the pages anew and adds
a ComicInfo.xml: here nothing changes that the reader did not ask for.

"Shrink oversized pages..." writes books again the same way, with each
page over the limit shrunk (mcomix.page_shrink) instead, and moves the
book as it was to the trash: that one loses detail.  survey() first
tells which books it would change, and by how much.

"Repack as ZIP..." writes each book again as a ZIP, every file in it
as it was and with its date, stored where it is compressed already and
deflated where that pays (archive_packer._ZipWriter); a RAR, 7z or tar
is replaced by the ZIP, which takes its name but for the extension.
With the preference 'repack keeps folders and comments', a ZIP's
comments and its folders that hold nothing go along as well.

Nothing here touches GTK: convert() runs on a thread of its own, and
what it answers with is the caller's to bring to the stores kept by a
page's name (file_actions.follow_pages()), on the main thread.
"""

import concurrent.futures
import contextlib
import enum
import os
import tempfile
import threading
import zipfile
from dataclasses import dataclass, field

from gi.repository import GLib

from mcomix import archive_packer
from mcomix import archive_tools
from mcomix import constants
from mcomix import i18n
from mcomix import image_tools
from mcomix import log
from mcomix import page_shrink
from mcomix import portability
from mcomix import tools
from mcomix.archive import archive_base
from mcomix.archive import password as archive_password
from mcomix.archive import zip as zip_archive
from mcomix.i18n import _
from mcomix.preferences import prefs

from collections.abc import Callable

#: The share of a book's progress that unpacking it stands for; making
#: the WebPs and writing the archive are the rest.
_UNPACKING = 0.2

#: How often the progress of the writing is passed on, in seconds.
_TICK = 0.1

#: The formats MComix writes only with a program it does not install
#: (archive_packer.can_write()), to that program's name.
_WRITTEN_BY_PROGRAM = {constants.SEVENZIP: '7z', constants.RAR: 'rar'}

#: The formats whose pages are files in them, which a repack writes into
#: a ZIP as they are.  A PDF's pages, or an ebook's, are not.
_PACKED_AS_FILES = frozenset((
    constants.ZIP, constants.ZIP_EXTERNAL, constants.RAR, constants.TAR,
    constants.GZIP, constants.BZIP2, constants.XZ, constants.SEVENZIP,
    constants.LHA))

#: The ZIP formats: a book already in one is repacked under its own name.
_ZIP_TYPES = (constants.ZIP, constants.ZIP_EXTERNAL)


class Skipped(Exception):

    """A book left as it was, and why, in words for the reader;
    <damaged> where that is that its file could not be read."""

    def __init__(self, reason: str, damaged: bool = False) -> None:
        super().__init__(reason)
        self.damaged = damaged


class Refused(enum.Enum):

    """What becomes of a book as it was, once it is shrunk, where the
    trash takes no files from its folder."""

    #: The book is left as it was, and not shrunk.
    LEAVE = enum.auto()
    #: It is moved to a trash folder MComix makes
    #: (tools.move_to_made_trash()).
    KEEP = enum.auto()
    #: It is deleted for good.
    DELETE = enum.auto()


@dataclass(frozen=True)
class Converted:

    """A book written again: with WebP pages, shrunk, or as a ZIP."""

    #: The name of each page within the archive, to the name it has now:
    #: written with "/" whatever the system, as the stores kept by a
    #: page's name hold it (file_handler.member_of()).
    renamed: dict[str, str]
    #: The archive's size in bytes before and after.
    before: int
    after: int
    #: The files within the archive that could not be read, and so were
    #: left out of it, by name, to why.
    left_out: dict[str, str] = field(default_factory=dict)
    #: Where the book is now, where it was renamed: a book repacked as a
    #: ZIP from another format takes a name that says so.
    moved_to: "str | None" = None
    #: The trash folder MComix made for the book as it was, where it was
    #: moved to one.
    kept_in: "str | None" = None


#: Held while a book written takes its place (convert()).
_placing = threading.Lock()


def _ignore_progress(done: float) -> None:
    pass


@dataclass(frozen=True)
class Surveyed:

    """A book with pages over the limit, as survey() found it."""

    #: How many of its pages are over the limit.
    pages: int
    #: The archive's size in bytes, and roughly how many shrinking its
    #: pages would save.
    size: int
    saved: int


#: How many of a book's pages over the limit survey() shrinks to tell
#: what shrinking all of them would save: the first, the last and one
#: between, spread through the book as its pages are.
_SAMPLES = 3


def survey_threads(count: int) -> int:
    """How many of <count> books survey() reads at once: as many as
    keep a thread for each processor busy shrinking their samples,
    _SAMPLES of them a book.  Read one after another, eight books of
    24 pages 3000x5200 took 17.4 s on 24 processors, longer than
    shrinking all their pages did; eight at once, each shrinking its
    samples together, took 1.9 s."""
    return max(1, min(count, tools.thread_count(0) // _SAMPLES))


def _opened(path: str, repack: bool = False
            ) -> tuple[archive_base.BaseArchive, int, "str | None"]:
    """The archive handler for the book at <path>, its format, and why
    a book with pages to change could not be written, if it could not.
    Raises Skipped for a book that is left alone whatever it holds.

    <repack> asks for a book to write as a ZIP, which MComix always
    writes: it has only to be one whose pages are files in it."""
    if archive_tools.is_later_volume(path) \
            or len(archive_tools.volume_set(path)) > 1:
        # TRANSLATORS: Why a book was left as it was, after "3 books left as
        # they were: ". So are the others here and "open in the main window".
        raise Skipped(_('split into volumes'))
    archive_type = archive_tools.archive_mime_type(path)
    if archive_type is None:
        raise Skipped(_('damaged, or not an archive'), damaged=True)
    unwritable = None
    if repack:
        if archive_type not in _PACKED_AS_FILES:
            # TRANSLATORS: Why a book was left as it was, as the others;
            # %s is a format, such as "PDF document".
            raise Skipped(_('not an archive of picture files: %s')
                          % archive_tools.describe(path, archive_type))
    elif not archive_packer.can_write(archive_type):
        program = _WRITTEN_BY_PROGRAM.get(archive_type)
        if program is None:
            raise Skipped(_('a format MComix does not write: %s')
                          % archive_tools.describe(path, archive_type))
        # Told only of a book that has PNG pages: one that has none,
        # such as a book done before, has nothing to write either way.
        unwritable = _('the %s program that writes the format is not '
                       'installed') % program
    archive = archive_tools.get_archive_handler(path, archive_type)
    if archive is None:
        raise Skipped(_('nothing installed here reads the format'))
    return archive, archive_type, unwritable


def survey(path: str, shrink: page_shrink.Shrink, stop: threading.Event,
           progress: Callable[[float], None] = _ignore_progress
           ) -> Surveyed:
    """How many pages of the archive at <path> are over the limit of
    <shrink>, and roughly how much room shrinking them would save, told
    by shrinking a few of them (_SAMPLES).  Nothing is written.

    For a thread of its own, as convert(), and raising what it raises
    but OSError for a write; Skipped too for a book with no page over
    the limit."""
    archive, _archive_type, unwritable = _opened(path)
    directory = tempfile.mkdtemp(prefix='mcomix-shrink-survey.',
                                 dir=archive_packer.working_folder())
    book = os.path.join(directory, 'book')
    try:
        try:
            pages = _unpack(archive, book, stop, progress, unwritable,
                            any_page=_('no page over the limit'))[0]
        finally:
            archive.close()
        over = [file for file in (os.path.join(book, name) for name in pages)
                if _over(file, shrink.limit)]
        if not over:
            # TRANSLATORS: Why a book was left as it was, as the others.
            raise Skipped(_('no page over the limit'))
        step = -(-len(over) // _SAMPLES)
        sampled = list(dict.fromkeys(
            (over[::step] + over[-1:])[:_SAMPLES]
            if len(over) > _SAMPLES else over))
        over_bytes = sum(os.path.getsize(file) for file in over)
        # Only the samples are read from here on: the rest of the book
        # need not take room meanwhile, since several books are read at
        # once (survey_threads()).
        kept = set(sampled)
        for file in (os.path.join(book, name) for name in pages):
            if file not in kept:
                tools.remove_file(file)

        def shrunk_size(number: int, file: str) -> int:
            with archive_packer.webp_memory(page_shrink.cost(file),
                                            stop) as held:
                if not held:
                    raise archive_packer.Cancelled()
                shrunk = page_shrink.shrink_instead(
                    file, directory, '%d.webp' % number, shrink)
            return os.path.getsize(shrunk if shrunk is not None else file)
        # Shrunk together, as the pages of a book being written are.
        with concurrent.futures.ThreadPoolExecutor(
                len(sampled), thread_name_prefix='shrink-sample') as pool:
            after = sum(pool.map(shrunk_size, range(len(sampled)), sampled))
        before = sum(os.path.getsize(file) for file in sampled)
        return Surveyed(len(over), os.stat(path).st_size,
                        round(over_bytes * (1 - after / before))
                        if before else 0)
    finally:
        tools.remove_tree(directory)


def _over(file: str, limit: int) -> bool:
    """Whether the picture <file> is over <limit>, told by its size as
    its header gives it; False for what Pillow does not read."""
    from PIL import Image

    try:
        with Image.open(file) as picture:
            size = picture.size
    except Exception:
        return False
    return page_shrink.scaled_size(*size, limit) is not None


def convert(path: str, stop: threading.Event,
            progress: Callable[[float], None] = _ignore_progress,
            shrink: "page_shrink.Shrink | None" = None,
            repack: bool = False,
            without_damaged: bool = False,
            trash: bool = True,
            lossless: "bool | None" = None,
            refused: Refused = Refused.LEAVE) -> Converted:
    """Store the PNG pages of the archive at <path> as lossless WebP;
    or, given <shrink>, the pages over its limit shrunk, the archive as
    it was going to the trash; or, with <repack>, the whole archive as a
    ZIP packed the smallest way (archive_packer._ZipWriter), in place
    of what it was.

    For a thread of its own: it unpacks the whole book and encodes each
    PNG page.  <stop>, once set, stops it before the next file, and
    <progress> is called with how much of the book is done, from 0 to 1.

    A book with a file that cannot be read, being damaged, is left
    alone (Skipped, damaged): the archive written over or removed would
    take with it what can still be got out of the file.  A shrink, whose
    old archive goes to the trash, or a call with <without_damaged>,
    leaves the file out instead, names it in what is answered, and
    writes the rest of the book.  A shrink with <trash> false replaces
    the book as it was in place instead of moving it to the trash, for
    a disk that has no room left to keep both; <refused> says what
    becomes of it where the trash takes no files from its folder.

    <lossless> has the pages made smaller without loss as well, those a
    shrink leaves among them, before a repack; left None, it is true
    where neither <shrink> nor <repack> is given.  Ticked together in
    the commands' confirmations, the steps are one pass over the book,
    each page written once and the container last; a shrink still sends
    the book as it was to the trash, even one also repacked.

    Raises Skipped for a book it leaves alone, archive_packer.Cancelled
    where <stop> was set, and OSError where reading or writing failed;
    the archive is as it was in all three.
    """
    if lossless is None:
        lossless = shrink is None and not repack
    archive, archive_type, unwritable = _opened(path, repack)
    keep_extras = repack and prefs['repack keeps folders and comments']
    extras: "zip_archive.Extras | None" = None
    book = tools.replaced_path(path)
    make_trash = False
    try:
        becomes = _zip_target(path, archive_type) if repack else path
        if shrink is not None and trash and tools.trash_refuses(book):
            make_trash = refused is Refused.KEEP \
                and tools.made_trash(book) is not None
            trash = refused is not Refused.DELETE
            if trash and not make_trash:
                raise Skipped(no_trash())
        if repack and shrink is None and not lossless and becomes == path \
                and _repacked_already(path, archive, keep_extras):
            raise Skipped(_('a ZIP already, no smaller packed again'))
    except BaseException:
        archive.close()
        raise
    before = os.stat(path).st_size
    directory = tempfile.mkdtemp(prefix='mcomix-webp-book.',
                                 dir=archive_packer.working_folder())
    target = path
    kept_in: str | None = None
    try:
        try:
            pages, others, left_out = _unpack(
                archive, directory, stop, progress, unwritable,
                any_page=(_('no page over the limit') if shrink is not None
                          else _('no pages') if repack else ''))
            if keep_extras and isinstance(archive, zip_archive.ZipArchive):
                extras = archive.extras()
        finally:
            archive.close()
        if left_out and shrink is None and not without_damaged:
            # Written over, or removed once the ZIP takes its place, the
            # archive would take with it what could still be got out of
            # a damaged file.  A shrunk book's old archive goes to the
            # trash, which keeps it.
            # TRANSLATORS: Why a book was left as it was, as the others.
            raise Skipped(_('a file in it could not be read, and would be '
                            'lost'), damaged=True)
        if shrink is not None or repack:
            # Written beside the book, whose place it takes once it is
            # whole.
            fd, target = tempfile.mkstemp(
                suffix=os.path.splitext(becomes)[1],
                prefix=archive_tools.WORKING_PREFIX,
                dir=os.path.dirname(tools.replaced_path(path)))
            os.close(fd)

        def files(names: list[str]) -> dict[str, str]:
            return {os.path.join(directory, name): name for name in names}

        page_files = files(pages)

        def wait(packer: archive_packer.Packer) -> None:
            while not packer.finished(_TICK):
                if stop.is_set():
                    packer.stop()
                written, total = packer.progress()
                if total:
                    progress(_UNPACKING + (1 - _UNPACKING) * written / total)

        try:
            written = archive_packer.write_archive(
                target, list(page_files), [], carried_files=files(others),
                archive_type=constants.ZIP if repack else archive_type,
                permissions_from=path, page_names=page_files, waiting=wait,
                webp_pages=lossless, shrink=shrink,
                add_comic_info=False, only_converted=not repack)
        except archive_packer.Unchanged:
            raise Skipped(_('no page made smaller')) from None
        if repack:
            if extras is not None:
                archive_packer.add_zip_extras(target, extras)
            archive_packer.check_zip(target, written.values())
        # Checked and renamed under the one lock: two books written at
        # once can be given the same new name, a.cbr and a.cb7 both
        # a.cbz, and the second would replace the first's.
        with _placing:
            if repack and (shrink is None or not trash):
                # The archive it replaces is removed for good: it holds what
                # the old one did, or the old one is not to be kept.
                _repacked_in_place(path, target, becomes, before)
                target = path
            elif target != path and not trash:
                # One rename: the book as it was is gone once it is done, and
                # still there if it fails.
                portability.rename_once_closed(os.replace, target,
                                               tools.replaced_path(path))
                target = path
            elif target != path:
                into = book if becomes == path else becomes
                if into != book and os.path.lexists(into):
                    # Made while the book was being written.
                    raise Skipped(_('%s is there already')
                                  % i18n.to_display_string(
                                      os.path.basename(into)))
                try:
                    if not make_trash:
                        tools.move_to_trash(book)
                except GLib.Error as error:
                    if refused is not Refused.KEEP:
                        raise Skipped(_('the trash refused it: %s')
                                      % error.message) from None
                    make_trash = True
                if make_trash:
                    kept_in = tools.move_to_made_trash(book)
                # The book as it was is in the trash: the new one is all that
                # is left in its folder, kept where it was written if it
                # cannot take the book's name.
                written_to, target = target, path
                try:
                    portability.rename_once_closed(os.replace, written_to,
                                                   into)
                except OSError as failure:
                    log.warning('"%s" went to the trash, but "%s", written in '
                                'its place, could not take its name: %s',
                                i18n.to_display_string(book),
                                i18n.to_display_string(written_to), failure)
                    raise
        progress(1.0)
        for name, why in left_out.items():
            log.warning('Left "%s" out of "%s": it could not be read: %s',
                        i18n.to_display_string(name),
                        i18n.to_display_string(path), why)
        return Converted({_member(page_files[file]): _member(name)
                          for file, name in written.items()},
                         before, os.stat(becomes).st_size, left_out,
                         moved_to=becomes if becomes != path else None,
                         kept_in=kept_in)
    finally:
        tools.remove_tree(directory)
        if target != path:
            # Stopped, or failed, before the new book took the old one's
            # place.
            with contextlib.suppress(FileNotFoundError):
                tools.remove_file(target)


def no_trash() -> str:
    """Why a book the trash would refuse is left as it was."""
    # TRANSLATORS: Why a book was left as it was, as the others.
    return _('there is no trash for it')


def can_repack(archive_type: "int | None") -> bool:
    """Whether a book of <archive_type> is one convert() can repack as
    a ZIP."""
    return archive_type in _PACKED_AS_FILES


def zip_name(path: str) -> str:
    """The name the book at <path> takes as a ZIP: its own, ending in
    .cbz for a comic book archive (.cbr, .cb7, .cbt), and in .zip for any
    other (.rar, .7z, .tar.gz)."""
    stem, extension = os.path.splitext(path)
    if os.path.splitext(stem)[1].lower() == '.tar':
        stem = os.path.splitext(stem)[0]
    return stem + ('.cbz' if extension.lower().startswith('.cb') else '.zip')


def _zip_target(path: str, archive_type: int) -> str:
    """Where the book at <path>, of <archive_type>, goes as a ZIP; raises
    Skipped where it cannot go there."""
    if archive_type in _ZIP_TYPES:
        return path
    becomes = zip_name(path)
    if os.path.islink(path):
        # Renamed, the link would point at nothing; the file it points
        # at would be renamed under the reader of the folder it is in.
        # TRANSLATORS: Why a book was left as it was, as the others.
        raise Skipped(_('a symbolic link, which would no longer lead to it'))
    if os.path.lexists(becomes):
        # TRANSLATORS: Why a book was left as it was, as the others; %s is
        # a file name, such as "Book.cbz".
        raise Skipped(_('%s is there already')
                      % i18n.to_display_string(os.path.basename(becomes)))
    return becomes


def _repacked_already(path: str, archive: archive_base.BaseArchive,
                      keep_extras: bool = False) -> bool:
    """Whether the ZIP at <path>, read by <archive>, is one a repack
    would leave as it is, told without unpacking or writing it: packed
    as a repack packs it, and no larger than writing it again would make
    it (archive_packer.zip_written_alike(), _repacked_in_place()).  A
    book repacked once is not unpacked, written and read back again
    only to be left.

    False for a ZIP whose files are not all pages and others written
    again under their names: one holding archives or no page, or one
    whose names MComix reads otherwise than zipfile does; those go the
    whole way, and are left or written for what it finds.
    """
    with archive_password.never_asked():
        try:
            names = {name for name in archive.list_contents()
                     if not name.endswith('/')}
        except Exception:
            return False
    if not any(image_tools.is_image_file(name) for name in names) \
            or any(archive_tools.is_archive_file(name) for name in names):
        return False
    try:
        with zipfile.ZipFile(path) as book:
            if names != {member.filename for member in book.infolist()
                         if not member.is_dir()}:
                return False
            return archive_packer.zip_written_alike(
                book, os.stat(path).st_size, keep_extras)
    except (zipfile.BadZipFile, NotImplementedError):
        return False


def _repacked_in_place(path: str, written_to: str, becomes: str,
                       before: int) -> None:
    """Put <written_to>, the book at <path> packed again as a ZIP, in its
    place at <becomes>.

    It holds every file the old archive held, byte for byte or its
    pages made smaller without loss, so the old archive is replaced, not
    kept in the trash as a shrunk book's is.  A ZIP is replaced where
    packing it again made it smaller, or packed it otherwise
    (_packed_alike()): a page stored rather than compressed again comes
    out a little larger and reads back many times faster.  A shrunk book
    comes here only where the book as it was is to be deleted rather
    than trashed.  Raises Skipped or OSError, with nothing changed,
    where it cannot be.
    """
    if becomes == path:
        if os.stat(written_to).st_size >= before \
                and _packed_alike(path, written_to):
            # TRANSLATORS: Why a book was left as it was, as the others.
            raise Skipped(_('a ZIP already, no smaller packed again'))
        portability.rename_once_closed(os.replace, written_to,
                                       tools.replaced_path(path))
        return
    if os.path.lexists(becomes):
        # Made while the book was being written.
        raise Skipped(_('%s is there already')
                      % i18n.to_display_string(os.path.basename(becomes)))
    portability.rename_once_closed(os.replace, written_to, becomes)
    try:
        portability.rename_once_closed(
            lambda old, _new: tools.remove_file(old), path, path)
    except OSError as failure:
        log.warning('"%s" was repacked as "%s", but could not be removed: %s',
                    i18n.to_display_string(path),
                    i18n.to_display_string(becomes), failure)


def _packed_alike(old: str, new: str) -> bool:
    """Whether the ZIP <new> holds the files of the ZIP <old> under the
    same names, each compressed the same way.

    What a repack of a ZIP no smaller still gains is how its files are
    packed: a JPEG or PNG page compressed again, or a file compressed
    with bzip2, LZMA or Zstandard, takes many times as long to read as
    one stored or deflated.  A ZIP that zipfile cannot read is not
    packed alike.  Folders are left out: the ZIP written again holds
    files only.
    """
    def methods(path: str) -> dict[str, int]:
        with zipfile.ZipFile(path) as book:
            return {info.filename: info.compress_type
                    for info in book.infolist() if not info.is_dir()}
    try:
        return methods(old) == methods(new)
    except (OSError, zipfile.BadZipFile, NotImplementedError):
        return False


def _member(name: str) -> str:
    """<name>, as the archive was listed or written on this system, as
    MComix keeps a member's name."""
    return name.replace(os.sep, '/')


def _unpack(archive: archive_base.BaseArchive,
            directory: str, stop: threading.Event,
            progress: Callable[[float], None],
            unwritable: "str | None" = None, any_page: str = ''
            ) -> tuple[list[str], list[str], dict[str, str]]:
    """Unpack everything <archive> holds into <directory>, and answer
    with the names of its pages, sorted, of everything else, and of the
    files that could not be read, to why.

    <unwritable>, where given, says why a book with PNG pages cannot be
    written: such a book is skipped for it once listed.  <any_page>,
    where given, has a book with any page at all count as such, as one
    to shrink or repack, and is why a book without one is skipped.

    A file that cannot be read is left out (archive_tools.extract_each);
    a failure that is the disk's and not the file's (archive_tools.NOT_THE_FILE)
    fails the book instead.

    The library never asks for a password, and neither does this: an
    encrypted book is skipped.  So is one with archives inside it, which
    MComix reads as if their pages were the book's own and would write
    back so, and one without a page that could become a WebP, before
    anything is unpacked.
    """
    with archive_password.never_asked() as withheld:
        try:
            names = [name for name in archive.list_contents()
                     if not name.endswith('/')]
            if withheld.wanted:
                # A 7z whose names are encrypted too lists nothing
                # without the password, which would read as a book
                # without pages.
                raise Skipped(_('encrypted'))
            if any(archive_tools.is_archive_file(name) for name in names):
                raise Skipped(_('archives inside'))
            pages = [name for name in names
                     if image_tools.is_image_file(name)
                     and not archive_tools.is_finder_file(name)]
            if any_page:
                if not pages:
                    raise Skipped(any_page)
            elif not any(archive_packer.may_shrink(name) for name in pages):
                raise Skipped(_('no PNG, GIF or JPEG pages'))
            if unwritable is not None:
                raise Skipped(unwritable)
            done = 0

            def unpacked(name: str) -> None:
                nonlocal done
                if stop.is_set():
                    raise archive_packer.Cancelled()
                done += 1
                progress(_UNPACKING * done / len(names))

            left_out = archive_tools.extract_each(
                archive, names, directory, unpacked,
                lambda error: _raise_unless_the_file(error, withheld.wanted))
        except (Skipped, archive_packer.Cancelled):
            raise
        except Exception as error:
            if withheld.wanted:
                raise Skipped(_('encrypted')) from error
            if isinstance(error, OSError):
                # A full disk, say, told as the system tells it.
                raise
            raise OSError(str(error)) from error
    if withheld.wanted:
        raise Skipped(_('encrypted'))
    for name in names:
        if name not in left_out \
                and not os.path.isfile(os.path.join(directory, name)):
            left_out[name] = 'nothing came out of it'
    for name in left_out:
        # What came out of a damaged file before it failed is no file.
        with contextlib.suppress(FileNotFoundError):
            tools.remove_file(os.path.join(directory, name))
    for name in names:
        if name not in left_out:
            _keep_date(archive, os.path.join(directory, name), name)
    pages = [name for name in pages if name not in left_out]
    tools.alphanumeric_sort(pages)
    listed = set(pages)
    return pages, [name for name in names
                   if name not in listed and name not in left_out], left_out


def _keep_date(archive: archive_base.BaseArchive, path: str,
               name: str) -> None:
    """Give the file unpacked at <path> the date its member <name> has
    in <archive>, so that a file written into the new archive as it was
    keeps it there; one with no date, or one the file system refuses,
    keeps the date it was unpacked at."""
    date = archive.member_date(name)
    if date is not None:
        with contextlib.suppress(OSError, OverflowError, ValueError):
            os.utime(path, (date, date))


def _raise_unless_the_file(error: Exception, encrypted: bool) -> None:
    """Raise what <error> tells of the book, unless it says only
    that the file being unpacked could not be read."""
    if encrypted:
        raise Skipped(_('encrypted')) from error
    if isinstance(error, OSError) \
            and error.errno in archive_tools.NOT_THE_FILE:
        raise error

# vim: expandtab:sw=4:ts=4

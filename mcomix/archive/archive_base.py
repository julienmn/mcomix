""" Base class for unified handling of various archive formats. Used for simplifying
extraction and adding new archive formats. """

import calendar
import datetime
import errno
import itertools
import lzma
import os
import re
import shutil
import sys
import threading
import time
import zipfile
import zlib
from collections.abc import Callable, Iterable, Iterator, Sequence
from typing import IO

from mcomix import portability
from mcomix import i18n
from mcomix import process
from mcomix import callback
from mcomix.archive import password as archive_password


def _zip_member_errors() -> tuple[type[Exception], ...]:
    errors: list[type[Exception]] = [
        OSError, EOFError, zipfile.BadZipFile, zlib.error, lzma.LZMAError]
    zstd = getattr(zipfile, 'zstd', None)
    if zstd is not None:
        errors.append(zstd.ZstdError)
    return tuple(errors)


#: How zipfile fails reading a damaged member of a ZIP archive, which it
#: decompresses as it reads: zlib.error for deflate, OSError for bzip2,
#: LZMAError, and from Python 3.14 ZstdError; BadZipFile for a CRC that
#: does not match, EOFError for data cut short.  The handlers that read
#: the documents in a ZIP themselves (KFX-ZIP, EPUB) take any of them
#: for a member they cannot read.
ZIP_MEMBER_ERRORS = _zip_member_errors()


def zip_member_date(info: zipfile.ZipInfo) -> float | None:
    """When a ZIP's member was last modified, in seconds since the epoch,
    or None for a date no calendar has.  It is local time, as a ZIP keeps
    it: no zone is recorded."""
    try:
        return datetime.datetime(*info.date_time).timestamp()
    except (ValueError, OverflowError, OSError):
        return None


class HandlerUnusable(Exception):
    """Raised by a handler that is installed but, on opening an archive,
    turns out not to work at all.  The handler reports itself unavailable
    from then on, and archive_tools tries the next one for the format."""


#: The longest name a file can have, in bytes of UTF-8: what Linux' file
#: systems allow, and never more than Windows' 255 UTF-16 units.
_LONGEST_NAME = 255
#: Of a name shortened, the most bytes the numbers left out may take.
_NUMBERS_KEPT = 48
#: A longer "extension" is the end of the name that happens to follow a dot.
_LONGEST_EXTENSION = 16


#: Whether the file system that pages are unpacked to takes two names
#: that differ only in case for one file, as Windows' and macOS' do
#: unless told otherwise.
_CASE_BLIND = sys.platform in ('win32', 'darwin')

#: Whether the file system keeps the names of devices, as Windows does.
_DEVICES_NAMED = sys.platform == 'win32'

#: The names Windows keeps for devices, with or without an extension:
#: a page called CON.jpg or aux.png cannot be a file there.
_DEVICE_NAMES = frozenset(
    ['CON', 'PRN', 'AUX', 'NUL', 'CONIN$', 'CONOUT$']
    + ['%s%s' % (port, number) for port in ('COM', 'LPT')
       for number in '123456789\u00b9\u00b2\u00b3'])


def safe_name(filename: str) -> str:
    """<filename> as a file can be called on this platform's disks.

    Characters that cannot be in a name become underscores, a part
    too long to be a file's name is shortened (fit_name()), and a
    part Windows keeps for a device gets an underscore in front.  A
    name that would climb out of the folder it is put in - absolute,
    or with ".." in it - is kept inside.
    """
    unsafe_chars = portability.invalid_filesystem_chars()
    translation_table = {}
    replacement_char = '_'
    for char in unsafe_chars:
        translation_table[ord(char)] = replacement_char

    new_name = filename.translate(translation_table)

    # Make sure the filename does not contain portions that might
    # traverse directories, i.e. do not allow absolute paths
    # and paths containing ../
    # Note that str.lstrip() cannot be used to drop the leading "../"
    # and separators here, as it strips a set of characters rather than
    # a prefix, and would eat the leading dot of names like ".foo.jpg".
    normalized = os.path.splitdrive(os.path.normpath(new_name))[1]
    parts = [fit_name(part) for part in normalized.split(os.sep)
             if part not in ('', os.curdir, os.pardir)]
    if _DEVICES_NAMED:
        parts = ['_' + part
                 if part.split('.')[0].rstrip(' ').upper() in _DEVICE_NAMES
                 else part for part in parts]
    return os.sep.join(parts)


def file_key(name: str) -> str:
    """<name> as the file system tells files apart: two names with the
    same key are one file once unpacked."""
    return name.casefold() if _CASE_BLIND else name


def fit_name(name: str) -> str:
    """<name>, one part of a path, cut to what a file system can hold.

    An archive can hold a name no file can have, as 90 Japanese
    characters already are, and a page has to be a file to be read.

    The same name always comes out the same, as bookmarks and the last
    page read need.  The name has to go on saying what the page is:
    the extension for what kind of file it is, the start for the reader,
    and the numbers from the part cut out for the order, since the end
    of a long name is what tells its pages apart.  The checksum keeps
    two names apart that differ only in what was cut out.
    """
    encoded = name.encode('utf-8', 'surrogatepass')
    if len(encoded) <= _LONGEST_NAME:
        return name
    stem, extension = os.path.splitext(name)
    if len(extension.encode('utf-8', 'surrogatepass')) > _LONGEST_EXTENSION:
        stem, extension = name, ''
    checksum = '~%08x' % zlib.crc32(encoded)
    # Two tildes, the numbers and the checksum after the start of the
    # name; a cut through a character drops what is left of it, which
    # only leaves the name shorter.
    room = (_LONGEST_NAME - len(checksum) - 1 - _NUMBERS_KEPT
            - len(extension.encode('utf-8', 'surrogatepass')))
    start = stem.encode('utf-8', 'surrogatepass')[:room].decode('utf-8', 'ignore')
    numbers = ' '.join(re.findall(r'\d+', stem[len(start):])).encode(
        'utf-8')[-_NUMBERS_KEPT:].decode('utf-8', 'ignore')
    return '%s~%s%s%s' % (start, numbers, checksum, extension)


#: What a folder has left when an outside program could not write a file
#: of a size nobody knows there, for the folder to count as full.
_LEAST_ROOM = 1 << 20


def raise_if_no_room(path: str, size: int | None = None) -> None:
    """Raise as the system does over a full disk, where the folder of
    <path> has less room left than the <size> bytes of the file an
    outside program has just failed to write there, or next to none
    where the size is not known.

    Such a program says why it failed in words of its own, if at all,
    and a full folder is to be told to the reader as it is for the
    formats MComix writes itself.
    """
    try:
        free = shutil.disk_usage(os.path.dirname(path)).free
    except OSError:
        return
    if free < (_LEAST_ROOM if size is None else size):
        raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), path)


class BaseArchive:
    """ Base archive interface. All filenames passed from and into archives
    are expected to be Unicode objects. Archive files are converted to
    Unicode with some guess-work. """

    # True if concurrent calls to extract is supported.
    support_concurrent_extractions = False
    #: The memory, in bytes, that each extraction thread costs besides
    #: the thread: 0, unless each thread drives a process of its own.
    extraction_thread_memory = 0
    #: The program or Python module this handler needs, by the name the
    #: reader would install it under; None for a format Python reads
    #: itself.  Named to a reader whose MComix has no handler for an
    #: archive.
    helper: str | None = None

    def __init__(self, archive: str) -> None:
        assert isinstance(archive, str), "File should be an Unicode string."

        self.archive = archive
        self._password: str | None = None
        self._event = threading.Event()
        #: What takes the password prompt down while it is up: see
        #: stop_waiting().
        self._withdraw_prompt: Callable[[], None] | None = None
        #: When each member was last modified, as the archive records
        #: it, in seconds since the epoch: filled in while listing, by
        #: the name the format itself gives the member, by the handlers
        #: whose format keeps a date.
        self._dates: dict[str, float] = {}
        if self.support_concurrent_extractions:
            # When multiple concurrent extractions are supported,
            # we need a lock to handle concurent calls to _get_password.
            self._lock = threading.Lock()
            self._waiting_for_password = False

    def iter_contents(self) -> Iterator[str]:
        """ Lists the archive contents.  A base archive holds nothing;
        every handler overrides this with a generator of its own.
        """
        return iter(())

    def list_contents(self) -> list[str]:
        """ Returns a list of unicode filenames relative to the archive root.
        These names do not necessarily exist in the actual archive since they
        need to saveable on the local filesystems, so some characters might
        need to be replaced. """

        return list(self.iter_contents())

    def extract(self, filename: str, destination_dir: str) -> None:
        """ Extracts the file specified by <filename>. This filename must
        be obtained by calling list_contents(). The file is saved to
        <destination_dir>. """

        assert isinstance(filename, str) and \
            isinstance(destination_dir, str)

    def iter_extract(self, entries: Iterable[str], destination_dir: str) -> Iterator[str]:
        """ Generator to extract <entries> from archive to <destination_dir>. """
        wanted = set(entries)
        for filename in self.iter_contents():
            if filename not in wanted:
                continue
            self.extract(filename, destination_dir)
            yield filename
            wanted.remove(filename)
            if not wanted:
                break

    def member_date(self, name: str) -> float | None:
        """When member <name>, as the listing gave it, was last
        modified, in seconds since the epoch: None where the format
        keeps no date, or the listing has not reached the member."""
        return self._dates.get(name)

    def close(self) -> None:
        """ Closes the archive and releases held resources. """

        pass

    @staticmethod
    def is_available() -> bool:
        """ Whether this archiver can be used.  Handlers that need an
        external program or an optional module override this. """
        return True

    def is_solid(self) -> bool:
        """ Returns True if the archive is solid and extraction should be done
        in one pass. """
        return False

    def _replace_invalid_filesystem_chars(self, filename: str) -> str:
        """ <filename> made safe to extract to: safe_name(). """
        return safe_name(filename)

    @staticmethod
    def _next_free_name(name: str, taken: set[str]) -> str:
        """The first of name~2.jpg, name~3.jpg and on that nothing holds.

        <taken> holds the file_key() of each name given out.
        """
        folder, file_name = os.path.split(name)
        stem, extension = os.path.splitext(file_name)
        for number in itertools.count(2):
            free = os.path.join(folder, fit_name(
                '%s~%d%s' % (stem, number, extension)))
            if file_key(free) not in taken:
                return free
        raise AssertionError('itertools.count() does not end')

    def _create_directory(self, directory: str) -> None:
        """ Recursively create a directory if it doesn't exist yet.

        Extraction threads may make the same one at the same time. """
        os.makedirs(directory, exist_ok=True)

    def _create_file(self, dst_path: str) -> IO[bytes]:
        """ Open <dst_path> for writing, making sure base directory exists. """
        dst_dir = os.path.dirname(dst_path)
        # Create directory if it doesn't exist
        self._create_directory(dst_dir)
        return open(dst_path, 'wb')

    @callback.Callback
    def _password_required(self) -> None:
        """ Asks the user for a password and sets <self._password>.
        If <self._password> is None, no password has been requested yet.
        If an empty string is set, assume that the user did not provide
        a password.

        The dialog is not waited for here.  This runs on the main thread,
        by way of the Callback decorator, while the thread that wanted the
        password waits on <self._event> in _get_password(). """
        if self._event.is_set():
            # stop_waiting() answered before this turn of the main loop
            # came: the book was closed as it was being opened.
            return

        def got_password(password: str | None) -> None:
            self._withdraw_prompt = None
            self._password = password if password is not None else ""
            if self._password:
                archive_password.remember(self.archive, self._password)
            self._event.set()

        self._withdraw_prompt = archive_password.ask_for_password(
            self.archive, got_password)

    def stop_waiting(self) -> None:
        """Answer a password still being asked for with none, and take
        its prompt down.

        Called on the main thread before the threads working through the
        archive are joined, as the book closes, another opens or MComix
        quits.  A thread waiting for the password waits for the main
        loop to deliver the reader's answer, and the main thread was
        then waiting for that thread: MComix hung, its window gone, the
        prompt on screen and the book's unpacked pages left behind.

        The archive is not read again afterwards, so a thread that comes
        to ask only later finds the answer given too."""
        if self._event.is_set():
            return
        if self._password is None:
            self._password = ''
        self._event.set()
        withdraw, self._withdraw_prompt = self._withdraw_prompt, None
        if withdraw is not None:
            withdraw()

    def forget_password(self) -> None:
        """Forget the password kept for this archive, if it used one:
        something would not unpack, and a wrong password kept for the
        session would leave the book unreadable until MComix closed."""
        if self._password:
            archive_password.forget(self.archive)

    def _get_password(self) -> str:
        """ Returns the password for this archive, asking for it once if it
        has not been asked for yet.  Blocks until the dialog is answered.

        Inside archive_password.never_asked() nothing is asked and the
        answer is no password, which is not remembered: a prompt the
        reader does ask for, by opening the book, still comes. """
        if self._password is None and archive_password.withheld_here():
            # A password typed earlier is not used either: what works
            # through archives unasked - thumbnails, the library - would
            # write the pages of an encrypted book to a shared cache.
            return ''
        if self._password is None:
            remembered = archive_password.remembered(self.archive)
            if remembered is not None:
                self._password = remembered
                # Answered, for every later call too: a handler that
                # wants the password for each page comes back here and
                # would wait for an answer nobody was asked for.
                self._event.set()
                return remembered
        ask_for_password = self._password is None
        # Don't trigger concurrent password dialogs.
        if ask_for_password and self.support_concurrent_extractions:
            with self._lock:
                if self._waiting_for_password:
                    ask_for_password = False
                else:
                    self._waiting_for_password = True
        if ask_for_password:
            self._password_required()
        if threading.current_thread() is threading.main_thread():
            # The prompt is answered by the main loop, and this is the
            # thread that runs it: the library lists an archive it adds
            # here, between turns of the loop.  Waiting on the event
            # stopped the only loop that could set it, and MComix froze
            # with the prompt on screen, so turn the loop until then.
            from gi.repository import GLib
            context = GLib.MainContext.default()
            while not self._event.is_set():
                context.iteration(True)
        self._event.wait()
        # got_password() sets the event only after assigning the password,
        # so by here it is a string, empty if the user gave none.
        assert self._password is not None
        return self._password


def name_encoding(raw_names: Sequence[bytes], fallback: str) -> str:
    """The encoding the member names <raw_names> were written in.

    An archive format that does not say - a zip name without its UTF-8
    flag, any tar name - holds whatever the program that wrote it used:
    UTF-8 from most tools of the last twenty years, the code page of its
    language from Windows, and a DOS code page from DOS and from
    Windows' zip folders.  UTF-8 is taken if every name is UTF-8.
    Otherwise the choice is between chardet's guess at all the names at
    once, where it is installed (one name is too short to tell a code
    page by: it read a Shift-JIS "表紙.jpg" as Windows-1252), the DOS
    code pages and <fallback>, which has to decode any byte, by what
    reads them best (i18n.best_decoding()), chardet's guess first.
    """
    if i18n.best_decoding(raw_names, ['utf-8']) is not None:
        return 'utf-8'
    candidates = []
    guessed = i18n.guess_encoding(b'\n'.join(raw_names), sure=True)
    if guessed is not None:
        candidates.append(guessed)
    candidates.extend(i18n.DOS_CODE_PAGES)
    candidates.append(fallback)
    return i18n.best_decoding(raw_names, candidates) or fallback


def surrogate_name_decoder(names: Sequence[str]) -> Callable[[str], str]:
    """How to read back those of <names> that are not UTF-8.

    tarfile, and the 7z handler, read a name as UTF-8 and keep the bytes
    they cannot as lone surrogates, which GTK refuses in a label or a
    title and the log refuses to write.  Those names are turned back into their bytes and
    read in the encoding name_encoding() finds for all of
    them, Latin-1 where it finds none: that reads any byte, so what is
    listed is always text that can be shown.
    """
    raw = [name.encode('utf-8', 'surrogateescape') for name in names
           if _has_surrogates(name)]
    if not raw:
        return lambda name: name
    chosen = name_encoding(raw, 'latin-1')

    def decode(name: str) -> str:
        if not _has_surrogates(name):
            return name
        return name.encode('utf-8', 'surrogateescape').decode(chosen)
    return decode


def _has_surrogates(name: str) -> bool:
    """Whether <name> holds bytes tarfile could not read as UTF-8."""
    try:
        name.encode('utf-8')
    except UnicodeEncodeError:
        return True
    return False


class NonUnicodeArchive(BaseArchive):
    """ Base class for archives that manage a conversion of byte member names ->
    Unicode member names internally. Required for formats that do not provide
    wide character member names. """

    def __init__(self, archive: str) -> None:
        super().__init__(archive)
        # Maps Unicode names to regular names as expected by the original archive format
        self.unicode_mapping: dict[str, str] = {}
        #: The name each member was listed under, and the file_key()s
        #: of those names: two members whose names come out as one file
        #: - the same in another case where the file system ignores
        #: case, or once made safe to write - are both pages.
        self._listed_as: dict[str, str] = {}
        self._keys_listed: set[str] = set()

    def _unicode_filename(self, filename: str,
                          conversion_func: Callable[[str], str] = i18n.to_unicode) -> str:
        """ Instead of returning archive members directly, map each filename through
        this function first to convert them to Unicode. """

        if filename in self._listed_as:
            return self._listed_as[filename]
        unicode_name = conversion_func(filename)
        safe_name = self._replace_invalid_filesystem_chars(unicode_name)
        if file_key(safe_name) in self._keys_listed:
            # Page1.jpg beside page1.jpg on Windows: unpacked under
            # one name, the second written over the first, both pages
            # showed the second.
            safe_name = self._next_free_name(safe_name, self._keys_listed)
        self._keys_listed.add(file_key(safe_name))
        self._listed_as[filename] = safe_name
        self.unicode_mapping[safe_name] = filename
        return safe_name

    def _original_filename(self, filename: str) -> str:
        """ Map Unicode filename back to original archive name.  Names that
        were never listed have no mapping, and stand for themselves. """
        return self.unicode_mapping.get(filename, filename)

    def member_date(self, name: str) -> float | None:
        """As BaseArchive.member_date(), whose dates are kept by the
        name inside the archive rather than the one listed."""
        return self._dates.get(self._original_filename(name))


def local_timestamp(text: str) -> float | None:
    """The time "YYYY-MM-DD HH:MM:SS" in <text>, local time as archivers
    print it, in seconds since the epoch; anything after the seconds
    (a fraction) is left out.  None for text that is not such a time."""
    try:
        return datetime.datetime.strptime(
            text.strip()[:19], '%Y-%m-%d %H:%M:%S').timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def today_shifted_timestamp(text: str) -> float | None:
    """The time "YYYY-MM-DD HH:MM:SS" in <text>, as 7z prints a time
    the archive keeps in UTC: moved into local time by the offset from
    UTC in force now, rather than the one in force on that date, so a
    date in winter came out an hour late in summer.  In seconds since
    the epoch; None for text that is not such a time."""
    try:
        shown = datetime.datetime.strptime(text.strip()[:19],
                                           '%Y-%m-%d %H:%M:%S')
    except ValueError:
        return None
    offset = time.localtime().tm_gmtoff
    return calendar.timegm(shown.timetuple()) - offset


def dos_timestamp(packed: int) -> float | None:
    """The time a DOS date and time packed into 32 bits stand for, the
    date in the high half, local time, in seconds since the epoch.  None
    where the fields are not a time."""
    date, clock = packed >> 16, packed & 0xFFFF
    try:
        return datetime.datetime(
            (date >> 9) + 1980, (date >> 5) & 15, date & 31,
            clock >> 11, (clock >> 5) & 63, (clock & 31) * 2).timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def utf8_environment() -> dict[str, str] | None:
    """The environment an external archiver runs in: MComix' own, in a
    UTF-8 locale.

    unrar and unzip write the names they list in the character set of
    their locale, and read the names they are given the same way, while
    MComix reads their listings as UTF-8.  Under C, unrar wrote every
    letter outside ASCII as '?' and unzip as '#U' and its code, and
    under a Latin-1 locale neither listing was UTF-8 at all.  C.UTF-8 is
    there on any glibc from 2.35 and on musl; where it is not, the C
    library falls back to C, which is no worse than before.  Windows has
    no such locale, and its archivers speak the console's code page.
    """
    if sys.platform == 'win32':
        return None
    return dict(os.environ, LC_ALL='C.UTF-8')


class ExternalExecutableArchive(NonUnicodeArchive):
    """ For archives that are extracted by spawning an external
    application. """

    # Since we're using an external program for extraction,
    # concurrent calls are supported.
    support_concurrent_extractions = True

    def __init__(self, archive: str) -> None:
        super().__init__(archive)
        # Flag to determine if list_contents() has been called
        # This builds the Unicode mapping and is likely required
        # for extracting filenames that have been internally mapped.
        self.filenames_initialized = False

    @property
    def _executable(self) -> str:
        """ The executable, for the code paths that have already found
        _get_executable() answers.  Raising here names the invariant
        rather than letting None into an argument vector. """
        executable = self._get_executable()
        if not executable:
            raise ValueError('%s has no executable to run.' % type(self).__name__)
        return executable

    def _get_executable(self) -> str | None:
        """ Returns the executable's name or path. Return None if no executable
        was found on the system. """
        raise NotImplementedError("Subclasses must override _get_executable.")

    def _get_list_arguments(self) -> list[str]:
        """ Returns an array of arguments required for the executable
        to produce a list of archive members. """
        raise NotImplementedError("Subclasses must override _get_list_arguments.")

    def _get_extract_arguments(self) -> list[str]:
        """ Returns an array of arguments required for the executable
        to extract a file to STDOUT. """
        raise NotImplementedError("Subclasses must override _get_extract_arguments.")

    def _parse_list_output_line(self, line: str) -> str | None:
        """ Parses the output of the external executable's list command
        and return either a file path relative to the archive's root,
        or None if the current line doesn't contain any file references. """

        return line

    def _flush_pending_entry(self) -> str | None:
        """The entry the parser is still holding back, if it was a file.

        A listing that names an entry on one line and says what it *is*
        on a later one - which both 7z and rar do, and which is the only
        way to tell a directory from a file - cannot be parsed by
        returning each name as it is read.  Such a parser holds the name
        back until the next entry begins, and this hands over whichever
        one it was still holding when the listing ended.  A parser that
        decides on the spot holds nothing back.
        """
        return None

    def iter_contents(self) -> Iterator[str]:
        if not self._get_executable():
            return

        proc = process.popen([self._executable] +
                             self._get_list_arguments() +
                             [self.archive], env=utf8_environment())
        assert proc.stdout is not None
        try:
            for raw_line in proc.stdout:
                # The listing is read as bytes, as the encoding the external
                # tool uses for member names is not known in advance.
                line = i18n.to_unicode(raw_line).rstrip('\r\n')
                filename = self._parse_list_output_line(line)
                if filename is not None:
                    yield self._unicode_filename(filename)
            pending = self._flush_pending_entry()
            if pending is not None:
                yield self._unicode_filename(pending)
        finally:
            proc.stdout.close()
            proc.wait()

        self.filenames_initialized = True

    def _ready_to_extract(self) -> bool:
        """Whether there is a program to extract with, listing the
        archive first where that has not been done: the listing is what
        maps the names handed out back to the ones the archive holds."""
        if not self._get_executable():
            return False
        if not self.filenames_initialized:
            self.list_contents()
        return True

    def extract(self, filename: str, destination_dir: str) -> None:
        """ Extract <filename> from the archive to <destination_dir>. """
        assert isinstance(filename, str) \
            and isinstance(destination_dir, str)

        if not self._ready_to_extract():
            return

        self._write_output_of(
            [self._executable] + self._get_extract_arguments()
            + [self.archive, self._original_filename(filename)],
            os.path.join(destination_dir, filename))

    def _read_from_stream(self, stored: str, filename: str,
                          destination_dir: str) -> bool:
        """Whether <stored>, the name the member <filename> is stored
        under, holds a '*' or '?', and the member was therefore read out
        of the whole archive printed by iter_extract() into
        <destination_dir>.

        unrar and 7z take a name they are given for a wildcard: asked for
        "f?o.jpg", each prints foo.jpg as well, and unrar also a/foo.jpg,
        run together as one file.  Only for a handler whose iter_extract()
        does not call extract().
        """
        if '*' not in stored and '?' not in stored:
            return False
        for _ in self.iter_extract([filename], destination_dir):
            pass
        return True

    def _write_output_of(self, command: Sequence[str], path: str) -> int:
        """Run <command>, write what it prints to the file <path>, and
        answer with its exit code.

        Read through a pipe and written from here, rather than by the
        program into the file: unrar and lha leave as though all were
        well when what they print finds no room, and the page was then
        an empty file nobody had been told of.
        """
        proc = process.popen(command, env=utf8_environment())
        assert proc.stdout is not None
        try:
            with self._create_file(path) as output:
                shutil.copyfileobj(proc.stdout, output)
        finally:
            proc.stdout.close()
        return proc.wait()


class DisabledArchive(BaseArchive):
    """Returned to indicate that a requested archiver is unavailable."""

    @staticmethod
    def is_available() -> bool:
        """Status of this archiver (always false)."""
        return False

# vim: expandtab:sw=4:ts=4

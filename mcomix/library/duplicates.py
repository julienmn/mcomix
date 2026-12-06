"""duplicates.py - Which books of the library are copies of each other.

Read off the fingerprints (mcomix.library.fingerprint), three ways, from
the surest:

- the same file: of the same size, and the same hash of every byte,
  which is made only for books whose size another book shares;
- the same pages packed again: the same number of pages, and the same
  files for the pages sampled - a CBR made a CBZ, a book unpacked and
  packed again;
- similar: at least two of the pages sampled of one book are close to
  two of the other's (difference() no more than NEAR, or close once
  their sides are moved), each pair in the same order, all turned or
  mirrored the same way - a book scanned again, cut a little closer,
  with a scanner's tag, compressed again, resized, in grey, with a
  frame, a page put in front or added at the end, or mirrored for the
  other reading direction.  A book of a single page with something on
  it among those sampled needs that page alone, and joins no group
  where it is alike books of two.

And, apart, the books whose covers alone look the same, for the reader
to go through by hand (search()).

Two books are compared only where a page of one shares three of the
five parts of a coarse hash with a page of the other (a cover also cut
a little closer) and is the same page, so the search does not compare
every page with every other: a
library of 20,000 books has 200 million pairs.  Those two books then
compare each page with each, as a page cut a little elsewhere may share
too little of its hash.  A page that a great many books share - a group's
credits, a publisher's blank - tells nothing about whether they are
copies, and is passed over; so is a page with nothing on it, which
every other page with nothing on it matches.
"""

import collections
import dataclasses
import enum
import itertools
import math
import operator
import os
import threading

from collections.abc import Callable, Iterable, Mapping, Sequence

from PIL import Image

from mcomix.library.fingerprint import PICTURE_SIDE, Fingerprint, Sample
from mcomix.library.fingerprint import difference, is_plain

#: The most two pages may differ (fingerprint.difference(), of 255) and
#: still be the same page.  Copies of one page made the ways the module
#: says lie under 5 apart, other pages over 60.
NEAR = 12.0

#: Two pages that differ by more than NEAR but no more than this are
#: compared again with their sides moved, _MOVE of the side at a time
#: up to _MOVES of them, and their levels evened out: a book scanned
#: again is cut a little elsewhere, and a scanner's tag in a corner
#: stretches the levels of the whole page.  Measured on drawn pages, on
#: white and edge to edge, and their copies cut 2% to 8% on each side,
#: 4% to 8% on one, with a tag up to the width of the page and 8% of its
#: height: the copies lay 3 to 34 apart as they are and under 14 moved;
#: 79,800 pairs of pages that are not copies lay over 36 apart as they
#: are, and over 23 moved.
_WORTH_MOVING = 40.0
_NEAR_MOVED = 15.0
_MOVE = 0.025
_MOVES = 4

#: The spread of grey levels, as their standard deviation, that pages
#: are evened out to before they are compared moved.
_EVEN_SPREAD = 50.0

#: How many books besides the two, and their copies, may hold a cover
#: they share for them to be joined as SAME_COVER: three scans of one
#: book are, the chapters behind one group's credits page are not, once
#: there are more than four of them.
_COVER_HOLDERS = 2

#: How many of a book's first pages with something on them may be its
#: cover: a page of credits may be put in front.
_COVER_PAGES = 2

#: A page close to pages of more books than this is one they share
#: without being copies, and is no reason to take them for copies.
_COMMON = 32

#: The side of the grid of a page's coarse hash, a bit for each cell:
#: whether the cell is lighter than the page's median.
_HASH_SIDE = 8

#: The bits of each part of the coarse hash, and how many of the parts
#: two pages must share to be compared.  Measured on drawn pages and
#: their copies (half the size, a third the size as JPEG at quality
#: 20, JPEG and WebP compressed again, in grey, in a frame): the copies
#: kept 3 to 5 of the 5 parts, and pages that are not copies shared two
#: in 3 of 10,000 pairs.  A page is filed under each choice of that
#: many parts, so that a page found under one of them shares them.
_PART_BITS = 12
_PARTS_SHARED = 3

#: The cuts, in _MOVE of a side (left, top, right, bottom), of the
#: picture of a book's cover pages (_COVER_PAGES) that are looked up as
#: well as the picture itself: a page scanned again is cut a little
#: elsewhere, or a scanner's tag keeps its border from being cut, and
#: its coarse hash then shares too little with its copy's to bring the
#: two together, though they are the same page compared
#: (_moved_difference()).  Of 1,200 copies of 150 drawn pages - cut 2%
#: to 8% on each side or on one, tagged, half the size, as JPEG - 699
#: shared a key with their page, 1,035 with these cuts too; of 44,850
#: pairs of pages that are not copies, 3 shared one, and 6.  Only the
#: covers, and only in the first _CUT_TURNS turns: on every page and in
#: every turn, the search took 2.7 times as long.
_LOOKED_UP_CUTS = ((1, 1, 1, 1), (2, 2, 2, 2), (2, 0, 0, 0),
                   (0, 2, 0, 0), (0, 0, 2, 0), (0, 0, 0, 2))
#: How many of _TURNS, from the first, the cuts are looked up in: as it
#: is and mirrored.  Mirrored, 23 of 160 covers mirrored and cut 3%, 1%,
#: 5% and 2% were missed instead of 83, for a sixth more of the
#: search's time.
_CUT_TURNS = 2

#: A choice of parts of the coarse hash that this many pages share is
#: left out of the search, to keep it from comparing all of them with
#: each other; their other parts still bring a page and its copy
#: together.
_CROWDED = 256

#: The ways a page may be turned or mirrored, the first leaving it be.
_TURNS = (None, Image.Transpose.FLIP_LEFT_RIGHT,
          Image.Transpose.FLIP_TOP_BOTTOM, Image.Transpose.ROTATE_90,
          Image.Transpose.ROTATE_180, Image.Transpose.ROTATE_270,
          Image.Transpose.TRANSPOSE, Image.Transpose.TRANSVERSE)

#: For each of _TURNS, by its place, the place of the one that turns a
#: page back.
_TURNED_BACK = (0, 1, 2, 5, 4, 3, 6, 7)


def _turner(turn: Image.Transpose | None
            ) -> Callable[[bytes], tuple[int, ...]] | None:
    """What puts the bits of a page's coarse hash, in the grid's order,
    in the order of the grid turned <turn>; None where it is not."""
    if turn is None:
        return None
    cells = Image.frombytes('L', (_HASH_SIDE, _HASH_SIDE), bytes(
        range(_HASH_SIDE ** 2))).transpose(turn).tobytes()
    return operator.itemgetter(*cells)


_TURNERS = tuple(_turner(turn) for turn in _TURNS)

#: Where each part of the coarse hash starts, and each choice of
#: _PARTS_SHARED of them, by their places.
_PART_STARTS = range(0, _HASH_SIDE ** 2 - _PART_BITS + 1, _PART_BITS)
_CHOICES = tuple(itertools.combinations(range(len(_PART_STARTS)),
                                        _PARTS_SHARED))


class Likeness(enum.IntEnum):
    """How sure it is that books are copies, the surest least."""
    SAME_FILE = 0
    SAME_PAGES = 1
    SIMILAR = 2
    #: Only the covers look the same: another volume or edition behind
    #: the same picture as likely as a copy, offered to be gone through
    #: by hand (search()).
    SAME_COVER = 3


@dataclasses.dataclass(frozen=True)
class Group:
    """Books that are copies of each other, by their ids in order, and
    how sure that is: as sure as the least sure of the links that joined
    them."""
    books: tuple[int, ...]
    likeness: Likeness


@dataclasses.dataclass(frozen=True)
class Found:
    """What search() found: the <groups> of copies, and the same
    <with_covers> joined to the books whose covers alone look the same
    as theirs, and to each other."""
    groups: list[Group]
    with_covers: list[Group]


def find(fingerprints: Mapping[int, Fingerprint],
         digest_of: Callable[[int, Fingerprint], bytes | None],
         stop: threading.Event | None = None,
         covers: bool = False) -> list[Group]:
    """The groups of copies among the books of <fingerprints>, by their
    ids, the largest group first; with <covers>, joined to the books
    whose covers alone look the same (search())."""
    found = search(fingerprints, digest_of, stop)
    return found.with_covers if covers else found.groups


def search(fingerprints: Mapping[int, Fingerprint],
           digest_of: Callable[[int, Fingerprint], bytes | None],
           stop: threading.Event | None = None) -> Found:
    """The groups of copies among the books of <fingerprints>, by their
    ids, the largest group first, without and with the books whose
    covers alone look the same.

    <digest_of> answers with the hash of a book's whole file, or None
    where it has none (the file is gone, or the search was stopped); it
    is asked only of books whose size another shares.  Once <stop> is
    set the search ends with the groups found so far.

    A copy whose pages after the cover were taken out, or whose pages
    are another scan's than its cover, shares only its cover: one page,
    which joins no copies, as another volume behind the same picture
    shares it too.  So those books are joined apart, as SAME_COVER, for
    the reader to go through: books whose first or second page with
    something on it is the same page, which no more than
    _COVER_HOLDERS books besides theirs hold - not a group's credits in
    front of each of its books.
    """
    joined = _Joins()
    _join_same_files(fingerprints, digest_of, joined, stop)
    _join_same_pages(fingerprints, joined)
    covers: list[tuple[int, int]] = []
    if stop is None or not stop.is_set():
        covers = _join_similar(fingerprints, joined, stop)
    groups = _groups(joined)
    for book, other in covers:
        joined.join(book, other, Likeness.SAME_COVER)
    return Found(groups, _groups(joined))


def _groups(joined: "_Joins") -> list[Group]:
    groups = [Group(tuple(sorted(books)), likeness)
              for books, likeness in joined.groups()]
    groups.sort(key=lambda group: (-len(group.books), group.books))
    return groups


def to_keep(books: Sequence[int],
            fingerprints: Mapping[int, Fingerprint]) -> int:
    """Which of <books>, copies of each other, to keep: the one of most
    pages, then of the largest first page, then the smallest file; the
    first of those alike in all three."""
    def rank(book: int) -> tuple[int, int, int]:
        made = fingerprints[book]
        cover = made.samples[0] if made.samples else None
        area = cover.width * cover.height if cover is not None else 0
        return made.pages, area, -made.size
    return max(books, key=rank)


def _file_of(path: str) -> tuple[int, int] | str:
    """What tells the file at <path> from every other: its device and
    its number there, the same for each name of a hard link and for
    whatever a symbolic link leads to; or its resolved path where it
    cannot be read, or its file system numbers no file (0, as FAT on
    Windows)."""
    try:
        found = os.stat(path)
    except OSError:
        found = None
    if found is None or not found.st_ino:
        return os.path.normcase(os.path.realpath(path))
    return (found.st_dev, found.st_ino)


def other_ways_in(books: Mapping[int, str]) -> set[int]:
    """The books of <books> (id to path) whose paths lead to the file of
    another of them: through a symbolic link, or as another name of a
    hard link.

    A link takes no room and was made on purpose, so it is no copy to
    offer for the trash: moving one name of a hard link there frees
    nothing.  Of the paths to one file, the first by id that goes
    through no symbolic link is not among these, or the first by id
    where every one goes through one, as where the library lies in a
    linked folder."""
    ways: dict[tuple[int, int] | str, list[int]] = {}
    for book in sorted(books):
        ways.setdefault(_file_of(books[book]), []).append(book)
    others: set[int] = set()
    for found in ways.values():
        if len(found) > 1:
            kept = next(
                (book for book in found
                 if os.path.normcase(books[book])
                 == os.path.normcase(os.path.realpath(books[book]))),
                found[0])
            others.update(book for book in found if book != kept)
    return others


class _Joins:
    """The books joined so far, and how surely, as a union-find."""

    def __init__(self) -> None:
        self._parent: dict[int, int] = {}
        self._likeness: dict[int, Likeness] = {}

    def root(self, book: int) -> int:
        parent = self._parent.setdefault(book, book)
        while parent != book:
            grand = self._parent[parent]
            self._parent[book] = grand
            book, parent = parent, grand
        return book

    def same(self, one: int, other: int) -> bool:
        return self.root(one) == self.root(other)

    def join(self, one: int, other: int, likeness: Likeness) -> None:
        one, other = self.root(one), self.root(other)
        weakest = max([likeness, *(self._likeness[root] for root in
                                   (one, other) if root in self._likeness)])
        if one != other:
            self._parent[other] = one
            self._likeness.pop(other, None)
        self._likeness[one] = weakest

    def groups(self) -> Iterable[tuple[list[int], Likeness]]:
        members: dict[int, list[int]] = collections.defaultdict(list)
        for book in self._parent:
            members[self.root(book)].append(book)
        for root, books in members.items():
            if len(books) > 1:
                yield books, self._likeness[root]


def _join_runs(runs: Iterable[list[int]], joined: _Joins,
               likeness: Likeness) -> None:
    for books in runs:
        for book in books[1:]:
            joined.join(books[0], book, likeness)


def _join_same_files(fingerprints: Mapping[int, Fingerprint],
                     digest_of: Callable[[int, Fingerprint], bytes | None],
                     joined: _Joins, stop: threading.Event | None) -> None:
    by_size: dict[int, list[int]] = collections.defaultdict(list)
    for book, fingerprint in fingerprints.items():
        by_size[fingerprint.size].append(book)
    by_digest: dict[tuple[int, bytes], list[int]] = \
        collections.defaultdict(list)
    for size, books in by_size.items():
        if len(books) < 2:
            continue
        for book in books:
            if stop is not None and stop.is_set():
                return
            digest = digest_of(book, fingerprints[book])
            if digest is not None:
                by_digest[size, digest].append(book)
    _join_runs(by_digest.values(), joined, Likeness.SAME_FILE)


def _join_same_pages(fingerprints: Mapping[int, Fingerprint],
                     joined: _Joins) -> None:
    by_pages: dict[tuple[int, tuple[bytes, ...]], list[int]] = \
        collections.defaultdict(list)
    for book, fingerprint in fingerprints.items():
        if fingerprint.samples:
            by_pages[fingerprint.pages, tuple(
                sample.file_hash for sample in fingerprint.samples)
            ].append(book)
    _join_runs(by_pages.values(), joined, Likeness.SAME_PAGES)


@dataclasses.dataclass(frozen=True)
class _Page:
    """A page sampled, as the search for similar ones reads it: its
    file's hash, its picture (no bytes where Pillow could not read it or
    there is nothing on it to compare), the bits of its coarse hash, in
    the grid's order, and whether it is <plain>: read, and nothing on it.
    A plain page is the same as no other, whatever its file."""
    file_hash: bytes
    picture: bytes
    bits: bytes
    plain: bool = False
    #: The picture turned each way it was asked for, by the turn.
    _turned: dict[int, bytes] = dataclasses.field(
        default_factory=dict, compare=False, repr=False)

    def keys(self, turn: int) -> list[tuple[int, bytes]]:
        """What the page turned the <turn>th way of _TURNS is filed
        under: each choice of _PARTS_SHARED parts of its coarse hash,
        by the choice and their bits, a byte each."""
        return _keys(self.bits, turn)

    def turned(self, turn: int) -> bytes:
        """The picture turned the <turn>th way of _TURNS."""
        how = _TURNS[turn]
        if how is None:
            return self.picture
        if turn not in self._turned:
            self._turned[turn] = Image.frombytes(
                'L', (PICTURE_SIDE, PICTURE_SIDE),
                self.picture).transpose(how).tobytes()
        return self._turned[turn]


def _keys(bits: bytes, turn: int) -> list[tuple[int, bytes]]:
    """The keys of the coarse hash <bits> turned the <turn>th way of
    _TURNS (_Page.keys())."""
    turner = _TURNERS[turn]
    if turner is not None:
        bits = bytes(turner(bits))
    parts = [bits[start:start + _PART_BITS] for start in _PART_STARTS]
    return [(choice, b''.join([parts[at] for at in chosen]))
            for choice, chosen in enumerate(_CHOICES)]


def _bits(image: Image.Image) -> bytes:
    """The coarse hash of the picture <image>: for each cell of the
    grid, whether it is lighter than the median cell."""
    return _above_median(image.resize((_HASH_SIDE, _HASH_SIDE),
                                      Image.Resampling.BOX).tobytes())


def _above_median(cells: bytes) -> bytes:
    """For each of <cells>, 1 where it is lighter than their median,
    else 0."""
    ordered = sorted(cells)
    median = ordered[len(cells) // 2]
    if median == ordered[-1]:
        # More than half the cells are the lightest: none is lighter
        # than the median, and every such page would have the same
        # hash, so the lightest ones count as lighter instead.
        median -= 1
    return cells.translate(bytes(median + 1) + b'\x01' * (255 - median))


def _cut_hashes(page: _Page) -> list[bytes]:
    """The coarse hash of <page> and those of its picture cut each way
    of _LOOKED_UP_CUTS: each cut drawn at the grid's size, all in one
    transform, as a picture of them one under the other."""
    cells = Image.frombytes(
        'L', (PICTURE_SIDE, PICTURE_SIDE), page.picture).transform(
        (_HASH_SIDE, _HASH_SIDE * len(_LOOKED_UP_CUTS)),
        Image.Transform.MESH, _CUT_MESH, Image.Resampling.BILINEAR).tobytes()
    return [page.bits] + [_above_median(cells[start:start + _HASH_SIDE ** 2])
                          for start in range(0, len(cells), _HASH_SIDE ** 2)]


def _cut_mesh() -> list[tuple[tuple[int, int, int, int], tuple[float, ...]]]:
    """For Image.transform(), the boxes of a picture _HASH_SIDE wide,
    one under the other, and the part of a page's picture each is drawn
    from: the picture cut each way of _LOOKED_UP_CUTS."""
    mesh: list[tuple[tuple[int, int, int, int], tuple[float, ...]]] = []
    for at, cuts in enumerate(_LOOKED_UP_CUTS):
        left, top, right, bottom = (cut * _MOVE * PICTURE_SIDE
                                    for cut in cuts)
        right, bottom = PICTURE_SIDE - right, PICTURE_SIDE - bottom
        mesh.append(((0, at * _HASH_SIDE, _HASH_SIDE, (at + 1) * _HASH_SIDE),
                     (left, top, left, bottom, right, bottom, right, top)))
    return mesh


_CUT_MESH = _cut_mesh()


def _page(sample: Sample) -> _Page:
    picture = sample.picture
    if len(picture) != PICTURE_SIDE ** 2:
        return _Page(sample.file_hash, b'', b'')
    if is_plain(picture):
        return _Page(sample.file_hash, b'', b'', plain=True)
    image = Image.frombytes('L', (PICTURE_SIDE, PICTURE_SIDE), picture)
    return _Page(sample.file_hash, picture, _bits(image))


#: A page sampled, by its book and where it is among the book's samples.
_At = tuple[int, int]


def _join_similar(fingerprints: Mapping[int, Fingerprint], joined: _Joins,
                  stop: threading.Event | None) -> list[tuple[int, int]]:
    """Join the books whose pages look the same; the pairs of books
    whose covers alone do (search()), not joined."""
    pages_of = {book: [_page(sample) for sample in fingerprint.samples]
                for book, fingerprint in fingerprints.items()
                if fingerprint.samples}

    # Each page is filed under its keys as it is, and looked up under
    # them turned each way; a cover also cut a little closer, as it is
    # and mirrored (_LOOKED_UP_CUTS).  A pair is kept both ways, so a
    # copy cut closer than its page is found from the page.
    filed: dict[tuple[int, bytes], list[_At]] = \
        collections.defaultdict(list)
    holders: dict[bytes, set[int]] = collections.defaultdict(set)
    for book, pages in pages_of.items():
        for index, page in enumerate(pages):
            holders[page.file_hash].add(book)
            if page.bits:
                for key in page.keys(0):
                    filed[key].append((book, index))

    # The pages of other books each page may be, by turn.  A page turned
    # is at times brought together with its copy from one of the two
    # only, the parts of the coarse hash they share lying elsewhere in
    # the grid turned back: each pair is kept both ways.
    close: dict[tuple[int, int, int], set[tuple[int, int]]] = \
        collections.defaultdict(set)
    near: dict[_At, set[tuple[int, int, int]]] = \
        collections.defaultdict(set)
    for book, pages in pages_of.items():
        if stop is not None and stop.is_set():
            return []
        firsts = [index for index, page in enumerate(pages)
                  if page.bits][:_COVER_PAGES]
        for index, page in enumerate(pages):
            if not page.bits:
                continue
            hashes = _cut_hashes(page) if index in firsts else None
            for turn in range(len(_TURNS)):
                found: set[_At] = set()
                keys = page.keys(turn) if hashes is None \
                    or turn >= _CUT_TURNS else {
                        key for bits in hashes for key in _keys(bits, turn)}
                for key in keys:
                    others = filed.get(key, ())
                    if len(others) < _CROWDED:
                        found.update(others)
                back = _TURNED_BACK[turn]
                for other, at in found:
                    if other != book:
                        close[book, other, turn].add((index, at))
                        close[other, book, back].add((at, index))
                        near[book, index].add((other, at, turn))
                        near[other, at].add((book, index, back))

    compared: dict[tuple[_At, _At, int], bool] = {}

    def same(book: int, index: int, other: int, at: int, turn: int) -> bool:
        """_same_page() of the <index>th page of <book>, turned the
        <turn>th way, and the <at>th of <other>; each two pages compared
        once, as one turned against the other is the other turned back
        against it."""
        key = ((book, index), (other, at), turn)
        if key[1] < key[0]:
            key = ((other, at), (book, index), _TURNED_BACK[turn])
        if key not in compared:
            (one, its), (two, theirs), how = key
            compared[key] = _same_page(pages_of[one][its],
                                       pages_of[two][theirs], how)
        return compared[key]

    held: dict[_At, set[int]] = {}

    def holding(book: int, index: int) -> set[int]:
        """The other books that hold the page, by its file or a page
        close to it: all of them, or more than _COMMON."""
        if (book, index) not in held:
            page = pages_of[book][index]
            others = holders[page.file_hash] - {book}
            if len(others) <= _COMMON:
                others |= {other for other, at, turn in near[book, index]
                           if other not in others
                           and same(book, index, other, at, turn)}
            held[book, index] = others
        return held[book, index]

    def telling(book: int, index: int) -> bool:
        """Whether the page is one that no more than _COMMON other
        books hold."""
        return len(holding(book, index)) <= _COMMON

    # Pages of the same file are close whatever their pictures (plain
    # ones apart, which _same_page() leaves out).
    for books in holders.values():
        if 1 < len(books) <= _COMMON + 1:
            for book in books:
                for other in books:
                    if other != book:
                        for index, page in enumerate(pages_of[book]):
                            for at, its in enumerate(pages_of[other]):
                                if page.file_hash == its.file_hash:
                                    close[book, other, 0].add((index, at))

    # A book of one page sampled is alike any book that holds its page,
    # though those books are alike in nothing else: its links wait until
    # the other books are joined.
    lone: list[tuple[int, int]] = []
    for (book, other, turn), pairs in close.items():
        if stop is not None and stop.is_set():
            return []
        if joined.same(book, other):
            continue
        # The pages the coarse hash brought together tell which books
        # to compare; once two of them are the same page, each page
        # with each, as a page cut a little elsewhere may share too
        # little of its hash.
        if not any(same(book, index, other, at, turn)
                   for index, at in pairs):
            continue
        pairs |= set(itertools.product(range(len(pages_of[book])),
                                       range(len(pages_of[other]))))
        if _alike(pages_of[book], pages_of[other], turn, pairs,
                  lambda index, at: telling(book, index)
                  and telling(other, at),
                  lambda index: bool(holding(book, index) - {other}),
                  lambda index, at: same(book, index, other, at, turn)):
            if min(_drawn(pages_of[book]), _drawn(pages_of[other])) == 1:
                lone.append((book, other))
            else:
                joined.join(book, other, Likeness.SIMILAR)
    _join_lone(lone, pages_of, joined)

    def cover_of(book: int) -> list[int]:
        return [index for index, page in enumerate(pages_of[book])
                if not page.plain][:_COVER_PAGES]

    covers = []
    for book, other, turn in close:
        if book > other or joined.same(book, other):
            continue
        theirs = {joined.root(book), joined.root(other)}
        if any(same(book, index, other, at, turn)
               and telling(book, index) and telling(other, at)
               and len({held for held in holding(book, index)
                        if joined.root(held) not in theirs})
               <= _COVER_HOLDERS
               for index in cover_of(book) for at in cover_of(other)):
            covers.append((book, other))
    return covers


def _join_lone(links: list[tuple[int, int]],
               pages_of: Mapping[int, list[_Page]], joined: _Joins) -> None:
    """Join the books of one page with something on it by their <links>
    to books alike: to each other, then each group of them to the one
    group of longer books they are alike, but to none where they are
    alike books of two groups, which they would join though those are
    no copies of each other - a cover alone, of a book and of another
    that holds the same picture."""
    def is_lone(book: int) -> bool:
        return _drawn(pages_of[book]) == 1

    for book, other in links:
        if is_lone(book) and is_lone(other):
            joined.join(book, other, Likeness.SIMILAR)
    alike: dict[int, set[int]] = collections.defaultdict(set)
    for book, other in links:
        if is_lone(book) != is_lone(other):
            if is_lone(other):
                book, other = other, book
            alike[joined.root(book)].add(joined.root(other))
    for book, others in alike.items():
        if len(others) == 1:
            joined.join(others.pop(), book, Likeness.SIMILAR)


def _alike(one: list[_Page], other: list[_Page], turn: int,
           pairs: set[tuple[int, int]],
           telling: Callable[[int, int], bool],
           shared: Callable[[int], bool] = lambda index: False,
           same: Callable[[int, int], bool] | None = None) -> bool:
    """Whether the pages <one> book sampled, turned the <turn>th way,
    match enough of the <other>'s pages, in order, of the <pairs> of
    them that may (the index of one's page, of the other's), counting
    only those pairs that are <telling>; <same> tells whether a pair is
    the same page, _same_page() by default.

    Two pages are enough, or one of a book of one page with something
    on it: a blank page matches none, so it is not counted.  Where both
    books have more, two pages that are both <shared>, held by a third
    book as well, are not: the chapters of one series, each behind the
    same credits and recruitment page, were taken for copies of each
    other wherever fewer than _COMMON of them were searched.  Copies
    match on more of their pages than that, or hold pages no third book
    does.
    """
    if same is None:
        def same(index: int, at: int) -> bool:
            return _same_page(one[index], other[at], turn)
    drawn = (_drawn(one), _drawn(other))
    wanted = min(2, *drawn)
    if len({index for index, _ in pairs}) < wanted:
        return False
    least = min(3, *drawn)
    # The longest run of matches in order in both books, no page of
    # either counted twice: a cover that the other book repeats as its
    # second page is one page alike, not two.  By (index, at), each
    # match with the length of the longest run that ends in it, and
    # whether a page of one's in that run is held by no third book.
    matches: list[tuple[int, int, int, bool]] = []
    for index, at in sorted(pairs):
        if not (same(index, at) and telling(index, at)):
            continue
        run, own = max(((length + 1, alone)
                        for before, its, length, alone in matches
                        if before < index and its < at), default=(1, False))
        own = own or not shared(index)
        if run >= least or (run >= wanted and own):
            return True
        matches.append((index, at, run, own))
    return False


def _drawn(pages: Sequence[_Page]) -> int:
    """How many of <pages> are not plain: a book's sample of blank
    pages besides the others matches no page, as _same_page() says."""
    return sum(not page.plain for page in pages)


def _same_page(page: _Page, other: _Page, turn: int) -> bool:
    if page.plain or other.plain:
        return False
    if turn == 0 and page.file_hash == other.file_hash:
        return True
    if not page.picture or not other.picture:
        return False
    picture = page.turned(turn)
    apart = difference(picture, other.picture)
    return apart <= NEAR or (apart <= _WORTH_MOVING and _moved_difference(
        picture, other.picture) <= _NEAR_MOVED)


def _moved_difference(one: bytes, other: bytes) -> float:
    """How far apart the pictures <one> and <other> lie at least, with
    their levels evened out (_evened()), where the sides of either are
    cut by up to _MOVES times _MOVE of the picture: from no cut, the
    cut of one side one step further either way that brings them
    closest, until no step does."""
    pictures = [Image.frombytes('L', (PICTURE_SIDE, PICTURE_SIDE), picture)
                for picture in (one, other)]
    tried: dict[tuple[int, ...], float] = {}
    evened: dict[tuple[int, tuple[int, ...]], list[float]] = {}

    def cut(which: int, cuts: tuple[int, ...]) -> list[float]:
        if (which, cuts) not in evened:
            evened[which, cuts] = _evened(_cut(pictures[which], cuts))
        return evened[which, cuts]

    def apart(cuts: tuple[int, ...]) -> float:
        # A cut of more than none takes from the other picture's side,
        # of less from this one's.
        if cuts not in tried:
            mine = cut(0, tuple(max(0, -side) for side in cuts))
            its = cut(1, tuple(max(0, side) for side in cuts))
            tried[cuts] = sum(map(abs, map(operator.sub, mine, its))) \
                / len(mine)
        return tried[cuts]

    cuts: tuple[int, ...] = (0, 0, 0, 0)
    best = apart(cuts)
    while True:
        steps = [cuts[:side] + (cuts[side] + step,) + cuts[side + 1:]
                 for side in range(4) for step in (1, -1)
                 if abs(cuts[side] + step) <= _MOVES]
        found, step = min((apart(step), step) for step in steps)
        if found >= best:
            return best
        best, cuts = found, step


def _cut(picture: Image.Image, cuts: tuple[int, ...]) -> bytes:
    """The grey levels of <picture> with its left, top, right and
    bottom side cut by so many _MOVE of it, stretched back to its
    size."""
    if not any(cuts):
        return picture.tobytes()
    left, top, right, bottom = (cut * _MOVE * PICTURE_SIDE for cut in cuts)
    return picture.transform(
        picture.size, Image.Transform.EXTENT,
        (left, top, PICTURE_SIDE - right, PICTURE_SIDE - bottom),
        Image.Resampling.BILINEAR).tobytes()


def _evened(levels: bytes) -> list[float]:
    """<levels> moved to a mean of 0 and stretched to a spread of
    _EVEN_SPREAD."""
    count = len(levels)
    mean = sum(levels) / count
    square = sum(map(operator.mul, levels, levels)) / count - mean * mean
    scale = _EVEN_SPREAD / (math.sqrt(max(square, 0.0)) or 1.0)
    return [(level - mean) * scale for level in levels]

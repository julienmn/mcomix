""" Tests for moving the opened file, or its archive, to another folder. """

import contextlib
import errno
import os
import types
import unittest.mock

from . import MComixTest, copy_rar_set, held_by_another_process

from mcomix import file_mover


@contextlib.contextmanager
def _across_file_systems(free):
    """While it lasts, a move goes to another file system, with <free>
    bytes left on it."""
    with unittest.mock.patch.object(file_mover, 'same_file_system',
                                    return_value=False), \
            unittest.mock.patch('shutil.disk_usage',
                                return_value=types.SimpleNamespace(
                                    free=free)) as usage:
        yield usage


class FileMoverTest(MComixTest):

    def setUp(self):
        super().setUp()
        self.source = os.path.join(self.tmp_dir, 'source')
        self.target = os.path.join(self.tmp_dir, 'target')
        os.makedirs(self.source)
        os.makedirs(self.target)
        self.book = os.path.join(self.source, 'book.cbz')
        with open(self.book, 'wb') as handle:
            handle.write(b'x' * 1024)

    def test_the_file_is_moved_and_where_it_went_reported(self):
        moved = file_mover.move_file(self.book, self.target)

        self.assertEqual(moved, os.path.join(self.target, 'book.cbz'))
        self.assertTrue(os.path.isfile(moved))
        self.assertFalse(os.path.exists(self.book))

    def test_a_name_that_is_taken_is_not_overwritten(self):
        """A move is not a way to replace a file.

        shutil.move() replaces one without a word, so the name is asked
        about first - and nothing has moved when the answer is no.
        """
        taken = os.path.join(self.target, 'book.cbz')
        with open(taken, 'wb') as handle:
            handle.write(b'something else')

        with self.assertRaises(FileExistsError) as raised:
            file_mover.move_file(self.book, self.target)

        # What the message and the log say.
        self.assertEqual((errno.EEXIST, os.strerror(errno.EEXIST), taken),
                         (raised.exception.errno, raised.exception.strerror,
                          raised.exception.filename))
        self.assertTrue(os.path.isfile(self.book))
        with open(taken, 'rb') as handle:
            self.assertEqual(handle.read(), b'something else')

    def test_a_file_held_open_for_a_moment_is_moved_once(self):
        """Windows refuses to rename or remove a file something is
        reading, as the thumbnail bar reads a loose page.  shutil.move()
        took a refused rename for a move across file systems: it copied
        the book, failed to remove the original, and left it in both."""
        held = held_by_another_process()
        rename, unlink = os.rename, os.unlink
        refusals = {'rename': [held], 'unlink': [held]}

        def refused_once(name, real):
            def call(*args, **kwargs):
                if refusals[name]:
                    raise refusals[name].pop()
                return real(*args, **kwargs)
            return call

        with unittest.mock.patch('os.rename', refused_once('rename', rename)), \
                unittest.mock.patch('os.unlink', refused_once('unlink', unlink)):
            moved = file_mover.move_file(self.book, self.target)

        self.assertTrue(os.path.isfile(moved))
        self.assertEqual(os.listdir(self.source), [])

    def test_a_file_and_the_directory_beside_it_share_a_file_system(self):
        self.assertTrue(file_mover.same_file_system(self.book, self.target))

    def test_no_room_is_asked_for_within_one_file_system(self):
        """A rename writes nothing, so a full disk is no obstacle."""
        with unittest.mock.patch('shutil.disk_usage') as usage:
            file_mover.check_room_for(self.book, self.target)

        usage.assert_not_called()

    def test_a_move_across_file_systems_that_would_not_fit(self):
        with _across_file_systems(1023) as usage:
            with self.assertRaises(OSError) as raised:
                file_mover.move_file(self.book, self.target)

        usage.assert_called_with(self.target)
        self.assertEqual(
            (errno.ENOSPC, os.strerror(errno.ENOSPC), self.target),
            (raised.exception.errno, raised.exception.strerror,
             raised.exception.filename))
        # Refused before a byte of it was copied.
        self.assertTrue(os.path.isfile(self.book))
        self.assertEqual(os.listdir(self.target), [])

    def test_a_move_across_file_systems_that_fits(self):
        with _across_file_systems(1024):
            moved = file_mover.move_file(self.book, self.target)

        self.assertTrue(os.path.isfile(moved))

    def _volume_set(self):
        """The three volumes of Multivolume.rar in the source folder."""
        return copy_rar_set(self.source)

    def test_a_rar_set_moves_whole(self):
        """Its first volume is the book; the rest, left behind, were
        listed nowhere, and the book that moved was cut short."""
        volumes = self._volume_set()
        moved = file_mover.move_book(volumes[0], self.target)
        self.assertEqual(os.path.join(self.target, 'Set.part1.rar'), moved)
        self.assertEqual(['Set.part1.rar', 'Set.part2.rar', 'Set.part3.rar'],
                         sorted(os.listdir(self.target)))
        self.assertEqual(['book.cbz'], os.listdir(self.source))

    def test_a_rar_set_with_a_volume_s_name_taken_does_not_move(self):
        volumes = self._volume_set()
        with open(os.path.join(self.target, 'Set.part3.rar'), 'wb') as taken:
            taken.write(b'something else')
        with unittest.mock.patch.object(
                file_mover, 'move_file', wraps=file_mover.move_file) as moving, \
                self.assertRaises(FileExistsError) as raised:
            file_mover.move_book(volumes[0], self.target)
        moving.assert_not_called()
        self.assertEqual(
            (errno.EEXIST, os.strerror(errno.EEXIST),
             os.path.join(self.target, 'Set.part3.rar')),
            (raised.exception.errno, raised.exception.strerror,
             raised.exception.filename))
        self.assertTrue(all(os.path.isfile(volume) for volume in volumes))
        self.assertEqual(['Set.part3.rar'], os.listdir(self.target))

    def test_a_rar_set_that_would_not_fit_does_not_move(self):
        volumes = self._volume_set()
        # Room for each volume, not for all of them.
        free = max(os.path.getsize(volume) for volume in volumes)
        with _across_file_systems(free) as usage:
            with self.assertRaises(OSError) as raised:
                file_mover.move_book(volumes[0], self.target)
        usage.assert_called_with(self.target)
        self.assertEqual(
            (errno.ENOSPC, os.strerror(errno.ENOSPC), self.target),
            (raised.exception.errno, raised.exception.strerror,
             raised.exception.filename))
        self.assertTrue(all(os.path.isfile(volume) for volume in volumes))
        self.assertEqual([], os.listdir(self.target))

    def test_a_rar_set_that_just_fits_moves(self):
        volumes = self._volume_set()
        with _across_file_systems(sum(map(os.path.getsize, volumes))):
            file_mover.move_book(volumes[0], self.target)
        self.assertEqual(3, len(os.listdir(self.target)))

    def test_a_rar_set_needs_no_room_within_one_file_system(self):
        volumes = self._volume_set()
        with unittest.mock.patch('shutil.disk_usage',
                                 return_value=types.SimpleNamespace(free=0)):
            file_mover.move_book(volumes[0], self.target)
        self.assertEqual(3, len(os.listdir(self.target)))

    def test_a_set_of_two_volumes_moves_whole(self):
        volumes = self._volume_set()
        os.remove(volumes[2])
        file_mover.move_book(volumes[0], self.target)
        self.assertEqual(['Set.part1.rar', 'Set.part2.rar'],
                         sorted(os.listdir(self.target)))

    def test_a_volume_that_fails_takes_the_ones_moved_back(self):
        volumes = self._volume_set()
        move_file = file_mover.move_file

        def failing(path, directory, **kwargs):
            if path == volumes[2]:
                raise OSError(errno.EIO, os.strerror(errno.EIO), path)
            return move_file(path, directory, **kwargs)

        with unittest.mock.patch.object(file_mover, 'move_file', failing), \
                self.assertRaises(OSError):
            file_mover.move_book(volumes[0], self.target)
        self.assertTrue(all(os.path.isfile(volume) for volume in volumes))
        self.assertEqual([], os.listdir(self.target))

    def test_a_volume_that_will_not_go_back_leaves_the_first_error(self):
        """The error the reader is told of is why the move failed, not
        why taking it back did."""
        volumes = self._volume_set()
        move_file = file_mover.move_file

        def failing(path, directory, **kwargs):
            if path == volumes[2]:
                raise OSError(errno.EIO, os.strerror(errno.EIO), path)
            if directory == self.source:
                raise PermissionError(errno.EACCES,
                                      os.strerror(errno.EACCES), path)
            return move_file(path, directory, **kwargs)

        with unittest.mock.patch.object(file_mover, 'move_file', failing), \
                self.assertRaises(OSError) as raised:
            file_mover.move_book(volumes[0], self.target)
        self.assertEqual(errno.EIO, raised.exception.errno)
        self.assertEqual(2, len(os.listdir(self.target)))

    def test_a_book_in_one_file_moves_as_before(self):
        self.assertEqual(os.path.join(self.target, 'book.cbz'),
                         file_mover.move_book(self.book, self.target))

    def _move_across_with(self, name, stand_in):
        """Move the book as across file systems, with <stand_in> for the
        function called <name>."""
        with _across_file_systems(4096), \
                unittest.mock.patch(name, stand_in), \
                self.assertRaises(OSError):
            file_mover.move_file(self.book, self.target)

    def test_an_original_that_will_not_go_leaves_no_copy(self):
        """A folder that can be read and not written to, on another file
        system: the copy stayed behind, and a second try was told its
        name was taken."""
        unlink = os.unlink

        def refused(path, **kwargs):
            if path == self.book:
                raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), path)
            unlink(path, **kwargs)

        self._move_across_with('os.unlink', refused)
        self.assertTrue(os.path.isfile(self.book))
        self.assertEqual([], os.listdir(self.target))

    def test_a_copy_that_fails_leaves_no_part_of_it(self):
        def half_written(source, destination, **kwargs):
            with open(destination, 'wb') as handle:
                handle.write(b'x')
            raise OSError(errno.EIO, os.strerror(errno.EIO), destination)

        # Windows copies with an API of its own, so the whole copy
        # stands in.
        self._move_across_with('shutil.copy2', half_written)
        self.assertTrue(os.path.isfile(self.book))
        self.assertEqual([], os.listdir(self.target))

    def test_a_half_copy_that_cannot_be_removed_leaves_the_copy_s_error(self):
        def half_written(source, destination, **kwargs):
            raise OSError(errno.EIO, os.strerror(errno.EIO), destination)

        refused = PermissionError(errno.EACCES, os.strerror(errno.EACCES))
        with _across_file_systems(4096), \
                unittest.mock.patch('shutil.copy2', half_written), \
                unittest.mock.patch('os.unlink', side_effect=refused), \
                self.assertRaises(OSError) as raised:
            file_mover.move_file(self.book, self.target)
        self.assertEqual(errno.EIO, raised.exception.errno)

    # -- Replacing a file that holds the name ----------------------------

    def _taken(self):
        """A file of the book's name in the target folder; its path."""
        taken = os.path.join(self.target, 'book.cbz')
        with open(taken, 'wb') as handle:
            handle.write(b'something else')
        return taken

    def _assert_replaced(self, moved, taken):
        self.assertEqual(taken, moved)
        with open(moved, 'rb') as handle:
            self.assertEqual(b'x' * 1024, handle.read())
        self.assertEqual([], os.listdir(self.source))
        self.assertEqual(['book.cbz'], os.listdir(self.target))

    def test_a_file_that_holds_the_name_is_replaced_when_asked(self):
        taken = self._taken()
        self.assertTrue(file_mover.can_replace(
            file_mover.taken(self.book, self.target)))
        self._assert_replaced(
            file_mover.move_file(self.book, self.target, replace=True), taken)

    def test_a_file_is_replaced_across_file_systems_where_there_is_room(self):
        """The copy is written beside the file it replaces, which stays
        until the copy is whole: the room is the whole book's."""
        taken = self._taken()
        with _across_file_systems(1024):
            moved = file_mover.move_file(self.book, self.target, replace=True)
        self._assert_replaced(moved, taken)

    def test_no_room_to_replace_a_file_leaves_both_as_they_were(self):
        taken = self._taken()
        with _across_file_systems(1023):
            with self.assertRaises(OSError) as raised:
                file_mover.move_file(self.book, self.target, replace=True)
        self.assertEqual(errno.ENOSPC, raised.exception.errno)
        self.assertTrue(os.path.isfile(self.book))
        with open(taken, 'rb') as handle:
            self.assertEqual(b'something else', handle.read())

    def test_a_copy_that_fails_leaves_the_file_it_was_to_replace(self):
        taken = self._taken()
        broken = OSError(errno.EIO, os.strerror(errno.EIO))
        with _across_file_systems(1 << 20), \
                unittest.mock.patch('shutil.copy2', side_effect=broken), \
                self.assertRaises(OSError):
            file_mover.move_file(self.book, self.target, replace=True)
        self.assertTrue(os.path.isfile(self.book))
        self.assertEqual(['book.cbz'], os.listdir(self.target))
        with open(taken, 'rb') as handle:
            self.assertEqual(b'something else', handle.read())

    def test_a_folder_that_holds_the_name_is_not_replaced(self):
        os.makedirs(os.path.join(self.target, 'book.cbz'))
        self.assertFalse(file_mover.can_replace(
            file_mover.taken(self.book, self.target)))
        with self.assertRaises(FileExistsError):
            file_mover.move_file(self.book, self.target, replace=True)
        self.assertTrue(os.path.isfile(self.book))

    def test_a_book_moved_into_its_own_folder_does_not_replace_itself(self):
        self.assertEqual([(self.book, self.book)],
                         file_mover.taken(self.book, self.source))
        self.assertFalse(file_mover.can_replace(
            file_mover.taken(self.book, self.source)))
        with self.assertRaises(FileExistsError):
            file_mover.move_file(self.book, self.source, replace=True)
        self.assertTrue(os.path.isfile(self.book))

    def test_a_rar_set_replaces_the_volumes_that_hold_its_names(self):
        volumes = self._volume_set()
        sizes = [os.path.getsize(volume) for volume in volumes]
        with open(os.path.join(self.target, 'Set.part2.rar'), 'wb') as handle:
            handle.write(b'something else')
        moved = file_mover.move_book(volumes[0], self.target, replace=True)
        self.assertEqual(os.path.join(self.target, 'Set.part1.rar'), moved)
        self.assertEqual(sizes, [os.path.getsize(os.path.join(
            self.target, os.path.basename(volume))) for volume in volumes])
        self.assertFalse(any(map(os.path.exists, volumes)))

    # -- Moving under another name ---------------------------------------

    def test_the_first_free_numbered_name_is_found(self):
        self.assertEqual('book (1).cbz',
                         file_mover.free_name(self.book, self.target))
        with open(os.path.join(self.target, 'book (1).cbz'), 'wb'):
            pass
        self.assertEqual('book (2).cbz',
                         file_mover.free_name(self.book, self.target))

    def test_a_book_moves_under_the_name_given(self):
        moved = file_mover.move_book(self.book, self.target, name='other.cbz')
        self.assertEqual(os.path.join(self.target, 'other.cbz'), moved)
        self.assertEqual([], os.listdir(self.source))

    def test_a_rar_set_numbered_keeps_its_volume_numbers(self):
        """The RAR reader finds the next volume by the number at the end
        of the name: a number put after it would end the set."""
        volumes = self._volume_set()
        os.makedirs(os.path.join(self.target, 'Set (1).part2.rar'))
        name = file_mover.free_name(volumes[0], self.target)
        self.assertEqual('Set (2).part1.rar', name)
        moved = file_mover.move_book(volumes[0], self.target, name=name)
        self.assertEqual(os.path.join(self.target, name), moved)
        self.assertEqual(['Set (1).part2.rar', 'Set (2).part1.rar',
                          'Set (2).part2.rar', 'Set (2).part3.rar'],
                         sorted(os.listdir(self.target)))


# vim: expandtab:sw=4:ts=4

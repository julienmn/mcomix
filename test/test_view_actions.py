"""The view menu's turns, flips, automatic rotation, stretch and zoom.

Each of them sets a preference and draws the page again; none of them
ran in a test.  What is checked is what the page was drawn with after
each: the transform draw_image() records for the page, and the size the
page is shown at.
"""

import os
from unittest import mock

from PIL import Image, ImageDraw

from . import MainWindowOpenTest, get_testfile_path, pump, wait_for

from mcomix import constants
from mcomix import image_tools
from mcomix.preferences import prefs
from mcomix.transform import Transform


class ViewActionsTest(MainWindowOpenTest):

    def _open(self, name):
        """Open the picture <name> from the test images, on its own page."""
        self.window.filehandler.open_file(get_testfile_path('images', name))
        self.assertTrue(wait_for(
            lambda: self.window.imagehandler.get_number_of_pages() > 1))
        self._drawn()

    def _activate(self, name):
        self.window.actiongroup.get_action(name).activate()
        self._drawn()

    def _drawn(self):
        """Wait for the redraw the window has asked for to be made.

        pump() alone gives up after a second, and on a loaded machine
        one turn of the main loop took that long: the transform was read
        before the page was drawn with it.
        """
        self.assertTrue(wait_for(
            lambda: not self.window._waiting_for_redraw))
        pump()

    def _transform(self):
        return self.window.transforms[0]

    def _shown_size(self):
        paintable = self.window.images[0].get_paintable()
        return paintable.get_intrinsic_width(), paintable.get_intrinsic_height()

    def test_the_turns_add_up_and_the_page_is_drawn_turned(self):
        self._open('portrait-no-exif.png')
        self.assertEqual(Transform.ID, self._transform())
        for action, rotation in (('rotate_90', 90), ('rotate_180', 270),
                                 ('rotate_270', 180)):
            with self.subTest(action=action):
                self._activate(action)
                self.assertEqual(rotation, prefs['rotation'])
                self.assertEqual(Transform.from_rotation(rotation),
                                 self._transform())

    def test_a_page_is_turned_as_its_exif_tag_says_where_that_is_asked_for(self):
        """The picture is stored 210 by 297 with Exif orientation 8,
        which is a turn of 270 degrees that stands it on its long side."""
        for exif, transform, size in (
                (True, Transform.from_rotation(270), (297, 210)),
                (False, Transform.ID, (210, 297))):
            with self.subTest(exif=exif):
                prefs['auto rotate from exif'] = exif
                self._open('landscape-exif-270-rotation.jpg')
                self.assertEqual(transform, self._transform())
                self.assertEqual(size, self._shown_size())
                self.window.filehandler.close_file()
                pump()

    def test_an_animation_is_drawn_unturned(self):
        """It is drawn frame by frame at the size the layout gives, with
        no one frame to turn; the book's rotation is left for its other
        pages."""
        self._open('animated.gif')
        self._activate('rotate_90')
        self.assertEqual(90, prefs['rotation'])
        self.assertEqual(Transform.ID, self._transform())

    def test_the_thumbnails_take_the_page_s_colour_by_default(self):
        prefs['show thumbnails'] = True
        with mock.patch.object(self.window.thumbnailsidebar,
                               'change_thumbnail_background_color') as painted:
            self._open('red.png')
        self.assertTrue(painted.called, 'the thumbnails kept their colour')
        colour, = painted.call_args.args
        self.assertEqual((1.0, 0.0, 0.0), tuple(colour[:3]))
        self.assertEqual({'dynamic': True}, painted.call_args.kwargs)

    def test_each_flip_turns_its_own_preference_over(self):
        self._open('portrait-no-exif.png')
        self._activate('flip_horiz')
        self.assertEqual((True, False), (prefs['horizontal flip'],
                                         prefs['vertical flip']))
        self.assertEqual(Transform.from_flips(True, False), self._transform())
        self._activate('flip_vert')
        self.assertEqual((True, True), (prefs['horizontal flip'],
                                        prefs['vertical flip']))
        self.assertEqual(Transform.from_flips(True, True), self._transform())
        self._activate('flip_horiz')
        self.assertEqual(Transform.from_flips(False, True), self._transform())

    def test_automatic_rotation_turns_only_the_pages_it_names(self):
        self._open('portrait-no-exif.png')
        for action, value, rotation in (
                ('rotate_90_width', constants.AUTOROTATE_WIDTH_90, 0),
                ('rotate_90_height', constants.AUTOROTATE_HEIGHT_90, 90),
                ('rotate_270_height', constants.AUTOROTATE_HEIGHT_270, 270),
                ('no_autorotation', constants.AUTOROTATE_NEVER, 0)):
            with self.subTest(action=action):
                self._activate(action)
                self.assertEqual(value, prefs['auto rotate depending on size'])
                self.assertEqual(Transform.from_rotation(rotation),
                                 self._transform())

    def test_stretch_enlarges_a_page_smaller_than_the_room_for_it(self):
        prefs['stretch'] = False
        prefs['fit to size width other'] = 400
        prefs['fit to size height other'] = 400
        self._open('blue.png')
        self._activate('fit_size_mode')
        self.assertEqual((100, 100), self._shown_size())
        self._activate('stretch')
        self.assertTrue(prefs['stretch'])
        self.assertEqual((400, 400), self._shown_size())
        self._activate('stretch')
        self.assertFalse(prefs['stretch'])
        self.assertEqual((100, 100), self._shown_size())

    def test_cropping_the_borders_draws_only_what_is_inside_them(self):
        """A page of 800 by 800 with a drawing of 500 by 700 in white
        margins fills a box of 400 by 400 whole until its margins are
        cut off, and as high as the box after."""
        book = os.path.join(self.tmp_dir, 'book')
        os.mkdir(book)
        for name in ('1.png', '2.png'):
            page = Image.new('RGB', (800, 800), 'white')
            ImageDraw.Draw(page).rectangle((150, 50, 649, 749), fill='navy')
            page.save(os.path.join(book, name))
        prefs['crop borders'] = False
        prefs['fit to size width other'] = 400
        prefs['fit to size height other'] = 400
        self.window.filehandler.open_file(os.path.join(book, '1.png'))
        self.wait_for_pages(2)
        self._drawn()
        self._activate('fit_size_mode')
        self.assertEqual((400, 400), self._shown_size())
        self._activate('crop_borders')
        self.assertTrue(prefs['crop borders'])
        width, height = self._shown_size()
        self.assertEqual(400, height)
        self.assertAlmostEqual(286, width, delta=3)
        # The status bar goes on giving the picture's size, at the scale
        # what is left of it is drawn at.
        resolution = self.window.statusbar._resolution
        self.assertTrue(resolution.startswith('800x800 ('), resolution)
        self.assertAlmostEqual(
            100 * (width * height / (504 * 704)) ** 0.5,
            float(resolution[len('800x800 ('):-2]), delta=1)
        self._activate('crop_borders')
        self.assertFalse(prefs['crop borders'])
        self.assertEqual((400, 400), self._shown_size())

    def test_a_cropped_page_turned_gives_its_size_turned(self):
        book = os.path.join(self.tmp_dir, 'book')
        os.mkdir(book)
        for name in ('1.png', '2.png'):
            page = Image.new('RGB', (600, 800), 'white')
            ImageDraw.Draw(page).rectangle((100, 100, 499, 699), fill='navy')
            page.save(os.path.join(book, name))
        prefs['crop borders'] = True
        self.window.filehandler.open_file(os.path.join(book, '1.png'))
        self.wait_for_pages(2)
        self._drawn()
        self.assertTrue(self.window.statusbar._resolution.startswith(
            '600x800 ('), self.window.statusbar._resolution)
        self._activate('rotate_90')
        self.assertTrue(self.window.statusbar._resolution.startswith(
            '800x600 ('), self.window.statusbar._resolution)

    def test_the_borders_are_found_as_a_page_is_cached(self):
        """With "crop borders" on, the caching thread looks at each page
        it loads, so that drawing it does not have to."""
        book = os.path.join(self.tmp_dir, 'book')
        os.mkdir(book)
        for name in ('1.png', '2.png', '3.png'):
            page = Image.new('RGB', (800, 800), 'white')
            ImageDraw.Draw(page).rectangle((150, 50, 649, 749), fill='navy')
            page.save(os.path.join(book, name))
        prefs['crop borders'] = True
        handler = self.window.imagehandler
        self.window.filehandler.open_file(os.path.join(book, '1.png'))
        self.wait_for_pages(3)
        # The page after the one shown is read ahead, on the thread.
        self.assertTrue(wait_for(lambda: 1 in handler._raw_pixbufs))
        ahead = handler._raw_pixbufs[1]
        box = getattr(ahead, image_tools._BORDER_BOX, None)
        self.assertIsNotNone(box)
        left, _top, right, _bottom = box
        self.assertLess(right - left, 800)

    def test_zooming_in_and_out_and_back_to_the_original_size(self):
        self._open('blue.png')
        self._activate('fit_manual_mode')
        original = self._shown_size()
        self._activate('zoom_in')
        larger = self._shown_size()
        self.assertGreater(larger[0], original[0])
        self._activate('zoom_in')
        self.assertGreater(self._shown_size()[0], larger[0])
        self._activate('zoom_out')
        self.assertEqual(larger, self._shown_size())
        self._activate('zoom_original')
        self.assertEqual(original, self._shown_size())


# vim: expandtab:sw=4:ts=4

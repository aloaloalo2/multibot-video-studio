"""«Логотип» in the thumbnail gallery: the channel's logo laid by hand becomes a new cover version (17 November 2026)."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import store
import thumbnail_gen
import thumbnail_logo


class PlaceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.work = self.tmp / "preview"
        self.work.mkdir()
        Image.new("RGB", (1280, 720), "black").save(self.work / "Превью v2.png")
        self.logo = self.tmp / "logo.png"
        Image.new("RGBA", (200, 100), (255, 0, 0, 255)).save(self.logo)
        self.patches = [patch.object(store, "load_project", return_value={"id": "p", "channel_id": "c", "episode_path": ""}),
                        patch.object(thumbnail_gen, "keep_dir", return_value=self.work),
                        patch.object(thumbnail_logo.channel_branding, "logo_path", return_value=self.logo)]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)

    def test_the_logo_lands_where_it_was_put_on_a_new_cover_version(self):
        result = thumbnail_logo.place("p", "Превью v2.png", 0.5, 0.5, 0.25)
        self.assertEqual(result["name"], "Превью v3.png")
        with Image.open(self.work / "Превью v3.png") as made:
            self.assertEqual(made.getpixel((640 + 10, 360 + 10))[:3], (255, 0, 0))   # inside the 320×160 logo
            self.assertEqual(made.getpixel((600, 340))[:3], (0, 0, 0))               # outside it
        with Image.open(self.work / "Превью v2.png") as kept:
            self.assertEqual(kept.getpixel((650, 370))[:3], (0, 0, 0))               # the source version stays
        self.assertTrue(next(v for v in result["versions"] if v["name"] == "Превью v3.png")["current"])

    def test_a_logo_past_the_edge_stays_whole_on_the_picture(self):
        thumbnail_logo.place("p", "Превью v2.png", 0.99, 0.99, 0.2)
        with Image.open(self.work / "Превью v3.png") as made:
            self.assertEqual(made.getpixel((1279, 719))[:3], (255, 0, 0))

    def test_bad_values_and_a_channel_without_logo_are_refused(self):
        with self.assertRaises(store.StudioError):
            thumbnail_logo.place("p", "Превью v2.png", 0.1, 0.1, 5)
        self.logo.unlink()
        with self.assertRaisesRegex(store.StudioError, "логотипа"):
            thumbnail_logo.place("p", "Превью v2.png", 0.1, 0.1, 0.2)

    def test_an_own_picture_is_laid_instead_of_the_channel_logo(self):
        import base64, io
        buf = io.BytesIO()
        Image.new("RGBA", (100, 100), (0, 255, 0, 255)).save(buf, format="PNG")
        url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
        self.logo.unlink()   # the channel needs no logo for an own picture
        thumbnail_logo.place("p", "Превью v2.png", 0.0, 0.0, 0.1, url)
        with Image.open(self.work / "Превью v3.png") as made:
            self.assertEqual(made.getpixel((10, 10))[:3], (0, 255, 0))
        with self.assertRaises(store.StudioError):
            thumbnail_logo.place("p", "Превью v2.png", 0.0, 0.0, 0.1, "data:text/plain;base64,aGk=")

    def test_brightness_and_contrast_make_a_new_version(self):
        Image.new("RGB", (1280, 720), (100, 100, 100)).save(self.work / "Превью v2.png")
        thumbnail_logo.adjust("p", "Превью v2.png", 0, 30)
        with Image.open(self.work / "Превью v3.png") as made:
            # brightness is exposure in stops: +30 is 2^0.6 of the light
            self.assertEqual(made.getpixel((5, 5))[:3], (152, 152, 152))
        thumbnail_logo.adjust("p", "Превью v2.png", sharpness=60)
        self.assertTrue((self.work / "Превью v4.png").is_file())
        # −100 takes the picture two stops down, to a quarter of its light (user, 4 December 2026: «темніше прям»)
        thumbnail_logo.adjust("p", "Превью v2.png", 0, -100)
        with Image.open(self.work / "Превью v5.png") as made:
            self.assertEqual(made.getpixel((5, 5))[:3], (25, 25, 25))
        for bad in ((0, 0), (150, 0), ("x", 0), (0, 0, -10), (0, 0, 150), (0, 0, 0, 120)):
            with self.assertRaises(store.StudioError):
                thumbnail_logo.adjust("p", "Превью v2.png", *bad)

    def test_shadows_and_highlights_move_only_their_own_end(self):
        curve = thumbnail_logo.tone_curve(shadows=-100)
        self.assertLess(curve(.25), .25 - .05)            # the dark part goes darker
        self.assertAlmostEqual(curve(.95), .95, delta=.01)  # the light part stays
        self.assertEqual((curve(0), curve(1)), (0, 1))
        curve = thumbnail_logo.tone_curve(highlights=-100)
        self.assertLess(curve(.75), .75 - .05)
        self.assertAlmostEqual(curve(.05), .05, delta=.01)

    def test_one_save_keeps_the_correction_and_every_logo(self):
        Image.new("RGB", (1280, 720), (100, 100, 100)).save(self.work / "Превью v2.png")
        result = thumbnail_logo.edit("p", "Превью v2.png", {"brightness": 30}, [{"x": 0.0, "y": 0.0, "width": 0.25}])
        self.assertEqual(result["name"], "Превью v3.png")
        with Image.open(self.work / "Превью v3.png") as made:
            self.assertEqual(made.getpixel((10, 10))[:3], (255, 0, 0))       # the logo, not brightened
            self.assertEqual(made.getpixel((1000, 600))[:3], (152, 152, 152))   # the picture, brightened
        with self.assertRaises(store.StudioError):
            thumbnail_logo.edit("p", "Превью v2.png", {"brightness": 0}, [])


if __name__ == "__main__":
    unittest.main()

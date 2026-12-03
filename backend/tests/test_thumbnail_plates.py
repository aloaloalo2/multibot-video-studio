"""«Плашка»: the channel's gallery of plates for thumbnails (3 December 2026)."""
import base64
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import store
import thumbnail_plates

CID = "0123456789abcdef"


def data_url(color):
    buffer = io.BytesIO()
    Image.new("RGBA", (40, 20), color).save(buffer, "PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()


class PlatesTest(unittest.TestCase):
    def setUp(self):
        root = Path(tempfile.mkdtemp())
        for item in (patch.object(store, "DATA_ROOT", root), patch.object(store, "get_channel_folder", return_value=root)):
            item.start()
            self.addCleanup(item.stop)

    def test_an_added_plate_stays_in_the_gallery_once_with_its_transparency(self):
        first = thumbnail_plates.add(CID, data_url((255, 0, 0, 128)))
        again = thumbnail_plates.add(CID, data_url((255, 0, 0, 128)))
        self.assertEqual(first["plate"]["id"], again["plate"]["id"])
        self.assertEqual(len(again["plates"]), 1)
        self.assertEqual((first["plate"]["width"], first["plate"]["height"]), (40, 20))
        with Image.open(thumbnail_plates.path(CID, first["plate"]["id"])) as kept:
            self.assertEqual(kept.convert("RGBA").getpixel((0, 0)), (255, 0, 0, 128))

    def test_the_newest_plate_leads_and_a_removed_one_leaves(self):
        red = thumbnail_plates.add(CID, data_url((255, 0, 0, 255)))["plate"]["id"]
        blue = thumbnail_plates.add(CID, data_url((0, 0, 255, 255)))["plate"]["id"]
        self.assertEqual([p["id"] for p in thumbnail_plates.listing(CID)][0], blue)
        self.assertEqual([p["id"] for p in thumbnail_plates.remove(CID, blue)["plates"]], [red])

    def test_not_a_picture_and_a_strange_id_are_refused(self):
        with self.assertRaises(store.StudioError):
            thumbnail_plates.add(CID, "data:text/plain;base64,aGk=")
        with self.assertRaises(store.StudioError):
            thumbnail_plates.path(CID, "../settings")


if __name__ == "__main__":
    unittest.main()

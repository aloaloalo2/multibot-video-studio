import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import avatar_unique  # noqa: E402
import channel_plate  # noqa: E402
import heygen_avatars  # noqa: E402
import store  # noqa: E402

CID = "b" * 16
AVATAR = {"heygen_avatar": {"id": "group123", "name": "Карл", "look": {"id": "look456"}}}


class AvatarUniqueTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.channel = root / "channel"
        self.channel.mkdir()
        photo = root / "face.jpg"
        Image.new("RGB", (64, 36), (120, 90, 80)).save(photo)
        self.calls = []

        def draw(prompt, images, work):   # Codex stands in: one picture, no paid generation
            self.calls.append((prompt, [p.name for p in images]))
            Image.new("RGB", (160, 90), (10, 20, 30)).save(work / avatar_unique.NAME)
            return subprocess.CompletedProcess([], 0, "avatar.png", "")
        codex = root / "codex"
        codex.write_text("")
        for patcher in (patch.object(store, "DATA_ROOT", root / "data"),
                        patch.object(store, "get_channel_folder", return_value=self.channel),
                        patch.object(store, "read_channel_settings", return_value=AVATAR),
                        patch.object(store, "list_channels", return_value=[{"id": CID, "name": "Karl"}]),
                        patch.object(store, "channel_record", return_value={"name": "Karl"}),
                        patch.object(heygen_avatars, "cached_photo", side_effect=AssertionError("the starred look, not the group")),
                        patch.object(heygen_avatars, "look_photo", return_value=photo),
                        patch.object(channel_plate, "codex", return_value=codex),
                        patch.object(avatar_unique, "draw", side_effect=draw)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)

    def wait(self):
        for _ in range(200):
            if not avatar_unique.ACTIVE:
                return avatar_unique.state()
            time.sleep(0.02)
        self.fail("the job did not finish")

    def test_saves_a_dated_png_in_the_channel_avatar_folder(self):
        avatar_unique.start([CID], "у светрі")
        job = self.wait()
        self.assertEqual(job["status"], "done")
        files = list((self.channel / "Аватар").glob("*.png"))
        self.assertEqual(len(files), 1)
        self.assertRegex(files[0].name, r"^\d{4}-\d{2}-\d{2} \d{2}-\d{2} Karl\.png$")
        prompt, images = self.calls[0]
        self.assertIn("NEVER sits straight", prompt)
        self.assertIn("у светрі", prompt)
        self.assertEqual(images, ["identity.jpg", "pose.jpg", "framing.jpg"])
        self.assertIn("Image 2 is the reference ONLY for the pose", prompt)
        self.assertIn("Image 3 is the reference ONLY for the framing", prompt)
        listing = avatar_unique.listing()
        self.assertIn("look=look456", listing["avatars"][0]["photo_url"])
        self.assertEqual(listing["avatars"][0]["made"][0]["name"], files[0].name)
        self.assertEqual(avatar_unique.file(CID, files[0].name), files[0])

    def test_each_avatar_of_a_run_gets_its_own_room_changes(self):
        made = avatar_unique.looks(6)
        settings = [line.split("\n")[0] for line in made]
        self.assertEqual(len(set(settings)), 6)
        prompt = avatar_unique.brief("", [], made[0])
        self.assertIn(made[0], prompt)
        self.assertIn("the same room as in the first image", prompt)
        self.assertIn("Never a black T-shirt", prompt)
        self.assertFalse([c for c in avatar_unique.CLOTHES if "black" in c])
        self.assertNotIn("{look}", prompt)

    def test_refuses_bad_requests(self):
        for channels in ([], None, ["x"]):
            with self.assertRaises(store.StudioError):
                avatar_unique.start(channels, "")
        with self.assertRaises(store.StudioError):
            avatar_unique.file(CID, "../x.png")

    def test_two_runs_in_one_minute_keep_both_pictures(self):
        avatar_unique.start([CID], "")
        self.wait()
        avatar_unique.start([CID], "")
        self.wait()
        self.assertEqual(len(list((self.channel / "Аватар").glob("*.png"))), 2)


if __name__ == "__main__":
    unittest.main()

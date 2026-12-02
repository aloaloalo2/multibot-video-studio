import contextlib
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import channel_branding  # noqa: E402
import channel_hero  # noqa: E402
import channel_plate  # noqa: E402
import store  # noqa: E402

CID = "a" * 16


def plate(path: Path, transparent=True):
    """A drawn plate: a blue bar in the middle of a transparent (or white) 1536×1024 picture."""
    image = Image.new("RGBA", (1536, 1024), (0, 0, 0, 0) if transparent else (255, 255, 255, 255))
    ImageDraw.Draw(image).rectangle((300, 400, 1200, 620), fill=(20, 60, 200, 255))
    image.save(path) if transparent else image.convert("RGB").save(path)


class PlateTest(unittest.TestCase):
    @contextlib.contextmanager
    def channel(self, settings=None, titles=()):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            saved = dict(settings or {})

            def update(cid, patch_):
                saved.update(patch_)
                return saved
            with patch.object(store, "DATA_ROOT", root), patch.object(store, "get_channel_folder", return_value=root), \
                    patch.object(store, "read_channel_settings", side_effect=lambda folder, default=None: dict(saved)), \
                    patch.object(store, "update_channel_settings", side_effect=update), \
                    patch.object(store, "list_channels", return_value=[{"id": CID, "name": "ÓRBITA X"}]), \
                    patch.object(channel_plate, "_titles", return_value=list(titles)), \
                    patch.object(channel_plate, "_language", return_value="es"), \
                    patch.object(channel_plate, "codex", return_value=Path(sys.executable)):
                channel_plate.ACTIVE.clear()
                yield root, saved

    def wait(self):
        for _ in range(200):
            if CID not in channel_plate.ACTIVE:
                return
            time.sleep(.02)
        self.fail("the drawing did not end")

    def test_the_brief_is_made_of_what_the_studio_knows_about_the_channel(self):
        settings = {"thumbnail_wishes": "мінімалізм, білий текст на чорному", "typography": {"font_family": "Vollkorn"}}
        with self.channel(settings, ["¿Y si la Luna desapareciera?"]) as (root, _):
            store.atomic_json(root / "channels" / CID / "design-kit.json", {"palette": {"accent": "#cd9d32", "ink": "#f3eee2"}})
            work = root / "work"
            work.mkdir()
            prompt, refs = channel_plate.brief(CID, work)
            self.assertIn('"ÓRBITA X"', prompt)
            for part in ("¿Y si la Luna desapareciera?", "мінімалізм", "Vollkorn", "#cd9d32", "language: es", "FULLY TRANSPARENT", '"plate.png"'):
                self.assertIn(part, prompt)
            self.assertEqual(refs, [])
            self.assertIn("wordmark", prompt)

    def test_the_hosts_photo_goes_to_codex_and_the_avatar_only_without_one(self):
        with self.channel() as (root, _):
            work = root / "work"
            work.mkdir()
            icon = channel_branding.icon_path(CID)
            icon.parent.mkdir(parents=True)
            Image.new("RGB", (64, 64), "red").save(icon)
            prompt, refs = channel_plate.brief(CID, work)
            self.assertEqual([ref.name for ref in refs], ["avatar.png"])
            self.assertIn("avatar.png", prompt)
            Image.new("RGB", (64, 64), "blue").save(channel_hero.path(CID))
            prompt, refs = channel_plate.brief(CID, work)
            self.assertEqual([ref.name for ref in refs], ["host.png"])
            self.assertIn("portrait", prompt)

    def test_a_drawn_plate_is_cut_to_its_edges_and_becomes_the_logo_with_the_old_one_kept(self):
        with self.channel({"logo": {"enabled": False, "position": "top-left", "size": 7}}) as (root, saved):
            old = channel_branding.logo_path(CID)
            old.parent.mkdir(parents=True)
            Image.new("RGBA", (300, 100), (255, 0, 0, 255)).save(old)
            seen = {}

            def draw(prompt, refs, work):
                seen.update(prompt=prompt)
                plate(work / channel_plate.NAME)
                return subprocess.CompletedProcess([], 0, "saved", "")
            with patch.object(channel_plate, "draw", side_effect=draw):
                self.assertEqual(channel_plate.start(CID)["status"], "running")
                self.assertEqual(channel_plate.start(CID)["status"], "running")   # a second click joins the first
                self.wait()
            state = channel_plate.state(CID)
            self.assertEqual((state["status"], state["error"], state["can_restore"]), ("done", None, True))
            with Image.open(old) as image:
                self.assertEqual(image.size, (901 + 2 * 27, 221 + 2 * 27))   # the bar with a narrow margin, not the sheet
                self.assertEqual(image.getpixel((image.width // 2, image.height // 2)), (20, 60, 200, 255))
                self.assertEqual(image.getpixel((0, 0))[3], 0)
            self.assertTrue(saved["logo"]["enabled"])
            self.assertEqual((saved["logo"]["position"], saved["logo"]["size"]), ("top-left", 7))   # its place stays
            self.assertFalse(list(channel_plate.folder(CID).glob("work-*")))
            channel_plate.restore(CID)
            with Image.open(old) as image:
                self.assertEqual((image.size, image.getpixel((5, 5))), ((300, 100), (255, 0, 0, 255)))
            self.assertTrue(channel_plate.state(CID)["can_restore"])   # the drawn one is the earlier plate now

    def test_a_picture_without_a_transparent_background_is_refused_and_the_logo_stays(self):
        with self.channel() as (root, saved):
            old = channel_branding.logo_path(CID)
            old.parent.mkdir(parents=True)
            Image.new("RGBA", (300, 100), (255, 0, 0, 255)).save(old)
            before = old.read_bytes()

            def draw(prompt, refs, work):
                plate(work / channel_plate.NAME, transparent=False)
                return subprocess.CompletedProcess([], 0, "", "")
            with patch.object(channel_plate, "draw", side_effect=draw):
                channel_plate.start(CID)
                self.wait()
            state = channel_plate.state(CID)
            self.assertEqual(state["status"], "failed")
            self.assertIn("без прозорого фону", state["error"])
            self.assertEqual(old.read_bytes(), before)
            self.assertFalse(state["can_restore"])
            self.assertNotIn("logo", saved)

    def test_no_picture_and_a_limit_are_said_plainly(self):
        with self.channel():
            with patch.object(channel_plate, "draw", return_value=subprocess.CompletedProcess([], 1, "", "You've hit your usage limit. Try again at 5:12 PM.")):
                channel_plate.start(CID)
                self.wait()
            self.assertIn("Ліміт Codex", channel_plate.state(CID)["error"])

    def test_a_title_numbered_in_the_ledger_goes_to_codex_once(self):
        import topics
        with tempfile.TemporaryDirectory() as tmp, patch.object(topics, "history", return_value=["Луна", "1. Луна", "2) Марс", ""]):
            self.assertEqual(channel_plate._titles(Path(tmp)), ["Луна", "Марс"])

    def test_a_run_cut_by_a_restart_reads_as_failed(self):
        with self.channel():
            store.atomic_json(channel_plate.job_path(CID), {"status": "running", "started_at": 1})
            state = channel_plate.state(CID)
            self.assertEqual(state["status"], "failed")
            self.assertIn("перезапуск", state["error"])

    def test_without_codex_nothing_starts(self):
        with self.channel(), patch.object(channel_plate, "codex", return_value=Path("/nonexistent/codex")):
            with self.assertRaises(store.StudioError):
                channel_plate.start(CID)
            self.assertEqual(channel_plate.state(CID)["status"], "idle")


if __name__ == "__main__":
    unittest.main()

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import native_preview
import store


def manifest(*clips):
    return {"width": 1920, "height": 1080, "fps": 25,
            "timeline_layers": [{"id": "a", "clips": [{"id": f"c{i}", "type": "image", "source": f"/p/{i}.png",
                                                       "start": start, "duration": length} for i, (start, length) in enumerate(clips)]}]}


class WindowKeyTest(unittest.TestCase):
    def test_an_edit_outside_a_window_keeps_it_and_one_inside_makes_it_new(self):
        base = manifest((0, 15), (15, 15), (45, 20))
        key = native_preview.window_key(base, 20, 40)
        far = manifest((0, 15), (15, 15), (46, 19))      # a clip of the third window moved
        self.assertEqual(native_preview.window_key(far, 20, 40), key)
        near = manifest((0, 15), (15, 16), (45, 20))     # a clip seen in the window grew
        self.assertNotEqual(native_preview.window_key(near, 20, 40), key)

    def test_sound_never_changes_a_window(self):
        base = manifest((0, 30))
        sound = manifest((0, 30))
        sound["timeline_layers"].append({"id": "s", "clips": [{"id": "v", "type": "audio", "source": "/v.mp3", "start": 0, "duration": 30}]})
        self.assertEqual(native_preview.window_key(base, 0, 20), native_preview.window_key(sound, 0, 20))

    def test_the_last_window_ends_with_the_film(self):
        self.assertEqual(native_preview.window_bounds(47.5, 2), (40.0, 47.5))
        self.assertEqual(native_preview._total(manifest((0, 10), (10, 37.5))), 47.5)


class StoredWindowsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old = store.DATA_ROOT, store.PROJECTS_ROOT
        store.DATA_ROOT = Path(self.temp.name)
        store.PROJECTS_ROOT = store.DATA_ROOT / "projects"

    def tearDown(self):
        store.DATA_ROOT, store.PROJECTS_ROOT = self.old
        self.temp.cleanup()

    def window(self, pid, name, size, age):
        path = store.PROJECTS_ROOT / pid / "native-preview" / name
        path.mkdir(parents=True)
        (path / "gpu-project.json").write_bytes(b"x" * size)
        stamp = time.time() - age
        os.utime(path, (stamp, stamp))
        return path

    def test_the_oldest_windows_go_first_once_the_cap_is_passed(self):
        new = self.window("a" * 24, "w0001-k", 400, 10)
        middle = self.window("b" * 24, "w0000-k", 400, 100)
        old = self.window("a" * 24, "w0002-k", 400, 1000)
        native_preview._limit(cap=900)
        self.assertTrue(new.exists())
        self.assertTrue(middle.exists())
        self.assertFalse(old.exists())

    def test_a_ready_window_is_answered_and_the_next_one_is_prepared_ahead(self):
        project = {"id": "c" * 24}
        film = manifest((0, 50))
        key = native_preview.window_key(film, 20, 40)
        self.window(project["id"], f"w0001-{key}", 10, 0)
        with mock.patch("capcut_previews.preview_manifest", return_value=film), \
                mock.patch.object(native_preview, "_start", return_value={"status": "preparing"}) as start:
            answer = native_preview.request(project, 27.3)
        self.assertEqual(answer["status"], "ready")
        self.assertEqual((answer["start"], answer["end"]), (20.0, 40.0))
        start.assert_called_once_with(project, 2)

    def test_a_window_not_ready_is_prepared_in_the_background(self):
        project = {"id": "d" * 24}
        (store.PROJECTS_ROOT / project["id"]).mkdir(parents=True)
        film = manifest((0, 50))
        with mock.patch("capcut_previews.preview_manifest", return_value=film), \
                mock.patch.object(native_preview, "_start", return_value={"status": "preparing"}) as start:
            answer = native_preview.request(project, 5)
        self.assertEqual(answer["status"], "preparing")
        self.assertEqual(start.call_args.args[:2], (project, 0))


if __name__ == "__main__":
    unittest.main()

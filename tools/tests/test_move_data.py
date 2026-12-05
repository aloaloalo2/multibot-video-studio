import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import move_data  # noqa: E402
import workspace_paths  # noqa: E402


class MoveDataTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.youtube = root / "YOUTUBE"
        self.app = self.youtube / "VideoKey Studio"
        self.old = self.app / "backend" / "data"
        self.support = root / "Library" / "Application Support" / "VideoKey Studio"
        (self.old / "projects" / "p1").mkdir(parents=True)
        (self.old / "projects" / "p1" / "project.json").write_text(json.dumps(
            {"assets": [{"path": str(self.old / "projects/p1/media/a.png")}], "other": str(self.youtube / "Канал")}, ensure_ascii=False))
        (self.old / "settings.json").write_text("{}")
        (self.old / "big.bin").write_bytes(b"x" * 1000)
        razgon = self.app / "razgon-2d-studio" / "projects" / "film"
        razgon.mkdir(parents=True)
        (razgon / "razgon.json").write_text(json.dumps({"studio": str(self.old) + "/projects/p1"}))
        self.support.mkdir(parents=True)
        (self.support / "desktop.json").write_text(json.dumps({"root": str(self.app)}))
        self.patches = [mock.patch.object(workspace_paths, "LEGACY_DATA", self.old),
                        mock.patch.object(workspace_paths, "DEFAULT_YOUTUBE_ROOT", self.youtube),
                        mock.patch.object(workspace_paths, "support_folder", lambda: self.support),
                        mock.patch.object(move_data, "APP", self.app),
                        mock.patch.dict(os.environ, {}, clear=False)]
        for patch in self.patches:
            patch.start()
        os.environ.pop("MULTIBOT_STUDIO_DATA", None)

    def tearDown(self):
        for patch in reversed(self.patches):
            patch.stop()
        self.temp.cleanup()

    def test_the_data_moves_its_paths_follow_and_the_old_place_links_to_it(self):
        new = self.support / "Data"
        self.assertIn("перенесено", move_data.move())
        project = json.loads((new / "projects/p1/project.json").read_text())
        self.assertEqual(project["assets"][0]["path"], str(new / "projects/p1/media/a.png"))
        self.assertEqual(project["other"], str(self.youtube / "Канал"))   # the channel folder stays
        self.assertEqual(json.loads((self.app / "razgon-2d-studio/projects/film/razgon.json").read_text())["studio"], str(new) + "/projects/p1")
        self.assertTrue(self.old.is_symlink())
        self.assertEqual((self.old / "big.bin").read_bytes(), b"x" * 1000)
        self.assertEqual(workspace_paths.data_root(), new.resolve())
        self.assertEqual(json.loads((new / "settings.json").read_text())["youtube_root"], str(self.youtube))
        self.assertTrue(json.loads((new / "moved-from.json").read_text())["rewritten"])
        self.assertIn("вже", move_data.move())   # a second start does nothing

    def test_a_move_cut_before_its_rewrite_is_finished_at_the_next_start(self):
        new = self.support / "Data"
        with mock.patch.object(move_data, "finish", return_value=False):
            move_data.move()
        self.assertIn(str(self.old), (new / "projects/p1/project.json").read_text())
        self.assertIn("завершено", move_data.move())
        self.assertNotIn(str(self.old) + "/", (new / "projects/p1/project.json").read_text())

    def test_a_fresh_install_has_no_chosen_channel_folder(self):
        import shutil
        shutil.rmtree(self.old)
        self.assertIn("вже", move_data.move())
        self.assertEqual(workspace_paths.data_root(), self.support / "Data")
        self.assertIsNone(workspace_paths.chosen_youtube_root())

    def test_data_set_elsewhere_by_the_environment_stays(self):
        with mock.patch.dict(os.environ, {"MULTIBOT_STUDIO_DATA": str(self.old)}):
            self.assertIn("лишаються", move_data.move())
        self.assertFalse(self.old.is_symlink())


if __name__ == "__main__":
    unittest.main()

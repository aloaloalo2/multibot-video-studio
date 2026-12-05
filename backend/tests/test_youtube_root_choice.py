import tempfile
import unittest
from pathlib import Path
from unittest import mock

import store  # noqa: I001 (store first: channel_store imports it)
import channel_store
import workspace_paths


class YoutubeRootChoiceTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.patches = [mock.patch.object(store, "YOUTUBE_ROOT", workspace_paths.DEFAULT_YOUTUBE_ROOT),
                        mock.patch.object(store, "YOUTUBE_ROOT_CHOSEN", False),
                        mock.patch.object(store, "GLOBAL_SETTINGS_PATH", root / "settings.json")]
        for patch in self.patches:
            patch.start()
        self.videos = root / "Videos"
        self.videos.mkdir()

    def tearDown(self):
        for patch in reversed(self.patches):
            patch.stop()
        self.temp.cleanup()

    def test_nothing_is_created_before_the_folder_of_videos_is_chosen(self):
        self.assertFalse(store.global_settings()["youtube_root_chosen"])
        self.assertEqual(store.global_settings()["youtube_root"], "")
        with self.assertRaises(store.StudioError) as refused:
            store.create_project("a" * 16, "Випуск")
        self.assertEqual(refused.exception.status, 409)
        with self.assertRaises(store.StudioError):
            channel_store.create_channel("Канал")

    def test_another_setting_saved_first_keeps_the_folder_unchosen_and_choosing_it_counts(self):
        store.update_global_settings({"publish_runway": False})
        self.assertNotIn("youtube_root", store.read_json(store.GLOBAL_SETTINGS_PATH, {}))
        self.assertFalse(store.global_settings()["youtube_root_chosen"])
        settings = store.update_global_settings({"youtube_root": str(self.videos)})
        self.assertTrue(settings["youtube_root_chosen"])
        self.assertEqual(store.read_json(store.GLOBAL_SETTINGS_PATH, {})["youtube_root"], str(self.videos.resolve()))
        store.require_youtube_root()


if __name__ == "__main__":
    unittest.main()

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import store


class UnavailableFormatsTest(unittest.TestCase):
    """Video made for a line cannot be made yet: its share is always 0 (user, 3 December 2026)."""

    def test_a_video_share_goes_to_the_created_pictures(self):
        settings = {"weights": {"generated_video": 11, "generated_photo": 79, "animation": 10}, "weights_auto": ["generated_video"]}
        self.assertTrue(store.cap_code_animation(settings))
        self.assertEqual(settings["weights"], {"generated_photo": 90, "animation": 10})
        self.assertEqual(settings["weights_auto"], [])

    def test_an_episodes_own_shares_lose_the_video_too(self):
        self.assertEqual(store.capped_weights({"stock_video": 5, "text": 95}), {"text": 95, "generated_photo": 5})

    def test_shares_without_video_stay(self):
        settings = {"weights": {"generated_photo": 90, "text": 10}}
        self.assertFalse(store.cap_code_animation(settings))
        self.assertEqual(settings["weights"], {"generated_photo": 90, "text": 10})


if __name__ == "__main__":
    unittest.main()

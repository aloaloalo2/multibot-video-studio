"""Code animation takes at most a tenth of a film on every channel (user, 2 December 2026: «щоб більше 10 ніколи в ніяких
проєктах кодова інфографіка не могла бути фізично… може бути 11, 12, типу случайно так вийде»)."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import director_plan
import motion_direction
import planner
import store


class CodeAnimationCapTest(unittest.TestCase):
    def test_the_share_cannot_be_saved_above_the_cap(self):
        store.validate_settings({"weights": {"generated_photo": 90, "animation": 10}})
        with self.assertRaisesRegex(store.StudioError, "не більше 10%"):
            store.validate_settings({"weights": {"generated_photo": 89, "animation": 11}})

    def test_the_freed_share_goes_to_the_other_auto_formats_equally(self):
        settings = {"weights": {"generated_photo": 28, "animation": 27, "razgon_2d": 27, "host": 14, "text": 4},
                    "weights_auto": ["generated_photo", "animation", "razgon_2d"]}
        self.assertTrue(store.cap_code_animation(settings))
        self.assertEqual(settings["weights"], {"generated_photo": 36, "animation": 10, "razgon_2d": 36, "host": 14, "text": 4})
        self.assertFalse(store.cap_code_animation(settings))          # nothing left to change

    def test_without_auto_formats_the_pictures_take_it_by_their_shares_and_host_and_text_stay(self):
        settings = {"weights": {"generated_photo": 25, "animation": 47, "razgon_2d": 20, "text": 8}}
        store.cap_code_animation(settings)
        self.assertEqual(settings["weights"], {"generated_photo": 46, "animation": 10, "razgon_2d": 36, "text": 8})
        alone = {"weights": {"animation": 80, "host": 20}}
        store.cap_code_animation(alone)
        self.assertEqual(alone["weights"], {"animation": 10, "host": 20, "generated_photo": 70})
        own = {"stock_photo": 60, "animation": 40}
        self.assertEqual(store.capped_weights(own), {"stock_photo": 90, "animation": 10})
        self.assertEqual(own["animation"], 40)                        # the episode's saved shares are not rewritten

    def test_a_channel_saved_before_the_cap_is_read_capped_and_written_once_at_start(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(store, "DATA_ROOT", Path(temp)):
            folder = Path(temp) / "Channel"
            folder.mkdir()
            config = store.channel_settings_path(folder)
            config.parent.mkdir(parents=True)
            config.write_text(json.dumps({"weights": {"generated_photo": 34, "animation": 43, "razgon_2d": 15, "text": 8}}))
            self.assertEqual(store.read_channel_settings(folder)["weights"]["animation"], 10)
            self.assertEqual(json.loads(config.read_text())["weights"]["animation"], 43)   # a read does not write
            store.cap_code_animation_at_start()
            saved = json.loads(config.read_text())["weights"]
            self.assertEqual((saved["animation"], sum(saved.values())), (10, 100))
            self.assertEqual(saved["text"], 8)

    def test_the_directors_plan_is_refused_above_the_ceiling_even_for_an_auto_format(self):
        script = "One. Two. Three. Four. Five. Six. Seven. Eight."
        channel = {"id": "c" * 16, "settings": {"weights": {"text": 50, "generated_photo": 40, "animation": 10},
                                                "weights_auto": ["generated_photo", "animation"], "max_sentences_per_scene": 3}}
        alignment = [{"text": text, "start": i * 2 + .1, "end": i * 2 + 1.9} for i, text in enumerate(planner.split_sentences(script))]
        plan = planner.build_plan(script, planner.effective_settings(channel["settings"]), "Test", duration=16.5, alignment=alignment)
        plan["timing"]["audio"] = {"duration": 16.5}
        frames = lambda *spec: [{"sentences": numbers, "format": kind, "idea": "a picture"} for numbers, kind in spec]
        with patch.object(store, "load_project", return_value={"id": "a" * 24, "channel_id": "c" * 16}), \
                patch.object(store, "load_project_plan", side_effect=lambda pid: plan), \
                patch.object(store, "list_channels", return_value=[channel]):
            self.assertEqual(director_plan.sentences("a" * 24)["ceilings"], {"animation": 10})
            good = frames(([1, 2], "text"), ([3, 4], "generated_photo"), ([5, 6], "text"), ([7, 8], "generated_photo"))
            self.assertTrue(director_plan.apply("a" * 24, good, dry_run=True)["ok"])
            over = frames(([1, 2], "text"), ([3, 4], "animation"), ([5, 6], "text"), ([7, 8], "generated_photo"))
            result = director_plan.apply("a" * 24, over, dry_run=True)
            self.assertFalse(result["ok"])
            self.assertTrue(any("Кодова анімація" in problem and "10%" in problem for problem in result["problems"]))


class LightNoiseOnPicturesTest(unittest.TestCase):
    """user, 2 December 2026: «на звичайні картинки інколи я дозволяю накинути якийсь ефект легенький… білий шум, чорний
    шум… щоб не було просто картинка йде, да і все»"""

    def test_the_frame_agent_may_lay_a_light_noise_on_an_ordinary_picture(self):
        rule = motion_direction.LIVING_FRAMES
        self.assertIn("На звичайну картинку", rule)
        for effect in ("capcut_e05 білий шум", "capcut_e03 чорний шум", "capcut_e04 зернистість"):
            self.assertIn(effect, rule)
        self.assertIn("--strength 0.1–0.3", rule)
        self.assertIn("не на кожну", rule)


if __name__ == "__main__":
    unittest.main()

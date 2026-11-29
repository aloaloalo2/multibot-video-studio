"""Big pictures without lettering go to the cheap 4K model; anything that must show words stays on the strong one
(29 November 2026). The kit's codex_image.py decides from its --text flag and the prompt."""
import re
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parents[2] / "razgon-plugin/razgon-2d-studio-plugin/skills/make-2d-video/kit/tools/codex_image.py"


class LetteringTest(unittest.TestCase):
    def test_lettering_is_seen_in_the_prompt(self):
        source = KIT.read_text(encoding="utf-8")
        lettering = eval(re.search(r"LETTERING = (re\.compile\(.*?re\.I\))", source, re.S).group(1))
        for text in ("Photo of a woman holding a sign that reads «STOP»", "An infographic of the kidney with labels", "A chart of temperatures"):
            self.assertTrue(lettering.search(text), text)
        for text in ("A 2 x 2 grid of four realistic photographs. No text, no letters, no logos anywhere.",
                     "Realistic photo of a doctor, phone photo style", "A dark nebula background, soft light"):
            self.assertFalse(lettering.search(text), text)
        self.assertIn('"--text"', source)
        self.assertIn("lettering=", source)

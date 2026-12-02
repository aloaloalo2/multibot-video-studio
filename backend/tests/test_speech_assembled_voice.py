import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import speech


class AssembledVoiceTest(unittest.TestCase):
    """A voice built from the studio's own takes never stops on a sentence Whisper missed (2 December 2026)."""

    def test_only_a_missing_boundary_blocks_an_assembled_voice(self):
        self.assertEqual(speech.blocking_issues(True), {"missing_boundary"})
        self.assertIn("missing_speech", speech.blocking_issues(False))
        self.assertIn("missing_speech", speech.blocking_issues(False, order_only=True))


    def test_an_unheard_sentence_takes_the_silent_hole(self):
        script = "Il reste une idée qui consiste à laisser le moteur sur Terre. C'est le projet privé Starshot présenté à New York avec Stephen Hawking. Le vaisseau devient une puce."
        heard = "Il reste une idée qui consiste à laisser".split()
        words = [{"text": w, "start": i * .3, "end": i * .3 + .25, "probability": .9} for i, w in enumerate(heard)]
        words += [{"text": "Le", "start": 10.0, "end": 10.2, "probability": .9}]
        words += [{"text": w, "start": 10.5 + i * .3, "end": 10.7 + i * .3, "probability": .9} for i, w in enumerate("Le vaisseau devient une puce.".split())]
        report = speech.compare_script(script, words, 13, True)
        second = report["phrases"][1]
        self.assertEqual(report["status"], "matched")
        self.assertGreater(second["end"] - second["start"], 3)


if __name__ == '__main__':
    unittest.main()

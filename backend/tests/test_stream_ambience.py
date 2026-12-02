import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np  # noqa: E402
import stream_ambience  # noqa: E402


class AmbienceTests(unittest.TestCase):
    def test_every_sound_is_new_loops_and_fits_its_length(self):
        for kind in stream_ambience.KINDS:
            one, two = stream_ambience.render(kind, 12), stream_ambience.render(kind, 12)
            self.assertEqual(one.shape, (2, 12 * stream_ambience.RATE))
            self.assertLessEqual(float(np.abs(one).max()), .71)
            self.assertFalse(np.allclose(one, two))                         # random on every press
            step = float(np.abs(np.diff(one, axis=1)).mean())
            self.assertLess(float(np.abs(one[:, 0] - one[:, -1]).max()), 12 * step + .05)   # no click where it loops

    def test_a_long_cycle_is_split_into_an_exact_fraction(self):
        project = {'tracks': [{'clips': [{'kind': 'audio', 'start': 0, 'duration': 1500.0}]}]}
        cycle = stream_ambience.cycle_seconds(project)
        parts = -(-cycle // stream_ambience.LONGEST)
        self.assertEqual((cycle, parts, cycle / parts), (1500.0, 3, 500.0))


if __name__ == '__main__':
    unittest.main()

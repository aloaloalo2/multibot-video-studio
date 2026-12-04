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

    def test_the_fire_comes_as_crackles_and_noise_each_with_its_own_volume(self):
        """4 December 2026: «шум каміна і шум окремо зроби щоб можна було регулювати»."""
        parts = stream_ambience.render('fire', 12, seed=1, stems=True)
        self.assertEqual(parts['crackle'].shape, parts['noise'].shape)
        for key in ('crackle', 'noise'):
            self.assertAlmostEqual(float(np.abs(parts[key]).max()), .7, places=3)
        self.assertGreater(parts['noise_volume'], 0)
        # crackles at 1 and noise at noise_volume give back the earlier, full mix
        mix = parts['crackle'] + parts['noise'] * parts['noise_volume']
        self.assertGreater(float(np.abs(mix).max()), .7)

    def test_the_fire_lays_its_noise_on_a_row_of_its_own(self):
        import copy
        import tempfile
        from unittest.mock import patch
        project = {'tracks': [{'id': 'music', 'name': 'Музика', 'clips': [{'kind': 'audio', 'start': 0, 'duration': 8.0}]},
                              {'id': 'sound', 'name': 'Звуки', 'clips': []}]}
        actions = []

        def apply(pid, action, payload):
            actions.append((action, payload))
            if action == 'add_layer':
                project['tracks'].insert(payload['to_index'], {'id': 'noise', 'name': payload['name'], 'clips': []})
            elif action == 'add_clip':
                next(l for l in project['tracks'] if l['id'] == payload['layer_id'])['clips'].append({'id': payload['title'], **payload})
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(stream_ambience.store, 'load_project', lambda pid: copy.deepcopy(project)), \
                patch.object(stream_ambience.store, 'project_dir', lambda pid: Path(folder)), \
                patch.object(stream_ambience.store, 'import_asset_file', lambda p, path, kind: {'id': path.stem}), \
                patch.object(stream_ambience.store, 'apply_action', apply):
            made = stream_ambience.generate('p', 'fire', 'sound')
        names = [l['name'] for l in project['tracks']]
        self.assertEqual(names, ['Музика', 'Камін · шум', 'Звуки'])
        clips = {c['title']: c for l in project['tracks'] for c in l['clips'] if c.get('title')}
        self.assertEqual(clips['Камін · тріск']['volume'], stream_ambience.VOLUME)
        self.assertAlmostEqual(clips['Камін · шум']['volume'], made['noise_volume_as_before'] * stream_ambience.NOISE_START, places=2)

    def test_a_long_cycle_is_split_into_an_exact_fraction(self):
        project = {'tracks': [{'clips': [{'kind': 'audio', 'start': 0, 'duration': 1500.0}]}]}
        cycle = stream_ambience.cycle_seconds(project)
        parts = -(-cycle // stream_ambience.LONGEST)
        self.assertEqual((cycle, parts, cycle / parts), (1500.0, 3, 500.0))


if __name__ == '__main__':
    unittest.main()

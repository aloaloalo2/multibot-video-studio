"""A 4K upscale shown on the cards and swapped in by the studio itself (29 November 2026)."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import store
import upscale_jobs


class UpscaleJobsTest(unittest.TestCase):
    def test_progress_counts_finished_frames_while_the_process_runs(self):
        root = Path(tempfile.mkdtemp())
        out = root / 'out'; out.mkdir()
        for i in range(3):
            (out / f'{i:06d}.png').write_bytes(b'x')
        with patch.object(store, 'project_dir', lambda pid: root), patch.object(upscale_jobs, 'alive', lambda p: True):
            upscale_jobs.register('p', 72, str(out), 1)
            self.assertEqual(upscale_jobs.progress('p'), {'done': 3, 'total': 72, 'progress': 4, 'label': ''})
        with patch.object(store, 'project_dir', lambda pid: root), patch.object(upscale_jobs, 'alive', lambda p: False):
            self.assertIsNone(upscale_jobs.progress('p'))

    def test_the_finished_video_replaces_the_old_one_once(self):
        root = Path(tempfile.mkdtemp())
        result = root / 'up.mp4'; result.write_bytes(b'v' * 2048)
        project = {'id': 'p', 'tracks': [{'clips': [{'id': 'a', 'asset_id': 'old'}, {'id': 'b', 'asset_id': 'old'}, {'id': 'c', 'asset_id': 'x'}]}]}
        calls = []
        with patch.object(store, 'project_dir', lambda pid: root), patch.object(upscale_jobs, 'alive', lambda p: False), \
                patch.object(store, 'media_duration', lambda p: 3.0), patch.object(store, 'load_project', lambda pid: project), \
                patch.object(store, 'import_asset_file', lambda proj, src, name: {'id': 'new', 'name': 'up.mp4'}), \
                patch.object(store, 'apply_action', lambda pid, action, payload: calls.append(payload)):
            upscale_jobs.register('p', 72, str(root), 1, result=str(result), replace_asset='old')
            self.assertTrue(upscale_jobs.finish('p'))
            self.assertFalse(upscale_jobs.finish('p'))   # once
        self.assertEqual([a['payload']['clip_id'] for a in calls[0]['actions']], ['a', 'b'])
        self.assertEqual(calls[1]['actions'][0]['payload']['changes'], {'title': 'up.mp4'})


if __name__ == '__main__':
    unittest.main()

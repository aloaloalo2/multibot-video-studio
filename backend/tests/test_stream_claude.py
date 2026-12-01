import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import stream_claude
import store


class StreamClaudeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        self.pid = 'a' * 24
        self.project = {'id': self.pid, 'channel_id': 'b' * 16}
        self.paths = patch.object(store, 'project_dir', return_value=self.folder)
        self.paths.start()

    def tearDown(self):
        stream_claude.ACTIVE.discard(self.pid)
        self.paths.stop()
        self.temp.cleanup()

    def test_interrupted_job_is_marked_failed(self):
        (self.folder / 'stream-claude.json').write_text(json.dumps({'status': 'running'}))
        self.assertEqual(stream_claude.state(self.pid)['status'], 'failed')

    def test_running_job_blocks_duplicate_and_export(self):
        with patch.object(store, 'load_project', return_value=self.project), patch.object(store, 'get_channel_folder', return_value=self.folder), patch.object(store, 'read_channel_settings', return_value={'stream_24_7': True}):
            stream_claude.ACTIVE.add(self.pid)
            with self.assertRaises(store.StudioError):
                stream_claude.start(self.pid, 'Виправ луп', lambda _: False)
            stream_claude.ACTIVE.clear()
            with self.assertRaises(store.StudioError):
                stream_claude.start(self.pid, 'Виправ луп', lambda _: True)

    def test_worker_uses_current_project_and_reports_result(self):
        class Guard:
            closed = False
            def close(self): self.closed = True
        guard = Guard()
        job = {'id': '123', 'notes': 'Виправ луп', 'status': 'queued'}
        stream_claude.ACTIVE.add(self.pid)
        with patch.object(stream_claude.director, 'executable', return_value=Path('/tmp/claude')), patch.object(stream_claude.director, 'claude', return_value=(0, {'result': 'Готово'})) as run:
            stream_claude.run(self.pid, job, {}, guard)
        self.assertIn(self.pid, run.call_args.args[1])
        self.assertIn('Виправ луп', run.call_args.args[1])
        self.assertEqual(stream_claude.state(self.pid)['result'], 'Готово')
        self.assertTrue(guard.closed)
        self.assertNotIn(self.pid, stream_claude.ACTIVE)


if __name__ == '__main__': unittest.main()

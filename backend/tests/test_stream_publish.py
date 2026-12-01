import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import stream_publish


class PublishStatusTests(unittest.TestCase):
    def test_short_export_is_available_while_youtube_is_rendering_or_cancelled(self):
        with tempfile.TemporaryDirectory() as folder:
            short = Path(folder) / 'short.mp4'
            long = Path(folder) / 'long.mp4'
            short.touch()
            long.touch()
            job = {'export_target': 'both', 'stream_output_path': str(short), 'output_path': str(long)}
            for status in ('running', 'failed', 'cancelled'):
                self.assertEqual(stream_publish.outputs([{**job, 'status': status}]), {'stream': str(short)})
            self.assertEqual(stream_publish.outputs([{**job, 'status': 'complete'}]),
                             {'stream': str(short), 'youtube': str(long)})

    def test_completed_upload_is_remembered_only_for_same_export(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            export = root / 'video.mp4'
            export.write_bytes(b'video')
            project = {'id': 'project', 'episode_path': str(root)}
            completed = threading.Event()
            def fake_transfer(path, key, saved, progress, should_stop):
                self.assertEqual(path, export.resolve())
                completed.set()
            with mock.patch.object(stream_publish, 'BASE', 'https://stream.example/api/'), \
                 mock.patch.object(stream_publish.store, 'project_dir', return_value=root), \
                 mock.patch.object(stream_publish.credentials, 'vault') as vault, \
                 mock.patch.object(stream_publish, 'transfer', side_effect=fake_transfer):
                vault.return_value.read.return_value = 'test-key'
                stream_publish.start(project, str(export))
                self.assertTrue(completed.wait(3))
                deadline = time.monotonic() + 3
                while stream_publish.status('project', str(export)).get('status') == 'running' and time.monotonic() < deadline:
                    time.sleep(.01)
                self.assertEqual(stream_publish.status('project', str(export))['status'], 'complete')
                stream_publish.TASKS.clear()
                self.assertEqual(stream_publish.status('project', str(export))['status'], 'complete')
                export.write_bytes(b'new export')
                self.assertEqual(stream_publish.status('project', str(export)), {})


if __name__ == '__main__':
    unittest.main()

class ResumeTransferTests(unittest.TestCase):
    def test_paused_upload_resumes_at_confirmed_server_offset(self):
        import json
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        received = bytearray()
        offsets = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def reply(self, value, status=200):
                payload = json.dumps(value).encode()
                self.send_response(status)
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            def do_POST(self):
                self.rfile.read(int(self.headers.get('Content-Length', '0')))
                if self.path == '/uploads':
                    self.reply({'id': 'a' * 32, 'offset': 0, 'chunk_size': 4}, 201)
                else:
                    self.reply({'ok': True})
            def do_GET(self):
                self.reply({'status': 'uploading', 'offset': len(received), 'size': 10})
            def do_PUT(self):
                offset = int(self.headers['X-Upload-Offset'])
                offsets.append(offset)
                self.assert_offset = offset == len(received)
                if not self.assert_offset:
                    self.reply({'error': 'offset'}, 409)
                    return
                received.extend(self.rfile.read(int(self.headers['Content-Length'])))
                self.reply({'offset': len(received)})
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as folder, mock.patch.object(stream_publish, 'BASE', f'http://127.0.0.1:{server.server_port}/'):
                path = Path(folder) / 'video.mp4'
                path.write_bytes(b'abcdefghij')
                saved = {}
                stop = threading.Event()
                def progress(media_id, offset):
                    saved.update(media_id=media_id, offset=offset)
                    if offset == 4:
                        stop.set()
                with self.assertRaises(stream_publish.UploadPaused):
                    stream_publish.transfer(path, 'test-key', {}, progress, stop.is_set)
                self.assertEqual(bytes(received), b'abcd')
                stream_publish.transfer(path, 'test-key', saved, lambda *args: None, lambda: False)
                self.assertEqual(bytes(received), b'abcdefghij')
                self.assertEqual(offsets, [0, 4])
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import store


class MeasureMemoTests(unittest.TestCase):
    """What the studio measured about a file (its length, its fingerprint) is there after the next start."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        self.patches = [patch.object(store, 'DATA_ROOT', self.root), patch.object(store, '_MEMOS_LOADED', set()),
                        patch.object(store, '_MEMOS_DIRTY', {}), patch.object(store, '_AUDIO_HASH_CACHE', {})]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in self.patches:
            item.stop()
        self.folder.cleanup()

    def test_a_save_keeps_what_another_process_saved_meanwhile(self):
        target = self.root / 'duration-cache.json'
        target.write_text(json.dumps([['/other/film.mp4', 5, 7, 12.5]]))
        mine = {('/my/film.mp4', 1, 2): 3.0}
        store._memo_save('duration-cache.json', mine)
        store._memo_flush()
        rows = {tuple(row[:3]): row[3] for row in json.loads(target.read_text())}
        self.assertEqual(rows, {('/other/film.mp4', 5, 7): 12.5, ('/my/film.mp4', 1, 2): 3.0})

    def test_a_fingerprint_is_not_read_again_after_a_restart(self):
        sound = self.root / 'voice.wav'
        sound.write_bytes(b'voice' * 1000)
        first = store.audio_fingerprint(sound)
        store._memo_flush()
        with patch.object(store, '_AUDIO_HASH_CACHE', {}), patch.object(store, '_MEMOS_LOADED', set()), \
                patch.object(store.hashlib, 'sha256', side_effect=AssertionError('the file was read again')):
            self.assertEqual(store.audio_fingerprint(sound), first)

    def test_a_changed_file_is_read_again(self):
        sound = self.root / 'voice.wav'
        sound.write_bytes(b'voice' * 1000)
        first = store.audio_fingerprint(sound)
        store._memo_flush()
        sound.write_bytes(b'other' * 1200)
        with patch.object(store, '_AUDIO_HASH_CACHE', {}), patch.object(store, '_MEMOS_LOADED', set()):
            self.assertNotEqual(store.audio_fingerprint(sound), first)


if __name__ == '__main__':
    unittest.main()

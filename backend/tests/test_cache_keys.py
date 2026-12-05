"""Waveforms and library thumbnails made under a file's full path are kept after the data folder moved."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cache_keys
import store
import thumbnails
import waveforms
import workspace_paths


class AdoptTest(unittest.TestCase):
    def test_a_waveform_and_a_thumbnail_keep_their_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "Data"
            old = Path(temp) / "old" / "data"
            project = root / "projects" / ("a" * 24)
            (project / "media").mkdir(parents=True)
            voice = project / "media" / "voice.wav"
            voice.write_bytes(b"v" * 50)
            (project / "project.json").write_text(json.dumps({"assets": [{"path": str(voice)}]}))
            (root / "moved-from.json").write_text(json.dumps({"from": str(old)}))
            stat = voice.stat()
            old_path = f"{old}/projects/{'a' * 24}/media/voice.wav"
            (project / "waveforms").mkdir()
            wave_old = hashlib.sha256((old_path + str(stat.st_size) + str(stat.st_mtime_ns) + "8000").encode()).hexdigest()
            (project / "waveforms" / f"{wave_old}.json").write_text("[1]")
            (project / "thumbnails").mkdir()
            thumb_old = hashlib.sha256(f"{old_path}:{stat.st_size}:{stat.st_mtime_ns}".encode()).hexdigest()[:24]
            (project / "thumbnails" / f"{thumb_old}.webp").write_bytes(b"webp")
            with mock.patch.object(store, "DATA_ROOT", root), mock.patch.object(workspace_paths, "data_root", return_value=root):
                self.assertEqual(cache_keys.adopt_moved(), 2)
                cache, _ = waveforms.peaks_file(voice, project / "waveforms")
                self.assertEqual(cache.read_text(), "[1]")                          # nothing counted again
                self.assertEqual(thumbnails.get(voice, "image", project / "thumbnails").read_bytes(), b"webp")
                self.assertEqual(cache_keys.adopt_moved(), 0)


if __name__ == "__main__":
    unittest.main()

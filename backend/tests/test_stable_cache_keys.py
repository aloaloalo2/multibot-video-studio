"""Cache keys do not depend on where the data folder lies (user, 5 December 2026: after the data moved to Application
Support «плей нажимаю і ні звуку нема»: every leveled voice was keyed by its full path and was made again)."""
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import audio_level
import store
import workspace_paths


class StableKeyTest(unittest.TestCase):
    def test_a_file_in_the_data_folder_keeps_its_key_when_the_folder_moves(self):
        with tempfile.TemporaryDirectory() as temp:
            old, new = Path(temp) / "old", Path(temp) / "new"
            (old / "projects" / "p").mkdir(parents=True)
            voice = old / "projects" / "p" / "voice.wav"
            voice.write_bytes(b"x" * 10)
            before = workspace_paths.stable(voice, old)
            os.rename(old, new)
            self.assertEqual(workspace_paths.stable(new / "projects" / "p" / "voice.wav", new), before)
            self.assertEqual(before, "@data/projects/p/voice.wav")
            outside = Path(temp) / "music.mp3"
            self.assertEqual(workspace_paths.stable(outside, new), os.path.realpath(outside))


class AdoptMovedTest(unittest.TestCase):
    def test_copies_and_measures_made_under_the_old_path_are_kept(self):
        with tempfile.TemporaryDirectory() as temp:
            old, root = Path(temp) / "old" / "data", Path(temp) / "Data"
            (root / "projects" / "p").mkdir(parents=True)
            voice = root / "projects" / "p" / "voice.wav"
            voice.write_bytes(b"y" * 20)
            stat = voice.stat()
            old_key = f"{old}/projects/p/voice.wav\0{stat.st_size}\0{stat.st_mtime_ns}"
            (root / "moved-from.json").write_text(json.dumps({"from": str(old), "rewritten": True}))
            (root / "audio_levels.json").write_text(json.dumps({old_key: {"lufs": -20.0, "peak": -3.0}}))
            leveled = root / "leveled"
            leveled.mkdir()
            name = hashlib.sha1(old_key.encode()).hexdigest()[:20]
            (leveled / f"{name}.flac").write_bytes(b"flac")
            (leveled / f"{name}.json").write_text(json.dumps({"source": str(voice), "size": stat.st_size}))
            # a copy of an older version of the voice is not taken for this one
            stale = hashlib.sha1(f"{old}/projects/p/voice.wav\0{stat.st_size}\0{stat.st_mtime_ns - 5}".encode()).hexdigest()[:20]
            (leveled / f"{stale}.flac").write_bytes(b"old")
            (leveled / f"{stale}.json").write_text(json.dumps({"source": str(voice), "size": stat.st_size}))
            with mock.patch.object(store, "DATA_ROOT", root), mock.patch.object(audio_level, "CACHE", root / "audio_levels.json"), \
                    mock.patch.object(audio_level, "LEVELED", leveled):
                self.assertEqual(audio_level.adopt_moved(), 2)
                self.assertEqual(audio_level.measure(voice), {"lufs": -20.0, "peak": -3.0})   # no ffmpeg
                with mock.patch.object(audio_level, "_build") as build:
                    copy = audio_level.leveled(voice, wait=False)
                build.assert_not_called()
                self.assertEqual(copy.read_bytes(), b"flac")
                self.assertTrue((leveled / f"{stale}.flac").is_file())
                self.assertEqual(audio_level.adopt_moved(), 0)


if __name__ == "__main__":
    unittest.main()

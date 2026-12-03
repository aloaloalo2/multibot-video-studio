"""An episode in the publishing queue goes to one session only (26 November 2026: three waiting sessions each uploaded
Andromeda: «чому 3 сесії публікують роліки?… це баг публікації»)."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import youtube_publish as y


class ClaimTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        data = Path(self.tmp.name)
        for pid in ("a" * 24, "b" * 24):
            (data / "projects" / pid).mkdir(parents=True)
            (data / "projects" / pid / "project.json").write_text("{}")
        self.patches = [patch.object(y, "DATA", data), patch.object(y, "QUEUE", data / "youtube-queue.json"),
                        patch.object(y, "LISTENER", data / "youtube-listener.json"), patch.object(y, "LOCK", data / "youtube-queue.lock")]
        for p in self.patches:
            p.start()
        y.QUEUE.write_text(json.dumps([{"project": "a" * 24}, {"project": "b" * 24}]))

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_each_episode_is_taken_once(self):
        self.assertEqual(y.claim(), "a" * 24)
        self.assertEqual(y.claim(), "b" * 24)   # a second session gets the next one, never the same
        self.assertIsNone(y.claim())
        rows = json.loads(y.QUEUE.read_text())
        self.assertTrue(all(row["claimed"]["pid"] == os.getpid() for row in rows))

    def test_a_claim_left_by_a_session_that_never_prepared_expires(self):
        rows = [{"project": "a" * 24, "claimed": {"pid": 1, "at": 0}}]
        y.QUEUE.write_text(json.dumps(rows))
        self.assertEqual(y.claim(), "a" * 24)

    def test_a_second_waiting_session_is_told_to_finish(self):
        y.LISTENER.write_text(json.dumps({"pid": 4242}))
        with patch.object(y, "waiting", return_value=True):
            with self.assertRaises(y.studio.Failure) as caught:
                y.wait(poll=0.01)
        self.assertIn("Інша сесія", str(caught.exception))
        with patch.object(y, "waiting", return_value=False):
            self.assertEqual(y.wait(poll=0.01), "a" * 24)
        self.assertEqual(json.loads(y.LISTENER.read_text())["pid"], os.getpid())

    def test_prepare_takes_the_episode_off_the_queue(self):
        y.take("a" * 24)
        self.assertEqual([row["project"] for row in json.loads(y.QUEUE.read_text())], ["b" * 24])


    def test_a_second_session_stops_on_an_episode_another_live_session_publishes(self):
        """3 December 2026: the studio opened a new session and the waiting one took the same stream too."""
        state = y.DATA / "projects" / ("a" * 24) / "publishing.json"
        state.write_text(json.dumps({"at": 1, "owner": {"session": "first", "pid": 4242}}))
        with patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "second", "CLAUDE_PID": "5151"}):
            with patch.object(y, "alive", return_value=True):
                with self.assertRaises(y.studio.Failure) as caught:
                    y.guard("a" * 24)
                self.assertIn("інша сесія", str(caught.exception))
                self.assertEqual(y.main(["step", "a" * 24, "Відео у формі"]), 1)   # its marks are refused too
            with patch.object(y, "alive", return_value=False):
                y.guard("a" * 24)   # the owner is gone: the episode may be taken again
        with patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "first", "CLAUDE_PID": "4242"}):
            with patch.object(y, "alive", return_value=True):
                y.guard("a" * 24)   # the owner itself goes on
        state.write_text(json.dumps({"at": 1, "failed": "x", "owner": {"session": "first", "pid": 4242}}))
        with patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "second", "CLAUDE_PID": "5151"}):
            with patch.object(y, "alive", return_value=True):
                y.guard("a" * 24)   # after failed another session may continue


    def test_the_episode_is_held_as_soon_as_a_session_takes_it(self):
        """3 December 2026: «як тільки отримала вже інфу про цей ролик, вона вже блокує його»."""
        with patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "first", "CLAUDE_PID": "4242"}):
            self.assertEqual(y.claim(), "a" * 24)
        state = json.loads((y.DATA / "projects" / ("a" * 24) / "publishing.json").read_text())
        self.assertEqual(state["owner"]["session"], "first")
        y.QUEUE.write_text(json.dumps([{"project": "a" * 24}]))   # say the studio queued it again meanwhile
        with patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": "second", "CLAUDE_PID": "5151"}):
            with patch.object(y, "alive", return_value=True):
                self.assertIsNone(y.claim())   # the waiting session never gets it
                with self.assertRaises(y.studio.Failure):
                    with y.queue_lock():
                        y.hold("a" * 24)   # nor does a session sent to it by name


if __name__ == "__main__":
    unittest.main()


class MusicCreditsTest(unittest.TestCase):
    def test_the_music_goes_above_the_hashtags_in_the_description_language(self):
        text = "Я порахував, скільки світла летить від Андромеди.\n\n#космос #андромеда #галактика"
        out = y.with_credits(text, ["Pulsar, The Grey Room / Density & Time"])
        lines = out.splitlines()
        self.assertEqual(lines[-1], "#космос #андромеда #галактика")
        self.assertIn("Музика: Pulsar, The Grey Room / Density & Time (YouTube Audio Library)", out)
        self.assertEqual(y.with_credits(out, ["Pulsar, The Grey Room / Density & Time"]), out)   # once
        self.assertTrue(y.with_credits("Мы посчитали свет.", ["A, B"]).endswith("Музыка: A, B (YouTube Audio Library)"))
        self.assertEqual(y.with_credits("Text", []), "Text")


class OptionalCreditsTest(unittest.TestCase):
    """27 November 2026: «рандомно — якщо не треба вказувати, то можна не вказувати»."""

    def test_attribution_free_tracks_are_named_in_some_films_only(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder)
            (data / "music-library").mkdir()
            (data / "music-library" / "catalog.json").write_text(json.dumps([
                {"id": "free", "title": "Pulsar", "artist": "Grey Room", "license": "YouTube Audio Library, без зазначення автора"},
                {"id": "cc", "title": "Dawn", "artist": "Someone", "license": "Creative Commons Attribution 4.0"}]))
            named = []
            for n in range(40):
                pid = f"{n:024d}"
                (data / "projects" / pid).mkdir(parents=True)
                (data / "projects" / pid / "music-tracks.json").write_text(json.dumps(["free", "cc"]))
                with patch.object(y, "DATA", data):
                    credits = y.music_credits(pid)
                    self.assertEqual(credits, y.music_credits(pid))            # the same choice for a film every time
                self.assertIn("Dawn, Someone", credits)                         # attribution required: always
                named.append("Pulsar, Grey Room" in credits)
            self.assertTrue(any(named) and not all(named))                      # optional: some films, not all


class TimelineMusicTest(unittest.TestCase):
    def test_hand_placed_library_track_and_own_file_are_named(self):
        import json, tempfile
        from pathlib import Path
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder)
            (data / "music-library" / "files").mkdir(parents=True)
            (data / "music-library" / "files" / "cc.mp3").write_bytes(b"x" * 10)
            (data / "music-library" / "catalog.json").write_text(json.dumps([
                {"id": "cc", "title": "Dawn", "artist": "Someone", "file": "files/cc.mp3", "license": "CC BY 4.0"}]))
            pid = "a" * 24
            (data / "projects" / pid / "media").mkdir(parents=True)
            copy = data / "projects" / pid / "media" / "renamed.mp3"
            copy.write_bytes(b"x" * 10)
            own = data / "projects" / pid / "media" / "Kevin MacLeod - Gymnopedie No 1.mp3"
            own.write_bytes(b"y" * 5)
            (data / "projects" / pid / "project.json").write_text(json.dumps({
                "assets": [{"id": "1", "kind": "audio", "path": str(copy), "source": "local"},
                           {"id": "2", "kind": "audio", "path": str(own), "name": own.name, "source": "upload"}],
                "tracks": [{"name": "Музика", "clips": [{"kind": "audio", "asset_id": "1"}, {"kind": "audio", "asset_id": "2"}]}]}))
            with patch.object(y, "DATA", data):
                credits = y.music_credits(pid)
            self.assertIn("Dawn, Someone", credits)                           # found by its bytes, not by a saved list
            self.assertIn("Kevin MacLeod - Gymnopedie No 1", credits)         # the author's own file is named too

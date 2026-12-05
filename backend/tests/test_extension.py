import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import extension
import store


def sh(*args, cwd):
    subprocess.run(args, cwd=cwd, check=True, capture_output=True)


class ExtensionTest(unittest.TestCase):
    def test_it_finds_multi_bot_updates_it_and_never_over_local_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            origin, folder = tmp / "origin", tmp / "flow-bot" / "heygen-grabber"
            origin.mkdir()
            sh("git", "init", "-q", "-b", "main", cwd=origin)
            sh("git", "config", "user.email", "a@b", cwd=origin); sh("git", "config", "user.name", "a", cwd=origin)
            (origin / "manifest.json").write_text(json.dumps({"name": "Multi Bot", "version": "2.88", "permissions": ["tabs"]}))
            (origin / "popup.html").write_text("<html><head><style>\n body{}\n  </style></head><body>\n  <div>Meet</div>\n  <script src=\"popup.js\"></script>\n</body></html>\n")
            (origin / "popup.js").write_text("// meet search\n")
            sh("git", "add", ".", cwd=origin); sh("git", "commit", "-qm", "one", cwd=origin)
            sh("git", "config", "receive.denyCurrentBranch", "updateInstead", cwd=origin)
            sh("git", "clone", "-q", str(origin), str(folder), cwd=tmp)
            (origin / "manifest.json").write_text(json.dumps({"name": "Multi Bot", "version": "2.89", "permissions": ["tabs"]}))
            sh("git", "commit", "-qam", "two", cwd=origin)
            profile = tmp / "support" / "Google" / "Chrome" / "Default"
            profile.mkdir(parents=True)
            (profile / "Preferences").write_text(json.dumps({"extensions": {"settings": {
                "abc": {"manifest": {"name": "Multi Bot"}, "path": str(folder)}, "xyz": {"manifest": {"name": "Other"}, "path": str(tmp)}}}}))
            with mock.patch.object(extension, "SUPPORT", tmp / "support"):
                found = extension.state()
                self.assertEqual((found["path"], found["version"], found["behind"], found["dirty"]), (str(folder), "2.88", 1, []))
                (folder / "notes.txt").write_text("my own file")
                with self.assertRaises(store.StudioError):
                    extension.update()                           # never over the author's unsaved work
                self.assertEqual(extension.version(folder), "2.88")
                (folder / "notes.txt").unlink()
                done = extension.update()
                self.assertEqual((done["version"], done["behind"], done["ahead"]), ("2.89", 0, 0))
                self.assertNotIn("studioOpen", (folder / "popup.html").read_text())   # no studio button is put in any more

    def test_a_folder_following_no_branch_never_reads_as_the_latest(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "ext"
            folder.mkdir()
            sh("git", "init", "-q", "-b", "main", cwd=folder)
            sh("git", "config", "user.email", "a@b", cwd=folder); sh("git", "config", "user.name", "a", cwd=folder)
            (folder / "manifest.json").write_text(json.dumps({"name": "VideoKey Extension", "version": "5.4"}))
            sh("git", "add", ".", cwd=folder); sh("git", "commit", "-qm", "one", cwd=folder)
            with mock.patch.object(extension, "find", return_value=folder):
                found = extension.state(fetch=False)
            self.assertIn("error", found)
            self.assertNotIn("behind", found)

    def test_the_renamed_extension_is_found_too(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            folder = tmp / "ext"
            folder.mkdir()
            (folder / "manifest.json").write_text(json.dumps({"name": "VideoKey Extension", "version": "5.5"}))
            profile = tmp / "support" / "Google" / "Chrome" / "Default"
            profile.mkdir(parents=True)
            (profile / "Preferences").write_text(json.dumps({"extensions": {"settings": {
                "abc": {"manifest": {"name": "VideoKey Extension"}, "path": str(folder)}}}}))
            with mock.patch.object(extension, "SUPPORT", tmp / "support"):
                self.assertEqual(extension.find(), folder)

if __name__ == "__main__":
    unittest.main()

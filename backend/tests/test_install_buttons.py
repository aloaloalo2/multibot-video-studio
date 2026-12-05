"""«Встановити програму» and «Встановити розширення» (user, 5 December 2026): each offers itself only when the thing is
missing, never builds or clones over something already there, and says why it stopped."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import desktop_app  # noqa: E402
import extension  # noqa: E402
from studio_errors import StudioError  # noqa: E402


class DesktopAppTest(unittest.TestCase):
    def test_an_installed_app_is_not_installed_again(self):
        with mock.patch.object(desktop_app, "supported", return_value=True), \
             mock.patch.object(desktop_app, "installed_path", return_value=Path("/Applications/VideoKey Studio.app")):
            self.assertTrue(desktop_app.state()["installed"])
            with self.assertRaises(StudioError):
                desktop_app.install()

    def test_another_mac_is_told_it_cannot(self):
        with mock.patch.object(desktop_app, "supported", return_value=False):
            self.assertFalse(desktop_app.state()["supported"])
            with self.assertRaises(StudioError):
                desktop_app.install()


class ExtensionInstallTest(unittest.TestCase):
    def test_a_loaded_extension_is_left_alone(self):
        with mock.patch.object(extension, "find", return_value=Path("/x")), \
             mock.patch.object(extension, "state", return_value={"found": True}), \
             mock.patch.object(extension.subprocess, "run") as run:
            self.assertTrue(extension.install()["installed"])
            run.assert_not_called()

    def test_a_foreign_folder_of_that_name_is_never_cloned_over(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "VideoKey Extension"
            folder.mkdir()
            (folder / "notes.txt").write_text("mine")
            with mock.patch.object(extension, "find", return_value=None), mock.patch.object(extension, "FOLDER", folder), \
                 mock.patch.object(extension.subprocess, "run") as run:
                with self.assertRaises(StudioError):
                    extension.install()
                run.assert_not_called()

    def test_a_missing_extension_is_cloned_and_chrome_is_opened(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "VideoKey Extension"
            calls = []

            def run(args, **kwargs):
                calls.append(args)
                if args[:2] == ["git", "clone"]:
                    folder.mkdir()
                    (folder / "manifest.json").write_text("{}")
                return mock.Mock(returncode=0, stdout="", stderr="")
            with mock.patch.object(extension, "find", return_value=None), mock.patch.object(extension, "FOLDER", folder), \
                 mock.patch.object(extension.subprocess, "run", side_effect=run):
                result = extension.install()
            self.assertTrue(result["downloaded"])
            self.assertEqual(calls[0][:2], ["git", "clone"])
            self.assertIn("chrome://extensions", calls[1])


if __name__ == "__main__":
    unittest.main()

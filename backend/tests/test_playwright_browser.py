import sys, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import motion_code
import playwright_browser


class PlaywrightBrowserTest(unittest.TestCase):
    """A render that finds no browser installs it and draws once more (2 December 2026)."""

    def test_missing_browser_is_installed_and_render_retried(self):
        answers = [{"ok": False, "error": "Executable doesn't exist at /x/headless_shell"}, {"ok": True, "file": "a.webm"}]
        with patch.object(motion_code, "_run_once", side_effect=answers), patch.object(playwright_browser, "ensure", return_value=True) as ensure:
            self.assertEqual(motion_code._run([], 10), {"ok": True, "file": "a.webm"})
        ensure.assert_called_once()

    def test_failed_install_says_so_plainly(self):
        with patch.object(motion_code, "_run_once", return_value={"ok": False, "error": "Please run the following command to download new browsers"}), \
                patch.object(playwright_browser, "ensure", return_value=False):
            self.assertEqual(motion_code._run([], 10)["error"], playwright_browser.NOTE)

    def test_other_errors_pass_through(self):
        with patch.object(motion_code, "_run_once", return_value={"ok": False, "error": "SyntaxError"}), \
                patch.object(playwright_browser, "ensure") as ensure:
            self.assertEqual(motion_code._run([], 10)["error"], "SyntaxError")
        ensure.assert_not_called()


if __name__ == '__main__':
    unittest.main()

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import platform_os


class PlatformOsTest(unittest.TestCase):
    def test_a_lock_keeps_a_second_holder_out_until_it_is_released(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "x.lock"
            with open(path, "a+") as first, open(path, "a+") as second:
                platform_os.flock(first, platform_os.LOCK_EX)
                with self.assertRaises(BlockingIOError):
                    platform_os.flock(second, platform_os.LOCK_EX | platform_os.LOCK_NB)
                platform_os.flock(first.fileno(), platform_os.LOCK_UN)
                platform_os.flock(second, platform_os.LOCK_EX | platform_os.LOCK_NB)
                platform_os.flock(second, platform_os.LOCK_UN)

    def test_killpg_ends_the_group_the_child_started(self):
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], **platform_os.NEW_GROUP)
        try:
            platform_os.killpg(child.pid, platform_os.SIGKILL)
            self.assertIsNotNone(child.wait(timeout=10))
        finally:
            if child.poll() is None:
                child.kill()

    def test_lowered_commands_are_prefixed_once_on_a_mac_and_left_alone_on_windows(self):
        with patch.object(platform_os, "WINDOWS", False):
            self.assertEqual(platform_os.lowered(["ffmpeg", "-i", "a"]), ["nice", "-n", "10", "ffmpeg", "-i", "a"])
            self.assertEqual(platform_os.lowered(["nice", "-n", "5", "node"]), ["nice", "-n", "5", "node"])
        with patch.object(platform_os, "WINDOWS", True):
            self.assertEqual(platform_os.lowered(["ffmpeg"], 15), ["ffmpeg"])
            self.assertEqual(platform_os.nice_prefix(), [])

    def test_windows_kill_uses_taskkill_on_the_whole_tree(self):
        calls = []
        def run(command, **_):
            calls.append(command)
            return subprocess.CompletedProcess(command, 0, "", "")
        with patch.object(platform_os, "WINDOWS", True), patch.object(platform_os.subprocess, "run", run):
            platform_os.killpg(42, platform_os.SIGTERM)
            platform_os.killpg(42, platform_os.SIGKILL)
            with self.assertRaises(OSError):
                platform_os.killpg(42, platform_os.SIGSTOP)
        self.assertEqual(calls, [["taskkill", "/PID", "42", "/T"], ["taskkill", "/PID", "42", "/T", "/F"]])

    def test_which_finds_a_program_in_the_usual_folders_off_path(self):
        with tempfile.TemporaryDirectory() as folder:
            tool = Path(folder) / "tool"
            tool.write_text("")
            with patch.object(platform_os, "SEARCH", [folder]), patch.object(platform_os.shutil, "which", return_value=None):
                self.assertEqual(platform_os.which("tool"), str(tool))
                self.assertIsNone(platform_os.which("missing"))

    def test_windows_keeps_data_and_logs_in_local_app_data(self):
        import workspace_paths
        with patch.object(workspace_paths.sys, "platform", "win32"), \
             patch.dict(os.environ, {"LOCALAPPDATA": "/w/Local", "APPDATA": "/w/Roaming"}):
            self.assertEqual(workspace_paths.new_data(), Path("/w/Local/VideoKey Studio/Data"))
            self.assertEqual(workspace_paths.log_folder(), Path("/w/Local/VideoKey Studio/Logs"))


if __name__ == "__main__":
    unittest.main()

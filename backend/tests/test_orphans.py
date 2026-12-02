"""Agent sessions a dead server left running are found by their mark and their parent, and stopped."""
import os
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

from backend.tests import test_backend as support  # noqa: F401  (sys.path)
import process_cleanup


class OrphansTest(unittest.TestCase):
    def test_only_marked_processes_whose_parent_is_gone_are_found(self):
        table = ("  10     1 /bin/claude --model x HOME=/Users/a MULTIBOT_RENDER_ON_EXPORT=1 PATH=/bin\n"
                 "  11    10 /bin/zsh -c ls MULTIBOT_RENDER_ON_EXPORT=1\n"          # a command of a live or orphaned session: found through its parent
                 "  12   900 /bin/claude --model x MULTIBOT_RENDER_ON_EXPORT=1\n"   # a session of the running server
                 "  13     1 /usr/sbin/cron HOME=/var\n")
        done = type("Done", (), {"stdout": table})()
        with patch.object(process_cleanup.subprocess, "run", return_value=done):
            self.assertEqual(process_cleanup.orphans(), [10])

    def test_an_orphaned_session_is_stopped_with_what_it_started(self):
        mark = "VIDEOKEY_TEST_ORPHAN=%d" % os.getpid()
        name, value = mark.split("=")
        # a parent that exits at once leaves its child with launchd, as a killed server leaves its agents
        code = ("import subprocess,sys;"
                "subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'],start_new_session=True)")
        subprocess.run([sys.executable, "-c", code], env={**os.environ, name: value}, check=True)
        found = []
        for _ in range(50):
            found = process_cleanup.orphans(mark)
            if found:
                break
            time.sleep(0.1)
        self.assertEqual(len(found), 1)
        with patch.object(process_cleanup, "AGENT_MARK", mark), patch.object(process_cleanup, "orphans", lambda mark_=mark: found):
            self.assertEqual(process_cleanup.reap_orphans(grace=2), 1)
        with self.assertRaises(ProcessLookupError):
            os.kill(found[0], 0)


if __name__ == "__main__":
    unittest.main()


class ThreadDumpTest(unittest.TestCase):
    def test_the_dump_names_every_thread_and_is_written_by_plain_python(self):
        import inspect
        import tempfile
        import threading
        from pathlib import Path
        import app
        hold = threading.Event()
        worker = threading.Thread(target=hold.wait, name="waiting-worker", daemon=True)
        worker.start()
        try:
            with tempfile.TemporaryDirectory() as folder:
                target = Path(folder) / "threads.log"
                app.dump_threads(target=target)
                text = target.read_text(encoding="utf-8")
        finally:
            hold.set()
        self.assertIn("Thread waiting-worker:", text)
        self.assertIn("MainThread", text)
        # faulthandler's dump from inside the signal crashed the server twice on 2 December 2026
        self.assertNotIn("faulthandler.register", inspect.getsource(app.main))

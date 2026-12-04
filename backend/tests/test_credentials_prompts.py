import subprocess
import threading
import unittest
from unittest import mock

import credentials


class FakeKeychain(credentials.MacKeychain):
    def __init__(self, quiet):
        self.quiet = quiet
        self.asked = []

    def _read_quietly(self, service):
        return self.quiet


class KeychainPromptsTest(unittest.TestCase):
    def setUp(self):
        credentials._CACHE.clear()

    def tearDown(self):
        credentials._CACHE.clear()

    def test_a_trusted_python_reads_without_the_security_tool(self):
        keychain = FakeKeychain((0, "sk-trusted"))
        with mock.patch.object(subprocess, "run") as run:
            self.assertEqual(keychain.read("multibot-video-studio-youtube"), "sk-trusted")
        run.assert_not_called()

    def test_an_untrusted_python_asks_apples_security_tool_once(self):
        keychain = FakeKeychain((-25308, None))
        answer = subprocess.CompletedProcess([], 0, stdout="sk-from-tool\n", stderr="")
        with mock.patch.object(subprocess, "run", return_value=answer) as run:
            self.assertEqual(keychain.read("multibot-video-studio-youtube"), "sk-from-tool")
            self.assertEqual(keychain.read("multibot-video-studio-youtube"), "sk-from-tool")
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.args[0][0], "/usr/bin/security")
        self.assertIn("-w", run.call_args.args[0])

    def test_threads_asking_together_open_one_window(self):
        keychain = FakeKeychain((-25308, None))
        answer = subprocess.CompletedProcess([], 0, stdout="sk\n", stderr="")
        results = []
        with mock.patch.object(subprocess, "run", return_value=answer) as run:
            threads = [threading.Thread(target=lambda: results.append(keychain.read("svc"))) for _ in range(8)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(results, ["sk"] * 8)
        self.assertEqual(run.call_count, 1)

    def test_a_quiet_read_never_opens_a_window(self):
        keychain = FakeKeychain((-25308, None))
        with mock.patch.object(subprocess, "run") as run, self.assertRaises(RuntimeError):
            keychain.read("svc", interactive=False)
        run.assert_not_called()

    def test_a_missing_key_is_not_asked_for(self):
        keychain = FakeKeychain((-25300, None))
        with mock.patch.object(subprocess, "run") as run, self.assertRaises(RuntimeError):
            keychain.read("svc")
        run.assert_not_called()

    def test_a_refused_window_is_an_error_and_is_not_cached(self):
        keychain = FakeKeychain((-25308, None))
        refused = subprocess.CompletedProcess([], 128, stdout="", stderr="denied")
        with mock.patch.object(subprocess, "run", return_value=refused), self.assertRaises(RuntimeError):
            keychain.read("svc")
        self.assertNotIn("svc", credentials._CACHE)

    def test_the_settings_page_masks_a_known_key_without_a_process(self):
        credentials._CACHE[credentials.service_name("youtube")] = "AIzaSyExample1234"
        with mock.patch.object(subprocess, "run") as run:
            self.assertEqual(credentials.masked_provider_key("youtube"), "AIza••••••••1234")
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()

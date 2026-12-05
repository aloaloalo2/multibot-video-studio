"""credentials.KeyFile: the service keys in one file only this user may read, an empty key removes it, and a key an
older version kept in the Keychain moves in on its first read only when macOS gives it without a window."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import credentials  # noqa: E402
import store  # noqa: E402


class OldKeychain:
    def __init__(self, answers):
        self.answers = answers

    def _read_quietly(self, service):
        return self.answers.get(service, (-25300, None))


class KeyFileTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (patch.object(store, "DATA_ROOT", Path(tmp.name)), patch.object(credentials, "_keychain", None),
                  patch.object(credentials.sys, "platform", "darwin")):
            p.start()
            self.addCleanup(p.stop)
        credentials._CACHE.clear()
        self.addCleanup(credentials._CACHE.clear)

    def test_keys_live_in_a_file_only_this_user_reads(self):
        keys = credentials.vault()
        self.assertIsInstance(keys, credentials.KeyFile)
        with patch.object(credentials, "MacKeychain", lambda: OldKeychain({})):
            self.assertFalse(keys.configured("svc"))
            with self.assertRaises(RuntimeError):
                keys.read("svc")
        keys.save("svc", "sk-secret-1234")
        self.assertEqual(keys.path().stat().st_mode & 0o777, 0o600)
        self.assertTrue(keys.configured("svc"))
        credentials._CACHE.clear()
        self.assertEqual(keys.read("svc"), "sk-secret-1234")
        keys.save("svc", "")
        self.assertNotIn("svc", keys._load())

    def test_an_old_keychain_key_moves_in_only_without_a_window(self):
        keys = credentials.KeyFile()
        old = OldKeychain({"given": (0, "sk-from-keychain"), "asks": (-25308, None)})
        with patch.object(credentials, "MacKeychain", lambda: old), patch.dict("os.environ", {"VIDEOKEY_NO_KEYCHAIN": ""}):
            self.assertEqual(keys.read("given"), "sk-from-keychain")
            with self.assertRaises(RuntimeError):
                keys.read("asks")   # would need a window: not read, nothing asked
        self.assertEqual(keys._load(), {"given": "sk-from-keychain"})


if __name__ == "__main__":
    unittest.main()

"""credentials.WindowsCredentials against a stand-in advapi32: what is written is read back, a missing one reads as
not configured, and vault() picks the store by the system."""
import ctypes
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import credentials  # noqa: E402


class FakeAdvapi:
    """CredWriteW/CredReadW/CredFree over a dict, with the structures the real ones take."""

    def __init__(self, owner):
        self.owner, self.saved, self.freed, self.error = owner, {}, 0, 0

    def CredWriteW(self, item, flags):
        item = item._obj
        self.saved[item.TargetName] = (ctypes.string_at(item.CredentialBlob, item.CredentialBlobSize), item.Type, item.Persist)
        return True

    def CredReadW(self, target, kind, flags, out):
        if target not in self.saved:
            self.error = credentials.WindowsCredentials.NOT_FOUND
            return False
        blob = self.saved[target][0]
        buffer = ctypes.create_string_buffer(blob, len(blob))
        item = self.owner.Credential()
        item.CredentialBlobSize = len(blob)
        item.CredentialBlob = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))
        self._keep = (buffer, item)
        out._obj.contents = item
        return True

    def CredFree(self, pointer):
        self.freed += 1


class WindowsCredentialsTest(unittest.TestCase):
    def setUp(self):
        credentials._CACHE.clear()
        self.addCleanup(credentials._CACHE.clear)

    def store(self):
        with patch.object(credentials.os, "name", "nt"), patch.object(ctypes, "WinDLL", create=True):
            store = credentials.WindowsCredentials()
        store.api = FakeAdvapi(store)
        return store

    def test_a_saved_key_reads_back_and_a_missing_one_is_not_configured(self):
        store = self.store()
        with patch.object(ctypes, "get_last_error", lambda: store.api.error, create=True):
            self.assertIs(store.configured("multibot-video-studio-x"), False)
            store.save("multibot-video-studio-x", "ключ-123")
            self.assertIs(store.configured("multibot-video-studio-x"), True)
            credentials._CACHE.clear()
            self.assertEqual(store.read("multibot-video-studio-x"), "ключ-123")
            with self.assertRaises(RuntimeError):
                store.read("multibot-video-studio-missing")
        blob, kind, persist = store.api.saved["multibot-video-studio-x"]
        self.assertEqual((blob.decode("utf-8"), kind, persist), ("ключ-123", 1, 2))
        self.assertGreaterEqual(store.api.freed, 2)

    def test_vault_is_the_keychain_off_windows(self):
        with patch.object(credentials, "_keychain", None):
            self.assertIsInstance(credentials.vault(), credentials.MacKeychain)
        with self.assertRaises(RuntimeError):
            credentials.WindowsCredentials()


if __name__ == "__main__":
    unittest.main()

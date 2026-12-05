"""The studio's account against a real account server on a free port: sign-in keeps the token in a file only this user
reads and nothing secret in account.json, signing in opens the studio and the subscription opens creating videos, an
offline server keeps the last answer for a week, a refused token signs out, and git gets the token only for the closed
repository."""
import json
import sys
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "server"))
import account  # noqa: E402
import store  # noqa: E402
import videokey_server as vk  # noqa: E402


class AccountTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        (root / "downloads").mkdir()
        vk._local.__dict__.clear()
        vk._fails.clear()
        server = ThreadingHTTPServer(("127.0.0.1", 0), vk.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_address[1]}"
        for p in (patch.object(vk, "DATA", root / "server"), patch.object(vk, "DOWNLOADS", root / "downloads"),
                  patch.object(store, "DATA_ROOT", root / "studio"), patch.object(account, "SERVER", self.url),
                  patch.dict("os.environ", {}, clear=False)):
            p.start()
            self.addCleanup(p.stop)
        (root / "studio").mkdir()
        account.os.environ.pop("MULTIBOT_NO_ACCOUNT", None)
        vk.db().execute("INSERT INTO users(email, password, created) VALUES(?,?,?)",
                        ("me@x.io", vk.hash_password("secret-123"), vk.now().isoformat()))
        vk.db().commit()

    def test_sign_in_subscription_and_sign_out(self):
        self.assertFalse(account.status()["allowed"])
        with self.assertRaises(store.StudioError) as caught:
            account.login("me@x.io", "wrong-pass")
        self.assertEqual(caught.exception.status, 401)
        state = account.login("me@x.io", "secret-123")
        # signed in without a subscription: the studio opens, creating videos asks to top up
        self.assertEqual((state["email"], state["active"], state["allowed"], state["paid"]), ("me@x.io", False, True, False))
        with self.assertRaises(store.StudioError) as caught:
            account.require_paid()
        self.assertEqual(caught.exception.status, 402)
        token_file = store.DATA_ROOT / "account-token"
        token = token_file.read_text()
        self.assertEqual(token_file.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(token, (store.DATA_ROOT / "account.json").read_text())

        vk.grant("me@x.io", 30, False)
        self.assertTrue(account.refresh()["active"])
        self.assertTrue(account.status()["paid"])
        account.require_paid()

        env = account.git_env(self.url + "/git/studio.git")
        self.assertEqual(env["GIT_CONFIG_VALUE_0"], "Authorization: Bearer " + token)
        self.assertEqual(account.git_env("https://github.com/someone/studio.git"), {})

        account.logout()
        self.assertFalse(account.status()["allowed"])
        self.assertFalse(token_file.exists())

    def test_offline_keeps_the_last_answer_for_a_week_and_a_refused_token_signs_out(self):
        vk.grant("me@x.io", None, True)
        account.login("me@x.io", "secret-123")
        with patch.object(account, "SERVER", "http://127.0.0.1:9"):   # nothing listens there
            self.assertTrue(account.refresh()["active"])
            self.assertTrue(account.status()["paid"])
            saved = json.loads((store.DATA_ROOT / "account.json").read_text())
            saved["checked"] = time.time() - account.OFFLINE_GRACE - 60
            (store.DATA_ROOT / "account.json").write_text(json.dumps(saved))
            self.assertFalse(account.status()["allowed"])
            self.assertFalse(account.status()["paid"])
        (store.DATA_ROOT / "account-token").write_text("revoked-token")
        self.assertIsNone(account.refresh().get("email"))
        self.assertFalse((store.DATA_ROOT / "account-token").exists())

    def test_the_requirement_can_be_lifted_for_the_authors_own_studio(self):
        (store.DATA_ROOT / "account.json").write_text('{"required": false}')
        self.assertTrue(account.status()["allowed"])
        account.login("me@x.io", "secret-123")
        self.assertFalse(account.required())   # signing in keeps the author's choice


if __name__ == "__main__":
    unittest.main()

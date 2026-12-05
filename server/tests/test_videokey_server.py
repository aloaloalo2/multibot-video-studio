"""The account server end to end on a free port: sign-up, sign-in for the site and the studio, the subscription the
studio and Git see, downloads and the throttle."""
import base64
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import videokey_server as vk  # noqa: E402


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        (root / "downloads").mkdir()
        for p in (patch.object(vk, "DATA", root / "data"), patch.object(vk, "DOWNLOADS", root / "downloads")):
            p.start()
            self.addCleanup(p.stop)
        vk._local.__dict__.clear()
        vk._fails.clear()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), vk.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.opener = urllib.request.build_opener(NoRedirect)

    def call(self, path, body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base + path, data=data, headers={
            **({"Content-Type": "application/json"} if data else {}), **(headers or {})})
        try:
            with self.opener.open(request) as response:
                return response.status, dict(response.headers), response.read()
        except urllib.error.HTTPError as error:
            return error.code, dict(error.headers), error.read()

    def test_register_sign_in_and_subscription(self):
        status, headers, _ = self.call("/api/register", {"email": "A@x.io", "password": "secret-123"})
        self.assertEqual(status, 200)
        cookie = headers["Set-Cookie"].split(";")[0]
        self.assertIn("HttpOnly", headers["Set-Cookie"])
        status, _, body = self.call("/api/me", headers={"Cookie": cookie})
        self.assertEqual((status, json.loads(body)["active"]), (200, False))
        self.assertEqual(self.call("/api/register", {"email": "a@x.io", "password": "secret-123"})[0], 409)

        self.assertEqual(self.call("/api/login", {"email": "a@x.io", "password": "wrong-one"})[0], 401)
        status, _, body = self.call("/api/login", {"email": "a@x.io", "password": "secret-123", "kind": "studio"})
        token = json.loads(body)["token"]
        bearer = {"Authorization": "Bearer " + token}
        git = {"Authorization": "Basic " + base64.b64encode(f"x:{token}".encode()).decode()}
        self.assertEqual(self.call("/auth/git", headers=git)[0], 403)   # signed in, nothing paid

        vk.grant("a@x.io", 30, False)
        status, _, body = self.call("/api/license", headers=bearer)
        self.assertTrue(json.loads(body)["active"])
        self.assertEqual(self.call("/auth/git", headers=git)[0], 204)
        self.assertEqual(self.call("/auth/git")[0], 401)
        self.assertEqual(self.call("/auth/git", headers={"Authorization": "Bearer nope"})[0], 401)

        self.call("/api/logout", {}, headers=bearer)
        self.assertEqual(self.call("/api/license", headers=bearer)[0], 401)
        vk.revoke("a@x.io")
        self.assertEqual(self.call("/api/me", headers={"Cookie": cookie})[0], 200)

    def test_downloads_need_an_active_subscription(self):
        _, headers, _ = self.call("/api/register", {"email": "b@x.io", "password": "secret-123"})
        cookie = {"Cookie": headers["Set-Cookie"].split(";")[0]}
        (vk.DOWNLOADS / "VideoKey Studio-1.0.0-arm64.dmg").write_bytes(b"dmg")
        self.assertEqual(self.call("/download/mac")[1].get("Location"), "/login?next=/account")
        self.assertEqual(self.call("/download/mac", headers=cookie)[1].get("Location"), "/account")
        vk.grant("b@x.io", None, True)
        status, headers, _ = self.call("/download/mac", headers=cookie)
        self.assertEqual((status, headers["X-Accel-Redirect"]), (200, "/_videokey_downloads/VideoKey Studio-1.0.0-arm64.dmg"))
        self.assertEqual(self.call("/download/windows", headers=cookie)[0], 404)

    def test_wrong_passwords_are_throttled_and_forms_from_other_sites_refused(self):
        self.call("/api/register", {"email": "c@x.io", "password": "secret-123"})
        for _ in range(vk.FAILS_ALLOWED):
            self.call("/api/login", {"email": "c@x.io", "password": "bad-bad-bad"})
        self.assertEqual(self.call("/api/login", {"email": "c@x.io", "password": "secret-123"})[0], 429)
        request = urllib.request.Request(self.base + "/api/login", data=b"email=c@x.io",
                                         headers={"Content-Type": "application/x-www-form-urlencoded"})
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(request)
        self.assertEqual(caught.exception.code, 400)

    def test_passwords_are_hashed_and_sessions_kept_by_hash(self):
        self.call("/api/register", {"email": "d@x.io", "password": "secret-123"})
        row = vk.db().execute("SELECT password FROM users").fetchone()
        self.assertTrue(row["password"].startswith("scrypt$"))
        self.assertNotIn("secret-123", row["password"])
        _, _, body = self.call("/api/login", {"email": "d@x.io", "password": "secret-123", "kind": "studio"})
        token = json.loads(body)["token"]
        self.assertIsNone(vk.db().execute("SELECT 1 FROM sessions WHERE token = ?", (token,)).fetchone())

    def test_site_pages_are_served_and_paths_cannot_leave_the_site(self):
        for page in ("/", "/login", "/register", "/account"):
            self.assertEqual(self.call(page)[0], 200, page)
        self.assertEqual(self.call("/static/../videokey_server.py")[0], 404)


if __name__ == "__main__":
    unittest.main()

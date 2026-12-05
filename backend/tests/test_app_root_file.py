import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import app


@unittest.skipUnless(sys.platform == "darwin", "the Mac app's file")
class AppRootFileTest(unittest.TestCase):
    def test_the_server_tells_the_mac_app_where_the_studio_lies(self):
        with tempfile.TemporaryDirectory() as home, mock.patch.object(Path, "home", return_value=Path(home)):
            app.remember_root_for_app()
            saved = json.loads((Path(home) / "Library/Application Support/VideoKey Studio/desktop.json").read_text())
        self.assertEqual(saved, {"root": str(app.APP_ROOT)})


if __name__ == "__main__":
    unittest.main()

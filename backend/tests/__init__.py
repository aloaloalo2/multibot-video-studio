"""Backend tests. Some modules import their fixtures as `test_backend` and the studio's modules by name: the test folder
and the backend folder go on the path, so `python3 -m unittest backend.tests.test_x` (CLAUDE.md) loads every module
instead of failing on 12 of them (25 November 2026)."""
import os
import sys
from pathlib import Path

# a test that fails a run on purpose expects it to stay failed: the automatic continuations are off here and
# backend/tests/test_no_stops.py turns them on for its own checks
os.environ.setdefault('VIDEOKEY_NO_AUTO_RETRY', '1')

for folder in (Path(__file__).resolve().parent, Path(__file__).resolve().parents[1]):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))
# the VideoKey account's sign-in and subscription stay out of the other tests (the studio of a test makes videos as
# the author's own does); backend/tests/test_account.py takes this off for its own checks
os.environ.setdefault('MULTIBOT_NO_ACCOUNT', '1')
os.environ.setdefault('VIDEOKEY_NO_KEYCHAIN', '1')   # service keys come from the test's own data folder only

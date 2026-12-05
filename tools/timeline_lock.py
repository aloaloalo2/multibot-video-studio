"""One timeline change of a project at a time, across every agent on this Mac.

Two frame sessions of one episode may run side by side (user, 14 November 2026). Each change reads the project's
revision and sends it back; without a lock the second session's change would meet «версія змінилась» (409). Holding
this lock from reading the project to sending the change keeps the revision fresh. Other projects are not held up.
"""
from __future__ import annotations

import contextlib
import sys as _sys
from pathlib import Path as _Path
_sys.path.append(str(_Path(__file__).resolve().parents[1] / "backend"))  # backend/platform_os.py
import platform_os  # file locks on macOS and Windows
import re
import time
import sys
from pathlib import Path

def _studio_data() -> Path:
    """The studio's data folder (backend/workspace_paths.py: ~/Library/Application Support/VideoKey Studio/Data)."""
    module = sys.modules.get("_workspace_paths")
    if module is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("_workspace_paths", Path(__file__).resolve().parents[1] / "backend" / "workspace_paths.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        sys.modules["_workspace_paths"] = module
    return module.data_root()


LOCKS = _studio_data() / "locks"


@contextlib.contextmanager
def timeline_lock(project_id: str, timeout: float = 600):
    LOCKS.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^0-9A-Za-z_-]", "_", str(project_id))[:64] or "project"
    with (LOCKS / f"timeline-{name}.lock").open("w") as handle:
        deadline = time.monotonic() + timeout
        while True:
            try:
                platform_os.flock(handle, platform_os.LOCK_EX | platform_os.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > deadline:
                    raise TimeoutError("Таймлайн цього проєкту довго зайнятий іншою командою") from None
                time.sleep(.2)
        try:
            yield
        finally:
            platform_os.flock(handle, platform_os.LOCK_UN)

"""Routes of the native preview of the Mac app (backend/native_preview.py): the engine's address and the windows."""
from __future__ import annotations

import native_preview
import routes
import store


@routes.get(r"/api/native-preview/engine")
def engine(h, m, query):
    """The engine's local port and token, for the studio's own page (the server answers only its own origin)."""
    return h.json_response(native_preview.engine())


@routes.post(r"/api/projects/([0-9a-f]{24})/native-preview")
def window(h, m, body):
    """{"time"}: the window holding that moment, ready ({"status": "ready", "project", "start", "end"}) or being prepared."""
    try:
        moment = float((body or {}).get("time", 0))
    except (TypeError, ValueError):
        raise store.StudioError("Потрібен час: time")
    return h.json_response(native_preview.request(store.load_project(m.group(1)), moment))

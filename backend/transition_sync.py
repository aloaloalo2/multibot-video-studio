"""Transition sounds follow the transitions by themselves, a moment after an edit. Moved out of app.py (4 December 2026)."""
from __future__ import annotations

import sys
import threading

import montage_ops
import export_queue


JOIN_ACTIONS = {"set_join_transition", "undo", "redo", "delete_group", "move_group"}


SOUND_OPS = {"transition_sounds", "typing_sounds", "drawing_sounds", "appear_sounds", "soundtrack"}


SOUND_SYNC: dict = {}   # project → a timer of the pending sync


SOUND_SYNC_LOCK = threading.Lock()


def changes_joins(body: dict) -> bool:
    """Whether an action (or a batch) adds, changes or removes a transition, or moves the frames it stands between."""
    if body.get("type") in JOIN_ACTIONS:
        return True
    if body.get("type") == "batch":
        return any(isinstance(a, dict) and a.get("type") in JOIN_ACTIONS for a in (body.get("payload") or {}).get("actions") or [])
    return False


def sync_transition_sounds(pid: str, delay: float = 2.0) -> None:
    """The transitions' sounds follow the transitions by themselves: a moment after a transition is added, changed or
    removed, every transition of the film has its sound and a cut none (user, 25 November 2026: «озвучку переходів
    ставити там, де дійсно переход… щоб автоматично ставилось»). Several edits in a row make one pass."""
    def run():
        with SOUND_SYNC_LOCK:
            SOUND_SYNC.pop(pid, None)
        try:
            if export_queue.active_export(pid):
                return
            montage_ops.run(pid, [{"op": "transition_sounds"}, {"op": "typing_sounds"}, {"op": "drawing_sounds"}])
        except Exception as error:   # a sound pass never breaks the edit it follows
            try:
                print(f"Transition sounds {pid}: {error}", file=sys.stderr, flush=True)
            except OSError:
                pass
    with SOUND_SYNC_LOCK:
        previous = SOUND_SYNC.pop(pid, None)
        if previous:
            previous.cancel()
        timer = threading.Timer(delay, run)
        timer.daemon = True
        SOUND_SYNC[pid] = timer
        timer.start()

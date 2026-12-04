"""Drawing ahead stays out of the way: low priority for its renders, and no work while an export is being made."""
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app  # noqa: E402
import server_control  # noqa: E402
import capcut_previews  # noqa: E402
import export_queue  # noqa: E402
import joins  # noqa: E402
import motion_code  # noqa: E402


class Renderer:
    returncode = 0
    pid = 4242

    def __init__(self, command, **options):
        self.args = command
        started.append(command)

    def communicate(self, timeout=None):
        return '{"ok": true}', ''


started: list = []


class CalmRenderTest(unittest.TestCase):
    def setUp(self):
        started.clear()

    def test_a_render_started_in_the_background_runs_at_a_low_priority_and_the_others_do_not(self):
        with patch.object(motion_code.subprocess, "Popen", Renderer), patch.object(motion_code, "_modules", return_value=Path("modules")), \
             patch.object(motion_code, "_tree_cpu", return_value=0.0):
            motion_code._run_once(["--spec", "a"], 5, "p")
            with motion_code.background():
                motion_code._run_once(["--spec", "b"], 5, "p")
            motion_code._run_once(["--spec", "c"], 5, "p")
        # every render yields to the author's programs; a warm-up in the background yields more (machine.YIELD < 15)
        yielding = ["nice", "-n", str(motion_code.machine.YIELD), "node"]
        self.assertEqual([command[:4] for command in started], [yielding, ["nice", "-n", "15", "node"], yielding])


class WarmUpWaitsTest(unittest.TestCase):
    def test_the_warm_up_draws_nothing_while_an_export_is_made_and_then_draws_calmly(self):
        kind = sorted(joins.CAPCUT)[0]
        project = {"id": "warm-calm", "revision": 7, "join_transitions": [{"id": "j1", "seam": 4.0, "type": kind, "duration": .5}]}
        working = [True, True, True]
        drawn = []

        def exporting():
            return bool(working and working.pop())

        def preview(given, join_id):
            drawn.append((join_id, bool(working), getattr(motion_code._CALM, "on", False)))
            return {}

        capcut_previews.CAPCUT_WARMED.pop("warm-calm", None)
        with patch.object(app.store, "load_project", return_value=project), patch.object(export_queue, "active_export", return_value=None), \
                patch.object(export_queue, "exports_working", side_effect=exporting), patch.object(capcut_previews, "capcut_transition_preview", side_effect=preview), \
                patch.object(app.time, "sleep", lambda seconds: None), patch.object(server_control, "UPDATE_RESTARTING", False):
            capcut_previews.warm_capcut("warm-calm", project)
            deadline = time.monotonic() + 5
            while "warm-calm" in capcut_previews.CAPCUT_WARMING and time.monotonic() < deadline:
                time.sleep(.01)
        self.assertEqual(drawn, [("j1", False, True)])   # after the export's last moment, with the calm mark on
        self.assertEqual(capcut_previews.CAPCUT_WARMED.get("warm-calm"), 7)
        capcut_previews.CAPCUT_WARMED.pop("warm-calm", None)

    def test_the_warm_up_stops_once_the_editor_no_longer_asks_and_the_next_question_starts_it_again(self):
        kind = sorted(joins.CAPCUT)[0]
        seams = [{"id": f"j{n}", "seam": float(n), "type": kind, "duration": .5} for n in range(1, 5)]
        project = {"id": "warm-left", "revision": 3, "join_transitions": seams}
        drawn = []

        def preview(given, join_id):
            drawn.append(join_id)
            capcut_previews.CAPCUT_ASKED["warm-left"] = time.monotonic() - capcut_previews.CAPCUT_LEFT - 1   # the author leaves the episode
            return {}

        def finished():
            deadline = time.monotonic() + 5
            while "warm-left" in capcut_previews.CAPCUT_WARMING and time.monotonic() < deadline:
                time.sleep(.01)

        capcut_previews.CAPCUT_WARMED.pop("warm-left", None)
        with patch.object(app.store, "load_project", return_value=project), patch.object(export_queue, "active_export", return_value=None), \
                patch.object(export_queue, "exports_working", return_value=False), patch.object(capcut_previews, "capcut_transition_preview", side_effect=preview), \
                patch.object(server_control, "UPDATE_RESTARTING", False):
            capcut_previews.warm_capcut("warm-left", project)
            finished()
            first = len(drawn)
            self.assertLess(first, len(seams))   # the seams already taken are finished, the rest wait
            self.assertNotIn("warm-left", capcut_previews.CAPCUT_WARMED)
            capcut_previews.warm_capcut("warm-left", project)   # the editor asks again: the pass starts again
            finished()
        self.assertGreater(len(drawn), first)
        capcut_previews.CAPCUT_WARMED.pop("warm-left", None)
        capcut_previews.CAPCUT_ASKED.pop("warm-left", None)

    def test_only_an_export_being_made_counts_a_waiting_one_does_not(self):
        with export_queue.JOBS_LOCK:
            saved = dict(export_queue.ACTIVE_EXPORTS)
            export_queue.ACTIVE_EXPORTS.clear()
            export_queue.ACTIVE_EXPORTS["a"] = {"job": {"status": "queued"}, "cancel": False}
        try:
            self.assertFalse(export_queue.exports_working())
            export_queue.ACTIVE_EXPORTS["b"] = {"job": {"status": "running"}, "cancel": False}
            self.assertTrue(export_queue.exports_working())
            export_queue.ACTIVE_EXPORTS["b"] = {"job": {"status": "queued"}, "cancel": False, "preparing": True}
            self.assertTrue(export_queue.exports_working())
        finally:
            with export_queue.JOBS_LOCK:
                export_queue.ACTIVE_EXPORTS.clear()
                export_queue.ACTIVE_EXPORTS.update(saved)


if __name__ == "__main__":
    unittest.main()

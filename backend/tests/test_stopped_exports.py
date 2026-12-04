import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app
import studio_state  # noqa: E402
import export_queue  # noqa: E402
import store


class StoppedExportsTest(unittest.TestCase):
    """The sidebar's second pill: every export that stopped half way, and one play that starts them all again (user,
    2 December 2026: «там, де експорт зупинився, таку саму кнопку універсальну зроби»)."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        ids = {name: name * 24 for name in "abcd"}
        self.ids = ids
        jobs = {ids[name]: {"id": "j" + name, "progress": 40, "error": None} for name in "abcd"}
        projects = {ids["a"]: {"id": ids["a"], "name": "Перший", "channel_id": "c1"},
                    ids["b"]: {"id": ids["b"], "name": "Уже йде", "channel_id": "c1"},
                    ids["c"]: {"id": ids["c"], "name": "Видалений", "channel_id": "c1", "deleted_at": 1},
                    ids["d"]: {"id": ids["d"], "name": "Другий", "channel_id": "c2"}}
        for item in (patch.object(export_queue, "stopped_exports", return_value=jobs),
                     patch.object(export_queue, "active_export", side_effect=lambda pid: {"id": "live"} if pid == ids["b"] else None),
                     patch.object(store, "project_dir", side_effect=lambda pid: self.root / pid),
                     patch.object(store, "listed_project", side_effect=lambda path: projects[path.parent.name]),
                     patch.object(store, "load_project", side_effect=lambda pid: projects[pid]),
                     patch.object(app.published, "path", side_effect=lambda pid: self.root / pid / "published.json"),
                     patch.object(export_queue, "channel_bitrate", return_value=8_000_000)):
            item.start()
            self.addCleanup(item.stop)

    def test_only_exports_the_card_offers_to_continue_are_counted(self):
        found = studio_state.stopped_export_projects()
        self.assertEqual([item["name"] for item in found], ["Перший", "Другий"])   # not the running one, not the deleted
        self.assertEqual(found[0]["progress"], 40)
        (self.root / self.ids["d"]).mkdir(parents=True)
        store.atomic_json(self.root / self.ids["d"] / "published.json", {"at": 5})
        self.assertEqual([item["name"] for item in studio_state.stopped_export_projects()], ["Перший"])   # published: its card is quiet too

    def test_one_play_starts_them_all_and_names_the_one_that_cannot(self):
        def start(project, confirmed, bitrate):
            if project["name"] == "Другий":
                raise store.StudioError("Немає озвучки на таймлайні", 409)
            return {"id": "new"}
        with patch.object(export_queue, "start_export", side_effect=start) as started:
            result = studio_state.resume_stopped_exports()
        self.assertEqual(result["started"], [self.ids["a"]])
        self.assertEqual(result["errors"], ["Другий: Немає озвучки на таймлайні"])
        self.assertEqual([call.args[1:] for call in started.call_args_list], [(True, 8_000_000)] * 2)   # confirmed, channel quality


if __name__ == "__main__":
    unittest.main()

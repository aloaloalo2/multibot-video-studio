import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import auto_pipeline
import published
import store


class AutoDueTest(unittest.TestCase):
    """The step the channel's automation takes shows as coming, not as a button (user, 21 November 2026: «висить кнопка
    опублікувати… а потім… запускається… вводить в оману»), and a finished run wakes the automation at once."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        patch.object(store, 'project_dir', return_value=self.root).start()
        patch.object(published, 'publishing', return_value=None).start()
        self.addCleanup(patch.stopall)

    def project(self, finished=200.0):
        return {'id': 'p', 'production_request': {'id': 'r1', 'status': 'done', 'finished_at': finished}}

    def test_export_is_due_after_frames_and_publish_after_export(self):
        since = {'auto_export': 100.0, 'auto_publish': 100.0}
        self.assertEqual(auto_pipeline.due(self.project(), {}, 0, since), 'export')
        self.assertEqual(auto_pipeline.due(self.project(), {}, 300.0, since), 'publish')
        store.atomic_json(self.root / 'auto-publish.json', {'export_at': 300.0})
        self.assertIsNone(auto_pipeline.due(self.project(), {}, 300.0, since))

    def test_nothing_is_due_for_runs_before_the_box_went_on(self):
        self.assertIsNone(auto_pipeline.due(self.project(finished=50.0), {}, 0, {'auto_export': 100.0, 'auto_publish': None}))
        self.assertIsNone(auto_pipeline.due(self.project(), {}, 0, {'auto_export': None, 'auto_publish': None}))

    def test_a_stream_exported_for_stream_studio_alone_is_never_published_on_youtube(self):
        # 4 December 2026: the fireplace stream went into the YouTube queue with only its Stream Studio export
        import export_queue
        import stream_publish
        since = {'auto_export': None, 'auto_publish': 100.0}
        with patch.object(store, 'get_channel_folder', return_value=self.root), \
             patch.object(store, 'read_channel_settings', return_value={'stream_24_7': True}), \
             patch.object(export_queue, 'recent_exports', return_value=[]):
            with patch.object(stream_publish, 'outputs', return_value={'stream': '/s.mp4'}):
                self.assertIsNone(auto_pipeline.due(self.project(), {}, 300.0, since))
                with self.assertRaises(store.StudioError):
                    with patch.object(store, 'load_project', return_value={'id': 'p', 'channel_id': 'c'}):
                        published.enqueue('p')
            with patch.object(stream_publish, 'outputs', return_value={'stream': '/s.mp4', 'youtube': '/y.mp4'}):
                self.assertEqual(auto_pipeline.due(self.project(), {}, 300.0, since), 'publish')

    def test_kick_wakes_the_loop(self):
        auto_pipeline.WAKE.clear()
        auto_pipeline.kick()
        self.assertTrue(auto_pipeline.WAKE.is_set())


class TickTest(unittest.TestCase):
    """A round reads the episodes through the list's cache and loads a whole project only to export it."""

    def test_only_the_episode_to_export_is_loaded(self):
        import json
        root = Path(tempfile.mkdtemp())
        for pid, finished in (("a", 200.0), ("b", 50.0)):
            (root / "projects" / pid).mkdir(parents=True)
            (root / "projects" / pid / "project.json").write_text(json.dumps(
                {"id": pid, "channel_id": "c", "name": pid, "production_request": {"id": "r" + pid, "status": "done", "finished_at": finished}}))
        started, loaded = [], []
        with patch.object(store, "DATA_ROOT", root), patch.object(store, "PROJECTS_ROOT", root / "projects"), \
             patch.object(store, "project_dir", side_effect=lambda pid: root / "projects" / pid), \
             patch.object(store, "list_channels", return_value=[{"id": "c"}]), \
             patch.object(store, "get_channel_folder", return_value=root), \
             patch.object(store, "read_channel_settings", return_value={"auto_export": True}), \
             patch.object(store, "upgrade_legacy_project", side_effect=lambda data: data), \
             patch.object(store, "load_project", side_effect=lambda pid: loaded.append(pid) or {"id": pid, "production_request": {"id": "r" + pid}}), \
             patch.object(store, "plan_readiness", return_value={"export_ready": True}), \
             patch.object(auto_pipeline, "_busy", return_value=False), \
             patch.object(auto_pipeline.time, "time", return_value=100.0):
            store.atomic_json(root / auto_pipeline.STATE, {"c": {"auto_export": 100.0}})
            done = auto_pipeline.tick(lambda project, confirmed, bitrate: started.append(project["id"]), lambda pid: None)
        self.assertEqual(done, ["export a"])
        self.assertEqual(loaded, ["a"])
        self.assertEqual(started, ["a"])


class PendingSpinnerTest(unittest.TestCase):
    """28 November 2026: the card read «Експорт починається» while the episode waited for its music, and its channel had
    no spinner. An episode due for the channel's auto export counts as exporting until its export job starts."""

    def test_waiting_episode_spins_its_channel_until_the_export_starts(self):
        import json
        import agent_view
        root = Path(tempfile.mkdtemp())
        (root / "projects" / "a").mkdir(parents=True)
        (root / "projects" / "a" / "project.json").write_text(json.dumps(
            {"id": "a", "channel_id": "c", "name": "a", "production_request": {"id": "ra", "status": "done", "finished_at": 200.0}}))
        busy = [True]
        auto_pipeline.PENDING.clear()
        self.addCleanup(auto_pipeline.PENDING.clear)
        with patch.object(store, "DATA_ROOT", root), patch.object(store, "PROJECTS_ROOT", root / "projects"), \
             patch.object(store, "project_dir", side_effect=lambda pid: root / "projects" / pid), \
             patch.object(store, "list_channels", return_value=[{"id": "c"}]), \
             patch.object(store, "get_channel_folder", return_value=root), \
             patch.object(store, "read_channel_settings", return_value={"auto_export": True}), \
             patch.object(store, "upgrade_legacy_project", side_effect=lambda data: data), \
             patch.object(store, "load_project", side_effect=lambda pid: {"id": pid, "production_request": {"id": "r" + pid}}), \
             patch.object(store, "plan_readiness", return_value={"export_ready": True}), \
             patch.object(auto_pipeline, "_busy", side_effect=lambda pid, active: busy[0]), \
             patch.object(published, "active_channels", return_value=set()), \
             patch.object(auto_pipeline.time, "time", return_value=100.0):
            store.atomic_json(root / auto_pipeline.STATE, {"c": {"auto_export": 100.0}})
            auto_pipeline.tick(lambda *a: None, lambda pid: None)
            self.assertEqual(auto_pipeline.PENDING, {"a": "c"})
            status = agent_view.studio_status([], lambda pid: {}, candidates=[])
            self.assertEqual((status["exporting_channels"], status["active_channels"]), (["c"], ["c"]))
            busy[0] = False
            auto_pipeline.tick(lambda *a: None, lambda pid: None)
            self.assertEqual(auto_pipeline.PENDING, {})


if __name__ == '__main__':
    unittest.main()

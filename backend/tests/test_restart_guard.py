import os,sys,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import app,store,languages
import server_control  # noqa: E402
import studio_state  # noqa: E402
import episode_ideas
import trending_videos  # noqa: E402
import title_translation  # noqa: E402
import channel_translation_voices  # noqa: E402
import thumbnail_gen  # noqa: E402

class RestartGuardTest(unittest.TestCase):
    def tearDown(self):
        server_control.UPDATE_RESTARTING=False
        languages.ACTIVE.clear()

    def test_restart_is_refused_while_a_thumbnail_or_an_inflight_mutation_runs(self):
        with patch.object(server_control,'IN_FLIGHT',2):
            with self.assertRaises(store.StudioError):server_control.prepare_local_restart()
        with patch.object(server_control,'IN_FLIGHT',1),patch.object(app.agent_view,'studio_status',return_value={'busy':['мови: channel / project']}):
            with self.assertRaises(store.StudioError):server_control.prepare_local_restart()
        self.assertFalse(server_control.UPDATE_RESTARTING)

    def test_settings_button_runs_standard_restart_script_once_and_reports_failure(self):
        with patch.object(server_control,'LOCAL_RESTART_PROCESS',None),patch.object(server_control,'LOCAL_RESTART_ERROR',None), \
             patch.object(server_control,'check_local_restart') as check,patch.object(app.subprocess,'Popen') as launch:
            process=launch.return_value
            process.poll.return_value=None
            self.assertEqual(server_control.begin_local_restart()['boot'],server_control.UPDATE_BOOT)
            self.assertTrue(server_control.local_restart_status()['restarting'])
            server_control.begin_local_restart()
            check.assert_called_once()
            launch.assert_called_once()
            self.assertEqual(Path(launch.call_args.args[0][-1]).name,'studio_restart.py')
            self.assertTrue(launch.call_args.kwargs['start_new_session'])
            process.poll.return_value=1
            process.returncode=1
            process.communicate.return_value=(None,'Зараз працює режисер.')
            self.assertEqual(server_control.local_restart_status(),{'boot':server_control.UPDATE_BOOT,'restarting':False,'error':'Зараз працює режисер.'})

    def test_preparation_closes_the_gate_before_another_request_can_start(self):
        with patch.object(server_control,'IN_FLIGHT',1),patch.object(app.agent_view,'studio_status',return_value={'busy':[]}),patch.object(app.threading,'Timer'):
            self.assertTrue(server_control.prepare_local_restart()['prepared'])
            self.assertTrue(server_control.UPDATE_RESTARTING)
            with self.assertRaises(store.StudioError):server_control.prepare_local_restart()

    def test_active_language_worker_blocks_restart_even_if_disk_status_is_stale(self):
        pid='a'*24;languages.ACTIVE.add(languages.job_key(pid,'pl','thumbnail'))
        with patch.object(store,'load_project',return_value={}),patch.object(app.analysis_jobs,'latest',return_value={}), \
             patch.object(app.director,'state',return_value={}),patch.object(thumbnail_gen,'state',return_value={}), \
             patch.object(app.agent_runtime,'snapshot',return_value={}),patch.object(languages,'load_state',return_value={'jobs':{'pl|thumbnail':{'status':'failed'}}}):
            self.assertEqual(studio_state.project_jobs(pid)['мови'],'running')


    def test_update_waits_for_frame_worker_even_when_project_is_missing_from_status(self):
        pid='b'*24
        # its own empty set of recognitions: one an earlier test of the run left behind must not answer for it
        with patch.object(app.production,'ACTIVE',{pid}),patch.object(server_control,'IN_FLIGHT',1),patch.object(app.analysis_jobs,'ACTIVE_JOBS',set()), \
             patch.object(app.agent_view,'studio_status',side_effect=lambda *args:{'busy':[],'activities':[],'active_channels':[]}), \
             patch.object(episode_ideas,'active_work',return_value=[]), \
             patch.object(trending_videos,'busy',return_value=False), \
             patch.object(title_translation,'busy',return_value=False), \
             patch.object(channel_translation_voices,'busy',return_value=False), \
             patch.object(server_control.UPDATE_MANAGER,'apply') as apply,patch.object(app.threading,'Timer') as timer:
            with self.assertRaises(store.StudioError):server_control.begin_update()
            apply.assert_not_called();timer.assert_not_called()
            self.assertFalse(server_control.UPDATE_RESTARTING)
            with self.assertRaises(store.StudioError):server_control.prepare_local_restart()
            app.production.ACTIVE.clear()
            self.assertTrue(server_control.begin_update())
            apply.assert_called_once()
            timer.return_value.start.assert_called_once()

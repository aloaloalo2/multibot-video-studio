import time
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.tests import test_backend as support
import razgon_export  # noqa: E402

app, store = support.app, support.store
export_queue = support.export_queue


class ExportControlTest(unittest.TestCase):
    setUpClass = classmethod(support.BackendTest.setUpClass.__func__)
    tearDownClass = classmethod(support.BackendTest.tearDownClass.__func__)
    request = support.BackendTest.request

    def test_ready_stream_copy_can_be_uploaded_during_an_export(self):
        project = store.create_project(store.channel_id(self.channel), 'Ready short copy')
        pid = project['id']
        source = str(Path(project['episode_path']) / 'short.mp4')
        base = f'/api/projects/{pid}'
        with patch.object(export_queue, 'active_export', return_value={'status': 'running'}), \
             patch.object(export_queue, 'recent_exports', return_value=[{'status': 'running', 'export_target': 'both', 'stream_output_path': source}]), \
             patch.object(app.stream_publish.Path, 'is_file', return_value=True), \
             patch.object(app.stream_publish, 'start', return_value={'status': 'running'}) as start, \
             patch.object(app.stream_publish, 'pause', return_value={'status': 'pausing'}) as pause:
            self.assertEqual(self.request(base + '/stream-publish', 'POST', {})[0], 202)
            self.assertEqual(start.call_args.args[1], source)
            self.assertEqual(self.request(base + '/stream-publish/pause', 'POST', {})[0], 200)
            pause.assert_called_once_with(pid)

    def test_exports_wait_fifo_cancel_without_starting_and_continue_after_failure(self):
        self.assertTrue(self.request('/api/health')[1]['export_queue'])
        projects=[store.create_project(store.channel_id(self.channel),'Queue '+str(n)) for n in range(4)]
        script=Path(self.tmp.name)/'queue_engine.py'
        script.write_text('import sys,time,json\nfrom pathlib import Path\n'
                          'out=Path(sys.argv[sys.argv.index("--output")+1])\n'
                          'manifest=json.loads(Path(sys.argv[sys.argv.index("--project")+1]).read_text())\n'
                          'out.with_suffix(".started").touch()\n'
                          'while not out.with_suffix(".release").exists():time.sleep(.02)\n'
                          'if manifest.get("test_fail"):sys.exit(2)\n'
                          'out.write_bytes(b"test video")\n')
        ready={'stage':'audio_synced','plan_ready':True,'export_ready':True,'reason':''}
        def wait(predicate):
            deadline=time.monotonic()+6
            while time.monotonic()<deadline:
                if predicate():return
                time.sleep(.02)
            self.fail('Export queue did not progress')
        def marker(project,job,kind):return store.cache_dir(project)/'renders'/(job['id']+'.'+kind)
        jobs=[]
        with patch.object(export_queue,'ENGINE_SCRIPT',script),patch.object(store,'plan_readiness',return_value=ready), \
             patch.object(export_queue,'normalize_for_engine',side_effect=lambda project:{'timeline_layers':[],'test_fail':project['id']==projects[2]['id']}), \
             patch.object(export_queue,'_check_render'),patch.object(app.language_mix,'refresh_later'):
            try:
                jobs.append(export_queue.start_export(projects[0],True))
                wait(lambda:marker(projects[0],jobs[0],'started').exists())
                for project in projects[1:]:jobs.append(export_queue.start_export(project,True))
                self.assertEqual([export_queue.load_job(job['id'])['queue_position'] for job in jobs[1:]],[1,2,3])
                self.assertTrue(all(export_queue.load_job(job['id'])['status']=='queued' for job in jobs[1:]))
                self.assertEqual(export_queue.start_export(projects[1],True)['id'],jobs[1]['id'])
                self.assertTrue(all(not marker(project,job,'started').exists() for project,job in zip(projects[1:],jobs[1:])))
                guard=app.agent_runtime.acquire_project_guard(projects[1]['id'],'test')
                try:self.assertIsNone(guard)
                finally:
                    if guard:guard.close()
                export_queue.cancel_export(jobs[1]['id'])
                wait(lambda:export_queue.load_job(jobs[1]['id'])['status']=='cancelled')
                self.assertEqual(export_queue.load_job(jobs[2]['id'])['queue_position'],1)
                self.assertFalse(marker(projects[1],jobs[1],'started').exists())
                self.assertEqual(export_queue.load_job(jobs[0]['id'])['status'],'running')
                marker(projects[0],jobs[0],'release').touch()
                wait(lambda:marker(projects[2],jobs[2],'started').exists())
                self.assertEqual(export_queue.load_job(jobs[0]['id'])['status'],'complete')
                self.assertEqual(export_queue.load_job(jobs[3]['id'])['status'],'queued')
                marker(projects[2],jobs[2],'release').touch()
                wait(lambda:marker(projects[3],jobs[3],'started').exists())
                self.assertEqual(export_queue.load_job(jobs[2]['id'])['status'],'failed')
                marker(projects[3],jobs[3],'release').touch()
                wait(lambda:export_queue.load_job(jobs[3]['id'])['status']=='complete')
                wait(lambda:export_queue.EXPORT_RUNNING is None)
                self.assertTrue(all(export_queue.active_export(project['id']) is None for project in projects))
            finally:
                for job in jobs:
                    if export_queue.active_export(job['project_id']):export_queue.cancel_export(job['id'])
                wait(lambda:all(export_queue.active_export(project['id']) is None for project in projects))

    def test_motion_code_is_rendered_in_the_background_before_the_queue(self):
        """28 November 2026: «експорт кнопка не ворк»: the press waited for minutes of motion-code renders."""
        import threading, motion_code
        project=store.create_project(store.channel_id(self.channel),'Prepare first')
        ready={'stage':'audio_synced','plan_ready':True,'export_ready':True,'reason':''}
        rendering,release,started=threading.Event(),threading.Event(),[]
        def slow_render(_project,*_progress):rendering.set();release.wait(5)
        def queued(job,*args):started.append(job['id'])
        state={'pending':[{'id':'c'}]}
        with patch.object(store,'plan_readiness',return_value=ready), \
             patch.object(motion_code,'pending',side_effect=lambda _p:state['pending']), \
             patch.object(motion_code,'render_all',side_effect=slow_render), \
             patch.object(export_queue,'normalize_for_engine',return_value={'timeline_layers':[]}), \
             patch.object(export_queue,'_queued_render_worker',side_effect=queued):
            job=export_queue.start_export(project,True)                       # answers at once
            self.assertEqual((job['status'],job['stage']),('queued','preparing'))
            self.assertTrue(rendering.wait(2))
            self.assertEqual(export_queue.start_export(project,True)['id'],job['id'])   # a second press: the same job
            self.assertEqual(export_queue.active_export(project['id'])['id'],job['id'])
            state['pending']=[]; release.set()
            deadline=time.monotonic()+5
            while not started and time.monotonic()<deadline:time.sleep(.02)
            self.assertEqual(started,[job['id']])                    # queued under the same id
        with export_queue.JOBS_LOCK:
            entry=export_queue.ACTIVE_EXPORTS.pop(job['id'],None)
        if entry and entry.get('project_guard'):entry['project_guard'].close()

    def test_a_prepared_export_stays_active_while_its_manifest_is_built(self):
        """2 December 2026, Karl Brenner: the job left ACTIVE_EXPORTS before start_export took it, and for the minutes a slow
        motion-code layer rendered inside the manifest it read «Експорт перервано: студію перезапустили»."""
        import threading, motion_code
        project=store.create_project(store.channel_id(self.channel),'Hand over')
        ready={'stage':'audio_synced','plan_ready':True,'export_ready':True,'reason':''}
        building,release,started=threading.Event(),threading.Event(),[]
        def slow_manifest(_project):building.set();release.wait(5);return {'timeline_layers':[]}
        def queued(job,*args):started.append(job['id'])
        state={'pending':[{'id':'c'}]}
        def rendered(_project,*_progress):state['pending']=[]
        with patch.object(store,'plan_readiness',return_value=ready), \
             patch.object(motion_code,'pending',side_effect=lambda _p:state['pending']), \
             patch.object(motion_code,'render_all',side_effect=rendered), \
             patch.object(export_queue,'normalize_for_engine',side_effect=slow_manifest), \
             patch.object(export_queue,'_queued_render_worker',side_effect=queued):
            job=export_queue.start_export(project,True)
            self.assertTrue(building.wait(2))
            self.assertEqual(export_queue.active_export(project['id'])['id'],job['id'])   # still an export of this server
            self.assertEqual(export_queue.load_job(job['id'])['status'],'queued')
            release.set()
            deadline=time.monotonic()+5
            while not started and time.monotonic()<deadline:time.sleep(.02)
            self.assertEqual(started,[job['id']])
        with export_queue.JOBS_LOCK:
            entry=export_queue.ACTIVE_EXPORTS.pop(job['id'],None)
        if entry and entry.get('project_guard'):entry['project_guard'].close()

    def test_export_is_blocked_while_agent_owns_project(self):
        project = store.create_project(store.channel_id(self.channel), 'Agent export lock')
        guard = app.agent_runtime.acquire_project_guard(project['id'], 'agent')
        self.assertIsNotNone(guard)
        ready = {'stage': 'audio_synced', 'plan_ready': True, 'export_ready': True, 'reason': ''}
        try:
            with patch.object(store, 'plan_readiness', return_value=ready), patch.object(export_queue, 'normalize_for_engine', return_value={'timeline_layers': []}):
                with self.assertRaises(store.StudioError):
                    export_queue.start_export(project, True)
        finally:
            guard.close()

    @unittest.skipUnless(__import__('sys').platform=='darwin' and __import__('os').uname().machine=='arm64'
                         and __import__('shutil').which('swiftc'), 'Apple Silicon GPU required')
    def test_gpu_export_runs_through_the_studio_job(self):
        import os
        project = store.create_project(store.channel_id(self.channel), 'GPU studio export')
        manifest = {'width':320,'height':180,'fps':25,'duration':1,'layer_mode':'item',
                    'timeline_layers':[{'clips':[{'type':'animation','content_type':'shape','color':'#a65b24',
                                                  'start':0,'duration':1,'x':.5,'y':.5,'width':1.,'height':1.}]}]}
        ready = {'stage':'audio_synced','plan_ready':True,'export_ready':True,'reason':''}
        with patch.dict(os.environ,{'MULTIBOT_GPU_EXPORT':'1'}), \
             patch.object(store,'plan_readiness',return_value=ready), \
             patch.object(export_queue,'normalize_for_engine',return_value=manifest):
            job=export_queue.start_export(project,True)
            deadline=time.monotonic()+40
            while time.monotonic()<deadline:
                job=export_queue.load_job(job['id'])
                if job['status'] in {'complete','failed','cancelled'}:break
                time.sleep(.05)
            self.assertEqual(job['status'],'complete',job)
            self.assertEqual(job.get('render_mode'),'gpu')
            self.assertFalse(job.get('gpu_fallback'))
            self.assertEqual(job['progress'],100)
            self.assertGreater(Path(job['output_path']).stat().st_size,1024)

    def test_gpu_fallback_preserves_progress_and_keeps_project_locked(self):
        project = store.create_project(store.channel_id(self.channel), 'GPU fallback')
        script = Path(self.tmp.name) / 'gpu_fallback_engine.py'
        script.write_text('import json,time\n'
                          'print(json.dumps({"stage":"gpu_start"}),flush=True)\n'
                          'print(json.dumps({"stage":"scene_done","rendered_duration":.8,"total_duration":1}),flush=True)\n'
                          'print(json.dumps({"stage":"gpu_fallback","message":"test"}),flush=True)\n'
                          'time.sleep(30)\n')
        ready = {'stage':'audio_synced', 'plan_ready':True, 'export_ready':True, 'reason':''}
        with patch.object(export_queue,'ENGINE_SCRIPT',script), patch.object(store,'plan_readiness',return_value=ready), \
             patch.object(export_queue,'normalize_for_engine',return_value={'timeline_layers':[]}):
            job = export_queue.start_export(project,True)
            deadline=time.monotonic()+5
            while time.monotonic()<deadline:
                job=export_queue.load_job(job['id'])
                if job.get('gpu_fallback'):break
                time.sleep(.02)
            self.assertTrue(job.get('gpu_fallback'))
            self.assertEqual(job.get('gpu_fallback_reason'),'test')
            self.assertEqual(job['render_mode'],'standard')
            self.assertEqual(job['progress'],81)   # 80% of the render's 0.8 laid on 50–98 (preparation is the first half)
            self.assertIsNone(job['remaining_seconds'])
            self.assertEqual(self.request('/api/projects/'+project['id']+'/actions','POST',{'type':'undo'})[0],423)
            export_queue.cancel_export(job['id'])
            deadline=time.monotonic()+5
            while time.monotonic()<deadline and export_queue.load_job(job['id'])['status']!='cancelled':time.sleep(.02)
            self.assertEqual(export_queue.load_job(job['id'])['status'],'cancelled')

    def test_export_reports_cloud_material_progress(self):
        project = store.create_project(store.channel_id(self.channel), 'Cloud preparation')
        script = Path(self.tmp.name) / 'cloud_engine.py'
        script.write_text('import json,time\nprint(json.dumps({"stage":"preparing_cloud","completed":1,"total":3}),flush=True)\ntime.sleep(30)\n')
        ready = {'stage': 'audio_synced', 'plan_ready': True, 'export_ready': True, 'reason': ''}
        with patch.object(export_queue, 'ENGINE_SCRIPT', script), patch.object(store, 'plan_readiness', return_value=ready), patch.object(export_queue, 'normalize_for_engine', return_value={'timeline_layers': []}):
            job=export_queue.start_export(project,True)
            deadline=time.monotonic()+5
            while time.monotonic()<deadline:
                job=export_queue.load_job(job['id'])
                if job.get('stage')=='preparing_cloud':break
                time.sleep(.02)
            self.assertEqual((job['cloud_completed'],job['cloud_total']),(1,3))
            self.assertIsNone(job['remaining_seconds'])
            export_queue.cancel_export(job['id'])
            deadline=time.monotonic()+5
            while time.monotonic()<deadline and export_queue.load_job(job['id'])['status']!='cancelled':time.sleep(.02)
            self.assertEqual(export_queue.load_job(job['id'])['status'],'cancelled')

    def test_mixed_export_keeps_one_progress_scale_through_both_render_processes(self):
        import sys
        project=store.create_project(store.channel_id(self.channel),'Mixed progress')
        frames=Path(self.tmp.name)/'frames_progress.py'
        frames.write_text('import json\nfor p in (0,.5,1):print(json.dumps({"stage":"razgon","progress":p,"completed":int(p*2),"total":2}),flush=True)\nprint(json.dumps({"stage":"razgon_frames_done","clips":{}}),flush=True)\n')
        engine=Path(self.tmp.name)/'mixed_engine.py'
        engine.write_text('import json,sys\nfrom pathlib import Path\nfor e in ({"stage":"validated"},{"stage":"gpu_start"},{"stage":"scene_done","rendered_duration":1,"total_duration":2},{"stage":"compose","progress":1},{"stage":"verify","progress":1}):print(json.dumps(e),flush=True)\nPath(sys.argv[sys.argv.index("--output")+1]).write_bytes(b"test")\n')
        ready={'export_ready':True,'plan_ready':True,'stage':'audio_synced'}
        snapshots=[];save=export_queue.save_job
        def record(job):
            snapshots.append((job['progress'],job['status']))
            save(job)
        with patch.object(export_queue,'ENGINE_SCRIPT',engine), patch.object(store,'plan_readiness',return_value=ready), \
             patch.object(export_queue,'normalize_for_engine',return_value={'timeline_layers':[]}), \
             patch.object(razgon_export,'export_job',return_value={'mixed':True,'blocks':{'a':1,'b':2}}), \
             patch.object(razgon_export,'frames_command',return_value=[sys.executable,str(frames)]), \
             patch.object(razgon_export,'point_blocks_at_clips'), patch.object(export_queue,'_check_render'), \
             patch.object(app.language_mix,'refresh_later'),patch.object(export_queue,'save_job',side_effect=record):
            job=export_queue.start_export(project,True)
            deadline=time.monotonic()+5
            while time.monotonic()<deadline:
                job=export_queue.load_job(job['id'])
                if job['status'] in {'complete','failed','cancelled'}:break
                time.sleep(.02)
            self.assertEqual(job['status'],'complete',job)
        values=[p for p,status in snapshots]
        self.assertEqual(values,sorted(values),snapshots)
        self.assertIn(60,values)   # Razgon blocks half done: 50 + 20 × 0.5
        self.assertIn(70,values)
        self.assertTrue(any(70<p<98 for p in values),snapshots)
        self.assertTrue(all(p<100 for p,status in snapshots if status!='complete'),snapshots)
        self.assertEqual(values[-1],100)

    def test_export_estimates_time_from_rendered_duration(self):
        project = store.create_project(store.channel_id(self.channel), 'Export estimate')
        script = Path(self.tmp.name) / 'progress_engine.py'
        script.write_text('import json,time\ntime.sleep(.3)\nprint(json.dumps({"stage":"scene_done","scene":1,"total":20,"rendered_duration":3,"total_duration":20}),flush=True)\ntime.sleep(30)\n')
        ready = {'stage': 'audio_synced', 'plan_ready': True, 'export_ready': True, 'reason': ''}
        with patch.object(export_queue, 'ENGINE_SCRIPT', script), patch.object(store, 'plan_readiness', return_value=ready), patch.object(export_queue, 'normalize_for_engine', return_value={'timeline_layers': []}):
            job = export_queue.start_export(project, True)
            deadline=time.monotonic()+5
            while time.monotonic()<deadline:
                job=export_queue.load_job(job['id'])
                if job['progress']>0:break
                time.sleep(.02)
            self.assertEqual(job['progress'],56)   # 12% of the render laid on 50–98
            self.assertGreaterEqual(job['remaining_seconds'],1)
            self.assertEqual(job['stage'],'rendering')
            export_queue.cancel_export(job['id'])
            deadline=time.monotonic()+5
            while time.monotonic()<deadline and export_queue.load_job(job['id'])['status']!='cancelled':time.sleep(.02)
            self.assertEqual(export_queue.load_job(job['id'])['status'],'cancelled')

    def test_export_failure_reports_scene_and_error(self):
        project = store.create_project(store.channel_id(self.channel), 'Export error')
        script = Path(self.tmp.name) / 'failing_engine.py'
        script.write_text('import json,sys\nprint(json.dumps({"stage":"scene_start","scene":3,"total":4}),flush=True)\nprint(json.dumps({"stage":"error","message":"test encoder failure"}),flush=True)\nsys.exit(1)\n')
        ready = {'stage': 'audio_synced', 'plan_ready': True, 'export_ready': True, 'reason': ''}
        with patch.object(export_queue, 'ENGINE_SCRIPT', script), patch.object(store, 'plan_readiness', return_value=ready), patch.object(export_queue, 'normalize_for_engine', return_value={'timeline_layers': []}):
            job = export_queue.start_export(project, True)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                job = export_queue.load_job(job['id'])
                if job['status'] == 'failed': break
                time.sleep(.02)
            self.assertEqual(job['status'], 'failed')
            self.assertEqual(job['error'], 'Сцена 3: test encoder failure')

    def test_cancel_stops_a_render_that_outlives_its_exporter(self):
        # razgon_bridge.py export dies on SIGTERM, while a Razgon render it started ignores it and keeps the output open
        project = store.create_project(store.channel_id(self.channel), 'Export cancellation of a stubborn render')
        script = Path(self.tmp.name) / 'stubborn_engine.py'
        script.write_text('import subprocess,sys,time\n'
                          'code="import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)"\n'
                          'subprocess.Popen([sys.executable,"-c",code])\n'
                          'print("started",flush=True)\n'
                          'time.sleep(60)\n')
        ready = {'stage': 'audio_synced', 'plan_ready': True, 'export_ready': True, 'reason': ''}
        with patch.object(export_queue, 'ENGINE_SCRIPT', script), patch.object(export_queue, 'STOP_GRACE', 0.3), \
                patch.object(store, 'plan_readiness', return_value=ready), patch.object(export_queue, 'normalize_for_engine', return_value={'timeline_layers': []}):
            code, first = self.request('/api/projects/'+project['id']+'/export', 'POST', {'confirm_export': True})
            jid = first['job']['id']
            deadline = time.monotonic() + 5
            while export_queue.ACTIVE_EXPORTS.get(jid, {}).get('process') is None and time.monotonic() < deadline: time.sleep(.02)
            time.sleep(.5)
            self.request('/api/jobs/'+jid+'/cancel', 'POST', {})
            deadline = time.monotonic() + 5
            while export_queue.load_job(jid)['status'] != 'cancelled' and time.monotonic() < deadline: time.sleep(.05)
            self.assertEqual(export_queue.load_job(jid)['status'], 'cancelled')

    def test_cancel_duplicate_and_project_lock(self):
        project = store.create_project(store.channel_id(self.channel), 'Export cancellation')
        pid = project['id']
        script = Path(self.tmp.name) / 'slow_engine.py'
        script.write_text('import subprocess,sys,time\n'
                          'from pathlib import Path\n'
                          'out=Path(sys.argv[sys.argv.index("--output")+1])\n'
                          'child=subprocess.Popen([sys.executable,"-c","import time; time.sleep(60)"])\n'
                          'out.with_suffix(".childpid").write_text(str(child.pid))\n'
                          'print("started",flush=True)\n'
                          'time.sleep(60)\n')
        ready = {'stage': 'audio_synced', 'plan_ready': True, 'export_ready': True, 'reason': ''}
        with patch.object(export_queue, 'ENGINE_SCRIPT', script), patch.object(store, 'plan_readiness', return_value=ready), patch.object(export_queue, 'normalize_for_engine', return_value={'timeline_layers': []}):
            code, first = self.request('/api/projects/'+pid+'/export', 'POST', {'confirm_export': True})
            self.assertEqual(code, 202)
            jid = first['job']['id']
            code, duplicate = self.request('/api/projects/'+pid+'/export', 'POST', {'confirm_export': True})
            self.assertEqual(code, 202)
            self.assertEqual(duplicate['job']['id'], jid)
            self.assertEqual(self.request('/api/projects/'+pid+'/export/active')[1]['job']['id'], jid)
            self.assertIn(jid,[item['id'] for item in self.request('/api/exports/active')[1]['jobs']])
            self.assertEqual(self.request('/api/projects/'+pid+'/actions', 'POST', {'type':'undo'})[0], 423)
            self.assertNotEqual(self.request('/api/projects/'+pid+'/razgon-live', 'POST', {})[0], 423)   # it changes nothing
            childfile = store.project_dir(pid) / 'renders' / (jid+'.childpid')
            deadline = time.monotonic() + 5
            while not childfile.exists() and time.monotonic() < deadline: time.sleep(.02)
            self.assertTrue(childfile.exists())
            child = int(childfile.read_text())
            code, result = self.request('/api/jobs/'+jid+'/cancel', 'POST', {})
            self.assertEqual(code, 202)
            self.assertIn(result['job']['status'], {'cancelling', 'cancelled'})
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                job = export_queue.load_job(jid)
                if job['status'] == 'cancelled': break
                time.sleep(.02)
            self.assertEqual(job['status'], 'cancelled')
            self.assertIsNone(job['output_path'])
            self.assertIsNone(self.request('/api/projects/'+pid+'/export/active')[1]['job'])
            self.assertNotIn(jid,[item['id'] for item in self.request('/api/exports/active')[1]['jobs']])
            self.assertNotEqual(self.request('/api/projects/'+pid+'/actions', 'POST', {'type':'undo'})[0], 423)
            self.assertFalse((store.project_dir(pid)/'renders'/(jid+'.mp4')).exists())
            # A terminated child can briefly remain as a zombie until reaped by its parent.
            state = subprocess_state(child)
            self.assertIn(state, {'', 'Z'})


def subprocess_state(pid):
    import subprocess
    result = subprocess.run(['ps', '-p', str(pid), '-o', 'stat='], capture_output=True, text=True)
    return result.stdout.strip()[:1]


if __name__ == '__main__':
    unittest.main()


class StoppedExportOnCardTest(unittest.TestCase):
    """28 November 2026: «експорт зупинився на 40%, продовжити… на карточці»."""

    def test_the_latest_failed_export_of_a_project_is_named(self):
        import json, tempfile
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            def job(name, pid, status, progress, when):
                path = root / f'{name}.json'
                path.write_text(json.dumps({'id': name, 'project_id': pid, 'status': status, 'progress': progress, 'output_path': None, 'error': 'x'}))
                import os; os.utime(path, (when, when))
            job('a1', 'p1', 'complete', 100, 100); job('a2', 'p1', 'failed', 40, 200)    # p1: the newer one failed
            job('b1', 'p2', 'failed', 40, 100); job('b2', 'p2', 'complete', 100, 200)    # p2: done since
            job('c1', 'p3', 'cancelled', 10, 100)                                         # p3: the author's own stop
            with patch.object(export_queue, 'JOBS_ROOT', root), patch.dict(export_queue._LATEST_EXPORTS, {'stamp': None, 'jobs': {}}):
                found = export_queue.stopped_exports()
        self.assertEqual(found, {'p1': {'id': 'a2', 'progress': 40, 'error': 'x'}})

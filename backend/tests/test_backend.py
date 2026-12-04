import json
import copy
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import wave
from unittest.mock import patch
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path


BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
import app  # noqa: E402
import studio_state  # noqa: E402
import export_queue  # noqa: E402
import store  # noqa: E402
import credentials  # noqa: E402
import speech  # noqa: E402
import planner  # noqa: E402
import director  # noqa: E402
import thumbnail_gen  # noqa: E402



def setUpModule():
    # these tests cover the post-Whisper digits, off by default since 18 November 2026 (planner.DIGITS_AFTER_WHISPER)
    import planner
    setUpModule.previous = planner.DIGITS_AFTER_WHISPER
    planner.DIGITS_AFTER_WHISPER = True


def tearDownModule():
    import planner
    planner.DIGITS_AFTER_WHISPER = setUpModule.previous

class BackendTest(unittest.TestCase):
    def test_thumbnail_downloads_are_clean_while_inline_and_sources_stay_original(self):
        from test_image_delivery import marked_png
        project = store.create_project(store.channel_id(self.channel), 'Clean download')
        source = store.project_dir(project['id'])/'marked.png'
        marked_png(source)
        raw = source.read_bytes()
        root = '/api/projects/'+project['id']
        routes = [root+'/thumbnails/cover.png', root+'/languages/original/thumbnail',
                  root+'/languages/pl/file/thumbnail', root+'/languages/pl/thumbnails/v1.png']
        with patch.object(thumbnail_gen, 'version_file', return_value=source), \
             patch.object(app.languages, 'cover', return_value=source), \
             patch.object(app.languages, 'file_path', return_value=source), \
             patch.object(app.languages.language_thumbnails, 'version_file', return_value=source):
            for route in routes:
                with self.subTest(route=route):
                    with urllib.request.urlopen(self.base_url+route) as response:
                        self.assertEqual(response.read(), raw)
                    with urllib.request.urlopen(self.base_url+route+'?download=preview.png') as response:
                        self.assertEqual(response.headers['Content-Type'], 'image/png')
                        self.assertIn('attachment', response.headers['Content-Disposition'])
                        self.assertEqual(response.read(), app.image_delivery.clean_png(raw))
        self.assertEqual(source.read_bytes(), raw)

    def test_global_space_routes_reuse_project_cleanup_and_activity_guard(self):
        summary = {'total': 1200, 'projects': 2, 'busy': 1, 'unavailable': 0}
        with patch.object(app.space, 'all_usage', return_value=summary) as scan:
            self.assertEqual(self.request('/api/space'), (200, summary))
            scan.assert_called_once_with(studio_state.cleanup_blocked)
        with patch.object(app.space, 'free_all', return_value={'freed': 1200}) as free:
            self.assertEqual(self.request('/api/space', 'POST', {}), (200, {'freed': 1200}))
            free.assert_called_once_with(studio_state.cleanup_blocked)

    def test_global_cleanup_guard_covers_exports_recognition_and_writing(self):
        pid = 'e' * 24
        with patch.object(export_queue, 'active_export', return_value={'status': 'queued'}):
            self.assertTrue(studio_state.cleanup_blocked(pid))
        with patch.object(export_queue, 'active_export', return_value=None), \
             patch.object(studio_state, 'busy_candidates', return_value={pid}), \
             patch.object(studio_state, 'project_jobs', return_value={'recognition': 'running'}):
            self.assertTrue(studio_state.cleanup_blocked(pid))
        import episode_ideas
        with patch.object(export_queue, 'active_export', return_value=None), \
             patch.object(studio_state, 'busy_candidates', return_value=set()), \
             patch.object(episode_ideas, 'active_work', return_value=[{'project_id': pid}]):
            self.assertTrue(studio_state.cleanup_blocked(pid))

    def test_native_animation_ops_remain_editable_and_repair_keeps_neighbours(self):
        project=store.create_project(store.channel_id(self.channel),'Live animation')
        pid=project['id'];root='/api/projects/'+pid
        plan={'frames':[{'number':3,'format':'animation','start':0,'end':6},
                        {'number':4,'format':'animation','start':6,'end':12}]}
        layers=[{'kind':'animation','content_type':'shape','color':'#ff0000','width':.2,'height':.2,
                 'keyframes':[{'time':0,'x':.2},{'time':6,'x':.8}]}]
        with patch.object(store,'load_project_plan',return_value=plan):
            code,result=self.request(root+'/ops','POST',{'ops':[{'op':'animation','frame':3,'clips':layers},
                                                              {'op':'animation','frame':4,'clips':layers}]})
            self.assertEqual(code,200,result)
            before=store.load_project(pid)
            groups={g['title']:g for g in before['scene_groups']}
            original_group=groups['Кадр 3']['id']
            neighbour=copy.deepcopy(groups['Кадр 4'])
            code,result=self.request(root+'/ops','POST',{'ops':[{'op':'animation','frame':3,'replace':True,
                'clips':[{'kind':'text','text':'Новий підпис','font_size':60}]}]})
            self.assertEqual(code,200,result)
            after=store.load_project(pid);groups={g['title']:g for g in after['scene_groups']}
            self.assertEqual(groups['Кадр 3']['id'],original_group)
            self.assertEqual(groups['Кадр 4'],neighbour)
            self.assertEqual(store.made_frames(after,plan),[3,4])
            self.assertTrue(all(c['kind']!='video' for t in after['tracks'] for c in t['clips']))
            self.assertTrue(any(c.get('text')=='Новий підпис' for t in after['tracks'] for c in t['clips']))
            self.assertEqual(after['assets'],before['assets'])

    def test_thumbnail_edit_http_forwards_the_selected_base(self):
        project=store.create_project(store.channel_id(self.channel),'Thumbnail edits')
        root='/api/projects/'+project['id']
        with patch.object(app.languages,'start',return_value={'status':'running'}) as start:
            code,_=self.request(root+'/languages/es/thumbnail','POST',{'base':'v2.png','wishes':'Bigger phone'})
            self.assertEqual(code,202)
            self.assertEqual(start.call_args.kwargs['base'],'v2.png')
            self.assertEqual(start.call_args.args[4],'Bigger phone')
        with patch.object(thumbnail_gen,'start',return_value={'status':'running'}) as start:
            code,_=self.request(root+'/thumbnail','POST',{'title':'T','base':'Превью v3.png','wishes':'Bigger phone'})
            self.assertEqual(code,202)
            self.assertEqual(start.call_args.kwargs.get('base',start.call_args.args[5] if len(start.call_args.args)>5 else None),'Превью v3.png')

    def test_create_video_http_is_one_action_with_a_shared_status(self):
        project=store.create_project(store.channel_id(self.channel),'One-step film')
        base='/api/projects/'+project['id']+'/create-video'
        with patch.object(app.analysis_jobs,'create_video',return_value={'id':'j','status':'queued','create_video':True}) as start:
            code,result=self.request(base,'POST',{'asset_id':'voice','script':'Saved text.'})
            self.assertEqual(code,202);self.assertTrue(result['job']['create_video'])
            self.assertEqual(start.call_args.args[1],'voice');self.assertEqual(start.call_args.args[4],'Saved text.')
        with patch.object(app.analysis_jobs,'creation_status',return_value={'status':'running','stage':'planning'}):
            code,result=self.request(base)
            self.assertEqual((code,result['stage']),(200,'planning'))

    def test_combined_creation_keeps_intent_from_whisper_to_director(self):
        project=store.create_project(store.channel_id(self.channel),'Automatic stages')
        source=Path(project['episode_path'])/'voice.wav';source.parent.mkdir(parents=True,exist_ok=True)
        with wave.open(str(source),'wb') as audio:
            audio.setnchannels(1);audio.setsampwidth(2);audio.setframerate(8000);audio.writeframes(b'\0\0'*16000)
        asset=store.asset_record(source,project['id']);script='First complete sentence. Second complete sentence.'
        words=[{'text':text,'start':i*.2,'end':i*.2+.15,'probability':.99} for i,text in enumerate(speech.tokens(script))]
        with patch.object(speech,'transcribe',return_value=(words,{'engine':'test','local':True})),patch.object(app.analysis_jobs.speech_repair,'repair',side_effect=lambda path,w,language:(w,[])):
            code,result=self.request('/api/projects/'+project['id']+'/create-video','POST',{'asset_id':asset['id'],'script':script})
            self.assertEqual(code,202);self.assertTrue(result['job']['create_video'])
            for _ in range(100):
                _,result=self.request('/api/projects/'+project['id']+'/analysis')
                if result['job']['status'] in {'complete','failed'}:break
                time.sleep(.02)
        self.assertEqual(result['job']['status'],'complete',result['job'].get('error'))
        self.assertIn((project['id'],'create_video'),self.director_starts)

    def test_voice_lab_http_settings_for_existing_channels(self):
        with patch.object(app.channel_voice_lab, 'ACTIVE', set()):
            base = '/api/channels/' + store.channel_id(self.channel) + '/voice-lab'
            status, result = self.request(base)
            self.assertEqual(status, 200)
            self.assertIsNone(result['reference'])
            settings = {**result['settings'], 'stability': .35}
            status, result = self.request(base, 'POST', {'settings': settings})
            self.assertEqual((status, result['settings']['stability']), (200, .35))
            settings.update(provider='fishaudio', fish_engine='s2.1-pro-free', temperature=.6)
            status, result = self.request(base, 'POST', {'settings': settings})
            self.assertEqual((status, result['settings']['provider']), (200, 'fishaudio'))
            _, persisted = self.request(base)
            self.assertEqual(persisted['settings']['temperature'], .6)
            self.assertEqual(persisted['estimate'], {'unit': 'usd', 'amount': 0})
            status, _ = self.request(base + '/sample', 'POST', {'settings': settings, 'client_id': 'a' * 20})
            self.assertEqual(status, 400)  # no reference, no paid call
        status, _ = self.request('/api/channels/' + '0' * 16 + '/voice-lab')
        self.assertEqual(status, 404)

    def test_completion_notice_clears_on_open_without_changing_project(self):
        project = store.create_project(store.channel_id(self.channel), 'Unread completion')
        project['production_request'] = {'status': 'done', 'finished_at': time.time() - 1}
        store.save_project(project)
        revision = project['revision']
        status, listed = self.request('/api/projects?channel=' + project['channel_id'])
        self.assertEqual(status, 200)
        item = next(item for item in listed['projects'] if item['id'] == project['id'])
        self.assertEqual(item['completion_notice']['kind'], 'process')
        with patch.object(export_queue, 'active_export', return_value={'status': 'running'}):
            status, response = self.request('/api/projects/' + project['id'] + '/completion/seen', 'POST', {})
        self.assertEqual((status, response['seen']), (200, True))
        self.assertEqual(store.load_project(project['id'])['revision'], revision)
        status, listed = self.request('/api/projects?channel=' + project['channel_id'])
        self.assertIsNone(next(item for item in listed['projects'] if item['id'] == project['id'])['completion_notice'])

    def test_thumbnails_during_export_keep_montage_locked(self):
        project = store.create_project(store.channel_id(self.channel), 'Cover during export')
        base = '/api/projects/' + project['id']
        with patch.object(export_queue, 'active_export', return_value={'status': 'running'}), \
             patch.object(thumbnail_gen, 'start', return_value={'status': 'running'}) as start, \
             patch.object(thumbnail_gen, 'choose', return_value={'versions': []}) as choose:
            code, _ = self.request(base + '/thumbnail', 'POST', {'title': 'Cover'})
            self.assertEqual(code, 202)
            start.assert_called_once()
            code, _ = self.request(base + '/thumbnail/choose', 'POST', {'name': 'Превью v1.png'})
            self.assertEqual(code, 200)
            choose.assert_called_once()
            import thumbnail_logo   # a logo laid by hand on a cover is no change to the montage either
            with patch.object(thumbnail_logo, 'place', return_value={'name': 'Превью v2.png', 'versions': []}) as place:
                code, _ = self.request(base + '/thumbnail/logo', 'POST', {'base': 'Превью v1.png', 'x': .1, 'y': .1, 'width': .2})
            self.assertEqual(code, 200)
            place.assert_called_once()
            with patch.object(app, 'follow_folder_later') as later:   # the name changes now, the folder after the export
                code, _ = self.request(base, 'PATCH', {'name': 'Changed'})
            self.assertEqual(code, 200)
            code, _ = self.request(base + '/actions', 'POST', {'type': 'add_layer', 'payload': {}})
            self.assertEqual(code, 423)
        self.assertEqual(store.load_project(project['id'])['name'], 'Changed')

    def test_project_cover_uses_scene_media_and_ignores_unused_assets(self):
        project = {"assets": [{"id": "brand", "kind": "image"}, {"id": "scene", "kind": "video"}, {"id": "unused", "kind": "image"}],
                   "tracks": [{"clips": [{"id": "logo", "asset_id": "brand", "kind": "image", "start": 0}, {"id": "frame", "asset_id": "scene", "kind": "video", "start": 2}]}],
                   "scene_groups": [{"role": "overlay", "clip_ids": ["logo"]}, {"role": "scene", "clip_ids": ["frame"]}]}
        self.assertEqual(store.project_cover_asset(project), "scene")
        self.assertIsNone(store.project_cover_asset({"assets": project["assets"], "tracks": []}))

    def test_agent_chat_and_channel_memory_through_http(self):
        import agent_runtime
        cid = store.channel_id(self.channel)
        project = store.create_project(cid, "Agent integration test")
        pid = project["id"]
        class FakeVault:
            def configured(self, service): return True
        tool_call = {"role": "assistant", "tool_calls": [{"id": "call-1", "type": "function", "function": {"name": "add_clip", "arguments": json.dumps({"layer_id": "layer-1", "kind": "text", "text": "Test", "start": 0, "duration": 2, "expected_revision": 0})}}]}
        replies = [tool_call, {"role": "assistant", "content": "Кадр додано."}]
        ready = {"stage": "audio_synced", "plan_ready": True, "export_ready": False, "reason": ""}
        status, result = self.request('/api/channels/' + cid + '/agent-memory', 'POST', {"memory": "Без різких переходів"})
        self.assertEqual(status, 200)
        self.assertEqual(result['memory'], 'Без різких переходів')
        status, result = self.request('/api/projects/' + pid + '/agent/settings', 'POST', {"reasoning_effort": "high"})
        self.assertEqual((status, result['settings']['reasoning_effort']), (200, 'high'))
        status, _ = self.request('/api/projects/' + pid + '/agent/settings', 'POST', {"reasoning_effort": "invalid"})
        self.assertEqual(status, 400)
        with patch.object(agent_runtime.agent_openrouter.credentials, 'vault', return_value=FakeVault()), patch.object(agent_runtime.agent_openrouter, 'chat', side_effect=replies) as model, patch.object(store, 'plan_readiness', return_value=ready):
            status, result = self.request('/api/projects/' + pid + '/agent/start', 'POST', {"message": "Додай тестовий текст"})
            self.assertEqual(status, 202)
            for _ in range(100):
                status, result = self.request('/api/projects/' + pid + '/agent')
                if result['job'] and result['job']['status'] in {'complete', 'failed'}: break
                time.sleep(.01)
        self.assertEqual(result['job']['status'], 'complete')
        self.assertEqual(result['settings']['reasoning_effort'], 'high')
        self.assertEqual([call.kwargs['reasoning_effort'] for call in model.call_args_list], ['high', 'high'])
        self.assertEqual(result['messages'][-1]['content'], 'Кадр додано.')
        self.assertEqual(store.load_project(pid)['tracks'][0]['clips'][0]['text'], 'Test')

    def test_animation_link_http_keeps_service_file_inside_studio(self):
        project = store.create_project(store.channel_id(self.channel), "Animation storage")
        pid = project["id"]
        root = Path(self.tmp.name) / "animation-link"
        target = root / "projects" / pid
        (target / "story").mkdir(parents=True)
        (root / "render.mjs").write_text("")
        (target / "story/studio_frames.json").write_text(json.dumps({"project_id": pid}))
        link = {"razgon_root": str(root.resolve()), "project": str(target.resolve())}
        code, result = self.request(f"/api/projects/{pid}/razgon-link", "POST", link)
        self.assertEqual((code, result), (200, link))
        self.assertEqual(self.request(f"/api/projects/{pid}/razgon-link"), (200, link))
        self.assertFalse((Path(project["episode_path"]) / "razgon.json").exists())

    def test_projects_are_ordered_by_creation_time_not_name_or_update(self):
        cid = store.channel_id(self.channel)
        older = store.create_project(cid, "A older sorting test")
        newer = store.create_project(cid, "Z newer sorting test")
        for project, created in ((older, 1700000000000), (newer, 1700000060000)):
            project["created_at"] = created
            store.save_project(project)
        # Editing the older project must not make it appear newer.
        older["name"] = "Edited older sorting test"
        store.save_project(older)
        for path in ("/api/projects?channel=" + cid, "/api/projects"):
            status, response = self.request(path)
            self.assertEqual(status, 200)
            selected = [p["id"] for p in response["projects"] if p["id"] in {older["id"], newer["id"]}]
            self.assertEqual(selected, [newer["id"], older["id"]])

    def test_library_thumbnail_is_small_and_preserves_original(self):
        from PIL import Image
        import hashlib,io
        p=store.create_project(store.channel_id(self.channel),'Thumbnail check');source=self.channel/'thumb-source.png';Image.new('RGBA',(1600,1000),(210,150,100,160)).save(source);original=hashlib.sha256(source.read_bytes()).hexdigest()
        asset=store.import_asset_file(p,source)
        status,data=self.request('/api/projects/'+p['id']+'/assets/'+asset['id']+'/thumbnail')
        self.assertEqual(status,200);self.assertLess(len(data),source.stat().st_size)
        with Image.open(io.BytesIO(data)) as im:self.assertLessEqual(im.width,256);self.assertLessEqual(im.height,160)
        self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(),original)
    def test_performance_endpoint_only_reads_owned_local_reports(self):
        import job_timing
        project = store.create_project(store.channel_id(self.channel), 'Performance API')
        state = {'status': 'running'}

        @job_timing.track('analysis', project='pid', job='job')
        def measure(pid, job):
            with job_timing.span('verification'):
                job['status'] = 'done'
        measure(project['id'], state)
        directory = store.project_dir(project['id']) / 'performance'
        original = {path.name: path.read_bytes() for path in directory.glob('*.json')}
        status, data = self.request('/api/projects/' + project['id'] + '/performance')
        self.assertEqual(status, 200)
        self.assertEqual(len(data['runs']), 1)
        self.assertEqual(data['runs'][0]['status'], 'complete')
        self.assertIn('verification', data['runs'][0]['stages'])
        self.assertEqual({path.name: path.read_bytes() for path in directory.glob('*.json')}, original)
        self.assertEqual(self.request('/api/projects/' + '0' * 24 + '/performance')[0], 404)

    def test_working_script_round_trip_and_restore_never_start_narration(self):
        project = store.create_project(store.channel_id(self.channel), 'Working script API')
        original = store.save_voice_script(project['id'], 'Accepted original script.')
        endpoint = '/api/projects/' + project['id'] + '/script-draft'
        status, initial = self.request(endpoint)
        self.assertEqual(status, 200)
        with patch.object(app.project_narration, 'start') as narration:
            status, edited = self.request(endpoint, 'PATCH', {'text': '', 'expected_version': initial['version'], 'base_sha256': initial['base_sha256'], 'epoch': initial['epoch']})
            self.assertEqual(status, 200)
            self.assertEqual(edited['text'], '')
            self.assertEqual(self.request(endpoint)[1]['text'], '')
            versions = self.request(endpoint + '/history')[1]['versions']
            self.assertEqual(versions[0]['id'], 'baseline')
            self.assertEqual(self.request(endpoint + '/baseline')[1]['text'], original['text'])
            status, restored = self.request(endpoint + '/restore', 'POST', {'version_id': 'baseline', 'expected_version': edited['version'], 'base_sha256': edited['base_sha256'], 'epoch': edited['epoch']})
            self.assertEqual(status, 200)
            self.assertEqual(restored['text'], original['text'])
            narration.assert_not_called()
        self.assertEqual(store.load_project(project['id'])['voice_script'], original)
        self.assertEqual(self.request('/api/projects/' + '0' * 24 + '/script-draft')[0], 404)

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = Path(cls.tmp.name)
        cls.originals = (store.YOUTUBE_ROOT, store.DATA_ROOT, store.PROJECTS_ROOT, store.DISABLED_PATH, store.GLOBAL_SETTINGS_PATH, export_queue.JOBS_ROOT)
        store.YOUTUBE_ROOT = base / "YOUTUBE"
        store.DATA_ROOT = base / "data"
        store.PROJECTS_ROOT = store.DATA_ROOT / "projects"
        store.DISABLED_PATH = store.DATA_ROOT / "disabled_channels.json"
        store.GLOBAL_SETTINGS_PATH = store.DATA_ROOT / "settings.json"
        export_queue.JOBS_ROOT = store.DATA_ROOT / "jobs"
        # the director runs Claude Code: here its starts are only recorded
        cls.director_starts = []
        cls.director_patch = patch.object(director, "start", side_effect=lambda pid, reason="voice": cls.director_starts.append((pid, reason)) or {"status": "queued"})
        cls.director_patch.start()
        # Existing workflow fixtures do not buy editorial inference; editor tests mock its transport separately.
        cls.editor_patch = patch('script_editing.self_review', side_effect=lambda pid,text,ctx,target_words,*args,**kw:text)
        cls.editor_patch.start()
        cls.channel = store.YOUTUBE_ROOT / "Test Channel"
        cls.channel.mkdir(parents=True)
        store.atomic_json(store.channel_settings_path(cls.channel), {"short_sentence_words": 5, "opening_clip_count": 6, "opening_seconds": 90, "opening_clip_types": ["stock_video"] * 6, "weights": {"stock_video": 10, "stock_photo": 70, "animation": 20}})
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = "http://127.0.0.1:%d" % cls.server.server_port

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=3)
        cls.director_patch.stop()
        cls.editor_patch.stop()
        store.YOUTUBE_ROOT, store.DATA_ROOT, store.PROJECTS_ROOT, store.DISABLED_PATH, store.GLOBAL_SETTINGS_PATH, export_queue.JOBS_ROOT = cls.originals
        cls.tmp.cleanup()

    def request(self, path, method="GET", body=None, headers=None):
        payload = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(self.base_url + path, data=payload, method=method, headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                data = response.read()
                return response.status, json.loads(data) if response.headers.get("Content-Type", "").startswith("application/json") else data
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read())

    def test_channel_settings_transfer_and_backup_routes(self):
        cid = store.channel_id(self.channel)
        status, raw = self.request('/api/channels/' + cid + '/settings-export')
        self.assertEqual(status, 200)
        target = store.create_channel('Portable HTTP target')
        tid = target['id']
        endpoint = self.base_url + '/api/channels/' + tid + '/settings-import'
        request = urllib.request.Request(endpoint, data=raw, method='POST', headers={'Content-Type': 'application/zip'})
        with urllib.request.urlopen(request, timeout=5) as response:
            result = json.loads(response.read())
            self.assertEqual(response.status, 200)
        self.assertEqual(result['channel']['settings'], store.channel_record(self.channel)['settings'])
        bid = result['backup_id']
        status, data = self.request('/api/channels/' + tid + '/settings-backups')
        self.assertEqual(status, 200)
        self.assertEqual(data['backups'][0]['id'], bid)
        status, data = self.request('/api/channels/' + tid + '/settings-backups/' + bid + '/restore', 'POST', {})
        self.assertEqual(status, 200)
        status, data = self.request('/api/channels/' + tid + '/settings-backups/' + bid, 'DELETE')
        self.assertEqual(status, 200)
        self.assertTrue(data['deleted'])
        request = urllib.request.Request(endpoint, data=raw, method='POST', headers={'Content-Type': 'application/zip', 'Origin': 'https://hostile.example'})
        with self.assertRaises(urllib.error.HTTPError) as failed:
            urllib.request.urlopen(request, timeout=5)
        self.assertEqual(failed.exception.code, 403)
        with patch.object(studio_state, 'channel_transfer_idle', side_effect=store.StudioError('Busy', 409)):
            status, data = self.request('/api/channels/' + cid + '/settings-export')
            self.assertEqual(status, 409)

    def test_history_keeps_one_file_per_step_and_migrates_legacy_file(self):
        pid = store.create_project(store.channel_id(self.channel), "History steps")["id"]
        clip = lambda n: {"layer_id": "layer-1", "kind": "text", "text": "Step %d" % n, "start": n, "duration": 1}
        store.apply_action(pid, "add_clip", clip(0))
        legacy = store.load_project(pid)
        for n in range(1, store.HISTORY_LIMIT + 5):
            store.apply_action(pid, "add_clip", clip(n))
        self.assertEqual(len(store.history_entries(pid, "past")), store.HISTORY_LIMIT)
        self.assertEqual(store.history_state(pid), {"can_undo": True, "can_redo": False})
        texts = lambda: [c["text"] for t in store.load_project(pid)["tracks"] for c in t["clips"]]
        before = texts()
        store.apply_action(pid, "undo", {})
        self.assertEqual(texts(), before[:-1])
        self.assertEqual(store.history_state(pid), {"can_undo": True, "can_redo": True})
        store.apply_action(pid, "redo", {})
        self.assertEqual(texts(), before)
        store.apply_action(pid, "undo", {})
        store.apply_action(pid, "add_clip", clip(90))
        self.assertFalse(store.history_state(pid)["can_redo"])
        # A project saved by an older Studio keeps its undo steps in one history.json.
        for side in ("past", "future"):
            store.clear_history(pid, side)
        (store.project_dir(pid) / "history.json").write_text(json.dumps({"past": [legacy], "future": []}), encoding="utf-8")
        self.assertEqual(store.history_state(pid), {"can_undo": True, "can_redo": False})
        self.assertFalse((store.project_dir(pid) / "history.json").exists())
        store.apply_action(pid, "undo", {})
        self.assertEqual(texts(), ["Step 0"])

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg is needed for video fixtures")
    def test_a_replaced_razgon_clip_goes_at_once_with_the_undo_steps_that_show_it(self):
        project = store.create_project(store.channel_id(self.channel), "Razgon cleanup")
        pid, episode = project["id"], Path(project["episode_path"])
        episode.mkdir(parents=True, exist_ok=True); (episode / "razgon.json").write_text("{}", encoding="utf-8")
        renders = Path(self.tmp.name) / "razgon-build"; renders.mkdir(exist_ok=True)
        def clip_file(name):
            path = renders / name
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=64x36:d=1", "-r", "25", str(path)], check=True)
            return path
        own = store.import_asset_file(project, clip_file("my_broll.mp4"))
        first = store.import_asset_file(project, clip_file("frame_001.mp4"))
        self.assertEqual(Path(first["path"]).read_bytes(), (renders / "frame_001.mp4").read_bytes())
        store.apply_action(pid, "add_clip", {"layer_id": "layer-1", "kind": "video", "asset_id": first["id"], "start": 0, "duration": 1})
        clip_id = next(c["id"] for t in store.load_project(pid)["tracks"] for c in t["clips"])
        second = store.import_asset_file(store.load_project(pid), clip_file("frame_001.mp4"))
        store.apply_action(pid, "replace_clip_asset", {"clip_id": clip_id, "asset_id": second["id"]})
        store.apply_action(pid, "add_clip", {"layer_id": "layer-1", "kind": "text", "text": "Edit after", "start": 1, "duration": 1})
        # Frames are changed in code and never brought back: the earlier render goes now, with the undo steps that show
        # it; the step after the swap stays.
        result = store.prune_razgon_renders(pid)
        self.assertEqual(len(store.history_entries(pid, "past")), 1)
        self.assertEqual(result["removed"], 1)
        ids = {asset["id"] for asset in store.load_project(pid)["assets"]}
        self.assertNotIn(first["id"], ids)
        self.assertFalse(Path(first["path"]).exists())
        self.assertTrue({own["id"], second["id"]} <= ids)
        self.assertTrue(Path(own["path"]).exists())
        # a frame deleted by hand is not replaced by anything: its render and its undo steps stay, so undo brings it back
        store.apply_action(pid, "delete_clip", {"clip_id": clip_id})
        self.assertEqual(store.prune_razgon_renders(pid)["removed"], 0)
        self.assertTrue(Path(second["path"]).exists())
        store.apply_action(pid, "undo", {})
        self.assertIn(second["id"], {c.get("asset_id") for t in store.load_project(pid)["tracks"] for c in t["clips"]})

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg is needed for audio fixtures")
    def test_a_new_bed_imported_but_not_laid_yet_is_kept(self):
        """28 November 2026: the bridge imports the new bed, adds its layer, then lays it; the prune after the layer
        took the new bed for a replaced one and the sound failed with «Матеріал не знайдено»."""
        project = store.create_project(store.channel_id(self.channel), "Razgon bed")
        pid = project["id"]
        build = Path(self.tmp.name) / "bed-build"; build.mkdir(exist_ok=True)
        bed = build / "music_sfx.m4a"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "1", "-c:a", "aac", str(bed)], check=True)
        first = store.import_asset_file(project, bed)
        store.apply_action(pid, "add_clip", {"layer_id": "layer-1", "kind": "audio", "asset_id": first["id"], "start": 0, "duration": 1})
        second = store.import_asset_file(store.load_project(pid), bed)
        self.assertEqual(store.prune_razgon_renders(pid)["removed"], 0)
        self.assertTrue(Path(second["path"]).exists())
        old = next(c["id"] for t in store.load_project(pid)["tracks"] for c in t["clips"])
        store.apply_action(pid, "add_clip", {"layer_id": "layer-1", "kind": "audio", "asset_id": second["id"], "start": 0, "duration": 1})
        store.apply_action(pid, "delete_clip", {"clip_id": old})
        self.assertEqual(store.prune_razgon_renders(pid)["removed"], 1)   # now the earlier bed was replaced
        self.assertFalse(Path(first["path"]).exists())
        self.assertTrue(Path(second["path"]).exists())

    def test_undo_keeps_media_imported_after_the_step(self):
        project = store.create_project(store.channel_id(self.channel), "Undo keeps library")
        pid = project["id"]
        store.apply_action(pid, "add_clip", {"layer_id": "layer-1", "kind": "text", "text": "One", "start": 0, "duration": 1})
        source = Path(self.tmp.name) / "late-import.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono", "-t", "0.5", str(source)], check=True) if shutil.which("ffmpeg") else source.write_bytes(b"RIFF")
        asset = store.import_asset_file(store.load_project(pid), source)
        store.apply_action(pid, "undo", {})
        self.assertIn(asset["id"], {item["id"] for item in store.load_project(pid)["assets"]})

    def test_library_lists_an_imported_episode_file_once(self):
        project = store.create_project(store.channel_id(self.channel), "Voice listed once")
        episode = Path(project["episode_path"]); episode.mkdir(parents=True, exist_ok=True)
        voice = episode / "voice.wav"
        voice.write_bytes(b"RIFF" + b"\0" * 64)
        copy = store.import_asset_file(project, voice)
        listed = [asset for asset in store.discover_assets(store.load_project(project["id"])) if asset["name"] == "voice.wav"]
        self.assertEqual([asset["id"] for asset in listed], [copy["id"]])
        # The original stays listed when the timeline uses it rather than the copy.
        original = store.asset_record(voice, project["id"], "episode")
        latest = store.load_project(project["id"])
        latest["tracks"][0]["clips"].append({"id": "c1", "kind": "audio", "asset_id": original["id"], "start": 0, "duration": 1})
        store.save_project(latest)
        self.assertIn(original["id"], {asset["id"] for asset in store.discover_assets(store.load_project(project["id"]))})

    def test_atomic_batch_is_one_undo_and_invalid_batch_preserves_project(self):
        project = store.create_project(store.channel_id(self.channel), "Batch montage")
        pid = project["id"]
        path = "/api/projects/" + pid + "/actions"
        edits = [{"type":"add_clip", "payload":{"layer_id":"layer-1", "kind":"text", "text":"First", "start":0, "duration":1}},
                 {"type":"add_clip", "payload":{"layer_id":"layer-1", "kind":"text", "text":"Second", "start":1, "duration":1}}]
        code, result = self.request(path, "POST", {"type":"batch", "payload":{"actions":edits}, "expected_revision":0})
        self.assertEqual(code, 200)
        self.assertEqual(result["project"]["revision"], 1)
        self.assertEqual(sum(len(t["clips"]) for t in result["project"]["tracks"]), 2)
        before = store.project_path(pid).read_bytes()
        code, _ = self.request(path, "POST", {"type":"batch", "payload":{"actions":[edits[0],{"type":"unknown"}]}, "expected_revision":1})
        self.assertEqual(code, 400)
        self.assertEqual(store.project_path(pid).read_bytes(), before)
        code, result = self.request(path, "POST", {"type":"undo", "expected_revision":1})
        self.assertEqual(code, 200)
        self.assertFalse(any(t["clips"] for t in result["project"]["tracks"]))
        code, _ = self.request(path, "POST", {"type":"batch", "payload":{"actions":edits}, "expected_revision":1})
        self.assertEqual(code, 409)

    def test_animated_channel_waits_for_voice_instead_of_splitting_the_script(self):
        import hashlib
        import analysis_jobs
        channel = store.YOUTUBE_ROOT / "Animated Test"
        channel.mkdir(exist_ok=True)
        (channel / "video-plan.json").write_text(json.dumps({"channel_kind": "animated", "weights": {"razgon_2d": 100}}))
        cid = store.channel_id(channel)
        episode = channel / "05 Frozen"
        episode.mkdir(exist_ok=True)
        script = "First animated sentence. Second animated sentence.\n"
        (episode / "Сценарий.txt").write_text(script, encoding="utf-8")
        # A draft cut from the script before this rule is moved away, not kept as the plan.
        project = store.create_project(cid, episode.name, str(episode))
        draft = planner.build_plan(script, store.validate_settings({"weights": {"razgon_2d": 100}}), channel.name, None, None, None)
        store.attach_plan(project["id"], draft)
        (episode / "План видео.json").write_text(json.dumps(draft))
        result = store.generate_project_plan(cid, episode.name, str(episode), script_path=str(episode / "Сценарий.txt"))
        self.assertTrue(result["awaiting_voice"])
        self.assertIsNone(result["plan"])
        self.assertEqual(result["project"]["id"], project["id"])
        self.assertIsNone(store.load_project_plan(project["id"]))
        self.assertFalse((episode / "План видео.json").exists())
        self.assertTrue(list((store.project_dir(project["id"]) / "plan-history").glob("*План видео.json")))
        saved = store.load_project(project["id"])["voice_script"]
        self.assertEqual(saved["text"], script)
        self.assertEqual(saved["sha256"], hashlib.sha256(script.encode()).hexdigest())
        # The voice then brings the author's script, and real timings build the plan as usual.
        captured = {}
        with patch.object(analysis_jobs, "worker", side_effect=lambda job, text, save: captured.update(script=text, source=job["script_from"])), \
             patch.object(store, "resolve_asset", return_value={"kind": "audio", "name": "voice.wav"}):
            analysis_jobs.start(store.load_project(project["id"]), "a" * 20, export_queue.save_job, export_queue.load_job)
        for _ in range(100):
            if captured:
                break
            time.sleep(.01)
        self.assertEqual(captured, {"script": script, "source": "project"})
        timings = {"duration": 3.0, "sentences": [{"text": "First animated sentence.", "start": .1, "end": 1.2}, {"text": "Second animated sentence.", "start": 1.4, "end": 2.8}]}
        synced = store.generate_project_plan(cid, episode.name, str(episode), project_id=project["id"], script=script, timings=timings)
        self.assertEqual(synced["plan"]["timing"]["status"], "audio_synced")
        # A plan that already follows the voice is never replaced by a script-only call.
        with self.assertRaises(store.StudioError):
            store.generate_project_plan(cid, episode.name, str(episode), script=script)

    def test_background_speech_analysis_applies_only_complete_matches(self):
        import narration_ending   # the old fixed silence: none before, 1.5 s after
        for name, value in (("LEAD", (0., 0.)), ("ENDING", (1.5, 1.5))):
            pinned = patch.object(narration_ending, name, value); pinned.start(); self.addCleanup(pinned.stop)
        cid = store.channel_id(self.channel)
        project = store.create_project(cid, "Speech analysis")
        pid = project["id"]
        script = "First complete sentence. Second complete sentence."
        waiting = store.generate_project_plan(cid, project["name"], project["episode_path"], project_id=pid, script=script)
        self.assertTrue(waiting["awaiting_voice"])            # no plan from the script alone: it waits for the voice
        self.assertIsNone(store.load_project_plan(pid))
        Path(project["episode_path"]).mkdir(parents=True, exist_ok=True)
        source = Path(project["episode_path"]) / "narration.wav"
        with wave.open(str(source), "wb") as audio:
            audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(8000); audio.writeframes(b"\0\0" * 16000)
        original = source.read_bytes()
        asset = store.asset_record(source, pid)
        words = [{"text": text, "start": index * .2, "end": index * .2 + .15, "probability": .99} for index, text in enumerate(speech.tokens(script))]
        with patch.object(speech, "transcribe", return_value=(words, {"engine": "test", "model": "fixture", "local": True})):
            code, result = self.request("/api/projects/" + pid + "/plan/analyze", "POST", {"asset_id": asset["id"]})
            self.assertEqual(code, 202)
            for _ in range(100):
                code, analysis = self.request("/api/projects/" + pid + "/analysis")
                if analysis["job"]["status"] == "failed": break
                if analysis["job"]["status"] == "complete" and (pid, "voice") in self.director_starts: break
                time.sleep(.02)
        self.assertEqual(analysis["job"]["status"], "complete", analysis["job"].get("error"))
        self.assertTrue(analysis["report"]["applied"])
        self.assertIn((pid, "voice"), self.director_starts)   # the director makes the frames on every channel
        self.assertEqual(analysis["report"]["word_match_percent"], 100)
        self.assertTrue(store.plan_readiness(store.load_project(pid))["plan_ready"])
        self.assertFalse(store.plan_readiness(store.load_project(pid))["export_ready"])
        self.assertEqual(source.read_bytes(), original)
        clips = [clip for track in store.load_project(pid)["tracks"] for clip in track["clips"]]
        self.assertEqual([clip["kind"] for clip in clips], ["audio"])
        prepared = store.resolve_asset(store.load_project(pid), clips[0]["asset_id"])
        self.assertNotEqual(prepared["id"], asset["id"])
        self.assertEqual(prepared["narration_ending"]["seconds"], 1.5)
        self.assertAlmostEqual(clips[0]["duration"], 3.5, places=3)
        self.assertEqual(analysis["report"]["audio"]["asset_id"], prepared["id"])
        before = store.load_project_plan(pid)
        self.assertAlmostEqual(before["timing"]["audio"]["duration"], 3.5, places=3)
        self.assertAlmostEqual(before["frames"][-1]["end"], 3.5, places=3)
        with patch.object(speech, "transcribe", return_value=(words[:-1], {"engine": "test", "model": "fixture", "local": True})):
            self.request("/api/projects/" + pid + "/plan/analyze", "POST", {"asset_id": asset["id"]})
            for _ in range(100):
                _, analysis = self.request("/api/projects/" + pid + "/analysis")
                if analysis["job"]["status"] in {"complete", "failed"}: break
                time.sleep(.02)
        self.assertEqual(analysis["report"]["status"], "needs_review")
        self.assertFalse(analysis["report"]["applied"])
        self.assertEqual(store.load_project_plan(pid), before)

    def test_a_voice_without_a_script_becomes_the_plan(self):
        cid = store.channel_id(self.channel)
        project = store.create_project(cid, "Voice only")
        pid = project["id"]
        Path(project["episode_path"]).mkdir(parents=True, exist_ok=True)
        source = Path(project["episode_path"]) / "voice.wav"
        with wave.open(str(source), "wb") as audio:
            audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(8000); audio.writeframes(b"\0\0" * 16000)
        asset = store.asset_record(source, pid)
        heard = ["Hello", "there,", "friend.", "Second", "sentence", "here."]
        words = [{"text": text, "start": index * .3, "end": index * .3 + .25, "probability": .9} for index, text in enumerate(heard)]
        with patch.object(speech, "transcribe", return_value=(words, {"engine": "test", "model": "fixture", "local": True})):
            code, _ = self.request("/api/projects/" + pid + "/plan/analyze", "POST", {"asset_id": asset["id"]})
            self.assertEqual(code, 202)
            for _ in range(100):
                _, analysis = self.request("/api/projects/" + pid + "/analysis")
                if analysis["job"]["status"] in {"complete", "failed"}: break
                time.sleep(.02)
        self.assertEqual(analysis["job"]["status"], "complete", analysis["job"].get("error"))
        self.assertEqual(analysis["report"]["script_from"], "audio")
        self.assertTrue(analysis["report"]["applied"])
        plan = store.load_project_plan(pid)
        self.assertEqual(plan["script"], "Hello there, friend. Second sentence here.")
        self.assertTrue(store.plan_readiness(store.load_project(pid))["plan_ready"])

    def test_director_frames_survive_a_rebuild_and_start_production(self):
        cid = store.channel_id(self.channel)
        project = store.create_project(cid, "Director frames")
        pid = project["id"]
        script = "First sentence here. Second sentence here. Third sentence here. Fourth sentence here."
        sentences = [{"text": text, "start": index * 2.0, "end": index * 2.0 + 1.5}
                     for index, text in enumerate(["First sentence here.", "Second sentence here.", "Third sentence here.", "Fourth sentence here."])]
        timings = {"duration": 8.0, "sentences": sentences}
        store.generate_project_plan(cid, project["name"], project["episode_path"], project_id=pid, script=script, timings=timings)
        with patch.object(store, "project_animated", return_value=True):   # an animated film waits for its director
            code, result = self.request("/api/projects/" + pid + "/production-request", "POST", {"frames": 1})
        self.assertEqual(code, 400)
        plan = store.load_project_plan(pid)
        texts = [text for frame in plan["frames"] for text in frame["sentences"]]
        rows = [item for frame in plan["frames"] for item in frame["sentence_timings"]]
        groups = [texts[:3], texts[3:]]
        times = planner.aligned_times(groups, rows, 8.0)
        frames = [{"number": n, "start": a, "end": b, "sentences": g, "format": "razgon_2d", "episode": "E%02d" % n,
                   "sentence_timings": rows[:3] if n == 1 else rows[3:]} for n, (g, (a, b)) in enumerate(zip(groups, times), 1)]
        store.attach_plan(pid, dict(plan, frames=frames, frame_source=planner.DIRECTOR_FRAME_SOURCE))
        shifted = {"duration": 8.0, "sentences": [dict(item, start=item["start"] + .1, end=item["end"] + .1) for item in sentences]}
        store.generate_project_plan(cid, project["name"], project["episode_path"], project_id=pid, script=script, timings=shifted)
        rebuilt = store.load_project_plan(pid)
        self.assertEqual(rebuilt["frame_source"], planner.DIRECTOR_FRAME_SOURCE)
        self.assertEqual([len(frame["sentences"]) for frame in rebuilt["frames"]], [3, 1])
        self.assertEqual(rebuilt["frames"][1]["episode"], "E02")
        self.assertAlmostEqual(rebuilt["frames"][1]["sentence_timings"][0]["start"], 6.1)
        self.assertEqual(len(json.loads((store.project_dir(pid) / "imported-plan.json").read_text())["frames"]), 2)
        code, result = self.request("/api/projects/" + pid + "/production-request", "POST", {"frames": 3})
        self.assertEqual(code, 400)
        import frame_progress
        with patch.object(frame_progress, "drawn", return_value=[1]), patch.object(store, "project_animated", return_value=True):   # frame 1 is already drawn as code
            code, result = self.request("/api/projects/" + pid + "/production-request", "POST", {"frames": 1})
        self.assertEqual(code, 409)
        self.assertIn("«Експорт MP4»", result["error"])
        with patch.object(app.production, "start") as start:   # the agent itself is not started from a test
            code, result = self.request("/api/projects/" + pid + "/production-request", "POST", {"frames": 1})
        start.assert_called_once_with(pid)
        self.assertEqual(code, 200)
        self.assertEqual(result["project"]["production_request"]["frames"], 1)
        self.assertEqual(result["project"]["production_request"]["end"], rebuilt["frames"][0]["end"])
        mirrored = json.loads((store.project_dir(pid) / "production-request.json").read_text())
        self.assertEqual(mirrored["status"], "requested")
        self.assertFalse((Path(project["episode_path"]) / "Запит на створення.json").exists())
        self.assertFalse((Path(project["episode_path"]) / "План видео.json").exists())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is needed for video audio extraction")
    def test_video_analysis_reuses_extracted_audio_without_duplicate_assets(self):
        cid = store.channel_id(self.channel)
        project = store.create_project(cid, "Video speech analysis")
        pid = project["id"]
        script = "First complete sentence. Second complete sentence."
        store.generate_project_plan(cid, project["name"], project["episode_path"], project_id=pid, script=script)
        source = Path(self.tmp.name) / "video-voice.wav"
        with wave.open(str(source), "wb") as audio:
            audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(8000); audio.writeframes(b"\0\0" * 16000)
        video = Path(self.tmp.name) / "voice-video.mp4"
        subprocess.run([shutil.which("ffmpeg"), "-nostdin", "-hide_banner", "-loglevel", "error", "-i", str(source), "-f", "lavfi", "-i", "color=c=black:s=64x64:r=8", "-c:v", "libx264", "-c:a", "aac", "-shortest", "-y", str(video)], check=True, capture_output=True)
        asset = store.import_asset_file(store.load_project(pid), video)
        words = [{"text": text, "start": index * .2, "end": index * .2 + .15, "probability": .99} for index, text in enumerate(speech.tokens(script))]
        results = []
        with patch.object(speech, "transcribe", return_value=(words, {"engine": "test", "model": "fixture", "local": True})):
            for _ in range(2):
                code, result = self.request("/api/projects/" + pid + "/plan/analyze", "POST", {"asset_id": asset["id"]})
                self.assertEqual(code, 202)
                for _ in range(200):
                    _, analysis = self.request("/api/projects/" + pid + "/analysis")
                    if analysis["job"]["status"] in {"complete", "failed"}: break
                    time.sleep(.02)
                self.assertEqual(analysis["job"]["status"], "complete", analysis["job"].get("error"))
                self.assertTrue(analysis["report"]["applied"])
                results.append(analysis["report"]["audio"]["asset_id"])
        self.assertEqual(results[0], results[1])
        self.assertEqual(sum(asset["kind"] == "audio" for asset in store.discover_assets(store.load_project(pid))), 1)

    def test_voice_copy_with_the_same_bytes_unlocks_export(self):
        # timings attached by a file path name the audio by an id the project never got (GORBUNOV-23, 31 October 2026):
        # the timeline's copy of the same recording is the voice, another recording of the same length is not
        cid = store.channel_id(self.channel)
        project = store.create_project(cid, "Voice copy")
        pid = project["id"]
        script = "First complete sentence about a simple subject. Second complete sentence about another simple subject."
        phrases = [{"text": text, "start": start, "end": end} for text, start, end in zip(store.planner.split_sentences(script), [.1, 1.1], [.8, 1.8])]
        status, _ = self.request("/api/projects/" + pid + "/plan/generate", "POST", {"script": script, "timings": {"duration": 2, "sentences": phrases}})
        self.assertEqual(status, 200)
        episode = Path(project["episode_path"])
        for name, sample in (("voice.wav", b"\1\0"), ("copy.wav", b"\1\0"), ("other.wav", b"\2\0")):
            with wave.open(str(episode / name), "wb") as audio:
                audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(8000); audio.writeframes(sample * 16000)
        plan = store.load_project_plan(pid)
        plan["timing"]["audio"] = {"asset_id": store.asset_record(episode / "voice.wav", "pending")["id"], "duration": 2,
                                   "sha256": store.audio_fingerprint(episode / "voice.wav")}
        project = store.load_project(pid)
        for name, ready in (("other.wav", False), ("copy.wav", True)):
            asset = store.asset_record(episode / name, pid)
            project = store.apply_action(pid, "add_clip", {"layer_id": project["tracks"][0]["id"], "kind": "audio", "asset_id": asset["id"], "start": 0, "duration": 2})
            self.assertEqual(store.plan_readiness(project, plan)["export_ready"], ready, name)

    def test_draft_export_is_blocked_and_timing_file_unlocks_only_montage(self):
        cid = store.channel_id(self.channel)
        project = store.create_project(cid, "Timing file workflow")
        pid = project["id"]
        script = "First complete sentence about a simple subject. Second complete sentence about another simple subject."
        endpoint = "/api/projects/" + pid + "/plan/generate"
        status, result = self.request(endpoint, "POST", {"script": script, "duration": 2})
        self.assertEqual(status, 200)
        self.assertFalse(result["project"]["production"]["plan_ready"])
        status, _ = self.request("/api/projects/" + pid + "/export", "POST", {"confirm_export": True})
        self.assertEqual(status, 409)
        phrases = [{"text": text, "start": start, "end": end} for text, start, end in zip(store.planner.split_sentences(script), [.1, 1.1], [.8, 1.8])]
        timings = {"duration": 2, "sentences": phrases}
        status, result = self.request(endpoint, "POST", {"script": script, "timings": timings})
        self.assertEqual(status, 200)
        self.assertTrue(result["project"]["production"]["plan_ready"])
        self.assertFalse(result["project"]["production"]["export_ready"])
        self.assertEqual(result["plan"]["frames"][0]["end"], 1.1)
        self.assertFalse(any(track["clips"] for track in result["project"]["tracks"]))
        with self.assertRaises(store.StudioError):
            export_queue.start_export(store.load_project(pid), True)
        status, _ = self.request(endpoint, "POST", {"script": script, "timings": {"duration": 2, "sentences": phrases[:1]}})
        self.assertEqual(status, 400)
        self.assertEqual(store.load_project_plan(pid)["timing"]["status"], "audio_synced")
        source = Path(project["episode_path"]) / "voice.wav"
        with wave.open(str(source), "wb") as audio:
            audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(8000); audio.writeframes(b"\0\0" * 16000)
        asset = store.asset_record(source, pid)
        project = store.apply_action(pid, "add_clip", {"layer_id": project["tracks"][0]["id"], "kind": "audio", "asset_id": asset["id"], "start": 0, "duration": 2})
        self.assertTrue(store.plan_readiness(project)["export_ready"])
        clip = project["tracks"][0]["clips"][0]
        project = store.apply_action(pid, "set_clip_volume", {"clip_id": clip["id"], "volume": 0})
        self.assertFalse(store.plan_readiness(project)["export_ready"])
        project = store.apply_action(pid, "set_clip_volume", {"clip_id": clip["id"], "volume": 1})
        # a voice on a muted layer plays nothing in the film
        muted = store.load_project(pid); muted["tracks"][0]["muted"] = True
        self.assertFalse(store.plan_readiness(muted)["export_ready"])
        self.assertIn("вимкнено", store.plan_readiness(muted)["reason"])
        # a second piece of the voice would play twice
        project = store.apply_action(pid, "add_clip", {"layer_id": project["tracks"][0]["id"], "kind": "audio", "asset_id": asset["id"], "start": 0, "duration": 1})
        self.assertFalse(store.plan_readiness(project)["export_ready"])
        self.assertIn("двічі", store.plan_readiness(project)["reason"])
        project = store.apply_action(pid, "undo", {})
        # A plan that follows the voice takes no new script without a voice: another text means another voice.
        status, _ = self.request(endpoint, "POST", {"script": "A changed complete sentence about a simple subject."})
        self.assertEqual(status, 409)
        self.assertTrue(store.plan_readiness(store.load_project(pid))["plan_ready"])
        self.assertEqual(len(store.load_project(pid)["tracks"][0]["clips"]), 1)
        script_file = Path(project["episode_path"]) / "script.txt"
        script_file.write_text(script)
        timing_file = Path(project["episode_path"]) / "phrases.json"
        timing_file.write_text(json.dumps(timings))
        tool = BACKEND.parent / "tools" / "video_plan.py"
        run = subprocess.run([sys.executable, str(tool), "--channel", str(self.channel), "--script", str(script_file), "--timings", str(timing_file), "--studio-url", self.base_url], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout)["timing_basis"], "audio_alignment")
        self.assertTrue(store.plan_readiness(store.load_project(pid))["plan_ready"])

    def test_project_proportions_are_isolated_and_can_return_to_channel_defaults(self):
        cid = store.channel_id(self.channel)
        original = (store.channel_settings_path(self.channel)).read_bytes()
        project = store.create_project(cid, "Project proportions")
        endpoint = "/api/projects/" + project["id"] + "/plan/generate"
        script = "First complete sentence about a simple subject."
        # a plan comes only with the voice: these requests carry its timings
        timed = {"script": script, "timings": {"duration": 2, "sentences": [{"text": script, "start": .1, "end": 1.8}]}}
        status, result = self.request(endpoint, "POST", {**timed, "weights": {"text": 100}})
        self.assertEqual(status, 200)
        self.assertEqual(result["plan"]["settings_scope"], "project")
        self.assertEqual(result["plan"]["frames"][0]["format"], "text")
        self.assertTrue(all(frame["format"] == "text" for frame in result["plan"]["frames"][1:]))
        self.assertEqual((store.channel_settings_path(self.channel)).read_bytes(), original)
        self.assertTrue(store.plan_settings_match(project["id"], result["plan"]))
        status, result = self.request(endpoint, "POST", timed)
        self.assertEqual(result["project"]["plan_weights"], {"text": 100})
        status, result = self.request(endpoint, "POST", {**timed, "use_channel_weights": True})
        self.assertEqual(status, 200)
        self.assertNotIn("plan_weights", result["project"])
        self.assertEqual(result["plan"]["settings_snapshot"]["weights"], store.read_json(store.channel_settings_path(self.channel))["weights"])
        self.assertTrue(store.plan_settings_match(project["id"], result["plan"]))

    def test_health_channels_project_actions_and_undo(self):
        status, health = self.request("/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(health["service"], "multibot-video-studio")
        status, channels = self.request("/api/channels")
        self.assertEqual(status, 200)
        channel_id = store.channel_id(self.channel)
        self.assertIn(channel_id, {item["id"] for item in channels["channels"]})
        status, result = self.request("/api/projects", "POST", {"channel_id": channel_id, "name": "Episode 1"})
        self.assertEqual(status, 201)
        project = result["project"]
        self.assertEqual(project["revision"], 0)
        self.assertFalse(project["can_undo"])
        self.assertFalse(project["can_redo"])
        self.assertEqual(project["schema_version"], 2)
        self.assertEqual(len(project["tracks"]), 1)
        self.assertEqual(project["tracks"][0]["type"], "universal")
        self.assertFalse(project["tracks"][0]["clips"])
        project_id = project["id"]
        status, refusal = self.request("/api/projects/%s/export" % project_id, "POST", {"confirm_export": False})
        self.assertEqual(status, 400)
        self.assertIn("експорт", refusal["error"])
        plan_dir = self.channel / "Episode 1"
        plan_dir.mkdir(exist_ok=True)
        plan_path = plan_dir / "План видео.json"
        plan_path.write_text(json.dumps({"frames": [
            {"number": 1, "start": 0, "end": 8, "sentences": ["First."], "format": "generated_video"},
            {"number": 2, "start": 8, "end": 14, "sentences": ["Second."], "format": "stock_photo"},
        ]}))
        status, result = self.request("/api/projects/import", "POST", {"channel_id": channel_id, "plan_path": str(plan_path)})
        self.assertEqual(status, 201)
        imported = result["project"]
        self.assertFalse(any(track["clips"] for track in imported["tracks"]))
        self.assertFalse(imported["production"]["plan_ready"])
        # Independent editing fixture; importing a draft must not create clips.
        imported["tracks"] = [{"id": "edit-" + str(i), "name": "Шар " + str(i + 1), "type": "universal", "z_index": i, "clips": [{"id": "text-" + str(i), "kind": "text", "text": text, "title": text, "start": start, "duration": duration, "trim_start": 0, "volume": 1}]} for i, (text, start, duration) in enumerate([("First.", 0, 8), ("Second.", 8, 6)])]
        imported["revision"] = 0
        store.save_project(imported)
        self.assertEqual(len(imported["tracks"]), 2)
        self.assertTrue(all(layer["type"] == "universal" and len(layer["clips"]) == 1 for layer in imported["tracks"]))
        sid = imported["tracks"][0]["clips"][0]["id"]
        pid = imported["id"]
        status, result = self.request("/api/projects/%s/actions" % pid, "POST", {"type": "split_clip", "payload": {"clip_id": sid, "at": 4}, "expected_revision": 0})
        self.assertEqual(status, 200)
        self.assertEqual(len(result["project"]["tracks"]), 3)
        self.assertAlmostEqual(result["project"]["duration"], 14)
        self.assertEqual(result["project"]["revision"], 1)
        self.assertTrue(result["project"]["can_undo"])
        self.assertFalse(result["project"]["can_redo"])
        status, conflict = self.request("/api/projects/%s/actions" % pid, "POST", {"type": "undo", "payload": {}, "expected_revision": 0})
        self.assertEqual(status, 409)
        status, result = self.request("/api/projects/%s/actions" % pid, "POST", {"type": "undo", "payload": {}, "expected_revision": 1})
        self.assertEqual(status, 200)
        self.assertEqual(len(result["project"]["tracks"]), 2)
        self.assertEqual(result["project"]["revision"], 2)
        self.assertFalse(result["project"]["can_undo"])
        self.assertTrue(result["project"]["can_redo"])
        status, result = self.request("/api/projects/import/data", "POST", {"channel_id": channel_id, "name": "Browser Plan", "plan": {"frames": [{"start": 0, "end": 2, "sentences": ["Browser import."], "format": "text"}]}})
        self.assertEqual(status, 201)
        self.assertFalse(any(track["clips"] for track in result["project"]["tracks"]))
        self.assertTrue(Path(result["project"]["plan_source"]).is_file())

    def test_studio_generates_with_latest_saved_settings_and_preserves_montage(self):
        cid = store.channel_id(self.channel)
        original = store.read_json(store.channel_settings_path(self.channel))
        self.addCleanup(lambda: store.atomic_json(store.channel_settings_path(self.channel), original))
        episode = self.channel / "Studio generated"
        episode.mkdir(exist_ok=True)
        script = episode / "script.txt"
        script.write_text("First complete longer sentence about cinnamon. Second complete longer sentence about dinner.")
        settings = {"weights": {"text": 100}, "first_clip_seconds": 0, "max_sentences_per_scene": 3}
        status, _ = self.request("/api/channels/" + cid, "PATCH", {"settings": settings})
        self.assertEqual(status, 200)
        # a plan comes only with the voice: the requests carry its timings
        sentences = store.planner.split_sentences(script.read_text())
        voice = {"duration": 2, "sentences": [{"text": text, "start": start, "end": end} for text, start, end in zip(sentences, [.1, 1.1], [1.0, 1.9])]}
        (episode / "timings.json").write_text(json.dumps(voice))
        payload = {"channel_id": cid, "name": episode.name, "episode_path": str(episode), "script_path": str(script), "timings": voice}
        status, result = self.request("/api/projects/generate-plan", "POST", payload)
        self.assertEqual(status, 200)
        pid = result["project"]["id"]
        self.assertTrue(result["settings_match"])
        self.assertEqual(result["plan"]["generator"], "multibot-video-studio")
        self.assertEqual(result["plan"]["frames"][0]["format"], "text")
        self.assertTrue(all(frame["format"] == "text" for frame in result["plan"]["frames"][1:]))
        self.assertEqual(result["plan"]["settings_snapshot"]["weights"], {"text": 100})
        self.assertEqual(store.read_json(Path(result["plan"]["report"]["json"])), store.load_project_plan(pid))
        montage = store.load_project(pid)["tracks"]
        self.request("/api/channels/" + cid, "PATCH", {"settings": {"weights": {"generated_photo": 100}}})
        status, stale = self.request("/api/projects/" + pid + "/plan")
        self.assertFalse(stale["settings_match"])
        status, updated = self.request("/api/projects/" + pid + "/plan/generate", "POST", {"script": script.read_text(), "timings": voice})
        self.assertEqual(status, 200)
        self.assertEqual(updated["project"]["id"], pid)
        self.assertEqual(updated["plan"]["frames"][0]["format"], "generated_photo")
        self.assertTrue(all(frame["format"] == "generated_photo" for frame in updated["plan"]["frames"][1:]))
        self.assertEqual(store.load_project(pid)["tracks"], montage)
        self.assertTrue(list((store.project_dir(pid) / "plan-history").glob("*.json")))
        status, _ = self.request("/api/projects/generate-plan", "POST", {**payload, "settings": {"weights": {"text": 100}}})
        self.assertEqual(status, 400)
        status, _ = self.request("/api/projects/generate-plan", "POST", {**payload, "script_path": str(self.channel / "outside.txt")})
        self.assertEqual(status, 400)
        tool = BACKEND.parent / "tools" / "video_plan.py"
        run = subprocess.run([sys.executable, str(tool), "--channel", str(self.channel), "--script", str(script), "--timings", str(episode / "timings.json"),
                              "--studio-url", self.base_url], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout)["project_id"], pid)
        self.assertEqual(store.load_project_plan(pid)["settings_snapshot"]["weights"], {"generated_photo": 100})

    def test_attaching_timings_writes_digit_script_and_keeps_spoken_original(self):
        cid = store.channel_id(self.channel)
        episode = self.channel / "Post Whisper numbers"
        episode.mkdir(exist_ok=True)
        script = "Насыпьте восемь граммов. Затем двадцать один грамм."
        source_path = episode / "Сценарий.txt"
        source_path.write_text(script, encoding="utf-8")
        payload = {"channel_id": cid, "name": episode.name, "episode_path": str(episode), "script_path": str(source_path),
                   "timings": {"duration": 3, "sentences": [{"text":"Насыпьте 8 граммов.","start":0,"end":1}, {"text":"Затем 21 грамм.","start":1.3,"end":2.8}]}}
        status, result = self.request("/api/projects/generate-plan", "POST", payload)
        self.assertEqual(status, 200)
        plan = result["plan"]
        self.assertEqual(plan["number_format"], "digits_after_whisper")
        self.assertEqual(source_path.read_text(), "Насыпьте 8 граммов. Затем 21 грамм.")
        self.assertEqual(Path(plan["spoken_script_file"]).read_text(), script)
        self.assertEqual(plan["timing"]["sentences"][1]["start"], 1.3)
        status, again = self.request("/api/projects/generate-plan", "POST", payload)
        self.assertEqual(status, 200)
        self.assertEqual(again["project"]["id"], result["project"]["id"])
        self.assertEqual(again["plan"]["spoken_script"], script)
        store.planner.validate_synced_plan(again["plan"], 3)

    def test_attaching_timings_with_numbers_in_words_keeps_the_voiced_text(self):
        # 18 November 2026: with the digits off, saving a recognition failed with KeyError 'spoken_script'
        cid = store.channel_id(self.channel)
        episode = self.channel / "Words stay"
        episode.mkdir(exist_ok=True)
        script = "Насыпьте восемь граммов. Затем двадцать один грамм."
        source_path = episode / "Сценарий.txt"
        source_path.write_text(script, encoding="utf-8")
        payload = {"channel_id": cid, "name": episode.name, "episode_path": str(episode), "script_path": str(source_path),
                   "timings": {"duration": 3, "sentences": [{"text":"Насыпьте восемь граммов.","start":0,"end":1}, {"text":"Затем двадцать один грамм.","start":1.3,"end":2.8}]}}
        with patch.object(store.planner, "DIGITS_AFTER_WHISPER", False):
            status, result = self.request("/api/projects/generate-plan", "POST", payload)
            self.assertEqual(status, 200, result)
            plan = result["plan"]
            self.assertNotIn("number_format", plan)
            self.assertEqual(plan["script"], script)
            self.assertEqual(source_path.read_text(), script)
            store.planner.validate_synced_plan(plan, 3)

    def test_settings_media_range_and_source_safety(self):
        cid = store.channel_id(self.channel)
        status, result = self.request("/api/channels/%s" % cid, "PATCH", {"settings": {"weights": {"stock_video": 20, "stock_photo": 70, "animation": 10}}})
        self.assertEqual(status, 200)
        self.assertEqual(sum(result["channel"]["settings"]["weights"].values()), 100)
        status, result = self.request("/api/channels/%s" % cid, "PATCH", {"settings": {"opening_clip_count": 4}})
        self.assertEqual(status, 200)
        self.assertEqual(len(result["channel"]["settings"]["opening_clip_types"]), 4)
        status, bad = self.request("/api/channels/%s" % cid, "PATCH", {"settings": {"weights": {"stock_photo": 20}}})
        self.assertEqual(status, 400)
        self.assertEqual(sum(store.read_json(store.channel_settings_path(self.channel))["weights"].values()), 100)
        project = store.create_project(cid, "Media Test")
        episode = Path(project["episode_path"])
        episode.mkdir(exist_ok=True)
        media = episode / "test.jpg"
        media.write_bytes(b"0123456789")
        status, result = self.request("/api/projects/%s/assets" % project["id"])
        self.assertEqual(status, 200)
        aid = result["assets"][0]["id"]
        status, data = self.request("/api/projects/%s/assets/%s/file" % (project["id"], aid), headers={"Range": "bytes=2-5"})
        self.assertEqual(status, 206)
        self.assertEqual(data, b"2345")
        uploaded = urllib.request.Request(self.base_url + "/api/projects/%s/assets/upload" % project["id"], data=b"fake-image", method="POST", headers={"Content-Type": "application/octet-stream", "X-File-Name": "browser%20frame.png"})
        with urllib.request.urlopen(uploaded, timeout=5) as response:
            upload_result = json.load(response)
            self.assertEqual(response.status, 201)
        self.assertEqual(upload_result["asset"]["name"], "browser frame.png")
        self.assertEqual(Path(upload_result["asset"]["path"]).read_bytes(), b"fake-image")
        self.assertFalse(store.under(Path(self.tmp.name) / "outside.jpg", episode))

    def test_uploaded_video_reports_duration_and_can_be_added_to_a_layer(self):
        import subprocess, shutil
        if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
            self.skipTest('FFmpeg required')
        project = store.create_project(store.channel_id(self.channel), 'Video upload duration')
        source = Path(self.tmp.name) / 'sample-upload.mp4'
        subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=s=64x64:r=10:d=2','-c:v','libx264','-pix_fmt','yuv420p',str(source)],check=True)
        request = urllib.request.Request(self.base_url + '/api/projects/' + project['id'] + '/assets/upload',data=source.read_bytes(),method='POST',headers={'Content-Type':'application/octet-stream','X-File-Name':'sample-upload.mp4'})
        with urllib.request.urlopen(request) as response:
            uploaded=json.load(response)['asset']
        self.assertAlmostEqual(uploaded['duration'],2,delta=.1)
        layer = next(t for t in store.load_project(project['id'])['tracks'] if t['type']=='universal')
        result = store.apply_action(project['id'],'add_clip',{'layer_id':layer['id'],'kind':'video','asset_id':uploaded['id'],'start':0,'duration':uploaded['duration']})
        self.assertEqual(result['tracks'][0]['clips'][0]['asset_id'],uploaded['id'])

    def test_stream_loop_prepares_and_repeats_on_the_same_layer(self):
        import subprocess, shutil, stream_media
        if not shutil.which('ffmpeg') or not shutil.which('ffprobe'): self.skipTest('FFmpeg required')
        project=store.create_project(store.channel_id(self.channel),'Loop timeline test');pid=project['id']
        source=Path(self.tmp.name)/'timeline-loop-source.mp4'
        subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=s=64x64:r=10:d=3','-f','lavfi','-i','sine=frequency=440:duration=3','-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac',str(source)],check=True)
        asset=store.import_asset_file(project,source);project=store.load_project(pid);layer=next(t for t in project['tracks'] if t['type']=='universal')
        store.apply_action(pid,'add_clip',{'layer_id':layer['id'],'kind':'video','asset_id':asset['id'],'start':0,'duration':3})
        original=store.load_project(pid)['tracks'][0]['clips'][0]
        stream_media.start(pid,'loop',asset['id'],.5,lambda _:None,timeline_clip_id=original['id'])
        for _ in range(200):
            job=stream_media.status(pid)
            if job['status'] in ('done','failed'):break
            time.sleep(.05)
        self.assertEqual(job['status'],'done',job.get('error'))
        clips=store.load_project(pid)['tracks'][0]['clips']
        self.assertEqual(len(clips),2);self.assertEqual(clips[0]['asset_id'],clips[1]['asset_id']);self.assertTrue(all(c.get('stream_looped') for c in clips))
        self.assertAlmostEqual(clips[0]['start']+clips[0]['duration'],clips[1]['start'],delta=.002)
        self.assertTrue(stream_media.probe(Path(store.resolve_asset(store.load_project(pid),clips[0]['asset_id'])['path']))[2])

    def test_audio_loop_uses_the_trimmed_part_and_repeats_on_the_same_layer(self):
        import subprocess, shutil, stream_media, wave, struct
        if not shutil.which('ffmpeg') or not shutil.which('ffprobe'): self.skipTest('FFmpeg required')
        project=store.create_project(store.channel_id(self.channel),'Audio loop test');pid=project['id']
        source=Path(self.tmp.name)/'audio-loop-source.wav'
        subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','sine=frequency=440:duration=2','-f','lavfi','-i','sine=frequency=880:duration=2','-filter_complex','[0:a][1:a]concat=n=2:v=0:a=1[a]','-map','[a]',str(source)],check=True)
        asset=store.import_asset_file(project,source);project=store.load_project(pid);layer=next(t for t in project['tracks'] if t['type']=='universal')
        store.apply_action(pid,'add_clip',{'layer_id':layer['id'],'kind':'audio','asset_id':asset['id'],'start':1,'trim_start':2,'duration':2})
        clip=store.load_project(pid)['tracks'][0]['clips'][0]
        stream_media.start(pid,'audio_loop',asset['id'],.25,lambda _:None,timeline_clip_id=clip['id'])
        for _ in range(200):
            job=stream_media.status(pid)
            if job['status'] in ('done','failed'):break
            time.sleep(.05)
        self.assertEqual(job['status'],'done',job.get('error'))
        project=store.load_project(pid);clips=project['tracks'][0]['clips'];self.assertEqual(len(clips),2)
        self.assertAlmostEqual(clips[0]['start'],1,delta=.001);self.assertAlmostEqual(clips[0]['duration'],1.75,delta=.03)
        output=Path(store.resolve_asset(project,clips[0]['asset_id'])['path'])
        with wave.open(str(output)) as audio:
            rate=audio.getframerate();data=audio.readframes(rate//2);samples=struct.unpack('<'+'h'*(len(data)//2),data)
        crossings=sum(a<0<=b for a,b in zip(samples,samples[1:]));self.assertGreater(crossings,350)

    def test_fill_loop_repeats_video_to_the_end_of_music_and_can_undo(self):
        project=store.create_project(store.channel_id(self.channel),'Fill loop test');pid=project['id'];layer=project['tracks'][0]
        asset=store.import_asset_file(project,Path(self.tmp.name)/'fill-source.mp4') if (Path(self.tmp.name)/'fill-source.mp4').exists() else None
        if asset is None:
            import subprocess
            source=Path(self.tmp.name)/'fill-source.mp4'
            subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=s=64x64:r=10:d=2','-c:v','libx264','-pix_fmt','yuv420p',str(source)],check=True)
            asset=store.import_asset_file(project,source)
        store.apply_action(pid,'add_clip',{'layer_id':layer['id'],'kind':'video','asset_id':asset['id'],'start':0,'duration':2})
        clip=store.load_project(pid)['tracks'][0]['clips'][0]
        store.apply_action(pid,'repeat_clip',{'clip_id':clip['id'],'asset_id':asset['id'],'period':2,'duration':4,'stream_looped':True})
        store.apply_action(pid,'add_layer',{'name':'Музика'})
        p=store.load_project(pid);music=p['tracks'][-1];sound=Path(self.tmp.name)/'fill-source.wav'
        import subprocess
        subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','sine=frequency=440:duration=9.5',str(sound)],check=True)
        audio=store.import_asset_file(p,sound);store.apply_action(pid,'add_clip',{'layer_id':music['id'],'kind':'audio','asset_id':audio['id'],'start':0,'duration':9.5})
        updated=store.apply_action(pid,'fill_loop',{'layer_id':layer['id']});clips=next(t for t in updated['tracks'] if t['id']==layer['id'])['clips']
        self.assertEqual(len(clips),5);self.assertAlmostEqual(clips[-1]['start']+clips[-1]['duration'],9.5,delta=.001)
        restored=store.apply_action(pid,'undo',{});self.assertEqual(len(next(t for t in restored['tracks'] if t['id']==layer['id'])['clips']),2)

    def test_fill_loop_fits_repeats_without_short_tail(self):
        import subprocess, stream_media
        project=store.create_project(store.channel_id(self.channel),'Fitted fill');pid=project['id'];layer=project['tracks'][0]
        source=Path(self.tmp.name)/'fitted.mp4'
        subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=s=64x64:r=25:d=2','-f','lavfi','-i','sine=frequency=440:duration=2','-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac',str(source)],check=True)
        asset=store.import_asset_file(project,source)
        store.apply_action(pid,'add_clip',{'layer_id':layer['id'],'kind':'video','asset_id':asset['id'],'start':0,'duration':2})
        clip=store.load_project(pid)['tracks'][0]['clips'][0]
        store.apply_action(pid,'repeat_clip',{'clip_id':clip['id'],'asset_id':asset['id'],'period':2,'duration':4,'stream_looped':True})
        store.apply_action(pid,'add_layer',{'name':'Музика'});p=store.load_project(pid);music=p['tracks'][-1]
        sound=Path(self.tmp.name)/'fitted.wav';subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','sine=frequency=440:duration=10.1',str(sound)],check=True)
        audio=store.import_asset_file(p,sound);store.apply_action(pid,'add_clip',{'layer_id':music['id'],'kind':'audio','asset_id':audio['id'],'start':0,'duration':10.1})
        stream_media.start(pid,'fill_loop',None,None,lambda _:None,layer_id=layer['id'])
        for _ in range(300):
            job=stream_media.status(pid)
            if job['status'] in ('done','failed'):break
            time.sleep(.05)
        self.assertEqual(job['status'],'done',job.get('error'))
        p=store.load_project(pid);clips=next(t for t in p['tracks'] if t['id']==layer['id'])['clips']
        self.assertEqual(len(clips),5);self.assertAlmostEqual(clips[-1]['start']+clips[-1]['duration'],10.1,delta=.001)
        self.assertTrue(all(abs(c['duration']-2.02)<.002 for c in clips))
        self.assertTrue(stream_media.probe(Path(store.resolve_asset(p,clips[0]['asset_id'])['path']))[2])
        store.apply_action(pid,'undo',{});self.assertEqual(len(next(t for t in store.load_project(pid)['tracks'] if t['id']==layer['id'])['clips']),2)

    def test_upscale_updates_all_repeats_on_the_same_layer_and_undo(self):
        import stream_media
        project=store.create_project(store.channel_id(self.channel),'Upscale repeat');pid=project['id'];layer=project['tracks'][0]
        source=Path(self.tmp.name)/'upscale-loop.mp4'
        subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=s=64x64:r=10:d=2','-f','lavfi','-i','sine=frequency=440:duration=2','-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac',str(source)],check=True)
        asset=store.import_asset_file(project,source)
        store.apply_action(pid,'add_clip',{'layer_id':layer['id'],'kind':'video','asset_id':asset['id'],'start':0,'duration':2})
        clip=store.load_project(pid)['tracks'][0]['clips'][0]
        store.apply_action(pid,'repeat_clip',{'clip_id':clip['id'],'asset_id':asset['id'],'period':2,'duration':6,'stream_looped':True})
        before=copy.deepcopy(store.load_project(pid)['tracks'][0]['clips'])
        def fake_command(cmd,log,pid=None):
            if '%08d.png' in str(cmd[-1]): Path(str(cmd[-1]).replace('%08d','00000001')).write_bytes(b'frame')
            elif cmd[0]==str(stream_media.ENGINE): (Path(cmd[cmd.index('-o')+1])/'00000001.png').write_bytes(b'frame')
            else: shutil.copyfile(source,cmd[-1])
        with patch.object(stream_media,'run_command',side_effect=fake_command):
            stream_media.start(pid,'upscale',asset['id'],None,lambda _:None,layer_id=layer['id'])
            for _ in range(200):
                job=stream_media.status(pid)
                if job['status'] in ('done','failed'):break
                time.sleep(.05)
        self.assertEqual(job['status'],'done',job.get('error'))
        p=store.load_project(pid);clips=p['tracks'][0]['clips'];self.assertEqual(len(clips),3)
        self.assertTrue(all(c['asset_id']==job['result_asset'] for c in clips))
        self.assertEqual([(c['id'],c['start'],c['duration']) for c in clips],[(c['id'],c['start'],c['duration']) for c in before])
        self.assertTrue(Path(store.resolve_asset(p,asset['id'])['path']).is_file())
        store.apply_action(pid,'undo',{});self.assertEqual(store.load_project(pid)['tracks'][0]['clips'],before)

    def test_upscale_pause_stops_and_resumes_process(self):
        import stream_media
        project=store.create_project(store.channel_id(self.channel),'Pause upscale');pid=project['id']
        stream_media.ACTIVE.add(pid)
        job={'id':'pause-test','kind':'upscale','status':'running'};stream_media.save(pid,job)
        output=Path(self.tmp.name)/'pause-progress';log=Path(self.tmp.name)/'pause-log'
        code="import pathlib,time,sys; p=pathlib.Path(sys.argv[1]); [(p.write_text(str(i)),time.sleep(.08)) for i in range(30)]"
        worker=threading.Thread(target=stream_media.run_command,args=([sys.executable,'-c',code,str(output)],log,pid));worker.start()
        try:
            for _ in range(50):
                if output.exists():break
                time.sleep(.02)
            self.assertTrue(output.exists())
            stream_media.control(pid,'pause');time.sleep(.15);paused=output.read_text();time.sleep(.25)
            self.assertEqual(output.read_text(),paused);self.assertTrue(stream_media.status(pid)['paused'])
            stream_media.control(pid,'resume');time.sleep(.25);self.assertNotEqual(output.read_text(),paused)
        finally:
            if pid in stream_media.PAUSED: stream_media.control(pid,'resume')
            worker.join(5);stream_media.ACTIVE.discard(pid)
        self.assertFalse(worker.is_alive())

    def test_layer_contrast_applies_to_every_video_and_can_be_disabled(self):
        project=store.create_project(store.channel_id(self.channel),'Layer contrast');pid=project['id'];layer=project['tracks'][0]
        source=Path(self.tmp.name)/'contrast-source.mp4'
        subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=s=64x64:r=10:d=1','-c:v','libx264','-pix_fmt','yuv420p',str(source)],check=True)
        asset=store.import_asset_file(project,source)
        store.apply_action(pid,'add_clip',{'layer_id':layer['id'],'kind':'video','asset_id':asset['id'],'start':0,'duration':1})
        clip=store.load_project(pid)['tracks'][0]['clips'][0]
        store.apply_action(pid,'repeat_clip',{'clip_id':clip['id'],'asset_id':asset['id'],'period':1,'duration':2,'stream_looped':True})
        project=store.apply_action(pid,'set_layer_contrast',{'layer_id':layer['id'],'enabled':True,'amount':1.3})
        manifest=export_queue.normalize_for_engine(project);clips=manifest['timeline_layers'][0]['clips']
        self.assertTrue(all(c['layer_contrast']==1.3 for c in clips))
        project=store.apply_action(pid,'set_layer_contrast',{'layer_id':layer['id'],'enabled':False})
        self.assertEqual(project['tracks'][0]['contrast_amount'],1.3)
        self.assertTrue(all('layer_contrast' not in c for c in export_queue.normalize_for_engine(project)['timeline_layers'][0]['clips']))
        with self.assertRaises(store.StudioError):store.apply_action(pid,'set_layer_contrast',{'layer_id':layer['id'],'amount':3})
        project=store.apply_action(pid,'set_layer_correction',{'layer_id':layer['id'],'enabled':True,'contrast':1.1,'brightness':.9,'sharpness':.4})
        clips=export_queue.normalize_for_engine(project)['timeline_layers'][0]['clips']
        self.assertTrue(all((c['layer_contrast'],c['layer_brightness'],c['layer_sharpness'])==(1.1,.9,.4) for c in clips))
        project=store.apply_action(pid,'set_layer_correction',{'layer_id':layer['id'],'enabled':False})
        self.assertFalse(any(k in c for c in export_queue.normalize_for_engine(project)['timeline_layers'][0]['clips'] for k in ('layer_contrast','layer_brightness','layer_sharpness')))
        with self.assertRaises(store.StudioError):store.apply_action(pid,'set_layer_correction',{'layer_id':layer['id'],'sharpness':2})
        # the thumbnail's five sliders on the layer (user, 4 December 2026): they take the older correction's place
        project=store.apply_action(pid,'set_layer_correction',{'layer_id':layer['id'],'enabled':True,'contrast':1.1})
        project=store.apply_action(pid,'set_layer_tone',{'layer_id':layer['id'],'enabled':True,'tone':{'brightness':-60,'shadows':20,'sharpness':40}})
        clips=export_queue.normalize_for_engine(project)['timeline_layers'][0]['clips']
        self.assertTrue(all(c['layer_tone']=={'brightness':-60,'shadows':20,'sharpness':40} for c in clips))
        self.assertFalse(any('layer_contrast' in c for c in clips))
        project=store.apply_action(pid,'set_layer_tone',{'layer_id':layer['id'],'tone':{'shadows':0}})
        self.assertEqual(project['tracks'][0]['tone'],{'brightness':-60,'sharpness':40})
        project=store.apply_action(pid,'set_layer_tone',{'layer_id':layer['id'],'enabled':False})
        self.assertFalse(any('layer_tone' in c for c in export_queue.normalize_for_engine(project)['timeline_layers'][0]['clips']))
        for bad in ({'brightness':150},{'sharpness':-5},{'hue':10}):
            with self.assertRaises(store.StudioError):store.apply_action(pid,'set_layer_tone',{'layer_id':layer['id'],'tone':bad})

    def test_create_channel_from_studio(self):
        status, result = self.request("/api/channels/create", "POST", {"name": "New Studio Channel"})
        self.assertEqual(status, 201)
        channel = result["channel"]
        self.assertEqual(channel["name"], "New Studio Channel")
        self.assertEqual(sum(channel["settings"]["weights"].values()), 100)
        self.assertTrue(store.channel_settings_path(store.YOUTUBE_ROOT / "New Studio Channel").is_file())
        self.assertEqual(list((store.YOUTUBE_ROOT / "New Studio Channel").iterdir()), [])
        status, channels = self.request("/api/channels")
        self.assertEqual(status, 200)
        self.assertIn(channel["id"], {item["id"] for item in channels["channels"]})

    def test_channel_motion_is_used_by_new_animation(self):
        cid = store.channel_id(self.channel)
        endpoint = "/api/channels/" + cid
        self.addCleanup(lambda: store.update_channel_settings(cid, {"motion_easing": "ease_in_out"}))
        status, _ = self.request(endpoint, "PATCH", {"settings": {"motion_easing": "ease_out"}})
        self.assertEqual(status, 200)
        status, _ = self.request(endpoint, "PATCH", {"settings": {"motion_easing": "unknown"}})
        self.assertEqual(status, 400)
        project = store.create_project(cid, "Motion defaults")
        project = store.apply_action(project["id"], "add_clip", {"layer_id": project["tracks"][0]["id"], "kind": "animation", "duration": 1, "keyframes": [{"time": 0, "x": .2}, {"time": 1, "x": .8}]})
        self.assertEqual(project["tracks"][0]["clips"][0]["easing"], "ease_out")
        manifest = export_queue.normalize_for_engine(project)
        self.assertEqual(manifest["timeline_layers"][0]["clips"][0]["easing"], "ease_out")

    def test_service_keys_copy_is_explicit_and_keys_stay_out_of_list_and_project_data(self):
        class TestVault:
            def __init__(self):
                self.entries = {}
            def configured(self, service):
                return service in self.entries
            def save(self, service, secret):
                self.entries[service] = secret
            def read(self, service):
                return self.entries.get(service, "")
        fake = TestVault()
        example = "example-test-value-for-vault"
        with patch.object(credentials, "_keychain", fake):
            status, result = self.request("/api/service-keys")
            self.assertEqual(status, 200)
            self.assertEqual({item["id"] for item in result["providers"]}, {"openrouter", "elevenlabs", "fishaudio", "heygen", "youtube", "stream-studio"})
            status, result = self.request("/api/service-keys", "POST", {"provider_id": "youtube", "key": example})
            self.assertEqual(status, 200)
            self.assertEqual(fake.entries["multibot-video-studio-youtube"], example)
            self.assertNotIn(example, json.dumps(result))
            status, result = self.request("/api/service-keys", "POST", {"provider_id": "custom", "name": "Test stock service", "key": example})
            self.assertEqual(status, 200)
            self.assertTrue(result["provider"]["configured"])
            metadata = credentials.metadata_path().read_text()
            self.assertIn("Test stock service", metadata)
            self.assertNotIn(example, metadata)
            status, result = self.request("/api/service-keys")
            self.assertEqual(status, 200)
            self.assertNotIn(example, json.dumps(result))
            self.assertTrue(next(item for item in result["providers"] if item["id"] == "youtube")["configured"])
            status, _ = self.request("/api/service-keys", "POST", {"provider_id": "heygen", "key": "invalid\nvalue"})
            self.assertEqual(status, 400)
            self.assertNotIn("multibot-video-studio-heygen", fake.entries)
            self.assertEqual(self.request("/api/service-keys/copy", "POST", {"provider_id": "youtube"}), (200, {"key": example}))
            custom_id = next(item["id"] for item in result["providers"] if item["name"] == "Test stock service")
            self.assertEqual(self.request("/api/service-keys/copy", "POST", {"provider_id": custom_id}), (200, {"key": example}))
            for provider_id in ("unknown", ["youtube"]):
                self.assertEqual(self.request("/api/service-keys/copy", "POST", {"provider_id": provider_id})[0], 400)
            self.assertEqual(self.request("/api/service-keys/copy", "POST", {"provider_id": "heygen"})[0], 404)
            self.assertEqual(self.request("/api/service-keys/copy", "POST", {"provider_id": "youtube"}, headers={"Origin": "https://outside.example"})[0], 403)
            self.assertEqual(self.request("/api/service-keys/copy")[0], 404)
            with patch.object(fake, "read", side_effect=RuntimeError(example)):
                status, error = self.request("/api/service-keys/copy", "POST", {"provider_id": "youtube"})
                self.assertEqual(status, 503)
                self.assertNotIn(example, json.dumps(error))
            req = urllib.request.Request(self.base_url+"/api/service-keys/copy", data=b'{"provider_id":"youtube"}', headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req) as response:
                self.assertEqual(response.headers['Cache-Control'], 'no-store')
                self.assertEqual(json.load(response), {"key": example})

    def test_project_rename_and_delete_from_the_studio_disk(self):
        cid = store.channel_id(self.channel)
        project = store.create_project(cid, "Project management")
        endpoint = "/api/projects/" + project["id"]
        episode = Path(project["episode_path"])
        episode.mkdir(exist_ok=True)
        source = episode / "original.png"
        source.write_bytes(b"original-media")
        asset = store.import_asset_file(project, source)
        revision = store.load_project(project["id"])["revision"]
        status, _ = self.request(endpoint, "PATCH", {"name": " ", "expected_revision": revision})
        self.assertEqual(status, 400)
        self.assertEqual(store.load_project(project["id"])["name"], "Project management")
        status, result = self.request(endpoint, "PATCH", {"name": "Нова назва", "expected_revision": revision})
        self.assertEqual(status, 200)
        self.assertEqual(result["project"]["name"], "Нова назва")
        # the rename takes the episode's folder along (AGENTS.md, backend/episode_folder.py); its files go with it
        episode = episode.with_name("Нова назва")
        self.assertEqual(result["project"]["episode_path"], str(episode))
        source = episode / "original.png"
        # a page a step behind still renames: a name touches nothing else (3 December 2026)
        status, renamed = self.request(endpoint, "PATCH", {"name": "Нова назва", "expected_revision": revision})
        self.assertEqual(status, 200)
        self.assertEqual(renamed["project"]["name"], "Нова назва")
        status, disk = self.request(endpoint + "/disk")
        self.assertEqual(status, 200)
        self.assertGreater(disk["bytes"], 0)
        director.ACTIVE.add(project["id"])          # the director at work: the bin waits
        try:
            status, _ = self.request(endpoint, "DELETE")
        finally:
            director.ACTIVE.discard(project["id"])
        self.assertEqual(status, 409)
        self.assertTrue((store.PROJECTS_ROOT / project["id"]).is_dir())
        status, deleted = self.request(endpoint, "DELETE")
        self.assertEqual(status, 200)
        self.assertGreater(deleted["freed"], 0)
        status, _ = self.request(endpoint)
        self.assertEqual(status, 404)
        status, listed = self.request("/api/projects?channel=" + cid)
        self.assertEqual(status, 200)
        self.assertNotIn(project["id"], {item["id"] for item in listed["projects"]})
        # the bin deletes the project from the studio's disk; the episode's own file stays (in its renamed folder)
        self.assertEqual(source.read_bytes(), b"original-media")
        self.assertFalse(Path(asset["path"]).exists())
        self.assertFalse((store.PROJECTS_ROOT / project["id"]).exists())
        status, _ = self.request(endpoint + "/restore", "POST", {})
        self.assertEqual(status, 404)

    def test_attached_plan_routes_updates_and_preserves_montage(self):
        cid = store.channel_id(self.channel)
        episode = self.channel / "Attached plan"
        episode.mkdir(exist_ok=True)
        plan = {"report": {"timing": "Попередній таймінг"}, "frames": [{"number": 1, "start": 0, "end": 8, "format": "stock_video", "sentences": ["Перший кадр."]}]}
        payload = {"channel_id": cid, "name": "Attached plan", "episode_path": str(episode), "plan": plan}
        status, created = self.request("/api/projects/from-plan", "POST", payload)
        self.assertEqual(status, 200)
        project = created["project"]
        self.assertEqual(len(project["tracks"]), 1)
        self.assertFalse(project["tracks"][0]["clips"])
        endpoint = "/api/projects/" + project["id"]
        status, result = self.request(endpoint + "/plan")
        self.assertEqual(status, 200)
        self.assertEqual(result["plan"], {**plan, "frame_grid": 25.0})   # frame edges kept on whole video frames
        for path in ("/channels/" + cid, "/channels/" + cid + "/projects/" + project["id"], created["plan_url"]):
            status, html = self.request(path)
            self.assertEqual(status, 200)
            self.assertIn(b'id="project-plan"', html)
        store.apply_action(project["id"], "add_clip", {"layer_id": project["tracks"][0]["id"], "kind": "text", "text": "Збережений монтаж", "duration": 2})
        plan["frames"][0]["sentences"] = ["Оновлена репліка."]
        status, updated = self.request("/api/projects/from-plan", "POST", payload)
        self.assertEqual(status, 200)
        self.assertEqual(updated["project"]["id"], project["id"])
        self.assertEqual(updated["project"]["tracks"][0]["clips"][0]["text"], "Збережений монтаж")
        status, result = self.request(endpoint + "/plan")
        self.assertEqual(result["plan"]["frames"][0]["sentences"], ["Оновлена репліка."])
        status, result = self.request(endpoint + "/plan", "POST", {"plan": {"frames": []}})
        self.assertEqual(status, 400)
        store.apply_action(project["id"], "undo", {})
        self.assertEqual(store.load_project_plan(project["id"])["frames"][0]["sentences"], ["Оновлена репліка."])

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg is needed for mixed media fixtures")
    def test_each_media_item_uses_a_universal_layer(self):
        from PIL import Image
        cid = store.channel_id(self.channel)
        project = store.create_project(cid, "Mixed universal layer")
        layer_id = project["tracks"][0]["id"]
        episode = Path(project["episode_path"])
        episode.mkdir(exist_ok=True)
        Image.new("RGB", (160, 90), "#116a8c").save(episode / "image.png")
        subprocess.run([shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=blue:s=160x90:r=8", "-t", "1", str(episode / "video.mp4")], check=True, capture_output=True)
        subprocess.run([shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "1", str(episode / "audio.wav")], check=True, capture_output=True)
        for kind, filename in (("image", "image.png"), ("video", "video.mp4"), ("audio", "audio.wav")):
            asset = store.import_asset_file(store.load_project(project["id"]), episode / filename)
            store.apply_action(project["id"], "add_clip", {"layer_id": layer_id, "kind": kind, "asset_id": asset["id"], "duration": 1})
        store.apply_action(project["id"], "add_clip", {"layer_id": layer_id, "kind": "text", "text": "Текст на тому ж шарі", "duration": 1})
        store.apply_action(project["id"], "add_clip", {"layer_id": layer_id, "kind": "animation", "content_type": "shape", "duration": 1})
        status, result = self.request("/api/projects/" + project["id"])
        self.assertEqual(status, 200)
        saved = result["project"]
        self.assertEqual(len(saved["tracks"]), 5)
        self.assertTrue(all(layer["type"] == "universal" and len(layer["clips"]) == 1 for layer in saved["tracks"]))
        self.assertEqual({clip["kind"] for layer in saved["tracks"] for clip in layer["clips"]}, {"image", "video", "audio", "text", "animation"})
        manifest = export_queue.normalize_for_engine(saved)
        self.assertEqual(len(manifest["timeline_layers"]), 5)
        self.assertTrue(all(len(layer["clips"]) == 1 for layer in manifest["timeline_layers"]))

    def test_empty_project_can_build_visual_and_audio_timeline(self):
        cid = store.channel_id(self.channel)
        project = store.create_project(cid, "Timeline Test")
        pid = project["id"]
        endpoint = "/api/projects/%s/actions" % pid
        first_layer = project["tracks"][0]["id"]
        status, result = self.request(endpoint, "POST", {"type": "add_clip", "payload": {"layer_id": first_layer, "kind": "animation", "content_type": "shape", "duration": 3, "title": "Початок", "preset": "slide_in", "preset_duration": .5, "keyframes": [{"time": 0, "x": 0, "y": .5, "scale": .5, "opacity": .1}, {"time": 1, "x": .5, "y": .5, "scale": 1, "opacity": 1}]}, "expected_revision": 0})
        self.assertEqual(status, 200)
        first = result["project"]["tracks"][0]["clips"][0]
        self.assertEqual(first["kind"], "animation")
        self.assertEqual(first["preset"], "slide_in")
        self.assertEqual(first["keyframes"][0]["scale"], .5)
        self.assertAlmostEqual(result["project"]["duration"], 3)
        status, result = self.request(endpoint, "POST", {"type": "add_layer", "payload": {"name": "Текст та звук"}, "expected_revision": 1})
        self.assertEqual(status, 200)
        second_layer = result["project"]["tracks"][1]["id"]
        status, result = self.request(endpoint, "POST", {"type": "update_layer", "payload": {"layer_id": second_layer, "name": "Тези та звук"}, "expected_revision": 2})
        self.assertEqual(status, 200)
        self.assertEqual(result["project"]["tracks"][1]["name"], "Тези та звук")
        status, result = self.request(endpoint, "POST", {"type": "add_clip", "payload": {"layer_id": second_layer, "kind": "text", "start": 3, "duration": 2, "title": "Теза", "text": "Важлива теза"}, "expected_revision": 3})
        self.assertEqual(status, 200)
        self.assertAlmostEqual(result["project"]["duration"], 5)
        source = Path(self.tmp.name) / "voice.wav"
        source.write_bytes(b"RIFF0000WAVE")
        status, result = self.request("/api/projects/%s/assets/pick" % pid, "POST", {"path": str(source)})
        self.assertEqual(status, 201)
        aid = result["asset"]["id"]
        status, result = self.request(endpoint, "POST", {"type": "add_clip", "payload": {"layer_id": second_layer, "kind": "audio", "asset_id": aid, "start": 0, "duration": 5, "volume": 0.8}, "expected_revision": 5})
        self.assertEqual(status, 200)
        clip = result["project"]["tracks"][2]["clips"][0]
        self.assertEqual(clip["asset_id"], aid)
        manifest = export_queue.normalize_for_engine(result["project"])
        self.assertEqual(manifest["timeline_layers"][0]["clips"][0]["preset"], "slide_in")
        self.assertEqual(manifest["timeline_layers"][0]["clips"][0]["keyframes"][0]["opacity"], .1)
        self.assertEqual(manifest["timeline_layers"][1]["clips"][0]["text"], "Важлива теза")
        self.assertEqual(manifest["timeline_layers"][2]["clips"][0]["duration"], 5)
        status, result = self.request(endpoint, "POST", {"type": "delete_clip", "payload": {"clip_id": clip["id"]}, "expected_revision": 6})
        self.assertEqual(status, 200)
        self.assertEqual(len(result["project"]["tracks"][1]["clips"]), 1)

    def test_legacy_manifest_migrates_on_read_without_overwriting_source(self):
        cid = store.channel_id(self.channel)
        project = store.create_project(cid, "Legacy Test")
        old = dict(project)
        old.pop("schema_version")
        old["scenes"] = [{"id": "old-scene", "type": "text", "start": 0, "duration": 3, "title": "Стара теза", "text": "Стара теза", "transition": {"type": "cut", "duration": 0}}]
        old["tracks"] = [{"id": "voice", "name": "Озвучка", "type": "voice", "clips": [{"id": "old-audio", "start": 0, "duration": 3, "volume": .5, "asset_id": "missing"}]}]
        store.atomic_json(store.project_path(project["id"]), old)
        upgraded = store.load_project(project["id"])
        self.assertEqual(upgraded["schema_version"], 2)
        self.assertEqual([clip["kind"] for layer in upgraded["tracks"] for clip in layer["clips"]], ["text", "audio"])
        self.assertNotIn("schema_version", store.read_json(store.project_path(project["id"])))
        updated = store.apply_action(project["id"], "move_clip", {"clip_id": "old-scene", "start": 1})
        self.assertEqual(updated["schema_version"], 2)
        self.assertEqual(updated["tracks"][0]["clips"][0]["start"], 1)
        stored = store.read_json(store.project_path(project["id"]))
        self.assertEqual(stored["legacy_backup"]["scenes"][0]["id"], "old-scene")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is needed for export integration")
    def test_export_renders_managed_project_into_temp_episode(self):
        status, result = self.request("/api/settings", "PATCH", {"settings": {"export_subfolder": "Ready"}})
        self.assertEqual(status, 200)
        self.assertEqual(result["settings"]["export_subfolder"], "Ready")
        self.addCleanup(lambda: store.update_global_settings(store.GLOBAL_DEFAULTS))
        cid = store.channel_id(self.channel)
        # a tiny picture keeps the test fast: the channel's default format, made small for it
        with patch.object(store, "DEFAULT_VIDEO_SIZE", "320x180"), patch.object(store, "DEFAULT_VIDEO_FPS", 8):
            project = store.create_project(cid, "Render Test")
        self.assertEqual((project["width"], project["height"], project["fps"]), (320, 180, 8))
        from PIL import Image
        image_path = Path(self.tmp.name) / "frame.png"
        Image.new("RGB", (320, 180), "#146a7a").save(image_path)
        asset = store.import_asset_file(project, image_path)
        layer_id = project["tracks"][0]["id"]
        project = store.apply_action(project["id"], "add_clip", {"layer_id": layer_id, "kind": "image", "asset_id": asset["id"], "start": 0, "duration": 1.2})
        first_id = project["tracks"][0]["clips"][0]["id"]
        project = store.apply_action(project["id"], "add_clip", {"layer_id": layer_id, "kind": "text", "start": 1.0, "duration": 1.2, "title": "Перевірка", "text": "Перевірка"})
        project = store.apply_action(project["id"], "set_transition", {"clip_id": first_id, "type": "crossfade", "duration": .2})
        audio_path = Path(self.tmp.name) / "tone.wav"
        subprocess.run([shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000", "-t", "2.2", "-y", str(audio_path)], check=True, capture_output=True)
        audio = store.import_asset_file(project, audio_path)
        self.assertGreater(audio["duration"], 1.9)
        project = store.apply_action(project["id"], "add_clip", {"layer_id": layer_id, "kind": "audio", "asset_id": audio["id"], "start": 0, "duration": audio["duration"], "volume": .2})
        result = store.generate_project_plan(cid, project["name"], project["episode_path"], project_id=project["id"], script="First synthetic sentence. Second synthetic sentence.", narration={"asset_id": audio["id"], "sentences": [{"text": "First synthetic sentence.", "start": .1, "end": .8}, {"text": "Second synthetic sentence.", "start": 1.1, "end": 2.0}]})
        project = result["project"]
        job = export_queue.start_export(project, True)
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            job = export_queue.load_job(job["id"])
            if job["status"] in {"complete", "failed"}:
                break
            time.sleep(.1)
        self.assertEqual(job["status"], "complete", job.get("error"))
        output = Path(job["output_path"])
        self.assertTrue(output.is_file())
        self.assertGreater(output.stat().st_size, 1024)
        self.assertEqual(output.parent.resolve(), (self.channel / "Render Test" / "Ready").resolve())
        self.assertEqual(output.name, 'v1_Render Test.mp4')


if __name__ == "__main__":
    unittest.main()

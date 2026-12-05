import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import production  # noqa: E402
import store  # noqa: E402

REQUEST = {"id": "r1", "frames": 3, "total_frames": 73, "start": 0.0, "end": 120.5, "status": "requested"}


class ProductionTest(unittest.TestCase):
    def setUp(self):
        import production_sessions as _sessions
        from unittest.mock import patch as _patch
        _p=_patch.object(_sessions,'SESSION_FRAMES',10);_p.start();self.addCleanup(_p.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        episode = base / "What If" / "05 Test"
        episode.mkdir(parents=True)
        self.project = {"id": "a" * 24, "name": "05 Test", "channel_id": "c" * 16, "episode_path": str(episode),
                        "production_request": dict(REQUEST), "tracks": [{"clips": [{"kind": "animation"}] * 3}]}
        for item in (patch.object(store, "load_project", side_effect=lambda pid: json.loads(json.dumps(self.project))),
                     patch.object(store, "save_project", side_effect=lambda project: self.project.update(project)),
                     patch.object(store, "project_dir", return_value=base),
                     patch.object(store, "load_project_plan", return_value={'frames':[{'number':n,'start':(n-1)*2,'end':n*2} for n in (1,2,3)]}),
                     patch.object(store, "project_animated", side_effect=lambda project: self.animated)):
            item.start()
            self.addCleanup(item.stop)
        self.animated = True
        production.ACTIVE.clear()

    def test_card_reports_live_worker_as_working_even_if_disk_receipt_is_failed(self):
        pid=self.project['id']
        self.project['production_request'].update(status='failed',error='Old status')
        production.ACTIVE.add(pid)
        try:
            with patch.object(store,'listed_plan',return_value={}),patch.object(store,'made_frames',return_value=[]):
                shown=store.production_state(self.project)
            self.assertEqual(shown['status'],'in_progress')
            self.assertEqual(self.project['production_request']['status'],'failed')
        finally:production.ACTIVE.clear()

    def test_current_final_reviews_finish_saved_montage_without_another_paid_session(self):
        self.project['production_request'].update(status='failed',quality={'frames':[1,2,3]})
        with patch.object(production.production_quality,'check',return_value={'passed':True,'errors':[]}), \
             patch.object(production,'drawn',return_value=True),patch.object(production,'start') as start:
            result=production.resume(self.project['id'])
        self.assertEqual(result['production_request']['status'],'done')
        start.assert_not_called()

    def test_stale_native_review_resumes_with_a_look_and_a_real_defect_with_a_fix(self):
        self.project['production_request'].update(status='failed',quality={'frames':[1,2,3]})
        with patch.object(production.production_quality,'check',return_value={'pending_review':[2]}), \
             patch.object(production,'start') as start:
            production.resume(self.project['id'])
        start.assert_called_once()
        self.assertEqual(self.project['production_request']['continuation_mode'],'handoff')
        self.assertIn('актуальний візуальний огляд',start.call_args.args[1])
        self.project['production_request']['status']='failed'
        defect={'passed':False,'pending_review':[],'errors':['Не знайдено шарів анімації кадрів: 2']}
        with patch.object(production.production_quality,'check',return_value=defect), \
             patch.object(production,'drawn',return_value=True),patch.object(production,'start') as start:
            production.resume(self.project['id'])
        self.assertIn('Не знайдено шарів анімації кадрів: 2',start.call_args.args[1])

    def test_frames_all_drawn_whose_check_cannot_run_close_the_run_and_an_edit_is_never_closed_by_its_frames(self):
        self.project['production_request'].update(status='failed',frames=3,error='Створення кадрів зупинилося через помилку студії')
        broken={'passed':False,'frames':[],'errors':['Не вдалося перевірити кадри: boom'],'check_failed':True}
        with patch.object(production.production_quality,'check',return_value=broken), \
             patch.object(production,'drawn',return_value=True),patch.object(production,'start') as start:
            result=production.resume(self.project['id'])
        start.assert_not_called()
        request=result['production_request']
        self.assertEqual((request['status'],request['quality']['look_later']),('done',[1,2,3]))
        # a paused edit goes on as an edit: its frames stood before it too
        self.project['production_request'].update(status='failed',paused=True,repair_frames=[2],task_notes='зміни колір')
        with patch.object(production.production_quality,'check',return_value={'passed':True,'errors':[]}), \
             patch.object(production,'drawn',return_value=True),patch.object(production,'start') as start:
            production.resume(self.project['id'])
        start.assert_called_once()
        self.assertEqual(self.project['production_request']['repair_frames'],[2])

    def test_a_run_whose_last_session_failed_with_every_frame_drawn_is_judged_by_the_final_review(self):
        pid=self.project['id']
        self.project['tracks']=[{'clips':[{'kind':'animation','title':f'Razgon · кадр {n:03d}'} for n in (1,2,3)]}]
        calls=[]
        def check(project,request):
            calls.append(request.get('review_frames'))
            # the look inside the session could not run (a clip that cannot be drawn); the final one passes
            return {'passed':False,'frames':[],'errors':['Не вдалося перевірити кадри: boom'],'check_failed':True} if len(calls)==1 \
                else {'passed':True,'frames':[1,2,3],'errors':[]}
        with patch.object(production.director,'claude',return_value=(1,{'result':'exit 1','is_error':True})), \
                patch.object(production.frame_progress,'drawn',return_value=[1,2,3]), \
                patch.object(production.production_quality,'check',side_effect=check):
            production.ACTIVE.add(pid)
            production.run(pid,Path('claude'))
        request=self.project['production_request']
        self.assertEqual((request['status'],request['quality']['passed']),('done',True))

    def test_a_failed_run_with_every_frame_drawn_is_settled_once_and_a_real_fault_shows_the_play(self):
        pid=self.project['id']
        self.project['production_request'].update(status='failed',frames=3,error='Створення кадрів зупинилося через помилку студії',finished_at=5)
        fault={'passed':False,'frames':[1,2,3],'errors':['Не знайдено шарів анімації кадрів: 2'],'pending_review':[]}
        with patch.object(production,'drawn',return_value=True),patch.object(production.production_quality,'check',return_value=fault) as gate, \
                patch.object(production.production_quality,'bugs',return_value={}):
            production.settle(pid);production.settle(pid)
        gate.assert_called_once()
        request=self.project['production_request']
        self.assertEqual((request['status'],request['quality']['passed']),('failed',False))   # the card reads «Зупинено» with its play
        self.project['production_request'].update(review_settle_tried=False)
        with patch.object(production,'drawn',return_value=True), \
                patch.object(production.production_quality,'check',return_value={'passed':True,'frames':[1,2,3],'errors':[]}), \
                patch.object(production.razgon_sound,'start'),patch.object(production,'ensure_music'),patch.object(production,'film_sounds'):
            production.settle(pid)
        self.assertEqual(self.project['production_request']['status'],'done')

    def test_a_failed_run_with_frames_left_continues(self):
        self.project['production_request'].update(status='failed',frames=3,error='Поточний пакет кадрів не завершений')
        with patch.object(store,'made_frames',return_value=[1,2]),patch.object(production,'drawn',return_value=False), \
             patch.object(production,'start') as start:
            production.resume(self.project['id'])
        start.assert_called_once()
        self.assertIn('незроблені кадри', start.call_args.args[1])

    def test_pause_preserves_session_montage_and_can_resume(self):
        pid=self.project['id'];before=json.loads(json.dumps(self.project['tracks']))
        self.project['production_request']['status']='in_progress'
        (Path(self.tmp.name)/'production-r1.log').write_text('{"session_id":"existing-session"}\n')
        with patch.object(production.director,'stop') as stop:
            result=production.pause(pid)
        stop.assert_called_once_with(pid,'production')
        self.assertEqual(result['tracks'],before)
        self.assertTrue(result['production_request']['paused'])
        self.assertEqual(result['production_request']['session_id'],'existing-session')
        with patch.object(production,'start') as start:
            production.resume(pid)
        start.assert_called_once()
        self.assertIn('Збережи готові',start.call_args.args[1])
        self.assertEqual(self.project['production_request']['session_id'],'existing-session')
        self.assertFalse(self.project['production_request']['paused'])

    def test_a_pause_that_arrives_as_the_run_ends_leaves_the_finished_film_finished(self):
        pid=self.project['id']
        self.project['production_request']['status']='in_progress'
        def ended(*_):   # the last frame landed between the pause's check and its stop
            self.project['production_request'].update(status='done',error=None)
        with patch.object(production.director,'stop',side_effect=ended), patch.object(production.razgon_sound,'stop'):
            result=production.pause(pid)
        self.assertEqual(result['production_request']['status'],'done')
        self.assertFalse(result['production_request'].get('paused'))

    def test_the_automatic_export_waits_while_a_film_closed_at_play_gets_its_sounds(self):
        import auto_pipeline
        pid=self.project['id'];seen=[]
        self.project['production_request'].update(status='failed',paused=True,paused_by='restart')
        busy=lambda: auto_pipeline._busy(pid,lambda _:None)
        with patch.object(production,'drawn',return_value=True), \
             patch.object(production.production_quality,'check',return_value={'passed':True,'errors':[]}), \
             patch.object(production.razgon_sound,'start'), patch.object(production.razgon_sound,'state',return_value={}), \
             patch.object(production,'ensure_music',side_effect=lambda _:seen.append(('music',busy()))), \
             patch.object(production,'film_sounds',side_effect=lambda _:seen.append(('sounds',busy()))):
            auto_pipeline.WAKE.clear()
            production.resume(pid)
            self.assertEqual(seen,[('music',True),('sounds',True)])   # a regular film gets them here too, and the export waits
            self.assertFalse(busy())
            self.assertTrue(auto_pipeline.WAKE.is_set())              # and is woken once they stand
        self.assertEqual(self.project['production_request']['status'],'done')

    def test_ready_frames_skip_model_but_still_require_current_quality(self):
        for passed in (False, True):
            with self.subTest(passed=passed):
                self.project['production_request']=dict(REQUEST)
                receipt={'passed':passed,'errors':[] if passed else ['Stale review']}
                with patch.object(store,'made_frames',return_value=[1,2,3]), \
                     patch.object(production,'drawn',return_value=True), \
                     patch.object(production.logo_layer,'place'),patch.object(production.razgon_sound,'start'), \
                     patch.object(production.production_quality,'check',return_value=receipt) as quality, \
                     patch.object(production.director,'claude') as model:
                    production.run(self.project['id'],Path('claude'))
                model.assert_not_called()
                self.assertEqual(quality.call_args.args[1]['review_frames'],[1,2,3])
                self.assertEqual(self.project['production_request']['status'],'done' if passed else 'failed')

    def test_final_stale_reviews_are_completed_before_marking_montage_done(self):
        with patch.object(store,'made_frames',return_value=[1,2,3]), \
             patch.object(production,'drawn',return_value=True), \
             patch.object(production.logo_layer,'place'),patch.object(production.razgon_sound,'start'), \
             patch.object(production.production_quality,'refresh_stills') as refresh, \
             patch.object(production.production_quality,'check',side_effect=[{'passed':False,'errors':['Stale review'],'pending_review':[1,2]},
                                                                            {'passed':False,'errors':['Stale review'],'pending_review':[1,2]}, {'passed':True,'errors':[]}]), \
             patch.object(production.production_sessions,'finish_review',return_value=(0,{'result':'checked','total_cost_usd':.2,'usage':{'input_tokens':10}})) as finish:
            production.run(self.project['id'],Path('claude'))
        self.assertEqual(refresh.call_args_list[0].args[1],[1,2])   # free stills first; the pictures really changed
        self.assertEqual(finish.call_args.args[0],[1,2])
        self.assertEqual(self.project['production_request']['status'],'done')
        self.assertAlmostEqual(self.project['production_request']['cost_usd'],.2)

    def test_bugs_the_second_look_still_finds_are_fixed_once_more_and_the_film_is_done(self):
        # 17 November 2026: «я взагалі не хочу нічого переглядати мені треба просто результат готове відео»
        plan = {'frames': [{'number': n, 'start': (n-1)*2, 'end': n*2, 'format': 'razgon_2d'} for n in (1, 2, 3)]}
        unconfirmed = {'passed': False, 'errors': ['Перевірка кадрів VideoKey Motion не підтверджена: 2'], 'pending_review': [2]}
        with patch.object(store,'made_frames',return_value=[1,2,3]), patch.object(store,'load_project_plan',return_value=plan), \
             patch.object(production,'drawn',return_value=True), \
             patch.object(production.logo_layer,'place'),patch.object(production.razgon_sound,'start'), \
             patch('production_kit.needed',return_value=False), \
             patch.object(production.production_quality,'refresh_stills'), \
             patch.object(production.production_quality,'check',side_effect=[unconfirmed, unconfirmed, unconfirmed]), \
             patch.object(production.production_quality,'bugs',side_effect=[{2:'стрілка не туди'},{2:'стрілка досі не туди'},{}]), \
             patch.object(production,'light_review',return_value=(0,{'result':'marked'})) as look, \
             patch.object(production.production_sessions,'run',return_value=(0,{'result':'fixed'})) as sessions:
            production.run(self.project['id'],Path('claude'))
        self.assertEqual(look.call_count, 2)   # one look at the film, one at the fixed frames, never a third
        self.assertEqual([call.args[0] for call in sessions.call_args_list[1:]], [[2], [2]])   # fixed twice
        request = self.project['production_request']
        self.assertEqual(request['status'], 'done')
        self.assertNotIn('fix_later', request['quality'])

    def test_a_run_failed_only_by_the_last_look_is_done_after_an_update(self):
        # 17 November 2026: on another Mac «Кадри не вдалися» stayed on a film whose frames were all made
        failed = {'passed': False, 'errors': ['Перевірка кадрів VideoKey Motion не підтверджена: Frames reviewed ok: 0/2'], 'pending_review': [1, 2]}
        self.project['production_request'].update(status='failed', error='Перевірка…', quality=failed)
        with patch.object(production,'drawn',return_value=True), patch.object(production.razgon_sound,'start') as sound, \
             patch.object(production.production_quality,'check',return_value=failed) as check:
            production.settle(self.project['id'])
            production.settle(self.project['id'])
        request = self.project['production_request']
        self.assertEqual((request['status'], request['error']), ('done', None))
        self.assertEqual(request['quality']['look_later'], [1, 2])
        check.assert_called_once()
        sound.assert_called_once()

    def test_a_run_with_frames_missing_stays_failed_and_is_not_checked_again(self):
        failed = {'passed': False, 'errors': ['Перевірка кадрів VideoKey Motion не підтверджена: x'], 'pending_review': [3]}
        self.project['production_request'].update(status='failed', quality=failed)
        with patch.object(production,'drawn',return_value=False) as drawn, \
             patch.object(production.production_quality,'check') as check:
            production.settle(self.project['id'])
            production.settle(self.project['id'])
        self.assertEqual(self.project['production_request']['status'], 'failed')
        drawn.assert_called_once()
        check.assert_not_called()

    def test_unchanged_pictures_keep_their_verdicts_without_a_claude_session(self):
        # «Галактики», 14 November 2026: a review session's new PNGs staled 39 untouched frames; fresh stills of the
        # same pictures keep their verdicts, so no paid review is needed
        with patch.object(store,'made_frames',return_value=[1,2,3]), \
             patch.object(production,'drawn',return_value=True), \
             patch.object(production.logo_layer,'place'),patch.object(production.razgon_sound,'start'), \
             patch.object(production.production_quality,'refresh_stills') as refresh, \
             patch.object(production.production_quality,'check',side_effect=[{'passed':False,'errors':['Stale review'],'pending_review':[1,2]}, {'passed':True,'errors':[]}]), \
             patch.object(production.production_sessions,'finish_review') as finish:
            production.run(self.project['id'],Path('claude'))
        refresh.assert_called_once()
        finish.assert_not_called()
        self.assertEqual(self.project['production_request']['status'],'done')

    def test_final_review_quota_keeps_provider_reset_message(self):
        quota={'is_error':True,'api_error':'usage_limit_reached','result':"You've hit your 5-hour limit · resets 4:40pm (Europe/Kiev)"}
        with patch.object(store,'made_frames',return_value=[1,2,3]), \
             patch.object(production,'drawn',return_value=True), \
             patch.object(production.logo_layer,'place'),patch.object(production.razgon_sound,'start'), \
             patch.object(production.production_quality,'check',return_value={'passed':False,'errors':['Stale visual reviews'],'pending_review':[2]}), \
             patch.object(production.production_sessions,'finish_review',return_value=(1,quota)):
            production.run(self.project['id'],Path('claude'))
        request=self.project['production_request']
        self.assertTrue(request['limit'])
        self.assertIn('16:40',request['error'])
        self.assertNotIn('Stale',request['error'])
        self.assertEqual(request['quality']['errors'],['Stale visual reviews'])

    def test_short_final_session_receives_only_its_frame_ids_and_real_time_bounds(self):
        self.project['production_request']={**REQUEST,'frames':53,'total_frames':53,'end':106}
        plan={'frames':[{'number':n,'start':(n-1)*2,'end':n*2} for n in range(1,54)]}
        with patch.object(store,'load_project_plan',return_value=plan), \
             patch.object(store,'made_frames',return_value=list(range(1,41))), \
             patch.object(production,'drawn',return_value=True), \
             patch.object(production.logo_layer,'place'),patch.object(production.razgon_sound,'start'), \
             patch.object(production.production_quality,'check',return_value={'passed':True,'errors':[]}), \
             patch.object(production.production_context,'write',return_value=(Path('context.json'),'Current work')), \
             patch.object(production.director,'claude',return_value=(0,{'result':'Ready'})) as model:
            production.run(self.project['id'],Path('claude'))
        self.assertEqual(model.call_count,2)
        self.assertIn('лише кадри студії 41-50 з 53, від 80.00 до 100.00',model.call_args_list[0].args[1])
        prompt=model.call_args.args[1]
        self.assertIn('лише кадри студії 51-53 з 53, від 100.00 до 106.00',prompt)
        self.assertNotIn('лише кадри студії 1-53',prompt)
        self.assertEqual(self.project['production_request']['status'],'done')

    def test_paused_queued_worker_never_launches_or_changes_state(self):
        pid=self.project['id'];self.project['production_request'].update(paused=True,status='failed')
        before=json.loads(json.dumps(self.project))
        with patch.object(production.director,'claude') as claude:
            production.run(pid,Path('claude'))
        claude.assert_not_called()
        self.assertEqual(self.project,before)

    def test_resume_waits_for_old_worker(self):
        self.project['production_request'].update(paused=True,status='failed')
        production.ACTIVE.add(self.project['id'])
        with patch.object(production,'start') as start,self.assertRaisesRegex(store.StudioError,'Ще зупиняємо'):
            production.resume(self.project['id'])
        start.assert_not_called();production.ACTIVE.clear()

    def test_project_list_keeps_pause_flag_for_resume_control(self):
        self.project['production_request'].update(paused=True,status='failed')
        with patch.object(store,'listed_plan',return_value={}),patch.object(store,'made_frames',return_value=[1,2]):
            state=store.production_state(self.project)
        self.assertTrue(state['paused'])
        self.assertFalse(state['limit'])
        self.assertEqual(state['made'],2)

    def test_brief_names_the_frames_and_the_limits(self):
        text = production.brief(self.project, REQUEST)
        for part in ("кадри студії 1-3 з 73", "slots --razgon <проєкт> --frames 1,2,3", "codex_image.py", '"assets": false',
                     "Повний MP4 робить студія", "«Експорт MP4»"):
            self.assertIn(part, text)
        self.assertNotIn("push --razgon", text)                                        # the agent renders no frames

    def test_done_only_when_the_frames_are_drawn_and_stay_code_blocks(self):
        answer = json.dumps({"result": "Кадри 1–3 готові", "total_cost_usd": 4.2, "usage": {"input_tokens": 10, "output_tokens": 5}, "duration_ms": 60000})
        blocks = lambda kind: [{"clips": [{"kind": kind, "title": f"Razgon · кадр {n:03d}"} for n in (1, 2, 3)]}]
        with patch.object(production.director, "claude", return_value=(0, json.loads(answer))) as model, \
                patch.object(store, "channel_effort", return_value="medium"), \
                patch.object(store, "channel_director_model", return_value="claude-fable-5-2"), \
                patch.object(production.frame_progress, "drawn", return_value=[1, 2]) as scenes:
            production.ACTIVE.add(self.project["id"])
            production.run(self.project["id"], Path("claude"))
            self.assertEqual(self.project["production_request"]["status"], "failed")     # frame 3 has no scene yet
            scenes.return_value = [1, 2, 3]
            self.project["tracks"] = blocks("video")
            production.ACTIVE.add(self.project["id"])
            production.run(self.project["id"], Path("claude"))
            self.assertEqual(self.project["production_request"]["status"], "failed")     # rendered, not left to the export
            self.project["tracks"] = blocks("animation")
            production.ACTIVE.add(self.project["id"])
            production.run(self.project["id"], Path("claude"))
        request = self.project["production_request"]
        self.assertEqual(model.call_args.kwargs["effort"], "medium")
        self.assertEqual(model.call_args.kwargs["model"], "claude-fable-5-2")
        self.assertEqual(request["model"], "claude-fable-5-2")
        self.assertEqual(request["effort"], "medium")
        self.assertEqual((request["status"], request["cost_usd"]), ("done", 4.2))
        self.assertGreaterEqual(request["minutes"], 0)                                 # wall clock from the start
        mirror = json.loads((store.project_dir(self.project["id"]) / "production-request.json").read_text())
        self.assertEqual(mirror["status"], "done")
        self.assertNotIn(self.project["id"], production.ACTIVE)

    def test_photo_channel_receives_its_brief_and_needs_visual_review_after_placement(self):
        self.animated = False
        text = production.photo_brief(self.project, REQUEST)
        for part in ("кадри студії 1-3 з 73", "Pixabay прибрано", "codex_image.py", "studio.py\" place", "--backdrop host|blur|grid", "plan", "undo", "без стикменів",
                     "razgon_bridge.py", "Не запускай експорт"):
            self.assertIn(part, text)
        plan = {"frames": [{"number": n, "start": 2.0 * (n - 1), "end": 2.0 * n} for n in range(1, 4)]}
        picture = lambda n: {"id": f"c{n}", "kind": "image", "start": 2.0 * (n - 1), "duration": 2.0, "title": f"K{n:03d} кадр"}
        self.project["tracks"] = [{"clips": [picture(1), picture(2), {"id": "p", "kind": "animation", "start": 0, "duration": 6, "title": "Плашка"}]}]
        answer = {"result": "Кадри готові", "total_cost_usd": 1.0}
        with patch.object(production.director, "claude", return_value=(0, answer)) as claude, \
                patch.object(store, "load_project_plan", return_value=plan), patch.object(production.logo_layer, "place"), \
                patch.object(production.director.agent_storage, "get_memory", return_value="Shared Agent rules for generated frames"):
            production.ACTIVE.add(self.project["id"])
            production.run(self.project["id"], Path("claude"))
            self.assertEqual(self.project["production_request"]["status"], "failed")     # frame 3 is not on the timeline
            self.assertIn("Shared Agent rules for generated frames", claude.call_args.args[1])
            self.assertIn("створенні й доборі кадрів", claude.call_args.args[1])
            self.assertIn("place", claude.call_args.args[1])                              # the photo brief went to Opus
            self.project["tracks"][0]["clips"].append(picture(3))
            production.ACTIVE.add(self.project["id"])
            production.run(self.project["id"], Path("claude"))
        # every frame is on the timeline and only the look at the stills waits: the film is done, never «не вдалися»
        # (user, 21 November 2026); the frames to look at stay in the record
        self.assertEqual(self.project["production_request"]["status"], "done")
        self.assertTrue(self.project["production_request"]["quality"]["look_later"])
        with patch.object(production.director, "executable", return_value=Path("claude")), patch.object(production.threading, "Thread") as thread:
            production.start(self.project["id"])
        thread.assert_called_once()                                                    # no longer only for animated channels

    def test_a_request_no_agent_works_on_is_settled(self):
        self.project["production_request"].update(status="requested", created_at=0)
        with patch.object(production.frame_progress, "drawn", return_value=[1, 2]):
            production.settle(self.project["id"])
        self.assertEqual(self.project["production_request"]["status"], "failed")   # frame 3 is missing
        self.project["production_request"].update(status="in_progress")
        self.project["tracks"] = [{"clips": [{"kind": "animation", "title": f"Razgon · кадр {n:03d}"} for n in (1, 2, 3)]}]
        with patch.object(production.frame_progress, "drawn", return_value=[1, 2, 3]):
            production.settle(self.project["id"])
        self.assertEqual(self.project["production_request"]["status"], "done")       # the film is made: no «Створюємо кадри»
        self.project["production_request"].update(status="requested", created_at=__import__("time").time())
        production.settle(self.project["id"])
        self.assertEqual(self.project["production_request"]["status"], "requested")  # a run that is only starting
        self.project["production_request"].update(status="in_progress")
        production.ACTIVE.add(self.project["id"])
        production.settle(self.project["id"])
        self.assertEqual(self.project["production_request"]["status"], "in_progress")  # a live run is left alone
        production.ACTIVE.clear()

    def test_quality_failure_cannot_finish_or_be_bypassed_after_restart(self):
        pid=self.project['id']
        self.project['tracks']=[{'clips':[{'kind':'animation','title':f'Razgon · кадр {n:03d}'} for n in (1,2,3)]}]
        rejected={'passed':False,'frames':[3],'errors':['Кадр 3 ще не перевірено']}
        phase={'finished':False}
        def model(*args,**kwargs):
            phase['finished']=True
            return 0,{'result':'Done'}
        with patch.object(production.director,'claude',side_effect=model), \
                patch.object(production.frame_progress,'drawn',side_effect=lambda pid,project=None:[1,2,3] if phase['finished'] else [1,2]), \
                patch.object(production.production_quality,'check',return_value=rejected) as gate:
            production.run(pid,Path('claude'))
        request=self.project['production_request']
        self.assertEqual(request['review_frames'],[3])
        self.assertEqual(request['status'],'failed')
        self.assertFalse(request['quality']['passed'])
        self.project['production_request']['status']='in_progress'
        with patch.object(production.frame_progress,'drawn',return_value=[1,2,3]), \
                patch.object(production.production_quality,'check',return_value=rejected) as gate:
            production.settle(pid)
        gate.assert_called_once()
        self.assertEqual(self.project['production_request']['status'],'failed')
        with patch.object(store,'listed_plan',return_value={}),patch.object(store,'made_frames',return_value=[1,2,3]):
            state=store.production_state(self.project)
        self.assertEqual(state['quality'],{'passed':False})

    def test_frame_briefs_ask_for_smooth_code_motion(self):
        """27 November 2026: a jumping astronaut, screen-fixed names and a dashed ring on a fixed spot in Karl's frame 1."""
        with patch.object(store, "get_channel_folder", return_value=Path(self.tmp.name)), \
                patch.object(store, "read_json", return_value={}):
            text = production.photo_brief(self.project, REQUEST)
        self.assertIn(production.motion_direction.SMOOTH_CODE, text)
        self.assertIn("шару того, що він називає", production.motion_direction.SMOOTH_CODE)
        self.assertIn("пунктирних кіл не став", production.motion_direction.SMOOTH_CODE)
        self.assertIn("одна пласка площина", production.motion_direction.SMOOTH_CODE)
        self.assertIn("jump-check", production.motion_direction.SMOOTH_CODE)
        import montage_context
        self.assertIn("--jump-check", Path(montage_context.__file__).read_text())

    def test_accents_follow_the_channel_setting(self):
        with patch.object(store, "get_channel_folder", return_value=Path(self.tmp.name)), \
                patch.object(store, "read_json", return_value={"accents": True}):
            on = production.photo_brief(self.project, REQUEST)
        with patch.object(store, "get_channel_folder", return_value=Path(self.tmp.name)), \
                patch.object(store, "read_json", return_value={}):
            off = production.photo_brief(self.project, REQUEST)
        self.assertIn("studio.py\" accent", on)
        self.assertIn(production.motion_direction.ACCENTS, on)
        self.assertNotIn(production.motion_direction.ACCENTS, off)
        self.assertIn("не додавай", off)
        self.assertNotIn("studio.py\" accent", off)

    def test_a_run_stopped_by_the_subscription_limit_is_a_pause_that_resumes_its_session(self):
        answer = {"is_error": True, "api_error": "usage_limit_reached", "session_id": "s1", "total_cost_usd": 3.0,
                  "result": "You've hit your session limit · resets 12:50pm (Europe/Kiev)"}
        with patch.object(production.director, "claude", return_value=(1, answer)):
            production.ACTIVE.add(self.project["id"])
            production.run(self.project["id"], Path("claude"))
        request = self.project["production_request"]
        self.assertEqual((request["status"], request["limit"], request["session_id"]), ("failed", True, "s1"))
        self.assertEqual(request["error"], "Закінчився ліміт підписки Claude, він оновиться о 12:50.")
        with patch.object(production, "start") as start:
            production.resume(self.project["id"])
        start.assert_called_once_with(self.project["id"], production.RESUME)    # notes: the run picks its session up
        self.assertEqual(self.project["production_request"]["status"], "requested")
        # a run that failed any other way goes on too, with what stopped it named for the agent (user, 2 December 2026:
        # «Продовжити нічого не можна… ролик не дороблюється до кінця»); only a run that is not stopped is refused
        self.project["production_request"].update(status="failed", limit=False, error="Кадри не з'явилися")
        with patch.object(production, "start") as start:
            production.resume(self.project["id"])
        self.assertIn("Кадри не з'явилися", start.call_args.args[1])
        self.project["production_request"].update(status="done")
        with self.assertRaises(store.StudioError):
            production.resume(self.project["id"])


if __name__ == "__main__":
    unittest.main()


class FullFrameQualityRuleTest(unittest.TestCase):
    """A picture that fills the frame or that the camera moves in on is drawn alone at full size, never a stretched
    quarter of a sheet (user, 26 November 2026)."""
    def test_briefs_ask_for_full_size_backgrounds_and_forbid_stretching(self):
        import production, production_kit, inspect
        self.assertIn(production.FULL_SIZE_PICTURE_RULE, production.SHEET_RULE)
        for text in (production.FULL_SIZE_PICTURE_RULE, inspect.getsource(production_kit)):
            self.assertIn('окремою картинкою' if text is not production.FULL_SIZE_PICTURE_RULE else 'малюй окремо', text)
            self.assertIn('upscale', text)


class BareHostsTest(unittest.TestCase):
    """Host frames get motion graphics whether their HeyGen video is new or kept (26 November 2026)."""
    def test_hosts_without_graphics_are_found_and_the_short_ones_left_out(self):
        import production
        from unittest.mock import patch
        plan = {'frames': [{'number': 1, 'format': 'host', 'start': 0, 'end': 8}, {'number': 2, 'format': 'host', 'start': 8, 'end': 11},
                           {'number': 3, 'format': 'host', 'start': 11, 'end': 20}, {'number': 4, 'format': 'animation', 'start': 20, 'end': 30}]}
        clip = lambda cid, kind, **k: {'id': cid, 'kind': kind, **k}
        project = {'tracks': [{'clips': [clip('b1', 'animation', frame_background=True), clip('v1', 'video'),
                                         clip('v2', 'video'), clip('v3', 'video'), clip('g3', 'animation'), clip('a4', 'animation')]}],
                   'scene_groups': [{'title': 'Кадр 1', 'clip_ids': ['b1', 'v1']}, {'title': 'Кадр 2', 'clip_ids': ['v2']},
                                    {'title': 'Кадр 3', 'clip_ids': ['v3', 'g3']}, {'title': 'Кадр 4', 'clip_ids': ['a4']}]}
        with patch.object(production.store, 'load_project_plan', return_value=plan), patch.object(production.store, 'load_project', return_value=project):
            bare = production.bare_hosts('p', range(1, 5))
            self.assertEqual(bare, [1, 2])                         # frame 3 has graphics already, 4 is no host
            self.assertEqual(production.graphics_frames('p', bare), [1])   # frame 2 is shorter than five seconds

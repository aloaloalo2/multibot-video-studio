from pathlib import Path
import sys
import unittest
import unittest.mock
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import production_sessions as sessions


class ProductionSessionsTest(unittest.TestCase):
    def setUp(self):
        # the chunking is tested with chunks of 10; the studio's own size is a setting (SESSION_FRAMES)
        from unittest.mock import patch as _patch
        patcher=_patch.object(sessions,'SESSION_FRAMES',10);patcher.start();self.addCleanup(patcher.stop)
    def run_job(self,launch=None,verify=None,checkpoint=None,cancelled=None,previous=None,parallel=1):
        self.launch=launch or Mock(side_effect=lambda frames,summary,index:(0,{'result':f'Batch {index}','session_id':str(index),'total_cost_usd':.1,'usage':{'input_tokens':10}}))
        self.receipt=checkpoint or Mock()
        return sessions.run(range(1,46),self.launch,verify or (lambda _:True),self.receipt,cancelled or (lambda:False),lambda answer:answer.get('limit'),previous=previous,parallel=parallel)

    def test_long_work_is_scoped_and_costs_include_all_fresh_sessions(self):
        code,answer=self.run_job();self.assertEqual(code,0)
        self.assertEqual([len(call.args[0]) for call in self.launch.call_args_list],[10,10,10,10,5])
        self.assertEqual(answer['usage']['input_tokens'],50);self.assertAlmostEqual(answer['total_cost_usd'],.5)
        self.assertEqual(self.receipt.call_args.args[0]['remaining_frames'],[])

    def test_light_frames_go_to_one_session_of_their_own_first(self):
        launch=Mock(side_effect=lambda frames,summary,index:(0,{'result':'ok'}))
        light={1,2,5,9,12,20,21,22,23,24,25,26,27}
        code,_=sessions.run(range(1,31),launch,lambda _:True,Mock(),lambda:False,lambda _:False,parallel=1,light=light)
        self.assertEqual(code,0)
        batches=[call.args[0] for call in launch.call_args_list]
        self.assertEqual(batches[0],sorted(light))                     # one session, all the light frames
        self.assertEqual([n for b in batches[1:] for n in b],sorted(set(range(1,31))-light))
        self.assertTrue(all(not set(b)&light for b in batches[1:]))    # no animation frame mixed into it

    def test_short_work_keeps_the_existing_single_session(self):
        launch=Mock(return_value=(0,{'result':'done'}))
        sessions.run([41,42,43],launch,lambda _:True,Mock(),lambda:False,lambda _:False)
        launch.assert_called_once_with([41,42,43],'',0)

    def test_empty_work_never_opens_a_paid_session(self):
        launch=Mock()
        code,_=sessions.run([],launch,lambda _:True,Mock(),lambda:False,lambda _:False)
        self.assertEqual(code,0)
        launch.assert_not_called()

    def test_verified_checkpoint_skips_completed_work_without_paid_replay(self):
        code,_=self.run_job(previous={'completed_frames':list(range(1,21)),'summary':'Earlier work'})
        self.assertEqual(code,0);self.assertEqual(self.launch.call_args_list[0].args[0],list(range(21,31)))
        self.assertEqual(self.launch.call_count,3)

    def test_partial_checkpoint_resumes_only_unapproved_or_changed_frames(self):
        saved={1,2,3,4,5}
        current={1,2,4,5}
        def launch(frames,summary,index):
            self.assertEqual(frames,[3,6,7,8])
            current.update(frames)
            return 0, {'result':'ready'}
        code,_=sessions.run(list(range(1,9)),launch,lambda ns:set(ns)<=current,Mock(),
                            lambda:False,lambda _:False,previous={'completed_frames':sorted(saved)})
        self.assertEqual(code,0)

    def test_continuation_never_opens_a_session_for_drawn_frames_that_only_need_a_look(self):
        # frames 1-20 are drawn but their verdicts are stale; 21-30 are not drawn yet
        launch=Mock(return_value=(0,{'result':'ready'}))
        drawn=set(range(1,21))
        verify=lambda ns:False if set(ns)&drawn else True
        pending=lambda:sorted(drawn)
        code,_=sessions.run(list(range(1,31)),launch,verify,Mock(),lambda:False,lambda _:False,
                            previous={'completed_frames':list(range(1,11)),'summary':'s'},pending_review=pending,parallel=1)
        self.assertEqual(code,0)
        self.assertEqual([call.args[0] for call in launch.call_args_list],[list(range(21,31))])

    def test_continuation_without_a_checkpoint_opens_no_session_for_frames_made_or_waiting_for_a_look(self):
        # 1-15 are drawn and pass, 16-30 are drawn and wait for a look, 31-40 are not drawn: one session, for 31-40
        launch=Mock(return_value=(0,{'result':'ready'}))
        passing,waiting=set(range(1,16)),set(range(16,31))
        done=set()
        def work(ns,*_):
            done.update(ns);return 0,{'result':'ready'}
        launch.side_effect=work
        verify=lambda ns:set(ns)<=passing|done
        code,_=sessions.run(list(range(1,41)),launch,verify,Mock(),lambda:False,lambda _:False,
                            pending_review=lambda:sorted(waiting),parallel=1,continuation=True,made=lambda ns:set(ns)<=passing)
        self.assertEqual(code,0)
        self.assertEqual([call.args[0] for call in launch.call_args_list],[list(range(31,41))])
        # a first run (no continuation) still opens every session
        launch=Mock(return_value=(0,{'result':'ready'}))
        sessions.run(list(range(1,31)),launch,lambda _:True,Mock(),lambda:False,lambda _:False,parallel=1,made=lambda ns:True)
        self.assertEqual(len(launch.call_args_list),-(-30//sessions.SESSION_FRAMES))

    def test_failure_quota_or_incomplete_frames_never_launch_another_session(self):
        for answer,valid in (({'is_error':True},True),({'limit':True},True),({'result':'not complete'},False)):
            launch=Mock(return_value=(0,answer));code,_=self.run_job(launch=launch,verify=lambda _:valid)
            self.assertNotEqual(code,0);self.assertEqual(launch.call_count,1);self.receipt.assert_not_called()

    def test_cancellation_and_failed_checkpoint_stop_before_another_paid_session(self):
        cancelled=Mock(side_effect=[False,True])
        with self.assertRaises(InterruptedError):self.run_job(cancelled=cancelled)
        self.assertEqual(self.launch.call_count,1);self.receipt.assert_not_called()
        save=Mock(side_effect=OSError('disk full'))
        with self.assertRaises(OSError):self.run_job(checkpoint=save)
        self.assertEqual(self.launch.call_count,1)

    @patch.object(sessions,'DEFERRED_REVIEW',False)   # the look inside a session, before the look moved to the end
    def test_stale_visual_review_continues_only_pending_frames_and_records_both_costs(self):
        launch=Mock(side_effect=lambda ns,summary,index:(0,{'result':'reviewed','total_cost_usd':.1,'usage':{'input_tokens':20}}))
        verify=Mock(side_effect=[False,True]);save=Mock()
        code,answer=sessions.run(range(21,31),launch,verify,save,lambda:False,lambda _:False,pending_review=lambda:[25])
        self.assertEqual(code,0)
        self.assertEqual([call.args[0] for call in launch.call_args_list],[list(range(21,31)),[25]])
        self.assertIn('лише актуальний візуальний огляд',launch.call_args_list[1].args[1])
        self.assertAlmostEqual(answer['total_cost_usd'],.2)
        self.assertEqual(answer['usage']['input_tokens'],40)
        self.assertEqual(save.call_args.args[0]['completed_frames'],list(range(21,31)))

    def test_a_drawn_chunk_waiting_only_for_a_look_is_done_without_a_review_session(self):
        launch=Mock(return_value=(0,{'result':'drawn','total_cost_usd':.1}))
        code,_=sessions.run(range(1,11),launch,lambda ns:False,Mock(),lambda:False,lambda _:False,pending_review=lambda:list(range(1,11)))
        self.assertEqual(code,0)
        self.assertEqual(launch.call_count,1)   # no review session per chunk: one look at the end of the film

    def test_final_review_covers_earlier_frames_in_bounded_fresh_sessions(self):
        launch=Mock(return_value=(0,{'result':'reviewed','total_cost_usd':.1,'usage':{'input_tokens':20}}))
        code,answer=sessions.finish_review([*range(1,31),39,40],launch,lambda ns:True,lambda:False,lambda _:False)
        self.assertEqual(code,0)
        self.assertEqual([call.args[0] for call in launch.call_args_list],[list(range(1,11)),list(range(11,21)),list(range(21,31)),[39,40]])
        self.assertTrue(all(call.args[2]>=2000 for call in launch.call_args_list))
        self.assertIn('лише актуальний візуальний огляд',launch.call_args.args[1])
        combined=sessions.merge_answers({'total_cost_usd':1,'usage':{'input_tokens':100}},answer)
        self.assertAlmostEqual(combined['total_cost_usd'],1.4)
        self.assertEqual(combined['usage']['input_tokens'],180)

    @patch.object(sessions,'DEFERRED_REVIEW',False)   # the look inside a session, before the look moved to the end
    def test_visual_review_continuation_is_bounded_and_never_expands_its_scope(self):
        for pending,count in (([5],2),([15],1)):
            launch=Mock(return_value=(0,{'result':'returned'}))
            code,_=sessions.run(range(1,11),launch,lambda _:False,Mock(),lambda:False,lambda _:False,pending_review=lambda:pending)
            self.assertNotEqual(code,0)
            self.assertEqual(launch.call_count,count)

    def test_two_sessions_run_side_by_side_and_cover_every_frame_once(self):
        # Two sessions of ten at once (user, 14 November 2026): the same frames and costs, about half the time.
        import threading, time
        live, peak, seen, lock = [], [0], [], threading.Lock()
        def launch(frames, summary, index):
            with lock:
                live.append(index); peak[0] = max(peak[0], len(live)); seen.extend(frames)
            time.sleep(.05)
            with lock:
                live.remove(index)
            return 0, {'result': f'Batch {index}', 'total_cost_usd': .1}
        code, answer = sessions.run(range(1, 46), launch, lambda _: True, Mock(), lambda: False, lambda _: False, parallel=2)
        self.assertEqual(code, 0)
        self.assertEqual(peak[0], 2)
        self.assertEqual(sorted(seen), list(range(1, 46)))
        self.assertAlmostEqual(answer['total_cost_usd'], .5)

    def peak_of(self, total, **kwargs):
        import threading, time
        lock, live, peak, seen = threading.Lock(), [], [0], []
        def launch(frames, summary, index):
            with lock:
                live.append(index); peak[0] = max(peak[0], len(live)); seen.extend(frames)
            time.sleep(.05)
            with lock:
                live.remove(index)
            return 0, {'result': f'Batch {index}'}
        with unittest.mock.patch.object(sessions, 'STAGGER', 0):
            code, _ = sessions.run(range(1, total + 1), launch, lambda _: True, Mock(), lambda: False, lambda _: False, **kwargs)
        self.assertEqual(code, 0)
        self.assertEqual(sorted(seen), list(range(1, total + 1)))
        return peak[0]

    def test_every_chunk_gets_its_own_session_and_the_last_one_waits_for_a_free_one(self):
        # 65 frames: seven chunks of ten (the last of five), all at once by default (user, 14 November 2026)
        self.assertEqual(self.peak_of(65), 7)
        with unittest.mock.patch.object(sessions, 'PARALLEL', 6):
            self.assertEqual(self.peak_of(65), 6)   # the seventh chunk goes to the first session that is free

    def test_all_episodes_together_stay_under_the_studio_limit(self):
        import threading
        with unittest.mock.patch.object(sessions, 'STUDIO_SESSIONS', threading.BoundedSemaphore(3)):
            self.assertEqual(self.peak_of(65), 3)

    def test_a_failed_side_session_starts_no_new_session(self):
        calls = []
        def launch(frames, summary, index):
            calls.append(index)
            return (0, {'is_error': True}) if index == 1 else (0, {'result': 'ok'})
        code, _ = sessions.run(range(1, 46), launch, lambda _: True, Mock(), lambda: False, lambda _: False, parallel=2)
        self.assertNotEqual(code, 0)
        self.assertLessEqual(len(calls), 2)

    @patch.object(sessions,'DEFERRED_REVIEW',False)   # the look inside a session, before the look moved to the end
    def test_verdicts_made_stale_by_the_session_next_door_do_not_stop_the_episode(self):
        # Both Космос episodes stopped this way on 14 November 2026: their frames were drawn and approved, but the
        # other session's new PNGs made the verdicts look stale. The final review looks at them instead.
        launch = Mock(return_value=(0, {'result': 'ok'}))
        verify = lambda frames: frames[0] > 10            # the first part keeps failing the strict check
        pending = lambda: list(range(1, 11))              # ...because its verdicts are stale
        code, _ = sessions.run(range(1, 31), launch, verify, Mock(), lambda: False, lambda _: False,
                               pending_review=pending, parallel=2)
        self.assertEqual(code, 0)
        code, _ = sessions.run(range(1, 31), Mock(return_value=(0, {'result': 'ok'})), verify, Mock(), lambda: False,
                               lambda _: False, pending_review=pending, parallel=1)
        self.assertNotEqual(code, 0)                      # one session at a time keeps the strict rule


if __name__ == '__main__':
    unittest.main()

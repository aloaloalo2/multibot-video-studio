import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import motion_code


class OrderedSlotsTest(unittest.TestCase):
    def test_the_export_pressed_first_gets_the_free_slot_first(self):
        slots, order, started = motion_code._OrderedSlots(1), [], []
        def take(rank, name):
            with motion_code.ranked(rank):
                started.append(name)
                with slots:
                    order.append(name)
        with slots:   # the only slot is busy while three exports line up, the last pressed one first
            threads = [threading.Thread(target=take, args=(rank, name)) for rank, name in ((30, 'third'), (10, 'first'), (20, 'second'))]
            for thread in threads:
                thread.start()
                while len(started) < threads.index(thread) + 1:
                    time.sleep(.01)
            time.sleep(.1)
        for thread in threads:
            thread.join(2)
        self.assertEqual(order, ['first', 'second', 'third'])

    def test_render_all_helpers_wait_with_the_rank_of_their_export(self):
        seen = []
        with patch.object(motion_code, 'pending', return_value=[{'id': 'a'}, {'id': 'b'}]), \
                patch.object(motion_code, 'render', side_effect=lambda project, clip: seen.append(motion_code._RANK.value)):
            with motion_code.ranked(42.0):
                motion_code.render_all({'id': 'p'})
        self.assertEqual(seen, [42.0, 42.0])


class StalledRenderTest(unittest.TestCase):
    def test_a_render_whose_file_stops_growing_is_stopped(self):
        with tempfile.TemporaryDirectory() as folder:
            fake = Path(folder) / 'hang.mjs'
            fake.write_text("import fs from 'fs';const out=process.argv[process.argv.indexOf('--out')+1];"
                            "fs.writeFileSync(`${out}.${process.pid}.part.mov`,'x'.repeat(36));setInterval(()=>{},1000);")
            out = Path(folder) / 'clip.mov'
            with patch.object(motion_code, 'RENDERER', fake), patch.object(motion_code, '_modules', return_value=folder), \
                    patch.object(motion_code, 'STALL_SECONDS', 1), patch.object(motion_code, 'STALL_CHECK', .2):
                started = time.monotonic()
                answer = motion_code._run_once(['--spec', 'x.json', '--out', str(out)], 60)
            self.assertLess(time.monotonic() - started, 10)
            self.assertFalse(answer['ok'])
            self.assertIn('завис', answer['error'])


    def test_a_render_that_works_without_writing_its_file_is_left_alone(self):
        with tempfile.TemporaryDirectory() as folder:
            fake = Path(folder) / 'busy.mjs'
            fake.write_text("const end=Date.now()+4000;while(Date.now()<end){};"
                            "console.log(JSON.stringify({ok:true}));")
            out = Path(folder) / 'clip.mov'
            with patch.object(motion_code, 'RENDERER', fake), patch.object(motion_code, '_modules', return_value=folder), \
                    patch.object(motion_code, 'STALL_SECONDS', 2), patch.object(motion_code, 'STALL_CHECK', .3), \
                    patch.object(motion_code, 'STALL_CPU', .05):
                answer = motion_code._run_once(['--spec', 'x.json', '--out', str(out)], 60)
            self.assertNotIn('завис', str(answer.get('error')))

    def test_processor_time_counts_the_children_too(self):
        import subprocess, sys
        child = subprocess.Popen([sys.executable, '-c', 'import subprocess,sys;subprocess.run([sys.executable,"-c","x=sum(range(300000000))"])'])
        try:
            deadline, used = time.monotonic() + 20, 0.0
            while used < 0.5 and time.monotonic() < deadline:
                time.sleep(.5)
                used = motion_code._tree_cpu(child.pid) or 0.0
            self.assertGreaterEqual(used, 0.5)   # ps counts in steps: 0.5 itself is half a second of work
        finally:
            child.kill(); child.wait()


if __name__ == '__main__':
    unittest.main()


class OrphanRenderTest(unittest.TestCase):
    def test_a_render_left_by_the_server_before_is_stopped_at_start(self):
        import os, subprocess
        # a "render" whose parent shell is gone: its parent becomes launchd, as after a forced restart
        out = subprocess.run(["sh", "-c", f'"{sys.executable}" -c "import time; time.sleep(60)" "{motion_code.RENDERER}" >/dev/null 2>&1 & echo $!'],
                             capture_output=True, text=True).stdout.strip()
        orphan = int(out)
        try:
            deadline = time.time() + 5
            while time.time() < deadline and subprocess.run(["ps", "-o", "ppid=", "-p", str(orphan)], capture_output=True, text=True).stdout.strip() != "1":
                time.sleep(.05)
            self.assertGreaterEqual(motion_code.stop_orphans(), 1)
            deadline = time.time() + 5
            while time.time() < deadline and not subprocess.run(["ps", "-o", "stat=", "-p", str(orphan)], capture_output=True, text=True).stdout.strip() in ("", "Z"):
                time.sleep(.05)
            self.assertIn(subprocess.run(["ps", "-o", "stat=", "-p", str(orphan)], capture_output=True, text=True).stdout.strip(), ("", "Z"))
        finally:
            try:
                os.kill(orphan, 9)
            except OSError:
                pass


class SlotLineTest(unittest.TestCase):
    def test_the_slots_know_who_draws_and_who_waits(self):
        slots = motion_code._OrderedSlots(1)
        seen = []
        slots.on_change = lambda: seen.append(slots.ranks())
        go, inside = threading.Event(), threading.Event()

        def first():
            with motion_code.ranked(1.0), slots:
                inside.set()
                go.wait(5)

        def second():
            with motion_code.ranked(2.0), slots:
                pass
        a = threading.Thread(target=first); a.start(); inside.wait(5)
        b = threading.Thread(target=second); b.start()
        deadline = time.time() + 5
        while time.time() < deadline and slots.ranks() != ({1.0}, {2.0}):
            time.sleep(.01)
        self.assertEqual(slots.ranks(), ({1.0}, {2.0}))   # the first export draws, the second waits: № 1 on its card
        go.set(); a.join(5); b.join(5)
        self.assertEqual(slots.ranks(), (set(), set()))
        self.assertTrue(seen)

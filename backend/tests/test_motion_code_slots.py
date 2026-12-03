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


if __name__ == '__main__':
    unittest.main()

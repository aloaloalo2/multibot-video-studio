"""The date of the next video: the day after the last one, never before today, at random 13:00-16:00."""
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import youtube_publish as y


class SlotTest(unittest.TestCase):
    """A random time between 13:00 and 16:00 on five minutes; on today once the window is open, 5-30 minutes ahead."""

    def times(self, last, now, days=1, runs=300):
        import random
        rng = random.Random(7)
        return [y.slot(last, now, days, rng) for _ in range(runs)]

    def window(self, answers, day):
        for a in answers:
            self.assertEqual(a["date"], day)
            hh, mm = map(int, a["time"].split(":"))
            self.assertTrue(13 * 60 <= hh * 60 + mm <= 16 * 60, a)
            self.assertEqual(mm % 5, 0, a)
        self.assertGreater(len({a["time"] for a in answers}), 20)   # random, not one fixed time

    def soon(self, answers, now):
        for a in answers:
            at = datetime.fromisoformat(f'{a["date"]} {a["time"]}')
            self.assertTrue(5 * 60 <= (at - now).total_seconds() <= 30 * 60, (a, now))
        self.assertGreater(len({a["time"] for a in answers}), 10)

    def test_the_day_after_the_last_never_before_today(self):
        now = datetime(2026, 11, 19, 10, 0)
        self.window(self.times("2026-11-20", now), "2026-11-21")
        self.window(self.times("2026-11-18", now), "2026-11-19")   # out yesterday: today, before the window
        self.window(self.times("none", now), "2026-11-19")

    def test_today_once_the_window_is_open_goes_out_in_5_to_30_minutes(self):
        for now in (datetime(2026, 11, 19, 12, 58), datetime(2026, 11, 19, 14, 5), datetime(2026, 11, 19, 19, 5)):
            self.soon(self.times("2026-11-18", now), now)
        self.soon(self.times("none", datetime(2026, 11, 19, 14, 5)), datetime(2026, 11, 19, 14, 5))

    def test_late_evening_rolls_over_past_midnight(self):
        now = datetime(2026, 11, 26, 23, 50)
        self.soon(self.times("2026-11-25", now), now)
        self.assertIn("2026-11-27", {a["date"] for a in self.times("2026-11-25", now)})

    def test_the_channel_interval_counts_from_the_last(self):
        now = datetime(2026, 11, 19, 10, 0)
        self.window(self.times("2026-11-20", now, days=2), "2026-11-22")
        self.window(self.times("2026-11-15", now, days=3), "2026-11-19")   # never before today
        self.assertEqual(y.interval({"channel": {"settings": {}}}), 1)   # one day by default
        self.assertEqual(y.interval({"channel": {"settings": {"publish_interval_days": 4}}}), 4)


class CancelTest(unittest.TestCase):
    def test_a_cancelled_episode_is_refused_at_every_step(self):
        import json, tempfile
        from unittest.mock import patch
        folder, pid = Path(tempfile.mkdtemp()), "a" * 24
        (folder / "projects" / pid).mkdir(parents=True)
        (folder / "projects" / pid / "publishing.json").write_text(json.dumps({"cancelled": 1}))
        with patch.object(y, "DATA", folder), patch.object(y, "QUEUE", folder / "q.json"), \
                patch.object(y.studio, "find_project", lambda ref: {"id": pid}):
            self.assertEqual(y.main(["step", pid, "Розклад"]), 3)
            self.assertEqual(y.main(["endscreen", pid, "ok"]), 3)
            self.assertEqual(y.main(["done", pid, "abcdefghijk", "2026-11-21 15:00", "VK-abcdefghijk"]), 3)
            with self.assertRaises(y.studio.Failure):
                y.prepare(pid)


class MonetizationTest(unittest.TestCase):
    def test_done_asks_for_the_monetization_mark(self):
        import json, tempfile
        from unittest.mock import patch
        folder, pid = Path(tempfile.mkdtemp()), "a" * 24
        (folder / "projects" / pid).mkdir(parents=True)
        (folder / "projects" / pid / "publishing.json").write_text(json.dumps({"at": 1, "endscreen": "ok"}))
        with patch.object(y, "DATA", folder), patch.object(y.studio, "find_project", lambda ref: {"id": pid}):
            self.assertEqual(y.main(["done", pid, "abcdefghijk", "2026-11-22 15:00", "VK-abcdefghijk"]), 1)
            self.assertEqual(y.main(["monetization", pid, "ok"]), 0)
            state = json.loads((folder / "projects" / pid / "publishing.json").read_text())
            self.assertEqual(state["monetization"], "ok")


if __name__ == "__main__":
    unittest.main()

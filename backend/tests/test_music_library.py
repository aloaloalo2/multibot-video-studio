"""The music library: the channel's ticked tracks laid by the film's moments (user, 26 November 2026)."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.tests import test_backend as support  # noqa: F401  (sys.path)
import music_library
import store


class MusicLibraryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.patches = [patch.object(store, 'DATA_ROOT', self.root), patch.object(store, 'project_dir', lambda pid: self.root / 'projects' / pid)]
        for p in self.patches:
            p.start()
        files = self.root / 'music-library' / 'files'
        files.mkdir(parents=True)
        rows = []
        for n, (cat, freq) in enumerate([('спокійна', 220), ('спокійна', 330), ('драйвова', 440), ('сумна', 550)]):
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', f'sine=f={freq}:d=20', '-ac', '2', '-ar', '48000', str(files / f't{n}abcdef.mp3')], check=True)
            rows.append({'id': f't{n}abcdef', 'title': f'T{n}', 'artist': 'A', 'category': cat, 'file': f'files/t{n}abcdef.mp3', 'seconds': 20, 'lufs': -20})
        (self.root / 'music-library' / 'catalog.json').write_text(json.dumps(rows))
        self.project = {'id': 'p' * 24, 'channel_id': 'c1'}
        (self.root / 'projects' / self.project['id']).mkdir(parents=True)

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_only_ticked_tracks_without_voice(self):
        sound = {'music': {'tracks': ['t0abcdef', 't2abcdef', 'missing']}}
        self.assertEqual([r['id'] for r in music_library.selected(sound)], ['t0abcdef', 't2abcdef'])
        music_library.mark_vocals('t2abcdef', True)
        self.assertEqual([r['id'] for r in music_library.selected(sound)], ['t0abcdef'])

    def test_youtube_tracks_come_in(self):
        downloads = self.root / 'Downloads'
        downloads.mkdir()
        song = downloads / 'Artist - Song.mp3'
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=f=300:d=5', str(song)], check=True)
        meta = {'id': 'ytTrack01', 'title': 'Song', 'artist': 'Artist', 'moods': ['STOREFRONT_MOOD_TYPE_CALM'],
                'genres': ['STOREFRONT_GENRE_TYPE_JAZZ'], 'licenses': ['LICENSE_TYPE_YOUTUBE_AUDIO_LIBRARY']}
        with patch.object(music_library, 'DOWNLOADS', downloads):
            track = music_library.import_download(str(song), meta)
            self.assertEqual(track['category'], 'додані')   # every added track goes to «Додані»
            self.assertIn('ytTrack01', [r['id'] for r in music_library.public()])
            dramatic = music_library.import_download(str(song), {**meta, 'id': 'ytTrack02', 'genres': [], 'moods': ['STOREFRONT_MOOD_TYPE_DRAMATIC']})
            self.assertEqual(dramatic['category'], 'додані')   # dramatic music comes in too
            self.assertEqual(music_library.public()[0]['category'], 'додані')   # and leads the list
            with self.assertRaises(store.StudioError):   # a paid licence is refused
                music_library.import_download(str(song), {**meta, 'id': 'ytTrack03', 'licenses': ['LICENSE_TYPE_PAID']})
            with self.assertRaises(store.StudioError):   # only files from Downloads
                music_library.import_download(str(self.root / 'music-library' / 'files' / 't0abcdef.mp3'), {**meta, 'id': 'ytTrack04'})

    @staticmethod
    def at(segments, t):
        return next(s for s in segments if s['start'] <= t < s['end'])

    def test_a_track_never_starts_over_inside_its_stretch(self):
        plan = {'frames': [{'start': float(i * 10), 'end': float(i * 10 + 10), 'music': 'спокійна' if i == 0 else ''} for i in range(4)]}
        segments = music_library.lay_out(self.project, plan, 40.0, music_library.catalog())
        self.assertNotEqual(self.at(segments, 5)['track'], self.at(segments, 25)['track'])   # each test track is 20 s: the next needs another
        self.assertTrue(all(s['from'] + (s['end'] - s['start']) <= 20 + 1e-6 for s in segments))
        self.assertAlmostEqual(segments[0]['start'], 0.0)
        self.assertGreaterEqual(segments[-1]['end'], 40.0)
        self.assertTrue(all(a['end'] == b['start'] for a, b in zip(segments, segments[1:])))

    def test_the_tracks_are_listened_to_in_sections_with_tempo_and_energy(self):
        import numpy as np
        rate = 22050
        t = np.arange(int(rate * 60)) / rate
        beat = (np.sin(2 * np.pi * 60 * t) * np.exp(-((t * 2) % 1) * 18)).astype(np.float32)   # 120 beats a minute
        loud = np.where(t > 30, 1.0, 0.25).astype(np.float32)                                   # the second half is louder
        info = music_library.measure(beat * loud, rate)
        self.assertAlmostEqual(info['bpm'], 120.0, delta=4)
        self.assertGreaterEqual(len(info['sections']), 4)
        first, last = info['sections'][1], info['sections'][-2]
        self.assertGreater(last['rms'], first['rms'] * 2)
        self.assertTrue(all(a['end'] == b['start'] or abs(a['end'] - b['start']) < 1e-6 for a, b in zip(info['sections'], info['sections'][1:])))

    def test_the_music_follows_the_mood_part_by_part_and_a_track_may_return_from_another_part(self):
        library = {'calm': {'bpm': 100.0, 'category': 'спокійна', 'seconds': 120.0, 'sections': [{'start': 12.0 * i, 'end': 12.0 * i + 12, 'energy': .2 + .05 * (i % 2)} for i in range(10)]},
                   'drive': {'bpm': 100.0, 'category': 'драйвова', 'seconds': 120.0, 'sections': [{'start': 12.0 * i, 'end': 12.0 * i + 12, 'energy': .8} for i in range(10)]}}
        plan = {'frames': [{'start': i * 30.0, 'end': i * 30.0 + 30, 'music': m} for i, m in enumerate(['спокійна', 'драйвова', 'спокійна'])]}
        with patch.object(music_library, 'library_sections', lambda tracks: library):
            segments = music_library.lay_out(self.project, plan, 90.0, music_library.catalog())
        self.assertEqual({self.at(segments, t)['track'] for t in (5, 25)}, {'calm'})
        # the music changes on the frame's edge (no transitions yet), where the picture changes
        self.assertEqual({self.at(segments, t)['track'] for t in (35, 55)}, {'drive'})
        self.assertEqual([s['start'] for s in segments if s['track'] == 'drive'][0], 30.0)
        back = self.at(segments, 75)
        self.assertEqual(back['track'], 'calm')
        parts = [(s['track'], int(s['from'] // 12)) for s in segments]
        starts = [(s['track'], round(s['from'], 3)) for s in segments if not any(o['track'] == s['track'] and abs(o['from'] + o['end'] - o['start'] - s['from']) < .05 and o['end'] == s['start'] for o in segments)]
        self.assertEqual(len(starts), len(set(starts)))          # no stretch of a track starts at the same place twice
        self.assertTrue(parts)

    def test_the_music_changes_only_on_a_transition_and_never_sooner_than_fifteen_seconds(self):
        library = {name: {'bpm': 100.0, 'category': 'спокійна', 'seconds': 300.0,
                          'sections': [{'start': 12.0 * i, 'end': 12.0 * i + 12, 'energy': .3} for i in range(25)]} for name in ('a', 'b', 'c')}
        seams = [6.0, 12.0, 21.0, 30.0, 33.0, 52.0, 58.0, 80.0, 92.0]
        project = {**self.project, 'join_transitions': [{'seam': s, 'type': 'crossfade'} for s in seams] + [{'seam': 45.0, 'type': 'cut'}]}
        with patch.object(music_library, 'library_sections', lambda tracks: library):
            segments = music_library.lay_out(project, None, 100.0, music_library.catalog())
        changes = [s['start'] for s in segments[1:]]
        self.assertEqual(changes, [21.0, 52.0, 80.0])              # 92 would leave 8 s before the end, 45 is a plain cut
        self.assertTrue(all(b['track'] != a['track'] for a, b in zip(segments, segments[1:])))
        self.assertTrue(all(s['end'] - s['start'] >= 15 for s in segments))

    def test_the_film_opens_on_the_beginning_of_a_track(self):
        # the loud middle of a track fits the opening mood best, yet the film must start where the track starts
        library = {'song': {'bpm': 100.0, 'category': 'драйвова', 'seconds': 120.0,
                            'sections': [{'start': 0.0, 'end': 20.0, 'energy': .1}] + [{'start': 20.0 * i, 'end': 20.0 * i + 20, 'energy': .8} for i in range(1, 6)]},
                   'other': {'bpm': 100.0, 'category': 'драйвова', 'seconds': 120.0,
                             'sections': [{'start': 0.0, 'end': 30.0, 'energy': .2}] + [{'start': 30.0 * i, 'end': 30.0 * i + 30, 'energy': .8} for i in range(1, 4)]}}
        plan = {'frames': [{'start': 0.0, 'end': 60.0, 'music': 'драйвова'}]}
        with patch.object(music_library, 'library_sections', lambda tracks: library):
            segments = music_library.lay_out(self.project, plan, 60.0, music_library.catalog())
        self.assertEqual(segments[0]['start'], 0.0)
        self.assertEqual(segments[0]['from'], 0.0)

    def test_a_track_that_goes_on_is_one_run_and_a_return_from_another_part_a_new_one(self):
        segments = [{'start': 0.0, 'end': 10.0, 'track': 't0abcdef', 'level': 1.0, 'from': 0.0},
                    {'start': 10.0, 'end': 20.0, 'track': 't0abcdef', 'level': 1.0, 'from': 10.0},
                    {'start': 20.0, 'end': 30.0, 'track': 't0abcdef', 'level': 1.0, 'from': 5.0}]
        out = self.root / 'runs.flac'
        music_library.render(segments, 30.0, out)
        self.assertTrue(out.exists())

    def test_tracks_with_a_voice_leave_the_library(self):
        music_library.mark_vocals('t1abcdef', True)
        self.assertEqual(music_library.remove_vocal_tracks(), ['T1'])
        self.assertEqual([r['id'] for r in music_library.catalog()], ['t0abcdef', 't2abcdef', 't3abcdef'])
        self.assertFalse((self.root / 'music-library' / 'files' / 't1abcdef.mp3').exists())
        self.assertTrue((self.root / 'music-library' / 'files' / 't0abcdef.mp3').exists())

    def test_the_directors_marks_choose_tracks_at_one_level(self):
        plan = {'frames': [{'start': 0, 'end': 10, 'music': 'спокійна'}, {'start': 10, 'end': 20, 'music': 'тихіше'},
                           {'start': 20, 'end': 30, 'music': 'драйвова'}, {'start': 30, 'end': 40, 'music': 'тиша'},
                           {'start': 40, 'end': 50}]}
        tracks = music_library.catalog()
        seg = music_library.lay_out(self.project, plan, 50.0, tracks)
        at = lambda t: self.at(seg, t)
        self.assertNotEqual(at(29)['track'], at(15)['track'])       # a lively stretch, another track at its cut point
        self.assertEqual(next(t for t in tracks if t['id'] == at(29)['track'])['category'], 'драйвова')
        self.assertEqual({s['level'] for s in seg}, {1.0})          # the volume never changes (3 December 2026)
        self.assertTrue(all(s['track'] for s in seg))               # and never falls silent

    def test_tracks_are_cut_after_a_pause_or_on_a_hit_never_in_a_loud_middle(self):
        import numpy as np
        rate = 22050
        t = np.arange(int(rate * 64)) / rate
        beat = (np.sin(2 * np.pi * 60 * t) * np.exp(-((t * 2) % 1) * 18)).astype(np.float32)   # 120 a minute, a bar is 2 s
        beat += (.25 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)                          # a pad under the drum
        loud = np.ones_like(t, dtype=np.float32)
        loud[(t >= 19.0) & (t < 20.0)] = 0.0       # a pause of two beats before the bar at 20 s
        loud[(t >= 30.0) & (t < 52.0)] *= 2.5       # a loud stretch from 30 s, coming in with a hit
        info = music_library.measure(beat * loud, rate)
        starts = [sec['start'] for sec in info['sections']]
        self.assertTrue(any(19.0 <= s <= 20.3 for s in starts), starts)    # in the pause or as it ends
        self.assertTrue(any(abs(s - 30.0) < .3 for s in starts), starts)   # on the hit
        self.assertFalse(any(33.0 < s < 50.0 for s in starts), starts)     # never inside the loud stretch

    def test_unmarked_music_changes_with_the_story(self):
        plan = {'frames': [{'start': i * 10, 'end': i * 10 + 10} for i in range(30)]}
        seg = music_library.lay_out(self.project, plan, 300.0, music_library.catalog())
        changes = sum(1 for a, b in zip(seg, seg[1:]) if a['track'] != b['track'])
        self.assertGreaterEqual(changes, 3)                         # a turn every half a minute to a minute
        self.assertEqual({s['level'] for s in seg}, {1.0})

    def test_a_film_without_marks_uses_tracks_the_channel_did_not_just_play(self):
        tracks = music_library.catalog()
        first = music_library.lay_out(self.project, None, 15.0, tracks)
        music_library.remember(self.project, first)
        other = {'id': 'q' * 24, 'channel_id': 'c1'}
        (self.root / 'projects' / other['id']).mkdir(parents=True)
        second = music_library.lay_out(other, None, 15.0, tracks)
        self.assertNotEqual(first[0]['track'], second[0]['track'])
        self.assertEqual(music_library.credits(self.project)[0], 'T' + first[0]['track'][1] + ', A')

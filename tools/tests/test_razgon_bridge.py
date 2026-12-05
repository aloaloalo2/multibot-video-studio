import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import razgon_bridge

BRIDGE = Path(razgon_bridge.__file__)


class FakeStudio:
    """Applies the timeline actions the bridge sends, the way the Studio's batch does for these few."""
    def __init__(self, project):
        self.project_data, self.sent = project, []

    def batch(self, project, actions):
        self.sent += actions
        clips = self.project_data["tracks"][0]["clips"]
        for action in actions:
            payload = action["payload"]
            if action["type"] == "delete_clip":
                clips[:] = [clip for clip in clips if clip["id"] != payload["clip_id"]]
            elif action["type"] == "add_clip":
                clips.append({**payload, "id": f"new{len(self.sent)}"})
            elif action["type"] == "group_clips":
                self.project_data["scene_groups"].append({"clip_ids": payload["clip_ids"], "title": payload["title"]})
        return self.project_data


class FrameSlotsTest(unittest.TestCase):
    def test_half_frame_boundaries_match_native_montage(self):
        self.assertEqual(razgon_bridge.frame_index(207.7,25),5193)
        self.assertEqual(razgon_bridge.frame_index(207.7-1e-12,25),5193)
        self.assertEqual(razgon_bridge.frame_index(199.34,25),4984)

    def test_reused_scene_configuration_takes_current_channel_style_and_all_fonts(self):
        old={'style':'neon','styleDef':{'old':True},'fonts':{'title':'Fredoka','ui':'Nunito'},'duration':10,'music':{'gainDb':-17}}
        current={'style':'care','title_font':'Noto Serif','assets':False}
        result=razgon_bridge.channel_style(old,current)
        self.assertEqual(result['style'],'care')
        self.assertNotIn('styleDef',result)
        self.assertEqual(set(result['fonts'].values()),{'Noto Serif'})
        self.assertTrue(result['assets'])  # always on, an old saved false included
        self.assertEqual(result['music'],old['music'])
        self.assertEqual(old['style'],'neon')

    def test_the_channels_second_and_third_fonts_reach_razgon(self):
        # 29 November 2026: «чому Разгон не підтримує? Хай підтримує… вторинний шрифт»
        typography={'font_family':'Inter','second_font_family':'Onest','extra_font_family':'Source Sans 3'}
        fonts=razgon_bridge.channel_style({}, {'title_font':'Inter'}, typography=typography)['fonts']
        self.assertEqual(fonts,{'title':'Inter','ui':'Onest','serif':'Source Sans 3'})
        only_main=razgon_bridge.channel_style({}, {}, typography={'font_family':'Inter'})['fonts']
        self.assertEqual(set(only_main.values()),{'Inter'})

    def test_custom_style_keeps_its_definition_and_missing_style_does_not_silently_fallback(self):
        style={'id':'custom-mint','def':{'ink':'#123456'}}
        result=razgon_bridge.channel_style({'style':'neon'},{'style':'custom-mint'},styles=[style])
        self.assertEqual(result['styleDef'],style['def'])
        self.assertTrue(result['style_approved'])
        with self.assertRaises(razgon_bridge.BridgeError):
            razgon_bridge.channel_style({}, {'style':'custom-missing'})
        self.assertEqual(razgon_bridge.channel_style({}, {'style':'care'},'dusk')['style'],'dusk')

    def test_animation_bridge_never_adds_moves_or_imports_channel_branding(self):
        for enabled in (True, False):
            with self.subTest(enabled=enabled), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                (root/'config.json').write_text(json.dumps({'overlay':'missing-old-plate.png'}))
                clips = [{'id':'managed','title':'Логотип каналу','channel_logo':True}] if enabled else []
                project = {'id':'p','branding_version':'current' if enabled else 'off',
                           'tracks':[{'id':'logo-layer','clips':clips}],'scene_groups':[]}
                studio = Mock()
                self.assertIs(razgon_bridge.ensure_overlay(studio, root, project, 10), project)
                self.assertEqual(studio.mock_calls, [])

    def test_prepare_uses_studio_branding_for_new_and_reused_animation_workspaces(self):
        for reused in (False, True):
            with self.subTest(reused=reused), tempfile.TemporaryDirectory() as folder:
                root = Path(folder); (root/'render.mjs').write_text('')
                source = root/'source.wav'; source.write_bytes(b'voice fixture')
                target = root/'projects/demo'; target.mkdir(parents=True)
                if reused:
                    (target/'config.json').write_text(json.dumps({'overlay':'input/channel_logo.png','style':'dusk'}))
                project = {'id':'p','name':'Test','channel_id':'c','episode_path':str(root/'episode'),'fps':25,'width':1920,'height':1080}
                plan = {'script':'Spoken words.','script_sha256':'script',
                        'timing':{'status':'audio_synced','audio':{'duration':10},
                                  'sentences':[{'text':'Spoken words.','start':0,'end':10}]},
                        'frames':[{'number':1,'start':0,'end':10,'sentences':['Spoken words.'],'format':'razgon_2d'}]}
                def call(method, path, *args):
                    return {'channels':[{'id':'c','settings':{'animation':{'style':'dusk'}}}]} if path=='/api/channels' else {}
                studio = SimpleNamespace(url='http://fixture',project=Mock(return_value=project),plan=Mock(return_value=plan),call=Mock(side_effect=call))
                args = SimpleNamespace(studio_url='http://fixture',project_id='p',studio_dir=str(root),slug=None,style=None)
                with patch.object(razgon_bridge,'Studio',return_value=studio), \
                     patch.object(razgon_bridge,'episode_target',return_value=target), \
                     patch.object(razgon_bridge,'voice_asset',return_value={'id':'voice','path':str(source)}), \
                     patch.object(razgon_bridge.urllib.request,'urlopen',side_effect=AssertionError('Animation must not fetch branding')):
                    razgon_bridge.prepare(args)
                self.assertNotIn('overlay',json.loads((target/'config.json').read_text()))
                self.assertFalse((target/'input/channel_logo.png').exists())

    def test_reset_frames_go_back_from_a_rendered_clip_to_a_code_block(self):
        link = {"project_id": "p" * 24, "fps": 25, "duration": 10.0,
                "frames": [{"number": 1, "start": 0.0, "end": 4.0}, {"number": 2, "start": 4.0, "end": 10.0}]}
        rendered = lambda n, start, end: {"id": f"v{n}", "kind": "video", "title": f"Razgon · кадр {n:03d}", "start": start, "duration": end - start}
        project = {"id": "p" * 24, "tracks": [{"id": "t1", "clips": [rendered(1, 0.0, 4.0), rendered(2, 4.0, 10.0)]}], "scene_groups": []}
        studio = FakeStudio(project)
        with patch.object(razgon_bridge, "ensure_overlay", side_effect=lambda studio, razgon, project, duration: project):
            razgon_bridge.ensure_frame_slots(studio, Path("/tmp/razgon"), link, project)
            self.assertEqual(studio.sent, [])                                   # without --frames nothing is touched
            razgon_bridge.ensure_frame_slots(studio, Path("/tmp/razgon"), link, project, frozenset({2}))
        kinds = {clip["title"]: clip["kind"] for clip in project["tracks"][0]["clips"]}
        self.assertEqual(kinds, {"Razgon · кадр 001": "video", "Razgon · кадр 002": "animation"})
        block = next(clip for clip in project["tracks"][0]["clips"] if clip["kind"] == "animation")
        self.assertEqual((block["start"], block["duration"], block["content_type"]), (4.0, 6.0, "shape"))
        self.assertEqual((block["color"], block["opacity"]), ("#000000", 1))

    def test_scoped_slots_preserve_other_frames_and_do_not_create_future_blocks(self):
        link = {"project_id":"p", "fps":25, "duration":12,
                "frames":[{"number":n,"start":(n-1)*4,"end":n*4} for n in range(1,4)]}
        other={"id":"outside","kind":"animation","title":"Razgon · кадр 003","start":9,"duration":1}
        project={"id":"p","tracks":[{"id":"t1","clips":[other]}],"scene_groups":[]}
        studio=FakeStudio(project)
        with patch.object(razgon_bridge,"ensure_overlay",side_effect=lambda studio,razgon,project,duration:project):
            razgon_bridge.ensure_frame_slots(studio,Path('/tmp/razgon'),link,project,frozenset({1}))
        clips=[c for t in project['tracks'] for c in t['clips']]
        self.assertEqual({c['title'] for c in clips},{'Razgon · кадр 001','Razgon · кадр 003'})
        self.assertIn(other,clips)
        self.assertEqual((other['start'],other['duration']),(9,1))
        self.assertFalse(any('outside' in g['clip_ids'] for g in project['scene_groups']))
        with self.assertRaises(razgon_bridge.BridgeError):
            razgon_bridge.ensure_frame_slots(studio,Path('/tmp/razgon'),link,project,frozenset({99}))

    def test_an_agent_of_the_studio_cannot_render_frames(self):
        with tempfile.TemporaryDirectory() as folder:
            for command in ("push", "final"):
                extra = ["--out", str(Path(folder) / "film.mp4")] if command == "final" else []
                run = subprocess.run([sys.executable, str(BRIDGE), command, "--razgon", folder, *extra], capture_output=True, text=True,
                                     env={**os.environ, "MULTIBOT_RENDER_ON_EXPORT": "1"}, timeout=60)
                self.assertNotEqual(run.returncode, 0)
                self.assertIn("«Експорт MP4»", run.stderr)


class RenderMemoryTest(unittest.TestCase):
    """Frames start side by side only while the RAM holds them (31 October 2026: 6 Chromiums froze a 16 GB Mac)."""

    def run_frames(self, used_gb, jobs=5):
        """The most renders running at once. The memory reading stays at used_gb: renders younger than RAMP are not in
        a reading yet, and render_many counts them itself."""
        frames = [{"number": n, "start": n * 10.0, "end": n * 10.0 + 5} for n in range(1, 5)]
        lock, state = threading.Lock(), {"now": 0, "most": 0}

        def render(razgon, frame, fps, workers):
            with lock:
                state["now"] += 1
                state["most"] = max(state["most"], state["now"])
            time.sleep(0.2)
            with lock:
                state["now"] -= 1

        memory = (lambda: None) if used_gb is None else (lambda: (used_gb * 1e9, 16e9))
        done = []
        with patch.object(razgon_bridge, "render_frame", render), patch.object(razgon_bridge, "memory", memory), \
                patch.object(razgon_bridge, "RAMP", 60.0), patch.object(razgon_bridge, "RAM_LIMIT", 0.8):
            razgon_bridge.render_many(Path("."), frames, 25, None, jobs, done.append)
        self.assertEqual(sorted(f["number"] for f in done), [1, 2, 3, 4])
        return state["most"]

    def test_as_many_frames_as_fit_under_the_limit(self):
        # 10 GB in use on 16 GB: 80 % is 12.8 GB, so four young Chromiums counted at 0.6 GB fit and the fifth would not
        self.assertEqual(self.run_frames(10), 4)

    def test_the_first_frame_starts_even_when_memory_is_short(self):
        self.assertEqual(self.run_frames(15), 1)

    def test_without_a_memory_reading_the_job_limit_holds(self):
        self.assertEqual(self.run_frames(None, jobs=3), 3)



class PictureFingerprintTest(unittest.TestCase):
    """A rendered frame stays fresh until something it is drawn from changes, and only then."""

    def test_one_changed_scene_makes_only_its_frames_stale(self):
        import json, tempfile
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); razgon = root / "projects" / "07"
            for folder in ("engine", "projects/07/scenes", "projects/07/story", "projects/07/assets", "projects/07/timeline"):
                (root / folder).mkdir(parents=True)
            (root / "engine" / "core.js").write_text("core")
            (root / "render.mjs").write_text("render")
            (razgon / "config.json").write_text(json.dumps({"style": "dusk", "music": "calm"}))
            shots = [{"id": f"e0{n}", "start": 5.0 * (n - 1), "end": 5.0 * n} for n in range(1, 5)]
            (razgon / "story" / "shots.json").write_text(json.dumps({"shots": shots}))
            for n in range(1, 5):
                (razgon / "scenes" / f"s{n}.js").write_text(f"take('e0{n}', () => draw{n}())")
            (razgon / "scenes" / "helpers.js").write_text("export const glow = 1")
            frames = [{"number": n, "start": 5.0 * (n - 1), "end": 5.0 * n} for n in range(1, 5)]
            before = razgon_bridge.picture_fingerprints(razgon, frames)
            (razgon / "scenes" / "s4.js").write_text("take('e04', () => drawBetter())")
            after = razgon_bridge.picture_fingerprints(razgon, frames)
            # frame 4 shows it; frame 3 too, through the transition into it; frames 1 and 2 stay fresh
            self.assertEqual([before[n] == after[n] for n in range(1, 5)], [True, True, False, False])
            config = json.loads((razgon / "config.json").read_text()); config["music"] = "dark"
            (razgon / "config.json").write_text(json.dumps(config))
            self.assertEqual(razgon_bridge.picture_fingerprints(razgon, frames), after)   # sound only: no frame stale
            (razgon / "scenes" / "helpers.js").write_text("export const glow = 2")
            changed = razgon_bridge.picture_fingerprints(razgon, frames)
            self.assertTrue(all(changed[n] != after[n] for n in range(1, 5)))           # a shared helper: every frame


class SoundStudio:
    """The few Studio calls of `razgon_bridge.py sound`, applied the way the Studio's store does: add_layer at an index,
    add_clip into an empty layer (a full one gets a new layer on top), delete_clip with its layer, imports as assets."""
    def __init__(self, project, plan):
        self.data, self.plan_data, self.sent, self.imported, self.calls = project, plan, [], [], []

    def project(self, pid):
        return json.loads(json.dumps(self.data))

    def plan(self, pid):
        return self.plan_data

    def import_file(self, pid, path):
        copy = Path(path).with_name(f"imported-{len(self.imported)}{Path(path).suffix}")
        shutil.copy(path, copy)
        asset = {"id": f"a{len(self.imported)}", "kind": "audio", "path": str(copy)}
        self.imported.append(asset)
        self.data["assets"].append(asset)
        self.data["revision"] += 1
        return asset

    def batch(self, project, actions):
        if project.get("revision") != self.data["revision"]:
            raise razgon_bridge.BridgeError("Студія відповіла 409 на POST /actions: Проєкт змінився")
        tracks = self.data["tracks"]
        for action in actions:
            self.sent.append(action)
            payload = action["payload"]
            if action["type"] == "add_layer":
                tracks.insert(payload["to_index"], {"id": f"L{len(self.sent)}", "name": payload["name"], "clips": []})
            elif action["type"] == "add_clip":
                layer = next(t for t in tracks if t["id"] == payload["layer_id"])
                if layer["clips"]:
                    layer = {"id": f"L{len(self.sent)}", "name": payload["title"], "clips": []}
                    tracks.append(layer)
                layer["clips"].append({**payload, "id": f"c{len(self.sent)}"})
            elif action["type"] == "delete_clip":
                layer = next(t for t in tracks if any(c["id"] == payload["clip_id"] for c in t["clips"]))
                layer["clips"] = [c for c in layer["clips"] if c["id"] != payload["clip_id"]]
                tracks.remove(layer)
        self.data["revision"] += 1
        return self.project(self.data["id"])

    def call(self, method, path, body=None):
        self.calls.append((method, path))
        if path == "/api/channels":   # the channel's sound settings (sound_inputs): none, the film's own config stands
            return {"channels": [{"id": self.data.get("channel_id"), "settings": {}}]}
        return {}


class SoundTest(unittest.TestCase):
    """Music and effects reach the timeline without a render (5 November 2026: episode 07 had the voice alone)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.razgon = Path(self.tmp.name) / "projects" / "07"
        (self.razgon / "story").mkdir(parents=True)
        (self.razgon / "build" / "studio").mkdir(parents=True)
        frames = [{"number": 1, "start": 0.0, "end": 2.0, "format": "razgon_2d"}, {"number": 2, "start": 2.0, "end": 4.0, "format": "razgon_2d"}]
        self.link = {"project_id": "p" * 24, "fps": 25, "duration": 4.0, "studio_url": "http://studio", "frames": frames,
                     "script_sha256": "s1", "audio_sha256": "v1"}
        (self.razgon / "story" / "studio_frames.json").write_text(json.dumps(self.link))
        (self.razgon / "story" / "shots.json").write_text(json.dumps(
            {"duration": 4.0, "shots": [{"id": "e01", "start": 0.0, "end": 4.0}], "sfx": [{"t": 1.0, "name": "ding"}]}))
        (self.razgon / "config.json").write_text(json.dumps({"fps": 25}))
        voice = {"id": "voice", "kind": "audio", "title": "Озвучка", "start": 0, "duration": 4.0, "volume": 1}
        frame = lambda n: {"id": f"f{n}", "kind": "animation", "title": f"Razgon · кадр {n:03d}", "start": 2.0 * (n - 1), "duration": 2.0}
        plate = {"id": "logo", "kind": "image", "title": "Логотип каналу", "start": 0, "duration": 4.0, "channel_logo": True}
        project = {"id": "p" * 24, "channel_id": "c" * 16, "revision": 3, "assets": [],
                   "tracks": [{"id": "t0", "name": "Шар 1", "clips": [voice]}, {"id": "t1", "name": "Кадр 1", "clips": [frame(1)]},
                              {"id": "t2", "name": "Кадр 2", "clips": [frame(2)]}, {"id": "t3", "name": "Плашка каналу", "clips": [plate]}],
                   "scene_groups": [{"id": "g", "title": "Плашка каналу", "clip_ids": ["logo"], "role": "overlay"}]}
        self.studio = SoundStudio(project, {"script_sha256": "s1", "timing": {"audio": {"sha256": "v1"}}})
        self.tone = 440

    def bed(self, razgon, inputs=None):
        """A short WAV in place of Razgon's mix (render_bed is checked against the kit's mix below)."""
        path = razgon / "build" / "studio" / "music_sfx.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency={self.tone}:duration=4:sample_rate=48000",
                        "-ac", "2", str(path)], check=True)
        return path

    def run_sound(self):
        args = SimpleNamespace(razgon=str(self.razgon), studio_url=None)
        output = io.StringIO()
        with patch.object(razgon_bridge, "Studio", lambda url: self.studio), patch.object(razgon_bridge, "render_bed", self.bed), \
                contextlib.redirect_stdout(output):
            razgon_bridge.sound(args)
        return output.getvalue()

    def beds(self):
        return [(index, track, clip) for index, track in enumerate(self.studio.data["tracks"]) for clip in track["clips"]
                if clip.get("title") == razgon_bridge.BED_TITLE]

    def test_the_bed_goes_on_its_own_layer_under_the_plate_and_replaces_the_old_one(self):
        self.studio.data["tracks"].insert(1, {"id": "old", "name": "x", "clips": [
            {"id": "oldbed", "kind": "audio", "title": razgon_bridge.BED_TITLE, "start": 0, "duration": 4.0, "volume": 1, "asset_id": "gone"}]})
        self.run_sound()
        found = self.beds()
        self.assertEqual(len(found), 1)                                               # the old clip went with its layer
        index, track, clip = found[0]
        self.assertEqual((clip["kind"], clip["start"], clip["duration"], clip["volume"]), ("audio", 0, 4.0, 1))
        self.assertEqual((track["name"], len(track["clips"])), (razgon_bridge.BED_TITLE, 1))
        self.assertEqual(index, len(self.studio.data["tracks"]) - 2)                  # right under the plate
        self.assertEqual(self.studio.data["tracks"][-1]["clips"][0]["id"], "logo")    # the plate stays on top
        self.assertNotIn("old", [t["id"] for t in self.studio.data["tracks"]])
        bed = Path(self.studio.imported[0]["path"])
        self.assertEqual(bed.suffix, ".m4a")
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,bit_rate:format=duration", "-of", "json", str(bed)],
                               capture_output=True, text=True, check=True)
        info = json.loads(probe.stdout)
        self.assertEqual(info["streams"][0]["codec_name"], "aac")
        self.assertAlmostEqual(float(info["format"]["duration"]), 4.0, delta=0.03)
        self.assertIn(("POST", f"/api/projects/{'p' * 24}/tidy"), self.studio.calls)

    def test_switching_all_sound_off_removes_only_the_generated_bed(self):
        self.run_sound()
        before = {clip["id"] for _, track in enumerate(self.studio.data["tracks"]) for clip in track["clips"]
                  if clip.get("title") != razgon_bridge.BED_TITLE}
        self.bed = lambda razgon, inputs=None: None
        (self.razgon / "config.json").write_text(json.dumps({"fps": 25, "music": {"enabled": False}, "sfx": {"enabled": False}}))
        self.run_sound()
        self.assertEqual(self.beds(), [])
        after = {clip["id"] for track in self.studio.data["tracks"] for clip in track["clips"]}
        self.assertEqual(after, before)

    def test_an_unchanged_bed_is_left_and_a_new_one_replaces_it(self):
        self.run_sound()
        sent = len(self.studio.sent)
        self.assertIn("не змінилися", self.run_sound())
        self.assertEqual((len(self.studio.sent), len(self.studio.imported)), (sent, 1))  # nothing imported or sent again
        self.tone = 330                                                                    # new cues: a new bed
        story = json.loads((self.razgon / "story" / "shots.json").read_text())
        story["sfx"].append({"t": 3.0, "name": "ding"})
        (self.razgon / "story" / "shots.json").write_text(json.dumps(story))
        self.run_sound()
        self.assertEqual(len(self.studio.imported), 2)
        self.assertEqual([clip["asset_id"] for _, _, clip in self.beds()], ["a1"])

    def test_unchanged_sound_inputs_lay_nothing_again(self):
        # 17 November 2026: after the frames the music was made again for ten minutes with nothing in it changed
        made = []
        bed = self.bed
        self.bed = lambda razgon, inputs=None: made.append(1) or bed(razgon)
        self.run_sound()
        self.assertEqual(len(made), 1)
        output = self.run_sound()
        self.assertEqual(len(made), 1)                                   # same inputs: the mix is not made again
        self.assertIn("не змінилися", output)
        story = json.loads((self.razgon / "story" / "shots.json").read_text())
        story["sfx"].append({"t": 2.0, "name": "whoosh"})               # a frame agent added a cue
        (self.razgon / "story" / "shots.json").write_text(json.dumps(story))
        self.run_sound()
        self.assertEqual(len(made), 2)

    def test_an_edit_meanwhile_is_met_with_a_fresh_project(self):
        batch = self.studio.batch
        def once_stale(project, actions):
            if not getattr(self, "edited", False):
                self.edited = True
                self.studio.data["revision"] += 1                                       # the author edits right then
            return batch(project, actions)
        self.studio.batch = once_stale
        self.run_sound()
        self.assertEqual(len(self.beds()), 1)
        self.assertEqual(len([t for t in self.studio.data["tracks"] if t["name"] == razgon_bridge.BED_TITLE]), 1)

    def test_mixed_episode_is_refused_but_text_only_change_keeps_sound_working(self):
        self.link["frames"][1]["format"] = "stock_photo"
        (self.razgon / "story" / "studio_frames.json").write_text(json.dumps(self.link))
        with self.assertRaisesRegex(razgon_bridge.BridgeError, "змішаного"):
            self.run_sound()
        self.link["frames"][1]["format"] = "razgon_2d"
        (self.razgon / "story" / "studio_frames.json").write_text(json.dumps(self.link))
        self.studio.plan_data = {"script_sha256": "s2", "timing": {"audio": {"sha256": "v1"}}}
        self.run_sound()
        self.assertEqual(len(self.beds()), 1)

    def test_the_agents_may_lay_the_sound(self):
        run = subprocess.run([sys.executable, str(BRIDGE), "sound", "--razgon", self.tmp.name], capture_output=True, text=True,
                             env={**os.environ, "MULTIBOT_RENDER_ON_EXPORT": "1"}, timeout=60)
        self.assertNotIn("«Експорт MP4»", run.stderr)                                 # not refused like push and final

    def test_the_mix_never_waits_for_razgon_renders(self):
        # user, 23 November 2026: «не варто чекати… для чого чекати?»
        self.assertFalse(hasattr(razgon_bridge, "wait_for_renders"))
        self.assertNotIn("wait_for_renders", Path(razgon_bridge.__file__).read_text(encoding="utf-8"))


class KitBedTest(unittest.TestCase):
    """render_bed sums the kit mix's own parts: the same bed as the whole mix less the voice, without whole-film copies."""

    def test_the_bed_from_the_parts_equals_the_mix_less_the_voice(self):
        try:
            import numpy as np
            import scipy  # noqa: F401
        except ImportError:
            self.skipTest("numpy and scipy are needed for the kit's mix")
        sys.path.insert(0, str(razgon_bridge.STUDIO_BACKEND))
        import audio_level
        kit = Path(razgon_bridge.__file__).resolve().parents[1] / "razgon-plugin" / "razgon-2d-studio-plugin" / "skills" / "make-2d-video" / "kit"
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "audio").symlink_to(kit / "audio")
            (root / "tools").symlink_to(kit / "tools")
            razgon = root / "projects" / "t"
            for folder in ("input", "story", "build"):
                (razgon / folder).mkdir(parents=True)
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=200:duration=12:sample_rate=48000", "-af", "volume=0.3",
                            "-ac", "2", str(razgon / "input" / "voice.wav")], check=True)
            shots = [{"id": "e01", "start": 0.0, "end": 6.0, "amb": {"name": "wind", "gain": -22}, "sfx": [{"at": 1.0, "name": "swish"}]},
                     {"id": "e02", "start": 6.0, "end": 12.0, "amb": {"name": "city", "gain": -24}}]
            (razgon / "story" / "shots.json").write_text(json.dumps({"duration": 12.0, "shots": shots,
                "music": [{"start": 0, "end": 12, "mood": "calm", "intensity": 0.4}], "sfx": [{"t": 9.5, "name": "ding", "gain": -10}]}))
            (razgon / "config.json").write_text(json.dumps({"voiceover": "input/voice.wav", "music": {"gainDb": audio_level.MUSIC_DB}, "sfx": {"gainDb": audio_level.SFX_DB}}))
            # Compare identical mix levels; voice normalization has separate audio-level tests.
            with patch.object(audio_level, "measure", return_value=None):
                parts = razgon_bridge.render_bed(razgon)
            lean = np.frombuffer(parts.read_bytes()[44:], np.int16).copy()
            import mix as MIX
            whole = razgon_bridge._bed_from_whole_mix(razgon, MIX)
            old = np.frombuffer(whole.read_bytes()[44:], np.int16)
        self.assertEqual(len(lean), len(old))
        self.assertLessEqual(int(np.abs(lean.astype(np.int32) - old).max()), 1)   # float rounding of the voice taken out
        self.assertGreater(int(np.abs(old).max()), 100)                              # there is sound in it

if __name__ == "__main__":
    unittest.main()


class EpisodeFolderTest(unittest.TestCase):
    """Two Cyrillic episodes with one number got one Razgon folder (6 November 2026): the slug keeps the words now,
    a linked episode keeps its folder, and another project's folder is refused."""

    class FakeStudio:
        def __init__(self, link=None):
            self.link = link or {}

        def call(self, method, path, body=None):
            return self.link

    def test_cyrillic_names_keep_their_words(self):
        self.assertEqual(razgon_bridge.slugify("25 Сухость глаз"), "25-sukhost-glaz")
        self.assertNotEqual(razgon_bridge.slugify("25 Сухость глаз"), razgon_bridge.slugify("25 Головокружение при вставании"))
        self.assertEqual(razgon_bridge.slugify("08 Internet Gone"), "08-internet-gone")

    def test_new_linked_and_foreign_folders(self):
        import tempfile
        root = Path(tempfile.mkdtemp())
        project = {"id": "a" * 24, "episode_path": "/x/Алексей Горбунов/25 Сухость глаз"}
        target = razgon_bridge.episode_target(self.FakeStudio(), project, root, None)
        self.assertEqual(target.name, "aleksey-gorbunov-25-sukhost-glaz")
        linked = root / "projects" / "25"
        linked.mkdir(parents=True)
        self.assertEqual(razgon_bridge.episode_target(self.FakeStudio({"project": str(linked)}), project, root, None), linked)
        (linked / "story").mkdir()
        (linked / "story" / "studio_frames.json").write_text('{"project_id": "' + "b" * 24 + '"}', encoding="utf-8")
        with self.assertRaises(razgon_bridge.BridgeError):
            razgon_bridge.episode_target(self.FakeStudio(), project, root, "25")


class MixedTailTest(unittest.TestCase):
    """A mixed episode's held copies are made while the other frames still render, and the cached ones at once."""

    def test_tails_follow_each_finished_frame_and_keep_the_film_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            razgon = Path(tmp) / "projects" / "film"
            (razgon / "build" / "studio").mkdir(parents=True)
            frames = [{"number": n, "start": n - 1.0, "end": float(n)} for n in (1, 2, 3)]
            cached = razgon_bridge.frame_clip(razgon, 2)
            cached.write_bytes(b"old clip")
            order = []

            def ffmpeg(command, **_):
                source, target = Path(command[command.index("-i") + 1]), Path(command[-1])
                order.append(("tail", source.stem))
                target.write_bytes(b"held")

            def render(_razgon, todo, _fps, _workers, _jobs, done, **_):
                for frame in todo:
                    razgon_bridge.frame_clip(razgon, frame["number"]).write_bytes(b"clip")
                    order.append(("drawn", frame["number"]))
                    done(frame)

            events = []
            with patch.object(razgon_bridge, "check_project", return_value=[]), \
                 patch.object(razgon_bridge, "load_link", return_value=({"fps": 25, "frames": frames}, None, None)), \
                 patch.object(razgon_bridge, "picture_fingerprints", return_value={1: "a", 2: "b", 3: "c"}), \
                 patch.object(razgon_bridge, "fresh_clip", side_effect=lambda r, f, fps, p: f["number"] == 2), \
                 patch.object(razgon_bridge, "video_encoder", return_value=("-c:v", "libx264")), \
                 patch.object(razgon_bridge, "render_many", side_effect=render), \
                 patch.object(razgon_bridge.subprocess, "run", side_effect=ffmpeg), \
                 patch("builtins.print", side_effect=lambda line, **_: events.append(json.loads(line))):
                razgon_bridge.studio_frames(SimpleNamespace(razgon=str(razgon), numbers="1,2,3", workers=None, jobs=2))
            last = events[-1]
            self.assertEqual(last["stage"], "razgon_frames_done")
            self.assertEqual(list(last["clips"]), ["1", "2", "3"])
            self.assertTrue(all(path.endswith("_tail.mp4") for path in last["clips"].values()))
            self.assertEqual(sorted(stem for kind, stem in order if kind == "tail"), ["frame_001", "frame_002", "frame_003"])
            self.assertEqual([n for kind, n in order if kind == "drawn"], [1, 3])   # the cached frame 2 is not drawn again


class BridgeSpeedTest(unittest.TestCase):
    """25 November 2026: the same answers with fewer reads, probes and Studio revisions."""

    def test_words_by_bisection_equal_the_scan(self):
        import random
        rng = random.Random(4)
        t, words = 0.0, []
        for _ in range(400):
            a = t + rng.random() * .3; b = a + rng.random() * .6; t = b
            words.append({"text": "w", "start": a, "end": b})
        spoken = razgon_bridge.words_between(words)
        unsorted = razgon_bridge.words_between(list(reversed(words)))
        for _ in range(300):
            a = rng.random() * t; b = a + rng.random() * 20
            scan = [w for w in words if float(w["end"]) > a and float(w["start"]) < b]
            self.assertEqual(spoken(a, b), scan)
            self.assertEqual(unsorted(a, b), list(reversed(scan)))

    def test_seams_off_the_video_frame_are_reported(self):
        link = {"fps": 25, "frames": [{"number": 79, "start": 817.07, "end": 835.29}, {"number": 80, "start": 835.29, "end": 851.123}]}
        story = {"shots": [{"id": "f079s01", "start": 817.07, "end": 835.29}, {"id": "f080s01", "start": 835.29, "end": 851.123}]}
        self.assertEqual(razgon_bridge.seam_drift(link, story), [("f080s01", 835.29, 835.28)])
        story["shots"][1]["start"] = story["shots"][0]["end"] = 835.28
        self.assertEqual(razgon_bridge.seam_drift(link, story), [])

    def test_a_stamped_clip_is_fresh_without_ffprobe_and_counted_once(self):
        with tempfile.TemporaryDirectory() as folder:
            razgon = Path(folder)
            frame = {"number": 1, "start": 0.0, "end": 2.0}
            clip = razgon_bridge.frame_clip(razgon, 1); clip.parent.mkdir(parents=True); clip.write_bytes(b"clip")
            razgon_bridge.write_json(clip.with_suffix(".json"), razgon_bridge.frame_stamp(25, frame, "pic"))   # an older stamp
            with patch.object(razgon_bridge, "_probe_frames", return_value=50) as probe:
                self.assertEqual(razgon_bridge.fresh_clip(razgon, frame, 25, "pic"), clip)
                self.assertEqual(razgon_bridge.fresh_clip(razgon, frame, 25, "pic"), clip)   # the stamp now knows the clip
                self.assertEqual(razgon_bridge.video_frame_count(clip), 50)
                self.assertEqual(probe.call_count, 1)
                self.assertIsNone(razgon_bridge.fresh_clip(razgon, frame, 25, "other picture"))
                clip.write_bytes(b"another clip")
                razgon_bridge.fresh_clip(razgon, frame, 25, "pic")
                self.assertEqual(probe.call_count, 2)                                       # a changed clip is counted again

    def test_hashes_are_shared_with_the_next_process_and_unchanged_json_is_not_rewritten(self):
        with tempfile.TemporaryDirectory() as folder:
            razgon = Path(folder); voice = razgon / "voice.flac"; voice.write_bytes(b"voice")
            with razgon_bridge.remembered_hashes(razgon):
                first = razgon_bridge.content_hash(voice)
            razgon_bridge._HASHES.clear()
            with razgon_bridge.remembered_hashes(razgon), patch.object(Path, "open", side_effect=AssertionError("read again")):
                self.assertEqual(razgon_bridge.content_hash(voice), first)
            target = razgon / "a.json"
            razgon_bridge.write_json(target, {"x": 1}); os.utime(target, ns=(1, 1))
            razgon_bridge.write_json(target, {"x": 1})
            self.assertEqual(target.stat().st_mtime_ns, 1)
            razgon_bridge.write_json(target, {"x": 2})
            self.assertEqual(json.loads(target.read_text()), {"x": 2})

    def test_moved_blocks_and_the_voice_go_in_one_batch_then_one_grouping(self):
        link = {"project_id": "p", "fps": 25, "duration": 8.0,
                "frames": [{"number": 1, "start": 0.0, "end": 4.0}, {"number": 2, "start": 4.0, "end": 8.0}]}
        moved = {"id": "old2", "kind": "animation", "title": "Razgon · кадр 002", "start": 5.0, "duration": 3.0}
        project = {"id": "p", "tracks": [{"id": "t1", "clips": [moved]}], "scene_groups": []}
        studio = FakeStudio(project)
        calls = []
        batch = studio.batch
        studio.batch = lambda project, actions: calls.append([a["type"] for a in actions]) or batch(project, actions)
        voice = [{"type": "add_clip", "payload": {"layer_id": "t1", "kind": "audio", "asset_id": "v", "start": 0, "duration": 8.0, "title": "Озвучка"}}]
        razgon_bridge.ensure_frame_slots(studio, Path("/tmp/razgon"), link, project, before=voice)
        self.assertEqual(calls, [["add_clip", "add_clip", "add_clip", "delete_clip"], ["group_clips", "group_clips"]])
        blocks = sorted((c["title"], c["start"]) for c in project["tracks"][0]["clips"] if c["title"].startswith("Razgon"))
        self.assertEqual(blocks, [("Razgon · кадр 001", 0.0), ("Razgon · кадр 002", 4.0)])


class CoverFramesTest(unittest.TestCase):
    def test_a_transition_tail_is_covered_by_whole_frames_rounded_up(self):
        # Andromeda 25 → 26: 0.58 s after the seam is 14.5 frames; the engine counts 15, round() gave 14
        self.assertEqual(razgon_bridge.cover_frames(0.58, 25), 15)
        self.assertEqual(razgon_bridge.cover_frames(0.56, 25), 14)
        self.assertEqual(razgon_bridge.cover_frames(0.5, 25), 13)
        self.assertEqual(razgon_bridge.cover_frames(0.0, 25), 0)

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import store  # noqa: E402
import thumbnail_gen  # noqa: E402


class ThumbnailTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.episode = base / "What If" / "05 Test"
        self.episode.mkdir(parents=True)
        (base / "What If" / "Еталон стилю").mkdir()
        Image.new("RGB", (32, 18)).save(base / "What If" / "Еталон стилю" / "Референс кадру 1.png")
        (base / "What If" / "Еталон стилю" / "Еталон промпт прев'ю.txt").write_text('YouTube thumbnail for "DAY 365".', encoding="utf-8")
        self.project = {"id": "f" * 24, "name": "05 Test", "episode_path": str(self.episode)}
        self.studio = base / "studio"                     # the studio's own project folder
        self.studio.mkdir()
        for item in (patch.object(store, "load_project", return_value=self.project),
                     patch.object(store, "load_project_plan", return_value={"spoken_script": "Your eyes dry out."}),
                     patch.object(thumbnail_gen, "job_path", return_value=base / "job.json"),
                     patch.object(store, "project_dir", return_value=self.studio),
                     patch.object(thumbnail_gen.director, "executable", return_value=Path("claude"))):
            item.start()
            self.addCleanup(item.stop)
        thumbnail_gen.ACTIVE.clear()

    def test_defaults_take_the_first_ab_title_and_the_spoken_script(self):
        self.assertEqual(thumbnail_gen.defaults(self.project["id"])["title"], "05 Test")
        (self.episode / "Метаданные.txt").write_text("ТАЙТЛИ (3 варіанти)\n\nWhat If You Never Blinked?\nЩо, якщо...\n", encoding="utf-8")
        data = thumbnail_gen.defaults(self.project["id"])
        self.assertEqual((data["title"], data["script"], data["preview"]), ("What If You Never Blinked?", "Your eyes dry out.", False))

    def test_retired_writer_is_not_offered_or_started_for_new_or_cloned_thumbnails(self):
        pid = self.project['id']
        self.assertEqual(thumbnail_gen.defaults(pid)['writers'], ['claude_openrouter'])
        with patch.object(thumbnail_gen.threading, 'Thread') as worker:
            for source in ('', 'abcdefghijk'):
                with self.subTest(source=source), self.assertRaisesRegex(store.StudioError, 'Codex або Claude'):
                    thumbnail_gen.start(pid, 'Title', 'Script', writer='deepseek', reference_id=source)
            worker.assert_not_called()

    def test_claude_gets_the_title_wishes_script_and_the_channels_approved_prompts(self):
        refs = thumbnail_gen.references(self.episode)
        text = thumbnail_gen.brief("What If?", "The script.", "big word DRY", self.episode, refs)
        self.assertNotIn("під логотип", text)   # no corner is kept for a logo any more (16 November 2026)
        for part in ('"What If?"', "big word DRY", "The script.", "правий нижній кут вільний", 'thumbnail for "DAY 365"', "Референс кадру 1.png", "тільки самим промптом"):
            self.assertIn(part, text)
        self.assertNotIn("Побажання автора", thumbnail_gen.brief("T", "S", "  ", self.episode, refs))
        drawing = thumbnail_gen.drawing("A neon close-up.", "Превью v2.png")
        self.assertTrue(drawing.startswith("A neon close-up."))
        self.assertIn('"Превью v2.png"', drawing)

    def test_the_channels_recent_layouts_are_told_as_what_not_to_repeat(self):
        # 28 November 2026: every Antropov cover came out the host on the right pointing left with a caption top left
        keep = self.studio / "keep"; keep.mkdir()
        (keep / "Превью v2.png").write_bytes(b"cover"); (keep / "Превью.png").write_bytes(b"cover")
        (keep / "Промпт прев'ю v2.txt").write_text("Host on the right   pointing left. " + "x" * 2000)
        with patch.object(thumbnail_gen, "keep_dir", return_value=keep), \
             patch.object(thumbnail_gen, "style_sources", return_value=["a" * 24]):
            old = thumbnail_gen.recent_layouts({"id": "x", "channel_id": "c"})
            self.assertEqual(old[0][:34], "Host on the right pointing left. x")   # an older cover: its saved prompt's start
            self.assertLessEqual(len(old[0]), 600)
            thumbnail_gen.layout_path("a" * 24, 2).write_text("Порівняння навпіл, ведучий ліворуч.\n")
            self.assertEqual(thumbnail_gen.recent_layouts({"id": "x", "channel_id": "c"}), ["Порівняння навпіл, ведучий ліворуч."])
        self.assertEqual(thumbnail_gen.recent_layouts({"id": "x"}), [])
        text = thumbnail_gen.brief("T", "S", "", self.episode, [], ["Ведучий праворуч вказує пальцем."])
        for part in ("- Ведучий праворуч вказує пальцем.", "не зразок, а те, чого не повторювати", "КОМПОЗИЦІЯ:"):
            self.assertIn(part, text)
        self.assertNotIn("КОМПОЗИЦІЯ:", thumbnail_gen.brief("T", "S", "", self.episode, []))
        prompt, layout = thumbnail_gen.split_layout("A doctor on the left.\n\n**КОМПОЗИЦІЯ: крупний предмет по центру.**\n")
        self.assertEqual((prompt, layout), ("A doctor on the left.", "крупний предмет по центру."))
        self.assertEqual(thumbnail_gen.split_layout("Just a prompt."), ("Just a prompt.", ""))

    def test_trending_codex_gets_english_rules_and_original_language_content(self):
        text = thumbnail_gen.trending("Що буде завтра?", "Українська озвучка.", "Більше емоції", "Превью v2.png")
        for part in ("40-70%", "Signal colours", "Peak action", "Concrete stakes", "Atmospheric integration",
                     "Title and image synergy", "same language", "Що буде завтра?", "Українська озвучка.",
                     "Більше емоції", '"Превью v2.png"', "Choose one clear"):
            self.assertIn(part, text)

    def test_trending_goes_directly_to_codex_and_is_saved_as_a_new_version(self):
        self.project['channel_id']='c'*16
        with self.tools(), patch.object(thumbnail_gen, "write_prompt") as claude, \
             patch("agent_storage.get_memory", return_value="Shared visual rules use soft daylight"):
            thumbnail_gen.run(self.project["id"], "Що буде завтра?", "Текст ролика.", "Велике обличчя", writer="trending")
        claude.assert_not_called()
        self.assertEqual(len(self.calls), 1)
        command, sent = self.calls[0]
        self.assertIn("exec", command)
        self.assertIn("40-70%", sent["input"])
        self.assertNotIn("Shared visual rules use soft daylight", sent["input"])   # Agent memory stays out of thumbnails
        self.assertIn("Що буде завтра?", sent["input"])
        self.assertEqual(thumbnail_gen.state(self.project["id"])["prompt_cost_usd"], 0)
        self.assertEqual(thumbnail_gen.versions(self.project["id"])[0]["writer"], "trending")

    def test_trending_start_skips_prompt_stage_and_disallows_edit_base(self):
        self.made_frames(2)
        with patch.object(thumbnail_gen, "CODEX", Path(sys.executable)), patch.object(thumbnail_gen.threading, "Thread") as thread:
            job = thumbnail_gen.start(self.project["id"], "T", "S", writer="trending")
        self.assertEqual((job["writer"], job["drawer"], job["stage"]), ("trending", "codex", "drawing"))
        self.assertEqual(thread.call_args.kwargs["args"][4], "trending")

    def test_host_reference_and_opt_out_reach_each_thumbnail_writer_and_codex(self):
        import channel_hero
        hero=Path(self.tmp.name)/'host.png';Image.new('RGB',(16,16),'green').save(hero)
        for writer in ('claude','trending'):
            for enabled in (True,False):
                for image in (self.studio/'preview').glob('*.png'):
                    image.unlink()
                with self.subTest(writer=writer,enabled=enabled), self.tools(), \
                     patch.object(thumbnail_gen.director,'channel_settings',return_value={'thumbnail_wishes':'CHANNEL THUMBNAIL STYLE'}), \
                     patch.object(channel_hero,'prepare',return_value=(hero if enabled else None,'\nHOST INCLUDED\n' if enabled else '\nHOST EXCLUDED\n')) as prepared, \
                     patch.object(thumbnail_gen,'write_prompt',return_value=('A carefully designed thumbnail. '*10,{})) as claude:
                    thumbnail_gen.run(self.project['id'],'T','S','',writer=writer,use_hero=enabled)
                    self.assertEqual(thumbnail_gen.state(self.project['id'])['status'],'done')
                    self.assertEqual(prepared.call_args.args[-1],enabled)
                    command,sent=self.calls[-1]
                    self.assertEqual(str(hero) in command,enabled)
                    self.assertIn('HOST INCLUDED' if enabled else 'HOST EXCLUDED',sent['input'])
                    self.assertIn('CHANNEL THUMBNAIL STYLE',sent['input'])
                    if writer=='claude':
                        self.assertIn('HOST INCLUDED' if enabled else 'HOST EXCLUDED',claude.call_args.args[0])
                        self.assertIn('CHANNEL THUMBNAIL STYLE',claude.call_args.args[0])
                    else:
                        self.assertIn('CHANNEL THUMBNAIL STYLE',sent['input'])

    def test_edit_uses_only_selected_image_and_preserves_old_versions(self):
        work=thumbnail_gen.keep_dir(self.project['id']);work.mkdir()
        selected=work/'Превью v1.png';Image.new('RGB',(16,9),'red').save(selected)
        Image.new('RGB',(16,9),'green').save(work/'Превью v2.png')
        original=selected.read_bytes();calls=[]
        def draw(command,**kwargs):
            calls.append((command,kwargs['input']))
            Image.new('RGB',(16,9),'blue').save(work/'Превью v3.png')
            return subprocess.CompletedProcess(command,0,'','')
        with patch.object(subprocess,'run',side_effect=draw),patch.object(thumbnail_gen,'write_prompt') as writer, \
             patch.object(thumbnail_gen.director,'channel_settings',return_value={'thumbnail_wishes':'DO NOT ADD THIS TO EDITS'}):
            thumbnail_gen.run(self.project['id'],'T','S','Make the phone larger',base=selected.name)
        writer.assert_not_called()
        self.assertEqual(len(calls),1)
        command,prompt=calls[0]
        self.assertEqual(command.count('-i'),1)
        self.assertEqual(command[command.index('-i')+1],str(selected))
        self.assertIn('Make the phone larger',prompt)
        self.assertNotIn('DO NOT ADD THIS',prompt)
        self.assertEqual(selected.read_bytes(),original)
        self.assertEqual([item['number'] for item in thumbnail_gen.versions(self.project['id'])],[3,2,1])
        self.assertEqual(thumbnail_gen.state(self.project['id'])['status'],'done')

    def test_edit_current_cover_is_archived_without_requiring_video_frames(self):
        Image.new('RGB',(16,9),'red').save(self.episode/'Превью.png')
        with patch.object(thumbnail_gen,'CODEX',Path(sys.executable)),patch.object(thumbnail_gen.threading,'Thread') as thread:
            job=thumbnail_gen.start(self.project['id'],'T','S','Bigger title',base='current')
        self.assertEqual(job['base'],'Превью до v1.png')
        self.assertTrue(thumbnail_gen.version_file(self.project['id'],job['base']).is_file())
        self.assertEqual(thread.call_args.kwargs['args'][5],job['base'])
        thumbnail_gen.ACTIVE.clear()
        for base in ('../Превью.png',123,''):
            with self.subTest(base=base),self.assertRaises(store.StudioError):
                thumbnail_gen.start(self.project['id'],'T','S','Change',base=base)

    def tools(self, picture=True, answer=None, metadata=False):
        """Claude Code answers with a prompt, Codex saves the picture; each call is recorded."""
        self.calls = []
        self.draw_workspaces = []
        def run(command, **kwargs):
            self.calls.append((command, kwargs))
            if command[0] == "claude":
                reply = answer or {"result": "A neon close-up of the frozen hero. " * 8, "total_cost_usd": 0.2}
                return subprocess.CompletedProcess(command, 0, json.dumps(reply), "")
            if '--output-last-message' in command:
                Path(command[command.index('--output-last-message') + 1]).write_text('A new scene with an older channel host and clear medical objects. Exact lettering: "5 МИНУТ". Original camera angle, lighting and environment. ' * 3)
                return subprocess.CompletedProcess(command, 0, 'prompt written', '')
            self.draw_workspaces.append({p.name for p in Path(kwargs['cwd']).iterdir()})
            if not (self.studio / 'idea-reference.json').is_file(): self.assertIn('-i', command)
            if picture:
                path = Path(kwargs["cwd"]) / "Превью v1.png"
                Image.new("RGB", (16, 9), (0, 0, 255)).save(path)
                if metadata:
                    from test_image_delivery import png_chunk
                    raw = path.read_bytes()
                    path.write_bytes(raw[:33] + png_chunk(b'caBX', b'c2pa.test') + raw[33:])
            return subprocess.CompletedProcess(command, 0 if picture else 1, "ok", "" if picture else "quota")
        # OpenRouter stands in only when Codex gives no picture; a test never reaches the real service
        self.openrouter_calls = []
        def openrouter(pid, prompt, refs):
            self.openrouter_calls.append(prompt)
            if self.openrouter_picture:
                buffer = __import__('io').BytesIO();Image.new("RGB", (16, 9), (0, 255, 0)).save(buffer, "PNG")
                return {"png": buffer.getvalue(), "model": "test-model", "cost": 0.01}
            raise store.StudioError("OpenRouter: no funds")
        stack = __import__('contextlib').ExitStack()
        stack.enter_context(patch.object(subprocess, "run", side_effect=run))
        stack.enter_context(patch.object(__import__('openrouter_images'), "draw_thumbnail", side_effect=openrouter))
        return stack

    def test_all_clone_writers_pass_the_authored_prompt_and_channel_wishes_to_a_fresh_drawing_session(self):
        Image.new('RGB', (64, 36)).save(self.studio / 'idea-reference.jpg')
        store.atomic_json(self.studio / 'idea-reference.json', {'title': 'Source'})
        produced = 'An original scene with a new camera angle. Exact lettering: "5 МИНУТ". ' * 4
        for writer in ('claude', 'trending'):
            with self.subTest(writer=writer), self.tools(), \
                 patch.object(thumbnail_gen.channel_hero, 'prepare', return_value=(None, '')), \
                 patch.object(thumbnail_gen.director, 'channel_settings', return_value={'thumbnail_wishes': 'UNRELATED CHANNEL WISH'}), \
                 patch.object(thumbnail_gen, 'brief', side_effect=AssertionError('ordinary brief must not run')), \
                 patch.object(thumbnail_gen, 'trending', side_effect=AssertionError('new concept rules must not run')), \
                 patch.object(thumbnail_gen, 'write_prompt', return_value=(produced, {})) as claude, \
                 patch.object(thumbnail_gen, 'write_prompt_codex', return_value=(produced, {})) as codex:
                thumbnail_gen.run(self.project['id'], 'Context title', 'Unrelated script', 'Change only the background to blue', writer=writer)
                self.assertEqual(thumbnail_gen.state(self.project['id'])['status'], 'done')
                command, drawing = self.calls[-1]
                self.assertIn(produced.strip(), drawing['input'])
                self.assertNotIn('-i', command)
                self.assertNotIn('idea-reference.jpg', drawing['input'])
                # the channel's thumbnail wishes hold for every clone (user, 22 November 2026: «в будь-якому випадку ми
                # маємо враховувати побажання канала для прев'ю»)
                self.assertIn('UNRELATED CHANNEL WISH', drawing['input'])
                self.assertNotIn('Unrelated script', drawing['input'])
                self.assertNotEqual(drawing['cwd'], thumbnail_gen.keep_dir(self.project['id']))
                self.assertEqual(self.draw_workspaces, [set()])
                author = codex if writer == 'trending' else claude
                self.assertIn('Transcribe EVERY visible thumbnail phrase verbatim', author.call_args.args[0])
                self.assertIn('Change only the background to blue', author.call_args.args[0])
                self.assertIn('UNRELATED CHANNEL WISH', author.call_args.args[0])   # the prompt writer applies them too
                for image in thumbnail_gen.keep_dir(self.project['id']).glob('*.png'): image.unlink()

    def test_clone_host_opt_out_reaches_analysis_and_drawing_without_host_image(self):
        Image.new('RGB',(32,18)).save(self.studio/'idea-reference.jpg')
        store.atomic_json(self.studio/'idea-reference.json',{'title':'Source'})
        with self.tools(),patch.object(thumbnail_gen.channel_hero,'prepare',return_value=(None,'HOST EXCLUDED')) as prepare:
            thumbnail_gen.run(self.project['id'],'Title','Script','',writer='trending',use_hero=False)
        self.assertIs(prepare.call_args.args[2],False)
        self.assertEqual(thumbnail_gen.state(self.project['id'])['status'],'done')
        self.assertEqual(self.draw_workspaces,[set()])
        self.assertIn('HOST EXCLUDED',self.calls[-1][1]['input'])

    def test_codex_clone_separates_source_analysis_from_drawing_and_obeys_explicit_host(self):
        Image.new('RGB', (32, 18)).save(self.studio / 'idea-reference.jpg')
        store.atomic_json(self.studio / 'idea-reference.json', {'title': 'Source'})
        work = thumbnail_gen.keep_dir(self.project['id']);work.mkdir()
        hero = work / 'Головний герой.png';Image.new('RGB', (16, 16)).save(hero)
        with self.tools(), patch.object(thumbnail_gen.channel_hero, 'prepare', return_value=(hero, 'Include this recognizable person prominently')) as prepared, \
             patch.object(thumbnail_gen, 'frame_stills') as frames, patch.object(thumbnail_gen, 'write_prompt') as writer:
            thumbnail_gen.run(self.project['id'], 'Our title', 'Our script', '', writer='trending', use_hero=True)
        self.assertEqual(thumbnail_gen.state(self.project['id'])['status'], 'done')
        self.assertEqual(len(self.calls), 2);frames.assert_not_called();writer.assert_not_called();self.assertIs(prepared.call_args.args[2], True)
        command, sent = self.calls[0]
        self.assertIn(str(work / 'idea-reference.jpg'), command)
        self.assertIn(str(hero), command)
        self.assertIn('neutral story subject', sent['input'])
        self.assertIn('ear-and-nose coordination exercise', sent['input'])
        self.assertIn('Replace this demonstrator with our attached channel hero', sent['input'])
        self.assertIn('people-free', sent['input'])
        self.assertIn('Include this recognizable person prominently', sent['input'])
        draw_command, draw_sent = self.calls[1]
        self.assertNotIn(str(work / 'idea-reference.jpg'), draw_command)
        self.assertIn('--ephemeral', draw_command)
        self.assertNotEqual(draw_sent['cwd'], work)
        self.assertEqual(self.draw_workspaces, [{'Головний герой.png'}])
        self.assertNotIn('idea-reference.jpg', draw_sent['input'])
        self.assertIn('EXPLICIT HOST CHOICE FOR THIS IMAGE',draw_sent['input'])
        thumbnail_gen.ACTIVE.clear()
        with patch.object(thumbnail_gen, 'CODEX' , Path(sys.executable)), patch.object(thumbnail_gen.threading, 'Thread'):
            self.assertEqual(thumbnail_gen.start(self.project['id'], 'Our title', 'Our script')['status'], 'running')

    def test_a_run_keeps_the_old_thumbnail_and_puts_the_new_one_in_place(self):
        Image.new("RGB", (16, 9), (255, 0, 0)).save(self.episode / "Превью.png")
        thumbnail_gen.ACTIVE.add(self.project["id"])
        with self.tools():
            thumbnail_gen.run(self.project["id"], "T", "S", "")
        (claude, _), (codex, sent) = self.calls
        self.assertIn("--allowedTools", claude)
        self.assertIn(str(self.studio / "preview"), claude)                             # Claude may read the stills there
        self.assertTrue(sent["input"].startswith("A neon close-up of the frozen hero."))   # Codex draws Claude's prompt
        self.assertEqual(thumbnail_gen.state(self.project["id"])["status"], "done")
        kept = self.studio / "preview"                                                  # the studio's own copy
        self.assertEqual(Image.open(kept / "Превью.png").getpixel((0, 0)), (0, 0, 255))
        self.assertEqual(Image.open(kept / "Превью до v1.png").getpixel((0, 0)), (255, 0, 0))
        self.assertTrue((kept / "Лог генерації v1.txt").is_file())
        # the episode folder gets its copy and the prompt, as the channel rules ask
        self.assertEqual(Image.open(self.episode / "Превью.png").getpixel((0, 0)), (0, 0, 255))
        self.assertTrue((self.episode / "Превью" / "Промпт прев'ю v1.txt").read_text(encoding="utf-8").startswith("A neon close-up"))

    def test_the_thumbnail_outlives_the_episode_folder(self):
        Image.new("RGB", (16, 9), (0, 200, 0)).save(self.episode / "Превью.jpg")
        kept = thumbnail_gen.preview(self.project)                                     # copied in on first sight
        self.assertEqual(kept, self.studio / "preview" / "Превью.png")
        shutil.rmtree(self.episode)
        self.assertEqual(thumbnail_gen.preview(self.project), kept)
        self.assertEqual(Image.open(kept).getpixel((0, 0))[1], 200)
        self.assertEqual(thumbnail_gen.defaults(self.project["id"])["title"], "05 Test")
        self.made_frames(2)
        thumbnail_gen.ACTIVE.clear()
        with self.tools():
            thumbnail_gen.run(self.project["id"], "T", "S", "")                           # a new one is made without it
        self.assertEqual(thumbnail_gen.state(self.project["id"])["status"], "done")
        self.assertFalse(self.episode.exists())

    def test_generation_and_choice_deliver_clean_copies_without_reimporting_them(self):
        with self.tools(metadata=True):
            thumbnail_gen.run(self.project['id'], 'T', 'S', '')
        work = self.studio/'preview'
        original = (work/'Превью v1.png').read_bytes()
        self.assertIn(b'caBX', original)
        self.assertEqual((work/'Превью.png').read_bytes(), original)
        self.assertNotIn(b'caBX', (self.episode/'Превью.png').read_bytes())
        self.assertFalse((self.episode/'Превью').exists())
        thumbnail_gen.choose(self.project['id'], 'Превью v1.png')
        thumbnail_gen.preview(self.project)
        self.assertEqual((work/'Превью.png').read_bytes(), original)
        self.assertEqual((work/'Превью v1.png').read_bytes(), original)
        self.assertNotIn(b'caBX', (self.episode/'Превью.png').read_bytes())

    openrouter_picture = False

    def test_own_style_clone_keeps_the_idea_but_not_the_competitors_layout(self):
        # user, 23 November 2026: «склонувало один в один майже прев'ю… кольори такі самі і дизайн, але не повністю
        # композицію… кожна прев'ю була унікальна»
        mine = thumbnail_gen.clone_brief("T", "", "v1.png", [], own_style=True)
        self.assertIn("Do NOT reproduce its composition", mine)
        self.assertIn("unique", mine)
        self.assertLess(mine.index("Keep the same topic"), mine.index("OUR STYLE OVERRIDES"))   # said last, it wins
        self.assertNotIn("OUR STYLE OVERRIDES", thumbnail_gen.clone_brief("T", "", "v1.png", []))

    def test_every_clone_is_better_designed_yet_close_to_its_source(self):
        # user, 26 November 2026: «ми робимо його краще… сучасніше… але… схоже, по тексту, по композиції або по кольорам»
        brief = thumbnail_gen.clone_brief("T", "", "v1.png", [])
        self.assertIn("DESIGN UPGRADE, ALWAYS", brief)
        self.assertIn("roughly the same composition", brief)
        self.assertLess(brief.index("Keep the same topic"), brief.index("DESIGN UPGRADE"))

    def test_codex_without_a_picture_hands_the_drawing_to_openrouter(self):
        # user, 22 November 2026: «кодекс в першу чергу… якшо не то опен роутер на замене»
        thumbnail_gen.ACTIVE.add(self.project["id"])
        self.openrouter_picture = True
        with self.tools(picture=False):
            thumbnail_gen.run(self.project["id"], "T", "S", "")
        self.assertEqual(thumbnail_gen.state(self.project["id"])["status"], "done")
        self.assertEqual(len(self.openrouter_calls), 1)
        self.assertTrue(any(c[0][0] != "claude" for c in self.calls))   # Codex was asked first

    def test_a_run_without_a_picture_fails_and_changes_nothing(self):
        thumbnail_gen.ACTIVE.add(self.project["id"])
        with self.tools(picture=False):
            thumbnail_gen.run(self.project["id"], "T", "S", "")
        result = thumbnail_gen.state(self.project["id"])
        self.assertEqual(result["status"], "failed")
        self.assertIn("quota", result["error"])
        self.assertFalse((self.episode / "Превью.png").exists())
        self.assertFalse((self.studio / "preview" / "Превью.png").exists())

    def test_the_claude_limit_switches_prompt_and_drawing_to_codex(self):
        thumbnail_gen.ACTIVE.add(self.project["id"])
        limit = {"is_error": True, "api_error": "usage_limit_reached", "result": "You've hit your session limit · resets 3pm"}
        with self.tools(answer=limit):
            thumbnail_gen.run(self.project["id"], "T", "S", "")
        self.assertEqual(len(self.calls), 3)
        self.assertIn('--output-last-message', self.calls[1][0])
        self.assertIn('Превью v1.png', self.calls[2][1]['input'])
        result = thumbnail_gen.state(self.project["id"])
        self.assertEqual(result['status'], 'done')
        self.assertIn("оновиться о 15:00", result["fallback_reason"])

    def made_frames(self, count):
        media = Path(self.tmp.name) / "media"
        media.mkdir(exist_ok=True)
        self.project["assets"], clips = [], []
        for number in range(1, count + 1):
            Image.new("RGB", (16, 9), (number * 20, 0, 0)).save(media / f"frame_{number:03d}.png")
            self.project["assets"].append({"id": f"a{number}", "path": str(media / f"frame_{number:03d}.png")})
            clips.append({"kind": "image", "asset_id": f"a{number}", "start": number * 10, "duration": 10, "title": f"Razgon · кадр {number:03d}"})
        clips.append({"kind": "image", "asset_id": "logo", "start": 0, "duration": 99, "title": "Логотип каналу"})
        self.project["tracks"] = [{"clips": clips}]

    def test_the_video_s_own_frames_are_the_style_reference(self):
        self.made_frames(5)
        work = Path(self.tmp.name) / "work"
        work.mkdir()
        stills = thumbnail_gen.frame_stills(self.project, work)
        self.assertEqual([path.name for path in stills], ["Кадр ролику 1.png", "Кадр ролику 2.png", "Кадр ролику 3.png"])
        self.assertEqual([Image.open(path).getpixel((0, 0))[0] for path in stills], [20, 60, 100])   # first, middle, last

    def logo_run(self, setting, base=None, wishes=''):
        """One run with the channel logo set as `setting`; Codex draws a 320×180 blue picture."""
        import channel_branding
        logo = Path(self.tmp.name) / 'logo.png'
        Image.new('RGBA', (40, 20), (255, 255, 0, 255)).save(logo)
        self.project['channel_id'] = 'c' * 16
        work = thumbnail_gen.keep_dir(self.project['id']); work.mkdir(exist_ok=True)
        calls = []
        def draw(command, **kwargs):
            calls.append((command, kwargs['input']))
            if command[0] == 'claude':
                return subprocess.CompletedProcess(command, 0, json.dumps({'result': 'A neon close-up of the hero. ' * 8}), '')
            number = 1 + len(list(work.glob('Превью v*.png')))
            Image.new('RGB', (320, 180), (0, 0, 255)).save(Path(kwargs['cwd']) / f'Превью v{number}.png')
            return subprocess.CompletedProcess(command, 0, '', '')
        with patch.object(subprocess, 'run', side_effect=draw), patch.object(channel_branding, 'logo_path', return_value=logo), \
             patch.object(thumbnail_gen.director, 'channel_settings', return_value={'thumbnail_logo': setting}):
            thumbnail_gen.run(self.project['id'], 'T', 'S', wishes, base=base)
        self.assertEqual(thumbnail_gen.state(self.project['id'])['status'], 'done')
        return work, calls

    @patch('thumbnail_logo.ENABLED', True)   # the switched-off logo code, kept for older pictures
    def test_a_corner_logo_is_laid_by_the_studio_and_an_edit_starts_from_the_picture_without_it(self):
        # user, 15 November 2026: «прикріпляти до прев'ю логотип… в якому углі я хочу»
        work, calls = self.logo_run({'enabled': True, 'position': 'top-right', 'size': 10})
        command, sent = calls[-1]
        self.assertIn('keep the top right corner', sent)
        self.assertNotIn('Логотип каналу.png', ' '.join(command))
        made = Image.open(work / 'Превью v1.png')
        self.assertEqual(made.getpixel((300, 15)), (255, 255, 0))     # the logo, 32 px wide, 10 px from the right
        self.assertEqual(made.getpixel((20, 160)), (0, 0, 255))
        self.assertEqual(Image.open(work / 'Без логотипа' / 'Превью v1.png').getpixel((300, 15)), (0, 0, 255))
        self.assertEqual(Image.open(self.episode / 'Превью.png').getpixel((300, 15)), (255, 255, 0))
        self.assertEqual([item['number'] for item in thumbnail_gen.versions(self.project['id'])], [1])
        work, calls = self.logo_run({'enabled': True, 'position': 'top-right', 'size': 10}, base='Превью v1.png', wishes='Bigger')
        command, _ = calls[-1]
        self.assertEqual(command[command.index('-i') + 1], str(work / 'Без логотипа' / 'Превью v1.png'))
        self.assertEqual(Image.open(work / 'Превью v2.png').getpixel((300, 15)), (255, 255, 0))

    @patch('thumbnail_logo.ENABLED', True)   # the switched-off logo code, kept for older pictures
    def test_an_auto_logo_goes_to_codex_with_the_prompt_and_is_not_laid_again(self):
        work, calls = self.logo_run({'enabled': True, 'position': 'auto', 'size': 14})
        command, sent = calls[-1]
        self.assertIn(str(work / 'Логотип каналу.png'), command)
        self.assertIn('where the composition has room', sent)
        self.assertEqual(Image.open(work / 'Превью v1.png').getpixel((300, 15)), (0, 0, 255))
        self.assertFalse((work / 'Без логотипа').exists())

    @patch('thumbnail_logo.ENABLED', True)   # the switched-off logo code, kept for older pictures
    def test_without_the_box_or_without_a_logo_file_nothing_changes(self):
        work, calls = self.logo_run({'enabled': False, 'position': 'top-right'})
        self.assertNotIn('LOGO', calls[-1][1])
        self.assertEqual(Image.open(work / 'Превью v1.png').getpixel((300, 15)), (0, 0, 255))
        import thumbnail_logo, channel_branding
        with patch.object(channel_branding, 'logo_path', return_value=Path(self.tmp.name) / 'none.png'):
            self.assertIsNone(thumbnail_logo.spec({'channel_id': 'c' * 16}, {'thumbnail_logo': {'enabled': True}}))

    def test_the_thumbnail_logo_is_switched_off_for_every_channel(self):
        import thumbnail_logo
        self.assertIsNone(thumbnail_logo.spec({'channel_id': 'c' * 16}, {'thumbnail_logo': {'enabled': True, 'position': 'top-right'}}))

    @patch('thumbnail_logo.ENABLED', True)   # the switched-off logo code, kept for older pictures
    def test_every_drawing_keeps_the_youtube_duration_corner_empty(self):
        # user, 15 November 2026: «правий нижній кут не нада там нічого розміщати… там ютуб показує довжину відео»
        work, calls = self.logo_run({'enabled': True, 'position': 'auto'})
        self.assertIn('YOUTUBE DURATION CORNER', calls[-1][1])
        self.assertIn('never in the bottom-right', calls[-1][1])
        work, calls = self.logo_run({'enabled': False}, base='Превью v1.png', wishes='Brighter')
        self.assertIn('YOUTUBE DURATION CORNER', calls[-1][1])
        import languages
        self.assertIn('bottom-right corner free', languages.thumbnail_brief('pl', 'T'))

    @patch('thumbnail_logo.ENABLED', True)   # the switched-off logo code, kept for older pictures
    def test_a_logo_never_goes_to_the_bottom_right_corner(self):
        import thumbnail_logo, channel_branding
        self.assertNotIn('bottom-right', thumbnail_logo.POSITIONS)
        work, calls = self.logo_run({'enabled': True, 'position': 'bottom-right', 'size': 10})   # saved before the rule
        made = Image.open(work / 'Превью v1.png')
        self.assertEqual(made.getpixel((300, 165)), (0, 0, 255))
        self.assertEqual(made.getpixel((15, 165)), (255, 255, 0))

    def test_the_setting_is_checked_when_the_channel_is_saved(self):
        import channel_branding
        channel_branding.validate({'thumbnail_logo': {'enabled': True, 'position': 'bottom-left', 'size': 12}})
        for bad in ({'enabled': 'yes'}, {'position': 'middle'}, {'size': 80}, 'on'):
            with self.subTest(bad=bad), self.assertRaises(channel_branding.BrandingError):
                channel_branding.validate({'thumbnail_logo': bad})

    def test_start_needs_a_title_and_two_made_frames(self):
        self.project['project_kind'] = 'animated'
        with self.assertRaises(store.StudioError):
            thumbnail_gen.start(self.project["id"], " ", "S")
        self.made_frames(1)
        with self.assertRaises(store.StudioError) as caught:
            thumbnail_gen.start(self.project["id"], "T", "S")
        self.assertEqual(caught.exception.status, 409)
        self.made_frames(2)

    def test_regular_project_starts_each_writer_without_frames_and_keeps_its_context(self):
        self.project['project_kind'] = 'regular'
        data = thumbnail_gen.defaults(self.project['id'])
        self.assertEqual((data['pictures'], data['min_frames'], data['creation_min_frames']), (0, 0, 0))
        for writer in ('claude', 'trending'):
            thumbnail_gen.ACTIVE.clear()
            with self.subTest(writer=writer), patch.object(thumbnail_gen, 'CODEX', Path(sys.executable)), \
                    patch.object(thumbnail_gen.threading, 'Thread') as thread:
                job = thumbnail_gen.start(self.project['id'], 'Our title', 'Full script.', 'Our wishes', writer=writer)
                self.assertEqual(job['status'], 'running')
                self.assertEqual(thread.call_args.kwargs['args'][1:5], ('Our title', 'Full script.', 'Our wishes', 'claude' if writer == 'claude_openrouter' else writer))
        thumbnail_gen.ACTIVE.clear()
        with self.assertRaisesRegex(store.StudioError, 'заголовок'):
            thumbnail_gen.start(self.project['id'], ' ', 'Full script.')

    def test_animated_frame_requirement_uses_project_kind_and_legacy_channel_fallback(self):
        self.project['project_kind'] = 'animated'
        data = thumbnail_gen.defaults(self.project['id'])
        self.assertEqual((data['min_frames'], data['creation_min_frames']), (2, 2))
        del self.project['project_kind']
        self.project['channel_id'] = 'legacy'
        with patch.object(store, 'get_channel_folder', return_value=self.episode.parent), \
                patch.object(store, 'channel_animated', return_value=True):
            self.assertEqual(thumbnail_gen.creation_min_frames(self.project), 2)
            self.project['project_kind'] = 'regular'
            self.assertEqual(thumbnail_gen.creation_min_frames(self.project), 0)

    def test_a_razgon_episode_takes_its_style_from_frames_drawn_as_code(self):
        razgon = Path(self.tmp.name) / "razgon" / "projects" / "05-test"
        (self.episode / "razgon.json").write_text(json.dumps({"razgon_root": str(razgon.parents[1]), "project": str(razgon)}), encoding="utf-8")
        (razgon / "story").mkdir(parents=True)
        (razgon / "story" / "studio_frames.json").write_text(json.dumps({"frames": [
            {"number": n, "start": (n - 1) * 10.0, "end": n * 10.0} for n in (1, 2, 3, 4)]}), encoding="utf-8")
        work = Path(self.tmp.name) / "work"
        work.mkdir()

        def render(command, **kwargs):
            out = Path(command[command.index("--dir") + 1])
            out.mkdir(parents=True, exist_ok=True)
            for t in command[command.index("--stills") + 1].split(","):
                Image.new("RGB", (16, 9), (int(float(t)), 0, 0)).save(out / f"{t}s_{t}.png")
            Image.new("RGB", (16, 9)).save(out / "sheet_01.png")
            return subprocess.CompletedProcess(command, 0)

        with patch.object(thumbnail_gen.frame_progress, "razgon_project", return_value=razgon), \
                patch.object(thumbnail_gen.frame_progress, "drawn", return_value=[1, 2, 3, 4]), \
                patch.object(thumbnail_gen.subprocess, "run", side_effect=render) as run:
            self.assertEqual(store.picture_count(self.project), 4)                     # code frames count as made
            stills = thumbnail_gen.code_stills(self.project, work)
        self.assertIn("--stills", run.call_args.args[0])
        self.assertEqual([Image.open(path).getpixel((0, 0))[0] for path in stills], [5, 25, 35])   # first, middle, last


if __name__ == "__main__":
    unittest.main()

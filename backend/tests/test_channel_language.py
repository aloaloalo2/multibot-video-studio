"""The channel's language for ideas, titles, hooks and scripts (user, 29 November 2026: a new Russian channel got its
ideas in Ukrainian)."""
import unittest
from unittest.mock import patch

import episode_ideas as e
import store


class ChannelLanguageTest(unittest.TestCase):
    def language(self, settings=None, titles=(), memory='', voice=None):
        with patch.object(store, 'get_channel_folder', lambda cid: 'folder'), \
                patch.object(store, 'read_channel_settings', lambda folder, default: settings or {}), \
                patch.object(e, 'voice_language', lambda cid: voice):
            return e.channel_language('c', {'previous_titles': list(titles), 'channel_agent_rules': memory})

    def test_the_voice_language_comes_first(self):
        self.assertEqual(self.language(titles=['Что будет, если Луна исчезнет?'], voice='pl'), 'pl')

    def test_the_voice_language_is_read_from_the_voice_settings(self):
        import tempfile, json
        from pathlib import Path
        root = Path(tempfile.mkdtemp())
        with patch.object(store, 'DATA_ROOT', root):
            self.assertIsNone(e.voice_language('c'))   # no voice saved: the voice lab's default says nothing
            (root / 'channels' / 'c' / 'voice-lab').mkdir(parents=True)
            (root / 'channels' / 'c' / 'voice-lab' / 'settings.json').write_text(json.dumps({'language': 'ru'}))
            self.assertIsNone(e.voice_language('c'))
            (root / 'channels' / 'c' / 'voice-lab' / 'settings.json').write_text(json.dumps({'language': 'pt', 'eleven_voice_id': 'chosen'}))
            self.assertEqual(e.voice_language('c'), 'pt')

    def test_titles_vote_one_by_one(self):
        titles = ['What If Every Light on Earth Went Out?', 'What If Humans Lived for 1,000 Years?',
                  'Що буде, якщо всі люди зникнуть?']
        self.assertEqual(self.language(titles=titles), 'en')

    def test_a_new_channel_takes_the_language_of_its_description(self):
        self.assertEqual(self.language({'script_wishes': 'наука доступным языком и интересно подано'}), 'ru')
        self.assertEqual(self.language(memory='Канал про космос простою мовою для всіх'), 'uk')
        self.assertIsNone(self.language())

    def test_the_brief_names_the_language(self):
        self.assertIn('Russian', e.language_line('ru'))
        self.assertEqual(e.language_line(None), '')
        self.assertIn('channel_language is ru', e.writer_brief({'channel_language': 'ru'}))


    def test_the_request_ends_in_the_channels_language(self):
        tail = e.language_tail('ru')
        self.assertIn('OUTPUT LANGUAGE: Russian', tail)
        self.assertIn('только на русском языке, не на украинском', tail)
        self.assertEqual(e.language_tail(None), '')

    def test_ukrainian_ideas_for_a_russian_channel_are_asked_again(self):
        ukrainian = ['ПЛУТОН виявився не тим, що ми думали. Що показав проліт зонда?',
                     'Чому САМОТНЯ зоря вибухнула двічі? Загадка, яку досі не розгадали',
                     'СУПУТНИК Сатурна випускає гейзери в космос. Що там під льодом?']
        russian = ['ПЛУТОН оказался не тем, чем мы думали. Что показал пролёт зонда?',
                   'Почему ОДИНОКАЯ звезда взорвалась дважды?', 'СПУТНИК Сатурна выбрасывает гейзеры в космос']
        self.assertTrue(e.wrong_language(ukrainian, 'ru'))
        self.assertFalse(e.wrong_language(russian, 'ru'))
        self.assertFalse(e.wrong_language(ukrainian, None))


    def test_eight_ideas_four_from_each_model_a_shared_subject_once(self):
        from pathlib import Path
        import tempfile
        answers = {
            'openai/gpt-6-luna': [{'title': f'ПЛАНЕТА номер {i} без звезды?', 'subject': f'rogue planet {i}'} for i in range(4)],
            'anthropic/claude-haiku-5.5': [{'title': 'КОРОНА Солнца горячее поверхности?', 'subject': 'rogue planet 0'},
                                           *({'title': f'КОЛЬЦА номер {i} моложе динозавров?', 'subject': f'rings {i}'} for i in range(3))]}
        calls = []
        def model(prompt, root, identity, *, model=None, **kw):
            calls.append(model)
            return {'ideas': answers[model]}
        with patch.object(e, 'deepseek', side_effect=model):
            rows = e.ideas_from_models('prompt', Path(tempfile.mkdtemp()), 'run', {'previous_titles': [], 'channel_language': 'ru'})
        self.assertEqual(sorted(calls), sorted(e.IDEA_MODELS))
        self.assertEqual(len(rows), 7)   # Haiku's rogue planet repeats Luna's subject
        self.assertIn('exactly 4', e.topic_prompt())

    def test_one_model_failing_leaves_the_others_ideas(self):
        from pathlib import Path
        import tempfile
        def model(prompt, root, identity, *, model=None, **kw):
            if model == 'anthropic/claude-haiku-5.5':
                raise RuntimeError('busy')
            return {'ideas': [{'title': f'ПЛАНЕТА номер {i} без звезды?'} for i in range(4)]}
        with patch.object(e, 'deepseek', side_effect=model):
            rows = e.ideas_from_models('prompt', Path(tempfile.mkdtemp()), 'run', {'previous_titles': []})
        self.assertEqual(len(rows), 4)


    def test_the_ideas_brief_carries_only_the_title_rules(self):
        rules = ('## Заголовки без двокрапок і тире, усі канали\nЛише ? і !.\n'
                 '## Числа словами в сценаріях\nСценарій пише числа словами.\n'
                 '## Три равноправных тайтла для A/B-теста\nТри тайтла.\n'
                 '## Короткие описания и три тега\nОписание.\n')
        memory = '[titles-informative-caps]\nКлючове слово капсом.\n\n[russian-scripts-yo]\nПиши ё.\n'
        brief = e.ideas_brief({'channel': 'Наука', 'channel_language': 'ru', 'youtube_script_rules': rules,
                               'claude_memory_notes': memory, 'author_writing_rules': 'Довгі правила письма',
                               'topic_exclusions': [{'title': 'Старая тема'}]})
        self.assertIn('Лише ? і !', brief)
        self.assertIn('Ключове слово капсом', brief)
        self.assertIn('Старая тема', brief)
        for absent in ('Сценарій пише числа словами', 'Три тайтла', 'Описание', 'Пиши ё', 'Довгі правила письма'):
            self.assertNotIn(absent, brief)


if __name__ == '__main__':
    unittest.main()

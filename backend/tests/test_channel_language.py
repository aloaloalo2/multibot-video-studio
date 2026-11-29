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
            (root / 'channels' / 'c' / 'voice-lab' / 'settings.json').write_text(json.dumps({'language': 'pt'}))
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


if __name__ == '__main__':
    unittest.main()

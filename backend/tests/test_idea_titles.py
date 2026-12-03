import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import episode_ideas
import store


class IdeaTitlesTest(unittest.TestCase):
    """«Власна ідея»: four titles from each idea model, the idea itself stays first in the window (22 and 29 November 2026)."""

    def test_titles_are_cleaned_and_bad_ones_dropped(self):
        answer = {'titles': [{'title': '1. Warum der Mond flieht', 'uk': 'Чому Місяць тікає'},
                             {'title': 'Mond: das Ende', 'uk': ''},                 # a colon is never a title
                             {'title': 'Die Erde verliert ihren Mond', 'uk': ''},
                             {'title': 'Was passiert mit dem Mond?', 'uk': ''},
                             {'title': 'Warum der Mond jedes Jahr wegzieht', 'uk': ''}]}
        with tempfile.TemporaryDirectory() as root, patch.object(store, 'DATA_ROOT', Path(root)), \
                patch.object(store, 'get_channel_folder', return_value=Path(root) / 'K'), \
                patch.object(store, 'read_channel_settings', return_value={}), \
                patch.object(episode_ideas.channel_topics, 'history', return_value=['Alt']), \
                patch.object(episode_ideas.agent_storage, 'get_memory', return_value=''), \
                patch.object(episode_ideas, 'deepseek', return_value=answer) as call:
            result = episode_ideas.idea_titles('c' * 16, '  Der Mond entfernt sich  ')
        self.assertEqual(result['idea'], 'Der Mond entfernt sich')
        self.assertEqual([row['title'] for row in result['titles']],
                         ['Warum der Mond flieht', 'Die Erde verliert ihren Mond', 'Was passiert mit dem Mond?', 'Warum der Mond jedes Jahr wegzieht'])
        self.assertIn('Der Mond entfernt sich', call.call_args.args[0])
        self.assertIn('Write exactly 4 YouTube titles', call.call_args.args[0])
        # both idea models were asked; their identical answers are shown once, each title with its model
        self.assertEqual({c.kwargs['model'] for c in call.call_args_list}, set(episode_ideas.IDEA_MODELS))
        self.assertEqual({row['model'] for row in result['titles']}, {episode_ideas.IDEA_MODELS[0]})

    def test_eight_titles_four_from_each_model_and_one_failing_leaves_the_other(self):
        def answer(prompt, root, identity, *, model=None, **kw):
            if model == 'fail':
                raise RuntimeError('busy')
            return {'titles': [{'title': f'{model} Titel Nummer {i} ueber den Mond', 'uk': ''} for i in range(4)]}
        with tempfile.TemporaryDirectory() as root, patch.object(store, 'DATA_ROOT', Path(root)), \
                patch.object(store, 'get_channel_folder', return_value=Path(root) / 'K'), \
                patch.object(store, 'read_channel_settings', return_value={}), \
                patch.object(episode_ideas.channel_topics, 'history', return_value=['Alt']), \
                patch.object(episode_ideas.agent_storage, 'get_memory', return_value=''), \
                patch.object(episode_ideas, 'deepseek', side_effect=answer):
            both = episode_ideas.idea_titles('c' * 16, 'Der Mond entfernt sich')
            with patch.object(episode_ideas, 'IDEA_MODELS', ('openai/gpt-6-luna', 'fail')):
                one = episode_ideas.idea_titles('c' * 16, 'Der Mond entfernt sich')
        self.assertEqual(len(both['titles']), 8)
        self.assertEqual([row['model'] for row in one['titles']], ['openai/gpt-6-luna'] * 4)

    def test_a_stream_without_music_asks_titles_that_say_so(self):
        answer = {'titles': [{'title': f'Cozy fireplace with no music number {i}', 'uk': ''} for i in range(4)]}
        with tempfile.TemporaryDirectory() as root, patch.object(store, 'DATA_ROOT', Path(root)), \
                patch.object(store, 'get_channel_folder', return_value=Path(root) / 'K'), \
                patch.object(store, 'read_channel_settings', return_value={'stream_24_7': True}), \
                patch.object(episode_ideas.channel_topics, 'history', return_value=['Alt']), \
                patch.object(episode_ideas.agent_storage, 'get_memory', return_value=''), \
                patch.object(episode_ideas, 'deepseek', return_value=answer) as call:
            episode_ideas.idea_titles('c' * 16, 'Fireplace in a log cabin', no_music=True)
        prompt = call.call_args.args[0]
        self.assertIn('no music at all', prompt)
        self.assertIn('"no_music": true', prompt)

    def test_an_empty_idea_is_refused(self):
        with self.assertRaises(ValueError):
            episode_ideas.idea_titles('c' * 16, ' ')


if __name__ == '__main__':
    unittest.main()

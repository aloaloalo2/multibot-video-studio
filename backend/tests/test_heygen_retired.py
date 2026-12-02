import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import heygen_voice as hg
import channel_voice_lab as lab


class RetiredTurboFreeTest(unittest.TestCase):
    """Turbo Free answered 402 after 3 free generations; saved choices become paid Turbo (2 December 2026)."""

    def test_saved_free_choice_becomes_paid_turbo(self):
        self.assertEqual(hg.model_id('heygen-voice-1-turbo-free'), 'heygen-voice-1-turbo')
        self.assertEqual(hg.model_id(None), 'heygen-voice-1-turbo')
        self.assertNotIn('heygen-voice-1-turbo-free', hg.MODELS)
        self.assertFalse(hg.queued('heygen-voice-1-turbo-free'))
        self.assertEqual(lab.validated({'provider': 'heygen', 'heygen_model': 'heygen-voice-1-turbo-free'})['heygen_model'],
                         'heygen-voice-1-turbo')

    def test_synthesis_sends_paid_turbo(self):
        sent = {}
        def call(path, body=None, **_):
            sent.update(body or {}); return {'data': {'audio_url': 'https://x/a.mp3'}}
        from unittest.mock import patch
        with patch.object(hg, 'ready_voice', return_value={'mode': 'instant'}), patch.object(hg, 'call', side_effect=call), \
                patch.object(hg, 'download', return_value=b'mp3'):
            hg.synthesize({'heygen_voice_id': 'v', 'heygen_model': 'heygen-voice-1-turbo-free', 'text': 'Olá', 'language': 'pt'})
        self.assertEqual(sent['model'], 'heygen-voice-1-turbo')


if __name__ == '__main__':
    unittest.main()

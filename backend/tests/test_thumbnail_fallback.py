import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import thumbnail_gen as thumbs


class ThumbnailFallbackTest(unittest.TestCase):
    def test_claude_limit_passes_reference_to_codex(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder); executable = work / 'codex'; executable.touch(); data = {}
            with patch.object(thumbs, 'CODEX', executable), patch.object(thumbs, 'job_path', return_value=work / 'job.json'), \
                 patch.object(thumbs, 'write_prompt', side_effect=RuntimeError('Закінчився ліміт підписки Claude.')), \
                 patch.object(thumbs, 'write_prompt_codex', return_value=('ready prompt', {})) as codex:
                text, _, writer = thumbs.prompt_with_fallback('brief', work, work, [work / 'reference.jpg'], 'cover.png', 'high', data, 'id')
            self.assertEqual((text, writer, data['writer']), ('ready prompt', 'trending', 'trending'))
            self.assertEqual(codex.call_args.args[2], [work / 'reference.jpg'])

    def test_other_claude_errors_are_not_automatically_retried(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder); executable = work / 'codex'; executable.touch()
            with patch.object(thumbs, 'CODEX', executable), patch.object(thumbs, 'write_prompt', side_effect=RuntimeError('Помилка читання')), \
                 patch.object(thumbs, 'write_prompt_codex') as codex, self.assertRaises(RuntimeError):
                thumbs.prompt_with_fallback('brief', work, work, [], 'cover.png', 'high', {}, 'id')
            codex.assert_not_called()

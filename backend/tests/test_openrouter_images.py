import base64
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import openrouter_images as images
import store


class OpenRouterSheetsTest(unittest.TestCase):
    # 17 November 2026: Codex's limit was out, the author had one episode's props drawn through OpenRouter
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        for stub in (patch.object(store, 'project_dir', return_value=self.root),
                     patch.object(store, 'load_project', return_value={'id': 'p' * 24})):
            stub.start(); self.addCleanup(stub.stop)

    def png(self):
        buffer = io.BytesIO(); Image.new('RGBA', (6, 4), (0, 0, 0, 0)).save(buffer, 'PNG')
        return base64.b64encode(buffer.getvalue()).decode()

    def test_an_episode_on_openrouter_draws_a_sheet_and_records_its_cost(self):
        self.assertTrue(images.setting('p' * 24)['props_only'])   # by default only the PNG props go there
        images.set_provider('p' * 24, 'openrouter')
        answer = json.dumps({'id': 'gen-1', 'usage': {'cost': 0.0127}, 'data': [{'b64_json': self.png()}]}).encode()
        class Response(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): return False
        with patch.object(images.credentials, 'vault') as vault, \
             patch.object(images.urllib.request, 'urlopen', return_value=Response(answer)) as call:
            vault.return_value.read.return_value = 'key'
            result = images.draw('p' * 24, 'six props')
        sent = json.loads(call.call_args.args[0].data)
        self.assertEqual((sent['model'], sent['background']), ('openai/gpt-image-1-mini', 'transparent'))
        self.assertEqual(result['cost'], 0.0127)
        self.assertEqual(images.spent('p' * 24), {'sheets': 1, 'usd': 0.0127})
        images.set_provider('p' * 24, 'codex')
        with self.assertRaises(store.StudioError):
            images.draw('p' * 24, 'six props')


    def test_continue_through_openrouter_draws_every_picture_and_an_opaque_one_comes_back_as_png(self):
        # Codex ran out of its limit mid-film and the host's sheet on grey was waiting for it (17 November 2026)
        self.assertNotIn('all', images.set_provider('p' * 24, 'openrouter'))
        self.assertTrue(images.set_provider('p' * 24, 'openrouter', everything=True)['all'])
        self.assertTrue(images.setting('p' * 24)['all'])
        buffer = io.BytesIO(); Image.new('RGB', (6, 4), (128, 128, 128)).save(buffer, 'JPEG')
        answer = json.dumps({'id': 'gen-2', 'usage': {'cost': 0.02}, 'data': [{'b64_json': base64.b64encode(buffer.getvalue()).decode()}]}).encode()
        class Response(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): return False
        with patch.object(images.credentials, 'vault') as vault, \
             patch.object(images.urllib.request, 'urlopen', return_value=Response(answer)) as call:
            vault.return_value.read.return_value = 'key'
            result = images.draw('p' * 24, 'six poses on grey', transparent=False)
        self.assertEqual(json.loads(call.call_args.args[0].data)['background'], 'opaque')
        with Image.open(io.BytesIO(base64.b64decode(result['png']))) as image:
            self.assertEqual(image.format, 'PNG')


    def test_big_pictures_without_lettering_go_to_cheap_models_sheets_at_4k(self):
        # 29 November 2026: sheets on Tencent at 4K, single pictures on Seedream 5.0 Flash at 2K, lettering on Sunburst
        images.set_provider('p' * 24, 'openrouter', everything=True)
        buffer = io.BytesIO(); Image.new('RGB', (8, 4), (10, 10, 10)).save(buffer, 'PNG')
        answer = json.dumps({'usage': {'cost': 0.032}, 'data': [{'b64_json': base64.b64encode(buffer.getvalue()).decode()}]}).encode()
        class Response(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): return False
        sent = []
        with patch.object(store, 'DATA_ROOT', self.root), patch.object(images.credentials, 'vault') as vault, \
             patch.object(images.urllib.request, 'urlopen', side_effect=lambda request, **k: sent.append(json.loads(request.data)) or Response(answer)):
            vault.return_value.read.return_value = 'key'
            images.draw('p' * 24, 'a 2 x 2 sheet of photos', aspect_ratio='16:9', transparent=False, lettering=False, sheet=True)
            images.draw('p' * 24, 'a dark nebula background', aspect_ratio='16:9', transparent=False, lettering=False)
            images.draw('p' * 24, 'an infographic with labels', transparent=False)            # lettering stays on the strong model
            images.set_big_model('bytedance-seed/seedream-5-0-lite', sheet=True)
            images.draw('p' * 24, 'a 2 x 2 sheet', aspect_ratio='16:9', transparent=False, lettering=False, sheet=True)
            avatar = self.root / 'host.png'; Image.new('RGB', (4, 4)).save(avatar)
            images.draw('p' * 24, 'the host on a hill', aspect_ratio='16:9', transparent=False, lettering=False, refs=[avatar])
            images.draw('p' * 24, 'a 2 x 2 sheet of the host', aspect_ratio='16:9', transparent=False, lettering=False, refs=[avatar], sheet=True)
            with self.assertRaises(store.StudioError):
                images.set_big_model('minimax/minimax-h3-image')   # BYOK-only on OpenRouter
        self.assertEqual([(b['model'], b.get('resolution')) for b in sent],
                         [('tencent/hy-image-v3.5-preview', '4K'), ('bytedance-seed/seedream-5-0-flash', '2K'),
                          (images.FACE_MODEL, None), ('bytedance-seed/seedream-5-0-lite', '4K'),
                          ('bytedance-seed/seedream-5-0-flash', '2K'), (images.FACE_MODEL, None)])
        self.assertNotIn('background', sent[0])
        self.assertEqual((sent[1]['output_format'], sent[3]['output_format']), ('png', 'png'))

    def test_a_picture_from_the_hosts_avatar_goes_to_the_stronger_model(self):
        images.set_provider('p' * 24, 'openrouter')
        avatar = self.root / 'avatar.png'; Image.new('RGB', (4, 4)).save(avatar)
        answer = json.dumps({'id': 'gen-3', 'usage': {'cost': 0.06}, 'data': [{'b64_json': self.png()}]}).encode()
        class Response(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): return False
        with patch.object(images.credentials, 'vault') as vault, \
             patch.object(images.urllib.request, 'urlopen', side_effect=lambda *a, **k: Response(answer)) as call:
            vault.return_value.read.return_value = 'key'
            images.draw('p' * 24, 'the host in three poses', refs=[avatar])
            face = json.loads(call.call_args.args[0].data)['model']
            images.draw('p' * 24, 'six props')
            props = json.loads(call.call_args.args[0].data)['model']
        self.assertEqual((face, props), (images.FACE_MODEL, images.DEFAULT_MODEL))


    def test_an_animated_film_draws_through_openrouter_with_nothing_to_choose(self):
        with patch.object(store, 'get_channel_folder', return_value=self.root), \
             patch.object(store, 'read_channel_settings', return_value={}), \
             patch.object(store, 'project_animated', return_value=True):
            self.assertEqual(images.setting('p' * 24)['provider'], 'openrouter')
            images.set_provider('p' * 24, 'codex')   # an episode switched back by hand keeps Codex
            self.assertEqual(images.setting('p' * 24), {})
        with patch.object(store, 'get_channel_folder', return_value=self.root), \
             patch.object(store, 'read_channel_settings', return_value={}), \
             patch.object(store, 'project_animated', return_value=False):
            images.path('p' * 24).unlink()
            # a regular episode: its PNG props go to OpenRouter, its photos stay with Codex (codex_image.py)
            self.assertTrue(images.setting('p' * 24)['props_only'])


if __name__ == '__main__':
    unittest.main()


class OpenRouterThumbnailTest(unittest.TestCase):
    """«Claude + OpenRouter» in the thumbnail window: OpenRouter's detail model draws, its price is kept (18 November 2026)."""

    def test_the_thumbnail_is_drawn_16_9_and_its_price_shows_in_the_library(self):
        import thumbnail_gen
        root = Path(tempfile.mkdtemp())
        buffer = io.BytesIO(); Image.new('RGB', (16, 9), (200, 30, 30)).save(buffer, 'JPEG')
        answer = json.dumps({'id': 'gen-t', 'usage': {'cost': 0.123}, 'data': [{'b64_json': base64.b64encode(buffer.getvalue()).decode()}]}).encode()
        class Response(io.BytesIO):
            def __enter__(self): return self
            def __exit__(self, *a): return False
        with patch.object(store, 'project_dir', return_value=root), patch.object(store, 'load_project', return_value={'id': 'p' * 24}), \
             patch.object(images.credentials, 'vault') as vault, \
             patch.object(images.urllib.request, 'urlopen', return_value=Response(answer)) as call, \
             patch.object(thumbnail_gen, 'keep_dir', return_value=root):
            vault.return_value.read.return_value = 'key'
            thumbnail_gen.drawn_by_openrouter('p' * 24, 'a bold thumbnail', 'Превью v1.png', root, [])
            sent = json.loads(call.call_args.args[0].data)
            listed = thumbnail_gen.versions('p' * 24)
        self.assertEqual((sent['model'], sent['aspect_ratio'], sent['background']), (images.THUMBNAIL_MODEL, '16:9', 'opaque'))
        with Image.open(root / 'Превью v1.png') as image:
            self.assertEqual(image.format, 'PNG')
        self.assertEqual((listed[0]['drawer'], listed[0]['cost']), ('openrouter', 0.123))

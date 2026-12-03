import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import idea_reference as reference
import episode_ideas as ideas
import store
import test_backend as fixtures

VIDEO = 'jNQXAC9IVRw'


class ReferenceImportTest(unittest.TestCase):
    def test_only_public_youtube_video_ids_reach_fixed_endpoints(self):
        for url in ('https://youtu.be/' + VIDEO, 'https://www.youtube.com/watch?v=' + VIDEO + '&t=20',
                    'https://youtube.com/shorts/' + VIDEO, 'https://m.youtube.com/live/' + VIDEO):
            self.assertEqual(reference.video_id(url), VIDEO)
        for url in (None, 'http://127.0.0.1:8770/', 'file:///etc/passwd', 'https://youtube.com.evil.test/watch?v=' + VIDEO,
                    'https://youtube.com@127.0.0.1/watch?v=' + VIDEO, 'https://youtube.com:8770/watch?v=' + VIDEO,
                    'https://youtu.be/../../secret', 'https://youtube.com/playlist?list=hello'):
            with self.subTest(url=url), self.assertRaises(store.StudioError):
                reference.video_id(url)

    def test_metadata_and_decoded_picture_are_cached_without_model_work(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(store, 'DATA_ROOT', Path(temp)), \
             patch.object(store, 'get_channel_folder', return_value=Path(temp)):
            picture = io.BytesIO(); Image.new('RGB', (32, 18)).save(picture, format='JPEG')
            with patch.object(reference, 'download', side_effect=[json.dumps({'title': 'Exact title 7?', 'author_name': 'Source channel'}).encode(), picture.getvalue()]) as fetch:
                first = reference.inspect('a' * 16, 'https://youtu.be/' + VIDEO)
                again = reference.inspect('a' * 16, 'https://youtube.com/watch?v=' + VIDEO)
            self.assertEqual(first, again)
            self.assertEqual(first['title'], 'Exact title 7?')
            self.assertEqual(fetch.call_count, 2)
            self.assertTrue(fetch.call_args_list[0].args[0].startswith('https://www.youtube.com/oembed?'))
            self.assertEqual(fetch.call_args_list[1].args[0], f'https://i.ytimg.com/vi/{VIDEO}/maxresdefault.jpg')
            self.assertTrue((reference.folder('a' * 16, VIDEO) / 'thumbnail.jpg').is_file())
            with self.assertRaises(store.StudioError): reference.read('b' * 16, VIDEO)

    def test_video_with_embedding_off_uses_the_known_title_and_still_gets_its_picture(self):
        import urllib.error
        with tempfile.TemporaryDirectory() as temp, patch.object(store, 'DATA_ROOT', Path(temp)), \
             patch.object(store, 'get_channel_folder', return_value=Path(temp)):
            picture = io.BytesIO(); Image.new('RGB', (32, 18)).save(picture, format='JPEG')
            denied = urllib.error.HTTPError('https://www.youtube.com/oembed', 401, 'Unauthorized', {}, None)
            with patch.object(reference, 'download', side_effect=[denied, picture.getvalue()]):
                data = reference.inspect('a' * 16, 'https://youtu.be/' + VIDEO, known={'title': 'Known title', 'author': 'Doctor'})
            self.assertEqual((data['title'], data['author']), ('Known title', 'Doctor'))
            with patch.object(reference, 'download', side_effect=[denied]), self.assertRaises(store.StudioError):
                reference.inspect('b' * 16, 'https://youtu.be/' + VIDEO)   # no known title: still an error

    def test_empty_metadata_or_invalid_image_creates_no_ready_reference(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(store, 'DATA_ROOT', Path(temp)), \
             patch.object(store, 'get_channel_folder', return_value=Path(temp)):
            for responses in ([b'{"title":null}'], [b'{"title":"Title"}', b'not a picture']):
                with patch.object(reference, 'download', side_effect=responses), self.assertRaises(store.StudioError):
                    reference.inspect('a' * 16, 'https://youtu.be/' + VIDEO)
            self.assertFalse((reference.folder('a' * 16, VIDEO) / 'reference.json').exists())


class CloneEpisodeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.BackendTest.setUpClass()
        cls.cid = store.channel_id(fixtures.BackendTest.channel)
        cls.base_url = fixtures.BackendTest.base_url

    @classmethod
    def tearDownClass(cls): fixtures.BackendTest.tearDownClass()
    request = fixtures.BackendTest.request

    def setUp(self):
        ideas.ACTIVE.clear()
        self.root = reference.folder(self.cid, VIDEO)
        self.root.mkdir(parents=True, exist_ok=True)
        Image.new('RGB', (32, 18)).save(self.root / 'thumbnail.jpg')
        self.data = {'id': VIDEO, 'title': 'Source title', 'url': 'https://youtu.be/' + VIDEO, 'author': 'Presenter'}
        store.atomic_json(self.root / 'reference.json', self.data)

    def test_stream_reference_creates_one_project_and_starts_one_thumbnail_without_openings(self):
        import stream_episode
        import thumbnail_gen
        body = {'reference_id': VIDEO, 'title': 'A peaceful fireplace', 'request_id': 'stream-thumbnail-test'}
        with patch.object(store, 'read_channel_settings', return_value={'stream_24_7': True}), \
             patch.object(thumbnail_gen, 'start', return_value={'status': 'running'}) as thumbnail, \
             patch.object(stream_episode, 'metadata_later') as metadata, \
             patch.object(ideas, 'launch') as openings:
            code, first = self.request(f'/api/channels/{self.cid}/idea-reference/stream-thumbnail', 'POST', body)
            self.assertEqual(code, 202, first)
            code, second = self.request(f'/api/channels/{self.cid}/idea-reference/stream-thumbnail', 'POST', body)
            self.assertEqual(code, 202, second)
            self.assertEqual(first['project_id'], second['project_id'])
            self.assertEqual(first['thumbnail_status'], 'running')
            thumbnail.assert_called_once()
            self.assertIs(thumbnail.call_args.kwargs['use_hero'], False)
            openings.assert_not_called()
            metadata.assert_called_once()   # «Метаданные.txt» for the publication, written once
            self.assertEqual(reference.for_project(first['project_id'])[0], self.data)

    def test_clone_has_project_bound_reference_and_idempotent_openings_without_consuming_topics(self):
        topics = {'id': 'catalog', 'ideas': [{'title': 'Existing idea'}]}
        store.atomic_json(ideas.topics_path(self.cid), topics)
        body = {'action': 'clone_openings', 'reference_id': VIDEO, 'title': 'My edited title 7?',
                'target_words': 1200, 'request_id': 'clone-openings-1'}
        with patch.object(ideas, 'context', return_value={'channel': 'Test', 'sample_count': 0}), patch.object(ideas, 'Thread') as thread:
            code, first = self.request(f'/api/channels/{self.cid}/episode-ideas', 'POST', body)
            self.assertEqual(code, 202, first)
            code, again = self.request(f'/api/channels/{self.cid}/episode-ideas', 'POST', body)
            self.assertEqual(code, 202, again)
            self.assertEqual(first['project_id'], again['project_id'])
            self.assertEqual(thread.call_count, 1)
        project = store.load_project(first['project_id'])
        self.assertEqual(project['name'], body['title'])
        self.assertEqual(reference.for_project(project['id'])[0], self.data)
        self.assertEqual(ideas.read_project(project['id'])['clone_reference'], self.data)
        self.assertEqual(store.read_json(ideas.topics_path(self.cid)), topics)
        with patch.object(ideas, 'Thread') as thread:
            code, _ = self.request(f'/api/channels/{self.cid}/episode-ideas', 'POST', {**body, 'title': 'Different'})
            self.assertEqual(code, 409); thread.assert_not_called()

    def test_import_and_local_thumbnail_routes_never_start_a_paid_job(self):
        with patch.object(ideas, 'Thread') as thread:
            code, data = self.request(f'/api/channels/{self.cid}/idea-reference', 'POST', {'url': 'https://youtu.be/' + VIDEO})
            self.assertEqual(code, 200)
            code, image = self.request(f'/api/channels/{self.cid}/idea-reference/{VIDEO}/thumbnail')
            self.assertEqual(code, 200)
            self.assertTrue(image.startswith(b'\xff\xd8'))
            thread.assert_not_called()

    def test_explicit_host_choice_is_saved_replayed_and_passed_to_thumbnail(self):
        for enabled in (True,False):
            body={'reference_id':VIDEO,'title':'Host choice','target_words':1200,
                  'request_id':'host-choice-'+str(enabled),'use_hero':enabled}
            with patch.object(ideas,'context',return_value={'channel':'Test','sample_count':0}), \
                 patch.object(ideas,'Thread'),patch('channel_hero.info',return_value={'url':'/host.png'}), \
                 patch('thumbnail_gen.state',return_value={}),patch('thumbnail_gen.preview',return_value=None),patch('thumbnail_gen.start') as early:
                draft=reference.start_openings(self.cid,body)
                self.assertEqual(draft['clone_use_hero'],enabled)
                self.assertEqual(early.call_args.kwargs['use_hero'],enabled)   # the cover starts with the idea
                self.assertEqual(reference.start_openings(self.cid,body)['project_id'],draft['project_id'])
                with self.assertRaises(store.StudioError):
                    reference.start_openings(self.cid,{**body,'use_hero':not enabled})
            data=ideas.read_project(draft['project_id']);data['opening']='Chosen opening'
            with patch('thumbnail_gen.state',return_value={}),patch('thumbnail_gen.preview',return_value=None),patch('thumbnail_gen.start') as start:
                reference.start_thumbnail(data)
                start.assert_not_called()   # one automatic cover an idea
            ideas.ACTIVE.clear()

    def test_channel_wishes_choice_reaches_the_cloned_cover(self):
        for enabled in (True,False):
            body={'reference_id':VIDEO,'title':'Wishes choice '+str(enabled),'target_words':1200,
                  'request_id':'wishes-choice-'+str(enabled),'use_channel_wishes':enabled}
            with patch.object(ideas,'context',return_value={'channel':'Test','sample_count':0}), \
                 patch.object(ideas,'Thread'), \
                 patch('thumbnail_gen.state',return_value={}),patch('thumbnail_gen.preview',return_value=None),patch('thumbnail_gen.start') as early:
                draft=reference.start_openings(self.cid,body)
                self.assertEqual(early.call_args.kwargs.get('channel_wishes',False),enabled)
                self.assertEqual(draft.get('clone_channel_wishes',False),enabled)
            ideas.ACTIVE.clear()
        with self.assertRaises(store.StudioError):
            reference.start_openings(self.cid,{**body,'request_id':'wishes-bad','use_channel_wishes':'yes'})

    def test_auto_thumbnail_starts_with_the_idea_once_before_any_hook_is_chosen(self):
        body = {'action': 'clone_openings', 'reference_id': VIDEO, 'title': 'Clone cover',
                'target_words': 1200, 'request_id': 'early-cover'}
        with patch.object(ideas, 'context', return_value={'channel': 'Test', 'sample_count': 0}), patch.object(ideas, 'Thread'), \
                patch('thumbnail_gen.state', return_value={}), patch('thumbnail_gen.preview', return_value=None), patch('thumbnail_gen.start', return_value={'status': 'running'}) as start:
            draft = ideas.start(self.cid, body)
            pid = draft['project_id']
            start.assert_called_once_with(pid, 'Clone cover', 'Clone cover', writer='claude_openrouter')
            self.assertTrue(ideas.read_project(pid)['clone_thumbnail_attempted'])
            ideas.ACTIVE.clear()
            data = ideas.read_project(pid)
            data.update(status='done', openings=[{'text': 'The selected hook.'}])
            ideas.save_draft(self.cid, data)
            selected = ideas.start_project(pid, {'action': 'script', 'index': 0, 'request_id': 'selected-hook'})
            self.assertEqual(selected['status'], 'running')
            reference.start_thumbnail(ideas.read_project(pid))
            self.assertEqual(start.call_count, 1)
        ideas.ACTIVE.clear()

    def test_failed_early_cover_is_recorded_and_never_auto_retried(self):
        project = store.create_project(self.cid, 'Failed clone cover')
        data = {'id': 'failed-cover', 'channel_id': self.cid, 'project_id': project['id'],
                'clone_reference': self.data, 'opening': 'Selected hook', 'stage': 'script', 'status': 'running'}
        with patch('thumbnail_gen.state', return_value={}), patch('thumbnail_gen.preview', return_value=None), patch('thumbnail_gen.start', side_effect=RuntimeError('Image job failed')) as start:
            reference.start_thumbnail(data)
            saved = ideas.read_project(project['id'])
            self.assertEqual(saved['clone_thumbnail_error'], 'Image job failed')
            reference.start_thumbnail(saved)
            self.assertEqual(start.call_count, 1)

    def test_an_own_episode_never_starts_a_clone_cover(self):
        with patch('thumbnail_gen.start') as start:
            reference.start_thumbnail({'opening': 'Own episode hook'})
            start.assert_not_called()


class CoverReferenceSelectionTest(unittest.TestCase):
    def test_per_cover_reference_does_not_overwrite_episode_reference_and_new_mode_omits_it(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(store, 'DATA_ROOT', Path(temp)), \
             patch.object(store, 'get_channel_folder', return_value=Path(temp)), \
             patch.object(store, 'PROJECTS_ROOT', Path(temp)/'projects'):
            project={'id':'f'*24,'channel_id':'a'*16}
            original=store.PROJECTS_ROOT/project['id'];original.mkdir(parents=True)
            store.atomic_json(original/'idea-reference.json',{'id':'abcdefghijk','url':'original'})
            Image.new('RGB',(32,18)).save(original/'idea-reference.jpg')
            root=reference.folder(project['channel_id'],'123456789ab');root.mkdir(parents=True)
            store.atomic_json(root/'reference.json',{'id':'123456789ab','url':'chosen'})
            Image.new('RGB',(32,18)).save(root/'thumbnail.jpg')
            selected,image=reference.thumbnail_reference(project,'123456789ab')
            self.assertEqual(selected['url'],'chosen');self.assertEqual(image,root/'thumbnail.jpg')
            self.assertEqual(reference.thumbnail_reference(project,''),(None,None))
            self.assertEqual(reference.thumbnail_reference(project)[0]['url'],'original')
            with self.assertRaises(store.StudioError):reference.thumbnail_reference(project,True)
            with self.assertRaises(store.StudioError):reference.thumbnail_reference(project,'../secret')

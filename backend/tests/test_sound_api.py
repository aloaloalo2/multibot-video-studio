import unittest
from unittest.mock import patch

import test_backend as fixtures
import store
import sound_settings


class SoundApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.BackendTest.setUpClass()
        cls.base_url, cls.channel = fixtures.BackendTest.base_url, fixtures.BackendTest.channel

    @classmethod
    def tearDownClass(cls):
        fixtures.BackendTest.tearDownClass()

    request = fixtures.BackendTest.request

    def setUp(self):
        store.atomic_json(store.channel_settings_path(self.channel), {'weights': {'stock_photo': 100}})

    def test_channel_choices_round_trip_and_control_native_sound_generation(self):
        cid = store.channel_id(self.channel)
        sound = {'music': {'enabled': True, 'generate': False}, 'effects': {'enabled': True, 'categories': ['lock'], 'version': 2}}
        code, result = self.request('/api/channels/' + cid, 'PATCH', {'settings': {'sound': sound}})
        self.assertEqual(code, 200, result)
        self.assertEqual(result['channel']['settings']['sound'], sound_settings.normalize(sound))
        code, data = self.request('/api/sound-effects')
        self.assertEqual((code, len(data['categories'])), (200, 19))
        self.assertEqual([row for row in data['transitions'] if row['source_group'] == 'studio'], [])   # gone, 2 December 2026
        self.assertEqual(len(data['transitions']), len(sound_settings.capcut_transitions()))
        project = store.create_project(cid, 'Sound fixture')
        pid, layer = project['id'], project['tracks'][0]['id']
        code, result = self.request(f'/api/projects/{pid}/actions', 'POST', {'type': 'add_clip', 'payload': {
            'layer_id': layer, 'kind': 'animation', 'content_type': 'shape', 'duration': 6}})
        self.assertEqual(code, 200, result)
        code, result = self.request(f'/api/projects/{pid}/ops', 'POST', {'ops': [{'op': 'soundtrack', 'music': True,
                                    'cues': [{'name': 'lock_in', 't': 1}, {'name': 'whoosh', 't': 2}]}]})
        self.assertEqual(code, 200, result)
        saved = store.load_project(pid)
        audio = [c for layer in saved['tracks'] for c in layer['clips'] if c['kind'] == 'audio']
        self.assertEqual(len(audio), 1)
        self.assertIn('lock_in', audio[0]['title'])
        before = saved['revision']
        code, result = self.request(f'/api/projects/{pid}/ops', 'POST', {'ops': [{'op': 'soundtrack', 'cues': [{'name': 'lock_in', 't': 1}]}]})
        self.assertEqual(code, 200, result)
        self.assertEqual(store.load_project(pid)['revision'], before)
        code, result = self.request('/api/channels/' + cid, 'PATCH', {'settings': {'sound': {'effects': {'categories': ['bad']}}}})
        self.assertEqual(code, 400)
        self.assertEqual(store.list_channels()[0]['settings']['sound'], sound_settings.normalize(sound))

    def test_accent_updates_keep_the_separate_transition_choices(self):
        cid = store.channel_id(self.channel)
        code, result = self.request('/api/channels/' + cid, 'PATCH', {'settings': {'sound': {
            'effects': {'enabled': False}, 'transitions': {'enabled': True, 'styles': ['cc6993230936988977154', 'cc6940659030947792897', 'snap']}}}})
        self.assertEqual(code, 200, result)
        code, result = self.request('/api/channels/' + cid, 'PATCH', {'settings': {'sound': {'effects': {'enabled': True}}}})
        self.assertEqual(code, 200, result)
        saved = result['channel']['settings']['sound']
        self.assertEqual(saved['transitions'], {'enabled': True, 'styles': ['cc6993230936988977154', 'cc6940659030947792897']})   # the retired snap is dropped
        self.assertTrue(saved['effects']['enabled'])

    def test_transitions_get_varied_allowed_sound_in_the_same_undo_step(self):
        if not sound_settings.capcut_transitions():
            self.skipTest('the SFX library with the transition sounds is not on this Mac')
        cid = store.channel_id(self.channel)
        store.update_channel_settings(cid, {'sound': {'effects': {'enabled': False}, 'transitions': {'enabled': True, 'styles': ['air', 'snap']}}})
        project = store.create_project(cid, 'Transition sound fixture')
        pid = project['id']
        plan = {'frames': [{'number': n, 'format': 'animation', 'start': (n - 1) * 5, 'end': n * 5} for n in range(1, 4)]}
        with patch.object(store, 'load_project_plan', return_value=plan):
            code, result = self.request(f'/api/projects/{pid}/ops', 'POST', {'ops': [
                {'op': 'animation', 'frame': n, 'background': '#112233', 'clips': [{'kind': 'text', 'text': str(n)}]} for n in range(1, 4)]})
            self.assertEqual(code, 200, result)
            before = store.load_project(pid)['revision']
            code, result = self.request(f'/api/projects/{pid}/ops', 'POST', {'ops': [{'op': 'transitions', 'share': 1, 'pool': ['crossfade'], 'sound_frames': [2, 3]}]})
            self.assertEqual(code, 200, result)
            saved = store.load_project(pid)
            self.assertEqual(saved['revision'], before + 1)
            audio = [c for layer in saved['tracks'] for c in layer['clips'] if c['kind'] == 'audio']
            self.assertTrue(all(abs(c['start'] - seam) < .5 for c, seam in zip(audio, [5, 10])))   # peak on the transition's middle
            self.assertEqual(len(saved['scene_groups']), 3)
            # a dissolve sounds soft (a soft sound of the library when the channel chose none), and one kind of transition one sound
            names = {c['title'].split(' · ')[-1] for c in audio[:2]}
            self.assertEqual(len(names), 1)
            self.assertEqual(sound_settings.sound_character(names.pop()), 'soft')
            # Replacing the entrance to frame 3 must preserve frame 2 and its sound.
            op={'op':'transitions','frames':[3],'replace':True,'share':0}
            code,result=self.request(f'/api/projects/{pid}/ops','POST',{'ops':[op]})
            self.assertEqual(code,200,result)
            scoped=store.load_project(pid)
            self.assertEqual([j['seam'] for j in scoped['join_transitions']],[5])
            self.assertEqual([c['id'] for layer in scoped['tracks'] for c in layer['clips'] if c['kind']=='audio'],[audio[0]['id']])
            code,result=self.request(f'/api/projects/{pid}/actions','POST',{'type':'undo'})
            self.assertEqual(code,200,result)
            code, result = self.request(f'/api/projects/{pid}/actions', 'POST', {'type': 'undo'})
            self.assertEqual(code, 200, result)
            saved = store.load_project(pid)
            self.assertEqual(saved.get('join_transitions', []), [])
            self.assertFalse(any(c['kind'] == 'audio' for layer in saved['tracks'] for c in layer['clips']))


if __name__ == '__main__': unittest.main()

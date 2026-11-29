"""«Клонувати» copies a whole episode into a new one with its own folder (29 November 2026)."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import project_clone
import store


class ProjectCloneTest(unittest.TestCase):
    def test_the_clone_gets_its_own_id_folder_and_paths(self):
        root = Path(tempfile.mkdtemp())
        projects, channel = root / 'projects', root / 'YT' / 'Канал'
        pid = 'a' * 24
        episode = channel / 'Камін'
        (episode).mkdir(parents=True); (episode / 'video.mp4').write_bytes(b'v')
        folder = projects / pid; (folder / 'media').mkdir(parents=True); (folder / 'renders').mkdir()
        (folder / 'media' / 'music.wav').write_bytes(b'm'); (folder / 'renders' / 'x.mp4').write_bytes(b'r')
        (folder / 'razgon-link.json').write_text('{}')
        project = {'id': pid, 'name': 'Камін', 'channel_id': 'c', 'episode_path': str(episode), 'revision': 7,
                   'assets': [{'id': 'v', 'path': str(episode / 'video.mp4')}, {'id': 'm', 'path': str(folder / 'media' / 'music.wav')}]}
        (folder / 'project.json').write_text(json.dumps(project, ensure_ascii=False))
        with patch.object(store, 'PROJECTS_ROOT', projects), patch.object(store, 'project_dir', lambda p: projects / p), \
                patch.object(store, 'load_project', lambda p: json.loads((projects / p / 'project.json').read_text())), \
                patch.object(store, 'note_topics', lambda c: None), patch.object(store, 'get_channel_folder', lambda c: channel):
            clone = project_clone.clone(pid)
        self.assertNotEqual(clone['id'], pid)
        self.assertEqual(clone['name'], 'Камін (копія)')
        self.assertEqual(clone['revision'], 0)
        self.assertEqual(clone['episode_path'], str(channel / 'Камін (копія)'))
        self.assertTrue((channel / 'Камін (копія)' / 'video.mp4').is_file())
        paths = [a['path'] for a in clone['assets']]
        self.assertEqual(paths, [str(channel / 'Камін (копія)' / 'video.mp4'), str(projects / clone['id'] / 'media' / 'music.wav')])
        self.assertTrue(Path(paths[1]).is_file())
        self.assertFalse((projects / clone['id'] / 'renders').exists())
        self.assertFalse((projects / clone['id'] / 'razgon-link.json').exists())
        self.assertEqual(json.loads((folder / 'project.json').read_text())['assets'][1]['path'], str(folder / 'media' / 'music.wav'))


    def test_a_long_name_is_cut_to_fit_the_suffix(self):
        root = Path(tempfile.mkdtemp()); projects = root / 'projects'; pid = 'b' * 24
        (projects / pid).mkdir(parents=True)
        long = 'Cozy Christmas Fireplace 🎄 Relaxing Ambient Music & Crackling Fire for a Peaceful Winter Evening'
        (projects / pid / 'project.json').write_text(json.dumps({'id': pid, 'name': long, 'channel_id': 'c'}))
        with patch.object(store, 'PROJECTS_ROOT', projects), patch.object(store, 'project_dir', lambda p: projects / p), \
                patch.object(store, 'load_project', lambda p: json.loads((projects / p / 'project.json').read_text())), \
                patch.object(store, 'note_topics', lambda c: None), patch.object(store, 'get_channel_folder', lambda c: root):
            clone = project_clone.clone(pid)
        self.assertLessEqual(len(clone['name']), 100)
        self.assertTrue(clone['name'].endswith(' (копія)'))


if __name__ == '__main__':
    unittest.main()

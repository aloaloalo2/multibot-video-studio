import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest


BACKEND = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('stream_export', BACKEND / 'stream_export.py')
stream_export = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stream_export)


class StreamExportAudioTests(unittest.TestCase):
    def test_looped_export_has_continuous_audio_timestamps(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            source = folder / 'source.mp4'
            output = folder / 'output.mp4'
            subprocess.run([
                'ffmpeg', '-v', 'error', '-y',
                '-f', 'lavfi', '-i', 'testsrc2=size=96x64:rate=24:duration=1.2',
                '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=44100:duration=1.2',
                '-c:v', 'libx264', '-c:a', 'aac', str(source),
            ], check=True)
            clips = [
                {'type': 'video', 'source': str(source), 'start': i * 1.1,
                 'duration': 1.1, 'stream_looped': True, 'volume': 1}
                for i in range(6)
            ]
            manifest = {'timeline_layers': [{'clips': clips}], 'duration': 6.6,
                        'fps': 25, 'width': 96, 'height': 64}
            stream_export.run(manifest, output)
            packets = json.loads(subprocess.check_output([
                'ffprobe', '-v', 'error', '-select_streams', 'a:0',
                '-show_entries', 'packet=pts_time', '-of', 'json', str(output),
            ]))['packets']
            timestamps = [float(packet['pts_time']) for packet in packets]
            self.assertGreater(len(timestamps), 100)
            durations = json.loads(subprocess.check_output([
                'ffprobe', '-v', 'error', '-show_entries', 'stream=codec_type,duration',
                '-of', 'json', str(output),
            ]))['streams']
            by_type = {stream['codec_type']: float(stream['duration']) for stream in durations}
            self.assertAlmostEqual(by_type['video'], by_type['audio'], delta=1 / 25)
            self.assertTrue(all(0 < later - earlier < 0.035
                                for earlier, later in zip(timestamps, timestamps[1:])))


    def test_long_export_keeps_short_copy_and_continuous_audio(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            source = folder / 'source.mp4'
            output = folder / 'output.mp4'
            manifest_file = folder / 'manifest.json'
            subprocess.run([
                'ffmpeg', '-v', 'error', '-y',
                '-f', 'lavfi', '-i', 'testsrc2=size=96x64:rate=24:duration=1.2',
                '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=44100:duration=1.2',
                '-c:v', 'libx264', '-c:a', 'aac', str(source),
            ], check=True)
            clips = [
                {'type': 'video', 'source': str(source), 'start': i * 1.1,
                 'duration': 1.1, 'stream_looped': True, 'volume': 1}
                for i in range(3)
            ]
            manifest = {'timeline_layers': [{'clips': clips}], 'duration': 3.3,
                        'fps': 25, 'width': 96, 'height': 64,
                        'youtube_seconds': 10, 'keep_stream_copy': True}
            manifest_file.write_text(json.dumps(manifest))
            subprocess.run(['python3', str(BACKEND / 'stream_export.py'), str(manifest_file),
                            str(output)], check=True)
            self.assertTrue((folder / 'output-short.mp4').exists())
            info = json.loads(subprocess.check_output([
                'ffprobe', '-v', 'error', '-select_streams', 'a:0',
                '-show_entries', 'packet=pts_time:format=duration', '-of', 'json', str(output),
            ]))
            self.assertAlmostEqual(float(info['format']['duration']), 10, delta=0.2)
            timestamps = [float(packet['pts_time']) for packet in info['packets']]
            self.assertTrue(all(0 < later - earlier < 0.035
                                for earlier, later in zip(timestamps, timestamps[1:])))


if __name__ == '__main__':
    unittest.main()


class StreamExportSoundRowsTests(unittest.TestCase):
    def test_music_and_a_repeated_fire_row_are_both_mixed(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            source, music, fire, output = (folder / n for n in ('v.mp4', 'm.wav', 'f.flac', 'o.mp4'))
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=size=96x64:rate=24:duration=1',
                            '-c:v', 'libx264', '-an', str(source)], check=True)
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=frequency=300:duration=4', str(music)], check=True)
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'sine=frequency=2000:duration=1', str(fire)], check=True)
            video = [{'type': 'video', 'source': str(source), 'start': i, 'duration': 1, 'stream_looped': True, 'volume': 1} for i in range(4)]
            fires = [{'type': 'audio', 'source': str(fire), 'start': i, 'duration': 1, 'volume': .6} for i in range(4)]
            manifest = {'timeline_layers': [{'clips': video},
                                            {'clips': [{'type': 'audio', 'source': str(music), 'start': 0, 'duration': 4, 'volume': 1}]},
                                            {'clips': fires}],
                        'duration': 4, 'fps': 25, 'width': 96, 'height': 64}
            parts = stream_export.sound_parts(manifest)
            self.assertEqual(len(parts), 2)                     # the repeated fire is one looping input
            self.assertTrue(parts[1]['loop'])
            stream_export.run(manifest, output)
            # both tones are in the last second: the fire kept looping to the end
            pcm = subprocess.check_output(['ffmpeg', '-v', 'error', '-ss', '3.2', '-t', '0.5', '-i', str(output),
                                           '-af', 'highpass=f=1500', '-f', 's16le', '-ac', '1', '-'])
            import array
            samples = array.array('h', pcm)
            mean = 20 * __import__('math').log10(max(1, (sum(x * x for x in samples) / len(samples)) ** .5) / 32768)
            self.assertGreater(mean, -40)

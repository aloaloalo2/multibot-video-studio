import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import stream_media


@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg required')
class StreamMediaTest(unittest.TestCase):
    def test_video_loop_keeps_audio_and_shortens_by_overlap(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); source = root / 'source.mp4'; result = root / 'loop.mp4'
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=size=64x64:rate=10:duration=3',
                            '-f', 'lavfi', '-i', 'sine=frequency=440:duration=3', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(source)], check=True)
            _, duration, has_audio = stream_media.probe(source)
            stream_media.run_command(stream_media.loop_command(source, result, duration, has_audio, .5), root / 'log')
            _, output_duration, output_audio = stream_media.probe(result)
            self.assertTrue(output_audio)
            self.assertAlmostEqual(output_duration, 2.5, delta=.15)

    def test_stream_export_is_hevc_with_audio(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); source = root / 'source.mp4'; result = root / 'out.mp4'
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'testsrc2=size=64x64:rate=5:duration=1',
                            '-f', 'lavfi', '-i', 'sine=frequency=440:duration=1', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', str(source)], check=True)
            subprocess.run(stream_media.optimized_command(source, result, 5), check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            stream_media.validate_optimized(result)
            self.assertTrue(stream_media.probe(result)[2])


class UpscaleSelectionTest(unittest.TestCase):
    def test_apple_scaler_only_takes_full_hd_or_smaller(self):
        self.assertTrue(stream_media.vt_supported({'width': 1280, 'height': 720}))
        self.assertTrue(stream_media.vt_supported({'width': 1920, 'height': 1080}))
        self.assertFalse(stream_media.vt_supported({'width': 2560, 'height': 1440}))


if __name__ == '__main__': unittest.main()

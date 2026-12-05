"""The native preview of the Mac app draws what the export writes (user, 5 December 2026: «роби повноцінну програму»):
engine/preview_engine.swift answers frames of a prepared project, in any order, and each must match the GPU export of the
same project at that frame (only JPEG and H.264 losses between them)."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import gpu_export  # noqa: E402
from render_cache import RenderCache, renderer_version  # noqa: E402

CLIENT = r"""
const [port, token, project, times] = process.argv.slice(1);
const ws = new WebSocket(`ws://127.0.0.1:${port}`); ws.binaryType = 'arraybuffer';
const queue = []; ws.onmessage = (m) => queue.shift()?.(m.data);
const ask = (msg) => new Promise((r) => { queue.push(r); ws.send(JSON.stringify(msg)); });
ws.onopen = async () => {
  await ask({ type: 'hello', token });
  const out = [];
  for (const [i, t] of JSON.parse(times).entries()) {
    const d = await ask({ type: 'frame', id: i + 1, project, time: t, width: 320 });
    out.push(typeof d === 'string' ? { error: d } : { id: new DataView(d).getUint32(0, true), jpeg: Buffer.from(d.slice(4)).toString('base64') });
  }
  process.stdout.write(JSON.stringify(out), () => process.exit(0));
};
"""


@unittest.skipUnless(sys.platform == 'darwin' and os.uname().machine == 'arm64' and shutil.which('swiftc')
                     and shutil.which('ffmpeg') and shutil.which('node'), 'Apple Silicon GPU and node required')
class NativePreviewParityTest(unittest.TestCase):
    def test_frames_in_any_order_match_the_export(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / 'clip.mp4'
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=4',
                            '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-y', str(source)], check=True)
            gradient = {'type': 'animation', 'content_type': 'gradient', 'start': 0, 'duration': 1.6, 'x': .5, 'y': .5, 'width': 1., 'height': 1.,
                        'gradient': {'colors': ['#284a39', '#8b6440', '#303a70', '#823d37'], 'points': [[.1, .1], [.9, .1], [.8, .9], [.2, .9]],
                                     'speed': .15, 'amplitude': .2, 'softness': .1}}
            video = {'type': 'video', 'source': str(source), 'start': 1.6, 'duration': 2.4, 'trim_start': .4, 'x': .5, 'y': .5,
                     'width': 1., 'height': 1., 'volume': 0, 'keyframes': [{'time': 0, 'scale': 1}, {'time': 2.4, 'scale': 1.3}]}
            box = {'type': 'animation', 'content_type': 'shape', 'shape': 'rectangle', 'color': '#ff3300', 'start': .8, 'duration': 2.4,
                   'x': .3, 'y': .3, 'width': .2, 'height': .2}
            manifest = root / 'project.json'
            manifest.write_text(json.dumps({'width': 320, 'height': 180, 'fps': 25, 'duration': 4.0, 'layer_mode': 'item',
                                            'timeline_layers': [{'clips': [gradient]}, {'clips': [video]}, {'clips': [box]}]}))
            env = {**os.environ, 'STUDIO_GPU_PROCEDURAL_GRADIENT': '1', 'MULTIBOT_RENDER_CACHE': str(root / 'cache')}
            work = root / 'work'
            work.mkdir()
            prepared = subprocess.run([sys.executable, str(ROOT / 'gpu_prepare.py'), str(manifest), str(work), '4.0'],
                                      capture_output=True, text=True, env=env, timeout=300)
            self.assertEqual(prepared.returncode, 0, prepared.stderr[-1500:])
            project = work / 'gpu-project.json'
            render_bin, engine_bin = root / 'gpu-render', root / 'preview-engine'
            gpu_export._build(ROOT, render_bin, RenderCache(max_bytes=0), renderer_version(ROOT))
            built = gpu_export.compile_swift(ROOT, 'preview_engine.swift', engine_bin)
            self.assertEqual(built.returncode, 0, built.stderr[-1500:])
            video_out = root / 'export.mp4'
            exported = subprocess.run([str(render_bin), str(project), str(video_out)], capture_output=True, text=True,
                                      env={**env, 'GPU_CODEC': 'h264', 'GPU_BITRATE': '20000000'}, timeout=300)
            self.assertEqual(exported.returncode, 0, exported.stderr[-1500:])
            raw = subprocess.check_output(['ffmpeg', '-v', 'error', '-i', str(video_out), '-pix_fmt', 'rgb24', '-f', 'rawvideo', 'pipe:1'])
            frames = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 180, 320, 3).astype(np.int16)
            self.assertEqual(len(frames), 100)

            token = 'k' * 24
            engine = subprocess.Popen([str(engine_bin)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                      env={**os.environ, 'PREVIEW_TOKEN': token, 'PREVIEW_ROOT': str(root)})
            try:
                port = json.loads(engine.stdout.readline())['port']
                times = [3.5, 0.5, 2.02, 1.2, 1.62, 3.96, 2.0, 2.04]   # jumps back and forth, a play of two frames
                answer = subprocess.run(['node', '-e', CLIENT, str(port), token, str(project), json.dumps(times)],
                                        capture_output=True, text=True, timeout=60)
                self.assertEqual(answer.returncode, 0, answer.stderr[-1500:])
                replies = json.loads(answer.stdout)
                # a project outside PREVIEW_ROOT is refused
                refused = subprocess.run(['node', '-e', CLIENT, str(port), token, '/etc/gpu-project.json', '[1]'],
                                         capture_output=True, text=True, timeout=60)
                self.assertIn('error', json.loads(refused.stdout)[0])
            finally:
                engine.kill()
                engine.wait()
                engine.stdout.close()
                engine.stderr.close()
            for t, reply in zip(times, replies):
                self.assertNotIn('error', reply, (t, reply))
                import base64
                picture = np.asarray(Image.open(io.BytesIO(base64.b64decode(reply['jpeg']))).convert('RGB')).astype(np.int16)
                index = int(np.floor(t * 25 + .5 + 1e-8))
                near = {k: round(float(np.abs(picture - frames[k]).mean()), 2) for k in range(max(0, index - 1), min(len(frames), index + 2))}
                # the very frame of the export (its neighbours differ by twice as much on this busy test picture), with only
                # the losses of JPEG and H.264 between them
                self.assertLessEqual(near[index], min(near.values()) + .1, f'{t}s: {near}')   # a slow gradient: neighbours tie
                self.assertLess(near[index], 6, f'{t}s: {near}')


if __name__ == '__main__':
    unittest.main()

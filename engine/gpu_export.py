"""Guarded Apple Silicon GPU export using the existing timeline contract."""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import queue
import threading
import signal
import time
from pathlib import Path
from render_cache import RenderCache, key_for, renderer_version, visual_key, prepared_key
import sys as _sys
from pathlib import Path as _Path
_sys.path.append(str(_Path(__file__).resolve().parents[1] / "backend"))  # backend/platform_os.py
import platform_os  # processes on macOS and Windows


class GPUExportError(RuntimeError):
    pass


def compile_swift(root, main, binary, timeout=180):
    """swiftc allows statements at the top level only in main.swift: the program (gpu_render.swift or
    preview_engine.swift) is copied in as main.swift beside gpu_compose.swift, which both share."""
    import tempfile
    root=Path(root)
    with tempfile.TemporaryDirectory() as folder:
        shutil.copyfile(root/main,Path(folder)/'main.swift')
        return subprocess.run([shutil.which('swiftc'),'-O',str(root/'gpu_compose.swift'),str(Path(folder)/'main.swift'),'-o',str(binary)],
                              capture_output=True,text=True,timeout=timeout)


def _build(root, binary, cache, version):
    key=key_for(['swift-build',version,platform.machine(),platform.release(),shutil.which('swiftc')])
    if cache.restore('build',key,binary) is not None:
        binary.chmod(0o700)
        return
    compilation=compile_swift(root,'gpu_render.swift',binary)
    if compilation.returncode:
        raise GPUExportError('Could not build GPU renderer: '+compilation.stderr[-1000:])
    cache.publish('build',key,binary)


def _validate_video(renderer,path,width,height,fps,frames):
    stream=next((s for s in renderer.probe(path).get('streams',[]) if s.get('codec_type')=='video'),{})
    if (int(stream.get('width',0))!=width or int(stream.get('height',0))!=height
        or int(stream.get('nb_frames',0))!=frames or stream.get('codec_name')!='hevc'):
        raise GPUExportError('GPU video chunk differs from validated timeline')
    if abs(float(stream.get('duration',0))-frames/fps)>1/fps+.001:
        raise GPUExportError('GPU video chunk has incorrect duration')


def _pipelined(renderer,root,binary,project_file,work,env,width,height,fps,total,cache,version):
    """Prepare the next scenes while a single GPU worker encodes ready chunks."""
    events=queue.Queue();tail=[];prepared_until=0.;rendered_until=0.;segments=[]
    process=subprocess.Popen([sys.executable,str(root/'gpu_prepare.py'),str(project_file),str(work),str(total)],
                             stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,bufsize=1,
                             env={**env,'STUDIO_GPU_CHUNKS':'1'},start_new_session=True)
    def read_events():
        try:
            for line in process.stdout:
                events.put(line)
        finally:events.put(None)
    reader=threading.Thread(target=read_events,daemon=True);reader.start()
    def progress():
        renderer.emit('scene_done',rendered_duration=min(.999,(.4*prepared_until+.6*rendered_until)/total),total_duration=1)
    try:
        while True:
            line=events.get()
            if line is None:break
            tail.append(line.strip());tail=tail[-12:]
            match=re.search(r'timeline_end=([0-9.]+)',line)
            if match:
                prepared_until=max(prepared_until,float(match.group(1)));progress()
            if not line.startswith('{'):continue
            event=json.loads(line)
            if event.get('stage')!='chunk_ready':continue
            manifest=Path(event['path']);chunk=json.loads(manifest.read_text())
            prepared_until=max(prepared_until,float(event['end']))
            frames=sum(renderer.frame_index(s['end']-s['start'],fps) for s in chunk['scenes'])
            key=prepared_key(chunk['scenes'],width,height,fps,cache,version)
            target=work/f'chunk-{event["index"]:06d}.mp4'
            hit=cache.restore('chunk',key,target)
            if hit is not None:
                try:_validate_video(renderer,target,width,height,fps,frames)
                except (GPUExportError,ValueError,TypeError):
                    target.unlink();cache.discard('chunk',key);hit=None
            if hit is None:
                def chunk_progress(stage,**fields):
                    nonlocal rendered_until
                    if stage=='scene_done':
                        rendered_until=max(rendered_until,float(event['start'])+float(fields['rendered_duration'])*chunk['duration'])
                        progress()
                for attempt in range(2):
                    try:
                        _stream([str(binary),str(manifest),str(target)],chunk_progress,env,frames)
                        _validate_video(renderer,target,width,height,fps,frames)
                        break
                    except GPUExportError as error:
                        target.unlink(missing_ok=True)
                        if attempt:raise
                        renderer.emit('gpu_chunk_retry',index=event['index'],message=str(error)[-1000:])
                        time.sleep(.25)
                cache.publish('chunk',key,target)
            renderer.emit('cache_chunk',index=event['index'],reused=hit is not None)
            segments.append(target);rendered_until=float(event['end']);progress()
            acknowledgement=work/'chunks'/'consumed.tmp'
            acknowledgement.write_text(str(event['index']+1));os.replace(acknowledgement,work/'chunks'/'consumed')
        code=process.wait()
        if code:raise GPUExportError('\n'.join(tail)[-2000:] or f'Preparation failed ({code})')
        if not segments or abs(rendered_until-total)>.001:raise GPUExportError('Incomplete GPU chunk sequence')
        metadata=json.loads((work/'gpu-metadata.json').read_text())
        return segments,metadata
    finally:
        # Also stop a source conversion still running after a preparation
        # error. This group is separate so ordinary fallback cannot leave a
        # background FFmpeg process competing with the replacement renderer.
        try:platform_os.killpg(process.pid,platform_os.SIGTERM)
        except OSError:pass
        if process.poll() is None:
            try:process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:platform_os.killpg(process.pid,platform_os.SIGKILL)
                except OSError:pass
                process.wait()
        reader.join(timeout=5)
        if process.stdout:process.stdout.close()


def available(project: dict, width: int, height: int, fps: int) -> bool:
    """Keep the established renderer for unsupported machines or formats."""
    if os.environ.get('MULTIBOT_GPU_EXPORT', '1') == '0' or os.environ.get('MULTIBOT_EXPORT_ENCODER') == 'software':
        return False
    if sys.platform != 'darwin' or not shutil.which('swiftc'):
        return False
    if platform.machine() != 'arm64' or 'timeline_layers' not in project:
        return False
    # up to 4K and 60 fps (user, 3 December 2026: «щоб… студія просто миттєво»): it was Full HD and 30 fps only, and a 4K
    # or 50 fps film went through the processor several times slower; the hardware encoder must take the size
    if width * height > 3840 * 2160 or fps > 60:
        return False
    import render
    if not render.hardware_hevc_available(width, height, fps) and (width * height > 1920 * 1080 or fps > 30):
        return False
    root = Path(__file__).resolve().parent
    return (root / 'gpu_prepare.py').is_file() and (root / 'gpu_render.swift').is_file()


def _stream(command, emit, env, total_frames):
    """Run the GPU renderer on one chunk, reporting the share of its frames drawn."""
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, env=env, bufsize=1)
    lines = []
    try:
        for line in process.stdout:
            lines.append(line.strip())
            if len(lines) > 12:
                lines.pop(0)
            match = re.search(r'frames=(\d+)', line)
            if match:
                emit('scene_done', rendered_duration=min(1, int(match.group(1)) / total_frames), total_duration=1)
        result = process.wait()
    finally:
        if process.stdout:
            process.stdout.close()
        if process.poll() is None:
            process.terminate()
            process.wait()
    if result:
        raise GPUExportError('\n'.join(lines)[-2000:] or f'GPU process failed ({result})')


def render_gpu(renderer, project_file: Path, output: Path, project: dict,
               width: int, height: int, fps: int, total: float) -> dict:
    """Render into temporary files and publish only after a complete decode."""
    root = Path(__file__).resolve().parent
    output = output.expanduser().resolve()
    if output.suffix.lower() != '.mp4' or output == project_file:
        raise GPUExportError('Invalid export destination')
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        raise GPUExportError('Output already exists')
    with tempfile.TemporaryDirectory(prefix='.mbvs-gpu-', dir=output.parent) as temp:
        work = Path(temp)
        binary = work / 'gpu-render'
        cache=RenderCache()
        # the author picks the quality in the export window (2, 8 or 12 Mbit/s, 2 by default); the cache keeps video of
        # each quality apart, so a change never reuses pictures encoded at another one
        bitrate=renderer.video_bitrate(project)
        version=renderer_version(root)
        build_version=version;version=key_for([version,'bitrate',bitrate])
        env = {**os.environ, 'STUDIO_GPU_CPU_FALLBACK': '1',
               'STUDIO_GPU_PROCEDURAL_GRADIENT': '1',
               'STUDIO_GPU_PERSISTENT_CACHE':'1',
               'GPU_CODEC': 'hevc', 'GPU_BITRATE': str(bitrate)}
        video = work / 'video.mp4'
        visual,audio,_=renderer.timeline_plan(project,project_file,width,height,fps)
        scene_count=len(renderer.timeline_segments(visual,total,fps))
        full_key=visual_key(project,project_file,width,height,fps,total,renderer,cache,version) if cache.enabled else None
        reused=cache.restore('visual',full_key,video) if full_key else None
        if reused is not None:
            try:_validate_video(renderer,video,width,height,fps,renderer.frame_index(total,fps))
            except (GPUExportError,ValueError,TypeError):
                video.unlink();cache.discard('visual',full_key);reused=None
        if reused is not None:
            segments=[video];metadata={'audio':audio,'duration':total}
            renderer.emit('cache_video',reused=True)
            renderer.emit('scene_done',rendered_duration=1,total_duration=1)
        else:
            _build(root,binary,cache,build_version)
            segments,metadata=_pipelined(renderer,root,binary,project_file,work,env,width,height,fps,total,cache,version)
        if abs(float(metadata['duration']) - total) > .001:
            raise GPUExportError('GPU timeline duration differs from validated project')
        temporary = work / 'complete.mp4'
        renderer.compose_timeline(segments, metadata['audio'], temporary, work, total)
        renderer.verify_output_streams(renderer.probe(temporary), total, fps)
        renderer.emit('verify', progress=0)
        renderer.run_ffmpeg([renderer.FFMPEG, '-nostdin', '-v', 'error', '-xerror', '-i', str(temporary),
                             '-progress', 'pipe:1', '-nostats', '-f', 'null', '-'], 'verify', duration=total)
        if full_key and reused is None:
            if visual_key(project,project_file,width,height,fps,total,renderer,cache,version)!=full_key:
                raise GPUExportError('Visual source changed during export')
            cache.publish('visual',full_key,work/'joined.mp4',{'scenes':scene_count})
        renderer.emit('cache_summary',hits=cache.hits,misses=cache.misses)
        os.link(temporary, output)
    summary = {'duration': round(total, 3), 'width': width, 'height': height, 'fps': fps,
               'scenes': scene_count,
               'clips': sum(len(layer['clips']) for layer in project['timeline_layers'])}
    renderer.emit('complete', output=str(output), **summary)
    return summary

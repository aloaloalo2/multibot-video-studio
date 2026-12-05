"""Encode a repeated stream loop once, then copy its video while mixing audio."""
import json
import math
from pathlib import Path
import subprocess
import sys
import shutil
import tempfile

from stream_media import LIVE_BITRATE, LIVE_X265, live_rate_options, loop_command

SEAM_OVERLAP = 0.5   # seconds the end of a loop cross-fades into its start, so no repeat clicks


def run_progress(command, duration, start, end):
    process = subprocess.Popen(command + ['-stats_period', '0.2', '-progress', 'pipe:1'], stdout=subprocess.PIPE, text=True)
    previous = None
    for line in process.stdout:
        key, _, value = line.strip().partition('=')
        if key == 'out_time_us':
            try:
                fraction = min(1, max(0, int(value) / 1_000_000 / duration))
            except ValueError:
                continue
            progress = round(start + (end - start) * fraction)
            if progress != previous:
                print(json.dumps({'stage': 'stream_fast', 'progress': progress}), flush=True)
                previous = progress
    process.stdout.close()
    if process.wait():
        raise subprocess.CalledProcessError(process.returncode, command)


MAX_SOUNDS = 8   # sound rows mixed under the loop: music, fire, rain… (user, 2 December 2026)


def sound_parts(manifest):
    """Each sound row as one input: a row of the same file repeated end to end (a generated fire of an exact
    fraction of the cycle) loops that file; any other clip is its own input. None when there are too many."""
    parts = []
    for layer in manifest.get('timeline_layers', []):
        clips = sorted((c for c in layer['clips'] if c['type'] == 'audio' and c.get('source')), key=lambda c: c['start'])
        if not clips:
            continue
        first = clips[0]
        repeated = len(clips) > 1 and all(
            c['source'] == first['source'] and not c.get('trim_start') and c.get('volume') == first.get('volume')
            for c in clips) and all(abs(b['start'] - (a['start'] + a['duration'])) < .005 for a, b in zip(clips, clips[1:]))
        if repeated:
            parts.append({'source': first['source'], 'start': first['start'], 'trim_start': 0, 'volume': first.get('volume', 1),
                          'duration': clips[-1]['start'] + clips[-1]['duration'] - first['start'], 'loop': True})
        else:
            parts += [{'source': c['source'], 'start': c['start'], 'trim_start': c.get('trim_start') or 0,
                       'volume': c.get('volume', 1), 'duration': c['duration']} for c in clips]
    return parts if len(parts) <= MAX_SOUNDS else None


def plan(manifest):
    video, audio = [], []
    for layer in manifest.get('timeline_layers', []):
        for clip in layer['clips']:
            (audio if clip['type'] == 'audio' else video).append(clip)
    if len(video) < 2:
        return None
    audio = sound_parts(manifest)
    if audio is None:
        return None
    video.sort(key=lambda clip: clip['start'])
    first = video[0]
    defaults = dict(x=.5, y=.5, width=1, height=1, scale=1, opacity=1)
    if not first.get('source') or any(
        c['type'] != 'video' or not c.get('stream_looped') or c.get('trim_start')
        or c.get('transition', {}).get('type', 'cut') != 'cut'
        or any(c.get(k) for k in ('keyframes','preset','mask','blur','visual_effect','shadow','motion_blur','join_in','join_out'))
        or any(c.get(k, v) != v for k,v in defaults.items())
        or any(c.get(k) != first.get(k) for k in ('source','volume','layer_contrast','layer_brightness','layer_sharpness','layer_tone'))
        for c in video
    ):
        return None
    total = manifest['duration']
    period = total / len(video)
    if any(abs(c['start']-i*period) > .002 or abs(c['duration']-period) > .002 for i,c in enumerate(video)):
        return None
    return first, audio, total, period


def run(manifest, output, *, steps=(1, 74, 98)):
    start, encoded, finished = steps
    clip, music, total, period = plan(manifest)
    source = Path(clip['source'])
    has_audio = bool(subprocess.check_output(['ffprobe', '-v', 'error', '-select_streams', 'a:0', '-show_entries', 'stream=index', '-of', 'csv=p=0', str(source)]).strip())
    loop_period = period - SEAM_OVERLAP
    fps = manifest['fps']
    frames = round(loop_period * fps)
    if frames < 1:
        raise ValueError('Loop is shorter than one frame')
    with tempfile.TemporaryDirectory(dir=output.parent) as directory:
        seamless = Path(directory) / 'seamless.mp4'
        middle = round((start + encoded) / 2)
        run_progress(loop_command(source, seamless, period, has_audio, SEAM_OVERLAP), period, start, middle)
        loop = Path(directory) / 'loop.mp4'
        fps = frames / loop_period
        gop = max(1, math.floor(fps * 2))
        filters = []
        if clip.get('layer_contrast'):
            sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'engine'))
            from visual_effects import contrast_filter
            filters += contrast_filter(clip['layer_contrast'])
        if clip.get('layer_brightness'):
            sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'engine'))
            from visual_effects import brightness_filter
            filters += brightness_filter(clip['layer_brightness'])
        if clip.get('layer_sharpness'):
            sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'engine'))
            from visual_effects import sharpness_filter
            filters += sharpness_filter(clip['layer_sharpness'])
        if clip.get('layer_tone'):
            sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'engine'))
            from visual_effects import tone_filters
            filters += ['format=rgba', *tone_filters(clip['layer_tone'])]
        w,h = manifest['width'],manifest['height']
        filters += [f'scale={w}:{h}:force_original_aspect_ratio=decrease',f'pad={w}:{h}:(ow-iw)/2:(oh-ih)/2', 'setsar=1', f'fps={fps:.8f}', 'tpad=stop_mode=clone:stop_duration=1']
        base = ['ffmpeg','-nostdin','-v','error','-y']
        if manifest.get('youtube_seconds'):
            rate_options = ['-crf', '23', '-maxrate', '3500k', '-bufsize', '7000k']
            mode = ''
        else:
            rate_options = live_rate_options(LIVE_BITRATE)
            mode = ':' + LIVE_X265
        print(json.dumps({'stage':'stream_fast','progress':start}),flush=True)
        run_progress(base + ['-i',str(seamless),'-map','0:v:0','-an','-vf',','.join(filters),
                       '-frames:v',str(frames),'-c:v','libx265','-preset','fast','-bf','0',*rate_options,
                       '-pix_fmt','yuv420p','-tag:v','hvc1',
                       '-x265-params',f'keyint={gop}:min-keyint={gop}:scenecut=0:open-gop=0:log-level=error{mode}',str(loop)], loop_period, middle, encoded)
        cmd = base + ['-stream_loop','-1','-i',str(loop)]
        sound = []
        if has_audio and clip.get('volume', 0):
            cmd += ['-stream_loop','-1','-i',str(seamless)]
            sound.append(f"[1:a]aresample=44100:async=1:first_pts=0,volume={clip['volume']}[fire]")
        labels = ['[fire]'] if sound else []
        for number, track in enumerate(music):
            index = len(labels) + 1
            cmd += (['-stream_loop','-1'] if track.get('loop') else []) + ['-i',track['source']]
            sound.append(f"[{index}:a]atrim=start={track['trim_start']}:duration={track['duration']},asetpts=PTS-STARTPTS,volume={track['volume']},adelay={round(track['start']*1000)}:all=1[s{number}]")
            labels.append(f'[s{number}]')
        cmd += ['-map','0:v:0']
        if sound:
            mix = f'amix=inputs={len(labels)}:normalize=0,alimiter=limit=0.891:level=false,' if len(labels) > 1 else ''
            sound.append(''.join(labels) + mix + 'aresample=44100:async=1:first_pts=0,asetpts=N/SR/TB,apad[out]')
            cmd += ['-filter_complex',';'.join(sound),'-map','[out]']
        else:
            cmd = base + ['-stream_loop','-1','-i',str(loop),'-f','lavfi','-i','anullsrc=r=44100:cl=stereo','-map','0:v:0','-map','1:a:0']
        run_progress(cmd + ['-t',str(total),'-c:v','copy','-c:a','aac','-ac','2','-ar','44100','-b:a','128k','-movflags','+faststart',str(output)],
                     total, encoded, finished)


if __name__ == '__main__':
    manifest = json.loads(Path(sys.argv[1]).read_text())
    output = Path(sys.argv[2])
    if manifest.get('youtube_seconds'):
        with tempfile.TemporaryDirectory(dir=output.parent) as folder:
            keep_short = manifest.get('keep_stream_copy')
            if keep_short:
                short = output.with_name(output.stem + '-short.mp4')
                run({**manifest, 'youtube_seconds': None}, short, steps=(1, 30, 40))
                print(json.dumps({'stage': 'stream_copy_ready'}), flush=True)
            cycle = Path(folder) / 'cycle.mp4'
            run(manifest, cycle, steps=(40, 49, 55) if keep_short else (1, 30, 55))
            estimate = math.ceil(cycle.stat().st_size * manifest['youtube_seconds'] / manifest['duration'])
            if shutil.disk_usage(output.parent).free < estimate + 1024**3:
                raise RuntimeError(f'Для довгого відео потрібно приблизно {estimate / 1024**3:.1f} ГБ.')
            run_progress(['ffmpeg','-nostdin','-v','error','-y','-stream_loop','-1',
                            '-i',str(cycle),'-t',str(manifest['youtube_seconds']),
                            '-c:v','copy','-af','asetpts=N/SR/TB','-c:a','aac','-ac','2',
                            '-ar','44100','-b:a','128k','-movflags','+faststart',str(output)],
                         manifest['youtube_seconds'], 55, 98)
    else:
        run(manifest, output)

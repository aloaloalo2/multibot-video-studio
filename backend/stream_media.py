"""Create loopable or AI-upscaled media for a Studio project."""
import json
import math
import copy
import os
import shutil
import signal
import subprocess
import threading
import time
import uuid
from fractions import Fraction
from pathlib import Path

import agent_runtime
import store
import platform_os

LOCK = threading.RLock()
ACTIVE = set()
PAUSED = set()
PROCESSES = {}
CONDITION = threading.Condition(LOCK)
VT_SOURCE = store.APP_ROOT / 'engine/vt_upscale.swift'
VT_BINARY = store.DATA_ROOT / 'engines/vt_upscale'
APPLE_SCALER_WORKS = False
UPSCALE_SCALE = r'scale=w=min(3840\,2160*iw/ih):h=min(2160\,3840*ih/iw):force_divisible_by=2'


def state(pid):
    with LOCK:
        job = store.read_json(store.project_dir(pid) / 'stream-media.json', {}) or {}
        if job.get('status') in {'queued', 'running'} and pid not in ACTIVE:
            job.update(status='failed', error='Обробку перервано перезапуском студії.', finished_at=time.time())
            store.atomic_json(store.project_dir(pid) / 'stream-media.json', job)
        return job or None


def save(pid, job, **fields):
    with LOCK:
        job.update(**fields)
        store.atomic_json(store.project_dir(pid) / 'stream-media.json', job)


def probe(path):
    ffprobe = shutil.which('ffprobe')
    if not ffprobe: raise store.StudioError('Не знайдено ffprobe.')
    result = subprocess.run([ffprobe, '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(path)], capture_output=True, text=True, timeout=30, check=True)
    data = json.loads(result.stdout)
    video = next((s for s in data['streams'] if s.get('codec_type') == 'video'), None)
    if not video: raise store.StudioError('У файлі немає відео.')
    duration = float(data.get('format', {}).get('duration') or 0)
    if duration <= 0: raise store.StudioError('Не вдалося визначити тривалість відео.')
    return video, duration, any(s.get('codec_type') == 'audio' for s in data['streams'])


def audio_duration(path):
    result = subprocess.run([shutil.which('ffprobe') or 'ffprobe','-v','error','-select_streams','a:0','-show_entries','stream=codec_type:format=duration','-of','json',str(path)],capture_output=True,text=True,timeout=30,check=True)
    data = json.loads(result.stdout)
    if not data.get('streams'): raise store.StudioError('У файлі немає аудіо.')
    duration = float(data.get('format',{}).get('duration') or 0)
    if duration <= 0: raise store.StudioError('Не вдалося визначити тривалість аудіо.')
    return duration


def audio_loop_command(source, output, trim, duration, overlap):
    start, length, fade = (f'{x:.6f}' for x in (trim, duration, overlap))
    filters = (f'[0:a]atrim=start={start}:duration={length},asetpts=PTS-STARTPTS,asplit=2[a0][a1];'
               f'[a0]atrim=start={fade},asetpts=PTS-STARTPTS[main];'
               f'[a1]atrim=duration={fade},asetpts=PTS-STARTPTS[head];'
               f'[main][head]acrossfade=d={fade}:c1=tri:c2=tri[a]')
    return [shutil.which('ffmpeg') or 'ffmpeg','-hide_banner','-loglevel','error','-y','-i',str(source),'-filter_complex',filters,'-map','[a]','-c:a','pcm_s16le',str(output)]


def loop_command(source, output, duration, audio, overlap):
    # Start at the end of the head; blend tail into that head at the end.
    head = f'{overlap:.6f}'
    offset = f'{duration - 2 * overlap:.6f}'
    filters = [f'[0:v]split=2[v0][v1];[v0]trim=start={head},setpts=PTS-STARTPTS[main];'
               f'[v1]trim=duration={head},setpts=PTS-STARTPTS[head];'
               f'[main][head]xfade=transition=fade:duration={head}:offset={offset},format=yuv420p[v]']
    if audio:
        filters.append(f'[0:a]asplit=2[a0][a1];[a0]atrim=start={head},asetpts=PTS-STARTPTS[am];'
                       f'[a1]atrim=duration={head},asetpts=PTS-STARTPTS[ah];[am][ah]acrossfade=d={head}:c1=tri:c2=tri[a]')
    return [shutil.which('ffmpeg') or 'ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-i', str(source),
            '-filter_complex', ';'.join(filters), '-map', '[v]', *(['-map', '[a]', '-c:a', 'aac', '-b:a', '192k'] if audio else ['-an']),
            '-c:v', 'libx264', '-preset', 'medium', '-crf', '18', '-movflags', '+faststart', str(output)]


LIVE_BITRATE = 23_600_000


def live_rate_options(rate):
    # the buffer holds one second, not two: with two the keyframes of a short loop pushed a 4K export to 28.5 Mbit/s, past
    # the 28 Mbit/s Stream Studio takes as it is, and the server encoded the whole video again (user, 4 December 2026:
    # «чому це відео оптимізація? то ж це експорт був з відео кей»); with one it came out at 25.0
    return ['-b:v', str(rate), '-minrate', str(rate), '-maxrate', str(rate), '-bufsize', str(rate)]


LIVE_X265 = 'strict-cbr=1:hrd=1:vbv-init=1'


def optimized_command(source, output, fps):
    keyint = max(2, round(float(fps) * 2))
    return [shutil.which('ffmpeg') or 'ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-i', str(source),
            '-map', '0:v:0', '-map', '0:a:0?', '-c:v', 'libx265', '-preset', 'medium', *live_rate_options(LIVE_BITRATE), '-pix_fmt', 'yuv420p', '-tag:v', 'hvc1',
            '-x265-params', f'keyint={keyint}:min-keyint={keyint}:scenecut=0:open-gop=0:{LIVE_X265}', '-force_key_frames', 'expr:gte(t,n_forced*2)',
            '-c:a', 'aac', '-b:a', '128k', '-ac', '2', '-ar', '44100', '-movflags', '+faststart', str(output)]


def validate_optimized(path):
    video, _, _ = probe(path)
    if video.get('codec_name') != 'hevc' or video.get('pix_fmt') != 'yuv420p':
        raise RuntimeError('Підготовлений файл не відповідає формату H.265.')


def run_command(command, log, pid=None):
    with log.open('ab') as out:
        with CONDITION:
            while pid and pid in PAUSED:
                CONDITION.wait()
            process = subprocess.Popen(command, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
            if pid: PROCESSES[pid] = process
        try:
            code = process.wait(timeout=86400)
        finally:
            with CONDITION:
                if pid and PROCESSES.get(pid) is process: PROCESSES.pop(pid, None)
        if code:
            raise RuntimeError('Не вдалося обробити відео. ' + log.read_text(errors='replace')[-1200:])


def control(pid, command):
    if command not in {'pause', 'resume'}: raise store.StudioError('Невідома дія.')
    with CONDITION:
        job = state(pid)
        if pid not in ACTIVE or not job or job.get('kind') != 'upscale' or job.get('status') not in {'queued','running'}:
            raise store.StudioError('Немає активної обробки 4K.', 409)
        if command == 'pause':
            PAUSED.add(pid)
        else:
            PAUSED.discard(pid)
        process = PROCESSES.get(pid)
        if process and process.poll() is None:
            try: platform_os.killpg(process.pid, platform_os.SIGSTOP if command == 'pause' else platform_os.SIGCONT)
            except ProcessLookupError: pass
        save(pid, job, paused=command == 'pause')
        if command == 'resume': CONDITION.notify_all()
        return status(pid)


def start(pid, kind, asset_id, overlap, export_active, timeline_clip_id=None, layer_id=None):
    if kind not in {'loop', 'upscale', 'audio_loop', 'fill_loop'}: raise store.StudioError('Невідома обробка.')
    project = store.load_project(pid)
    fill = None
    if kind == 'fill_loop':
        layer = store.layer_by_id(project, str(layer_id or ''))
        clips = sorted(layer.get('clips', []), key=lambda c: float(c.get('start', 0)))
        if len(clips) < 2 or any(c.get('kind') != 'video' or not c.get('stream_looped') or c.get('asset_id') != clips[0].get('asset_id') for c in clips):
            raise store.StudioError('Спочатку зацикліть відео на цій доріжці.')
        period = float(clips[0]['duration'])
        if period < .1 or any(abs(float(c.get('duration', 0))-period) > .002 for c in clips[:-1]) or any(abs(float(b['start']) - float(a['start']) - float(a['duration'])) > .005 for a,b in zip(clips, clips[1:])):
            raise store.StudioError('На доріжці мають бути послідовні однакові повтори.')
        audio_end = max((float(c.get('start', 0))+float(c.get('duration', 0)) for t in project['tracks'] for c in t.get('clips', []) if c.get('kind') == 'audio'), default=0)
        start_at = float(clips[0]['start']); span = audio_end - start_at
        if span < period * 2 or audio_end > store.MAX_SECONDS: raise store.StudioError('Музика має бути довшою за два повтори.')
        count = max(2, round(span / period))
        if count > 20000: raise store.StudioError('Забагато повторів на таймлайні.')
        target = span / count
        if abs(target / period - 1) > .05: raise store.StudioError('Різниця тривалості завелика для плавного заповнення.')
        fill = {'layer_id':layer['id'], 'clips':copy.deepcopy(layer['clips']), 'audio_end':audio_end, 'count':count, 'period':period, 'target':target}
        asset_id = clips[0]['asset_id']
    asset = store.resolve_asset(project, str(asset_id))
    if asset.get('kind') != ('audio' if kind=='audio_loop' else 'video'): raise store.StudioError('Оберіть відповідний медіафайл.')
    source = Path(asset['path'])
    video, duration, audio = (None,audio_duration(source),True) if kind=='audio_loop' else probe(source)
    replace_layer = None
    if kind == 'upscale' and layer_id:
        layer = store.layer_by_id(project, str(layer_id))
        matching = [c for c in layer.get('clips', []) if c.get('kind') == 'video' and c.get('asset_id') == asset_id]
        if not matching: raise store.StudioError('Цього відео більше немає на вибраній доріжці.', 409)
        replace_layer = {'layer_id': layer['id'], 'clips': copy.deepcopy(matching), 'source_asset_id': asset_id}
    timeline_clip = None
    if timeline_clip_id is not None:
        if kind not in {'loop','audio_loop'}: raise store.StudioError('Повтор на таймлайні доступний для лупу.')
        layer, clip = store.clip_by_id(project, str(timeline_clip_id))
        if clip.get('kind') != ('audio' if kind=='audio_loop' else 'video') or clip.get('asset_id') != asset_id or len(layer.get('clips', [])) != 1 or clip.get('stream_looped'):
            raise store.StudioError('Оберіть один незакільцьований кліп на шарі.', 409)
        if kind=='loop' and (float(clip.get('trim_start') or 0) > .05 or abs(float(clip.get('duration') or 0)-duration) > .15):
            raise store.StudioError('Для лупу потрібен повний відеокліп без обрізання.', 409)
        timeline_clip = dict(clip)
        if kind=='audio_loop': duration = float(clip['duration'])
    if kind=='audio_loop' and timeline_clip is None: raise store.StudioError('Оберіть аудіо на таймлайні.')
    try: overlap = float(overlap if overlap is not None else 1)
    except (TypeError, ValueError): raise store.StudioError('Укажіть тривалість переходу.')
    if kind in {'loop','audio_loop'} and not 0.1 <= overlap <= min(5, duration / 3):
        raise store.StudioError('Перехід має бути від 0,1 с до третини довжини відео, не більше 5 с.')
    if kind == 'upscale' and shutil.disk_usage(store.project_dir(pid)).free < 2 * 1024**3:
        raise store.StudioError('Для 4K потрібно щонайменше 2 ГБ вільного місця.', 507)
    if not shutil.which('ffmpeg'): raise store.StudioError('Не знайдено FFmpeg.')
    with LOCK:
        if pid in ACTIVE or export_active(pid): raise store.StudioError('Дочекайтеся завершення обробки або експорту.', 409)
        guard = agent_runtime.acquire_project_guard(pid, 'stream-media')
        if not guard: raise store.StudioError('Над проєктом уже працює агент або експорт.', 409)
        job = {'id': uuid.uuid4().hex, 'status': 'queued', 'kind': kind, 'asset_id': asset_id,
               'source_name': asset.get('name', source.name), 'created_at': time.time(),
               'original_width':asset.get('original_width') or (video.get('width') if video and asset.get('source')=='upload' else None),
               'original_height':asset.get('original_height') or (video.get('height') if video and asset.get('source')=='upload' else None)}
        if timeline_clip is not None: job['timeline_clip'] = timeline_clip
        if fill is not None: job['fill'] = fill
        if replace_layer is not None: job['replace_layer'] = replace_layer
        ACTIVE.add(pid)
        try:
            save(pid, job)
            threading.Thread(target=run, args=(pid, job, source, video, duration, audio, overlap, guard), daemon=True).start()
        except Exception:
            ACTIVE.discard(pid); PAUSED.discard(pid); PROCESSES.pop(pid, None); CONDITION.notify_all(); guard.close(); raise
        return dict(job)


def vt_binary():
    if not shutil.which('swiftc'): return None
    if not VT_BINARY.is_file() or VT_BINARY.stat().st_mtime < VT_SOURCE.stat().st_mtime:
        VT_BINARY.parent.mkdir(parents=True, exist_ok=True)
        temp = VT_BINARY.with_suffix('.tmp')
        built = subprocess.run([shutil.which('swiftc'), '-O', str(VT_SOURCE), '-o', str(temp)], capture_output=True, text=True, timeout=600)
        if built.returncode:
            temp.unlink(missing_ok=True)
            return None
        os.replace(temp, VT_BINARY)
    return VT_BINARY


def vt_ready(binary):
    try:
        check = subprocess.run([str(binary), '--check'], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return check.returncode == 0 and check.stdout.strip() == 'ready'


def vt_supported(video):
    return int(video.get('width') or 0) <= 1920 and int(video.get('height') or 0) <= 1080


def upscale_video(pid, job, source, video, duration, audio, work, log):
    # Apple's scaler returned all-black frames on macOS 27.2.1 (5 December 2026): the output buffers stay zero
    binary = vt_binary() if APPLE_SCALER_WORKS and vt_supported(video) else None
    if binary is None or not vt_ready(binary):
        run_command([shutil.which('ffmpeg') or 'ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-i', str(source),
                     '-vf', UPSCALE_SCALE + ',cas=strength=0.4', '-map', '0:v', *(['-map', '0:a?', '-c:a', 'aac', '-b:a', '192k'] if audio else ['-an']),
                     '-c:v', 'libx264', '-preset', 'medium', '-crf', '18', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(work / 'output.mp4')], log, pid)
        return work / 'output.mp4'
    picture = work / 'picture.mp4'
    frames = max(1, round(duration * float(Fraction(video.get('avg_frame_rate') or '25/1') or 25)))
    save(pid, job, stage='Збільшення відео', total=frames, output=str(log), progress='log')
    run_command([str(binary), str(source), str(picture), '--width', '3840', '--height', '2160'], log, pid)
    output = work / 'output.mp4'
    mux = [shutil.which('ffmpeg') or 'ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-i', str(picture), '-i', str(source),
           '-map', '0:v', *(['-map', '1:a?', '-c:a', 'aac', '-b:a', '192k'] if audio else []), '-c:v', 'copy', '-movflags', '+faststart', str(output)]
    run_command(mux, log, pid)
    picture.unlink(missing_ok=True)
    return output


def run(pid, job, source, video, duration, audio, overlap, guard):
    work = store.project_dir(pid) / 'work' / ('stream-media-' + job['id'])
    try:
        work.mkdir(parents=True)
        output = work / ('Audio Loop.wav' if job['kind']=='audio_loop' else 'Заповнення.mp4' if job['kind']=='fill_loop' else 'Loop.mp4' if job['kind'] == 'loop' else '4K AI.mp4')
        log = work / 'processing.log'
        save(pid, job, status='running', stage='Зациклення' if job['kind'] in {'loop','audio_loop'} else 'Підготовка кадрів')
        if job['kind'] == 'fill_loop':
            fill = job['fill']; ratio = fill['target'] / fill['period']
            filters = f'[0:v]trim=duration={fill["period"]:.9f},setpts=(PTS-STARTPTS)*{ratio:.12f}[v]'
            if audio: filters += f';[0:a]atrim=duration={fill["period"]:.9f},asetpts=PTS-STARTPTS,atempo={1/ratio:.12f}[a]'
            cmd = [shutil.which('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-y', '-i', str(source), '-filter_complex', filters, '-map', '[v]', *(['-map','[a]','-c:a','aac','-b:a','192k'] if audio else ['-an']), '-c:v','libx264','-preset','medium','-crf','18','-fps_mode','vfr','-pix_fmt','yuv420p','-movflags','+faststart',str(output)]
            run_command(cmd, log, pid)
        elif job['kind'] == 'loop':
            run_command(loop_command(source, output, duration, audio, overlap), log, pid)
        elif job['kind'] == 'audio_loop':
            run_command(audio_loop_command(source,output,float(job['timeline_clip'].get('trim_start') or 0),duration,overlap),log,pid)
        else:
            save(pid, job, stage='Збільшення відео')
            result = upscale_video(pid, job, source, video, duration, audio, work, log)
            shutil.move(str(result), str(output))
        result_duration = audio_duration(output) if job['kind']=='audio_loop' else probe(output)[1]
        asset = store.import_asset_file(store.load_project(pid), output, 'stream-processing')
        if job.get('original_width') and job.get('original_height'):
            with store.LOCK:
                current = store.load_project(pid)
                stored = next((a for a in current.get('assets',[]) if a.get('id') == asset['id']), None)
                if stored is not None:
                    stored.update(original_width=job['original_width'], original_height=job['original_height'])
                    current['revision'] += 1
                    store.save_project(current)
        if job.get('fill'):
            with store.LOCK:
                current = store.load_project(pid); fill = job['fill']
                layer = store.layer_by_id(current, fill['layer_id'])
                audio_end = max((float(c.get('start', 0))+float(c.get('duration', 0)) for t in current['tracks'] for c in t.get('clips', []) if c.get('kind') == 'audio'), default=0)
                if layer['clips'] != fill['clips'] or abs(audio_end-fill['audio_end']) > .001:
                    raise store.StudioError('Таймлайн змінився під час обробки. Результат збережено в медіатеці.', 409)
                store.apply_action(pid, 'fill_loop_fitted', {'layer_id':layer['id'], 'asset_id':asset['id'], 'count':fill['count'], 'audio_end':audio_end}, expected_revision=current.get('revision',0))
        if job.get('replace_layer'):
            with store.LOCK:
                current = store.load_project(pid); replacement = job['replace_layer']
                layer = store.layer_by_id(current, replacement['layer_id'])
                matching = [c for c in layer.get('clips', []) if c.get('kind') == 'video' and c.get('asset_id') == replacement['source_asset_id']]
                # only where the clips stand counts: a volume, opacity or correction changed meanwhile stays and the 4K
                # takes the clips' place (3 December 2026: a volume moved during the upscale left the 4K unused)
                where = lambda clips: [(c.get('id'), round(float(c.get('start') or 0), 4), round(float(c.get('duration') or 0), 4), round(float(c.get('trim_start') or 0), 4)) for c in clips]
                if where(matching) != where(replacement['clips']):
                    raise store.StudioError('Відео на доріжці змінилося під час обробки. 4K збережено в медіатеці.', 409)
                store.apply_action(pid, 'replace_layer_video', {'layer_id':layer['id'], 'old_asset_id':replacement['source_asset_id'], 'asset_id':asset['id']}, expected_revision=current.get('revision',0))
        if job.get('timeline_clip'):
            with store.LOCK:
                current = store.load_project(pid)
                layer, clip = store.clip_by_id(current, job['timeline_clip']['id'])
                if clip != job['timeline_clip'] or len(layer.get('clips', [])) != 1:
                    raise store.StudioError('Кліп змінився під час обробки. Луп збережено в медіатеці.', 409)
                store.apply_action(pid, 'repeat_clip', {'clip_id':clip['id'],'asset_id':asset['id'],'period':result_duration,'duration':result_duration*2,'stream_looped':True}, expected_revision=current.get('revision',0))
        save(pid, job, status='done', stage='Готово', result_asset=asset['id'], result_name=asset['name'], finished_at=time.time())
    except Exception as error:
        save(pid, job, status='failed', error=str(error)[:2000], finished_at=time.time())
    finally:
        shutil.rmtree(work, ignore_errors=True)
        with LOCK:
            ACTIVE.discard(pid); PAUSED.discard(pid); PROCESSES.pop(pid, None); CONDITION.notify_all(); guard.close()


def status(pid):
    job = state(pid)
    if job and job.get('status') == 'running' and job.get('output') and job.get('total'):
        try:
            if job.get('progress') == 'log':
                lines = Path(job['output']).read_text(errors='replace').splitlines()
                job['done'] = min(job['total'], sum(1 for line in lines if line.startswith('frame ')))
            else:
                job['done'] = min(job['total'], sum(1 for p in Path(job['output']).iterdir() if p.suffix == '.png'))
        except OSError: job['done'] = 0
    if job:
        job.pop('output', None)
        job['paused'] = pid in PAUSED
    return job

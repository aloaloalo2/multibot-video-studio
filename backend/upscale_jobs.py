"""Upscaling a project's video to 4K with Real-ESRGAN, shown on the studio's cards (user, 29 November 2026: «я
переробляв в фоні на 4к… скільки % вже готов? можеш в студії показувати це?»).

The upscale itself runs outside the studio (realesrgan over a folder of frames). It is registered in
`projects/<id>/upscale.json`: {"label", "total" frames, "output" folder of finished frames, "pid" of the process}; the
progress is the number of finished frames in that folder. A job whose process is gone is finished (or stopped) and is
no longer shown.

With "result" (the finished video) and "replace_asset" (the asset it upscales) the studio swaps the video itself once the
process is over (user, 29 November 2026: «студія має сама замінити»): the result is imported and every clip of the old
asset takes it, in one undo step; "replaced" records it, so it happens once."""
import os
import threading
from pathlib import Path

import store
import platform_os

KIND = 'збільшення до 4K'


def path(pid: str) -> Path:
    return store.project_dir(pid) / 'upscale.json'


def register(pid: str, total: int, output: str, process: int, label: str = '', result: str = '', replace_asset: str = '') -> dict:
    job = {'label': label, 'total': int(total), 'output': str(output), 'pid': int(process)}
    if result and replace_asset:
        job.update(result=str(result), replace_asset=str(replace_asset))
    store.atomic_json(path(pid), job)
    return job


def alive(process) -> bool:
    try:
        platform_os.kill(int(process), 0)
        return True
    except (OSError, ValueError, TypeError):
        return False


def progress(pid: str):
    """{done, total, progress %} of a running upscale, or None."""
    job = store.read_json(path(pid), {}) if path(pid).is_file() else {}
    if not isinstance(job, dict) or not job.get('total') or not alive(job.get('pid')):
        return None
    try:
        done = sum(1 for f in Path(job['output']).iterdir() if f.suffix.lower() == '.png')
    except OSError:
        done = 0
    total = int(job['total'])
    return {'done': min(done, total), 'total': total, 'progress': min(99, int(done * 100 / total)), 'label': job.get('label', '')}


FINISHING = threading.Lock()


def finish(pid: str) -> bool:
    """Swaps the finished video in when its process is over; True when it did."""
    if not FINISHING.acquire(blocking=False):
        return False
    try:
        job = store.read_json(path(pid), {}) if path(pid).is_file() else {}
        if not isinstance(job, dict) or job.get('replaced') or not job.get('result') or alive(job.get('pid')):
            return False
        result = Path(job['result'])
        if not result.is_file() or result.stat().st_size < 1024 or not store.media_duration(result):
            return False
        project = store.load_project(pid)
        asset = store.import_asset_file(project, result, 'upscale')
        project = store.load_project(pid)
        clips = [c['id'] for t in project.get('tracks', []) for c in t.get('clips', []) if c.get('asset_id') == job['replace_asset']]
        if clips:
            store.apply_action(pid, 'batch', {'actions': [{'type': 'replace_clip_asset', 'payload': {'clip_id': c, 'asset_id': asset['id']}} for c in clips]})
            # the clips keep the old file's name otherwise: they show the new one, so the swap is visible
            project = store.load_project(pid)
            store.apply_action(pid, 'batch', {'actions': [{'type': 'update_clip', 'payload': {'clip_id': c, 'changes': {'title': asset['name']}}} for c in clips]})
        job.update(replaced=True, new_asset=asset['id'], clips=len(clips))
        store.atomic_json(path(pid), job)
        return True
    except (OSError, ValueError, store.StudioError):
        return False
    finally:
        FINISHING.release()


def activities() -> list:
    """The running upscales as studio activities, read from the few projects that have an upscale.json."""
    found = []
    for file in store.DATA_ROOT.glob('projects/*/upscale.json'):
        pid = file.parent.name
        state = progress(pid)
        if not state:
            threading.Thread(target=finish, args=(pid,), daemon=True).start()
            continue
        try:
            channel = store.listed_project(file.parent / 'project.json').get('channel_id')
        except (OSError, ValueError, store.StudioError):
            channel = None
        found.append({'project_id': pid, 'channel_id': channel, 'kind': KIND, 'status': 'running', **state})
    return found

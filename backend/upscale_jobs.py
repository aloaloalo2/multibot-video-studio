"""Upscaling a project's video to 4K with Real-ESRGAN, shown on the studio's cards (user, 29 November 2026: «я
переробляв в фоні на 4к… скільки % вже готов? можеш в студії показувати це?»).

The upscale itself runs outside the studio (realesrgan over a folder of frames). It is registered in
`projects/<id>/upscale.json`: {"label", "total" frames, "output" folder of finished frames, "pid" of the process}; the
progress is the number of finished frames in that folder. A job whose process is gone is finished (or stopped) and is
no longer shown."""
import os
from pathlib import Path

import store

KIND = 'збільшення до 4K'


def path(pid: str) -> Path:
    return store.project_dir(pid) / 'upscale.json'


def register(pid: str, total: int, output: str, process: int, label: str = '') -> dict:
    job = {'label': label, 'total': int(total), 'output': str(output), 'pid': int(process)}
    store.atomic_json(path(pid), job)
    return job


def alive(process) -> bool:
    try:
        os.kill(int(process), 0)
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


def activities() -> list:
    """The running upscales as studio activities, read from the few projects that have an upscale.json."""
    found = []
    for file in store.DATA_ROOT.glob('projects/*/upscale.json'):
        pid = file.parent.name
        state = progress(pid)
        if not state:
            continue
        try:
            channel = store.listed_project(file.parent / 'project.json').get('channel_id')
        except (OSError, ValueError, store.StudioError):
            channel = None
        found.append({'project_id': pid, 'channel_id': channel, 'kind': KIND, 'status': 'running', **state})
    return found

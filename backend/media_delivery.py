"""Small, versioned read-only project cache for bursts of preview media requests."""
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path
import hashlib
import os
import subprocess
import tempfile
import threading
import store

_LOCK = threading.RLock()
_PROJECTS = OrderedDict()
_MAX_PROJECTS = 4
_PREVIEW_LOCK = threading.Lock()
_LOOP_PREVIEW_CACHE_LIMIT = 32 * 1024 * 1024


def resolve(pid, aid):
    # Timeline/asset edits and deletion change the project file atomically. Read
    # its stamp on every request; never reuse a project from a different version.
    stat = store.project_path(pid).stat()
    version = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
    with _LOCK:
        hit = _PROJECTS.get(pid)
        if hit is None or hit[0] != version:
            project = store.load_project(pid)
            _PROJECTS[pid] = (version, project)
        else:
            project = hit[1]
        _PROJECTS.move_to_end(pid)
        while len(_PROJECTS) > _MAX_PROJECTS:
            _PROJECTS.popitem(last=False)
        try:
            # Still validate the actual path on each request, including symlinks
            # and retained audio. Cached metadata never grants file access.
            asset = store.resolve_asset(project, aid)
        except store.StudioError as error:
            if error.status != 404 or hit is None:
                raise
            # A new derived channel-logo ID can appear without a timeline edit.
            project = store.load_project(pid)
            _PROJECTS[pid] = (version, project)
            asset = store.resolve_asset(project, aid)
    return project, asset


def loop_preview(project, asset):
    """Use a small silent copy for short video loops whose audio is played separately."""
    source = Path(asset['path'])
    if asset['kind'] != 'video':
        return source
    stat = source.stat()
    version = hashlib.sha256(f'{source}:{stat.st_size}:{stat.st_mtime_ns}'.encode()).hexdigest()
    name = store.project_dir(project['id']) / 'thumbnails' / f'loop-720-{version}.mp4'
    if name.is_file():
        return name
    with _PREVIEW_LOCK:
        if name.is_file():
            return name
        try:
            return _build_loop_preview(source, name, _loop_source_info(source, version))
        except (OSError, ValueError, subprocess.SubprocessError, store.StudioError):
            return source


@lru_cache(maxsize=64)
def _loop_source_info(source, version):
    from stream_media import probe

    video, duration, _ = probe(source)
    return duration, max(int(video['width']), int(video['height']))


def _build_loop_preview(source, name, info):
    duration, long_edge = info
    if duration > 20 or long_edge <= 1280:
        return source
    used = sum(item.stat().st_size for item in (store.DATA_ROOT / 'projects').glob('*/thumbnails/loop-720-*.mp4'))
    if used >= _LOOP_PREVIEW_CACHE_LIMIT:
        return source
    name.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=name.parent) as folder:
        output = Path(folder) / 'proxy.mp4'
        threads = str(max(2, (os.cpu_count() or 2) // 3))   # more on a bigger Mac (3 December 2026), a third of the cores at most
        subprocess.run([
            'ffmpeg', '-nostdin', '-v', 'error', '-threads', threads, '-i', str(source),
            '-map', '0:v:0', '-an', '-sn', '-filter_threads', '1',
            '-vf', 'scale=w=1280:h=1280:force_original_aspect_ratio=decrease:force_divisible_by=2',
            '-c:v', 'libx264', '-threads', threads, '-preset', 'veryfast', '-crf', '24',
            '-maxrate', '2M', '-bufsize', '4M', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(output),
        ], check=True, timeout=30, capture_output=True)
        if used + output.stat().st_size > _LOOP_PREVIEW_CACHE_LIMIT:
            return source
        output.replace(name)
    return name

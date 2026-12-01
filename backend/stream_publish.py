"""Upload a completed short export through the Stream Studio library API."""
import json
import os
from pathlib import Path
import threading
import urllib.error
import urllib.request
from urllib.parse import urlsplit

import credentials
import store

BASE = os.environ.get('STREAM_STUDIO_API_URL') or (store.read_json(store.DATA_ROOT / 'stream-studio.json', {}) or {}).get('api_url', '')
LOCK = threading.Lock()
TASKS = {}
STOPS = {}


def running():
    with LOCK:
        return [pid for pid, task in TASKS.items() if task.get('status') in ('running', 'pausing')]


def outputs(jobs):
    result = {}
    for job in jobs:
        target = job.get('export_target')
        candidates = {}
        if target == 'both':
            candidates['stream'] = job.get('stream_output_path')
            if job.get('status') == 'complete':
                candidates['youtube'] = job.get('output_path')
        elif job.get('status') != 'complete':
            continue
        elif target in ('stream', 'youtube'):
            candidates[target] = job.get('output_path')
        elif job.get('stream_optimized'):
            candidates['stream'] = job.get('output_path')
        for kind, path in candidates.items():
            if path and Path(path).is_file():
                result.setdefault(kind, path)
    return result


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class UploadPaused(Exception):
    pass


def transfer(path, key, saved=None, on_progress=None, should_stop=None):
    base = BASE.rstrip('/') + '/'
    opener = urllib.request.build_opener(NoRedirect())

    def request(route, method, body=None, headers=None):
        req = urllib.request.Request(base + route, body, method=method, headers={
            'Authorization': 'Bearer ' + key, **(headers or {})})
        with opener.open(req, timeout=120) as response:
            return json.load(response)

    saved = saved or {}
    media_id = saved.get('media_id')
    if media_id:
        try:
            remote = request('media/' + media_id + '/upload', 'GET')
        except urllib.error.HTTPError as exc:
            if exc.code != 404:
                raise
            remote = None
        if remote and remote['size'] != path.stat().st_size:
            raise ValueError('Розмір файлу на сервері змінився.')
        if remote and remote['status'] in ('analyzing', 'uploaded', 'queued', 'optimizing', 'verifying', 'ready'):
            return
        if remote and remote['status'] != 'uploading':
            raise ValueError('Завантаження на сервері недоступне.')
    else:
        remote = None
    if not remote:
        start = request('uploads', 'POST', json.dumps({
            'name': path.name, 'size': path.stat().st_size}).encode(), {'Content-Type': 'application/json'})
        media_id, offset, size = start['id'], start['offset'], start['chunk_size']
        if offset != 0 or not 0 < size <= 16 * 1024 * 1024:
            raise ValueError('Невірні параметри завантаження.')
    else:
        offset = remote['offset']
        size = 8 * 1024 * 1024
    if not 0 <= offset <= path.stat().st_size:
        raise ValueError('Невірна позиція завантаження.')
    if on_progress:
        on_progress(media_id, offset)
    route = 'media/' + media_id
    with path.open('rb') as source:
        source.seek(offset)
        while True:
            if should_stop and should_stop():
                raise UploadPaused()
            block = source.read(size)
            if not block:
                break
            result = request(route + '/chunk', 'PUT', block, {'X-Upload-Offset': str(offset)})
            offset += len(block)
            if result['offset'] != offset:
                raise ValueError('Сервер не підтвердив отримання частини файлу.')
            if on_progress:
                on_progress(media_id, offset)
    if should_stop and should_stop():
        raise UploadPaused()
    request(route + '/complete', 'POST', b'')


def state_path(pid):
    return store.project_dir(pid) / 'stream-upload.json'


def matches(saved, source):
    if not source or saved.get('source') != str(Path(source).resolve()):
        return False
    try:
        stat = Path(source).stat()
        return saved.get('size') == stat.st_size and saved.get('mtime_ns') == stat.st_mtime_ns
    except OSError:
        return False


def status(pid, source=None):
    with LOCK:
        task = dict(TASKS.get(pid, {}))
        if task.get('status') in ('running', 'pausing'):
            return task
        saved = store.read_json(state_path(pid), {}) or {}
        if matches(saved, source) and saved.get('status') in ('running', 'paused', 'failed'):
            return {'status': 'paused' if saved['status'] == 'running' else saved['status'],
                    'progress': saved.get('progress', 0), 'error': saved.get('error', '')}
        receipt = store.read_json(store.project_dir(pid) / 'stream-publication.json', {}) or {}
        if matches(receipt, source):
            return {'status': 'complete'}
        return {}


def pause(pid):
    with LOCK:
        stop = STOPS.get(pid)
        if stop:
            stop.set()
            TASKS[pid]['status'] = 'pausing'
        return dict(TASKS.get(pid, {}))


def start(project, source):
    pid = project['id']
    path = Path(source).resolve()
    if not store.under(path, Path(project['episode_path']).resolve()) or not path.is_file():
        raise store.StudioError('Готовий файл для Stream Studio недоступний.', 404)
    endpoint = urlsplit(BASE)
    if endpoint.scheme != 'https' or not endpoint.hostname or endpoint.username or endpoint.password or endpoint.query or endpoint.fragment:
        raise store.StudioError('Вкажіть HTTPS-адресу API Stream Studio в локальних налаштуваннях.', 409)
    original = path.stat()
    try:
        key = credentials.vault().read(credentials.service_name('stream-studio'))
    except RuntimeError:
        raise store.StudioError('Додай API-ключ Stream Studio у загальних налаштуваннях.', 409) from None

    with LOCK:
        if TASKS.get(pid, {}).get('status') in ('running', 'pausing'):
            raise store.StudioError('Завантаження вже триває.', 409)
        saved = store.read_json(state_path(pid), {}) or {}
        if not matches(saved, path) or saved.get('status') not in ('running', 'paused', 'failed'):
            saved = {'source': str(path), 'size': original.st_size, 'mtime_ns': original.st_mtime_ns, 'offset': 0}
        saved.update(status='running', error='')
        store.atomic_json(state_path(pid), saved)
        stop = threading.Event()
        STOPS[pid] = stop
        TASKS[pid] = {'status': 'running', 'progress': saved.get('progress', 0)}

    def progress(media_id, offset):
        with LOCK:
            saved.update(media_id=media_id, offset=offset, progress=round(offset * 100 / original.st_size))
            store.atomic_json(state_path(pid), saved)
            TASKS[pid]['progress'] = saved['progress']

    def worker():
        try:
            transfer(path, key, saved, progress, stop.is_set)
            current = path.stat()
            if current.st_size != original.st_size or current.st_mtime_ns != original.st_mtime_ns:
                raise RuntimeError('Експортований файл змінився під час завантаження.')
            store.atomic_json(store.project_dir(pid) / 'stream-publication.json', {
                'source': str(path), 'size': current.st_size, 'mtime_ns': current.st_mtime_ns,
            })
            result = {'status': 'complete', 'progress': 100}
        except UploadPaused:
            result = {'status': 'paused', 'progress': saved.get('progress', 0)}
        except urllib.error.HTTPError as exc:
            result = {'status': 'failed', 'progress': saved.get('progress', 0), 'error': f'Stream Studio повернула HTTP {exc.code}.'}
        except Exception:
            result = {'status': 'failed', 'progress': saved.get('progress', 0), 'error': 'Не вдалося завантажити відео. Перевір доступність Stream Studio та її HTTPS-сертифікат.'}
        with LOCK:
            saved.update(result)
            store.atomic_json(state_path(pid), saved)
            TASKS[pid] = result
            STOPS.pop(pid, None)

    threading.Thread(target=worker, daemon=True).start()
    return {'status': 'running', 'progress': saved.get('progress', 0)}

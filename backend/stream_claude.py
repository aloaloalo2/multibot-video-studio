"""Claude Code requests for stream projects without a frame-production plan."""
import threading
import time
import uuid

import agent_runtime
import director
import store

LOCK = threading.RLock()
ACTIVE = set()


def path(pid):
    return store.project_dir(pid) / 'stream-claude.json'


def state(pid):
    with LOCK:
        job = store.read_json(path(pid), None)
        if isinstance(job, dict) and job.get('status') in {'queued', 'running'} and pid not in ACTIVE:
            job.update(status='failed', error='Роботу перервано після перезапуску студії.', finished_at=time.time())
            store.atomic_json(path(pid), job)
        return job


def start(pid, notes, export_active):
    if not isinstance(notes, str) or not notes.strip() or len(notes) > 4000:
        raise store.StudioError('Опишіть завдання, до 4000 знаків.', 400)
    project = store.load_project(pid)
    channel = store.get_channel_folder(project['channel_id'], include_disabled=True)
    settings = store.read_channel_settings(channel, {})
    if settings.get('stream_24_7') is not True:
        raise store.StudioError('Ця кнопка доступна для проєктів трансляцій.', 409)
    with LOCK:
        if pid in ACTIVE:
            raise store.StudioError('Claude вже працює над цим проєктом.', 409)
        if export_active(pid):
            raise store.StudioError('Дочекайтеся завершення експорту.', 409)
        guard = agent_runtime.acquire_project_guard(pid, 'stream-claude')
        if not guard:
            raise store.StudioError('Над проєктом уже працює агент або експорт.', 409)
        job = {'id': uuid.uuid4().hex, 'status': 'queued', 'notes': notes.strip(), 'created_at': time.time()}
        ACTIVE.add(pid)
        try:
            store.atomic_json(path(pid), job)
            thread = threading.Thread(target=run, args=(pid, job, settings, guard), daemon=True)
            thread.start()
        except Exception:
            ACTIVE.discard(pid)
            guard.close()
            raise
        return dict(job)


def run(pid, job, settings, guard):
    folder = store.project_dir(pid)
    try:
        with LOCK:
            job.update(status='running', started_at=time.time())
            store.atomic_json(path(pid), job)
        prompt = (f'Ти помічник таймлайна VideoKey Studio. Проєкт {pid}. '
                  f'Побажання користувача:\n{job["notes"]}\n\n'
                  f'Спочатку прочитай AGENTS.md та актуальний стан проєкту через python3 "{store.APP_ROOT / "tools/studio.py"}" summary {pid} --json. '
                  f'Для лупу та збільшення відео доступний API /api/projects/{pid}/stream-media; інструкція у docs/stream-media-api.md. '
                  'Для монтажу використовуй API студії або tools/studio.py ops з актуальною ревізією, зберігай наявні матеріали та монтаж. '
                  'Не редагуй project.json напряму. Не запускай експорт, публікацію або платну генерацію без окремого прохання. '
                  'Перевір результат доступним способом і коротко повідом, що зроблено та які є обмеження.')
        model = settings.get('director_model') or director.MODEL
        effort = settings.get('claude_effort') or director.EFFORT
        code, answer = director.claude(director.executable(), prompt, folder / f'stream-claude-{job["id"]}.jsonl',
                                       folder / f'stream-claude-{job["id"]}-activity.json', 7200, effort=effort, model=model)
        failed = code or answer.get('is_error')
        job.update(status='failed' if failed else 'done', result=str(answer.get('result') or '')[:10000], finished_at=time.time())
        if failed:
            job['error'] = str(answer.get('result') or 'Claude не завершив завдання.')[:2000]
    except Exception as error:
        job.update(status='failed', error=str(error)[:2000], finished_at=time.time())
    finally:
        with LOCK:
            try:
                store.atomic_json(path(pid), job)
            finally:
                ACTIVE.discard(pid)
                guard.close()

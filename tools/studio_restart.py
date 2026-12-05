#!/usr/bin/env python3
"""Restart VideoKey Studio so that it outlives the agent that restarted it.

    python3 "VideoKey Studio/tools/studio_restart.py"            # restart, or start if it is down
    python3 "VideoKey Studio/tools/studio_restart.py" --check    # only show what is running now, change nothing

A server started from an agent's own shell (`nohup python3 backend/app.py &`) stays in that agent's process tree and dies
with the session: on 30 October 2026 the studio went down at 16:38 when the Claude sessions closed. This script starts it
in its own session (parent launchd), the same way the studio starts its own director and live-view processes.

Before stopping a running studio it asks it what is in progress (exports, speech recognition, director, frame creation,
thumbnails, the studio agent) and refuses while anything is, because a restart breaks all of them. --force skips that.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request
import urllib.error
from pathlib import Path
import sys as _sys
from pathlib import Path as _Path
_sys.path.append(str(_Path(__file__).resolve().parents[1] / "backend"))  # backend/platform_os.py
import platform_os  # processes on macOS and Windows
import workspace_paths  # the log folder on macOS and Windows

APP = Path(__file__).resolve().parents[1]
LOG = workspace_paths.log_folder() / "server.log"
HOST, PORT = "127.0.0.1", 8770
STUDIO = f"http://{HOST}:{PORT}"
BUSY = {"queued", "running", "in_progress", "cancelling"}


def get(path: str, timeout: float = 5):
    try:
        with urllib.request.urlopen(STUDIO + path, timeout=timeout) as response:
            return json.loads(response.read())
    except (OSError, ValueError):
        return None


def alive() -> bool:
    return (get("/api/health", 1) or {}).get("service") == "multibot-video-studio"


def busy_work() -> list[str]:
    """Everything the running studio would lose on a restart, one line each: one request to a studio that has
    /api/studio/status, a walk over every project for an older one."""
    status = get("/api/studio/status", 30)
    if isinstance(status, dict) and isinstance(status.get("busy"), list):
        return status["busy"]
    found = [f"експорт {job['project_id']}: {job.get('progress', 0)}%, {job.get('stage', '')}"
             for job in (get("/api/exports/active") or {}).get("jobs", []) if job.get("status") in BUSY]
    for channel in (get("/api/channels") or {}).get("channels", []):
        for item in (get(f"/api/projects?channel={channel['id']}") or {}).get("projects", []):
            pid, name = item["id"], item.get("name") or item["id"]
            request = ((get(f"/api/projects/{pid}") or {}).get("project") or {}).get("production_request")
            checks = {
                "розпізнавання озвучки": ((get(f"/api/projects/{pid}/analysis") or {}).get("job") or {}).get("status"),
                "режисура": ((get(f"/api/projects/{pid}/director") or {}).get("director") or {}).get("status"),
                "створення кадрів": request.get("status") if isinstance(request, dict) else None,
                "прев'ю": ((get(f"/api/projects/{pid}/thumbnail") or {}).get("job") or {}).get("status"),
                "агент студії": ((get(f"/api/projects/{pid}/agent") or {}).get("job") or {}).get("status"),
            }
            found += [f"{what}: {channel.get('name')} / {name}" for what, status in checks.items() if status in BUSY]
    return found


def listener() -> int | None:
    out = subprocess.run(["lsof", "-tiTCP:%d" % PORT, "-sTCP:LISTEN"], capture_output=True, text=True).stdout.split()
    return int(out[0]) if out else None


def listener_root(pid: int) -> Path | None:
    result = subprocess.run(['lsof', '-a', '-p', str(pid), '-d', 'cwd', '-Fn'], capture_output=True, text=True)
    return next((Path(line[1:]).resolve() for line in result.stdout.splitlines() if line.startswith('n')), None)


def prepare() -> bool:
    request=urllib.request.Request(STUDIO+'/api/studio/restart/prepare',data=b'{}',headers={'Content-Type':'application/json'},method='POST')
    try:
        with urllib.request.urlopen(request,timeout=15) as response:data=json.load(response)
    except urllib.error.HTTPError as error:
        if error.code==404:return False  # compatibility with a server predating the restart gate
        try:reason=json.loads(error.read()).get('error') or 'Студія зайнята.'
        except (ValueError,OSError):reason='Студія зайнята.'
        sys.exit(reason+' Перезапуск не виконано.')
    except (OSError,ValueError):sys.exit('Не вдалося підготувати студію до перезапуску. Перезапуск не виконано.')
    if data.get('prepared') is not True:sys.exit('Студія не підтвердила готовність. Перезапуск не виконано.')
    return True


def stop(pid: int) -> bool:
    platform_os.kill(pid, platform_os.SIGTERM)
    for _ in range(40):
        try:
            platform_os.kill(pid, 0)
        except ProcessLookupError:
            if listener() is None:
                return True
        time.sleep(0.25)
    return False


def server_python(app: Path = APP) -> str:
    """The Python the server runs on: the studio's own `.venv` (Python 3.13 with the packages of requirements.txt, made
    by `tools/doctor.py --install`; 4 December 2026) when it is there and works, else the Python running this script."""
    venv = app / ".venv" / "bin" / "python3"
    if venv.is_file():
        try:
            if subprocess.run([str(venv), "-c", "import PIL, numpy"], capture_output=True, timeout=30).returncode == 0:
                return str(venv)
        except (OSError, subprocess.SubprocessError):
            pass
    return sys.executable


LOG_LIMIT = 20 * 1024 * 1024   # a bigger log is moved to server.log.1 at the next start (it grew to 89 MB unrotated)


def start() -> int:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    try:
        if LOG.stat().st_size > LOG_LIMIT:
            LOG.replace(LOG.with_name(LOG.name + ".1"))
    except OSError:
        pass
    with open(LOG, "ab") as log:
        # the data moves to the system's folder for a program's data before the server opens it (tools/move_data.py);
        # once moved, this answers at once
        subprocess.run([server_python(), "tools/move_data.py"], cwd=APP, stdin=subprocess.DEVNULL, stdout=log,
                       stderr=subprocess.STDOUT, timeout=1800)
        process = subprocess.Popen([server_python(), "-u", "backend/app.py", "--host", HOST, "--port", str(PORT)], cwd=APP,
                                   stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    for _ in range(80):
        if alive():
            return process.pid
        if process.poll() is not None:
            break
        time.sleep(0.25)
    sys.exit(f"Студія не запустилася. Діагностика: {LOG}")


def main():
    global APP
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="лише показати, що зараз виконується, нічого не змінювати")
    parser.add_argument("--force", action="store_true", help="перезапустити, навіть якщо щось виконується")
    parser.add_argument("--stop-only", action="store_true", help="лише безпечно зупинити перед відновленням оновлень")
    parser.add_argument("--root", type=Path, help="папка студії для одноразового відновлення оновлень")
    args = parser.parse_args()
    if args.root:
        candidate=args.root.resolve()
        if not (candidate/'backend/app.py').is_file() or not (candidate/'.git').exists():
            sys.exit('Це не папка VideoKey Studio з Git.')
        APP=candidate

    running = alive()
    work = busy_work() if running else []
    print("Студія працює" if running else "Студія не відповідає")
    for line in work:
        print(" · " + line)
    if args.check:
        sys.exit(1 if work else 0)
    if work and not args.force:
        sys.exit("Перезапуск обірве це. Дочекайтеся завершення або запустіть з --force, якщо користувач погодив.")

    old = listener()
    if old and not running:
        sys.exit('Порт студії зайнятий, але перевірити роботу сервера не вдалося. Перезапуск не виконано.')
    if old and args.stop_only:
        if listener_root(old)!=APP.resolve():sys.exit('Запущено іншу копію студії. Її залишено без змін.')
    if old and running and not args.force:
        if not prepare():
            again=busy_work()
            if again:sys.exit('Перезапуск не виконано: '+', '.join(again))
    if old and not stop(old):
        sys.exit(f"Стара студія (pid {old}) не зупинилася за 10 с, нову не запускаю")
    if args.stop_only:
        print('Студію безпечно зупинено.' if old else 'Студія вже зупинена.')
        return
    pid = start()
    print(f"Студію запущено окремо від сесії агента: pid {pid}, {STUDIO}/")


if __name__ == "__main__":
    main()

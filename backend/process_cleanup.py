"""Bounded cleanup for workers launched in their own process session."""
import os
import signal
import subprocess
import platform_os


def stop_group(process, children=()):
    if process is None:
        return
    # CLI tools can create separate process sessions. Capture their descendants
    # before terminating the parent, while their ownership is still known.
    for pid in children:
        try:
            platform_os.kill(pid, platform_os.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    if process.poll() is None:
        try:
            platform_os.killpg(process.pid, platform_os.SIGKILL)
        except (ProcessLookupError, PermissionError):
            try:
                process.kill()
            except ProcessLookupError:
                pass
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            # A killed process blocked by the OS must not block the Studio worker too.
            return
    for stream in (process.stdin, process.stdout, process.stderr):
        if stream is not None and not stream.closed:
            try:
                stream.close()
            except OSError:
                pass


AGENT_MARK = "MULTIBOT_RENDER_ON_EXPORT=1"   # director.NO_RENDER: every agent session of the Studio carries it


def orphans(mark: str = AGENT_MARK) -> list[int]:
    """Agent sessions (and commands they ran) whose Studio server is gone: their parent is launchd and their
    environment carries the agents' mark. A server stopped by force leaves them working, on the subscription's limits,
    beside the sessions the next server starts for the same frames (2 December 2026: nine of them, an hour long)."""
    try:
        # BSD form: `e` adds the environment only without a dash before the flags
        table = subprocess.run(["ps", "axeww", "-o", "pid=,ppid=,command="], capture_output=True, text=True, timeout=15).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    found = []
    for line in table.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[0].isdigit() and parts[1] == "1" and mark in parts[2] and int(parts[0]) != os.getpid():
            found.append(int(parts[0]))
    return found


def reap_orphans(grace: float = 3.0) -> int:
    """Stop them with everything under them; returns how many sessions were stopped. Called once before a new server
    starts any agent, so nothing of its own can be among them."""
    import time
    pids = orphans()
    if not pids:
        return 0
    try:
        table = subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        table = ""
    children: dict[int, list[int]] = {}
    for line in table.splitlines():
        parts = line.split()
        if len(parts) == 2 and all(part.isdigit() for part in parts):
            children.setdefault(int(parts[1]), []).append(int(parts[0]))
    everything, todo = list(pids), list(pids)
    while todo:
        for child in children.get(todo.pop(), []):
            if child not in everything:
                everything.append(child)
                todo.append(child)
    for sig in (platform_os.SIGTERM, platform_os.SIGKILL):
        for pid in everything:
            try:
                platform_os.kill(pid, sig)
            except (ProcessLookupError, PermissionError):
                pass
        until = time.monotonic() + grace
        while time.monotonic() < until:
            alive = []
            for pid in everything:
                try:
                    platform_os.kill(pid, 0)
                    alive.append(pid)
                except (ProcessLookupError, PermissionError):
                    pass
            if not alive:
                return len(pids)
            time.sleep(0.2)
    return len(pids)

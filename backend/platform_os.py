"""What the studio asks of the operating system, in one place, for macOS and Windows.

The studio grew on a Mac: file locks through fcntl, process groups killed with os.killpg, renders lowered with
``nice``, folders chosen through osascript and opened with ``open``. Windows has none of these, so every such call goes
through here (5 December 2026, stage 2 of the Windows plan). The functions keep the signatures of the calls they
replace, so a call site changes only its module name. No third-party package: Windows parts use the standard library
(msvcrt, ctypes, taskkill, PowerShell).
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

WINDOWS = os.name == "nt"
MAC = sys.platform == "darwin"

# --- file locks ---------------------------------------------------------------------------------------------------

if WINDOWS:
    import msvcrt

    LOCK_SH, LOCK_EX, LOCK_NB, LOCK_UN = 1, 2, 4, 8

    def _fd(handle) -> int:
        return handle if isinstance(handle, int) else handle.fileno()

    def flock(handle, operation: int) -> None:
        """fcntl.flock on Windows: one byte at the start of the file stands for the whole file. A shared lock is taken
        as exclusive (msvcrt has no shared locks); nothing in the studio relies on two readers holding one at once."""
        fd = _fd(handle)
        position = os.lseek(fd, 0, os.SEEK_CUR)
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            if operation & LOCK_UN:
                try:
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
                return
            if operation & LOCK_NB:
                try:
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                except OSError as error:
                    raise BlockingIOError(*error.args) from error
                return
            while True:
                try:
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    return
                except OSError:
                    time.sleep(0.05)
        finally:
            os.lseek(fd, position, os.SEEK_SET)
else:
    import fcntl

    LOCK_SH, LOCK_EX, LOCK_NB, LOCK_UN = fcntl.LOCK_SH, fcntl.LOCK_EX, fcntl.LOCK_NB, fcntl.LOCK_UN

    def flock(handle, operation: int) -> None:
        fcntl.flock(handle, operation)

# --- processes ----------------------------------------------------------------------------------------------------

SIGTERM = signal.SIGTERM
# Windows has no SIGKILL, SIGSTOP or SIGCONT; stand-ins keep the call sites the same and killpg reads them.
SIGKILL = getattr(signal, "SIGKILL", 9)
SIGSTOP = getattr(signal, "SIGSTOP", 19)
SIGCONT = getattr(signal, "SIGCONT", 18)

# Popen keyword that starts a child in a group of its own, so the whole group can be stopped with killpg.
NEW_GROUP = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if WINDOWS else {"start_new_session": True})


def killpg(pid: int, sig: int) -> None:
    """os.killpg. On Windows the process and everything it started are ended through taskkill /T; SIGTERM asks
    first, SIGKILL forces. Pausing a group (SIGSTOP/SIGCONT) is not possible there and raises OSError, which the
    callers already treat as «could not»."""
    if not WINDOWS:
        os.killpg(pid, sig)
        return
    if sig in (SIGSTOP, SIGCONT):
        raise OSError("Пауза групи процесів на Windows недоступна")
    command = ["taskkill", "/PID", str(int(pid)), "/T"] + (["/F"] if sig == SIGKILL else [])
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode not in (0, 128):
        # 128: the process is gone already, as killpg on a finished group raises ProcessLookupError.
        raise ProcessLookupError(result.stderr.strip() or f"taskkill {pid}: {result.returncode}")


def probe(pid: int) -> None:
    """os.kill(pid, 0): raise ProcessLookupError when no such process runs. On Windows os.kill(pid, 0) would END the
    process (it calls TerminateProcess for any signal), so there the process is looked up through the Windows API."""
    pid = int(pid)
    if not WINDOWS:
        os.kill(pid, 0)
        return
    import ctypes
    kernel = ctypes.windll.kernel32
    handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        if ctypes.get_last_error() == 5:  # access denied: it runs under someone else
            raise PermissionError(f"process {pid}")
        raise ProcessLookupError(f"process {pid}")
    try:
        code = ctypes.c_ulong()
        if kernel.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value != 259:  # STILL_ACTIVE
            raise ProcessLookupError(f"process {pid}")
    finally:
        kernel.CloseHandle(handle)


def alive(pid) -> bool:
    try:
        probe(int(pid))
        return True
    except PermissionError:
        return True
    except (ProcessLookupError, OSError, ValueError, TypeError):
        return False


def kill(pid: int, sig: int) -> None:
    """os.kill for one process; on Windows SIGTERM and SIGKILL both end it (taskkill, /F for SIGKILL)."""
    if not WINDOWS:
        os.kill(int(pid), sig)
        return
    if sig == 0:
        probe(pid)
        return
    command = ["taskkill", "/PID", str(int(pid))] + (["/F"] if sig == SIGKILL else [])
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode not in (0, 128):
        raise ProcessLookupError(result.stderr.strip() or f"taskkill {pid}: {result.returncode}")


def nice_prefix(level: int = 10) -> list:
    """The prefix that lowers a command's priority: «nice -n LEVEL» on a Mac, nothing on Windows (the command
    keeps normal priority there; Windows lowers priority through creationflags, see LOW_PRIORITY)."""
    return [] if WINDOWS else ["nice", "-n", str(level)]


def lowered(command: list, level: int = 10) -> list:
    """A command run at a lower priority; one that is lowered already is left as it is."""
    command = list(command)
    if command and command[0] == "nice":
        return command
    return [*nice_prefix(level), *command]


# Popen keyword that lowers a child's priority on Windows; empty on a Mac, where nice_prefix does it.
LOW_PRIORITY = ({"creationflags": getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0x4000)} if WINDOWS else {})

# --- programs -----------------------------------------------------------------------------------------------------

SEARCH = (["/opt/homebrew/bin", "/usr/local/bin"] if not WINDOWS else
          [str(Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "nodejs"),
           str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "ffmpeg" / "bin")])


def which(name: str) -> str | None:
    """shutil.which, then the usual install folders the server's own PATH may miss (Homebrew on a Mac when the server
    started outside a shell; Node.js and FFmpeg on Windows)."""
    found = shutil.which(name)
    if found:
        return found
    for folder in SEARCH:
        for candidate in (Path(folder) / name, Path(folder) / f"{name}.exe", Path(folder) / f"{name}.cmd"):
            if candidate.is_file():
                return str(candidate)
    return None

# --- the desktop --------------------------------------------------------------------------------------------------


def open_path(target) -> None:
    """Open a file, a folder or an address with its usual program."""
    if WINDOWS:
        os.startfile(str(target))  # noqa: S606 (the author's own file or a fixed address)
    else:
        subprocess.run(["open" if MAC else "xdg-open", str(target)], capture_output=True, timeout=30)


def reveal(path) -> None:
    """Show a file selected in its folder (Finder, Explorer)."""
    path = str(path)
    if WINDOWS:
        subprocess.run(["explorer", f"/select,{path}"], capture_output=True, timeout=30)
    elif MAC:
        subprocess.run(["open", "-R", path], capture_output=True, timeout=30)
    else:
        subprocess.run(["xdg-open", str(Path(path).parent)], capture_output=True, timeout=30)


def open_in_chrome(address: str) -> None:
    """Open an address in Google Chrome (chrome:// pages open only there, not in the default browser)."""
    if WINDOWS:
        subprocess.run(["cmd", "/c", "start", "", "chrome", address], capture_output=True, timeout=30)
    else:
        subprocess.run(["open", "-a", "Google Chrome", address] if MAC else ["google-chrome", address],
                       capture_output=True, timeout=30)


def _powershell(script: str, timeout: int) -> str:
    result = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", script], capture_output=True, text=True,
                            timeout=timeout)
    return result.stdout.strip()


def choose(kind: str, prompt: str, timeout: int = 120) -> str:
    """The system's own window to pick a folder (kind «folder») or a file; an empty string when cancelled."""
    if WINDOWS:
        quoted = prompt.replace("'", "''")
        if kind == "folder":
            script = ("Add-Type -AssemblyName System.Windows.Forms; $d = New-Object System.Windows.Forms."
                      f"FolderBrowserDialog; $d.Description = '{quoted}'; if ($d.ShowDialog() -eq 'OK') {{ $d.SelectedPath }}")
        else:
            script = ("Add-Type -AssemblyName System.Windows.Forms; $d = New-Object System.Windows.Forms."
                      f"OpenFileDialog; $d.Title = '{quoted}'; if ($d.ShowDialog() -eq 'OK') {{ $d.FileName }}")
        return _powershell(script, timeout)
    what = "folder" if kind == "folder" else "file"
    quoted = prompt.replace("\\", "\\\\").replace('"', '\\"')
    result = subprocess.run(["osascript", "-e", f'POSIX path of (choose {what} with prompt "{quoted}")'],
                            capture_output=True, text=True, timeout=timeout)
    return result.stdout.strip() if result.returncode == 0 else ""

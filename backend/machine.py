"""How much this computer can do at once: the studio runs on Macs of every size (user, 3 December 2026: «різний
комп'ютер в кожного… щоб воно адаптувалося»), so the number of renders side by side follows its cores and memory
instead of one number picked on one Mac."""
from __future__ import annotations

import os
import subprocess

GB = 1024 ** 3


def cores() -> int:
    return os.cpu_count() or 2


def memory() -> float:
    """The computer's memory in GB (8 when it cannot be read)."""
    try:
        return int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=2).stdout) / GB
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / GB
    except (OSError, ValueError, AttributeError):
        return 8.0


def at_once(per_core: float, gb_each: float, ram_share: float, low: int, high: int,
            count: int | None = None, ram: float | None = None) -> int:
    """How many of one kind of work run side by side: as many as the cores allow (per_core of them a core) and as fit
    in ram_share of the memory at gb_each, never fewer than low nor more than high."""
    count = cores() if count is None else count
    ram = memory() if ram is None else ram
    by_cores = int(count * per_core)
    by_memory = int(ram * ram_share / gb_each)
    return max(low, min(high, by_cores, by_memory))


# a Chromium with its ffmpeg, some 0.3–0.5 GB and about two cores at work: 5 on 10 cores and 32 GB, 4 on 8 cores and
# 16 GB, 2 on 4 cores and 8 GB (it was 3 everywhere until 3 December 2026)
def motion_renders(**machine) -> int:
    return at_once(.5, .5, .25, 2, 8, **machine)


# a CapCut drawing (numpy and scipy in its own Python), about 1 GB: 4 on 10 cores and 32 GB, 2 on 8 cores and 16 GB,
# 1 on 4 cores and 8 GB (it was 2 everywhere until 3 December 2026)
def capcut_drawings(**machine) -> int:
    return at_once(.4, 1.0, .15, 1, 6, **machine)


# The renders of an export run under the studio's server and the author's own programs: at the same priority 20
# Chromiums and Razgon's workers left the server a tenth of a core, a project took 4–7 s to open and the list of
# projects 22 s while an export prepared (3 December 2026, «відкрився… за 4 сек аж»). A lower priority takes nothing
# from a render while the processor is free: it only goes second when the server or the author asks.
YIELD = 10


def yielding(command: list) -> list:
    """The command run at the renders' lower priority (an already lowered one is left as it is)."""
    command = list(command)
    if command and command[0] == "nice":
        return command
    return ["nice", "-n", str(YIELD), *command]

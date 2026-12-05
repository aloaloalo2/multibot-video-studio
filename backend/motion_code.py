"""Motion design written as code (user, 25 November 2026: «моушен дизайн професійний, який йому дозволяє робити все, що
він захоче… пишеться кодом»). A clip of kind "animation" with content_type "code" holds the JavaScript source of
`function draw(ctx, t, info)`: Canvas 2D on a transparent canvas the size of the film, `t` in seconds from the clip's start.
The preview runs it live (frontend/motion-code.js); the export renders the same runtime on the studio's own
/motion-code.html into a ProRes 4444 video with alpha (tools/motion_code_render.mjs), laid over the frame like any video.
"""
from __future__ import annotations

import hashlib
import re
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import machine
import store
import platform_os

MAX_CODE = 200_000
RENDERER = store.APP_ROOT / "tools" / "motion_code_render.mjs"
RUNTIME = [store.APP_ROOT / "frontend" / "motion-code.js", store.APP_ROOT / "frontend" / "motion-code.html", RENDERER]
STUDIO_URL = os.environ.get("VIDEOKEY_STUDIO_URL", "http://127.0.0.1:8770")


def validate(code) -> str:
    if not isinstance(code, str) or not code.strip():
        raise store.StudioError("Передайте код моушн-дизайну")
    if len(code) > MAX_CODE:
        raise store.StudioError("Код моушн-дизайну задовгий (понад 200 000 символів)")
    if "draw" not in code:
        raise store.StudioError("Код має оголосити function draw(ctx, t, info)")
    return code


def _modules() -> Path:
    import sys
    if str(store.APP_ROOT / "tools") not in sys.path:
        sys.path.append(str(store.APP_ROOT / "tools"))   # after backend, see app.razgon_kit_at_start
    try:
        import razgon_sync
        home = razgon_sync.home()
    except Exception:
        home = None
    return Path(home or store.APP_ROOT / "razgon-2d-studio") / "node_modules"


PAD = 1.6   # seconds drawn before and after a clip: room for any transition at its edges (joins.MAX_SQUEEZE · natural length)


FOLLOW_USE = re.compile(r"info\.(pin|onPhoto|photo)\b")
_PLACE_KEYS = ("start", "duration", "x", "y", "width", "height", "scale", "easing", "keyframes")


def follow_of(project: dict, clip: dict) -> dict | None:
    """The frame's picture the code pins its elements to (user, 26 November 2026: «навчи привязувати елементи легко шоб
    рух повторювався»): the largest picture of the code clip's frame group, its blurred backing and accents left out,
    with its place, zoom and keyframes; the same choice as codeFollow in frontend/universal.js."""
    group = next((g for g in project.get("scene_groups", []) if clip.get("id") in g.get("clip_ids", [])), None)
    if not group:
        return None
    clips = {c["id"]: c for t in project.get("tracks", []) for c in t.get("clips", [])}
    best = None
    for cid in group.get("clip_ids", []):
        c = clips.get(cid)
        title = str((c or {}).get("title", "")).lower()
        if not c or cid == clip.get("id") or c.get("kind") not in ("image", "video") or c.get("content_type") or c.get("frame_background") \
                or "чорний фон" in title or " фон" in title or "акцент" in title:
            continue
        area = float(c.get("width", 1)) * float(c.get("height", 1))
        if best is None or area > best[0] + 1e-9:
            best = (area, c)
    return {k: best[1].get(k) for k in _PLACE_KEYS} if best else None


def spec(project: dict, clip: dict) -> dict:
    follow = {}
    if FOLLOW_USE.search(clip.get("code") or ""):   # only a code that pins to the picture carries it (and re-renders with it)
        follow = {"follow": follow_of(project, clip), "self": {k: clip.get(k) for k in _PLACE_KEYS}}
    return {**follow, "code": clip.get("code") or "", "width": int(project.get("width") or 1920), "height": int(project.get("height") or 1080),
            "fps": int(project.get("fps") or 25), "duration": float(clip["duration"]), "words": clip.get("code_words") or [],
            "pad_head": PAD, "pad_tail": PAD,
            "assets": {name: f"/api/projects/{project['id']}/assets/{aid}/file" for name, aid in (clip.get("code_assets") or {}).items()}}


# the text check's parts (check:…) the renderer's launch options (launch:…, the graphics card) and its frame count (progress:…), 3 December 2026
CHECK_PART = re.compile(rb"[ \t]*/\* (check|launch|progress):start.*?/\* \1:end \*/(?:[ \t]*\n)?", re.S)


def fingerprint(data: dict) -> str:
    # the text check's parts of the runtime (marked check:start … check:end) never change the drawing: a change to them
    # left every render of every episode out of date (61 clips of Astrofizika, 26 November 2026)
    runtime = [hashlib.sha256(CHECK_PART.sub(b"", path.read_bytes())).hexdigest() for path in RUNTIME if path.is_file()]
    return hashlib.sha256(json.dumps([data, runtime], sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def stop_orphans() -> int:
    """At start: stop this studio's renders that outlived the server before it (a forced restart left two of them drawing
    the same clip again for 40 minutes, each on a core of its own, 3 December 2026). A render's server is its parent;
    one whose parent is gone belongs to nobody. Returns how many were stopped."""
    import signal
    try:
        rows = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,command="], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return 0
    children: dict[int, list[int]] = {}
    orphans = []
    for line in rows.splitlines():
        parts = line.split(None, 2)
        if len(parts) < 3 or not parts[0].isdigit() or not parts[1].isdigit():
            continue
        pid, parent = int(parts[0]), int(parts[1])
        children.setdefault(parent, []).append(pid)
        if parent == 1 and str(RENDERER) in parts[2]:
            orphans.append(pid)
    for root in orphans:
        tree, todo = [], [root]
        while todo:
            item = todo.pop()
            tree.append(item)
            todo += children.get(item, [])
        for item in reversed(tree):
            try:
                platform_os.kill(item, platform_os.SIGTERM)
            except OSError:
                pass
    return len(orphans)


def _run(arguments: list, timeout: int, retried: bool = False, pid: str | None = None) -> dict:
    answer = _run_once(arguments, timeout, pid)
    if not answer.get("ok", True) and not retried:
        import playwright_browser
        if playwright_browser.missing(answer.get("error")):
            # the browser vanished from the cache: install it and draw once more, else say so plainly
            if playwright_browser.ensure():
                return _run(arguments, timeout, retried=True, pid=pid)
            return {"ok": False, "error": playwright_browser.NOTE}
    return answer


RUNNING: dict = {}   # project id -> the renderer processes drawing its code now
_RUNNING_LOCK = threading.Lock()


def stop(pid: str) -> int:
    """Stop every renderer drawing this project's code: the episode's pause stops them too (user, 2 December 2026: a
    render of the frame review kept running under «пауза» and held the studio's restart). Returns how many."""
    with _RUNNING_LOCK:
        processes = list(RUNNING.get(pid, ()))
    for process in processes:
        try:
            process.kill()
        except OSError:
            pass
    return len(processes)


_CALM = threading.local()


class background:
    """The renders this thread starts inside run at a low priority. Drawing ahead (the CapCut warm-up of an opened
    episode) ran its Chromium and ffmpeg at the same priority as the export and the open editor: the list of projects
    answered in 6–13 s while it worked (2 December 2026 audit)."""

    def __enter__(self):
        self.was = getattr(_CALM, "on", False)
        _CALM.on = True

    def __exit__(self, *failure):
        _CALM.on = self.was


STALL_CHECK = 15      # seconds between looks at a running render
STALL_SECONDS = 300   # a render that neither grew its video nor worked for this long has hung
STALL_CPU = 1.0       # seconds of processor its node, Chromium and ffmpeg must use in the window to count as working


def _tree_cpu(root: int) -> float | None:
    """Processor seconds used so far by a process and everything it started (ps; no psutil on these Macs)."""
    try:
        listing = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,time="], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    children, spent = {}, {}
    for line in listing.splitlines():
        parts = line.split()
        if len(parts) != 3:
            continue
        try:
            pid, ppid = int(parts[0]), int(parts[1])
        except ValueError:
            continue
        days, _, clock = parts[2].rpartition("-")
        seconds = 0.0
        try:
            for piece in clock.split(":"):
                seconds = seconds * 60 + float(piece)
            seconds += int(days or 0) * 86400
        except ValueError:
            continue
        children.setdefault(ppid, []).append(pid)
        spent[pid] = seconds
    total, todo = 0.0, [root]
    while todo:
        pid = todo.pop()
        total += spent.get(pid, 0.0)
        todo.extend(children.get(pid, []))
    return total if root in spent else None


def _run_once(arguments: list, timeout: int, pid: str | None = None) -> dict:
    # an export's renders under the server and the author's own programs (machine.yielding), a warm-up lower still
    calm = platform_os.nice_prefix(15) if getattr(_CALM, "on", False) else platform_os.nice_prefix(machine.YIELD)
    process = subprocess.Popen([*calm, "node", str(RENDERER), "--studio", STUDIO_URL, "--modules", str(_modules()), *arguments],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    with _RUNNING_LOCK:
        RUNNING.setdefault(pid, set()).add(process)
    out = arguments[arguments.index("--out") + 1] if "--out" in arguments else None
    part = Path(f"{out}.{process.pid}.part.mov") if out else None
    started = last_change = time.monotonic()
    size, cpu = -1, _tree_cpu(process.pid) or 0.0
    try:
        while True:
            try:
                stdout, stderr = process.communicate(timeout=min(STALL_CHECK, max(1, timeout - (time.monotonic() - started))))
                break
            except subprocess.TimeoutExpired:
                if time.monotonic() - started >= timeout:
                    raise
                # a render that stops both growing its video and working has hung: one sat 17 minutes at 0% CPU with
                # a 36-byte file and held one of the three slots every export shares until its timeout (3 December
                # 2026). The file alone is not enough: a heavy layer loading its page or ffmpeg holding its first
                # frames writes nothing for minutes while it works, and the first version of this check killed such a
                # render and the export with it (the German Oort cloud, K079, the same day: «баг зупинився експ»)
                now = part.stat().st_size if part is not None and part.exists() else -1
                report = getattr(_FRAMES, "report", None)
                if report and part is not None:
                    try:
                        drawn, whole = (int(n) for n in Path(f"{part}.frame").read_text().split("/"))
                        report(drawn / max(1, whole))
                    except (OSError, ValueError):
                        pass
                used = _tree_cpu(process.pid)
                working = used is not None and used - cpu >= STALL_CPU   # since the last sign of life
                if now != size or working:
                    size, last_change = now, time.monotonic()
                    cpu = used if used is not None else cpu
                elif part is not None and time.monotonic() - last_change >= STALL_SECONDS:
                    process.kill()
                    process.communicate()
                    return {"ok": False, "error": f"рендер завис: {STALL_SECONDS} с без роботи"}
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()
        raise
    finally:
        with _RUNNING_LOCK:
            RUNNING.get(pid, set()).discard(process)
    result = subprocess.CompletedProcess(process.args, process.returncode, stdout, stderr)
    for line in reversed(result.stdout.splitlines()):
        try:
            answer = json.loads(line)
        except ValueError:
            continue
        if isinstance(answer, dict):
            return answer
    return {"ok": False, "error": (result.stderr or result.stdout or f"код {result.returncode}").strip()[-600:]}


KEEP_SECONDS = 30 * 60   # a render no clip uses any more stays this long: an export started on the older code may still read it


def prune(project: dict) -> int:
    """Drop the renders and checks of motion code no clip of the project uses any more (a new version of the code makes a
    new file; 1.5 GB piled up on «Космос PRO», 25 November 2026). Returns the bytes freed."""
    folder = store.cache_dir(project) / "motion-code"
    if not folder.is_dir():
        return 0
    clips = [c for t in project.get("tracks", []) for c in t.get("clips", []) if c.get("content_type") == "code"]
    used, checks = set(), {"check-" + c["id"] for c in clips}
    for clip in clips:
        try:
            used.add(fingerprint(spec(project, clip))[:32])
        except Exception:
            return 0   # a clip that cannot be read: keep everything
    freed, now = 0, time.time()
    for item in folder.iterdir():
        stem = item.name.split(".")[0]
        try:
            if now - item.stat().st_mtime < KEEP_SECONDS:
                continue
            # a part left by a render that was killed shares its clip's name: it goes all the same (11 GB of them piled up)
            if (stem in used or item.name in checks) and ".part." not in item.name:
                continue
            if item.is_dir():
                freed += sum(f.stat().st_size for f in item.rglob("*") if f.is_file())
                shutil.rmtree(item, ignore_errors=True)
            else:
                freed += item.stat().st_size
                item.unlink(missing_ok=True)
        except OSError:   # gone meanwhile, or unreadable: the next prune looks again
            continue
    return freed


RENDER_AT_ONCE = machine.motion_renders()   # one Chromium each, some 0.3–0.5 GB; as many as this computer holds
# for the whole process: every thread that built a manifest (the CapCut warm-up, stills, an export) started its own three
# and the server ran fifteen Chromiums at once, the same clips twice (26 November 2026)
class _OrderedSlots:
    """RENDER_AT_ONCE slots handed out by rank, lowest first, then by arrival: seven exports prepared at once shared three
    slots evenly, so none of them finished and the first in the export queue waited on the clips of the six behind it
    (3 December 2026: 223 clips, «готуємо експорт… щось дуже довго»). An export ranks by when it was accepted; a render
    asked for by the open editor (a still, a check) ranks first, a warm-up in the background last."""

    def __init__(self, size: int):
        self.free, self.waiting, self.count, self.condition = size, [], 0, threading.Condition()
        self.held: dict = {}            # rank → slots it holds now
        self.mine = threading.local()   # the ranks this thread holds, last first
        self.on_change = None           # called (outside the lock) when who draws or waits changes

    def ranks(self) -> tuple[set, set]:
        """The ranks drawing now and those waiting for a slot."""
        with self.condition:
            return set(self.held), {rank for rank, _ in self.waiting}

    def _changed(self):
        if self.on_change:
            try:
                self.on_change()
            except Exception as error:   # noqa: BLE001 - a label must never stop a render
                print(f"[motion-code] queue label: {error}", flush=True)

    def __enter__(self):
        rank = getattr(_RANK, "value", None)
        if rank is None:
            rank = BACKGROUND_RANK if getattr(_CALM, "on", False) else 0.0
        with self.condition:
            self.count += 1
            me = (rank, self.count)
            self.waiting.append(me)
        self._changed()
        with self.condition:
            while not (self.free > 0 and min(self.waiting) == me):
                self.condition.wait()
            self.waiting.remove(me)
            self.free -= 1
            self.held[rank] = self.held.get(rank, 0) + 1
            self.mine.__dict__.setdefault("ranks", []).append(rank)
            self.condition.notify_all()
        self._changed()

    def __exit__(self, *failure):
        with self.condition:
            self.free += 1
            rank = self.mine.ranks.pop()
            self.held[rank] -= 1
            if not self.held[rank]:
                del self.held[rank]
            self.condition.notify_all()
        self._changed()


BACKGROUND_RANK = float("inf")
_RANK = threading.local()
_FRAMES = threading.local()   # .report(part drawn) of the clip this thread renders


class ranked:
    """Renders started by this thread (and by render_all's helpers for it) wait in the slots by this rank."""

    def __init__(self, rank: float):
        self.rank = rank

    def __enter__(self):
        self.was = getattr(_RANK, "value", None)
        _RANK.value = self.rank

    def __exit__(self, *failure):
        _RANK.value = self.was


_SLOTS = _OrderedSlots(RENDER_AT_ONCE)
_TARGETS: dict = {}
_TARGETS_LOCK = threading.Lock()


def pending(project: dict) -> list[dict]:
    """The motion-code clips of the project with no rendered video yet."""
    clips = [c for t in project.get("tracks", []) for c in t.get("clips", []) if c.get("content_type") == "code"]
    folder = store.cache_dir(project) / "motion-code"
    todo = []
    for clip in clips:
        try:
            if not (folder / (fingerprint(spec(project, clip))[:32] + ".mov")).is_file():
                todo.append(clip)
        except (store.StudioError, ValueError, KeyError):
            continue
    return todo


def render_all(project: dict, progress=None) -> None:
    """Every motion-code clip of the project not rendered yet, RENDER_AT_ONCE at a time: the export rendered them one
    after another, 48 changed clips some 20 minutes (26 November 2026, «швидкий… експорт»). A clip that fails here is
    left to the export's own call, which reports it."""
    from concurrent.futures import ThreadPoolExecutor
    todo = pending(project)
    if len(todo) < 2:
        return

    share: dict = {}   # clip id → the part of it drawn, 0…1
    lock = threading.Lock()
    rank, calm = getattr(_RANK, "value", None), getattr(_CALM, "on", False)

    def tell(key, part):
        # the export's preparation shows on the card as it goes (user, 29 November 2026), frame by frame inside a clip:
        # two long clips left showed 0% for minutes, «не нрав як стопориться» (3 December 2026)
        if progress:
            with lock:
                share[key] = max(share.get(key, 0.0), min(1.0, part))
                progress(sum(share.values()), len(todo))

    def one(clip):
        _RANK.value, _CALM.on = rank, calm   # the helper threads wait in the slots as the thread that asked
        key = clip.get("id") or id(clip)
        _FRAMES.report = lambda part: tell(key, part)
        try:
            render(project, clip)
        except (store.StudioError, OSError, subprocess.SubprocessError):
            pass
        finally:
            _FRAMES.report = None
        tell(key, 1.0)
    with ThreadPoolExecutor(RENDER_AT_ONCE) as pool:
        list(pool.map(one, todo))


def render(project: dict, clip: dict) -> Path:
    """The clip as a transparent video, made once for the same code, size, rate and length (the cache of the episode)."""
    data = spec(project, clip)
    validate(data["code"])
    folder = store.cache_dir(project) / "motion-code"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (fingerprint(data)[:32] + ".mov")
    if target.is_file() and target.stat().st_size:
        return target
    with _TARGETS_LOCK:
        lock = _TARGETS.setdefault(str(target), threading.Lock())
    with lock:   # a second caller of the same clip waits for the first and takes its file
        if target.is_file() and target.stat().st_size:
            return target
        with _SLOTS:
            return _render(data, clip, target, project.get("id"))


def render_timeout(data: dict) -> int:
    """Seconds a clip's render may take before it counts as hung. A canvas blur over the whole frame draws about a frame
    a second in headless Chromium, slower beside other renders: 30 s per second of the clip, its pads not counted, cut
    Karl Brenner's 6.6 s text background four times and failed the export (2 December 2026)."""
    seconds = float(data["duration"]) + float(data.get("pad_head") or 0) + float(data.get("pad_tail") or 0)
    return max(300, int(seconds * 120))


def _render(data: dict, clip: dict, target: Path, pid: str | None = None) -> Path:
    spec_file = target.with_suffix(".json")
    store.atomic_json(spec_file, data)
    answer = _run(["--spec", str(spec_file), "--out", str(target)], timeout=render_timeout(data), pid=pid)
    if not answer.get("ok") or not target.is_file():
        raise store.StudioError(f"Моушн-код «{clip.get('title') or clip.get('id')}»: {answer.get('error') or 'не вдалося відрендерити'}")
    return target


def stills(project: dict, clip: dict, moments: list, folder: Path) -> dict:
    """PNG stills (with alpha) of the clip at the given seconds from its start, to check the code before it goes in.
    {ok, stills, error}."""
    data = spec(project, clip)
    validate(data["code"])
    folder.mkdir(parents=True, exist_ok=True)
    spec_file = folder / "spec.json"
    store.atomic_json(spec_file, data)
    answer = _run(["--spec", str(spec_file), "--stills", ",".join(f"{float(t):.3f}" for t in moments), "--out-dir", str(folder)], timeout=120,
                  pid=project.get("id"))
    if answer.get("ok") and fades_out(answer.get("stills") or []):
        answer["warning"] = FADES_OUT
    return answer


ONSET_STEPS = (0.0, .2, .4, .6, .8, 1.0, 1.2, 1.5, 1.8, 2.1, 2.5, 3.0)   # seconds from the clip's start it is looked at


def _thumb(file) -> list:
    """The still as 32×18 grey levels of its drawing over black: enough to see a thing move or change."""
    from PIL import Image
    with Image.open(file) as image:
        rgba = image.convert("RGBA")
        black = Image.new("RGBA", rgba.size, (0, 0, 0, 255))
        return list(Image.alpha_composite(black, rgba).convert("L").resize((32, 18), Image.BILINEAR).getdata())


def looks(project: dict, clip: dict) -> dict | None:
    """The clip's drawing at each of ONSET_STEPS: how much of the frame it covers and a tiny grey picture of it, from
    one Chromium pass of a few stills, remembered by the clip's fingerprint. None when it cannot be drawn now."""
    data = spec(project, clip)
    key = _look_key(data)
    folder = store.cache_dir(project) / "motion-code"
    memo_file = folder / "looks.json"
    memo = store.read_json(memo_file, {}) if memo_file.is_file() else {}
    if not isinstance(memo.get(key), dict):
        moments = [t for t in ONSET_STEPS if t < float(data["duration"])] or [0.0]
        with tempfile.TemporaryDirectory() as work, _SLOTS:
            # another request may have looked at this clip while this one waited for a browser: fourteen summaries of
            # one film each drew the same clips, and the agents stood for ten minutes (2 December 2026)
            memo = store.read_json(memo_file, {}) if memo_file.is_file() else {}
            if isinstance(memo.get(key), dict):
                return memo[key]
            answer = stills(project, clip, moments, Path(work))
            files = answer.get("stills") or []
            if not answer.get("ok") or len(files) != len(moments):
                return None
            look = {"steps": moments, "shares": [round(coverage(f), 6) for f in files], "thumbs": [_thumb(f) for f in files]}
        with _LOOKS_LOCK:   # several clips are looked at at once (warm_looks): one file, one writer at a time
            memo = store.read_json(memo_file, {}) if memo_file.is_file() else {}
            memo[key] = look
            folder.mkdir(parents=True, exist_ok=True)
            store.atomic_json(memo_file, memo)
    return memo[key]


_LOOKS_LOCK = threading.Lock()


def _look_key(data: dict) -> str:
    """The look belongs to the clip's own code, size and length, not to the version of the studio's runtime: every change
    to the runtime made the summary look at every clip of the film again, one browser after another, and the agent's
    «summary» stood for minutes (up to 517 s, 2 December 2026)."""
    return "look-" + hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:32]


def warm_looks(project: dict) -> None:
    """The looks the summary is about to ask for, RENDER_AT_ONCE clips at a time instead of one after another."""
    from concurrent.futures import ThreadPoolExecutor
    folder = store.cache_dir(project) / "motion-code"
    memo_file = folder / "looks.json"
    try:
        memo = store.read_json(memo_file, {}) if memo_file.is_file() else {}
    except (OSError, ValueError, store.StudioError):
        memo = {}
    todo = []
    for clip in (c for t in project.get("tracks", []) for c in t.get("clips", []) if c.get("content_type") == "code"):
        try:
            if not isinstance(memo.get(_look_key(spec(project, clip))), dict):
                todo.append(clip)
        except (store.StudioError, ValueError, KeyError):
            continue
    if len(todo) < 2:
        return

    def one(clip):
        try:
            looks(project, clip)
        except (store.StudioError, OSError, ValueError, subprocess.SubprocessError):
            pass
    with ThreadPoolExecutor(RENDER_AT_ONCE) as pool:
        list(pool.map(one, todo))


CHANGE = 12   # grey levels (of 255) some spot of the drawing changes by to count as moving or changing (a planet coming in
# changes a spot by 60, two galaxies drifting too slowly to see by 1 or 2)


def appears(project: dict, clip: dict, after: float = 0.0) -> float | None:
    """The first moment after `after` (seconds from the clip's start) when the clip's drawing visibly comes on, moves or
    changes from what it was at `after`. A drawing that came in before `after` and then stands is no appearance: a
    planet faded in under the transition into the frame read as standing there all along (user, 27 November 2026,
    Astéroïde 86: «воно появилося одразу після переходу… як будто воно там було»); two galaxies drifting together are
    (Andromeda 118). None when nothing happens."""
    look = looks(project, clip)
    if not look:
        return None
    steps, shares, thumbs = look["steps"], look["shares"], look["thumbs"]
    if after <= 0:
        return next((t for t, v in zip(steps, shares) if v > .0005), None)
    i = max((k for k, t in enumerate(steps) if t <= after), default=None)
    if i is None:
        return next((t for t, v in zip(steps, shares) if v > .0005), None)
    base = thumbs[i]
    for t, v, thumb in zip(steps[i + 1:], shares[i + 1:], thumbs[i + 1:]):
        if v > shares[i] * 1.2 + .0005 or max(abs(x - y) for x, y in zip(thumb, base)) > CHANGE:
            return t
    return None


def first_drawn(project: dict, clip: dict) -> float | None:
    """When the clip first puts anything on screen, seconds from its start; None when it draws nothing early."""
    return appears(project, clip, 0.0)


FADES_OUT = ("графіка зникає до кінця кадру: намальоване має лишатися до кінця шару, перехід забирає його разом із кадром "
             "(приберіть затухання чи відліт наприкінці)")


def coverage(file) -> float:
    """The share of the still's pixels the graphics covers (alpha above a quarter)."""
    from PIL import Image
    with Image.open(file) as image:
        alpha = image.convert("RGBA").getchannel("A")
        histogram = alpha.histogram()
    return sum(histogram[64:]) / max(1, sum(histogram))


def fades_out(stills: list) -> bool:
    """The last still (the clip's end) keeps less than half of the most the graphics covered before it (user, 25 November
    2026: «воно не має пропадати… хай буде до кінця кадра»)."""
    if len(stills) < 2:
        return False
    shares = [coverage(file) for file in stills]
    return max(shares[:-1]) > 0.002 and shares[-1] < 0.5 * max(shares[:-1])

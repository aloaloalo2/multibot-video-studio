"""«Автоекспорт» and «Автопублікація» of a channel (its settings, section «Автоматика»; user, 19 November 2026: «додай
Автоекспорт і автопублікація»).

Every minute the studio looks at the episodes of channels with these boxes on:
- auto_export: frames made by the frame agent (its request done and passed) and no export after them; once nothing
  works on the episode (director, frames, the film's music), the export starts with the channel's quality;
- auto_publish: an export finished and the episode is not on YouTube nor waiting for it: it goes into the publishing
  queue (backend/published.py), which a publishing Claude session takes.

Only what happens after a box is switched on counts: switching it on never exports or publishes a channel's older
episodes (the moment is kept per channel in auto-pipeline.json). Each episode is handled once per frame run and once per
export (auto-export.json, auto-publish.json beside the project)."""
from __future__ import annotations

import threading
import time

import store

EVERY = 60
STATE = "auto-pipeline.json"
# a finished frame run or export wakes the loop at once (user, 21 November 2026: «кадри, галочка висить там 10 секунд, і
# тоді починається експорт»; «висить кнопка опублікувати… а потім… запускається»): the next step starts within a second
WAKE = threading.Event()
# episodes the loop is about to export, {project id: channel id}: the card reads «Експорт починається» while the episode
# waits for its music or frames to settle, and the channel showed no spinner meanwhile (user, 28 November 2026: «Експорт
# починається, а спінера немає біля Григорія Антропова»); agent_view.studio_status counts them as exporting
PENDING: dict = {}
# the newest stream export of an episode, set by app.py: (project id, episode path) -> file path or None. «Автозавантаження
# у відеотеку» of a 24/7 stream channel sends that file to Stream Studio once (user, 3 December 2026)
STREAM_SOURCE = None


# episodes whose export just finished on a channel with «Автопублікація», {project id: (channel id, moment)}: until the
# loop puts them in the publishing queue (a second or a few) their channel spins as publishing. A grey «done» check
# flashed there between the export's amber spinner and the publication's blue one (user, 3 December 2026)
PUBLISH_PENDING: dict = {}
PUBLISH_PENDING_SECONDS = 120   # an entry the loop never settled stops spinning after this


def kick() -> None:
    WAKE.set()


def expect_publish(pid: str) -> None:
    """Called when an export of the episode finished: its channel spins on if the channel publishes by itself."""
    try:
        item = store.listed_project(store.project_dir(pid) / "project.json")
        cid = item.get("channel_id")
        settings = store.read_channel_settings(store.get_channel_folder(cid), {}) or {}
    except (OSError, ValueError, KeyError, TypeError, store.StudioError):
        return
    import published
    if cid and settings.get("auto_publish") is True and published.youtube_version(item):
        PUBLISH_PENDING[pid] = (cid, time.time())


def publishing_soon() -> set:
    """The channels with an export just finished that the loop is about to publish."""
    now = time.time()
    for pid, (_, at) in list(PUBLISH_PENDING.items()):
        if now - at > PUBLISH_PENDING_SECONDS:
            PUBLISH_PENDING.pop(pid, None)
    return {cid for cid, _ in PUBLISH_PENDING.values()}


def due(project: dict, settings: dict, exported: float, since: dict) -> str | None:
    """«export» or «publish» when the channel's automation is about to do that step for this episode, else None. The
    card shows that step as coming instead of a button the author might press meanwhile. `since` holds the moments the
    boxes went on ({"auto_export": t, "auto_publish": t}, None when off)."""
    import published
    pid = project["id"]
    folder = store.project_dir(pid)
    request = project.get("production_request") or {}
    finished = float(request.get("finished_at") or 0)
    export_since, publish_since = since.get("auto_export"), since.get("auto_publish")
    if (export_since is not None and request.get("status") == "done" and (request.get("quality") or {}).get("passed") is not False
            and finished > export_since and exported < finished
            and (store.read_json(folder / "auto-export.json", {}) or {}).get("request") != request.get("id")):
        return "export"
    mark = store.read_json(published.path(pid), {}) or {}
    if (publish_since is not None and exported > publish_since and not mark.get("at")
            and published.publishing({"id": pid, "published": mark}) is None
            and float((store.read_json(folder / "auto-publish.json", {}) or {}).get("export_at") or 0) < exported
            and published.youtube_version(project)):   # a stream exported for Stream Studio alone has no YouTube video
        return "publish"
    return None


def listed(item: dict, project: dict, settings: dict) -> str | None:
    """due() for the project list, reading the switch-on moments without writing them."""
    cid = item.get("channel_id")
    flags = [flag for flag in ("auto_export", "auto_publish") if settings.get(flag) is True]
    if not flags:
        return None
    row = (store.read_json(store.DATA_ROOT / STATE, {}) or {}).get(cid) or {}
    since = {flag: (row.get(flag) if flag in flags else None) for flag in ("auto_export", "auto_publish")}
    if since["auto_export"] is None and since["auto_publish"] is None:
        return None
    return due(project, settings, float(item.get("last_export_at") or 0), since)


def stream_due(pid: str, cid: str, settings: dict, source, upload: dict | None) -> bool:
    """«Автозавантаження у відеотеку» is about to send this stream export: the card shows the upload coming, never the
    button meanwhile (user, 4 December 2026: «кнопка появилась опублікувати… одразу воно має… запускатися»)."""
    import os
    if settings.get("auto_stream_upload") is not True or not source or (upload or {}).get("status"):
        return False
    since = ((store.read_json(store.DATA_ROOT / STATE, {}) or {}).get(cid) or {}).get("auto_stream_upload")
    try:
        return since is not None and os.path.getmtime(source) >= since
    except OSError:
        return False


def _since(cid: str, flag: str, on: bool) -> float | None:
    """When the channel's box was first seen on (None while it is off); switching it off forgets the moment."""
    path = store.DATA_ROOT / STATE
    data = store.read_json(path, {}) or {}
    row = data.setdefault(cid, {})
    if not on:
        if flag in row:
            row.pop(flag)
            store.atomic_json(path, data)
        return None
    if flag not in row:
        row[flag] = time.time()
        store.atomic_json(path, data)
    return row[flag]


def _busy(pid: str, active_export) -> bool:
    import director
    import production
    import razgon_sound
    sound = (razgon_sound.state(pid) or {}).get("status") in {"queued", "running"}
    return (bool(active_export(pid)) or pid in production.ACTIVE or pid in production.FINISHING or pid in director.ACTIVE
            or pid in razgon_sound.ACTIVE or sound)


def tick(start_export, active_export) -> list[str]:
    """One round over the episodes of the channels with a box on. Each project.json is read through the list's cache
    (store.listed_project, parsed once per version of the file) and the conditions are due()'s own; the whole project
    is loaded only for an episode about to export (it used to load every episode of those channels every minute:
    39 projects, 16 MB of JSON, about 1.2 s of parsing a round)."""
    import completion_notices
    import published
    done, channels = [], {}
    for channel in store.list_channels():
        cid = channel.get("id")
        try:
            settings = store.read_channel_settings(store.get_channel_folder(cid), {}) or {}
        except (store.StudioError, OSError):
            continue
        since = {flag: _since(cid, flag, settings.get(flag) is True) for flag in ("auto_export", "auto_publish", "auto_stream_upload")}
        if any(value is not None for value in since.values()):
            channels[cid] = (settings, since)
    if not channels or not store.PROJECTS_ROOT.is_dir():
        return done
    for path in store.PROJECTS_ROOT.glob("*/project.json"):
        try:
            item = store.listed_project(path)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, store.StudioError):
            continue
        if item.get("deleted_at") or item.get("channel_id") not in channels or not item.get("id"):
            continue
        settings, since = channels[item["channel_id"]]
        pid = item["id"]
        folder = store.project_dir(pid)
        exported = float(((store.read_json(completion_notices.path(pid), {}) or {}).get("export") or {}).get("at") or 0)
        # each step on its own, as before: a new frame run may export while the previous export goes to YouTube
        export_due = due(item, settings, exported, {"auto_export": since["auto_export"]}) == "export"
        if export_due and not active_export(pid):
            PENDING[pid] = item["channel_id"]
        else:
            PENDING.pop(pid, None)
        if export_due and not _busy(pid, active_export):
            try:
                project = store.load_project(pid)
            except store.StudioError:
                project = None
            if project and store.plan_readiness(project).get("export_ready"):
                request = project.get("production_request") or {}
                quality = "max" if settings.get("video_quality") == "max" else store.DEFAULT_VIDEO_QUALITY   # «Стандартна» is gone (26 November 2026)
                choices = store.video_bitrates(int(project.get("width") or 1920), int(project.get("height") or 1080), int(project.get("fps") or 25))
                store.atomic_json(folder / "auto-export.json", {"request": request.get("id"), "at": time.time()})
                try:
                    start_export(project, True, choices[store.VIDEO_QUALITIES.index(quality)])
                    done.append(f"export {pid}")
                    PENDING.pop(pid, None)   # the export job itself turns the spinner from now on
                except store.StudioError as error:
                    PENDING.pop(pid, None)
                    store.atomic_json(folder / "auto-export.json", {"request": request.get("id"), "at": time.time(), "error": str(error)})
        if (due(item, settings, exported, {"auto_publish": since["auto_publish"]}) == "publish"
                and not active_export(pid)):
            store.atomic_json(folder / "auto-publish.json", {"export_at": exported, "at": time.time()})
            try:
                published.enqueue(pid)
                done.append(f"publish {pid}")
            except store.StudioError:
                pass
        PUBLISH_PENDING.pop(pid, None)   # in the publishing queue now, which spins the channel itself, or not due
        if since.get("auto_stream_upload") is not None and STREAM_SOURCE and not active_export(pid):
            _stream_upload(pid, item, since["auto_stream_upload"], done)
    return done


def _stream_upload(pid: str, item: dict, since: float, done: list) -> None:
    """Send the episode's newest stream export to the Stream Studio library once: only a file made after the box went on
    and never sent, paused or failed before (a failed or paused upload waits for the author's button)."""
    import os
    import stream_publish
    try:
        source = STREAM_SOURCE(pid, item.get("episode_path"))
        if not source or os.path.getmtime(source) < since or stream_publish.status(pid, source):
            return
        stream_publish.start(store.load_project(pid), source)
        done.append(f"stream {pid}")
    except (store.StudioError, OSError):
        pass


def start(start_export, active_export) -> None:
    def loop():
        while True:
            try:
                tick(start_export, active_export)
            except Exception:
                import traceback
                traceback.print_exc()
            WAKE.wait(EVERY)
            WAKE.clear()
    threading.Thread(target=loop, name="auto-pipeline", daemon=True).start()

"""A project's media: where its files live (media and cache folders), the assets discovered and resolved, imports of files and uploads. Moved out of store.py (4 December 2026).

Import it through ``store``, which re-exports every name here; facade names are reached as ``store.NAME`` so tests
and callers that patch ``store`` keep working."""
from __future__ import annotations

import copy
import hashlib
import math
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

from studio_errors import StudioError

import store


def media_kind(path: Path) -> str | None:
    return store.MEDIA_EXTENSIONS.get(path.suffix.lower())


def media_duration(path: Path) -> float | None:
    try:
        stat = path.stat()
        key = (str(path.resolve()), stat.st_mtime_ns, stat.st_size)
        if key in store._DURATION_CACHE:
            return store._DURATION_CACHE[key]
        # looked up only when ffprobe must run: shutil.which walks PATH, 0.7 ms a call, 150 calls a read of a long film
        ffprobe = shutil.which("ffprobe")
        if not ffprobe:
            return None
        # kept on disk too: after a restart the first read of a project asked ffprobe again for each of its videos,
        # 2 s before the episode opened (25 November 2026)
        if "duration-cache.json" not in store._MEMOS_LOADED:
            store._memo_load("duration-cache.json", store._DURATION_CACHE)
            if key in store._DURATION_CACHE:
                return store._DURATION_CACHE[key]
        result = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)], capture_output=True, text=True, timeout=8)
        duration = float(result.stdout.strip()) if result.returncode == 0 else 0
        value = round(duration, 3) if math.isfinite(duration) and duration > 0 else None
        store._DURATION_CACHE[key] = value
        store._memo_save("duration-cache.json", store._DURATION_CACHE)
        return value
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


# Studio-managed imports and generated assets stay in the application's project data.
# Old episode-local stores remain readable until explicitly relocated.
EPISODE_STORE = "VideoKey"


# A channel folder holds its episode folders; everything else of the channel lives in «Інше» (user, 16 November 2026:
# «в папці каналів має бути лише папки випусків, а все остальне засунути в якусь папку інше»).
CHANNEL_OTHER = "Інше"


def channel_extra(channel_folder: Path, name: str) -> Path:
    """A channel's own folder or file by name: in «Інше», or where it lay before the tidy-up; new ones go to «Інше»."""
    tidy = Path(channel_folder) / store.CHANNEL_OTHER / name
    if tidy.exists() or not (Path(channel_folder) / name).exists():
        return tidy
    return Path(channel_folder) / name


def media_dir(project: dict) -> Path:
    """Persistent imported/generated media, separate from disposable rendering caches."""
    return store.project_dir(project["id"]) / "media"


def _code_words(words) -> list:
    """The spoken words a motion-code clip may sync to: [{text, start, end}] in seconds from the clip's start."""
    if words is None:
        return []
    if not isinstance(words, list) or len(words) > 2000:
        raise StudioError("Невірні слова моушн-коду")
    result = []
    for word in words:
        if not isinstance(word, dict) or not isinstance(word.get("text"), str):
            raise StudioError("Невірні слова моушн-коду")
        result.append({"text": word["text"][:80], "start": round(store.finite_float(word.get("start"), -store.MAX_SECONDS, store.MAX_SECONDS, "Невірний час слова"), 3),
                       "end": round(store.finite_float(word.get("end"), -store.MAX_SECONDS, store.MAX_SECONDS, "Невірний час слова"), 3)})
    return result


def _code_assets(project: dict, assets) -> dict:
    """The pictures a motion-code clip draws, by the names its code uses: {name: asset id} of the project's images."""
    if assets is None:
        return {}
    if not isinstance(assets, dict) or len(assets) > 100:
        raise StudioError("Невірні асети моушн-коду")
    result = {}
    for name, asset_id in assets.items():
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,40}", name):
            raise StudioError("Назва асета моушн-коду: латиниця, цифри й _, як змінна в коді")
        asset = store.resolve_asset(project, str(asset_id))
        if asset.get("kind") != "image":
            raise StudioError("Асет моушн-коду має бути картинкою")
        result[name] = asset["id"]
    return result


def cache_dir(project: dict) -> Path:
    """The studio's cache of an episode: export chunks, stills, stock sheets, frame renders, the render cache."""
    return store.project_dir(project["id"])


def media_roots(project: dict) -> list[Path]:
    """Internal media plus the legacy episode folder for compatibility."""
    roots=[store.media_dir(project)]
    if project.get("episode_path"):
        roots.append(Path(project["episode_path"]) / store.EPISODE_STORE / "Матеріали")
    return list(dict.fromkeys(roots))


AGENT_EPISODE_FOLDERS = ("кадри",)   # folders the frame agent used to make in the episode folder (moved to the studio)


def _rewrite_paths(value, moves: dict):
    """The same JSON with every string equal to a moved path replaced by its new path."""
    if isinstance(value, str):
        return moves.get(value, value)
    if isinstance(value, list):
        return [store._rewrite_paths(item, moves) for item in value]
    if isinstance(value, dict):
        return {key: store._rewrite_paths(item, moves) for key, item in value.items()}
    return value


def relocate_media(pid: str, expected_revision: int | None = None) -> dict:
    """Move tracked legacy imports into Studio while retaining asset ids and a rollback journal. The agent's folders in
    the episode («кадри») move whole, tracked or not: the episode folder is the author's (user, 25 November 2026:
    «папка кадри… це типу сміття технічне, мені взагалі тут в таких папках не потрібно»). Undo snapshots follow."""
    with store.LOCK:
        project=store.load_project(pid)
        if expected_revision is not None and project["revision"]!=expected_revision:
            raise StudioError("Проєкт змінився. Оновіть його перед перенесенням матеріалів.",409)
        episode=Path(project.get("episode_path") or "")
        legacy=episode/store.EPISODE_STORE/"Матеріали"
        agent_dirs=[episode/name for name in store.AGENT_EPISODE_FOLDERS if project.get("episode_path") and (episode/name).is_dir()]
        if not project.get("episode_path") or (not legacy.is_dir() and not agent_dirs):return {"project":project,"moved":0}
        target=store.media_dir(project);target.mkdir(parents=True,exist_ok=True)
        journal_dir=store.project_dir(pid)/"migrations"/str(time.time_ns());journal_dir.mkdir(parents=True)
        store.atomic_json(journal_dir/"project-before.json",project)
        moves={}

        def move(source: Path) -> str:
            folder=next((d for d in agent_dirs if store.under(source,d)),None)
            if folder is None:
                dest=store.claim_media_name(target,source.name)
            else:
                place=target/folder.name/source.relative_to(folder.resolve()).parent;place.mkdir(parents=True,exist_ok=True)
                dest=store.claim_media_name(place,source.name)
            shutil.move(str(source),str(dest));moves[str(source)]=str(dest.resolve())
            return moves[str(source)]

        try:
            for asset in project.get("assets",[]):
                source=Path(asset.get("path") or "").resolve()
                if str(source) in moves:
                    asset["path"]=moves[str(source)];continue
                if not source.is_file() or not (store.under(source,legacy) or any(store.under(source,d) for d in agent_dirs)):continue
                asset["path"]=move(source)
            for folder in agent_dirs:   # the agent's files nobody placed go along, so its folder leaves the episode
                for leftover in sorted(p for p in folder.rglob("*") if p.is_file()):
                    if str(leftover.resolve()) not in moves:move(leftover.resolve())
            store.atomic_json(journal_dir/"paths.json",moves)
            if moves:
                if store.read_json(store.project_path(pid),{}).get("revision")!=project["revision"]:
                    raise StudioError("Проєкт змінився під час перенесення. Матеріали повернуто на попереднє місце.",409)
                project["revision"]+=1;store.save_project(project)
                store._DISCOVERED.pop(pid,None)
                for snapshot in store.history_folder(pid).rglob("*.json") if store.history_folder(pid).is_dir() else []:
                    try:
                        old=store.read_json(snapshot,None)
                        if old is not None:
                            new=store._rewrite_paths(old,moves)
                            if new!=old:store.atomic_json(snapshot,new)
                    except (OSError,ValueError):
                        pass
        except Exception:
            for source,dest in reversed(list(moves.items())):
                Path(source).parent.mkdir(parents=True,exist_ok=True)
                shutil.move(dest,source)
            raise
        # Remove only empty managed folders. Untracked files and the episode itself are preserved.
        for root in [legacy,*agent_dirs]:
            if not root.is_dir():continue
            for folder in [*sorted((x for x in root.rglob('*') if x.is_dir()),key=lambda x:len(x.parts),reverse=True),root]:
                for junk in (".DS_Store",):
                    (folder/junk).unlink(missing_ok=True)
                try:folder.rmdir()
                except OSError:pass
        try:legacy.parent.rmdir()
        except OSError:pass
        return {"project":project,"moved":len(moves),"journal":str(journal_dir)}


def asset_record(path: Path, project_id: str, source="local") -> dict:
    resolved = path.resolve()
    aid = hashlib.sha256(str(resolved).encode()).hexdigest()[:20]
    asset = {"id": aid, "name": path.name, "kind": store.media_kind(path), "path": str(resolved), "source": source, "url": f"/api/projects/{project_id}/assets/{aid}/file"}
    if asset["kind"] == "audio":
        duration = store.media_duration(resolved)
        if duration:
            asset["duration"] = duration
    return asset


def discover_assets(project: dict, limit=500) -> list[dict]:
    episode = Path(project["episode_path"])
    own = store.media_roots(project)
    existing = {asset["id"]: asset for asset in project.get("assets", []) if isinstance(asset, dict) and "id" in asset}
    known_paths={Path(asset["path"]).resolve() for asset in existing.values() if asset.get("path")}
    # A file imported from the episode folder exists twice, as the Studio copy and as the original; the library shows
    # the copy only, unless the timeline uses the original itself. An import may add -xxxxxxxx to the name on a clash.
    used = {clip.get("asset_id") for track in project.get("tracks", []) for clip in track.get("clips", [])}
    copies = set()
    for asset in existing.values():
        path = Path(asset.get("path", ""))
        if any(store.under(path, root) for root in own) and path.is_file():
            copies.add((re.sub(r"-[0-9a-f]{8}$", "", path.stem), path.suffix.lower(), path.stat().st_size))
    roots = [episode, *own]
    for root in roots:
        if not root.is_dir():
            continue
        for current, dirs, files in os.walk(root):
            rel_depth = len(Path(current).relative_to(root).parts)
            if rel_depth >= 3:
                dirs[:] = []
            else:
                dirs[:] = [item for item in dirs if not item.startswith(".") and item not in {"node_modules", "ТЕХНИЧЕСКИЕ ФАЙЛЫ", "Архив", store.EPISODE_STORE, store.CHANNEL_OTHER}]
            for name in files:
                if len(existing) >= limit:
                    break
                path = Path(current) / name
                if path.is_file() and store.media_kind(path) and store.under(path, root):
                    if path.resolve() in known_paths:continue
                    asset = store.asset_record(path, project["id"], "project" if root in own else "episode")
                    if root == episode and asset["id"] not in used and (path.stem, path.suffix.lower(), path.stat().st_size) in copies:
                        continue
                    existing.setdefault(asset["id"], asset)
    for asset in existing.values():
        if asset.get('kind') in {'image','video'}:
            path=Path(asset['path'])
            if path.is_file():asset['thumbnail_url']=f"/api/projects/{project['id']}/assets/{asset['id']}/thumbnail?v={path.stat().st_mtime_ns}"
    return list(existing.values())


_DISCOVERED: dict[str, tuple[float, int, list[dict]]] = {}


def discovered(project: dict) -> list[dict]:
    """discover_assets for a burst of file requests: the library asks for a thumbnail of every card at once, and each
    used to walk the whole episode folder again. A walk is reused for 5 seconds while the project stays the same."""
    now = time.monotonic()
    hit = store._DISCOVERED.get(project["id"])
    version=(project.get('revision',0),project.get('branding_version'))
    if hit and now - hit[0] < 5 and hit[1] == version:
        return hit[2]
    found = store.discover_assets(project)
    store._DISCOVERED[project["id"]] = (now, version, found)
    return found


def asset_available(project: dict, asset: dict) -> bool:
    """A file the library can show: on disk, or played from a copy the studio keeps (a sound of an episode whose folder
    is gone). Records whose file went with a deleted episode folder stay in the project for undo, not in the library
    (user, 2 November 2026: «в медіатеці… це не файли, це просто пустишки»)."""
    if Path(asset.get("path") or "").is_file():
        return True
    try:
        return Path(store.resolve_asset(project, asset["id"])["path"]).is_file()
    except (StudioError, OSError, KeyError):
        return False


def resolve_asset(project: dict, aid: str) -> dict:
    for asset in project.get('assets',[]):
        if asset.get('id')==aid:
            path=Path(asset['path']).resolve()
            if (asset.get('source')=='channel-logo' and path.is_file()
                    and store.under(path,store.DATA_ROOT/'channels'/project['channel_id']/'overlays')):
                return asset
            if path.is_file() and (store.under(path,Path(project['episode_path'])) or any(store.under(path, root) for root in store.media_roots(project))):return asset
            # the episode folder is gone: its sound plays from the studio's kept copy (backend/keep.py)
            kept = store.PROJECTS_ROOT / project['id'] / 'kept' / f"{aid}.m4a"
            if not path.is_file() and kept.is_file():
                return {**asset, 'path': str(kept), 'kept': True}
            voice = store.razgon_voice(project, aid) if not path.is_file() else None
            if voice:
                return {**asset, 'path': str(voice), 'kept': True}
            # The linked animation keeps its full-frame branding PNG even when the imported copy was cleaned.
            if not path.is_file() and asset.get('kind') == 'image':
                overlay_ids = {cid for group in project.get('scene_groups', []) if group.get('role') == 'overlay' for cid in group.get('clip_ids', [])}
                is_overlay = any(clip.get('asset_id') == aid and (clip.get('id') in overlay_ids or clip.get('title') in ('Плашка каналу', 'Логотип'))
                                 for track in project.get('tracks', []) for clip in track.get('clips', []))
                link = store.razgon_link(project) if is_overlay else None
                if link:
                    root = Path(link['project']).resolve()
                    config = store.read_json(root / 'config.json', {}) or {}
                    overlay = (root / config.get('overlay', '')).resolve()
                    if store.under(overlay, root) and overlay.is_file():
                        return {**asset, 'path': str(overlay), 'kept': True}
            # Razgon's music and effects bed, as its project keeps it after a render
            # (user, 2 November 2026: «в деяких проектах не находить доріжку музика й ефекти»): the studio's copy may be gone
            # with a cleanup, so the project's own bed is taken, else its music alone (the build keeps music.wav, the mix
            # is made from it); the export renders the whole mix anew either way
            link = store.razgon_link(project) if not path.is_file() and path.name.startswith('music_sfx') else None
            for bed in ([Path(link['project']) / 'build' / 'studio' / 'music_sfx.wav', Path(link['project']) / 'build' / 'music.wav']
                        if link else []):
                if bed.is_file():
                    return {**asset, 'path': str(bed), 'kept': True}
    # a file new in the folder since the last walk is looked for once more with a fresh one
    found = next((a for a in store.discovered(project) if a["id"] == aid), None)
    if found is None:
        store._DISCOVERED.pop(project["id"], None)
    for asset in ([found] if found else store.discovered(project)):
        if asset["id"] == aid:
            path = Path(asset["path"]).resolve()
            if not path.is_file() or not (store.under(path, Path(project["episode_path"])) or any(store.under(path, root) for root in store.media_roots(project))):
                break
            return asset
    raise StudioError("Матеріал не знайдено", 404)


def clone_or_copy(source: Path, target: Path) -> None:
    """On APFS a clone shares the blocks of the source until either file changes, so an imported render takes no
    extra space and a later re-render of the source cannot alter the Studio's copy. Other disks get a plain copy."""
    if sys.platform == "darwin":
        try:
            import ctypes
            libc = ctypes.CDLL("/usr/lib/libSystem.dylib", use_errno=True)
            if libc.clonefile(os.fsencode(source), os.fsencode(target), 0) == 0:
                return
        except (OSError, AttributeError):
            pass
    with source.open("rb") as stream, target.open("wb") as copy:
        shutil.copyfileobj(stream, copy, length=1024 * 1024)


def claim_media_name(media_dir: Path, base: str) -> Path:
    """A file name in the project's media that no other import takes at the same moment: the name is created empty
    and exclusively, so two imports of «voice.wav» at once get two files instead of one overwriting the other."""
    for name in (base, Path(base).stem[:70] + "-" + uuid.uuid4().hex[:8] + Path(base).suffix.lower()):
        try:
            with open(media_dir / name, "x"):
                return media_dir / name
        except FileExistsError:
            continue
    raise StudioError("Не вдалося вибрати назву для медіафайлу")


def import_asset_file(project: dict, source: Path, source_name="local") -> dict:
    source = source.expanduser().resolve()
    if not source.is_file() or not store.media_kind(source):
        raise StudioError("Підтримуються тільки фото, відео й аудіо")
    if source.stat().st_size > 10 * 1024 ** 3:
        raise StudioError("Файл завеликий для імпорту")
    # Imports stay inside Studio, including generated sound and frame renders.
    folder = store.project_dir(project["id"]) / "media" if store.RAZGON_RENDER.fullmatch(source.name) else store.media_dir(project)
    folder.mkdir(parents=True, exist_ok=True)
    base = re.sub(r"[^\w. -]", "_", source.name).strip(". ") or "asset"
    dest = store.claim_media_name(folder, base)
    tmp = folder / (".import-" + uuid.uuid4().hex)
    try:
        store.clone_or_copy(source, tmp)
        os.replace(str(tmp), str(dest))
    finally:
        if tmp.exists():
            tmp.unlink()
    asset = store.asset_record(dest, project["id"], source_name)
    with store.LOCK:
        latest = store.load_project(project["id"])
        latest.setdefault("assets", []).append(asset)
        latest["revision"] += 1
        store.save_project(latest)
    return asset


def import_asset_stream(project: dict, stream, size: int, filename: str) -> dict:
    if not isinstance(filename, str) or not 1 <= len(filename) <= 200 or any(char in filename for char in "/\\\x00"):
        raise StudioError("Невірна назва медіафайлу")
    if not 0 < size <= 10 * 1024 ** 3 or not store.media_kind(Path(filename)):
        raise StudioError("Підтримуються тільки фото, відео й аудіо до 10 ГБ")
    folder = store.project_dir(project["id"]) / "media" if store.RAZGON_RENDER.fullmatch(filename) else store.media_dir(project)
    folder.mkdir(parents=True, exist_ok=True)
    base = re.sub(r"[^\w. -]", "_", filename).strip(". ") or "asset"
    destination = store.claim_media_name(folder, base)
    temporary = folder / (".upload-" + uuid.uuid4().hex)
    try:
        remaining = size
        with temporary.open("wb") as target:
            while remaining:
                chunk = stream.read(min(1024 * 1024, remaining))
                if not chunk:
                    raise StudioError("Завантаження перервано")
                target.write(chunk)
                remaining -= len(chunk)
        os.replace(str(temporary), str(destination))
    finally:
        if temporary.exists():
            temporary.unlink()
    asset = store.asset_record(destination, project["id"], "upload")
    if asset['kind'] == 'video':
        duration = store.media_duration(destination)
        if duration:
            asset['duration'] = duration
    with store.LOCK:
        latest = store.load_project(project["id"])
        latest.setdefault("assets", []).append(asset)
        latest["revision"] += 1
        store.save_project(latest)
    return asset

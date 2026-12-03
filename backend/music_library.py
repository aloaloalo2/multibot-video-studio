"""The studio's music library: real tracks from the YouTube Audio Library (licence «без зазначення автора»), one shared
library above the SFX, and each channel ticks the tracks it uses (user, 26 November 2026: «бібліотека музики має бути в
над SFX. І там просто галочками маємо відбирати»).

A film's music is laid from the channel's ticked tracks by moments: the director may give a frame a «music» mark (a
category); frames of one category share a track and the tracks change with crossfades as the story changes. The music
keeps one level all film long: the levels and quiet stretches were removed (user, 3 December 2026: «гучність, щоб не
змінювалась… цю функцію ми прибираємо»), and the track changes every half a minute to a minute with the story («зараз
дуже довго трек тлиться… а сюжетна лінія вже змінюється»). The bed is
rendered into one file the timeline plays as one music clip; the tracks used go to the film's description.

The tracks are listened to once (27 November 2026, user: «щоб трек то такий, потім та частина, потім інший трек
підключився… по волнам навіть аналізувати… по темпу теж підставляти»): `analyze` cuts each into sections of a few bars
and measures each section's loudness (energy), onset density and the track's tempo. `lay_out` then picks, for every
stretch of the film, the section whose energy fits the director's mood, prefers the track that is already playing when
its next section still fits, switches to another track's section when it does not (the tempo of the two close, the same
section never twice in a film), and lets a track return later from a different part. Without analysis it falls back to
whole tracks by category.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import re
import shutil
import subprocess
from pathlib import Path

import store
import threading

LIBRARY_LOCK = threading.Lock()

# Dramatic music stays and can be added from the «Фонотека» like any other (user, 2 December 2026: «драматична хай
# буде, можна її додавати, якщо вона мені подобається»).
# «Додані» holds every track the author brought from the «Фонотека» with «→ VideoKey», apart from the studio's own
# selection and first in the lists (user, 2 December 2026: «коли я додаю якусь музику… хай вона зразу попадає… в додані…
# окремо»).
ADDED = 'додані'
CATEGORIES = [ADDED, 'дуже спокійна', 'спокійна', 'лоуфай', 'натхненна', 'драйвова', 'драматична', 'темна', 'сумна']
RATE = 48000
TARGET_LUFS = -20.0   # every track brought to one loudness, so a change of track is no jump
RAMP = 1.5            # seconds a change of level takes
FADE = 1.0            # seconds two tracks cross at a cut point: half before it, half after (2.0 smeared the hit it was cut on)
RECENT = 4            # the channel's last films whose tracks a new film does not take again
SOURCE = 'YouTube Audio Library'
ANALYSIS_VERSION = 2   # 2: sections end only where a track may be cut (3 December 2026)
SECTION_SECONDS = 12.0   # a section is a whole number of bars as near this long as the tempo allows
# how lively each mood of the library is, 0 (barely there) to 1 (driving)
CATEGORY_ENERGY = {'дуже спокійна': .08, 'спокійна': .22, 'сумна': .22, 'лоуфай': .32, 'темна': .45, 'натхненна': .58, 'драматична': .72, 'драйвова': .85}


def root() -> Path:
    return store.DATA_ROOT / 'music-library'


def removed_ids() -> set:
    """Tracks the author took out of the library (user, 2 December 2026: «драматичні треки, які в нас були в бібліотеці…
    їх треба прибрати»); they stay out even when their file or catalogue row comes back."""
    return {str(i) for i in store.read_json(root() / 'removed.json', []) or []}


def catalog() -> list[dict]:
    rows = store.read_json(root() / 'catalog.json', []) or []
    gone = removed_ids()
    return [row for row in rows if isinstance(row, dict) and row.get('id') and row['id'] not in gone and row.get('category') in CATEGORIES
            and (root() / row.get('file', '')).is_file()]


def public() -> list[dict]:
    """The library for the channel's settings: a row a track, grouped by category in their order."""
    order = {name: index for index, name in enumerate(CATEGORIES)}
    rows = [{key: row.get(key) for key in ('id', 'title', 'artist', 'category', 'seconds', 'vocals', 'attribution')} | {'preview_url': f'/api/music-library/{row["id"]}.mp3'}
            for row in catalog()]
    return sorted(rows, key=lambda row: (order.get(row['category'], 99), row['title']))


def track_path(track_id: str) -> Path:
    row = next((row for row in catalog() if row['id'] == track_id), None)
    if not row:
        raise store.StudioError('Трек не знайдено', 404)
    return root() / row['file']


def selected(sound: dict) -> list[dict]:
    """The channel's ticked tracks, without vocals."""
    ids = set(((sound or {}).get('music') or {}).get('tracks') or [])
    return [row for row in catalog() if row['id'] in ids and not row.get('vocals')]


def loudness(path: Path) -> float | None:
    done = subprocess.run(['ffmpeg', '-nostdin', '-hide_banner', '-i', str(path), '-af', 'ebur128', '-f', 'null', '-'],
                          capture_output=True, text=True, timeout=300)
    found = re.findall(r'I:\s+(-?\d+(?:\.\d+)?) LUFS', done.stderr)
    return float(found[-1]) if found else None


def import_folder(folder: Path, pick: list[dict]) -> dict:
    """Copies the downloaded tracks named «Title - Artist.mp3» that are in `pick` (the rows chosen in the YouTube Audio
    Library: id, title, artist, cat, moods, genres) into the library, measured once."""
    target = root() / 'files'
    target.mkdir(parents=True, exist_ok=True)
    rows = {row['id']: row for row in (store.read_json(root() / 'catalog.json', []) or []) if isinstance(row, dict)}
    added, missing = [], []
    files = {p.stem.casefold(): p for p in Path(folder).glob('*.mp3')}
    for item in pick:
        name = f"{item['title']} - {item['artist']}".casefold()
        source = files.get(name) or next((p for stem, p in files.items() if stem.startswith(item['title'].casefold() + ' - ')), None)
        if source is None:
            missing.append(item['title'])
            continue
        file = target / f"{item['id']}.mp3"
        if not file.exists():
            shutil.copy2(source, file)
        rows[item['id']] = {**rows.get(item['id'], {}), 'id': item['id'], 'title': item['title'], 'artist': item['artist'],
                            'category': item.get('cat') if item.get('cat') in CATEGORIES else 'спокійна',
                            'moods': item.get('moods', []), 'genres': item.get('genres', []), 'file': f"files/{item['id']}.mp3",
                            'seconds': round(store.media_duration(file) or float(item.get('sec') or 0), 2),
                            'lufs': rows.get(item['id'], {}).get('lufs') or loudness(file), 'source': SOURCE,
                            'license': 'YouTube Audio Library, без зазначення автора'}
        added.append(item['id'])
    store.atomic_json(root() / 'catalog.json', list(rows.values()))
    return {'added': len(added), 'missing': missing, 'total': len(rows)}


# The YouTube Audio Library in YouTube Studio («Фонотека», Creator Music): its mood and genre names, the licences that
# need no payment.
FREE_LICENSES = {'LICENSE_TYPE_YOUTUBE_AUDIO_LIBRARY': 'YouTube Audio Library, без зазначення автора',
                 'LICENSE_TYPE_CCBY_4': 'Creative Commons CC BY 4.0, із зазначенням автора'}


DOWNLOADS = Path.home() / 'Downloads'


def import_download(path: str, meta: dict) -> dict:
    """One track downloaded from YouTube Studio's «Фонотека» by the Multi Bot button «→ VideoKey» (user, 2 December
    2026: «просто тикати і вибирати музику… дуже важко це все скачувати»): copied into the library, measured once."""
    source = Path(str(path or '')).expanduser().resolve()
    if DOWNLOADS.resolve() not in source.parents or not source.is_file() or source.suffix.lower() != '.mp3':
        raise store.StudioError('Файл має бути завантажений у «Завантаження»', 400)
    track_id = str(meta.get('id') or '')
    if not re.fullmatch(r'[A-Za-z0-9_-]{6,40}', track_id):
        raise store.StudioError('Невідомий трек', 400)
    license_type = next((t for t in meta.get('licenses') or [] if t in FREE_LICENSES), None)
    if not license_type:
        raise store.StudioError('Цей трек не з безкоштовної бібліотеки YouTube', 409)
    target = root() / 'files'
    target.mkdir(parents=True, exist_ok=True)
    file = target / f'{track_id}{source.suffix.lower()}'
    shutil.copy2(source, file)
    with LIBRARY_LOCK:
        rows = {row['id']: row for row in (store.read_json(root() / 'catalog.json', []) or []) if isinstance(row, dict) and row.get('id')}
        row = {**rows.get(track_id, {}), 'id': track_id, 'title': str(meta.get('title') or track_id)[:200],
               'artist': str(meta.get('artist') or '')[:200], 'category': ADDED,
               'moods': [str(m).rsplit('_', 1)[-1] for m in meta.get('moods') or []],
               'genres': [str(g).replace('STOREFRONT_GENRE_TYPE_', '') for g in meta.get('genres') or []],
               'file': f'files/{file.name}', 'seconds': round(store.media_duration(file) or float(meta.get('seconds') or 0), 2),
               'lufs': loudness(file), 'source': SOURCE, 'license': FREE_LICENSES[license_type],
               'attribution': license_type == 'LICENSE_TYPE_CCBY_4', 'vocals': bool(meta.get('vocals'))}
        rows[track_id] = row
        store.atomic_json(root() / 'catalog.json', list(rows.values()))
        if track_id in removed_ids():   # added again from the «Фонотека»: it is wanted now
            store.atomic_json(root() / 'removed.json', sorted(removed_ids() - {track_id}))
    return {key: row.get(key) for key in ('id', 'title', 'artist', 'category', 'seconds', 'vocals', 'attribution')}


def remove_vocal_tracks() -> list[str]:
    """Takes the tracks found with a voice out of the library, file and all: the background under the narration has no
    voice of its own (user, 26 November 2026: «що з голосом прибери взагалі»). Returns their titles."""
    rows = store.read_json(root() / 'catalog.json', []) or []
    gone = [row for row in rows if row.get('vocals')]
    store.atomic_json(root() / 'catalog.json', [row for row in rows if not row.get('vocals')])
    for row in gone:
        (root() / row['file']).unlink(missing_ok=True)
    return [row['title'] for row in gone]


def mark_vocals(track_id: str, vocals: bool) -> None:
    rows = store.read_json(root() / 'catalog.json', []) or []
    for row in rows:
        if row.get('id') == track_id:
            row['vocals'] = bool(vocals)
    store.atomic_json(root() / 'catalog.json', rows)


def frame_marks(plan: dict | None) -> list[tuple[float, float, str | None, float]]:
    """(start, end, category or None, level) of every plan frame from its «music» mark. The level is always 1: old
    marks «тихіше», «тиша»… are ignored (user, 3 December 2026: the music volume does not change any more)."""
    out, category = [], None
    for frame in (plan or {}).get('frames') or []:
        mark = str(frame.get('music') or '').strip().lower()
        if mark in CATEGORIES:
            category = mark
        out.append((float(frame['start']), float(frame['end']), category, 1.0))
    return out


def lay_out_blocks(project: dict, plan: dict | None, total: float, tracks: list[dict]) -> list[dict]:
    """The film's music as segments [{start, end, track, level}], track None for silence. Frames of one category share a
    track; a film the director gave no marks plays its channel's tracks in turn by stretches of 40–70 s; never a track the channel's last films played, never one track twice in a film."""
    rng = random.Random(int(hashlib.sha256(project['id'].encode()).hexdigest()[:16], 16))
    history = [row for row in (store.read_json(history_path(project), []) or []) if isinstance(row, dict) and row.get('project') != project['id']]
    recent = {tid for row in history[-RECENT:] for tid in row.get('tracks', [])}
    by_category: dict[str, list[dict]] = {}
    for row in tracks:
        by_category.setdefault(row['category'], []).append(row)
    for rows in by_category.values():
        rng.shuffle(rows)
    used: set[str] = set()

    def take(category: str | None) -> dict | None:
        pools = [by_category.get(category, [])] if category else []
        pools.append([row for rows in by_category.values() for row in rows])
        for pool in pools:
            for fresh in (lambda r: r['id'] not in used and r['id'] not in recent, lambda r: r['id'] not in used, lambda r: True):
                found = [row for row in pool if fresh(row)]
                if found:
                    used.add(found[0]['id'])
                    return found[0]
        return None

    marks = frame_marks(plan)
    if not any(category for _, _, category, _ in marks):
        marks = [(start, end, None, 1.0) for start, end, *_ in marks] or [(0.0, total, None, 1.0)]
    segments, current, track_start = [], None, 0.0
    for start, end, category, level in marks:
        key = category or 'auto'
        # a new track where the category changes, or every few minutes when the director left the film to the studio
        change = current is None or current['key'] != key or (key == 'auto' and start - track_start > rng.uniform(40, 70))
        # a track that would end inside the stretch hands over to the next of the same character, never starts over
        change = change or bool(current['track'] and end - track_start > float(current['track'].get('seconds') or 1e9) + .01)
        if change:
            track = take(category)
            current = {'key': key, 'track': track}
            track_start = start
        segments.append({'start': start, 'end': end, 'track': current['track']['id'] if current['track'] else None,
                         'level': level, 'from': round(start - track_start, 3)})
    if segments:
        segments[-1]['end'] = max(segments[-1]['end'], total)
    return segments


# ---- listening to the tracks (27 November 2026) -------------------------------------------------------------------

_ANALYSIS: dict[str, dict] = {}


def analysis_path(track_id: str) -> Path:
    return root() / 'analysis' / f'{track_id}.json'


def _mono(path: Path, rate: int):
    import numpy as np
    raw = subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-i', str(path), '-vn', '-f', 'f32le', '-ac', '1', '-ar', str(rate), '-'],
                         capture_output=True, timeout=300)
    if raw.returncode:
        raise RuntimeError('Не вдалося прочитати трек: ' + path.name)
    return np.frombuffer(raw.stdout, dtype='<f4')


def measure(x, rate: int = 22050) -> dict:
    """Tempo, beat phase and a loudness/onset curve of one mono signal; sections of whole bars with their energy."""
    import numpy as np
    hop, size = 512, 1024
    seconds = len(x) / rate
    if len(x) < size * 4:
        return {'bpm': 0.0, 'seconds': round(seconds, 2), 'sections': [{'start': 0.0, 'end': round(seconds, 2), 'rms': 0.0, 'flux': 0.0}]}
    count = 1 + (len(x) - size) // hop
    window = np.hanning(size).astype(np.float32)
    rms = np.empty(count, dtype=np.float32)
    flux = np.zeros(count, dtype=np.float32)
    previous = None
    for begin in range(0, count, 2048):
        stop = min(count, begin + 2048)
        idx = (np.arange(begin, stop)[:, None] * hop) + np.arange(size)[None, :]
        frames = x[idx]
        rms[begin:stop] = np.sqrt(np.mean(frames ** 2, axis=1))
        mag = np.abs(np.fft.rfft(frames * window, axis=1)).astype(np.float32)
        step = np.maximum(0.0, np.diff(mag, axis=0, prepend=(mag[:1] if previous is None else previous[None, :]))).sum(axis=1)
        flux[begin:stop] = step
        previous = mag[-1]
    flux[0] = 0.0
    onset = flux - np.convolve(flux, np.ones(21) / 21, mode='same')
    onset = np.maximum(onset, 0.0)
    fps = rate / hop
    # tempo: the strongest repeat of the onsets between 60 and 180 beats a minute, leaning to the usual 90-140
    spectrum = np.fft.rfft(onset - onset.mean(), n=2 * len(onset))
    auto = np.fft.irfft(spectrum * np.conj(spectrum))[:len(onset)]
    lags = np.arange(int(fps * 60 / 180), int(fps * 60 / 60) + 1)
    lags = lags[lags < len(auto)]
    bpm_of = 60.0 * fps / lags
    prior = np.exp(-0.5 * (np.log2(bpm_of / 112.0) / 0.55) ** 2)
    best = int(lags[int(np.argmax(auto[lags] * prior))]) if len(lags) else 0
    bpm = 60.0 * fps / best if best else 0.0
    phase = 0.0
    if best:
        offsets = np.arange(best)
        scores = [onset[o::best].sum() for o in offsets]
        phase = float(offsets[int(np.argmax(scores))]) / fps
    # a frame's time is where its window begins; a beat shows in the frame whose window it fills: half a window earlier
    starts = [0.0] + [round(min(seconds, t + size / 2 / rate), 3) for t in cut_points(rms, onset, fps, seconds, bpm, phase)[1:]]
    sections = []
    for i, start in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else seconds
        a, b = int(start * fps), max(int(start * fps) + 1, int(end * fps))
        sections.append({'start': round(start, 3), 'end': round(end, 3),
                         'rms': float(np.sqrt(np.mean(rms[a:b] ** 2))) if b > a else 0.0, 'flux': float(onset[a:b].mean()) if b > a else 0.0})
    return {'bpm': round(bpm, 1), 'phase': round(phase, 3), 'seconds': round(seconds, 2), 'sections': sections}


MIN_SECTION, MAX_SECTION = 6.0, 32.0   # seconds between two cuts of one track


def cut_points(rms, onset, fps: float, seconds: float, bpm: float, phase: float) -> list[float]:
    """Where the track may be cut, read from its wave (user, 3 December 2026: «посеред епічного баса… посередині трека
    точно відрізати не варто… по хвилях можна побачити… якщо тишина, бас або всплеск, в цей момент можна якраз таки
    змінювати трек»): only on a bar's first beat, and there only where it goes quiet just before (a pause, the end of a
    phrase) or where a hit begins on it (a bass drop, a crash); never inside a loud stretch that goes on through the bar
    line. A cut on a fourth bar (a phrase) is preferred. Returns the section starts, the first at 0."""
    import numpy as np
    if not bpm:
        return [round(t, 3) for t in np.arange(0.0, max(seconds - .6 * SECTION_SECONDS, 0.0) + 1e-6, SECTION_SECONDS)] or [0.0]
    bar = 4 * 60.0 / bpm
    # loudness measured over a beat: between the hits of a drum the frames are near silent, so a single frame says little
    width = max(1, int(round(bar / 4 * fps)))
    level = np.convolve(rms, np.ones(width) / width, mode='same')
    loud = float(np.median(level)) or 1e-9
    frame = lambda t: min(len(rms) - 1, max(0, int(round(t * fps))))
    def mean(a, b):
        i, j = frame(a), max(frame(a) + 1, frame(b))
        return float(level[i:j].mean())
    def peak(a, b):
        i, j = frame(a), max(frame(a) + 1, frame(b))
        return float(onset[i:j].max())
    beat = bar / 4
    scored = []
    t, index = phase, 0
    while t < seconds - MIN_SECTION:
        # every beat, on the real onset nearest the grid (a tempo read a little off drifts a second in a minute); which
        # beat starts the bar is often read wrong, so a pause or a hit counts on any beat and a bar line only adds a little
        i, j = frame(t - .45 * beat), frame(t + .45 * beat) + 1
        if j > i and onset[i:j].max() > 0:
            t = (i + int(np.argmax(onset[i:j]))) / fps
        if t >= MIN_SECTION * .5:
            before, after = mean(t - .6 * beat, t - .1 * beat), mean(t + .5 * beat, t + 1.5 * beat)
            # a hit is a beat stronger than the beats of the bar before it: a drop, a crash, a new part (every beat of a
            # loud stretch is strong against the whole track, none against its own neighbours)
            hit = peak(t - .06, t + .09) / (1.6 * max(peak(t - bar - .1, t - .15), 1e-9))
            score = 0.0
            if before < .55 * loud:
                score += 1.0 + (.55 * loud - before) / loud          # quiet just before: a pause or a phrase's end
            if hit >= 1.0 and after > 1.15 * before:
                score += 1.0                                          # a hit starts on the beat: bass, crash, a new part
            if after < .6 * before:
                score += 1.0                                          # a loud part ends on the beat
            if before > 1.2 * loud and after > 1.2 * loud and hit < 1.0 and after >= .6 * before:
                score -= 2.0                                          # the middle of a loud stretch
            # a steady track with no pause or hit is cut where its four-bar phrase repeats, not on any beat
            if score >= 0 and index % 16 == 0:
                score += .3                                           # the start of a four-bar phrase
            elif score >= 0 and index % 4 == 0:
                score += .15                                          # a bar line
            scored.append((round(t, 3), score))
        t += beat
        index += 1
    starts, last = [0.0], 0.0
    while True:
        window = [(t, sc) for t, sc in scored if last + MIN_SECTION <= t <= last + MAX_SECTION]
        if not window:
            break
        good = [(t, sc) for t, sc in window if sc >= 1.0]
        # the first good cut after a reasonable stretch; without one the best the window has, never a loud middle
        ready = [(t, sc) for t, sc in good if t - last >= SECTION_SECONDS * .75]
        # of cuts a beat or two apart (a pause begins, the next phrase starts after it) the clearest one
        pick = (max((p for p in ready if p[0] <= ready[0][0] + 2.5), key=lambda p: p[1]) if ready else None) \
            or (max(good, key=lambda p: p[1]) if good else max(window, key=lambda p: p[1]))
        if pick[1] < 0 and window[-1][0] < seconds - MAX_SECTION:
            pick = max(window, key=lambda p: p[1])
        starts.append(pick[0])
        last = pick[0]
    return starts


def analyze(row: dict) -> dict:
    """What the track sounds like, section by section; read from the disk after the first time (a few seconds a track)."""
    cached = _ANALYSIS.get(row['id'])
    if cached:
        return cached
    path = analysis_path(row['id'])
    data = store.read_json(path, None)
    stamp = (root() / row['file']).stat().st_mtime_ns
    if not (isinstance(data, dict) and data.get('version') == ANALYSIS_VERSION and data.get('stamp') == stamp):
        data = {**measure(_mono(root() / row['file'], 22050)), 'version': ANALYSIS_VERSION, 'stamp': stamp}
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            store.atomic_json(path, data)
        except OSError:
            pass
    _ANALYSIS[row['id']] = data
    return data


def library_sections(tracks: list[dict]) -> dict[str, dict]:
    """{track id: {bpm, category, seconds, sections: [{start, end, energy 0..1}]}} for the tracks, energy from where the
    section stands among all of them (loudness and onsets), the track's mood and where it stands in its own track."""
    import numpy as np
    found = {row['id']: (row, analyze(row)) for row in tracks}
    rms = np.array([sec['rms'] for _, data in found.values() for sec in data['sections']], dtype=float)
    flux = np.array([sec['flux'] for _, data in found.values() for sec in data['sections']], dtype=float)

    def rank(pool, value):
        return float((pool < value).sum() + .5 * (pool == value).sum()) / max(1, len(pool))
    result = {}
    for tid, (row, data) in found.items():
        own = np.array([sec['rms'] for sec in data['sections']], dtype=float)
        prior = CATEGORY_ENERGY.get(row.get('category'), .35)
        sections = []
        for sec in data['sections']:
            library = .6 * rank(rms, sec['rms']) + .4 * rank(flux, sec['flux'])
            within = rank(own, sec['rms']) if len(own) > 1 else .5
            sections.append({'start': float(sec['start']), 'end': float(sec['end']), 'energy': round(.5 * library + .3 * prior + .2 * within, 3)})
        result[tid] = {'bpm': float(data.get('bpm') or 0.0), 'category': row.get('category'), 'seconds': float(data['seconds']), 'sections': sections}
    return result


def _tempo_gap(a: float, b: float) -> float:
    if not a or not b:
        return 0.0
    ratio = math.log2(a / b)
    return min(abs(ratio - k) for k in (-1, 0, 1))


def _section_at(info: dict, position: float) -> dict:
    return next((sec for sec in info['sections'] if sec['start'] - 1e-6 <= position < sec['end']), info['sections'][-1])


def lay_out(project: dict, plan: dict | None, total: float, tracks: list[dict]) -> list[dict]:
    """The film's music as segments [{start, end, track, level, from}] (track None only without tracks). Each stretch of
    the film has a mood from the director's marks (a category: its energy; no mark: a slow walk between calm and lively);
    the music follows it part by part: the track already playing goes on while its next part fits, else the best-fitting
    part of another track takes over (the tempo of the two close, never a part used before, a track may return from
    another part). A new stretch of mood starts another track, so the music changes with the story; no stretch is quieter. Falls back to whole tracks when a track cannot be read."""
    try:
        library = library_sections(tracks) if tracks else {}
    except Exception:   # a broken file or no ffmpeg: whole tracks by category still make music
        library = {}
    if not library:
        return lay_out_blocks(project, plan, total, tracks)
    rng = random.Random(int(hashlib.sha256(project['id'].encode()).hexdigest()[:16], 16))
    history = [row for row in (store.read_json(history_path(project), []) or []) if isinstance(row, dict) and row.get('project') != project['id']]
    recent = {tid for row in history[-RECENT:] for tid in row.get('tracks', [])}
    marks = frame_marks(plan) or [(0.0, total, None, 1.0)]
    marked = any(category for _, _, category, _ in marks)
    # stretches of one mood: [start, end, target energy, category]
    stretches: list[list] = []
    if marked:
        for start, end, category, _ in marks:
            if stretches and stretches[-1][3] == category:
                stretches[-1][1] = end
            else:
                stretches.append([start, end, CATEGORY_ENERGY.get(category, .35), category])
    else:
        t, target = 0.0, rng.uniform(.25, .45)
        while t < total:
            # about the length of one turn of the story (user, 3 December 2026), the mood moving clearly each time
            end = min(total, t + rng.uniform(35, 65))
            if total - end < 20:
                end = total
            stretches.append([t, end, target, None])
            step = rng.uniform(.12, .3) * rng.choice((-1, 1))
            t, target = end, min(.75, max(.12, target + step if .12 <= target + step <= .75 else target - step))
    stretches[0][0] = 0.0
    stretches[-1][1] = max(stretches[-1][1], total)
    # a long stretch of one character still turns: another track of that character every 35-65 s (user, 3 December
    # 2026: a director's mark over three minutes kept one track for 210 s)
    split = []
    for start, end, target, category in stretches:
        t = start
        while end - t > 70:
            cut = t + rng.uniform(35, 65)
            split.append([t, cut, target, category])
            t = cut
        split.append([t, end, target, category])
    stretches = split

    used_sections: set[tuple[str, int]] = set()
    used_tracks: set[str] = set()
    playing: dict | None = None   # {'track', 'position'}: where the music stands when the stretch ends
    pieces: list[dict] = []
    t = 0.0
    for start, end, target, category in stretches:
        # the turn of the story waits for the playing part to reach its cut point (a few seconds at most), so no track
        # is cut in the middle of what it plays
        turn = True
        while t < end - 1e-6:
            remaining = end - t
            options = []
            # at the start of a new stretch the story has turned: another track takes over
            if playing and not turn and playing['position'] < library[playing['track']]['seconds'] - 3:
                info = library[playing['track']]
                sec = _section_at(info, playing['position'])
                span = max(1.0, sec['end'] - playing['position'])
                # keeps playing: a fit within .3 of the mood costs little; the music is not cut for a small mismatch
                options.append((3 * abs(sec['energy'] - target) - .35, playing['track'], playing['position'], span, None))
            for tid, info in library.items():
                for index, sec in enumerate(info['sections']):
                    # the film opens on a track's own beginning, never in its middle (user, 3 December 2026: «коли
                    # починається ролик, то там має бути початок трека»); later turns may start any part
                    if not pieces and sec['start'] > .5:
                        continue
                    room = info['seconds'] - sec['start']
                    if room < min(remaining, 10.0):
                        continue
                    cost = 3 * abs(sec['energy'] - target)
                    cost += 0.0 if not category or info['category'] == category else .3
                    if (tid, index) in used_sections:
                        cost += 10
                    if tid in used_tracks:
                        cost += .3
                    if tid in recent:
                        cost += .25
                    if playing and playing['track'] == tid and turn:
                        cost += 10   # the same track again at a turn of the story is no change
                    if playing:
                        cost += .25 + .6 * _tempo_gap(info['bpm'], library[playing['track']]['bpm'])
                    cost += rng.uniform(0, .05)
                    options.append((cost, tid, sec['start'], min(sec['end'] - sec['start'], room), (tid, index)))
            _, tid, position, span, key = min(options, key=lambda option: option[0])
            if key:
                used_sections.add(key)
            else:   # the part it goes on with counts as used too
                used_sections.add((tid, library[tid]['sections'].index(_section_at(library[tid], position))))
            used_tracks.add(tid)
            pieces.append({'start': t, 'end': t + span, 'track': tid, 'from': position})
            playing = {'track': tid, 'position': position + span}
            t += span
            turn = False
    # one segment a piece at the one level of the whole film; the last part may run past the film's end and stops there
    segments = [{'start': piece['start'], 'end': min(piece['end'], total), 'track': piece['track'], 'level': 1.0,
                 'from': round(piece['from'], 3)} for piece in pieces if piece['start'] < total - 1e-6]
    if segments:
        segments[-1]['end'] = max(segments[-1]['end'], total)
    return segments


def history_path(project: dict) -> Path:
    return store.DATA_ROOT / 'channels' / str(project.get('channel_id') or 'none') / 'music-library-history.json'


def remember(project: dict, segments: list[dict]) -> None:
    ids = list(dict.fromkeys(s['track'] for s in segments if s['track']))
    path = history_path(project)
    rows = [row for row in (store.read_json(path, []) or []) if isinstance(row, dict) and row.get('project') != project['id']]
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        store.atomic_json(path, (rows + [{'project': project['id'], 'tracks': ids}])[-40:])
        store.atomic_json(store.project_dir(project['id']) / 'music-tracks.json', ids)
    except OSError:
        pass


def _decode(path: Path):
    import numpy as np
    raw = subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-i', str(path), '-vn', '-f', 'f32le', '-ac', '2', '-ar', str(RATE), '-'],
                         capture_output=True, timeout=300)
    if raw.returncode:
        raise RuntimeError('Не вдалося прочитати трек: ' + path.name)
    return np.frombuffer(raw.stdout, dtype='<f4').reshape(-1, 2)


def render(segments: list[dict], total: float, output: Path) -> None:
    """One stereo file of the film's music: each track at one loudness from where its stretch starts in it (looped when
    the stretch is longer), faded in and out and crossed with the next, its level following the segments with gentle
    ramps. Written block by block into a temporary file on disk, never the whole film in memory twice."""
    import numpy as np
    rows = {row['id']: row for row in catalog()}
    n = int(round(total * RATE))
    work = output.with_suffix('.pending.f32')
    bed = np.lib.format.open_memmap(str(work), mode='w+', dtype=np.float32, shape=(n, 2))
    try:
        # runs of one track: (track, first sample, last sample, offset in the track)
        runs = []
        for seg in segments:
            # one run only while the track goes on from where it was; a return from another part starts a run of its own
            if runs and runs[-1][0] == seg['track'] and abs(float(seg.get('from', 0.0)) - (runs[-1][3] + seg['start'] - runs[-1][1])) < .05:
                runs[-1][2] = seg['end']
            else:
                runs.append([seg['track'], seg['start'], seg['end'], seg.get('from', 0.0)])
        fade = int(FADE * RATE)
        for track, start, end, offset in runs:
            if not track or track not in rows:
                continue
            audio = _decode(root() / rows[track]['file'])
            if not len(audio):
                continue
            gain = 10 ** ((TARGET_LUFS - float(rows[track].get('lufs') or TARGET_LUFS)) / 20)
            a, b = max(0, int(start * RATE) - fade // 2), min(n, int(end * RATE) + fade // 2)
            first = int(offset * RATE) % len(audio)
            for begin in range(a, b, 10 * RATE):
                stop = min(b, begin + 10 * RATE)
                idx = (np.arange(begin - a, stop - a) + first) % len(audio)
                part = audio[idx] * gain
                pos = np.arange(begin, stop)
                env = np.minimum(1.0, np.minimum((pos - a) / max(1, fade), (b - pos) / max(1, fade))).clip(0, 1)
                bed[begin:stop] += part * env[:, None]
        # the level of each segment, ramped over RAMP seconds
        level = np.ones(n, dtype=np.float32)
        ramp = int(RAMP * RATE)
        previous = 1.0
        for seg in segments:
            a, b = int(seg['start'] * RATE), min(n, int(seg['end'] * RATE))
            if b <= a:
                continue
            target = 0.0 if not seg['track'] else float(seg['level'])
            level[a:b] = target
            r = min(ramp, b - a)
            level[a:a + r] = np.linspace(previous, target, r, dtype=np.float32)
            previous = target
        for begin in range(0, n, 10 * RATE):
            stop = min(n, begin + 10 * RATE)
            bed[begin:stop] *= level[begin:stop, None]
        bed.flush()
        pending = output.with_suffix('.pending.flac')
        encoder = subprocess.Popen(['ffmpeg', '-v', 'error', '-nostdin', '-y', '-f', 'f32le', '-ar', str(RATE), '-ac', '2', '-i', '-',
                                    '-af', 'alimiter=limit=0.95:level=false', '-c:a', 'flac', '-compression_level', '5', str(pending)],
                                   stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        for begin in range(0, n, 10 * RATE):
            encoder.stdin.write(np.ascontiguousarray(bed[begin:min(n, begin + 10 * RATE)]).tobytes())
        _, error = encoder.communicate(timeout=900)
        if encoder.returncode:
            raise RuntimeError('Не вдалося зібрати музику: ' + error.decode(errors='replace')[-300:])
        pending.replace(output)
    finally:
        del bed
        work.unlink(missing_ok=True)
        output.with_suffix('.pending.flac').unlink(missing_ok=True)


def credits(project: dict) -> list[str]:
    """«Назва — виконавець» of the tracks the film's music used, for its description."""
    ids = store.read_json(store.project_dir(project['id']) / 'music-tracks.json', []) or []
    rows = {row['id']: row for row in catalog()}
    return [f"{rows[i]['title']}, {rows[i]['artist']}" for i in ids if i in rows]


def plan_key(segments: list[dict], total: float) -> str:
    return hashlib.sha256(json.dumps([segments, round(total, 3), TARGET_LUFS], sort_keys=True).encode()).hexdigest()[:16]

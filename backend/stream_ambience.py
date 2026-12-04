"""Generated background sound for a 24/7 stream: fire, rain, wind or sea waves, new and random on every press.

The user, 2 December 2026: «згенерувати… звук каміна… але теж такий рандомний». The sound is made in numpy (no new
package): coloured noise for the body, scattered short events for crackles and drops, slow random swells. It is
rendered circularly, so its end runs straight into its start: repeated on the timeline or by the long export, it has
no seam. A cycle longer than ten minutes gets a sound of an exact fraction of it, repeated on its own row.
"""
from __future__ import annotations

import math
import subprocess
import uuid

import numpy as np

import store

RATE = 44100
LONGEST = 600.0          # seconds of sound made at once; a longer cycle repeats it a whole number of times
FRAME = 8192             # the noise is shaped in overlapping frames of this many samples
KINDS = {'fire': 'Камін', 'rain': 'Дощ', 'wind': 'Вітер', 'waves': 'Хвилі'}
VOLUME = 0.6             # under the music
# the fire comes as two rows, its crackles and its noise, each with its own volume (user, 4 December 2026: «шум каміна
# і шум окремо зроби щоб можна було регулювати тому що як був шум перед цим мені теж подобався»). The noise is the
# roar and hiss as they were before 3 December; it starts this much quieter, the balance the author asked for that day
# («трохи багато шуму»), and its row at the crackles' level gives the earlier sound back.
NOISE_START = 0.2


def _wrap_add(target, at, values, combine=np.add):
    """Add (or combine) values into a looping buffer from position at, the part past the end going to the start."""
    n = target.shape[-1]
    at %= n
    head = min(len(values), n - at)
    if combine is np.add:
        target[..., at:at + head] += values[:head]
        if head < len(values):
            target[..., :len(values) - head] += values[head:]
    else:
        target[at:at + head] = combine(target[at:at + head], values[:head])
        if head < len(values):
            target[:len(values) - head] = combine(target[:len(values) - head], values[head:])


def _spectrum(kind: str, size: int, band: tuple[float, float], tilt: float) -> np.ndarray:
    """A gain per FFT bin: a band with soft edges and a 1/f^tilt slope."""
    f = np.fft.rfftfreq(size, 1 / RATE)
    f[0] = 1
    low, high = band
    gain = f ** (-tilt / 2)
    gain *= 1 / (1 + (low / f) ** 4)
    gain *= 1 / (1 + (f / high) ** 4)
    return gain / np.sqrt(np.mean(gain ** 2))


def _noise(n: int, rng, gain: np.ndarray) -> np.ndarray:
    """Coloured noise of n samples that loops: sine-windowed frames overlap by half, placed around a circle."""
    out = np.zeros(n, np.float32)
    count = max(2, math.ceil(n / (FRAME // 2)))
    window = np.sin(np.pi * (np.arange(FRAME) + .5) / FRAME).astype(np.float32)
    for k in range(count):
        spec = (rng.standard_normal(len(gain)) + 1j * rng.standard_normal(len(gain))) * gain
        frame = np.fft.irfft(spec, FRAME).astype(np.float32) * window
        at = round(k * n / count)
        _wrap_add(out, at, frame)
    return out / (np.std(out) + 1e-9)


def _swell(n: int, rng, every: float, low: float, high: float) -> np.ndarray:
    """A slow random curve between low and high, one point about every `every` seconds, looping."""
    points = max(3, round(n / RATE / every))
    values = rng.uniform(low, high, points)
    t = np.linspace(0, points, n, endpoint=False)
    i = np.floor(t).astype(int)
    frac = t - i
    smooth = (1 - np.cos(np.pi * frac)) / 2
    return (values[i % points] * (1 - smooth) + values[(i + 1) % points] * smooth).astype(np.float32)


def _events(out: np.ndarray, rng, rate: np.ndarray, length: tuple[float, float], loud: tuple[float, float],
            tone: float, pan: float) -> None:
    """Short decaying bursts (crackles, drops) at random times whose density follows `rate` per second."""
    n = out.shape[1]
    expected = float(np.mean(rate)) * n / RATE
    count = rng.poisson(expected)
    if not count:
        return
    curve = np.cumsum(rate, dtype=np.float64)   # times drawn by the density: denser where the rate is higher
    times = np.searchsorted(curve, rng.uniform(0, curve[-1], count))
    for at in times:
        size = int(RATE * rng.uniform(*length))
        burst = rng.standard_normal(size).astype(np.float32)
        if tone > 0:                     # a brighter click: the difference of noise pushes energy up
            burst = np.diff(burst, prepend=0) * tone + burst * (1 - tone)
        burst *= np.exp(-np.arange(size) / (size / 5)).astype(np.float32)
        burst *= math.exp(rng.uniform(*np.log(loud)))
        side = rng.uniform(-pan, pan)
        _wrap_add(out[0], at, burst * (1 - side))
        _wrap_add(out[1], at, burst * (1 + side))


def render(kind: str, seconds: float, seed: int | None = None, stems: bool = False):
    """Stereo float32 [2, n] of the sound, peak about -3 dB. With stems the fire comes as {'crackle', 'noise'}, each
    with its own peak about -3 dB, and the noise row's volume beside the crackles' that gives the full earlier mix
    (`noise_volume`, a multiple of the crackles' volume)."""
    if kind not in KINDS:
        raise store.StudioError('Невідомий звук.')
    rng = np.random.default_rng(seed)
    n = int(round(seconds * RATE))
    out = np.zeros((2, n), np.float32)

    def bed(band, tilt, level, swell, into=None):
        target = out if into is None else into
        for ch in range(2):          # each side its own noise, the same swell: wide but steady
            target[ch] += _noise(n, rng, _spectrum(kind, FRAME, band, tilt)) * level * swell

    if kind == 'fire':
        body = _swell(n, rng, 2.5, .55, 1.0)
        noise = np.zeros((2, n), np.float32)
        bed((40, 600), 1.6, .30, body, noise)              # the low roar of burning wood
        bed((1500, 9000), .4, .025, body, noise)           # a faint hiss
        _events(out, rng, _swell(n, rng, 1.2, 2, 14) * body, (.002, .012), (.08, .5), .7, .6)   # crackles
        _events(out, rng, _swell(n, rng, 6, .05, .35), (.015, .05), (.25, .8), .2, .4)           # pops of a log
        if stems:
            crackle_peak = max(1e-6, float(np.max(np.abs(out))))
            noise_peak = max(1e-6, float(np.max(np.abs(noise))))
            return {'crackle': out * (.7 / crackle_peak), 'noise': noise * (.7 / noise_peak),
                    'noise_volume': noise_peak / crackle_peak}
        out += noise * NOISE_START
    elif kind == 'rain':
        body = _swell(n, rng, 8, .8, 1.0)
        bed((400, 9000), .8, .22, body)
        bed((60, 400), 1.5, .08, body)
        _events(out, rng, _swell(n, rng, 3, 25, 60), (.001, .004), (.03, .2), .8, .9)            # drops
    elif kind == 'wind':
        gust = _swell(n, rng, 4, .15, 1.0)
        bed((60, 500), 1.4, .40, gust)
        bed((300, 1800), .6, .18, gust ** 2)
    else:  # waves
        wave = np.zeros(n, np.float32)
        at = 0
        while at < n:                                       # each wave rises, breaks and draws back
            size = int(RATE * rng.uniform(7, 12))
            t = np.arange(size) / size
            shape = (np.sin(np.pi * np.clip(t * 1.6, 0, 1)) ** 2 * (1 - t) ** .6 + .12).astype(np.float32)
            _wrap_add(wave, at, shape * rng.uniform(.6, 1.0), np.maximum)
            at += int(size * rng.uniform(.75, .95))
        bed((80, 900), 1.3, .30, wave)
        bed((700, 7000), .5, .16, wave ** 1.5)
    if stems:
        return {'sound': out / (max(1e-6, float(np.max(np.abs(out)))) / 0.7)}
    out /= max(1e-6, float(np.max(np.abs(out)))) / 0.7
    return out


def cycle_seconds(project: dict) -> float:
    """How long the stream's cycle is: the end of its music, else of its video, else ten minutes."""
    ends = {'audio': 0.0, 'other': 0.0}
    for layer in project.get('tracks', []):
        for clip in layer.get('clips', []):
            end = float(clip.get('start', 0)) + float(clip.get('duration', 0))
            key = 'audio' if clip.get('kind') == 'audio' else 'other'
            ends[key] = max(ends[key], end)
    return ends['audio'] or ends['other'] or LONGEST


def generate(pid: str, kind: str, layer_id: str) -> dict:
    """Make a new random sound for the stream's cycle and put it on the empty sound row."""
    project = store.load_project(pid)
    layer = next((l for l in project.get('tracks', []) if l.get('id') == layer_id), None)
    if layer is None:
        raise store.StudioError('Доріжка більше недоступна.')
    if layer.get('clips'):
        raise store.StudioError('Доріжка вже містить звук. Додайте новий звуковий шар.')
    cycle = cycle_seconds(project)
    parts = max(1, math.ceil(cycle / LONGEST - 1e-9))
    seconds = cycle / parts
    sound = render(kind, seconds, stems=True)
    if kind != 'fire':
        asset = _place(pid, layer_id, sound['sound'], KINDS[kind], VOLUME, seconds, parts, cycle)
        return {'asset_id': asset, 'seconds': round(seconds, 3), 'repeats': parts, 'kind': kind}
    crackle = _place(pid, layer_id, sound['crackle'], 'Камін · тріск', VOLUME, seconds, parts, cycle)
    # the noise on its own row right under the crackles
    project = store.load_project(pid)
    index = next(i for i, l in enumerate(project['tracks']) if l['id'] == layer_id)
    store.apply_action(pid, 'add_layer', {'name': 'Камін · шум', 'to_index': index})
    project = store.load_project(pid)
    noise_layer = project['tracks'][index]['id']
    full = sound['noise_volume'] * VOLUME
    noise = _place(pid, noise_layer, sound['noise'], 'Камін · шум', round(min(1.5, full * NOISE_START), 3), seconds, parts, cycle)
    return {'asset_id': crackle, 'noise_asset_id': noise, 'noise_layer_id': noise_layer, 'seconds': round(seconds, 3),
            'repeats': parts, 'kind': kind, 'noise_volume_as_before': round(min(1.5, full), 3)}


def _place(pid: str, layer_id: str, sound: np.ndarray, title: str, volume: float, seconds: float, parts: int,
           cycle: float) -> str:
    """The sound as a FLAC asset on its row from 0, repeated over the cycle when it is a fraction of it."""
    project = store.load_project(pid)
    work = store.project_dir(pid) / 'work'
    work.mkdir(parents=True, exist_ok=True)
    output = work / f'{title} {uuid.uuid4().hex[:6]}.flac'
    pcm = (np.clip(sound.T, -1, 1) * 32767).astype('<i2').tobytes()
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-y', '-f', 's16le', '-ar', str(RATE), '-ac', '2', '-i', 'pipe:0',
                    '-c:a', 'flac', '-sample_fmt', 's16', str(output)], input=pcm, check=True)
    try:
        asset = store.import_asset_file(project, output, 'stream-ambience')
    finally:
        output.unlink(missing_ok=True)
    store.apply_action(pid, 'add_clip', {'layer_id': layer_id, 'kind': 'audio', 'asset_id': asset['id'], 'start': 0,
                                         'duration': round(seconds, 3), 'volume': volume, 'title': title})
    if parts > 1:
        clip = store.load_project(pid)
        clip = next(c for l in clip['tracks'] if l['id'] == layer_id for c in l['clips'])
        store.apply_action(pid, 'repeat_clip', {'clip_id': clip['id'], 'asset_id': asset['id'],
                                                'period': round(seconds, 3), 'duration': round(cycle, 3)})
    return asset['id']

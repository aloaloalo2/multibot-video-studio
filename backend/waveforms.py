"""Real PCM peak envelopes for the local timeline, cached by source fingerprint."""
import array
import hashlib
import sys
import json
import math
import subprocess
import tempfile
import wave
from pathlib import Path
import workspace_paths

def minmax(block):
    """The lowest and highest 16-bit sample of a little-endian PCM block (audioop is gone since Python 3.13)."""
    samples=array.array('h');samples.frombytes(block[:len(block)//2*2])
    if sys.byteorder!='little':samples.byteswap()
    return (min(samples),max(samples)) if samples else (0,0)

PER_SECOND=1000

def _key(source, bins):
    stat=source.stat()
    # the path as the data folder names it: a move of the folder keeps every waveform (5 December 2026)
    return hashlib.sha256((workspace_paths.stable(source)+str(stat.st_size)+str(stat.st_mtime_ns)+str(bins)).encode()).hexdigest()


def peaks_file(source, cache_dir, bins=8000):
    """(the cached JSON file, its key): the server sends its bytes as they are, with the key as ETag. A project opens
    with dozens of these at once and each used to parse and print its 150 KB again (3 December 2026: 20 at once took
    2.6 s and held the picture's own file behind them)."""
    source=Path(source);key=_key(source,bins)
    cache=Path(cache_dir)/('%s.json'%key)
    if not cache.exists():read_peaks(source,cache_dir,bins)
    return cache,key


def read_peaks(source, cache_dir, bins=8000):
    source=Path(source);stat=source.stat()
    key=_key(source,bins)
    cache=Path(cache_dir)/('%s.json'%key)
    if cache.exists():return json.loads(cache.read_text())
    with tempfile.TemporaryDirectory(prefix='studio-waveform-') as work:
        path=source
        try:
            audio=wave.open(str(path),'rb')
            if audio.getsampwidth()!=2:audio.close();raise wave.Error('Convert sample format')
        except (wave.Error,EOFError):
            path=Path(work)/'decoded.wav'
            try:
                subprocess.run(['ffmpeg','-v','error','-nostdin','-y','-i',str(source),'-vn','-ac','1','-ar','8000','-c:a','pcm_s16le',str(path)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=90)
            except (subprocess.CalledProcessError,subprocess.TimeoutExpired):
                # a damaged or unreadable file says so instead of «Внутрішня помилка студії» (17 November 2026 audit)
                import store
                raise store.StudioError('Не вдалося прочитати звук цього файлу для хвилі',422) from None
            audio=wave.open(str(path),'rb')
        with audio:
            # at most PER_SECOND points a second: a 4 s effect gave 8000 points of 6 samples each (130 KB a clip, 3 MB for the
            # effects of one episode) while the timeline draws at most two a pixel (25 November 2026)
            count=audio.getnframes();rate=audio.getframerate();size=max(1,math.ceil(count/bins),math.ceil(rate/PER_SECOND));peaks=[]
            while True:
                block=audio.readframes(size)
                if not block:break
                low,high=minmax(block);peaks.append([round(low/32768,4),round(high/32768,4)])
            result=dict(duration=count/rate,peaks=peaks,samples_per_bin=size,sample_rate=rate,source_size=stat.st_size,source_mtime_ns=stat.st_mtime_ns)
    cache.parent.mkdir(parents=True,exist_ok=True)
    # Concurrent requests may finish in either order; each replacement is complete.
    temp=cache.with_suffix('.tmp-'+str(__import__('uuid').uuid4().hex));temp.write_text(json.dumps(result));temp.replace(cache)
    return result

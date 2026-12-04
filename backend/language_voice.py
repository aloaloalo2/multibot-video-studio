"""Speaking a translation: provider voices and clones, samples and their prices, the synced and whole narration and its local refit. Moved out of languages.py (4 December 2026).

Import it through ``languages``, which re-exports every name here; facade names are reached as ``languages.NAME`` so tests
and callers that patch ``languages`` keep working."""
from __future__ import annotations

import hashlib
import functools
import json
import math
import re
import shutil
import tempfile
import time
import uuid
from pathlib import Path

import dubbing_fit
import language_defaults
import language_quality
import eleven_api
import heygen_voice
import eleven_voices
import voice_cache
import narration_pacing
import narration_audio
import narration_profile
import numeric_comparison
import translation_recovery
import store

import languages


# A saved Fish voice model sounds better than the example sent inline with every request (Fish's docs; user,
# 2 November 2026: «а по апі хіба не можна скопіювати норм голос?… поповнив»). It needs API credit: a free account may
# create none («model creation limit reached (0/0)»). The model is made once per example and kept in the example's own
# meta file, so a channel's example serves every episode with one model; when Fish refuses, the inline example stands
# and the attempt waits FISH_RETRY seconds.
FISH_RETRY = 600


def fish_model(example: dict) -> str | None:
    if example.get("fish_model"):
        return example["fish_model"]
    meta_path = example["meta"]
    meta = store.read_json(meta_path, {}) or {}
    if meta.get("fish_refused_stamp") == example["stamp"] and time.time() - float(meta.get("fish_refused_at") or 0) < languages.FISH_RETRY:
        return None
    try:
        body, mime = languages.multipart({"title": f"VideoKey · {example['path'].stem}"[:90], "type": "tts", "visibility": "private",
                                "train_mode": "fast", "enhance_audio_quality": "true", "texts": example["text"]},
                               [("voices", example["path"], "audio/mpeg")])
        raw = languages.request(languages.FISH + "/model", body, {"Authorization": "Bearer " + languages.key("fishaudio"), "Content-Type": mime},
                      "Fish Audio (модель голосу)")
        found = json.loads(raw).get("_id") or json.loads(raw).get("id")
    except (RuntimeError, ValueError, OSError):
        found = None
    if found:
        meta.update(fish_model=found, fish_stamp=example["stamp"])
        meta.pop("fish_refused_at", None)
    else:
        meta.update(fish_refused_at=time.time(), fish_refused_stamp=example["stamp"])
    try:
        store.atomic_json(meta_path, meta)
    except OSError:
        pass
    return found


def announce_model(pid: str, provider: str, code: str, job: dict) -> None:
    """Making a Fish model takes longer than a sample: the line says so, and a cancel waits for Fish's answer."""
    example = languages.voice_for(pid, code) if provider == "fishaudio" and not languages.remote_voice_ids(pid,code).get(provider) else None
    if example and not example.get("fish_model"):
        meta = store.read_json(example["meta"], {}) or {}
        if not (meta.get("fish_refused_stamp") == example["stamp"] and time.time() - float(meta.get("fish_refused_at") or 0) < languages.FISH_RETRY):
            languages.progress(pid, job, 5, "Створюємо модель голосу у Fish, один раз для цього прикладу (до кількох хвилин)")


def eleven_voice_metadata(project: dict, code: str, ordinal: int = 1) -> dict:
    channel=store.get_channel_folder(project['channel_id']).name
    label=languages.lang_name(code).capitalize()
    return {'name':f'{channel} · {label}'+(f' · зразок {ordinal}' if ordinal>1 else ''),
            'description':f'VideoKey Studio. Канал: {channel}. Мова озвучення: {label} ({code}).',
            'labels':{'language':code}}


def remote_voice_ids(pid,code):
    if not code:return {}
    data=languages.load_state(pid);item=(data.get('languages') or {}).get(code) or {}
    if item.get('use_original_voice') or languages.own_voice(pid,code):return {}
    if 'voice_ids' in item:return item['voice_ids'] or {}
    try:return language_defaults.remote_ids(languages.project_for(pid)['channel_id'],code)
    except store.StudioError:return {}


def heygen_models():
    return [{'id':model,'name':name,'per_char':heygen_voice.RATES[model]} for model,name in heygen_voice.MODELS.items()]


def translation_heygen_voice(cid,code,model,remote,example):
    if not remote:
        if model=='starfish':raise store.StudioError('Введіть ID сумісного голосу Starfish')
        if not example:raise store.StudioError(languages.NO_VOICE)
        from channel_voice_lab import heygen_reference_id
        remote=heygen_reference_id(cid,code,example['path'],voice_cache.file_hash(example['path']))
    return {'heygen_voice_id':remote,'heygen_model':model,'language':code}


def voice_id(pid: str, provider: str, code: str | None = None):
    """Resolve an explicitly saved service ID or the language's existing reference."""
    ids=languages.remote_voice_ids(pid,code);remote=ids.get(provider)
    if provider=='heygen':
        remote=languages.narration_settings(pid,code).get('heygen_voice_id') or remote
        example=None if remote or ids else languages.voice_for(pid,code)
        return languages.translation_heygen_voice(store.load_project(pid)['channel_id'],code,languages.provider_engine(pid,provider,code),remote,example)
    if remote:
        if provider=='fishaudio':return {'model_id':remote,'engine':languages.fish_engine(pid,code),'style':languages.fish_style(pid,code),'language':code}
        return {'id':remote,'engine':languages.eleven_engine(pid,code),'language':code}
    if ids:raise RuntimeError('Для вибраного сервісу ще немає ID збереженого голосу')
    example = languages.voice_for(pid, code)
    if not example:
        raise RuntimeError(languages.NO_VOICE)
    if provider == "fishaudio":
        return {"audio": example["path"].read_bytes(), "text": example["text"], "engine": languages.fish_engine(pid,code), "style": languages.fish_style(pid,code), "language": code,
                "model_id": languages.fish_model(example)}
    slot = f"elevenlabs-{code}-{example['from']}-{example['stamp']}"
    known = (languages.load_state(pid).get("clones") or {}).get(slot)
    if not known and example.get("from")=="defaults":
        known=language_defaults.saved_clone(store.load_project(pid)["channel_id"],code)
    project = store.load_project(pid)
    secret=languages.key(provider)
    def create(ordinal):
        meta=languages.eleven_voice_metadata(project,code,ordinal)
        with tempfile.TemporaryDirectory(prefix='eleven-upload-',dir=example['path'].parent) as temporary:
            parts=eleven_voices.clone_files(example['path'],Path(temporary))
            body,mime=languages.multipart({'name':meta['name'][:90],'description':meta['description'],
                                 'labels':json.dumps(meta['labels']),'remove_background_noise':'false'},
                                [('files',path,'audio/mpeg') for path in parts])
            raw=languages.request(languages.ELEVEN+'/voices/add',body,{'xi-api-key':secret,'Content-Type':mime},'ElevenLabs (клон голосу)')
        return json.loads(raw).get('voice_id')
    found=eleven_voices.resolve(secret,project['channel_id'],code,example['path'].read_bytes(),known,create)
    languages.update(pid, lambda data: data.setdefault("clones", {}).__setitem__(slot, found))
    return {"id": found, "engine": languages.eleven_engine(pid,code), "language": code}


def speak(provider: str, voice: str, text: str, target: Path, before: str = "", after: str = "", speed: float = 1.0) -> float | None:
    if isinstance(voice, dict) and voice.get('language'):
        language_quality.require(voice['language'], text)
    if provider=='heygen':
        target.write_bytes(heygen_voice.synthesize({**voice,'text':text}))
        return None
    if provider == "elevenlabs":
        ref = voice if isinstance(voice, dict) else {"id": voice, "engine": languages.ELEVEN_MODEL}
        model = ref["engine"]
        limit = (eleven_api.model(model) or {}).get("max_chars", 1800)
        if len(text) > limit:
            import textwrap
            pieces = textwrap.wrap(text, width=limit, break_long_words=True, break_on_hyphens=False)
            with tempfile.TemporaryDirectory(dir=target.parent) as folder:
                folder = Path(folder)
                receipts = []
                for number, piece in enumerate(pieces):
                    receipts.append(languages.speak(provider, ref, piece, folder / f"{number}.mp3", pieces[number - 1] if number else before,
                          pieces[number + 1] if number + 1 < len(pieces) else after, speed=speed))
                listing = folder / "list.txt"
                listing.write_text("".join(f"file '{n}.mp3'\n" for n in range(len(pieces))), encoding="utf-8")
                languages.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "concat", "-safe", "0", "-i", str(listing),
                     "-c:a", "copy", str(target)], "склеїти зразок ElevenLabs")
            return sum(receipts) if all(eleven_api.finite_number(x) and x >= 0 for x in receipts) else None
        if model in ("eleven_v4_turbo", "eleven_v3_conversational"):
            audio = eleven_api.streamed_dialogue(languages.key(provider), ref["id"], text, model)
        else:
            voice_settings = eleven_api.settings(model)
            dialogue = model.startswith(("eleven_v3", "eleven_v4"))
            if not dialogue and speed > 1.001:
                voice_settings["speed"] = round(min(speed, 1.2), 2)
            payload = ({"inputs": [{"text": text, "voice_id": ref["id"]}], "model_id": model, "settings": voice_settings}
                       if dialogue else {"text": text, "model_id": model, "voice_settings": voice_settings})
            if ref.get("language") and model != "eleven_multilingual_v2":
                payload["language_code"] = ref["language"]
            if before:
                payload["previous_text"] = before[-100:] if dialogue else before[-500:]
            if after:
                payload["future_text" if dialogue else "next_text"] = after[:100] if dialogue else after[:300]
            endpoint = "/text-to-dialogue/stream" if dialogue else f"/text-to-speech/{ref['id']}"
            audio = languages.request(f"{languages.ELEVEN}{endpoint}?output_format=mp3_44100_128", json.dumps(payload, ensure_ascii=False).encode(),
                            {"xi-api-key": languages.key(provider), "Content-Type": "application/json", "Accept": "audio/mpeg"}, "ElevenLabs")
    else:
        ref = voice if isinstance(voice, dict) else {}
        default_style = languages.FISH_ENGINE_STYLES.get(ref.get("engine"), languages.FISH_STYLE)
        style = languages.FISH_STYLES.get(ref.get("style") or default_style, languages.FISH_STYLES[default_style])
        voice_from = {"reference_id": ref["model_id"]} if ref.get("model_id") else {"references": [{"audio": ref["audio"], "text": ref["text"]}]}
        payload = {"text": text, **voice_from, "format": "mp3", "mp3_bitrate": 192,
                   "normalize": True, "latency": "normal", "chunk_length": 200,
                   "temperature": style["temperature"], "top_p": style["top_p"],
                   **({"prosody": {"speed": round(speed, 2), "volume": 0}} if speed > 1.001 else {})}
        audio = languages.request(languages.FISH + "/v1/tts", languages.msgpack(payload),
                        {"Authorization": "Bearer " + languages.key(provider), "Content-Type": "application/msgpack",
                         "model": ref.get("engine") or languages.FISH_ENGINE}, "Fish Audio")
    if len(audio) < 1000:
        raise RuntimeError("Сервіс озвучки повернув порожній звук")
    target.write_bytes(audio)
    return getattr(audio, 'credits', None)


def msgpack(value) -> bytes:
    """MessagePack of dicts, lists, strings, bytes, numbers, booleans and None: what Fish's inline references need."""
    import struct
    if value is None:
        return b"\xc0"
    if value is True or value is False:
        return b"\xc3" if value else b"\xc2"
    if isinstance(value, int):
        if 0 <= value < 128:
            return bytes([value])
        return b"\xd3" + struct.pack(">q", value)
    if isinstance(value, float):
        return b"\xcb" + struct.pack(">d", value)
    if isinstance(value, str):
        raw = value.encode("utf-8")
        size = len(raw)
        head = bytes([0xa0 | size]) if size < 32 else b"\xd9" + bytes([size]) if size < 256 else b"\xda" + struct.pack(">H", size) if size < 65536 else b"\xdb" + struct.pack(">I", size)
        return head + raw
    if isinstance(value, (bytes, bytearray)):
        size = len(value)
        head = b"\xc4" + bytes([size]) if size < 256 else b"\xc5" + struct.pack(">H", size) if size < 65536 else b"\xc6" + struct.pack(">I", size)
        return head + bytes(value)
    if isinstance(value, (list, tuple)):
        head = bytes([0x90 | len(value)]) if len(value) < 16 else b"\xdc" + struct.pack(">H", len(value))
        return head + b"".join(languages.msgpack(item) for item in value)
    if isinstance(value, dict):
        head = bytes([0x80 | len(value)]) if len(value) < 16 else b"\xde" + struct.pack(">H", len(value))
        return head + b"".join(languages.msgpack(str(k)) + languages.msgpack(v) for k, v in value.items())
    raise TypeError(f"msgpack: {type(value).__name__}")


def sample_text_at(text: str, size: int) -> str:
    out = ""
    for sentence in re.split(r"(?<=[.!?…])\s+", text.strip()):
        if out and len(out) + len(sentence) > size:
            break
        out = (out + " " + sentence).strip()
    return out


def heygen_cache_reference(pid,code):
    remote=languages.narration_settings(pid,code).get('heygen_voice_id') or languages.remote_voice_ids(pid,code).get('heygen')
    if remote:return {'reference_id':remote}
    example=languages.voice_for(pid,code)
    return {'reference':voice_cache.file_hash(example['path']) if example else None}


def voice_key(pid: str, provider: str, code: str | None = None) -> str:
    """Which voice a sample was made with: the provider (and Fish's engine) and the example it was cloned from, so a
    new example or engine never plays an older one's sample."""
    if provider=='heygen':
        reference=json.dumps(languages.heygen_cache_reference(pid,code),sort_keys=True).encode()
        return 'heygen-'+languages.provider_engine(pid,provider,code)+'-'+hashlib.sha256(reference).hexdigest()[:24]
    remote=languages.remote_voice_ids(pid,code).get(provider)
    if remote:return provider+'-'+languages.provider_engine(pid,provider,code)+'-remote-'+remote+('-'+languages.fish_style(pid,code) if provider=='fishaudio' else '')
    example = languages.voice_for(pid, code)
    tail = f"-{example['from']}{example['stamp']}{'m' if provider == 'fishaudio' and example.get('fish_model') else ''}" if example else ""
    return (f"fishaudio-{languages.fish_engine(pid,code)}-{languages.fish_style(pid,code)}" if provider == "fishaudio" else f"elevenlabs-{languages.eleven_engine(pid,code)}") + tail


def voice_cache_context(pid: str, code: str, provider: str) -> tuple[dict,set[str]]:
    if provider=='heygen':
        return {'version':1,'provider':provider,'language':code,'engine':languages.provider_engine(pid,provider,code),**languages.heygen_cache_reference(pid,code)},set()
    remote=languages.remote_voice_ids(pid,code).get(provider)
    if remote:
        engine=languages.provider_engine(pid,provider,code)
        return {'version':1,'provider':provider,'language':code,'engine':engine,'reference_id':remote,
                'settings':eleven_api.settings(engine) if provider=='elevenlabs' else languages.FISH_STYLES[languages.fish_style(pid,code)]},{languages.voice_key(pid,provider,code)}
    example=languages.voice_for(pid,code)
    engine=languages.provider_engine(pid,provider,code)
    audio_hash=voice_cache.file_hash(example['path']) if example else None
    identity={'version':1,'provider':provider,'language':code,'engine':engine,'reference':audio_hash,
              'settings':eleven_api.settings(engine) if provider=='elevenlabs' else languages.FISH_STYLES[languages.fish_style(pid,code)]}
    if provider=='fishaudio' and example:
        identity.update(reference_text=example['text'])
    aliases={languages.voice_key(pid,provider,code)}
    if provider=='elevenlabs' and example:
        # A copied reference keeps the same clone even when its filesystem timestamp changes.
        project=languages.project_for(pid)
        try:account=hashlib.sha256(languages.key(provider).encode()).hexdigest()
        except RuntimeError:account=None
        registry=store.read_json(store.DATA_ROOT/'voice-clones/elevenlabs.json',{}) or {}
        ids={v['voice_id'] for v in (registry.get('voices') or {}).values()
             if v.get('account')==account and account and v.get('channel_id')==project['channel_id']
             and v.get('language')==code and v.get('audio_sha256')==audio_hash}
        prefix=f'elevenlabs-{code}-'
        for slot,remote in (languages.load_state(pid).get('clones') or {}).items():
            if remote in ids and slot.startswith(prefix):
                origin,_,stamp=slot[len(prefix):].rpartition('-')
                if stamp.isdigit():aliases.add(f'elevenlabs-{engine}-{origin}{stamp}')
    return identity,aliases


def drop_samples(work: Path) -> None:
    """Samples of an older text (a new translation, the author's edit) are of words no longer there."""
    for path in [*work.glob("sample-*.mp3"), work / "sample.mp3"]:
        path.unlink(missing_ok=True)


SAMPLE_SENTENCES = (3, 5, 10, 20)


@functools.lru_cache(maxsize=128)
def sample_text(text: str, sentences: int | None = None) -> str:
    """The sample's words: the first `sentences` sentences when the author chose how many (user, 2 November 2026: «тест
    вибирати, скільки речень тестити»), else about a minute of them."""
    if sentences:
        found = [part.strip() for part in re.split(r"(?<=[.!?…])\s+|\n+", text.strip()) if part.strip()]
        return " ".join(found[:sentences])
    return languages.sample_text_at(text, languages.SAMPLE_CHARS)[: languages.SAMPLE_CHARS * 2]


def sample_pieces(pid: str, code: str, text: str, sentences: int | None, cached: dict | None = None) -> list[str]:
    """Use the same paid units as full narration, without buying beyond the chosen sample."""
    remaining=languages.sample_text(text,sentences)
    units=languages.line_texts(pid,code) if languages.synced_segments(pid,code) else languages.chunks(text,languages.VOICE_CHUNK)
    pieces=[]
    for unit in units:
        if not remaining:
            break
        if remaining.startswith(unit):
            pieces.append(unit)
            remaining=remaining[len(unit):].lstrip()
        elif unit.startswith(remaining):
            # Finish an already-paid phrase rather than buy its prefix again.
            # Keep the real spoken words and report the resulting sentence count.
            # A new paid take still stops at the requested sample boundary.
            pieces.append(unit if cached and unit in cached and remaining not in cached else remaining)
            remaining=''
        else:
            return [languages.sample_text(text,sentences)]
    return pieces if not remaining else [languages.sample_text(text,sentences)]


def sample_options(pid: str, code: str, provider: str, text: str) -> dict:
    identity,aliases=languages.voice_cache_context(pid,code,provider)
    cached=voice_cache.candidates(languages.work_dir(pid,code),identity,aliases)
    engine=languages.provider_engine(pid,provider,code)
    estimate_price=languages.fixed_price(provider,engine)
    result={}
    for count in languages.SAMPLE_SENTENCES:
        pieces=languages.sample_pieces(pid,code,text,count,cached)
        costs=[estimate_price(piece) for piece in dict.fromkeys(pieces) if piece not in cached]
        result[str(count)]={'price':round(sum(costs),6 if provider=='heygen' else 2) if all(cost is not None for cost in costs) else None,
                            'sentences':languages.sample_sentence_count(pieces)}
    return result


def sample_prices(pid: str, code: str, provider: str, text: str) -> dict:
    return {count:option['price'] for count,option in languages.sample_options(pid,code,provider,text).items()}


def sample_sentence_count(pieces: list[str]) -> int:
    return sum(len([part for part in re.split(r"(?<=[.!?…])\s+|\n+",piece.strip()) if part.strip()]) for piece in pieces)


def record_voice_cost(job: dict, requests: list[dict]) -> None:
    """Keep an estimate distinct from complete, per-request provider receipts."""
    estimates = [item.get('estimated_cost') for item in requests]
    precision=6 if job.get('provider')=='heygen' else 2
    estimated = round(sum(estimates), precision) if all(eleven_api.finite_number(x) and x >= 0 for x in estimates) else None
    receipts = [item.get('actual_cost') for item in requests]
    confirmed = all(item.get('status') == 'complete' and eleven_api.finite_number(value) and value >= 0
                    for item, value in zip(requests, receipts))
    actual = round(sum(receipts), 2) if confirmed else None
    job.update(estimated_cost=estimated, actual_cost=actual, cost=actual if confirmed else estimated,
               cost_estimated=not confirmed, takes=len(requests))
    pid=str(job.get('key') or '').split('|')[0]
    if requests and job.get('provider') in ('elevenlabs','heygen') and re.fullmatch(r'[0-9a-f]{24}',pid):
        import project_costs
        entry=requests[-1]
        known=entry.get('status')=='complete' and eleven_api.finite_number(entry.get('actual_cost'))
        project_costs.record_at(store.project_dir(pid),job['provider'],entry.get('actual_cost') if known else entry.get('estimated_cost'),
                                identity=entry.get('receipt_id') or str(entry.get('started_at')), category='voice', estimated=not known)


def voice_cost_metadata(job: dict) -> dict:
    return {'estimated_cost': job.get('estimated_cost', job.get('cost')),
            'actual_cost': job.get('actual_cost'), 'cost_estimated': job.get('cost_estimated', True),
            'cost_unit': job.get('cost_unit', 'credits')}


def sample(pid: str, code: str, provider: str, job: dict) -> None:
    text=languages.read_text(pid,code)
    language_quality.require(code,text)
    work=languages.work_dir(pid,code)
    identity,aliases=languages.voice_cache_context(pid,code,provider)
    cached=voice_cache.candidates(work,identity,aliases)
    pieces=languages.sample_pieces(pid,code,text,job.get('sentences'),cached)
    if not pieces:raise RuntimeError('У зразку немає тексту для озвучення.')
    folder=work/'sample-parts'/str(time.time_ns())
    folder.mkdir(parents=True)
    store.atomic_json(folder/'request.json',{'identity':identity,'provider':provider,'texts':pieces})
    engine=languages.provider_engine(pid,provider,code)
    sample_price=languages.fixed_price(provider,engine)
    voice=None;requests=[];parts=[]
    job.update(cost=0,takes=0,reused=0,cost_estimated=True,cost_unit='credits' if provider=='elevenlabs' else 'usd')
    languages.record_voice_cost(job, requests)
    for number,piece in enumerate(pieces):
        languages.progress(pid,job,round(90*number/len(pieces)),f'Зразок: фраза {number+1} з {len(pieces)}')
        target=folder/f'{number:04d}.mp3'
        if piece in cached:
            shutil.copy2(cached[piece],target)
            job['reused']+=1
        else:
            if voice is None:
                languages.announce_model(pid,provider,code,job)
                voice=languages.voice_id(pid,provider,code)
            entry={'text':piece,'file':target.name,'status':'started','estimated_cost':sample_price(piece),
                   'receipt_id':uuid.uuid4().hex,'started_at':time.time()}
            requests.append(entry);store.atomic_json(folder/'requests.json',requests)
            try:
                entry['actual_cost'] = languages.speak(provider,voice,piece,target,pieces[number-1] if number else '',pieces[number+1] if number+1<len(pieces) else '')
                cached[piece]=voice_cache.remember(work,identity,piece,target)
                entry['status']='complete'
            except BaseException:
                entry['status']='uncertain'
                raise
            finally:
                store.atomic_json(folder/'requests.json',requests)
                languages.record_voice_cost(job, requests)
        parts.append(target)
        measured=narration_audio.inspect(target,work/'audio-measurements')
        narration_profile.remember(store.DATA_ROOT/'narration-profiles',identity,[(piece,measured)])
    languages.progress(pid,job,95,'Збираємо зразок із збережених фраз')
    staged=folder/'sample.mp3'
    if len(parts)==1:
        shutil.copy2(parts[0],staged)
    else:
        listing=folder/'list.txt'
        listing.write_text(''.join(f"file '{path.name}'\n" for path in parts),encoding='utf-8')
        languages.run(['ffmpeg','-v','error','-nostdin','-y','-f','concat','-safe','0','-i',str(listing),'-c:a','copy',str(staged)],'зібрати зразок')
    duration=store.media_duration(staged)
    if not duration:raise RuntimeError('Не вдалося зібрати зразок. Готові фрази збережено.')
    if languages.read_text(pid,code)!=text or languages.voice_cache_context(pid,code,provider)[0]!=identity:
        raise store.StudioError('Налаштування змінилися під час озвучення. Готові фрази збережено.',409)
    sample_key=languages.voice_key(pid,provider,code)
    staged.replace(work/f'sample-{sample_key}.mp3')
    def publish(data):
        item=data.setdefault('languages',{}).setdefault(code,{})
        item['sample_provider']=provider
        item.setdefault('samples',{})[sample_key]={'requested_sentences':job.get('sentences'),
            'sentences':languages.sample_sentence_count(pieces),'duration':duration,'made_at':time.time(), **languages.voice_cost_metadata(job)}
    languages.update(pid,publish)


def line_texts(pid: str, code: str) -> list[str]:
    return [line.strip() for line in languages.read_text(pid, code).splitlines() if line.strip()]


def archive_voice_parts(work: Path) -> None:
    """Retain the preceding audio, text, timings and paid takes before a new run."""
    existing = [work / name for name in ("voice.mp3", "text.txt", "segments.json", "parts") if (work / name).exists()]
    if not existing:
        return
    history = work / "voice-history" / str(time.time_ns())
    history.mkdir(parents=True)
    for path in existing:
        if path.is_dir():
            shutil.move(str(path), str(history / path.name))
        else:
            shutil.copy2(path, history / path.name)


def fixed_price(provider,engine):
    """Freeze the estimate for one run; catalogue refreshes cannot change it mid-job."""
    if provider=='heygen':return lambda text:languages.price(provider,text,engine)
    unit=languages.price(provider,'x'*1000,engine)
    rate=unit/1000 if unit is not None else None
    return lambda text:round(len(text.encode('utf-8') if languages.PROVIDERS[provider]['bytes'] else text)*rate,2) if rate is not None else None


def publish_synced_voice(staged: Path, target: Path, total: float) -> float:
    """Validate the encoded artifact before replacing an accepted narration file."""
    actual = store.media_duration(staged)
    if (not isinstance(actual, (int, float)) or isinstance(actual, bool)
            or not math.isfinite(actual) or actual <= 0):
        raise RuntimeError('Не вдалося перевірити тривалість готової озвучки. '
                           'Попередню озвучку й усі записи фраз збережено.')
    # 48 kHz MP3 uses 24 ms frames and encoder delay/padding. The tolerance also
    # accommodates millisecond-rounded silence boundaries, not missing speech.
    if not math.isfinite(total) or total <= 0 or abs(actual-total) > .1:
        raise RuntimeError(f'Тривалість готової озвучки ({actual:.3f} с) не відповідає ролику '
                           f'({total:.3f} с). Попередню озвучку й усі записи фраз збережено.')
    staged.replace(target)
    return float(actual)


def whole_synced(pid: str, code: str, provider: str, job: dict, segments: list[dict]) -> None:
    """One paid take per phrase, then bounded local fitting and balanced pauses."""
    project = store.load_project(pid)
    texts = languages.line_texts(pid, code)
    language_quality.require(code, texts)
    if len(texts) != len(segments):
        raise RuntimeError(f"У тексті має бути {len(segments)} рядків, по одному на фразу, а зараз {len(texts)}")
    total = languages.source(project)["duration"] or segments[-1]["end"]
    work = languages.work_dir(pid, code)
    parts_dir = work / "parts"
    identity,aliases=languages.voice_cache_context(pid,code,provider)
    cached=voice_cache.candidates(work,identity,aliases)
    # Persist eligible legacy takes before moving their old parts folder into history.
    cached={text:voice_cache.remember(work,identity,text,cached[text]) for text in dict.fromkeys(texts) if text in cached}
    prepared={}
    fastest_cached={}
    for n,(text,path) in enumerate(cached.items()):
        languages.progress(pid,job,0,f'Перевіряємо збережені фрази {n+1} з {len(cached)}')
        prepared[text]=narration_audio.inspect(path,work/'audio-measurements')
        fastest_cached[text]=narration_audio.fastest(path,work/'audio-measurements',prepared[text])['length']
    cached_lengths={text:item['length'] for text,item in prepared.items()}
    narration_profile.remember(store.DATA_ROOT/'narration-profiles',identity,list(prepared.items()))
    known={i:cached_lengths[text] for i,text in enumerate(texts) if text in cached_lengths}
    known={i:t for i,t in known.items() if t and t>0}
    if job.get('cache_only') and len(known)!=len(texts):
        raise store.StudioError('Для локального збирання бракує готових записів. Нових платних запитів не виконано.',409)
    def check_alignment():
        measured={i:fastest_cached[text] for i,text in enumerate(texts) if text in fastest_cached}
        report=narration_pacing.alignment_check(segments,measured,total)
        store.atomic_json(work/'alignment-preflight.json',report)
        if not report['within_limit']:
            job['pacing_review']=True
            job['alignment_forecast'] = report
    check_alignment()
    # Saved wording is final for every voice run, including older callers sending
    # preserve_text=False. Pacing warns; it never stops synthesis or rewrites text.
    narration_pacing.plan(texts,known,total,0,{i:prepared[text]['edge_silence']
                                            for i,text in enumerate(texts) if text in prepared})
    voice=None
    stamp=languages.made_with(pid,provider,code)
    job.update(cost=0,cost_unit='credits' if provider=='elevenlabs' else 'usd',takes=0,reused=0)
    languages.archive_voice_parts(work)
    parts_dir.mkdir(parents=True)
    manifest = []
    requests=[]
    languages.record_voice_cost(job, requests)
    engine=languages.provider_engine(pid,provider,code)
    take_price=languages.fixed_price(provider,engine)
    unit="credits" if provider=="elevenlabs" else "usd"
    def take(index: int, kind: str, words: str, target: Path, around: tuple, speed: float = 1.0) -> None:
        if job.get('cache_only'):
            raise RuntimeError('Локальне збирання не може запускати платну озвучку.')
        entry={"index":index,"kind":kind,"text":words,"chars":len(words),"file":target.name,
               "receipt_id":uuid.uuid4().hex,
               "estimated_cost":take_price(words),"cost_unit":unit,
               "started_at":time.time(),"status":"started","selected":False}
        requests.append(entry)
        store.atomic_json(parts_dir/"requests.json",requests)
        try:
            entry['actual_cost'] = languages.speak(provider,voice,words,target,*around,speed=speed)
            entry["status"]="complete"
        except BaseException:
            # A failed transport can still have been billed by the provider.
            entry["status"]="uncertain"
            raise
        finally:
            entry["finished_at"]=time.time()
            store.atomic_json(parts_dir/"requests.json",requests)
            languages.record_voice_cost(job, requests)
    store.atomic_json(parts_dir / "request.json", {"provider": provider, "voice_key": languages.voice_key(pid, provider, code),
                                                 "identity":identity,"segments": segments, "translations": texts})
    pieces, cursor, fastest, latest, shortened, quicker = [], 0.0, 1.0, 0.0, 0, 1.0
    timing_issues=[]
    texts = list(texts)
    def silence(seconds: float) -> None:
        import wave
        frames=round(seconds*48000)
        if frames <= 0:
            return
        path = parts_dir / f"{len(pieces):05d}-gap.wav"
        with wave.open(str(path),'wb') as audio:
            audio.setparams((1,2,48000,0,'NONE','not compressed'))
            audio.writeframes(b'\0\0'*frames)
        pieces.append(path)
    next_check=0
    for number, line in enumerate(segments):
        if number>=next_check:
            known.update({i:cached_lengths[value] for i,value in enumerate(texts)
                          if value in cached_lengths and cached_lengths[value]})
            forecast=narration_pacing.plan(texts,known,total,number,{i:prepared[text]['edge_silence']
                                                                  for i,text in enumerate(texts) if text in prepared})
            store.atomic_json(parts_dir/'pacing.json',forecast)
            next_check=number+(narration_pacing.BLOCK if forecast['seconds_per_character'] else narration_pacing.CALIBRATION)
            job['pacing_review'] = job.get('pacing_review',False) or forecast.get('requires_review', False)
        text=texts[number]
        stage='Збираємо збережену фразу' if job.get('cache_only') else 'Озвучуємо фразу'
        languages.progress(pid, job, round(90 * number / len(segments)), f"{stage} {number + 1} з {len(segments)}")
        spoken = parts_dir / f"{number:05d}.mp3"
        around = (texts[number - 1] if number else "", texts[number + 1] if number + 1 < len(texts) else "")
        reused=text in cached
        if reused:
            shutil.copy2(cached[text],spoken)
            job['reused']+=1
        else:
            if job.get('cache_only'):
                raise RuntimeError('Бракує готового запису. Локальне збирання зупинено без витрат кредитів.')
            # Record actual timing risk while completing the requested takes.
            check_alignment()
            if voice is None:
                languages.announce_model(pid,provider,code,job)
                voice=languages.voice_id(pid,provider,code)
            take(number,"original",text,spoken,around)
            cached[text]=voice_cache.remember(work,identity,text,spoken)
        start = float(line["start"])
        place = (float(segments[number + 1]["start"]) if number + 1 < len(segments) else max(total, float(line["end"]))) - start - 0.05
        trim=prepared.get(text) or narration_audio.inspect(spoken,work/'audio-measurements')
        prepared[text]=trim
        if text not in fastest_cached:
            fastest_cached[text]=narration_audio.fastest(spoken,work/'audio-measurements',trim)['length']
        narration_profile.remember(store.DATA_ROOT/'narration-profiles',identity,[(text,trim)])
        length=trim['length']
        known[number]=length
        cached_lengths[text]=length
        # Each phrase is paid once. Fit the saved take locally; never silently buy timing retries.
        speed = dubbing_fit.fit_speed(length, place, float(line["end"]) - start)
        fitted = parts_dir / f"{number:05d}-line.wav"
        filters = narration_audio.filters({'trim':trim},speed)
        languages.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(spoken), "-af", filters, "-ac", "1", "-c:a", "pcm_s16le", str(fitted)],
            "підігнати фразу")
        fitted_length=store.media_duration(fitted) or length/speed
        fastest = max(fastest, speed)
        manifest.append({"index": number, "file": spoken.name, "fitted": fitted.name, "text": text,
                         "reused":reused,"cache_key":voice_cache.take_key(identity,text),
                         "source": line["source"], "original_start": line["start"], "original_end": line["end"],
                         "start": start,"fitted_length":fitted_length,"length": length, "speed": speed,
                         "raw_length":trim['raw_length'],"trim":trim,
                         "edge_silence":dubbing_fit.measure_edges(fitted,speed)})
        store.atomic_json(parts_dir / "manifest.json", manifest)
        for entry in requests:
            if entry["index"]==number:entry["selected"]=entry["file"]==spoken.name
        store.atomic_json(parts_dir/"requests.json",requests)
    languages.progress(pid, job, 92, "Склеюємо й вирівнюємо гучність")
    for item,speed in zip(manifest,dubbing_fit.fitting_speeds(manifest,total,allow_review=True)):
        if abs(speed-item['speed'])<.0001:continue
        languages.run(['ffmpeg','-v','error','-nostdin','-y','-i',str(parts_dir/item['file']),
             '-af',narration_audio.filters(item,speed),'-ac','1','-c:a','pcm_s16le',str(parts_dir/item['fitted'])],
            f'збалансувати темп у межах {dubbing_fit.tempo_percent()}%')
        item.update(speed=speed,fitted_length=store.media_duration(parts_dir/item['fitted']),
                    edge_silence=dubbing_fit.measure_edges(parts_dir/item['fitted'],speed))
        fastest=max(fastest,speed)
    def render_measured(item,speed):
        languages.progress(pid,job,92,'Уточнюємо тривалість готових фраз без нових витрат')
        languages.run(['ffmpeg','-v','error','-nostdin','-y','-i',str(parts_dir/item['file']),
             '-af',narration_audio.filters(item,speed),'-ac','1','-c:a','pcm_s16le',str(parts_dir/item['fitted'])],
            f'уточнити фактичний темп у межах {dubbing_fit.tempo_percent()}%')
        item['edge_silence']=dubbing_fit.measure_edges(parts_dir/item['fitted'],speed)
        return store.media_duration(parts_dir/item['fitted'])
    manifest=dubbing_fit.fit_measured(manifest,total,render_measured,allow_review=True)
    fastest=max(item['speed'] for item in manifest)
    store.atomic_json(parts_dir/'manifest.json',manifest)
    manifest=dubbing_fit.centered_schedule(manifest,total,allow_review=True)
    for item in manifest:
        gap_seconds=max(0.,round((item['start']-cursor)*48000)/48000)
        silence(gap_seconds)
        item['start']=cursor+gap_seconds
        item['end']=item['start']+round(item['fitted_length']*48000)/48000
        pieces.append(parts_dir/item['fitted'])
        cursor=item['end']
        shift=item['start']-item['original_start']
        latest=max(latest,abs(shift))
        if abs(shift)>.3:
            timing_issues.append({'index':item['index'],'original_start':item['original_start'],'shift':round(shift,3)})
    store.atomic_json(parts_dir/'manifest.json',manifest)
    silence(total - cursor)
    listing = parts_dir / "list.txt"
    listing.write_text("".join(f"file '{path.name}'\n" for path in pieces), encoding="utf-8")
    joined = work / "joined.wav"
    languages.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c:a", "pcm_s16le", str(joined)],
        "склеїти фрази")
    out = work / "voice.mp3"
    staged = work / "voice-new.mp3"
    languages.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(joined), "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "48000",
         "-b:a", "192k", str(staged)], "звести звук")
    long_gaps = dubbing_fit.pause_report(staged)
    if languages.text_hash(pid,code)!=stamp['text_hash'] or languages.voice_cache_context(pid,code,provider)[0]!=identity:
        raise store.StudioError('Налаштування змінилися під час озвучення. Записи фраз збережено, готовий файл не замінено.',409)
    alignment=dubbing_fit.alignment_report(manifest)
    review_needed=not alignment['within_limit'] or cursor>total+.05
    job.update(timing_review=review_needed,alignment=alignment,overrun_seconds=round(max(0.,cursor-total),3))
    # Validate against the complete scheduled speech, including a review tail.
    # The original film duration stays separate and is never silently changed.
    final = languages.publish_synced_voice(staged, out, max(total,cursor))
    joined.unlink(missing_ok=True)
    def keep(data):
        data.setdefault("languages", {}).setdefault(code, {})["voice"] = {
            "provider": provider, "made_at": time.time(), "duration": final, "source_duration": total, "synced": True, **stamp,"identity":identity,
            "lines": len(segments), "fastest": round(fastest, 3), "latest": round(latest, 1), "shortened": shortened,
            "quicker": round(quicker, 2), "slowest": round(min(item["speed"] for item in manifest), 3),
            "long_gaps": long_gaps, "parts_saved": True,"timing_issues":timing_issues,
            "paid_timing_retries":False,"centered":True,
            "alignment":alignment, "timing_status":"review" if review_needed else "aligned",
            "adaptation_cost_usd":job.get('adaptation_cost_usd',0),
            "review":dubbing_fit.review_items(manifest),
            **languages.voice_cost_metadata(job),"takes":len(requests),"reused":job['reused'],
            "longer": round(max(0.0, cursor - total), 1)}
        published=data['languages'][code]['voice']
        store.atomic_json(work/'voice-timing.json',{'made_at':published['made_at'],
                          'text_hash':published.get('text_hash'),'phrases':manifest})
    languages.update(pid, keep)


def refit(pid: str, code: str, job: dict) -> None:
    """Repair timing from existing paid takes with no network or speech-service calls."""
    work=languages.work_dir(pid,code);parts=work/'parts'
    manifest=store.read_json(parts/'manifest.json',[]) or []
    language_quality.require(code, [str(item.get('text') or '') for item in manifest])
    data=languages.load_state(pid);previous=dict((data.get('languages',{}).get(code) or {}).get('voice') or {})
    if not manifest or not previous.get('synced'):
        raise store.StudioError('Збережених аудіофрагментів з таймінгами немає.',409)
    if any(not (parts/item['file']).is_file() for item in manifest):
        raise store.StudioError('Бракує збережених аудіофрагментів. Попередню озвучку залишено.',409)
    total=float(previous.get('source_duration') or 0)
    if total<=0:raise store.StudioError('Не збережено тривалість оригіналу.',409)
    backup=work/'recovery'/str(time.time_ns());backup.mkdir(parents=True)
    for path in (work/'voice.mp3',parts/'manifest.json',languages.state_path(pid)):
        if path.is_file():shutil.copy2(path,backup/path.name)
    languages.progress(pid,job,1,'Вирівнюємо збережені аудіофрагменти без витрат кредитів')
    with tempfile.TemporaryDirectory(prefix='refit-',dir=work) as directory:
        folder=Path(directory)
        # Shorten only generated inter-phrase padding before rejecting retained
        # speech. Source samples and native pauses stay intact; tempo stays bounded.
        for gap in (.05,.03,.01):
            try:
                report=dubbing_fit.rebuild(parts,manifest,folder/'centered.mp3',total,gap=gap,
                    progress=lambda n,count:languages.progress(pid,job,max(job.get('progress',0),round(85*n/count)),
                        f'{"Вирівнюємо фразу" if gap==.05 else "Коригуємо проміжки, фраза"} {n+1} з {count}'))
                break
            except dubbing_fit.AlignmentError:
                if gap==.01:raise
        staged=folder/'voice.mp3'
        languages.run(['ffmpeg','-v','error','-nostdin','-y','-i',str(folder/'centered.mp3'),'-af',
             'loudnorm=I=-16:TP=-1.5:LRA=11','-ar','48000','-b:a','192k',str(staged)],'вирівняти гучність')
        duration=store.media_duration(staged)
        if duration is None or abs(duration-total)>.1:
            raise RuntimeError('Тривалість не збігається з роликом. Попередню озвучку залишено.')
        gaps=dubbing_fit.pause_report(staged)
        dubbing_fit.require_valid_alignment(report['phrases'])
        languages.progress(pid,job,98,'Зберігаємо аудіо й позначки для перевірки')
        metadata={**previous,'made_at':time.time(),'duration':duration,'centered':True,'join_gap':report['join_gap'],
                  'latest':round(max(abs(x['start']-x['original_start']) for x in report['phrases']),1),
                  'fastest':round(max(x['speed'] for x in report['phrases']),3),
                  'slowest':round(min(x['speed'] for x in report['phrases']),3),
                  'timing_issues':[{'index':x['index'],'original_start':x['original_start'],
                                    'shift':round(x['start']-x['original_start'],3)} for x in report['phrases']
                                   if abs(x['start']-x['original_start'])>.3],
                  'alignment':dubbing_fit.alignment_report(report['phrases']),
                  'long_gaps':gaps,'review':dubbing_fit.review_items(report['phrases']),'local_refit':True,'longer':0}
        with languages.LOCK:
            current=languages.load_state(pid)
            if (current.get('languages',{}).get(code) or {}).get('voice')!=previous:
                raise store.StudioError('Озвучка змінилася під час обробки. Попередній файл залишено.',409)
            staged.replace(work/'voice.mp3')
            store.atomic_json(parts/'manifest.json',report['phrases'])
            store.atomic_json(work/'voice-timing.json',{'made_at':metadata['made_at'],
                              'text_hash':metadata.get('text_hash'),'phrases':report['phrases']})
            current['languages'][code]['voice']=metadata
            languages.save_state(pid,current)
    job.update(cost=0,cost_unit='credits',takes=0,backup=str(backup))


def line_answers(answer: str, ids: list[int]) -> dict[int, str]:
    """Strict requested-id parser, including model replies formatted as JSONL."""
    return translation_recovery.answers(answer, ids)[0]


def shorten(code: str, source_text: str, text: str, seconds: float, length: float) -> str | None:
    """A shorter translation of one line for the seconds it has; None when the translator is not at hand."""
    rate = languages.CHARS_PER_SECOND.get(code, 15)
    budget = max(8, int(numeric_comparison.comparison_chars(text) * seconds / length * 0.95), int(seconds * rate * 0.8))
    try:
        answer, _ = languages.ask([{"role": "system", "content": languages.translator(code) + (
                             f"\n\nThis dubbing line is too long for its {seconds:.1f} seconds. Rewrite the translation shorter, "
                             f"Aim for {int(budget * .9)} to {budget} characters, keeping all facts, meaning and tone, natural to say. "
                             "Remove only what is needed to fit, never turn the line into a brief summary. Answer with the line only.")},
                         {"role": "user", "content": f"Original: {source_text}\nCurrent translation: {text}"}], 400)
    except RuntimeError:
        return None
    answer = " ".join(answer.strip().strip('"«»').split())
    (answer,), _ = languages.speakable(code, [answer])
    return answer if 0 < numeric_comparison.comparison_chars(answer) < numeric_comparison.comparison_chars(text) else None


def whole(pid: str, code: str, provider: str, job: dict) -> None:
    language_quality.require(code, languages.read_text(pid, code))
    segments = languages.synced_segments(pid, code)
    if segments:
        return languages.whole_synced(pid, code, provider, job, segments)
    if job.get('cache_only'):
        raise store.StudioError('Локальне збирання потребує збережених таймінгів фраз. Нових витрат немає.',409)
    project = store.load_project(pid)
    text = languages.read_text(pid, code)
    work = languages.work_dir(pid, code)
    parts_dir = work / "parts"
    pieces = languages.chunks(text, languages.VOICE_CHUNK)
    identity,aliases=languages.voice_cache_context(pid,code,provider)
    cached=voice_cache.candidates(work,identity,aliases)
    cached={piece:voice_cache.remember(work,identity,piece,cached[piece]) for piece in dict.fromkeys(pieces) if piece in cached}
    stamp=languages.made_with(pid,provider,code)
    voice=None
    languages.archive_voice_parts(work)
    parts_dir.mkdir(parents=True)
    store.atomic_json(parts_dir/'request.json',{'provider':provider,'voice_key':stamp['voice_key'],
                                             'identity':identity,'translations':pieces})
    parts = []
    requests=[];manifest=[]
    job.update(cost=0,takes=0,reused=0,cost_unit='credits' if provider=='elevenlabs' else 'usd',cost_estimated=True)
    languages.record_voice_cost(job, requests)
    take_price=languages.fixed_price(provider,languages.provider_engine(pid,provider,code))
    for number, piece in enumerate(pieces):
        languages.progress(pid, job, round(90 * number / len(pieces)), f"Озвучуємо, частина {number + 1} з {len(pieces)}")
        target = parts_dir / f"{number:04d}.mp3"
        if piece in cached:
            shutil.copy2(cached[piece],target)
            job['reused']+=1
        else:
            if voice is None:
                languages.announce_model(pid,provider,code,job)
                voice=languages.voice_id(pid,provider,code)
            entry={'index':number,'text':piece,'file':target.name,'kind':'original','status':'started',
                   'estimated_cost':take_price(piece),'cost_unit':job['cost_unit'],
                   'receipt_id':uuid.uuid4().hex,'started_at':time.time()}
            requests.append(entry);store.atomic_json(parts_dir/'requests.json',requests)
            try:
                entry['actual_cost'] = languages.speak(provider, voice, piece, target, pieces[number - 1] if number else "", pieces[number + 1] if number + 1 < len(pieces) else "")
                entry['status']='complete'
            except BaseException:
                entry['status']='uncertain'
                raise
            finally:
                store.atomic_json(parts_dir/'requests.json',requests)
                languages.record_voice_cost(job, requests)
            cached[piece]=voice_cache.remember(work,identity,piece,target)
        manifest.append({'index':number,'text':piece,'file':target.name})
        store.atomic_json(parts_dir/'manifest.json',manifest)
        parts.append(target)
    languages.progress(pid, job, 92, "Склеюємо й вирівнюємо гучність")
    listing = parts_dir / "list.txt"
    listing.write_text("".join(f"file '{path.name}'\n" for path in parts), encoding="utf-8")
    joined = work / "joined.wav"
    languages.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-ar", "48000", str(joined)], "склеїти частини")
    length = store.media_duration(joined) or 0
    target_length = languages.source(project)["duration"]
    filters, fit = ["loudnorm=I=-16:TP=-1.5:LRA=11"], {}
    if target_length and length:
        ratio = length / target_length
        if ratio > 1.0:
            speed = min(ratio, dubbing_fit.max_speed())
            filters.insert(0, f"atempo={speed:.4f}")
            fit["speed"] = round(speed, 3)
            length /= speed
        if length < target_length:
            filters.append(f"apad=whole_dur={target_length:.3f}")
            fit["padded"] = round(target_length - length, 1)
        fit["longer"] = round(max(0.0, length - target_length), 1)
    out = work / "voice.mp3"
    staged=work/'voice-new.mp3'
    languages.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(joined), "-af", ",".join(filters), "-ar", "48000", "-b:a", "192k", str(staged)], "звести звук")
    if languages.text_hash(pid,code)!=stamp['text_hash'] or languages.voice_cache_context(pid,code,provider)[0]!=identity:
        raise store.StudioError('Налаштування змінилися під час озвучення. Записи фраз збережено, готовий файл не замінено.',409)
    staged.replace(out)
    joined.unlink(missing_ok=True)
    final = store.media_duration(out)
    def keep(data):
        data.setdefault("languages", {}).setdefault(code, {})["voice"] = {
            "provider": provider, "made_at": time.time(), "duration": final, "source_duration": target_length, **fit, **stamp,
            'identity':identity,'takes':job['takes'],'reused':job['reused'], **languages.voice_cost_metadata(job)}
    languages.update(pid, keep)

"""Saved original-voice settings for Studio channels. No automatic paid work."""
from __future__ import annotations
from contextlib import contextmanager
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import tempfile
import threading
import time
import store
import job_timing
import languages
import eleven_api
import heygen_voice
import fish_voice
import eleven_voices
import voice_reference_drafts as reference_drafts
import narration_effects
import narration_tempo

TRIAL_CHANNEL = 'b012a0e49c3b1c18'
MIN_SPEED, MAX_SPEED = .87, 1.05
MODELS = {'eleven_v4_turbo': 'Eleven v4 Turbo', 'eleven_v4': 'Eleven v4'}
DELIVERY = {'neutral': '', 'conversational': '[Warm, conversational tone] ', 'calm': '[Calm, relaxed voice] '}
DEFAULT_TEXT = 'Давайте спокойно разберёмся, что здесь происходит. На первый взгляд всё кажется довольно простым. Но есть одна деталь, на которую стоит обратить внимание. Сейчас я объясню её на обычном примере.'
DEFAULTS = {'heygen_starfish_speed':1., 'heygen_starfish_ssml':False, 'heygen_starfish_locale':'', 'heygen_expressiveness':.5, 'heygen_model':'heygen-voice-1-turbo', 'heygen_voice_id':'', 'provider': 'elevenlabs', 'language': 'ru', 'model': 'eleven_v4_turbo', 'delivery': 'conversational',
            'stability': .5, 'similarity_boost': .75, 'fish_engine': languages.FISH_ENGINE,
            'temperature': .7, 'top_p': .7, 'speed': 1., 'reverb': narration_effects.DEFAULT, 'room_noise': narration_effects.NOISE_DEFAULT, 'chunk_length': 200, 'direction': '', 'noise_cleanup': True, 'text': DEFAULT_TEXT}
PREPARATION_VERSION = 1
DEFAULTS.update(fish_voice_id='', eleven_voice_id='')
# Sentences of one paragraph read in one HeyGen request (user, 17 November 2026: «по три речення віддавати… щоб можна
# було змінювати… 4, 5»). Turbo Free shares HeyGen's free capacity with every user and answers 429 after about forty
# requests, then lets one through about every two minutes, so fewer requests make the narration faster. 0 is the
# default: 3 on Turbo Free, 1 on the paid models, which have no such wait.
# heygen_join_paragraphs lets a group run on past a paragraph break (user: «10» sentences a request; a paragraph holds
# 5–6 of them, so without it a group stops at the paragraph's end)
DEFAULTS.update(heygen_sentences=0, heygen_join_paragraphs=False)
# ElevenLabs reads groups of sentences too, several requests at once (user, 23 November 2026: «для турбо… відправити
# одразу там 20 речень за раз… щоб пришвидшити озвучку… одночасні запити, групи речень»). The price is the same: it
# counts characters, not requests. v3/v4 models take 1800 characters a request (eleven_api), so a longer group is
# halved until it fits.
ELEVEN_SENTENCES_MAX = 20
ELEVEN_SENTENCES_DEFAULT = 5
ELEVEN_SLOTS = 3          # requests at once: the smaller plans allow three; a refusal for that waits and tries again
DEFAULTS.update(eleven_sentences=0)
SENTENCES_MAX = 10
SENTENCES_FREE = 3


ELEVEN_GROUP = 3   # smaller parts than a paragraph (user, 26 November 2026: «меншими партіями»)
PARAGRAPH = 1000   # «a whole paragraph»: units() still cuts one longer than the service's limit into even parts


def sentences_per_request(settings):
    """How many sentences one request reads, automatically: a whole paragraph on HeyGen (not Starfish), three on ElevenLabs
    (user, 26 November 2026: «прибрати цю настройку… якими частинами… одні настройки автоматичні»). A paragraph read at
    once keeps its intonation whole, its break stays a real pause, and fewer requests mean less waiting on HeyGen's free
    queue; the price counts characters, not requests. A paragraph over the service's limit is cut evenly at sentences
    (group_chars). The old «Речень за один запит» and «Склеювати абзаци» settings are ignored. One sentence for the
    other services."""
    if settings.get('provider') == 'elevenlabs':
        # ElevenLabs is fast at any size: groups of three sentences of a paragraph, several at once (user, 26 November
        # 2026: «для Eleven Labs… як зараз… по три речення чи по чотири… автоматично»)
        return ELEVEN_GROUP
    if settings.get('provider') != 'heygen' or settings.get('heygen_model') == 'starfish':
        return 1
    return PARAGRAPH


def joins_paragraphs(settings):
    return False   # paragraphs are never joined: their breaks are the narration's natural pauses


def group_chars(settings):
    """The longest text one request may carry: ElevenLabs's own limit for its model, HeyGen's well inside its own."""
    if settings.get('provider') == 'elevenlabs':
        return 1800 if str(settings.get('model') or '').startswith(('eleven_v3', 'eleven_v4')) else 3000
    return 3000
NOISE_FILTER = 'highpass=f=60,afftdn=nr=8:nf=-25:gs=5,loudnorm=I=-18:TP=-3:LRA=11'
LOCK = threading.RLock()
ACTIVE = set()
NARRATIONS = {}  # project id -> channel id; samples keep their own ACTIVE entries
_AUDIO_LOCK = threading.Lock()
_AUDIO_USERS = {}


def in_use(cid):
    with LOCK:
        return cid in ACTIVE or cid in NARRATIONS.values()


@contextmanager
def audio_guard(path):
    """Share one immutable take across concurrent jobs, including its failure, without paid retries."""
    with _AUDIO_LOCK:
        entry = _AUDIO_USERS.setdefault(path, {'lock': threading.RLock(), 'users': 0, 'error': None})
        entry['users'] += 1
    try:
        with entry['lock']:
            if entry['error'] is not None:
                raise entry['error']
            try:
                yield
            except Exception as error:
                entry['error'] = error
                raise
    finally:
        with _AUDIO_LOCK:
            entry['users'] -= 1
            if not entry['users']:
                _AUDIO_USERS.pop(path)


def folder(cid):
    store.get_channel_folder(cid)
    target = store.DATA_ROOT / 'channels' / cid / 'voice-lab'
    target.mkdir(parents=True, exist_ok=True)
    return target


def validated(raw):
    if raw is not None and not isinstance(raw, dict):
        raise store.StudioError('Невірні налаштування голосу')
    data = {**DEFAULTS, **{k: v for k, v in (raw or {}).items() if k in DEFAULTS}}
    data['reverb'] = narration_effects.normalize(data['reverb'])
    data['room_noise'] = narration_effects.noise_options(data['room_noise'])
    remote_speed=data['heygen_starfish_speed']
    if isinstance(remote_speed,bool) or not isinstance(remote_speed,(int,float)) or not math.isfinite(remote_speed) or not .5<=remote_speed<=2:
        raise store.StudioError('Швидкість Starfish має бути від 50% до 200%')
    if type(data['heygen_starfish_ssml']) is not bool:raise store.StudioError('Невірний формат тексту Starfish')
    locale=data['heygen_starfish_locale']
    if not isinstance(locale,str) or len(locale)>35 or (locale and not re.fullmatch(r'[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]{2,8})*',locale)):
        raise store.StudioError('Невірний код вимови Starfish, наприклад uk-UA')
    if type(data['noise_cleanup']) is not bool:
        raise store.StudioError('Очищення шуму має бути увімкнене або вимкнене')
    if type(data['chunk_length']) is not int or not 100 <= data['chunk_length'] <= 300:
        raise store.StudioError('Розмір частини Fish має бути від 100 до 300')
    if not isinstance(data['direction'], str) or len(data['direction']) > 160 or re.search(r'[\[\]\r\n]', data['direction']):
        raise store.StudioError('Опишіть подачу одним рядком, до 160 символів, без квадратних дужок')
    data['direction'] = data['direction'].strip()
    if (data['provider'] not in {'elevenlabs', 'fishaudio', 'heygen'} or data['fish_engine'] not in languages.FISH_ENGINES
        or data['language'] not in languages.LANGUAGES or data['model'] not in MODELS or data['delivery'] not in DELIVERY):
        raise store.StudioError('Невідомі мова, модель або подача голосу')
    if type(data['heygen_sentences']) is not int or not 0 <= data['heygen_sentences'] <= SENTENCES_MAX:
        raise store.StudioError(f'Речень за один запит HeyGen: від 1 до {SENTENCES_MAX}')
    if type(data['eleven_sentences']) is not int or not 0 <= data['eleven_sentences'] <= ELEVEN_SENTENCES_MAX:
        raise store.StudioError(f'Речень за один запит ElevenLabs: від 1 до {ELEVEN_SENTENCES_MAX}')
    if type(data['heygen_join_paragraphs']) is not bool:raise store.StudioError('Склеювання абзаців має бути увімкнене або вимкнене')
    data['heygen_model']=heygen_voice.model_id(data['heygen_model'])
    if data['heygen_model'] not in heygen_voice.MODELS or not isinstance(data['heygen_voice_id'],str) or (data['heygen_voice_id'] and not re.fullmatch(r'[a-zA-Z0-9_-]{1,128}',data['heygen_voice_id'])):raise store.StudioError('Невірна модель або голос HeyGen')
    speed=data['speed']
    if isinstance(speed,bool) or not isinstance(speed,(int,float)) or not math.isfinite(speed) or not MIN_SPEED <= speed <= MAX_SPEED:
        raise store.StudioError('Швидкість має бути від 87% до 105%')
    for key in ['stability', 'similarity_boost', 'temperature', 'top_p', 'heygen_expressiveness']:
        value = data[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1:
            raise store.StudioError('Параметри голосу мають бути від 0 до 100%')
    if not isinstance(data['text'], str) or not 10 <= len(data['text'].strip()) <= 2000:
        raise store.StudioError('Для зразка введіть від 10 до 2000 символів')
    data['text'] = data['text'].strip()
    for field in ('fish_voice_id','eleven_voice_id'):
        value=data[field]
        if not isinstance(value,str) or (value and not re.fullmatch(r'[a-zA-Z0-9_-]{1,128}',value)):
            raise store.StudioError('Невірний ID голосу')
    return data


def reference(cid):
    root = folder(cid)
    file = root / 'reference.mp3'
    if not file.is_file(): return None
    meta = store.read_json(root / 'reference.json', {})
    return {'filename': meta.get('filename', 'Приклад голосу.mp3'), 'duration': meta.get('duration', 0),
            'approved': bool(meta.get('approved')), 'cleanup_applied': bool(meta.get('cleanup_applied')),
            'stamp': file.stat().st_mtime_ns, 'sha256': meta.get('sha256') or hashlib.sha256(file.read_bytes()).hexdigest()}


def fingerprint(settings, ref):
    if settings['provider']=='heygen':
        effective={k:settings[k] for k in ['heygen_model','heygen_voice_id','language','text','speed']}
        if settings['heygen_model']=='starfish':
            effective.update({k:settings.get(k,DEFAULTS[k]) for k in ['heygen_starfish_speed','heygen_starfish_ssml','heygen_starfish_locale']})
        elif settings.get('heygen_expressiveness',.5)!=.5:effective['heygen_expressiveness']=settings['heygen_expressiveness']
        return hashlib.sha256(json.dumps(effective,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    # Preparation affects the remote reference, never overwrite/reuse a sample of the original recording.
    reference_key = ref['sha256'] + (f':clean-{PREPARATION_VERSION}' if settings['noise_cleanup'] and not selected_voice_id(settings) else '')
    if settings['provider'] == 'elevenlabs':
        # Retain existing ElevenLabs samples when adding a second provider.
        effective = {k: settings[k] for k in ['language', 'model', 'delivery', 'stability', 'similarity_boost', 'text']}
        if settings['direction']: effective['direction'] = settings['direction']
        if settings.get('eleven_voice_id'):effective['eleven_voice_id']=settings['eleven_voice_id']
        if settings.get('speed',1.) != 1.:effective['speed']=settings['speed']
        return hashlib.sha256(json.dumps({'settings': effective, 'reference': reference_key, 'version': 1}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    fields = ['provider', 'language', 'text', 'fish_engine', 'temperature', 'top_p']
    effective = {k: settings[k] for k in fields}
    if settings.get('fish_voice_id'):effective['fish_voice_id']=settings['fish_voice_id']
    if settings.get('speed',1.) != 1.:effective['speed'] = settings['speed']
    if settings['chunk_length'] != 200: effective['chunk_length'] = settings['chunk_length']
    return hashlib.sha256(json.dumps({'settings': effective, 'reference': reference_key, 'version': 3}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def sample_fingerprint(settings, ref):
    # A service sample is a dry take; Studio processing is auditioned independently.
    return fingerprint({**settings, 'speed': 1.}, ref)


def local_preview_source(cid, settings=None, ref=None):
    store.get_channel_folder(cid)
    settings = settings or snapshot(cid)['settings']
    ref = ref or effective_reference(cid, settings)
    original = original_path(settings, ref) if ref else None
    if original and original.is_file():
        return original
    raise store.StudioError('Спочатку створіть зразок голосу', 404)


def tempo_preview(cid, speed):
    return narration_tempo.preview(local_preview_source(cid), narration_tempo.speed(speed))


def delivery_prefix(settings):
    return '[' + settings['direction'] + '] ' if settings.get('direction') else DELIVERY[settings['delivery']]


def prepared_key(ref):
    return hashlib.sha256((ref['sha256'] + f':clean-{PREPARATION_VERSION}').encode()).hexdigest()


def prepared_source(cid, settings, ref):
    """Fast local denoise of a bounded clone reference. The complete original stays untouched."""
    root = folder(cid)
    if ref.get('approved') or not settings['noise_cleanup']: return root / 'reference.mp3'
    target = root / 'prepared' / (prepared_key(ref) + '.mp3')
    receipt = store.read_json(target.with_suffix('.json'), {})
    if target.is_file() and receipt.get('status') == 'done': return target
    target.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        source = eleven_voices.clone_files(root / 'reference.mp3', Path(tmp))[0]
        pending = Path(tmp) / 'clean.mp3'
        languages.run(['ffmpeg', '-v', 'error', '-nostdin', '-y', '-i', str(source), '-t', '70', '-vn',
                       '-af', NOISE_FILTER, '-ar', '44100', '-ac', '1', '-b:a', '128k', '-map_metadata', '-1', str(pending)],
                      'очистити шум прикладу голосу')
        duration = store.media_duration(pending) or 0
        expected = min(store.media_duration(source) or 0, 70)
        if duration < 5 or abs(duration - expected) > .2:
            raise RuntimeError('Не вдалося перевірити очищений запис. Оригінал збережено.')
        pending.replace(target)
        store.atomic_json(target.with_suffix('.json'), {'status': 'done', 'duration': duration,
            'source_sha256': ref['sha256'], 'version': PREPARATION_VERSION})
    return target


def selected_voice_id(settings):
    field={'heygen':'heygen_voice_id','fishaudio':'fish_voice_id','elevenlabs':'eleven_voice_id'}.get(settings.get('provider'))
    return settings.get(field,'') if field else ''


def effective_reference(cid, settings):
    voice_id=selected_voice_id(settings)
    if voice_id:
        return {'sha256':hashlib.sha256(voice_id.encode()).hexdigest(),'duration':0,'filename':'Голос '+settings['provider']}
    if settings['provider']=='heygen':return None
    return reference(cid)


def saved_voice_ids(cid, settings=None):
    """Read existing remote identities without uploads or synthesis."""
    root=folder(cid);settings=settings or validated(store.read_json(root/'settings.json',{}))
    result={'heygen':settings.get('heygen_voice_id',''), 'fishaudio':settings.get('fish_voice_id',''),
            'elevenlabs':settings.get('eleven_voice_id','')}
    if not result['elevenlabs']:
        ref=reference(cid)
        if ref:
            source=root/'reference.mp3'
            prepared=root/'prepared'/(prepared_key(ref)+'.mp3')
            if settings['noise_cleanup'] and not ref.get('approved'):
                if not prepared.is_file():return result
                source=prepared
            digest=hashlib.sha256(source.read_bytes()).hexdigest()
            owner=store.read_json(root/'reference.json',{}).get('clone_owner') or cid
            rows=(store.read_json(store.DATA_ROOT/'voice-clones/elevenlabs.json',{}) or {}).get('voices',{}).values()
            try:account=hashlib.sha256(languages.key('elevenlabs').encode()).hexdigest()
            except (RuntimeError,store.StudioError):return result
            matches=[v for v in rows if v.get('account')==account and v.get('channel_id')==owner and v.get('language')==settings['language'] and v.get('audio_sha256')==digest]
            if matches:result['elevenlabs']=max(matches,key=lambda v:v.get('updated_at',0)).get('voice_id','')
    return result


def estimate(settings):
    if settings['provider']=='heygen':return heygen_voice.estimate(settings)

    if settings['provider'] == 'fishaudio':
        spec = languages.FISH_ENGINES[settings['fish_engine']]
        rate = spec['promo'][0] if spec.get('promo') and time.time() < spec['promo'][1] else spec['per_char']
        return {'unit': 'usd', 'amount': len(settings['text'].encode('utf-8')) * rate}
    rate = eleven_api.STUDIO_ESTIMATE_RATES.get(settings['model'], .5)
    return {'unit': 'credits', 'amount': math.ceil(len(delivery_prefix(settings) + settings['text']) * rate)}


def snapshot(cid):
    from channel_translation_voices import TEXTS
    root = folder(cid)
    saved = store.read_json(root / 'settings.json', {})
    if isinstance(saved.get('speed'), (int,float)) and not isinstance(saved.get('speed'),bool):saved['speed']=max(MIN_SPEED,min(MAX_SPEED,saved['speed']))
    settings = validated(saved)
    local_ref=reference(cid)
    ref = effective_reference(cid,settings)
    job = store.read_json(root / 'job.json', {})
    if job.get('status') == 'running' and cid not in ACTIVE:
        job = {**job, 'status': 'failed', 'error': 'Студію перезапустили. Автоматичної повторної оплати не буде.'}
    current = sample_fingerprint(settings, ref) if ref else None
    if job.get('status') == 'done' and job.get('fingerprint') != current:
        job = {}
    receipt = store.read_json(root / 'samples' / (current + '.json'), {}) if current else {}
    prepared = root / 'prepared' / (prepared_key(ref) + '.mp3') if ref and not selected_voice_id(settings) and settings['provider']!='heygen' and settings['noise_cleanup'] else None
    preview = original_path(settings, ref).is_file() if ref else False
    return {'settings': settings, 'reference': local_ref, 'job': job, 'voice_ids':saved_voice_ids(cid,settings),
            'reference_max_bytes':reference_drafts.MAX_UPLOAD_BYTES,
            'sample_texts':TEXTS,
            'local_preview_tempo': True,
            'local_effects_version': narration_effects.VERSION,
            'local_preview': f'/api/channels/{cid}/voice-lab/preview?v={sample_fingerprint(settings,ref)}' if preview else None,
            'heygen_models':[{'id':k,'name':v,'rate':heygen_voice.RATES[k],**({'per_minute':heygen_voice.STARFISH_PER_MINUTE} if k=='starfish' else {})} for k,v in heygen_voice.MODELS.items()],
            'cached_original': bool(ref and (original_path(settings,ref).is_file() or (settings['provider']=='elevenlabs' and (root/'samples'/(fingerprint({**settings,'speed':1.},ref)+'.mp3')).is_file()))),
            'cached_fish_original': bool(ref and settings['provider']=='fishaudio' and fish_raw_path(settings,ref).is_file()),
            'sample_matches_settings': bool(current and job.get('fingerprint') == current),
            'cached_sample': bool(current and receipt.get('status') == 'done' and (root / 'samples' / (current + '.mp3')).is_file()),
            'models': [{'id': k, 'name': v} for k, v in MODELS.items()],
            'fish_models': [{'id': k, 'name': v['name'], 'rate': estimate({**settings, 'provider': 'fishaudio', 'fish_engine': k})['amount'] / max(1, len(settings['text'].encode('utf-8')))} for k, v in languages.FISH_ENGINES.items()],
            'languages': [{'code': k, 'name': v[0]} for k, v in languages.LANGUAGES.items()],
            'estimate': estimate(settings),
            'prepared_reference': {'key': prepared.stem} if prepared and prepared.is_file() else None,
            'estimate_rate': eleven_api.STUDIO_ESTIMATE_RATES.get(settings['model'], .5)}


def save(cid, settings):
    data = validated(settings)
    with LOCK:
        store.atomic_json(folder(cid) / 'settings.json', data)
    return snapshot(cid)


def copy_profile(source_cid, target_cid):
    """Explicitly reuse a voice and its existing cloud identity in another channel. No API calls."""
    source, target = folder(source_cid), folder(target_cid)
    with LOCK:
        if in_use(source_cid) or in_use(target_cid):
            raise store.StudioError('Дочекайтеся завершення зразка', 409)
        if (target / 'reference.mp3').exists():
            raise store.StudioError('У каналі вже є голос', 409)
        ref = reference(source_cid)
        source_settings=validated(store.read_json(source/'settings.json',{}))
        if not ref and not selected_voice_id(source_settings): raise store.StudioError('У вихідному каналі немає голосу')
        for name in ['settings.json', 'reference.mp3', 'reference.json']:
            if (source/name).is_file():shutil.copy2(source / name, target / name)
        if ref:
            meta = store.read_json(target / 'reference.json', {})
            meta['clone_owner'] = meta.get('clone_owner') or source_cid
            store.atomic_json(target / 'reference.json', meta)
        for name in ['prepared', 'samples']:
            if (source / name).is_dir(): shutil.copytree(source / name, target / name, dirs_exist_ok=True)
        for file in source.glob('fish-reference-*'):
            if file.is_file(): shutil.copy2(file, target / file.name)
        job = store.read_json(source / 'job.json', {})
        if job.get('status') == 'done': store.atomic_json(target / 'job.json', {**job, 'cached': True})
    return snapshot(target_cid)


def upload(cid, stream, size, filename):
    with LOCK:
        if in_use(cid): raise store.StudioError('Дочекайтеся завершення озвучення цього каналу', 409)
        return {'draft': reference_drafts.upload(folder(cid), stream, size, filename)}


def preview_reference(cid, token):
    with LOCK:
        if in_use(cid): raise store.StudioError('Дочекайтеся завершення озвучення цього каналу', 409)
        return {'draft': reference_drafts.clean(folder(cid), token)}


def accept_reference(cid, token, cleaned):
    with LOCK:
        if in_use(cid): raise store.StudioError('Дочекайтеся завершення озвучення цього каналу', 409)
        root = folder(cid)
        reference_drafts.accept(root, token, cleaned)
        settings = validated(store.read_json(root/'settings.json', {}))
        settings['noise_cleanup'] = False  # the approved file is final; never process it again
        settings.update(fish_voice_id='',eleven_voice_id='',heygen_voice_id='')
        store.atomic_json(root/'settings.json', settings)
    return snapshot(cid)


def remove(cid):
    root = folder(cid)
    with LOCK:
        if in_use(cid): raise store.StudioError('Дочекайтеся завершення озвучення цього каналу', 409)
        for name in ['reference.mp3', 'reference.json']:
            file = root / name
            if file.exists():
                archive = root / 'previous';archive.mkdir(exist_ok=True)
                file.replace(archive / f'{time.time_ns()}-{name}')
        (root / 'job.json').unlink(missing_ok=True)
        settings = validated(store.read_json(root / 'settings.json', {}))
        field={'fishaudio':'fish_voice_id','elevenlabs':'eleven_voice_id'}.get(settings['provider'])
        if field and settings.get(field):
            archive=root/'previous';archive.mkdir(exist_ok=True)
            store.atomic_json(archive/f'{time.time_ns()}-settings.json',settings)
            settings[field]='';store.atomic_json(root/'settings.json',settings)
        if settings['provider'] == 'heygen' and settings['heygen_voice_id']:
            # Unlink this channel's choice; keep the remote voice and every paid sample.
            store.atomic_json(root / 'previous' / f'{time.time_ns()}-settings.json', settings)
            settings['heygen_voice_id'] = ''
            store.atomic_json(root / 'settings.json', settings)
    return snapshot(cid)


def clone(cid, settings, ref):
    if settings.get('eleven_voice_id'):return languages.key('elevenlabs'),settings['eleven_voice_id']
    root = folder(cid)
    source = Path(ref.get('prepared_path') or root / 'reference.mp3')
    secret = languages.key('elevenlabs')
    def create(ordinal):
        meta = languages.eleven_voice_metadata({'channel_id': cid}, settings['language'], ordinal)
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            files = (reference_drafts.transport(source, Path(tmp)) if ref.get('approved') else eleven_voices.clone_files(source, Path(tmp)))
            body, mime = languages.multipart({'name': meta['name'][:90], 'description': meta['description'],
                'labels': json.dumps(meta['labels']), 'remove_background_noise': 'false'}, [('files', p, 'audio/mpeg') for p in files])
            result = languages.request(languages.ELEVEN + '/voices/add', body, {'xi-api-key': secret, 'Content-Type': mime}, 'ElevenLabs (клон голосу)')
        return json.loads(result).get('voice_id')
    owner = ref.get('clone_owner') or store.read_json(root / 'reference.json', {}).get('clone_owner') or cid
    voice = eleven_voices.resolve(secret, owner, settings['language'], source.read_bytes(), None, create)
    return secret, voice


@job_timing.measure('service')
def synthesis(secret, voice, settings):
    text = delivery_prefix(settings) + settings['text']
    params = {k: settings[k] for k in ['stability', 'similarity_boost']}
    if settings['model'] == 'eleven_v4_turbo':
        return eleven_api.streamed_dialogue(secret, voice, text, settings['model'], voice_settings=params)
    body = {'model_id': settings['model'], 'inputs': [{'text': text, 'voice_id': voice}], 'settings': params, 'language_code': settings['language']}
    return languages.request(languages.ELEVEN + '/text-to-dialogue/stream?output_format=mp3_44100_128',
        json.dumps(body, ensure_ascii=False).encode(), {'xi-api-key': secret, 'Content-Type': 'application/json', 'Accept': 'audio/mpeg'}, 'ElevenLabs')


def fish_reference(cid, settings, ref):
    """One short local reference, recognised once. No remote model creation or fallback billing."""
    if settings.get('fish_voice_id'):return {'reference_id':settings['fish_voice_id']}
    root = folder(cid)
    source = Path(ref.get('prepared_path') or root / 'reference.mp3')
    source_key = prepared_key(ref) if settings['noise_cleanup'] else ref['sha256']
    key = hashlib.sha256((source_key + ':' + settings['language']).encode()).hexdigest()
    target = root / ('fish-reference-' + key + '.mp3')
    meta = store.read_json(target.with_suffix('.json'), {})
    if not target.is_file() or not meta.get('text'):
        languages.run(['ffmpeg', '-v', 'error', '-nostdin', '-y', '-i', str(source),
                       '-t', '30', '-vn', '-ac', '1', '-b:a', '128k', str(target)], 'підготувати приклад Fish Audio')
        text = languages.heard(target, store.media_duration(target) or 30, settings['language'])
        if not text:
            raise RuntimeError('Не вдалося розпізнати приклад голосу для Fish Audio. Додайте чистіший запис мовлення.')
        meta = {'text': text};store.atomic_json(target.with_suffix('.json'), meta)
    return {'audio': target.read_bytes(), 'text': meta['text']}


def original_path(settings, ref):
    provider='heygen' if settings['provider']=='heygen' else 'fish' if settings['provider']=='fishaudio' else 'eleven'
    return store.DATA_ROOT/(provider+'-originals')/(fingerprint({**settings,'speed':1.},ref)+'.mp3')


def paced_audio(source, speed):
    if speed==1.:return source.read_bytes()
    with tempfile.TemporaryDirectory() as tmp:
        output=Path(tmp)/'paced.mp3'
        languages.run(['ffmpeg','-v','error','-nostdin','-y','-i',str(source),'-af',f'atempo={speed:.6f}','-b:a','128k',str(output)],'змінити темп без зміни тону')
        return output.read_bytes()


def eleven_local_synthesis(secret, voice, settings, ref):
    source=original_path(settings,ref);source.parent.mkdir(parents=True,exist_ok=True)
    with audio_guard(source):
        if not source.is_file():
            audio=synthesis(secret,voice,{**settings,'speed':1.})
            pending=source.with_suffix('.pending.mp3');pending.write_bytes(audio)
            if not (store.media_duration(pending) or 0)>0:raise RuntimeError('ElevenLabs повернув неповний звук')
            pending.replace(source)
    return paced_audio(source,settings.get('speed',1.))


def heygen_synthesis(settings,ref):
    source=original_path(settings,ref);source.parent.mkdir(parents=True,exist_ok=True)
    with audio_guard(source):
        if not source.is_file():
            audio=heygen_voice.synthesize(settings)
            pending=source.with_suffix('.pending.mp3');pending.write_bytes(audio)
            if not (store.media_duration(pending) or 0)>0:raise RuntimeError('HeyGen повернув неповний звук')
            pending.replace(source)
    return paced_audio(source,settings.get('speed',1.))


def fish_raw_path(settings, ref):
    key=fingerprint({**settings,'speed':1.},ref)
    return store.DATA_ROOT/'fish-originals'/(key+'.mp3')


def fish_synthesis(secret, voice, settings, raw_key=None):
    identity={'reference_id':settings.get('fish_voice_id') or voice['reference_id']} if settings.get('fish_voice_id') or voice.get('reference_id') else {'references':[voice]}
    body = {'text': settings['text'], **identity, 'prosody': {'speed': 1.}, 'format': 'mp3', 'mp3_bitrate': 128,
            'normalize': True, 'language': settings['language'], 'latency': 'normal', 'chunk_length': settings['chunk_length'],
            'temperature': settings['temperature'], 'top_p': settings['top_p']}
    packed=languages.msgpack(body)
    target=store.DATA_ROOT/'fish-originals'/((raw_key or hashlib.sha256(packed).hexdigest())+'.mp3')
    target.parent.mkdir(parents=True,exist_ok=True)
    with audio_guard(target):
        if not target.is_file():
            audio=languages.request(languages.FISH+'/v1/tts',packed,
                {'Authorization':'Bearer '+secret,'Content-Type':'application/msgpack','model':settings['fish_engine']},'Fish Audio')
            pending=target.with_suffix('.pending.mp3');pending.write_bytes(audio)
            if not (store.media_duration(pending) or 0)>0:raise RuntimeError('Fish повернув неповний звук')
            pending.replace(target)
    return paced_audio(target,settings.get('speed',1.))


def run(cid, settings, ref, job):
    root = folder(cid)
    try:
        fish = settings['provider'] == 'fishaudio'
        if settings['provider']!='heygen':
            with audio_guard(root / 'reference.mp3'):
                if not selected_voice_id(settings):ref = {**ref, 'prepared_path': str(prepared_source(cid, settings, ref))}
                with LOCK:
                    job['stage'] = 'reference' if fish else 'clone';store.atomic_json(root / 'job.json', job)
                if fish:
                    secret = languages.key('fishaudio')
                    voice = fish_reference(cid, settings, ref)
                else:
                    secret, voice = clone(cid, settings, ref)
            with LOCK:
                job['stage'] = 'speech';store.atomic_json(root / 'job.json', job)
        with audio_guard(original_path(settings,ref)):
            cached=original_path(settings,ref).is_file()
            sample_settings = {**settings, 'speed': 1.}
            audio = heygen_synthesis(sample_settings,ref) if settings['provider']=='heygen' else fish_synthesis(secret, voice, sample_settings, raw_key=fish_raw_path(settings,ref).stem) if fish else eleven_local_synthesis(secret, voice, sample_settings,ref)
            if cached:
                job['estimate']={**job['estimate'],'amount':0}
                if settings['provider']=='elevenlabs':job['estimated_credits']=0
            else:   # a paid sample is a charge of the channel (user, 25 November 2026: «все має бути записано»)
                import spending
                spending.charge(settings['provider'],(job.get('estimate') or {}).get('amount'),'voice-sample-'+str(job.get('fingerprint')),'voice_sample','channel:'+cid)
        target = root / 'samples' / (job['fingerprint'] + '.mp3')
        target.parent.mkdir(exist_ok=True)
        temporary = target.with_suffix('.pending.mp3');temporary.write_bytes(audio)
        duration = store.media_duration(temporary) or 0
        if duration <= 0: raise RuntimeError('Сервіс повернув неповний звук')
        temporary.replace(target)
        job.update(status='done', duration=duration, finished_at=time.time(), cached=False)
        store.atomic_json(target.with_suffix('.json'), job)
        if settings['provider']=='elevenlabs': eleven_api.invalidate_balance()
    except Exception as error:
        job.update(status='failed', error=str(error), finished_at=time.time())
    finally:
        with LOCK:
            store.atomic_json(root / 'job.json', job)
            ACTIVE.discard(cid)


def start(cid, raw, client_id):
    settings = validated(raw);root = folder(cid)
    if not isinstance(client_id, str) or not re.fullmatch(r'[a-zA-Z0-9-]{16,80}', client_id):
        raise store.StudioError('Немає ідентифікатора запиту')
    with LOCK:
        old = store.read_json(root / 'job.json', {})
        ref = effective_reference(cid,settings)
        if not ref: raise store.StudioError('Виберіть голос HeyGen' if settings['provider']=='heygen' else 'Додайте приклад голосу')
        key = sample_fingerprint(settings, ref)
        original=original_path(settings,ref)
        # Existing 100% samples are already valid originals. Preserve their paid generation.
        previous=root/'samples'/(fingerprint({**settings,'speed':1.},ref)+'.mp3')
        if settings['provider']=='elevenlabs' and previous.is_file() and not original.is_file():
            original.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(previous,original)
        if cid in ACTIVE:
            if old.get('fingerprint') != key:
                raise store.StudioError('Ще створюється зразок із попередніми налаштуваннями. Дочекайтеся його завершення й створіть новий.', 409)
            return snapshot(cid)
        if old.get('client_id') == client_id:
            if old.get('fingerprint') != key:
                raise store.StudioError('Цей запит уже використано з іншими налаштуваннями', 409)
            return snapshot(cid)
        languages.language_quality.require(settings['language'], settings['text'])
        store.atomic_json(root / 'settings.json', settings)
        target = root / 'samples' / (key + '.mp3')
        cached = store.read_json(target.with_suffix('.json'), {})
        if target.is_file() and cached.get('status') == 'done':
            store.atomic_json(root / 'job.json', {**cached, 'client_id': client_id, 'cached': True})
            return snapshot(cid)
        # Save the reservation before either cloning or speech. Restart never replays a paid call.
        cost = {'unit':'credits' if settings['provider']=='elevenlabs' else 'usd','amount':0} if original_path(settings,ref).is_file() else estimate(settings)
        prepared = root / 'prepared' / (prepared_key(ref) + '.mp3')
        needs_cleanup = not selected_voice_id(settings) and settings['provider']!='heygen' and settings['noise_cleanup'] and not (prepared.is_file() and store.read_json(prepared.with_suffix('.json'), {}).get('status') == 'done')
        job = {'status': 'running', 'stage': 'speech' if settings['provider']=='heygen' else 'cleanup' if needs_cleanup else ('reference' if settings['provider'] == 'fishaudio' else 'clone'),
               'provider': settings['provider'], 'client_id': client_id, 'fingerprint': key, 'started_at': time.time(),
               'settings': settings.copy(),
               'estimate': cost, 'estimated_credits': cost['amount'] if cost['unit'] == 'credits' else None}
        store.atomic_json(root / 'settings.json', settings)
        store.atomic_json(root / 'job.json', job)
        ACTIVE.add(cid)
        try:
            threading.Thread(target=run, args=(cid, settings.copy(), ref.copy(), job), daemon=True).start()
        except Exception:
            job.update(status='failed', error='Не вдалося запустити створення зразка', finished_at=time.time())
            try:
                store.atomic_json(root / 'job.json', job)
            finally:
                ACTIVE.discard(cid)
            raise
    return snapshot(cid)


def audio_file(cid, kind, fingerprint=None):
    root = folder(cid)
    if kind == 'reference': target = root / 'reference.mp3'
    elif kind == 'sample' and re.fullmatch(r'[0-9a-f]{64}', fingerprint or ''):
        target = root / 'samples' / (fingerprint + '.mp3')
    elif kind == 'prepared' and re.fullmatch(r'[0-9a-f]{64}', fingerprint or ''):
        target = root / 'prepared' / (fingerprint + '.mp3')
    else: raise store.StudioError('Аудіо не знайдено', 404)
    if not target.is_file(): raise store.StudioError('Аудіо не знайдено', 404)
    return target


def create_fish_voice(cid, raw):
    settings=validated(raw);root=folder(cid);ref=reference(cid)
    if settings['provider']!='fishaudio':raise store.StudioError('Виберіть Fish Audio')
    if settings.get('fish_voice_id'):return snapshot(cid)
    if not ref:raise store.StudioError('Спочатку додайте запис голосу')
    with LOCK:
        if in_use(cid):raise store.StudioError('Дочекайтеся завершення озвучення цього каналу',409)
        baseline=store.read_json(root/'settings.json',{})
        ACTIVE.add(cid)
    try:
        source=prepared_source(cid,settings,ref)
        voice=fish_reference(cid,settings,{**ref,'prepared_path':str(source)})
        secret=languages.key('fishaudio')
        identity=hashlib.sha256(json.dumps({'account':hashlib.sha256(secret.encode()).hexdigest(),
            'audio':hashlib.sha256(voice['audio']).hexdigest(),'text':voice['text'],'language':settings['language']},sort_keys=True).encode()).hexdigest()
        receipt=store.DATA_ROOT/'fish-clones'/(identity+'.json');receipt.parent.mkdir(parents=True,exist_ok=True)
        with audio_guard(receipt):
            saved=store.read_json(receipt,{})
            voice_id=saved.get('voice_id')
            if not voice_id:
                if saved.get('status') in ('creating','uncertain'):
                    raise store.StudioError('Попереднє збереження голосу не має підтвердження. Перевірте Fish і вставте ID вручну; повторне завантаження не виконано')
                store.atomic_json(receipt,{'status':'creating','started_at':time.time()})
                try:
                    with tempfile.TemporaryDirectory() as tmp:
                        path=Path(tmp)/'reference.mp3';path.write_bytes(voice['audio'])
                        name=store.channel_record(store.get_channel_folder(cid)).get('name','Голос каналу')
                        voice_id=fish_voice.create(path,voice['text'],name+' '+settings['language'],secret)
                except Exception as error:
                    store.atomic_json(receipt,{'status':'rejected' if isinstance(error,fish_voice.Rejected) else 'uncertain','finished_at':time.time()})
                    raise
                store.atomic_json(receipt,{'status':'done','voice_id':voice_id,'finished_at':time.time()})
        with LOCK:
            if store.read_json(root/'settings.json',{})!=baseline:
                raise store.StudioError('Голос збережено у Fish, але налаштування каналу змінилися. Відкрийте їх знову і повторно натисніть збереження голосу для підключення наявного ID',409)
            settings['fish_voice_id']=voice_id
            store.atomic_json(root/'settings.json',settings)
    finally:
        with LOCK:ACTIVE.discard(cid)
    return snapshot(cid)


def heygen_clone_receipt(digest, language):
    identity=hashlib.sha256(('heygen-instant-v1:'+digest+':'+language).encode()).hexdigest()
    return store.DATA_ROOT/'heygen-clones'/(identity+'.json')


def heygen_reference_id(cid, language, source, digest):
    cache=heygen_clone_receipt(digest,language)
    with audio_guard(cache):
        found=(store.read_json(cache,{}) or {}).get('voice_id')
        if found:return found
        with tempfile.TemporaryDirectory() as tmp:
            target=Path(tmp)/'reference.mp3'
            languages.run(['ffmpeg','-v','error','-nostdin','-y','-i',str(source),'-t','180','-vn','-ac','1','-ar','44100','-b:a','128k',str(target)],'підготувати запис для HeyGen')
            channel=store.channel_record(store.get_channel_folder(cid))
            voice_id=heygen_voice.clone_instant(target,channel.get('name','Голос каналу')+' '+language,language,cache.stem)
        cache.parent.mkdir(parents=True,exist_ok=True)
        store.atomic_json(cache,{'voice_id':voice_id})
        return voice_id


def create_heygen_voice(cid, raw):
    settings=validated(raw);root=folder(cid);ref=reference(cid)
    if settings['heygen_model']=='starfish':raise store.StudioError('Для Starfish виберіть голос із його каталогу або введіть сумісний ID')
    if not ref:raise store.StudioError('Спочатку додайте запис голосу')
    with LOCK:
        if in_use(cid):raise store.StudioError('Дочекайтеся завершення озвучення цього каналу',409)
        ACTIVE.add(cid)
    try:
        voice_id=heygen_reference_id(cid,settings['language'],root/'reference.mp3',ref['sha256'])
        settings.update(provider='heygen',heygen_voice_id=voice_id)
        store.atomic_json(root/'settings.json',settings)
    finally:
        with LOCK:ACTIVE.discard(cid)
    return snapshot(cid)

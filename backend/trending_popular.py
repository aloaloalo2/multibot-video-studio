"""The most viewed films of every competitor of all time, the «Популярні» tab beside the trends (user, 3 December 2026:
«в кожного канала беремо… топ-10… популярних роликів… за всю історію»).

A channel's «Videos» tab sorted by «Popular», read from the public page: the page itself and one continuation, about
30 films sorted by views, without Shorts. The first PER_CHANNEL are kept. With the author's YouTube Data API key their
exact views, dates and lengths come from one videos.list call a channel (one quota unit); without it the page's rounded
figures («25M views», «6 years ago») stand. Read only when the author presses ↻, like the trends.
"""
import json
import re
import threading
import time

import channel_competitors
import store
import trending_titles
import trending_videos
import youtube_public as yp

PER_CHANNEL = 10
COOLDOWN = 60
LOCK = threading.Lock()
RUNNING = False
LAST_START = 0
ERRORS = []
PROGRESS = {'done': 0, 'total': 0}


def cache_path():
    return store.DATA_ROOT / 'trending-popular.json'


def duration(value):
    """«7:48» or «1:02:03» in seconds, else 0."""
    if not isinstance(value, str) or not re.fullmatch(r'\d+(?::\d{2}){1,2}', value.strip()):
        return 0
    total = 0
    for part in value.strip().split(':'):
        total = total * 60 + int(part)
    return total


def popular_cards(data, now=None):
    """The films of a «Popular» page in its order: id, title, rounded views, an approximate date and the length."""
    now = now or time.time()
    result = []
    for video in yp.walk(data, 'lockupViewModel'):
        identity = video.get('contentId', '')
        if not yp.VIDEO_ID.fullmatch(identity) or video.get('contentType') != 'LOCKUP_CONTENT_TYPE_VIDEO':
            continue
        metadata = video.get('metadata', {}).get('lockupMetadataViewModel', {})
        parts = [p for row in metadata.get('metadata', {}).get('contentMetadataViewModel', {}).get('metadataRows', [])
                 for p in row.get('metadataParts', [])]
        labels = [p.get('accessibilityLabel') or yp.text(p.get('text')) for p in parts]
        views = next((yp.count(label) for label in labels if label and re.search(r'\bviews?\b', label, re.I)), None)
        if views is None and any(label and re.search(r'\bno views\b', label, re.I) for label in labels):
            views = 0
        age = next((yp.age_days(label) for label in labels if label and yp.age_days(label) is not None), None)
        badges = [b.get('text') if isinstance(b.get('text'), str) else yp.text(b.get('text')) for b in yp.walk(video, 'thumbnailBadgeViewModel')]
        length = next((duration(b) for b in badges if duration(b)), 0)
        if views is None:
            continue
        published = now - age * 86400 if age is not None else None
        result.append({'id': identity, 'title': yp.text(metadata.get('title')), 'views': views, 'duration': length,
                       'published_ts': published, 'published_at': time.strftime('%Y-%m-%dT%H:%M:%S+00:00', time.gmtime(published)) if published else None,
                       'approximate': True})
    return list({v['id']: v for v in result}.values())


def context_of(raw):
    for match in re.finditer(r'ytcfg\.set\(\s*', raw):
        try:
            cfg, _ = json.JSONDecoder().raw_decode(raw[match.end():])
        except ValueError:
            continue
        if isinstance(cfg, dict) and isinstance(cfg.get('INNERTUBE_CONTEXT'), dict):
            return cfg['INNERTUBE_CONTEXT']
    return None


def popular_token(initial):
    """The continuation token of the «Popular» choice in the tab's sort menu."""
    for item in yp.walk(initial, 'listItemViewModel'):
        if isinstance(item, dict) and yp.text(item.get('title')).strip().lower() == 'popular':
            token = next((c.get('token') for c in yp.walk(item, 'continuationCommand') if c.get('token')), None)
            if token:
                return token
    chips = list(yp.walk(initial, 'chipViewModel')) + list(yp.walk(initial, 'chipCloudChipRenderer'))
    for chip in chips:   # other pages: the sort as chips beside each other
        if not isinstance(chip, dict):
            continue
        label = chip.get('text') if isinstance(chip.get('text'), str) else yp.text(chip.get('text'))
        if label.strip().lower() == 'popular':
            token = next((c.get('token') for c in yp.walk(chip, 'continuationCommand') if c.get('token')), None)
            if token:
                return token
    return None


def exact(videos, secret):
    """Exact views, dates and lengths through the Data API (one call for up to 50 films); the page's figures stay when
    the API does not answer."""
    import youtube_api
    try:
        page = youtube_api.call('videos', secret, part='snippet,contentDetails,statistics', id=','.join(v['id'] for v in videos), maxResults=50)
    except youtube_api.ApiError:
        return videos
    found = {item.get('id'): item for item in page.get('items', [])}
    result = []
    for video in videos:
        item = found.get(video['id'])
        if not item or 'viewCount' not in item.get('statistics', {}):
            result.append(video)
            continue
        date = youtube_api.stamp(item['snippet']['publishedAt'])
        result.append({**video, 'title': item['snippet'].get('title') or video['title'], 'views': int(item['statistics']['viewCount']),
                       'duration': youtube_api.seconds(item.get('contentDetails', {}).get('duration')) or video['duration'],
                       'published_at': date.isoformat(), 'published_ts': date.timestamp(), 'approximate': False})
    return result


def collect(identity, secret=None):
    if not channel_competitors.CHANNEL_ID.fullmatch(identity):
        raise store.StudioError('Некоректний канал YouTube')
    raw = yp.page('https://www.youtube.com/channel/' + identity + '/videos?hl=en')
    initial = yp.embedded(raw, 'ytInitialData')
    meta = initial.get('metadata', {}).get('channelMetadataRenderer', {})
    if meta.get('externalId') != identity:
        raise ValueError('Channel identity mismatch')
    token, context = popular_token(initial), context_of(raw)
    if token and context:
        videos = popular_cards(yp.continuation(token, context))[:PER_CHANNEL]
    else:
        # a small channel (a dozen films or fewer) has no sort menu: all its films are on the page, sorted here
        videos = sorted(popular_cards(initial), key=lambda v: -v['views'])[:PER_CHANNEL]
    if not videos:
        raise ValueError('No public channel videos found')
    if secret:
        videos = exact(videos, secret)
    videos.sort(key=lambda v: -v['views'])
    return {'name': meta.get('title', ''), 'updated_at': time.time(), 'videos': videos}


def view():
    linked = trending_videos.sources()
    cache = trending_titles.decorate(store.read_json(cache_path(), {}))
    trends = store.read_json(trending_videos.cache_path(), {}) or {}
    hidden = trending_videos.hidden_ids()
    cards = []
    for identity in linked:
        entry = cache.get(identity)
        if not entry:
            continue
        for rank, video in enumerate(entry['videos'], 1):
            if video['id'] in hidden:
                continue
            cards.append({**video, 'rank': rank, 'competitor_id': identity, 'competitor_name': entry['name'],
                          'subscribers': (trends.get(identity) or {}).get('subscribers'), 'updated_at': entry['updated_at']})
    cards.sort(key=lambda v: -v['views'])
    # a film uploaded again under a new id shows once (trending_videos.unique)
    cards = trending_videos.unique(cards, trending_videos.hidden_keys(cache, hidden) | trending_videos.hidden_keys(trends, hidden))
    with LOCK:
        running, errors, progress = RUNNING, list(ERRORS), dict(PROGRESS)
    wait = max(0, int(COOLDOWN - (time.time() - LAST_START)))
    return {'videos': cards, 'competitor_icons': {identity: trending_videos.icon_link(identity, source['icon_url'])
                                                  for identity, source in linked.items() if source.get('icon_url')},
            'running': running, 'errors': errors, 'progress': progress, 'competitors': len(linked),
            'checked': sum(i in cache for i in linked), 'retry_after': wait,
            'last_refresh': max((e.get('updated_at', 0) for e in cache.values() if isinstance(e, dict)), default=0) or None}


def find(identity):
    """(video, channel name) of a popular film kept here, for «Використати ідею»."""
    linked = trending_videos.sources()
    for competitor, entry in (store.read_json(cache_path(), {}) or {}).items():
        if competitor not in linked:
            continue
        for video in entry.get('videos', []):
            if video.get('id') == identity:
                return video, entry.get('name', '')
    return None, None


def refresh():
    """Reads every competitor's popular films again, one channel at a time (YouTube stops answering an address that
    asks too fast), only when the author presses ↻."""
    global RUNNING, LAST_START, ERRORS
    linked = trending_videos.sources()
    with LOCK:
        now = time.time()
        if RUNNING or now - LAST_START < COOLDOWN:
            return {'running': RUNNING, 'retry_after': max(0, COOLDOWN - int(now - LAST_START))}
        if not linked:
            return {'running': False}
        RUNNING, LAST_START, ERRORS = True, now, []
        PROGRESS.update(done=0, total=len(linked))

    def work():
        global RUNNING
        try:
            import youtube_api
            secret = youtube_api.key()
            cache = store.read_json(cache_path(), {}) or {}
            for identity, source in linked.items():
                try:
                    cache[identity] = collect(identity, secret)
                    store.atomic_json(cache_path(), cache)
                except Exception:
                    with LOCK:
                        ERRORS.append(source.get('name', identity) + ': YouTube тимчасово не надав популярні відео')
                with LOCK:
                    PROGRESS['done'] += 1
            try:
                trending_titles.update([v for identity, entry in cache.items() if identity in linked for v in entry['videos']])
            except Exception:
                with LOCK:
                    ERRORS.append('Не вдалося перекласти заголовки. Натисніть ↻, щоб повторити')
        finally:
            with LOCK:
                RUNNING = False
    threading.Thread(target=work, name='youtube-popular', daemon=True).start()
    return {'running': True}


def busy():
    with LOCK:
        return RUNNING

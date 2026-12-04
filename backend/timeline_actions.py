"""Timeline actions of a project: every edit the editor, the agents and the montage operations make (apply_universal_action), with the joins and text bindings they keep. Moved out of store.py (4 December 2026).

Import it through ``store``, which re-exports every name here; facade names are reached as ``store.NAME`` so tests
and callers that patch ``store`` keep working."""
from __future__ import annotations

import copy
import math
import re
import threading
import uuid
from pathlib import Path

import display_text
import graphics
import joins
import typography
from studio_errors import StudioError

import store


def frame_background(layer_id: str, start: float, end: float, *, title: str = 'Чорний фон') -> dict:
    return {'layer_id': layer_id, 'kind': 'animation', 'content_type': 'shape', 'title': title,
            'start': start, 'duration': end - start, 'color': '#000000', 'opacity': 1,
            'x': .5, 'y': .5, 'width': 1, 'height': 1, 'frame_background': True}


def apply_universal_action(project: dict, action: str, payload: dict) -> bool:
    if action=='set_layer_contrast':
        layer=store.layer_by_id(project,str(payload.get('layer_id')))
        if not any(c.get('kind') in {'video','image'} for c in layer['clips']): raise StudioError('На доріжці немає відео чи зображення')
        if 'enabled' in payload:
            if not isinstance(payload['enabled'],bool): raise StudioError('Невірний стан контрастності')
            layer['contrast_enabled']=payload['enabled']
        if 'amount' in payload:
            layer['contrast_amount']=round(store.finite_float(payload['amount'],.5,2,'Контрастність має бути від 50 до 200%'),2)
        return True
    if action=='set_layer_brightness':   # beside the contrast of a stream's layer (user, 3 December 2026)
        layer=store.layer_by_id(project,str(payload.get('layer_id')))
        if not any(c.get('kind') in {'video','image'} for c in layer['clips']): raise StudioError('На доріжці немає відео чи зображення')
        if 'enabled' in payload:
            if not isinstance(payload['enabled'],bool): raise StudioError('Невірний стан яскравості')
            layer['brightness_enabled']=payload['enabled']
        if 'amount' in payload:
            layer['brightness_amount']=round(store.finite_float(payload['amount'],.5,1.5,'Яскравість має бути від 50 до 150%'),2)
        return True
    if action=='set_layer_correction':   # «Корекція»: contrast, brightness and sharpness behind one switch (3 December 2026)
        layer=store.layer_by_id(project,str(payload.get('layer_id')))
        if not any(c.get('kind') in {'video','image'} for c in layer['clips']): raise StudioError('На доріжці немає відео чи зображення')
        limits={'contrast':(.5,2,'Контраст має бути від 50 до 200%'),'brightness':(.5,1.5,'Яскравість має бути від 50 до 150%'),'sharpness':(0,1,'Різкість має бути від 0 до 100%')}
        values={key:round(store.finite_float(payload[key],*limits[key]),2) for key in limits if key in payload}
        if 'enabled' in payload and not isinstance(payload['enabled'],bool): raise StudioError('Невірний стан корекції')
        for key,value in values.items():layer[key+'_amount']=value
        if 'enabled' in payload:
            for key in limits:layer[key+'_enabled']=payload['enabled']
        return True
    if action=='set_layer_tone':
        # «Корекція» of a layer, the thumbnail's five sliders (user, 4 December 2026: «таку саму на таймлайн… ідентично»):
        # brightness, shadows, highlights and contrast −100..100, sharpness 0..100; it takes the place of the older
        # contrast, brightness and sharpness of the layer (engine/visual_effects.tone_filters)
        layer=store.layer_by_id(project,str(payload.get('layer_id')))
        if not any(c.get('kind') in {'video','image'} for c in layer['clips']): raise StudioError('На доріжці немає відео чи зображення')
        if 'enabled' in payload and not isinstance(payload['enabled'],bool): raise StudioError('Невірний стан корекції')
        if 'tone' in payload:
            tone=payload['tone']
            if not isinstance(tone,dict) or set(tone)-{'brightness','shadows','highlights','contrast','saturation','sharpness'}: raise StudioError('Невірні значення корекції')
            current=dict(layer.get('tone') or {})
            for key,value in tone.items():
                low=0 if key=='sharpness' else -100
                current[key]=round(store.finite_float(value,low,100,'Корекція має бути від −100 до 100'))
            layer['tone']={k:v for k,v in current.items() if v}
        if 'enabled' in payload:layer['tone_enabled']=payload['enabled']
        for key in ('contrast','brightness','sharpness'):layer.pop(key+'_enabled',None)
        return True
    if action=='set_layer_sharpness':   # with the contrast and brightness of a layer (user, 3 December 2026)
        layer=store.layer_by_id(project,str(payload.get('layer_id')))
        if not any(c.get('kind') in {'video','image'} for c in layer['clips']): raise StudioError('На доріжці немає відео чи зображення')
        if 'enabled' in payload:
            if not isinstance(payload['enabled'],bool): raise StudioError('Невірний стан різкості')
            layer['sharpness_enabled']=payload['enabled']
        if 'amount' in payload:
            layer['sharpness_amount']=round(store.finite_float(payload['amount'],0,1,'Різкість має бути від 0 до 100%'),2)
        return True
    if action=='set_layer_mute':
        if not isinstance(payload.get('muted'),bool):raise StudioError('Invalid mute state')
        layer=store.layer_by_id(project,str(payload.get('layer_id')))
        if not any(c['kind'] in {'audio','video'} for c in layer['clips']):raise StudioError('This layer has no sound')
        layer['muted']=payload['muted']
        return True
    if action=='set_layer_hidden':
        # the eye of a picture row (user, 2 November 2026: «глазик… щоб виключити цю лінію»): hidden in the preview and
        # left out of the export, kept on the timeline; the row's sound goes with its picture
        if not isinstance(payload.get('hidden'),bool):raise StudioError('Invalid visibility state')
        layer=store.layer_by_id(project,str(payload.get('layer_id')))
        if not any(c['kind']!='audio' for c in layer['clips']):raise StudioError('This layer has no picture')
        if payload['hidden']:layer['hidden']=True
        else:layer.pop('hidden',None)
        return True
    if action=='set_project_font':
        try:family=graphics.validate({'font_family':payload.get('font_family')})['font_family']
        except (ValueError,TypeError) as error:raise StudioError(str(error))
        project['font_family']=family
        for track in project['tracks']:
            for clip in track['clips']:
                if clip['kind']=='text' or clip.get('content_type')=='text':typography.reflow(project,clip,family)
        return True
    if action=='set_join_transition':
        try:
            _,_,outgoing,_=joins.boundary(project,payload.get('from_ref'),payload.get('to_ref'))
            # a video with no frames left for the transition holds its last picture through it (joins.held_source)
            joins.set_transition(project,payload)
        except (ValueError,TypeError,KeyError) as error:raise StudioError(str(error))
        if getattr(store._EDIT,'joins',None) is not None:store._EDIT.joins=True   # its lead, as the next read would give it
        return True
    if action=='reorder_stack':
        groups=project.get('scene_groups',[])
        def resolve(ref):
            if ref=='scenes':wanted={cid for g in groups if g.get('role')!='overlay' for cid in g['clip_ids']}
            elif isinstance(ref,str) and ref.startswith('group:'):
                g=next((g for g in groups if g['id']==ref[6:]),None)
                if not g:raise StudioError('Stack group not found',404)
                wanted=set(g['clip_ids'])
            elif isinstance(ref,str) and ref.startswith('layer:'):
                return {store.layer_by_id(project,ref[6:])['id']}
            else:raise StudioError('Invalid stack reference')
            return {t['id'] for t in project['tracks'] if any(c['id'] in wanted for c in t['clips'])}
        source=resolve(payload.get('source'));target=resolve(payload.get('target'))
        if not source or not target or source.intersection(target):raise StudioError('Invalid stack destination')
        moving=[t for t in project['tracks'] if t['id'] in source]
        remaining=[t for t in project['tracks'] if t['id'] not in source]
        positions=[i for i,t in enumerate(remaining) if t['id'] in target]
        index=max(positions)+1 if payload.get('above') is True else min(positions)
        project['tracks']=remaining[:index]+moving+remaining[index:]
        store.recompute_universal_duration(project)
        return True
    if action in {'group_clips','ungroup_clips','update_group','move_group','delete_group'}:
        store.apply_group_action(project,action,payload)
        if action == 'group_clips' and payload.get('default_background') is True:
            group = project['scene_groups'][-1]
            members = set(group['clip_ids'])
            tracks = project['tracks']
            visuals = [(index, clip) for index, track in enumerate(tracks) for clip in track['clips']
                       if clip['id'] in members and clip['kind'] != 'audio']
            if group['role'] == 'scene' and visuals and not any(c.get('frame_background') for _, c in visuals):
                start = min(clip['start'] for _, clip in visuals)
                end = max(clip['start'] + clip['duration'] for _, clip in visuals)
                index = visuals[0][0]
                store.apply_universal_action(project, 'add_layer', {'name': 'Чорний фон', 'to_index': index})
                background = store.frame_background(tracks[index]['id'], start, end)
                store.apply_universal_action(project, 'add_clip', {**background, 'group_id': group['id']})
        store.recompute_universal_duration(project)
        store._reconcile_joins(project)
        return True
    supported = {"repeat_clip", "fill_loop", "fill_loop_fitted", "replace_layer_video", "add_layer", "add_capcut_effect", "remove_layer", "move_layer", "update_layer", "add_clip", "move_clip", "trim_clip", "split_clip", "replace_clip_asset", "set_clip_volume", "set_transition", "delete_clip", "update_clip"}
    if action not in supported or action == "set_transition" and "clip_id" not in payload:
        return False
    layers = project["tracks"]
    if action == "add_layer":
        if len(layers) >= 2000:
            raise StudioError("Досягнуто межі шарів")
        name = str(payload.get("name") or f"Шар {len(layers) + 1}").strip()[:80]
        if not name:
            raise StudioError("Назва шару порожня")
        layer = {"id": uuid.uuid4().hex[:12], "name": name, "type": "universal", "z_index": len(layers), "clips": []}
        index = int(payload.get("to_index", len(layers)))
        if not 0 <= index <= len(layers):
            raise StudioError("Невірне місце шару")
        layers.insert(index, layer)
    elif action == "remove_layer":
        if len(layers) <= 1:
            raise StudioError("Останній шар не можна видалити")
        layers.remove(store.layer_by_id(project, str(payload["layer_id"])))
    elif action == "add_capcut_effect":
        # a CapCut effect (user, 14 November 2026): on one frame its row stands right above that frame's rows, on the
        # whole film (or a stretch of it) right under the channel plate, so it acts on everything below it
        name = payload.get("effect")
        if name not in store.capcut_effects():
            raise StudioError("Невідомий ефект CapCut")
        overlay = {cid for g in project.get("scene_groups", []) if g.get("role") == "overlay" for cid in g.get("clip_ids", [])}
        plate_index = next((i for i, l in enumerate(layers) if any(c["id"] in overlay for c in l.get("clips", []))), len(layers))
        if payload.get("group_id"):
            group = next((g for g in project.get("scene_groups", []) if g["id"] == payload["group_id"] and g.get("role") != "overlay"), None)
            if not group:
                raise StudioError("Кадр не знайдено", 404)
            members = set(group["clip_ids"])
            clips = [c for l in layers for c in l.get("clips", []) if c["id"] in members and c.get("kind") != "audio"]
            if not clips:
                raise StudioError("У кадрі немає зображення для ефекту")
            start = min(float(c["start"]) for c in clips)
            end = max(float(c["start"]) + float(c["duration"]) for c in clips)
            index = min(plate_index, max(i for i, l in enumerate(layers) if any(c["id"] in members for c in l.get("clips", []))) + 1)
            if payload.get("above_clip"):
                # on the frame's background only, under its words and graphics (user, 25 November 2026: «не на цілий
                # кадр, а… на фон… в кадрі»)
                below = next((i for i, l in enumerate(layers) if any(c["id"] == payload["above_clip"] and c["id"] in members for c in l.get("clips", []))), None)
                if below is None:
                    raise StudioError("Фон кадру для ефекту не знайдено", 404)
                index = below + 1
        else:
            film = [c for l in layers for c in l.get("clips", []) if c.get("kind") != "audio" and c["id"] not in overlay]
            start = store.finite_float(payload.get("start", 0), 0, store.MAX_SECONDS, "Невірний початок ефекту")
            end = store.finite_float(payload.get("end", max((float(c["start"]) + float(c["duration"]) for c in film), default=0)), 0, store.MAX_SECONDS, "Невірний кінець ефекту")
            index = plate_index
        if end - start < .1:
            raise StudioError("Ефект надто короткий")
        title = "CapCut · " + store.capcut_effects()[name]["name"]
        layer = {"id": uuid.uuid4().hex[:12], "name": title, "type": "universal", "z_index": index, "clips": []}
        layers.insert(index, layer)
        clip = {"id": uuid.uuid4().hex[:12], "kind": "animation", "asset_id": None, "start": round(start, 3), "duration": round(end - start, 3),
                "trim_start": 0.0, "volume": 0.0, "title": title, "text": "", "content_type": "capcut_effect", "capcut_effect": name,
                "color": "#101114", "transition": {"type": "cut", "duration": 0.0}, "x": .5, "y": .5, "width": 1.0, "height": 1.0,
                "scale": 1.0, "opacity": 1.0, "keyframes": [], "easing": "linear"}
        if payload.get("opacity") is not None:
            # the effect's strength: a light touch keeps a frame alive without covering it (user, 25 November 2026:
            # «їх силу, якщо потрібно їх не сильно насичено робити»)
            clip["opacity"] = round(store.finite_float(payload["opacity"], .05, 1, "Сила ефекту від 5 до 100%"), 3)
        layer["clips"].append(clip)
        if payload.get("group_id"):
            group["clip_ids"].append(clip["id"])
    elif action == "move_layer":
        layer = store.layer_by_id(project, str(payload["layer_id"]))
        index = int(payload["to_index"])
        if not 0 <= index < len(layers):
            raise StudioError("Невірне місце шару")
        layers.remove(layer)
        layers.insert(index, layer)
    elif action == "update_layer":
        layer = store.layer_by_id(project, str(payload["layer_id"]))
        name = str(payload.get("name", "")).strip()[:80]
        if not name:
            raise StudioError("Назва шару порожня")
        layer["name"] = name
    elif action == "fill_loop_fitted":
        layer = store.layer_by_id(project, str(payload.get('layer_id') or ''))
        clips = sorted(layer.get('clips', []), key=lambda c: float(c.get('start', 0)))
        if not clips or any(c.get('kind') != 'video' or not c.get('stream_looped') or c.get('asset_id') != clips[0].get('asset_id') for c in clips):
            raise StudioError('Потрібна доріжка із зацикленим відео.')
        asset = store.resolve_asset(project, str(payload.get('asset_id') or ''))
        if asset.get('kind') != 'video': raise StudioError('Потрібен відеофайл.')
        end = max((float(c.get('start',0))+float(c.get('duration',0)) for t in layers for c in t.get('clips',[]) if c.get('kind')=='audio'),default=0)
        if abs(end-float(payload.get('audio_end',0))) > .001: raise StudioError('Тривалість музики змінилася.')
        count = int(payload.get('count') or 0); start = float(clips[0]['start'])
        if count < 2 or count > 20000 or end <= start: raise StudioError('Невірна кількість повторів.')
        period = (end-start)/count; available = store.media_duration(Path(asset['path']))
        if not available or abs(available-period) > .12: raise StudioError('Тривалість підготовленого відео не збігається.')
        result = []
        for i in range(count):
            a = round(start+i*period, 3); b = round(start+(i+1)*period, 3)
            item = copy.deepcopy(clips[0]); item.update(id=clips[i]['id'] if i < len(clips) else uuid.uuid4().hex[:12], asset_id=asset['id'], title=asset['name'], start=a, duration=round(b-a,3), trim_start=0.0)
            result.append(item)
        layer['clips'] = result
    elif action == "fill_loop":
        layer = store.layer_by_id(project, str(payload.get('layer_id') or ''))
        clips = sorted(layer.get('clips', []),key=lambda c:float(c.get('start',0)))
        if not clips or any(c.get('kind')!='video' or c.get('stream_looped') is not True for c in clips):
            raise StudioError('Спочатку зацикліть відео на цій доріжці.')
        first=clips[0];period=float(first.get('duration') or 0)
        if period < .1 or any(c.get('asset_id')!=first.get('asset_id') or (abs(float(c.get('duration') or 0)-period)>.002 and (i!=len(clips)-1 or not .1<=float(c.get('duration') or 0)<period)) or abs(float(c.get('trim_start') or 0)-float(first.get('trim_start') or 0))>.002 for i,c in enumerate(clips)):
            raise StudioError('Для заповнення потрібні однакові повтори відео.')
        if any(abs(float(b['start'])-(float(a['start'])+period))>.005 for a,b in zip(clips,clips[1:])):
            raise StudioError('Між наявними повторами є проміжок.')
        audio_end=max((float(c.get('start',0))+float(c.get('duration',0)) for t in layers for c in t.get('clips',[]) if c.get('kind')=='audio'),default=0)
        if audio_end > store.MAX_SECONDS: raise StudioError('Музика довша за підтримувану тривалість.')
        end=float(clips[-1]['start'])+float(clips[-1]['duration'])
        if audio_end-end < .1: raise StudioError('Відео вже заповнює тривалість музики.')
        if float(clips[-1]['duration']) < period:
            extra=min(period-float(clips[-1]['duration']),audio_end-end)
            clips[-1]['duration']=round(float(clips[-1]['duration'])+extra,3);end=round(end+extra,3)
        if len(clips)+math.ceil((audio_end-end)/period)>20000: raise StudioError('Забагато повторів на таймлайні.')
        while audio_end-end >= .1:
            length=min(period,audio_end-end)
            item=copy.deepcopy(first);item.update(id=uuid.uuid4().hex[:12],start=round(end,3),duration=round(length,3))
            item['keyframes']=[k for k in item.get('keyframes',[]) if float(k.get('time',0))<=length]
            clips.append(item);end=round(end+length,3)
        layer['clips']=clips
    elif action == "repeat_clip":
        layer, original = store.clip_by_id(project, str(payload["clip_id"]))
        # sound repeats too, and a long 24/7 loop may hold many repeats: they are references to one file (user,
        # 29 November 2026: «це ж просто посилання на те саме відео і музику», 11:53 of a 3-second loop)
        if original.get("kind") not in {"video", "audio"} or len(layer.get("clips", [])) != 1:
            raise StudioError("Для повтору виберіть окремий кліп відео чи звуку")
        asset = store.resolve_asset(project, str(payload["asset_id"]))
        if asset.get("kind") != original.get("kind"): raise StudioError("Матеріал повтору має бути того самого типу")
        period = store.finite_float(payload.get("period"), .1, store.MAX_SECONDS, "Невірна тривалість повтору")
        total = store.finite_float(payload.get("duration"), .1, store.MAX_SECONDS, "Невірна тривалість ролика")
        available = store.media_duration(Path(asset["path"]))
        if not available or period > available + .001: raise StudioError("Повтор довший за відео")
        count = math.ceil(total / period - 1e-9)
        if count > 20000: raise StudioError("Забагато повторів на таймлайні")
        clips=[]
        for index in range(count):
            item=copy.deepcopy(original)
            item.update(id=original['id'] if index==0 else uuid.uuid4().hex[:12], asset_id=asset['id'],
                        title=asset['name'], start=round(float(original['start'])+index*period, 3),
                        duration=round(min(period,total-index*period), 3), trim_start=0.0)
            if payload.get('stream_looped') is True:
                item['stream_looped']=True
                item['keyframes']=[point for point in item.get('keyframes',[]) if float(point.get('time',0)) <= item['duration']]
            else:
                item['keyframes']=[]
            clips.append(item)
        layer['clips']=clips
    elif action == "add_clip":
        layer = store.layer_by_id(project, str(payload["layer_id"]))
        kind = str(payload.get("kind") or payload.get("type") or "")
        if kind not in {"video", "image", "text", "animation", "audio"}:
            raise StudioError("Невідомий тип кліпу")
        start = store.finite_float(payload.get("start", 0), 0, store.MAX_SECONDS, "Невірний початок кліпу")
        duration = store.finite_float(payload.get("duration", 5), .1, store.MAX_SECONDS, "Невірна тривалість кліпу")
        asset = store.resolve_asset(project, payload["asset_id"]) if payload.get("asset_id") else None
        content_type = str(payload.get("content_type") or ("image" if asset else "shape")) if kind == "animation" else None
        needed_kind = "image" if kind == "animation" and content_type == "image" else kind if kind in {"video", "image", "audio"} else None
        if needed_kind and (asset is None or asset["kind"] != needed_kind):
            raise StudioError("Тип матеріалу не відповідає кліпу")
        if kind == "animation" and content_type not in {"text", "image", "shape", "gradient", "capcut_effect", "code"}:
            raise StudioError("Невідомий тип анімації")
        if content_type == "code":
            import motion_code
            motion_code.validate(payload.get("code"))
        if content_type == "capcut_effect" and payload.get("capcut_effect") not in store.capcut_effects():
            raise StudioError("Невідомий ефект CapCut")
        if kind in {"video", "audio"}:
            trim_start = store.finite_float(payload.get("trim_start", 0), 0, store.MAX_SECONDS, "Invalid source offset")
            available = store.media_duration(Path(asset["path"])) if asset else None
            if available and trim_start >= available:
                raise StudioError("Source offset is after the end of the file")
            if available and trim_start + duration > available:
                duration = available - trim_start
        else:
            trim_start = 0.0
        if duration < .1:
            raise StudioError("Кліп надто короткий")
        title = str(payload.get("title") or (asset["name"] if asset else "Новий кліп")).strip()[:120]
        text = str(payload.get("text") or (title if kind == "text" else ""))
        if kind=='text' or kind=='animation' and content_type=='text':text=display_text.clean(text)
        if kind == "text" and not text.strip() or kind == "animation" and content_type == "text" and not text.strip():
            raise StudioError("Введіть текст кліпу")
        preset, preset_duration = store.validated_preset(payload.get("preset"), payload.get("preset_duration"), duration)
        default_color = "#ffffff" if kind == "text" or kind == "animation" and content_type == "text" else "#f0b429" if kind == "animation" else "#101114"
        clip = {"id": uuid.uuid4().hex[:12], "kind": kind, "asset_id": asset["id"] if asset else None, "start": round(start, 3), "duration": round(duration, 3), "trim_start": 0.0, "volume": store.finite_float(payload.get("volume", 0 if kind == "video" else 1), 0, 1.5, "Невірна гучність"), "title": title, "text": text, "content_type": content_type, "color": str(payload.get("color", default_color)), "transition": {"type": "cut", "duration": 0.0}, "x": store.finite_float(payload.get("x", .5), -2, 2), "y": store.finite_float(payload.get("y", .5), -2, 2), "width": store.finite_float(payload.get("width", 1), .01, 4), "height": store.finite_float(payload.get("height", 1), .01, 4), "scale": store.finite_float(payload.get("scale", 1), .05, 8), "opacity": store.finite_float(payload.get("opacity", 1), 0, 1), "preset": preset, "preset_duration": preset_duration, "keyframes": store.validated_keyframes(payload.get("keyframes", []), duration)}
        clip["trim_start"] = trim_start
        if kind == "animation" and content_type == "shape" and payload.get("frame_background") is True:
            clip["frame_background"] = True
        if content_type == "capcut_effect":
            clip["capcut_effect"] = payload["capcut_effect"]
        if content_type == "code":
            clip["code"] = payload["code"]
            clip["code_words"] = store._code_words(payload.get("code_words"))
            clip["code_assets"] = store._code_assets(project, payload.get("code_assets"))
        if payload.get("accent_motion") in ("still", "fade"):
            clip["accent_motion"] = payload["accent_motion"]
        style_defaults={}
        if kind=='text' or content_type=='text':
            config=store.read_channel_settings(store.get_channel_folder(project['channel_id'],include_disabled=True),{}) if project.get('channel_id') else {}
            style_defaults=dict(config.get('typography',{}))
            if payload.get('text_role') in ('accent','label') and style_defaults.get('accent_font_family'):
                style_defaults['font_family']=style_defaults['accent_font_family']
        try:clip.update(graphics.validate({**style_defaults,**payload}))
        except (ValueError,TypeError) as error:raise StudioError(str(error))
        if (kind=='text' or content_type=='text') and project.get('font_family'):
            clip['font_family']=project['font_family']
        elif style_defaults.get('unified') is True:
            clip['font_family'] = style_defaults['font_family']
        # a clip glued to a photo takes the photo's motion curve (montage_ops), any other the project's
        clip["easing"] = payload["easing"] if payload.get("easing") in {"linear", "ease_in", "ease_out", "ease_in_out"} else project.get("settings", {}).get("motion_easing", "ease_in_out")
        if "font_size" in payload:
            clip["font_size"] = store.finite_float(payload["font_size"], 8, 300)
        if "text_words" in payload:
            if kind != "text" and content_type != "text":
                raise StudioError("Timed words require a text clip")
            clip["text_words"] = store.validated_text_layout(display_text.clean_words(payload["text_words"]), text, duration)
        if layer["clips"]:
            if len(layers) >= 2000:
                raise StudioError("Досягнуто межі шарів")
            layer = {"id": uuid.uuid4().hex[:12], "name": title or f"Шар {len(layers) + 1}", "type": "universal", "clips": []}
            layers.append(layer)
        layer["clips"].append(clip)
        store.apply_text_binding(project,clip,payload)
        if payload.get('group_id'):
            group=next((g for g in project.get('scene_groups',[]) if g['id']==payload['group_id']),None)
            if not group:raise StudioError('Frame group not found',404)
            group['clip_ids'].append(clip['id'])
            if payload.get('under_text') is True:
                # a background (motion code that fills the frame) lies under the frame's words, never over them (user,
                # 25 November 2026: «124 текстовая вставка просто исчезла»: a deep-field background covered its text)
                members=set(group['clip_ids'])
                texts=[i for i,l in enumerate(layers) if l is not layer and any(c['id'] in members and (c.get('kind')=='text' or c.get('content_type')=='text') for c in l.get('clips',[]))]
                if texts:
                    layers.remove(layer)
                    layers.insert(min(i for i in texts if i < len(layers) + 1), layer)
        else:
            # a clip the agent named for its frame («K020 градієнт») but forgot to group goes into that frame's group, not
            # onto a loose row of its own (user, 22 November 2026: «це мало бути в кадрі все»)
            named=re.match(r'K(\d{3}) ',str(clip.get('title') or ''))
            group=named and next((g for g in project.get('scene_groups',[]) if g.get('title')==f"Кадр {int(named.group(1))}" and g.get('role','scene')=='scene'),None)
            if group:group['clip_ids'].append(clip['id'])
            # a Razgon frame block is its frame from the moment it is added, its group made in the same action: added
            # and grouped in two batches, the editor showed the blocks a moment as loose rows each with a gap mark
            # (user, 25 November 2026: «так не має бути взагалі… Кожен кадр має працювати окремо… легко, зручно і просто»)
            block=re.fullmatch(r'Razgon · кадр (\d{3})',str(clip.get('title') or ''))
            if block and not group:
                frame=f"Кадр {int(block.group(1))}"
                own=next((g for g in project.get('scene_groups',[]) if g.get('title')==frame and g.get('role','scene')=='scene'),None)
                if own:own['clip_ids'].append(clip['id'])
                else:project.setdefault('scene_groups',[]).append(dict(id=uuid.uuid4().hex[:12],title=frame,clip_ids=[clip['id']],role='scene'))
    elif action == "move_clip":
        old_layer, clip = store.clip_by_id(project, str(payload["clip_id"]))
        target = store.layer_by_id(project, str(payload.get("to_layer_id", old_layer["id"])))
        start = store.finite_float(payload.get("start", clip["start"]), 0, store.MAX_SECONDS, "Невірне місце кліпу")
        clip["start"] = round(start, 3)
        if target is not old_layer and target["clips"]:
            index = layers.index(target)
            layers.remove(old_layer)
            layers.insert(index, old_layer)
        elif target is not old_layer:
            old_layer["clips"].remove(clip)
            target["clips"].append(clip)
            layers.remove(old_layer)
    elif action == "trim_clip":
        _, clip = store.clip_by_id(project, str(payload["clip_id"]))
        start = store.finite_float(payload.get("trim_start", clip.get("trim_start", 0)), 0, store.MAX_SECONDS, "Невірний початок обрізання")
        duration = store.finite_float(payload.get("duration", clip["duration"]), .1, store.MAX_SECONDS, "Невірна тривалість кліпу")
        if clip.get("asset_id") and clip["kind"] in {"video", "audio"}:
            asset = store.resolve_asset(project, clip["asset_id"])
            available = store.media_duration(Path(asset["path"]))
            if available and start + duration > available + .05:
                raise StudioError("Обрізання виходить за кінець файлу")
        clip["trim_start"] = round(start, 3)
        clip["duration"] = round(duration, 3)
        if clip.get("preset"):
            clip["preset_duration"] = min(float(clip.get("preset_duration", 0)), duration)
        clip["keyframes"] = [point for point in clip.get("keyframes", []) if float(point["time"]) <= duration]
    elif action == "split_clip":
        layer, clip = store.clip_by_id(project, str(payload["clip_id"]))
        at = store.finite_float(payload["at"], 0, store.MAX_SECONDS, "Невірне місце поділу")
        offset = at - float(clip["start"])
        if not .05 <= offset <= float(clip["duration"]) - .05:
            raise StudioError("Місце поділу має бути всередині кліпу")
        second = copy.deepcopy(clip)
        second["id"] = uuid.uuid4().hex[:12]
        second["preset"] = None
        second["preset_duration"] = 0.0
        second["start"] = round(at, 3)
        second["duration"] = round(float(clip["duration"]) - offset, 3)
        if clip["kind"] in {"video", "audio"}:
            second["trim_start"] = round(float(clip.get("trim_start", 0)) + offset, 3)
        second["keyframes"] = [{**point, "time": round(float(point["time"]) - offset, 3)} for point in clip.get("keyframes", []) if float(point["time"]) >= offset]
        clip["keyframes"] = [point for point in clip.get("keyframes", []) if float(point["time"]) < offset]
        clip["duration"] = round(offset, 3)
        layers.insert(layers.index(layer) + 1, {"id": uuid.uuid4().hex[:12], "name": second.get("title") or "Кадр", "type": "universal", "clips": [second]})
    elif action == "replace_layer_video":
        layer = store.layer_by_id(project, str(payload.get('layer_id') or ''))
        old_id = str(payload.get('old_asset_id') or '')
        asset = store.resolve_asset(project, str(payload.get('asset_id') or ''))
        if asset.get('kind') != 'video': raise StudioError('Потрібен відеофайл.')
        clips = [c for c in layer.get('clips', []) if c.get('kind') == 'video' and c.get('asset_id') == old_id]
        if not clips: raise StudioError('Відео більше немає на доріжці.')
        available = store.media_duration(Path(asset['path']))
        if not available or any(float(c.get('trim_start') or 0) + float(c.get('duration') or 0) > available + .12 for c in clips):
            raise StudioError('Нове відео коротше за кліпи на доріжці.')
        for clip in clips:
            clip['asset_id'] = asset['id']
            clip['title'] = asset['name']
    elif action == "replace_clip_asset":
        _, clip = store.clip_by_id(project, str(payload["clip_id"]))
        asset = store.resolve_asset(project, payload["asset_id"])
        required = "image" if clip["kind"] == "animation" and clip.get("content_type") == "image" else clip["kind"]
        if required not in {"video", "image", "audio"} or asset["kind"] != required:
            raise StudioError("Тип матеріалу не відповідає кліпу")
        clip["asset_id"] = asset["id"]
        clip["title"] = asset["name"]
        clip["trim_start"] = 0.0
        if clip["kind"] in {"video", "audio"}:
            available = store.media_duration(Path(asset["path"]))
            if available:
                clip["duration"] = round(min(float(clip["duration"]), available), 3)
    elif action == "set_clip_volume":
        _, clip = store.clip_by_id(project, str(payload["clip_id"]))
        if clip["kind"] not in {"video", "audio"}:
            raise StudioError("Гучність доступна для відео та звуку")
        clip["volume"] = round(store.finite_float(payload["volume"], 0, 1.5, "Невірна гучність"), 3)
    elif action == "set_transition":
        layer, clip = store.clip_by_id(project, str(payload["clip_id"]))
        if clip["kind"] == "audio":
            raise StudioError("Перехід доступний лише для візуальних кліпів")
        kind = str(payload.get("type", payload.get("transition_type", "cut")))
        if kind not in {"cut", "crossfade", "swipe"}:
            raise StudioError("Невідомий перехід")
        duration = store.finite_float(payload.get("duration", 0 if kind == "cut" else .3), 0, min(5, float(clip["duration"])), "Невірна тривалість переходу")
        if kind != "cut":
            following = sorted((item for track in layers for item in track["clips"] if item["id"] != clip["id"] and item["kind"] != "audio" and float(item["start"]) >= float(clip["start"])), key=lambda item: float(item["start"]))
            if not following:
                raise StudioError("Додайте наступний візуальний кадр")
            gap = float(following[0]["start"]) - (float(clip["start"]) + float(clip["duration"]))
            if not (abs(gap) <= .05 or gap <= -duration + .05):
                raise StudioError("Для переходу поставте кліпи поруч або перекрийте їх")
        clip["transition"] = {"type": kind, "duration": round(duration, 3)}
    elif action == "delete_clip":
        layer, clip = store.clip_by_id(project, str(payload["clip_id"]))
        layer["clips"].remove(clip)
        if len(layers) > 1 and not layer["clips"]:
            layers.remove(layer)
    elif action == "update_clip":
        _, clip = store.clip_by_id(project, str(payload["clip_id"]))
        changes = payload.get("patch", payload.get("changes", {}))
        if not isinstance(changes, dict) or set(changes) - ({"title", "text", "color", "content_type", "x", "y", "width", "height", "scale", "opacity", "preset", "preset_duration", "keyframes", "font_size", "text_words", "text_role", "source_frame", "source_text", "capcut_effect", "code", "code_words", "code_assets", "easing"} | graphics.FIELDS):
            raise StudioError("Невідоме поле кліпу")
        if "easing" in changes:   # the curve between keyframes, as add_clip takes it (live_montage.frame_camera samples it linear)
            if changes["easing"] not in {"linear", "ease_in", "ease_out", "ease_in_out"}:
                raise StudioError("Невірна крива руху")
            changes = dict(changes)
            clip["easing"] = changes.pop("easing")
        if "code" in changes or "code_words" in changes or "code_assets" in changes:
            if clip.get("content_type") != "code":
                raise StudioError("Код можна змінити лише в шарі моушн-коду")
            import motion_code
            changes = dict(changes)
            if "code" in changes:
                clip["code"] = motion_code.validate(changes.pop("code"))
            if "code_words" in changes:
                clip["code_words"] = store._code_words(changes.pop("code_words"))
            if "code_assets" in changes:
                clip["code_assets"] = store._code_assets(project, changes.pop("code_assets"))
        try:clip.update(graphics.validate(changes))
        except (ValueError,TypeError) as error:raise StudioError(str(error))
        if (clip['kind']=='text' or clip.get('content_type')=='text') and project.get('font_family'):
            clip['font_family']=project['font_family']
        for key in ("x", "y"):
            if key in changes:
                clip[key] = store.finite_float(changes[key], -2, 2)
        for key in ("width", "height"):
            if key in changes:
                clip[key] = store.finite_float(changes[key], .01, 4)
        if "scale" in changes:
            clip["scale"] = store.finite_float(changes["scale"], .05, 8)
        if "opacity" in changes:
            clip["opacity"] = store.finite_float(changes["opacity"], 0, 1)
        if "keyframes" in changes:
            clip["keyframes"] = store.validated_keyframes(changes["keyframes"], float(clip["duration"]))
        if "preset" in changes or "preset_duration" in changes:
            clip["preset"], clip["preset_duration"] = store.validated_preset(changes.get("preset", clip.get("preset")), changes.get("preset_duration", clip.get("preset_duration")), float(clip["duration"]))
        for key in ("title", "text", "color"):
            if key in changes:
                clip[key] = str(changes[key])[:1000 if key == "text" else 120]
        if clip['kind']=='text' or clip.get('content_type')=='text':clip['text']=display_text.clean(clip.get('text',''))
        if "font_size" in changes:
            clip["font_size"] = store.finite_float(changes["font_size"], 8, 300)
        if "text" in changes and "text_words" not in changes:
            clip.pop("text_words", None)
        if "text_words" in changes:
            clip["text_words"] = store.validated_text_layout(display_text.clean_words(changes["text_words"]), clip.get("text", ""), float(clip["duration"]))
        if "content_type" in changes:
            content_type = str(changes["content_type"])
            if clip["kind"] != "animation" or content_type not in {"text", "image", "shape", "gradient"}:
                raise StudioError("Невірний тип анімації")
            clip["content_type"] = content_type
        if "capcut_effect" in changes:
            if clip.get("content_type") != "capcut_effect" or changes["capcut_effect"] not in store.capcut_effects():
                raise StudioError("Невідомий ефект CapCut")
            clip["capcut_effect"] = changes["capcut_effect"]
        store.apply_text_binding(project,clip,changes)
        # the words' places are fractions of the text's box: a narrower box without a new layout squeezed them into one
        # another (user, 3 December 2026, Астрофізика UA K016: «Шляхдостанціїпонад… чому такі кадри погано формуються»)
        if any(key in changes for key in ('font_size','font_family','width','height')) and 'text_words' not in changes:
            typography.reflow(project,clip,project.get('font_family',clip.get('font_family','Golos')))
    store.reconcile_scene_groups(project)
    store._reconcile_joins(project)
    store.recompute_universal_duration(project)
    return True


# Inside apply_action: None outside an edit; False/True whether an action of the edit changed what joins.anchor reads.
_EDIT = threading.local()


def _reconcile_joins(project: dict) -> None:
    """joins.reconcile, with the leads (joins.anchor, the slow half) left to the end of an apply_action: no action of an
    edit reads a lead, and the edit anchors once before it saves."""
    import joins
    if getattr(store._EDIT, "joins", None) is None:
        joins.reconcile(project)
        return
    valid = []
    for join in project.get("join_transitions", []):
        try:
            seam, maximum, _, _ = joins.boundary(project, join["from_ref"], join["to_ref"])
        except (ValueError, KeyError, TypeError):
            continue
        if join["duration"] <= maximum:
            valid.append({**join, "seam": seam})
    if "join_transitions" in project:
        project["join_transitions"] = valid
    store._EDIT.joins = True


def apply_text_binding(project,clip,source):
    for key in ('text_role','source_frame','source_text','adapted'):
        if key in source:clip[key]=copy.deepcopy(source[key])
    if clip.get('text_role') not in (None,'full_frame','caption','label'):raise StudioError('Invalid text role')
    if clip.get('text_role')!='full_frame':return
    expected=clip.get('source_text')
    if project.get('plan_source') and store.project_plan_mode(project) != 'direct':
        plan=store.load_project_plan(project['id'])
        frame=next((f for f in (plan or {}).get('frames',[]) if f['number']==clip.get('source_frame')),None)
        if not frame or frame['format']!='text':raise StudioError('Text frame is missing from the approved plan')
        expected=' '.join(frame['sentences']);clip['source_text']=expected
    # a text adapted for reading (digits, Latin names; montage_ops place «display») shows its own words
    if clip.get('adapted') is True:
        if not clip.get('text','').strip():raise StudioError('A text frame must contain its complete spoken passage')
        return
    if not expected or ' '.join(display_text.clean(expected).split())!=' '.join(clip.get('text','').split()):
        raise StudioError('A text frame must contain its complete spoken passage')
    if clip.get('text_words') and clip['text_words'][0]['start']>.15:
        raise StudioError('A text frame must begin with its first spoken word')

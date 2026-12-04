"""A translated thumbnail: its options, brief, drawing job, publication and recovery. Moved out of languages.py (4 December 2026).

Import it through ``languages``, which re-exports every name here; facade names are reached as ``languages.NAME`` so tests
and callers that patch ``languages`` keep working."""
from __future__ import annotations

import re
import shutil
import time
from pathlib import Path

import language_thumbnails
import store

import languages


def thumbnail_options(pid: str) -> dict:
    import channel_hero
    cid=languages.project_for(pid)['channel_id']
    saved=store.read_json(store.DATA_ROOT/'language-thumbnail-options'/f'{cid}.json',{}) or {}
    hero=channel_hero.info(cid)
    return {"add_flag":saved.get('add_flag') is True, **({'hero_reference':hero} if hero else {})}


def save_thumbnail_options(pid: str, add_flag: bool) -> dict:
    cid=store.load_project(pid)['channel_id']
    if not isinstance(add_flag,bool):raise store.StudioError('Оберіть, чи додавати прапор.',400)
    with languages.LOCK:store.atomic_json(store.DATA_ROOT/'language-thumbnail-options'/f'{cid}.json',{'add_flag':add_flag})
    return languages.thumbnail_options(pid)


def thumbnail_brief(code: str, title: str | None, wishes: str = '', add_flag: bool = False, name: str = 'thumbnail-new.png') -> str:
    country=languages.THUMBNAIL_FLAGS.get(code)
    if add_flag and not country:
        raise store.StudioError('Для цієї мови немає однозначного прапора країни.',400)
    hint = f'\nThe video\'s title in {languages.ENGLISH[code]} is "{title}", if it helps to choose the words.' if title else ''
    if wishes.strip():hint+=f"\nThe author's wishes (in Ukrainian or Russian), they come first:\n{wishes.strip()[:1500]}"
    if add_flag:
        edit=f"""Visually localize this thumbnail for the audience in {country['english']} ({country['code']}).
Use an accurate national flag of {country['english']} ({country['code']}) and recognizable local visual cues.
Make the adaptation clearly noticeable at small YouTube thumbnail size. Choose one or two strong natural elements:
a cap or clothing panel in the national colours, a clothing patch, a familiar local shop sign or storefront,
the surface of a held object, or a suitable background detail. Two complementary national cues are allowed.
A recognizable local store logo may be used where a storefront naturally fits the scene; keep it relevant and avoid
implying sponsorship. Do not change historical facts, factual locations or the story's subject to fit the country.
Integrate each change with its surface's perspective, lighting, texture and the original illustration style.
When the composition has little space, a small round flag badge is a fallback; also find a second natural cue if it
fits without clutter. Prioritize clear audience recognition, legibility and an attractive composition.
Keep the main words, faces and important objects fully visible. Preserve the main subject, characters and visual
style while adapting the text and the chosen visual details. A textless image still needs visual localization."""
    else:
        edit="""Change nothing else: the composition, the characters, the faces, the style, the colours and the background stay exactly
as they are. If there is no text on the picture, return it unchanged."""
    return f"""Edit the attached YouTube thumbnail: translate every word written on it into {languages.ENGLISH[code]}.
Keep the translation as short and punchy as the original, in the same font style, size, colours, outline and position.
The channel's logo, if the picture has one, is a brand mark: keep it exactly as it is, untranslated and in its place.
Keep the bottom-right corner free of any text, logo or badge: YouTube shows the video's length there.{hint}
{edit}
Use the built-in image generation tool and make exactly one image. Save it in the current working directory as "{name}"
and reply only with the saved path."""


def thumbnail(pid: str, code: str, job: dict) -> None:
    import thumbnail_gen
    project = store.load_project(pid)
    selected = job.get('base')
    base = language_thumbnails.version_file(pid, code, selected) if selected else languages.cover(project)
    if not base:
        raise RuntimeError("У випуску ще немає прев'ю")
    work = languages.work_dir(pid, code)
    work.mkdir(parents=True, exist_ok=True)
    languages.progress(pid, job, 20, "OpenRouter малює прев’ю, зазвичай до хвилини")
    name = "thumbnail-new.png"
    (work / name).unlink(missing_ok=True)
    title = ((languages.load_state(pid).get("languages") or {}).get(code) or {}).get("title")
    if selected:
        # Freeze the legacy input too, before publication replaces thumbnail.png.
        snapshot = work / 'thumbnail-edit-base.png'
        shutil.copy2(base, snapshot)
        base = snapshot
        prompt = thumbnail_gen.editing(str(job.get('wishes') or ''), name)
        prompt += f"\nKeep existing text in {languages.LANGUAGES[code][1]} unless the author explicitly requests a text change."
        hero = None
        languages.progress(pid, job, 20, 'OpenRouter вносить правки у вибране прев’ю')
    else:
        prompt=languages.thumbnail_brief(code,title,str(job.get('wishes') or ''),job.get('add_flag') is True,name)
        import channel_hero
        hero,hero_rules=channel_hero.prepare(project,work,job.get('use_hero'))
        prompt+=hero_rules
    # the lines that tell Codex to use its tool and where to save mean nothing to OpenRouter
    prompt = re.sub(r"\n?Use the built-in image generation tool[^\n]*(\n[^\n]*reply only with the saved path\.?)?", "", prompt)
    (work/'thumbnail-prompt.txt').write_text(prompt,encoding='utf-8')
    # drawn by OpenRouter, as the episode's own thumbnails (user, 18 November 2026: Codex's week was out and the
    # translated thumbnails could not be made); the picture to translate and the host go along as references
    import openrouter_images
    drawn = openrouter_images.draw_thumbnail(pid, prompt, [str(base)] + ([str(hero)] if hero else []))
    if job["key"] in languages.CANCEL:
        raise languages.Stop()
    (work / name).write_bytes(drawn["png"])
    (work / "thumbnail-log.txt").write_text(f"OpenRouter {drawn['model']}: ${drawn['cost']}\n", encoding="utf-8")
    job['cost_usd'] = drawn['cost']
    result=languages.publish_thumbnail(pid,code,work/name,job,prompt)
    job['version']=result['number']


def publish_thumbnail(pid: str, code: str, source: Path, job: dict, prompt: str) -> dict:
    result=language_thumbnails.publish(pid,code,source,
        {'job_started':job.get('started_at'),**({'base':job['base']} if job.get('base') else {}),'add_flag':job.get('add_flag') is True,
         'country':languages.THUMBNAIL_FLAGS[code]['code'] if job.get('add_flag') else None},prompt)
    languages.update(pid,lambda data:data.setdefault('languages',{}).setdefault(code,{}).update(
        thumbnail_settings_used={'add_flag':job.get('add_flag') is True,
                                 'country':languages.THUMBNAIL_FLAGS[code]['code'] if job.get('add_flag') else None,'made_at':time.time(),
                                 'version':result['number']}))
    languages.copy_out(store.load_project(pid),code,'thumbnail')
    return result

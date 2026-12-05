"""Read cached visual review and check changed native labels before declaring a run done."""
import json
import re
import subprocess
import sys

import frame_progress
import montage_ops
import native_animation
import store


def approved_razgon(project, numbers):
    """Read real persisted verdicts when a paused session ended between checkpoints."""
    linked = frame_progress.razgon_project(project)
    if not numbers or not linked or not (linked / 'build/review/review.json').is_file():
        return set()
    root = store.YOUTUBE_ROOT / store.razgon_rel()
    try:
        result = subprocess.run([sys.executable,str(root/'tools/frame_review.py'),'--project',str(linked),
                                 'status','--frames',','.join(map(str,sorted(numbers))),'--json'],
                                cwd=root,capture_output=True,text=True,timeout=30)
        if result.returncode not in (0,1):
            return set()
        return set(json.loads(result.stdout)['approved']).intersection(numbers)
    except (subprocess.TimeoutExpired, OSError, TypeError, ValueError, KeyError):
        return set()



def bugs(project, numbers) -> dict:
    """{frame: note} of the frames the review marked as a bug."""
    linked = frame_progress.razgon_project(project)
    if not numbers or not linked or not (linked / 'build/review/review.json').is_file():
        return {}
    root = store.YOUTUBE_ROOT / store.razgon_rel()
    try:
        result = subprocess.run([sys.executable, str(root / 'tools/frame_review.py'), '--project', str(linked), 'status',
                                 '--frames', ','.join(map(str, sorted(numbers))), '--json'], cwd=root, capture_output=True,
                                text=True, timeout=30)
        return {int(n): str(note) for n, note in (json.loads(result.stdout).get('bugs') or {}).items()}
    except (subprocess.TimeoutExpired, OSError, TypeError, ValueError, KeyError):
        return {}


def refresh_stills(project: dict, numbers) -> None:
    """New stills for frames whose sources changed, without Claude: frame_review.py `sheets` keeps a frame's verdict when
    its picture is the same and asks for a look only where it really changed (user, 14 November 2026: «Кадри 6–68 не
    вдалися… так не має бути»: a session fixing frame 61 added PNGs at the end and 39 untouched frames read stale)."""
    linked = frame_progress.razgon_project(project)
    if not numbers or linked is None:
        return
    root = store.YOUTUBE_ROOT / store.razgon_rel()
    try:
        subprocess.run([sys.executable, str(root / 'tools/frame_review.py'), '--project', str(linked), 'sheets',
                        '--frames', ','.join(map(str, sorted(numbers)))], cwd=root, capture_output=True, text=True,
                       timeout=1800)
    except (OSError, subprocess.TimeoutExpired):
        pass

def check(project, request):
    try:
        return _check(project, request)
    except Exception as error:
        # Recovery and project-list reads must survive malformed saved layer data. Whatever stops the check itself (a
        # broken motion-code clip, a busy Mac that let Razgon's status time out, a renderer error) is «could not
        # check»: the callers treat drawn frames as made and waiting for a look, never as frames that failed.
        return {'passed': False, 'frames': [], 'errors': ['Не вдалося перевірити кадри: ' + str(error)[:400]], 'check_failed': True,
                'disk_full': 'No space left on device' in str(error) or getattr(error, 'errno', None) == 28}


def _check(project, request):
    plan = store.load_project_plan(project['id']) or {}
    wanted = set(request['review_frames'] if 'review_frames' in request else
                 request.get('repair_frames') or range(1, int(request['frames']) + 1))
    frames = [f for f in plan.get('frames', []) if f['number'] in wanted]
    missing = wanted - {f['number'] for f in frames}
    pending_review=set()
    review_only=True
    errors = ['Кадри відсутні у плані: ' + ', '.join(map(str, sorted(missing)))] if missing else []
    native = {f['number'] for f in frames if f.get('format') == 'animation'}
    if native:
        fps = int(project.get('fps') or 25)
        groups = montage_ops.frame_groups(project, plan)
        absent = native - {f['number'] for f in groups}
        if absent:
            errors.append('Не знайдено шарів анімації кадрів: ' + ', '.join(map(str, sorted(absent))))
        for frame in groups:
            if frame['number'] not in native:
                continue
            for clip in frame['clips']:
                if clip.get('kind') == 'text' or clip.get('content_type') == 'text':
                    try:
                        native_animation.validate_label(clip, project, frame['number'], fps)
                    except store.StudioError as error:
                        errors.append(str(error))
    required = set(request.get('native_review_frames') or [])
    native_visuals = [f for f in frames if f['number'] in required and f.get('format') != 'razgon_2d']
    if native_visuals:
        import native_review
        pending = native_review.missing(project, native_visuals)
        if pending:
            pending_review.update(pending)
            errors.append('Потрібен огляд готової композиції кадрів Studio: ' + ', '.join(map(str,pending)))
    razgon_numbers = sorted(f['number'] for f in frames if f.get('format') == 'razgon_2d')
    if razgon_numbers:
        root = store.YOUTUBE_ROOT / store.razgon_rel()
        linked = frame_progress.razgon_project(project)
        if linked is None:
            errors.append('Не знайдено сцени VideoKey Motion для перевірки.')
        else:
            # a status that cannot be read (a timeout on a loaded Mac) raises: check() reports it as «could not check»
            result = subprocess.run([sys.executable, str(root / 'tools/frame_review.py'), '--project', str(linked),
                'status', '--frames', ','.join(map(str, razgon_numbers))], cwd=root,
                capture_output=True, text=True, timeout=90)
            if result.returncode:
                errors.append('Перевірка кадрів VideoKey Motion не підтверджена: ' + (result.stdout + result.stderr).strip()[-1200:])
                lines=(result.stdout+result.stderr).strip().splitlines()
                pending_lines=[line.strip() for line in lines if line.strip().startswith((
                    'changed frames needing fresh stills:','not reviewed:','missing cached stills:'))]
                # a marked bug of one frame does not hide the others that wait for a look: each frame stands
                # alone (bugs go to the fix round through bugs(); 17 November 2026 audit)
                clean=bool(pending_lines) and all(line.startswith('Frames reviewed ok:') or line.strip() in pending_lines
                                                  or line.strip().startswith('BUG ') for line in lines)
                if clean:
                    found={int(n) for line in pending_lines for n in re.findall(r'\d+',line)}
                    if found.issubset(wanted):pending_review.update(found)
                    else:review_only=False
                else:review_only=False

    retryable=bool(pending_review) and review_only and all(error.startswith(('Перевірка кадрів VideoKey Motion не підтверджена:', 'Потрібен огляд готової композиції кадрів Studio:')) for error in errors)
    return {'passed': not errors, 'frames': sorted(wanted), 'errors': errors,
            'pending_review':sorted(pending_review) if retryable else [],
            'native_labels': len(native), 'visual_review': razgon_numbers}


INSTRUCTIONS = """
Після монтажу партії Studio звірить схвалення і наявність кадрів локально. Для зафіксованого дефекту
відкрий новий аркуш змінених кадрів. Технічний status запускає сама студія.
"""

"""The author's visual idea for a loop episode, kept apart from narration and plans."""
import store

def read(project_id):
    store.load_project(project_id)
    data=store.read_json(store.project_dir(project_id)/'stream-workspace.json',{})
    return {'idea':data.get('idea','') if isinstance(data,dict) else ''}

def save(project_id, body):
    store.load_project(project_id)
    idea=body.get('idea') if isinstance(body,dict) else None
    if not isinstance(idea,str) or len(idea)>10000:
        raise store.StudioError('Опишіть задум обсягом до 10 000 символів.')
    with store.LOCK:
        store.atomic_json(store.project_dir(project_id)/'stream-workspace.json',{'idea':idea})
    return {'idea':idea}

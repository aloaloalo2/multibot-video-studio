"""An episode's name rewritten by Claude from the author's idea (user, 3 December 2026: «логотипчик Клода… написати
свою ідею… на українській… щоб він написав це на тій мові, якій треба»). The author writes the wish in Ukrainian or
Russian; the name comes back in the language of the current name (else of the script), keeping its style. Nothing is
saved: the answer goes into the rename field and the author presses «Зберегти»."""
import director
import model_json
import project_costs
import store

TIMEOUT = 180
LIMIT = 100


def brief(name: str, idea: str, script: str) -> str:
    return f"""You rename a YouTube video. Current name:
{name.strip() or '(empty)'}

The author's wish (written in Ukrainian or Russian, whatever the video's language):
{idea.strip()}

{('Beginning of the video narration, for context:' + chr(10) + script.strip()[:3000]) if script.strip() else ''}

Write the new name. Rules:
- Write it in the language of the current name; if the name is empty, in the language of the narration. Never answer
  in Ukrainian or Russian unless that is the video's language.
- Follow the wish. Keep what the wish does not ask to change: the style, emoji and the kind of words.
- At most {LIMIT} characters. No colons and no dashes; use only ? and ! where punctuation is needed.
Answer with the name alone, on one line, without quotes."""


def rewrite(pid: str, idea: str) -> dict:
    idea = str(idea or "").strip()
    if not idea:
        raise store.StudioError("Напишіть, що змінити в назві.")
    project = store.load_project(pid)
    script = str((project.get("voice_script") or {}).get("text") or "")
    try:
        cli = director.executable()
    except RuntimeError as error:
        raise store.StudioError(str(error)) from None
    command = [str(cli), "--model", director.MODEL, "--effort", "low", "--strict-mcp-config", "--tools", "Read",
               "--allowedTools", "Read", "--setting-sources", "", "--output-format", "json", "-p"]
    root = store.project_dir(pid)

    def keep(_stdout, answer):
        project_costs.record_at(root, "claude_code", answer.get("total_cost_usd"), category="title")
    result, answer = director.run_json(command, brief(str(project.get("name") or ""), idea, script), root, TIMEOUT, keep)
    stop = director.limit_stop(answer)
    if stop:
        raise store.StudioError(stop)
    text = model_json.strip_fences(str(answer.get("result") or "")).strip().splitlines()
    name = (text[0] if text else "").strip().strip('"«»“”').strip()
    if result.returncode or answer.get("is_error") or not name:
        raise store.StudioError("Claude не написав назву. Спробуйте ще раз.")
    return {"name": name[:LIMIT]}


CACHE = {}


def translate(text: str) -> dict:
    """The name in Ukrainian for the author to read under the field, or empty when it is Ukrainian already (user,
    3 December 2026: «все, що там на англійській, на якійсь іншій мові, знизу нехай буде переклад»). Asked once a
    name (the answer is kept while the studio runs)."""
    text = str(text or "").strip()[:300]
    if not text:
        return {"translation": ""}
    if text in CACHE:
        return {"translation": CACHE[text]}
    try:
        cli = director.executable()
    except RuntimeError as error:
        raise store.StudioError(str(error)) from None
    command = [str(cli), "--model", director.MODEL, "--effort", "low", "--strict-mcp-config", "--tools", "Read",
               "--allowedTools", "Read", "--setting-sources", "", "--output-format", "json", "-p"]
    prompt = ("Translate this YouTube video name into natural everyday Ukrainian for the author to read. If it is already "
              "in Ukrainian, answer with a single dash. Answer with the translation alone on one line, no quotes.\n\n" + text)
    result, answer = director.run_json(command, prompt, store.DATA_ROOT, TIMEOUT)
    stop = director.limit_stop(answer)
    if stop:
        raise store.StudioError(stop)
    lines = model_json.strip_fences(str(answer.get("result") or "")).strip().splitlines()
    value = (lines[0] if lines else "").strip().strip('"«»“”').strip()
    if result.returncode or answer.get("is_error"):
        raise store.StudioError("Не вдалося перекласти назву.")
    value = "" if value in ("-", "—", "–") or value.casefold() == text.casefold() else value
    CACHE[text] = value
    return {"translation": value}

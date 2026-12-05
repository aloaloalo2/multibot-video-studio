"""Draw one picture with Codex (ChatGPT image generation, on the subscription) from a prompt file.

The agent that builds scenes uses it for prop sheets (six transparent props on one sheet, then tools/split_sheet.py):

  python3 tools/codex_image.py --prompt projects/<slug>/assets/src/prompt_A.txt --out projects/<slug>/assets/src/sheet_A.png

The picture and the prompt Codex was given stay next to each other; the exit code is 0 only when the picture exists.
When Codex has run out of its limit, the exit code is 75 and, inside a VideoKey Studio production (VIDEOKEY_PROJECT_ID),
the studio puts the frame job on pause with the reset time: no frames are made without the pictures they need.

Codex takes about a minute a sheet. --background starts the drawing and returns at once, so the agent writes other frames
meanwhile; --wait OUT [OUT …] later waits for those pictures and prints them (or Codex's error, exit 1; the limit, exit 75).
A background drawing stops by itself when the agent that started it is gone (a pause or stop of the studio's job).

  python3 tools/codex_image.py --prompt P.txt --out sheet_A.png --background
  python3 tools/codex_image.py --wait sheet_A.png sheet_B.png
"""
import argparse, datetime, json, os, re, shutil, subprocess, sys, time, urllib.error, urllib.request
from pathlib import Path

# a bare «429» is not a limit: Codex ends its log with «tokens used» and a count such as «26 429» (17 November 2026
# audit), and the log echoes the prompt; only an HTTP 429 named as such counts
LIMIT = re.compile(r"usage limit|hit your \w* ?limit|rate limit|quota|too many requests|(?:status|code|error|http)\W{0,3}429\b|\b429 too many", re.I)


def reset_time(text: str) -> str:
    """When the limit comes back, as Codex said it, in the author's words: «о 17:12», «15 листопада о 09:00»."""
    at = re.search(r"try again at ([^.\n]+)", text, re.I)
    if at:
        raw = at.group(1).strip()
        for fmt in ("%I:%M %p", "%I %p", "%H:%M", "%b %d, %Y %I:%M %p", "%B %d, %Y %I:%M %p", "%b %d %I:%M %p", "%B %d %I:%M %p"):
            try:
                moment = datetime.datetime.strptime(re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", raw).replace(".", ""), fmt)
            except ValueError:
                continue
            return f"о {moment:%H:%M}" if "%b" not in fmt and "%B" not in fmt else f"{moment:%d.%m} о {moment:%H:%M}"
        return raw[:40]
    span = re.search(r"try again in ([^.\n]+)", text, re.I)
    if span:
        units = {"d": 86400, "day": 86400, "h": 3600, "hour": 3600, "m": 60, "min": 60, "minute": 60, "s": 1, "sec": 1, "second": 1}
        total = sum(int(n) * units.get(u.lower().rstrip("s") if len(u) > 1 else u.lower(), 0)
                    for n, u in re.findall(r"(\d+)\s*([a-zA-Z]+)", span.group(1)))
        if total:
            moment = datetime.datetime.now() + datetime.timedelta(seconds=total)
            same_day = moment.date() == datetime.date.today()
            return f"о {moment:%H:%M}" if same_day else f"{moment:%d.%m} о {moment:%H:%M}"
    return ""


def stop_for_limit(text: str, reset=None, no_funds: bool = False) -> None:
    """Codex's limit is out (and, with no_funds, OpenRouter has no money to draw instead): the studio pauses the frames
    until the limit comes back, the agent stops."""
    reset = reset_time(text) if reset is None else reset
    project, studio = os.environ.get("VIDEOKEY_PROJECT_ID"), os.environ.get("VIDEOKEY_STUDIO_URL")
    paused = False
    if project and studio:
        body = json.dumps({"codex_limit": {"reset": reset, **({"openrouter": "no_funds"} if no_funds else {})}}).encode()
        request = urllib.request.Request(f"{studio}/api/projects/{project}/production-pause", body,
                                         {"Content-Type": "application/json"}, method="POST")
        try:
            urllib.request.urlopen(request, timeout=15).read()
            paused = True
        except Exception:
            pass
    sys.stderr.write("CODEX_LIMIT: закінчився ліміт Codex" + (f", він оновиться {reset}" if reset else "") + ". " +
                     ("На балансі OpenRouter замало вільних коштів. " if no_funds else "") +
                     ("Студія поставила створення кадрів на паузу. " if paused else "") +
                     "Зупинись: більше нічого не роби й не заміняй картинки стоком чи кодом.\n")
    sys.exit(75)

CODEX = os.environ.get("CODEX_IMAGE_BIN") or "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"

ap = argparse.ArgumentParser()
ap.add_argument("--prompt", help="UTF-8 text file with the picture's description")
ap.add_argument("--out", help="PNG to write")
ap.add_argument("--ref", action="append", default=[], help="reference picture to attach (repeatable)")
ap.add_argument("--background", action="store_true", help="start drawing and return at once; collect it with --wait")
ap.add_argument("--detail", action="store_true", help="a detailed picture: OpenRouter draws it with its stronger model")
ap.add_argument("--text", action="store_true", help="the picture holds lettering (words, numbers, labels): OpenRouter keeps it on the model that writes well")
ap.add_argument("--wait", nargs="+", metavar="OUT", help="wait for pictures started with --background")
ap.add_argument("--watch", type=int, help=argparse.SUPPRESS)


def job_file(out: Path) -> Path:
    return out.with_name(out.name + ".job.json")


def agent_pid() -> int:
    """The Claude agent above this command (its Bash shell ends right away); the parent when there is none."""
    pid = os.getppid()
    for _ in range(12):
        try:
            line = subprocess.run(["ps", "-o", "ppid=,command=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
        except OSError:
            break
        if not line:
            break
        ppid, command = line.split(None, 1) if " " in line else (line, "")
        if re.search(r"/claude( |$)|claude\.app/Contents/MacOS/claude", command):
            return pid
        if int(ppid) <= 1:
            break
        pid = int(ppid)
    return os.getppid()


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def wait_for(outs) -> None:
    failed, deadline = [], time.monotonic() + 1500
    for raw in outs:
        out = Path(raw).resolve()
        job = job_file(out)
        while time.monotonic() < deadline:
            state = json.loads(job.read_text(encoding="utf-8")) if job.is_file() else {}
            if state.get("status") in ("done", "failed", "limit"):
                break
            if not state and out.is_file():
                state = {"status": "done"}
                break
            if state.get("pid") and not alive(state["pid"]) and not out.is_file():
                state = {"status": "failed", "error": "фоновий запуск Codex зупинився без картинки"}
                break
            time.sleep(2)
        else:
            state = {"status": "failed", "error": "Codex малює довше за 25 хвилин"}
        if state.get("status") == "limit":
            sys.stderr.write(state.get("error", "CODEX_LIMIT") + "\n")
            sys.exit(75)
        if state.get("status") == "done" and out.is_file():
            print(out)
        else:
            failed.append(f"{out.name}: {state.get('error') or 'немає картинки'}")
    if failed:
        sys.exit("Codex не намалював: " + "; ".join(failed))


# a picture asked on a transparent background (a PNG prop), not a picture that merely shows something see-through: «the
# rib cage drawn semi-transparent» in a photo sheet sent it to the cheap prop model on a transparent ground (22 November
# 2026: washed edges, garbled lettering, waxy faces on Antropov's sheets)
# lettering the picture must show: quoted words, or a chart, a diagram, a sign or a caption; «no text» does not count
# (29 November 2026: big pictures without lettering go to a cheaper 4K model, those with lettering stay on the strong one)
LETTERING = re.compile(r"[«\"“][^»\"”\n]{1,80}[»\"”]|\b(?:infographic|diagram|chart|graph|caption|headline|title card|lettering|label(?:ed|led|s)?\b(?! *:? *none)|"
                       r"inscription|signboard|sign (?:that )?reads|reads:|written|text reading|numbers?|digits?|figures|scale bar|timeline|"
                       r"page|pages|book|ledger|catalog(?:ue)?|table of|spreadsheet|newspaper|document|letter|poster|map|screen showing)\b", re.I)
TRANSPARENT = re.compile(r"transparent\s+(?:background|backdrop|png)|(?:background|backdrop)\s+(?:is\s+|fully\s+)*transparent"
                         r"|alpha[\s-]*channel|прозор\w*\s+фон|фон\w*\s+прозор|без\s+фону|без\s+фона", re.I)


def studio_backend():
    """The Studio's backend folder above this tool (the working copy and the kit both live inside the Studio)."""
    for parent in Path(__file__).resolve().parents:
        if (parent / "backend" / "openrouter_images.py").is_file():
            return parent / "backend"
    return None


def studio_provider() -> dict:
    """The episode's way of drawing: an episode the author switched to OpenRouter while Codex's limit is out has its
    sheets drawn there (backend/openrouter_images.py, 17 November 2026). Codex otherwise. Read from the Studio's own
    files, so it works without a restart of the server."""
    project, backend = os.environ.get("VIDEOKEY_PROJECT_ID"), studio_backend()
    if not project or not backend:
        return {}
    try:
        sys.path.insert(0, str(backend))
        import openrouter_images
        return openrouter_images.setting(project)
    except Exception:
        return {}


def draw_openrouter(a, prompt: Path, out: Path, finish, strong: bool = False) -> None:
    import base64
    if studio_backend() and str(studio_backend()) not in sys.path:
        sys.path.insert(0, str(studio_backend()))
    import openrouter_images
    try:
        # the reference pictures (the host's avatar and the like) go along, as with Codex
        text = prompt.read_text(encoding="utf-8").strip()
        # a 2 × 2 sheet of photos is 16:9, as Codex draws it (sheet_2x2.py cuts it in four)
        wide = bool(re.search(r"16:9|2\s*[×x]\s*2", text))
        # sheets are drawn side by side for speed (user, 22 November 2026: «ми ж для швидкості робимо»); OpenRouter holds
        # each request's possible cost before it draws, so with little money left a sheet started beside others may be
        # refused (402) although it draws alone: it waits for the others to finish and tries again, a few times
        import random
        for attempt in range(5):
            try:
                result = openrouter_images.draw(os.environ["VIDEOKEY_PROJECT_ID"], text, aspect_ratio="16:9" if wide else "3:2",
                                                refs=[str(Path(ref).resolve()) for ref in a.ref],
                                                transparent=bool(TRANSPARENT.search(text)), detail=strong or bool(getattr(a, "detail", False)),
                                                lettering=bool(getattr(a, "text", False)) or bool(LETTERING.search(text)),
                                                sheet=bool(re.search(r"2\s*[×x]\s*2", text)))
                break
            except Exception as refused:
                if attempt == 4 or not re.search(r"402", str(refused)):
                    raise
                time.sleep(15 + 15 * attempt + random.uniform(0, 10))
        out.write_bytes(base64.b64decode(result["png"]))
    except Exception as error:
        # drawing instead of Codex, whose limit is out, and OpenRouter has no money either: nothing can draw until the
        # limit comes back, so the studio pauses (21 November 2026: Antropov's frames 48, 55, 59 were left empty and the
        # run read «не вдалися» with a list of frame reviews instead of the reason)
        if strong and re.search(r"кошт|402|insufficient|credit", str(error), re.I):
            try:
                reset = json.loads(limit_marker().read_text()).get("reset") or ""
            except (OSError, ValueError, AttributeError):
                reset = ""
            finish("limit", "CODEX_LIMIT: закінчився ліміт Codex, а OpenRouter відмовив: " + str(error)[-400:])
            stop_for_limit("", reset=reset, no_funds=True)
        finish("failed", str(error)[-300:])
        sys.exit(f"OpenRouter не намалював {out.name}: {error}")
    out.with_suffix(".log.txt").write_text(f"OpenRouter {result.get('model')}: ${result.get('cost')}\n", encoding="utf-8")
    finish("done")
    print(out)


LIMIT_PAUSE = 3600   # seconds after Codex's limit when pictures go straight to OpenRouter, then Codex is tried again


def limit_marker():
    backend = studio_backend()
    return backend / "data" / "codex-limit.json" if backend else None


def codex_out() -> bool:
    """Codex said its limit was out less than LIMIT_PAUSE ago: no minute is spent asking it again."""
    marker = limit_marker()
    try:
        return bool(marker) and time.time() - json.loads(marker.read_text()).get("at", 0) < LIMIT_PAUSE
    except (OSError, ValueError):
        return False


def instead_of_codex() -> bool:
    """Inside a studio episode, OpenRouter's detail model takes over when Codex's limit is out (user, 18 November 2026:
    «якщо кодекс недоступен, то використовуємо sunburst»: photos, infographics and text drawn there, no pause)."""
    return bool(os.environ.get("VIDEOKEY_PROJECT_ID") and studio_backend())


def draw(a) -> None:
    prompt, out = Path(a.prompt).resolve(), Path(a.out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    job = job_file(out)
    # an episode or channel on OpenRouter has every picture drawn there: transparent props, the host's sheets and
    # backgrounds alike (user, 17 November 2026: «я не роблю обмежень open роутеру… головне, щоб ролик вийшов класний»;
    # it had been for transparent PNGs only). A prompt without transparency is drawn on its own opaque background.
    # Codex draws first and OpenRouter only stands in when Codex gives no picture, its limit or a failure (user,
    # 22 November 2026: «превью и асети зараз через кодекс в першу чергу… якшо не то опен роутер на замене… бо зараз
    # э лимити»); the episode's or channel's OpenRouter choice no longer sends the pictures there first
    def finish_or(status, error=""):
        if a.watch:
            job.write_text(json.dumps({"status": status, "error": error}, ensure_ascii=False), encoding="utf-8")
    if instead_of_codex() and codex_out():
        draw_openrouter(a, prompt, out, finish_or, strong=True)
        return
    text = prompt.read_text(encoding="utf-8").strip() + (
        f'\n\nUse the built-in image generation tool and make exactly one image. Save it in the current working directory as '
        f'"{out.name}" and reply only with the saved path.')
    # --ephemeral: no session rollout in ~/.codex/sessions (each kept its picture inside, 986 of them took 4 GB by 27
    # November 2026; user: «може є кеш кодекса картинки?»), and the copy Codex keeps in generated_images goes below
    command = [CODEX, "exec", "--ephemeral", "-s", "workspace-write", "--skip-git-repo-check", "-C", str(out.parent)]
    for ref in a.ref:
        command += ["-i", str(Path(ref).resolve())]

    def finish(status, error=""):
        if a.watch:
            job.write_text(json.dumps({"status": status, "error": error}, ensure_ascii=False), encoding="utf-8")

    try:
        process = subprocess.Popen(command + ["-"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    except OSError as error:
        finish("failed", f"Codex не запустився: {error}")
        sys.exit(f"Codex не запустився: {error}. Потрібен застосунок ChatGPT для Mac із входом у підписку")
    started = time.monotonic()
    pending_input = text
    try:
        while True:
            try:
                stdout, stderr = process.communicate(pending_input, timeout=5)
                break
            except subprocess.TimeoutExpired:
                pending_input = None   # communicate keeps the input it was given; a retry must not pass it again
                if a.watch and not alive(a.watch):
                    process.kill()
                    finish("failed", "агент, що запустив малювання, зупинився")
                    sys.exit(1)
                if time.monotonic() - started > 1200:
                    process.kill()
                    finish("failed", "Codex не намалював за 20 хвилин")
                    sys.exit(f"Codex не намалював {out.name} за 20 хвилин: спробуйте ще раз або спростіть промпт")
    finally:
        if process.poll() is None:
            process.kill()
    out.with_suffix(".log.txt").write_text(stdout + stderr, encoding="utf-8")
    if out.is_file():
        drop_codex_copy(stdout + stderr)
    if not out.is_file() and LIMIT.search(stdout + stderr) and instead_of_codex():
        try:
            limit_marker().write_text(json.dumps({"at": time.time(), "reset": reset_time(stdout + stderr)}), encoding="utf-8")
        except OSError:
            pass
        draw_openrouter(a, prompt, out, finish, strong=True)
        return
    if not out.is_file() and instead_of_codex():
        # Codex failed without naming its limit: OpenRouter draws it all the same
        draw_openrouter(a, prompt, out, finish, strong=True)
        return
    if not out.is_file() and LIMIT.search(stdout + stderr):
        reset = reset_time(stdout + stderr)
        finish("limit", "CODEX_LIMIT: закінчився ліміт Codex" + (f", він оновиться {reset}" if reset else "") +
               ". Зупинись: більше нічого не роби й не заміняй картинки стоком чи кодом.")
        stop_for_limit(stdout + stderr)
    if not out.is_file():
        finish("failed", (stderr or stdout)[-300:])
        sys.exit(f"Codex did not save {out.name}: {(stderr or stdout)[-300:]}")
    finish("done")
    print(out)



def drop_codex_copy(log: str) -> None:
    """Codex keeps its own copy of every picture in ~/.codex/generated_images/<session>; ours is saved in the project."""
    match = re.search(r"session id:\s*([0-9a-f-]{36})", log)
    if not match:
        return
    folder = Path.home() / ".codex" / "generated_images" / match.group(1)
    if folder.is_dir():
        shutil.rmtree(folder, ignore_errors=True)

def main() -> None:
    a = ap.parse_args()
    if a.wait:
        wait_for(a.wait)
        return
    if not a.prompt or not a.out:
        ap.error("--prompt і --out потрібні (або --wait)")
    if a.background:
        out = Path(a.out).resolve()
        out.parent.mkdir(parents=True, exist_ok=True)
        args = [sys.executable, os.path.abspath(__file__), "--prompt", str(Path(a.prompt).resolve()), "--out", str(out),
                "--watch", str(agent_pid())] + [x for ref in a.ref for x in ("--ref", str(Path(ref).resolve()))] + (["--detail"] if a.detail else [])
        job = job_file(out)
        job.write_text(json.dumps({"status": "drawing"}), encoding="utf-8")
        with open(out.with_name(out.name + ".job.log"), "w") as log:
            child = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        job.write_text(json.dumps({"status": "drawing", "pid": child.pid}), encoding="utf-8")
        print(f"Codex малює у фоні: {out}. Пиши інші кадри; потім: python3 {os.path.abspath(__file__)} --wait \"{out}\"")
        return
    draw(a)


if __name__ == "__main__":
    main()

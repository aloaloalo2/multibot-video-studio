# VideoKey Studio — guide for Claude Code

A local video editing studio for the user's YouTube channels: a Python server with a browser UI, an export engine on
FFmpeg and the Apple GPU, and tools for plans, voices and Razgon 2D animation. The user writes in Ukrainian or Russian;
answer in Ukrainian. The detailed rules of every subsystem are in @AGENTS.md and the production workflow in
@docs/AI_VIDEO_WORKFLOW.md — read them before changing a subsystem or making an episode.

## Where things are

- The studio folder sits inside the user's `YOUTUBE` folder; the channel folders (`Алексей Горбунов`, `What If`, …) are
  its siblings, each episode is a folder inside its channel. macOS stores some Cyrillic names decomposed (NFD): find a
  path with `glob` or `ls` instead of typing it.
- Each channel's technical title ledger is `backend/data/channels/<channel-id>/Теми каналу.txt`, managed by `backend/topics.py`. It appends episode titles and preserves manual entries. Legacy channel-folder copies migrate with verified exact backups inside Studio. New ideas, openings and scripts read the current ledger through `topics.history`; keep the file inside Studio.
- `backend/` — the server (`app.py`, HTTP on http://127.0.0.1:8770), the project store and timeline actions
  (`store.py`), the planner (`planner.py`), exports (`razgon_export.py`, `audio_level.py`), speech recognition
  (`analysis_jobs.py`, `speech.py`). Projects, jobs and caches live in the
  studio's data folder `~/Library/Application Support/VideoKey Studio/Data` (`workspace_paths.data_root`, `store.DATA_ROOT`;
  user 5 December 2026: «як звичайна програма»). `backend/data` is only a link there: `tools/move_data.py` moved an older
  studio's data at its next start (`studio_restart.start`) and rewrote the paths written in it. Cache keys name a file in the data folder from it (`workspace_paths.stable`: «@data/…»), so a
  move never makes leveled voices, held tails, measures or CapCut renders again; `audio_level.adopt_moved` kept those made
  before. The channel folder is the
  author's choice (`youtube_root`); a new studio creates no channel or project before it is chosen.
- `frontend/` — plain JS and CSS served by the server. The server stamps every script and stylesheet in `index.html`
  with a hash of its content (`app.versioned_index`), so a changed file reaches the browser on the next reload.
- `engine/` — the export renderer (`render.py`; `gpu_prepare.py` + `gpu_render.swift` on Apple Silicon).
- `desktop/` — the Mac app (Electron, user 5 December 2026): its own window and Dock icon over the same pages, the server
  started when it is off (`launcher.js`, the same start as «Запустить студию.command»). The installed app holds only
  `bootstrap.js`; `main.js`, `launcher.js` and `splash.html` are read from the studio folder on every start, so the
  studio's update from GitHub updates the app too. `npm run dist` builds `dist.noindex/mac-arm64` and a DMG (Spotlight skips a `.noindex` folder); Windows comes later.
  «Вигляд → Нативний перегляд (бета)» lets the export's own renderer draw the preview: `engine/gpu_compose.swift` is the
  frame composer shared by the export (`gpu_render.swift`) and `engine/preview_engine.swift` (a local WebSocket engine
  started by `backend/native_preview.py`, which prepares 20 s windows with `gpu_prepare.py`); the page side is
  `frontend/native-preview.js`. Razgon code frames and windows not prepared yet stay in the browser's preview.
  Test: `engine/tests/test_native_preview_parity.py`, `backend/tests/test_native_preview.py`.
- `tools/` — `studio.py` (the agent's entry point, below), `studio_restart.py`, `razgon_bridge.py` (Razgon 2D ↔ studio),
  `video_plan.py`, `episode.py`, `razgon_sync.py` (brings the Razgon working copy up to the kit at every
  start; a change to Razgon goes into the kit in `razgon-plugin/` to reach other Macs).

## Setting up a Mac

«Встановити студію.command» (a double click on a new Mac) runs `python3 tools/doctor.py --install` and then starts the
studio. The doctor checks everything the studio needs (Python packages from `requirements.txt`, Homebrew, FFmpeg,
Node.js, the Whisper model, Claude, Codex, the Razgon copy with its Node packages, the Playwright
Chromium that renders motion code, updates, that the server loads) and puts in what it can (ffmpeg and node through
Homebrew). The server also creates the Razgon copy from the kit at start when a Mac has none (`razgon_sync.at_start`).
Anything a new Mac needs belongs in the doctor and the README, not only in someone's memory (user, 2 December 2026).

## Running the studio

- Start or restart only with `python3 tools/studio_restart.py` (`--check` lists running work). It refuses while an
  export, speech recognition, director, production, thumbnail or agent job runs, and starts the server in its own
  session. Never `kill` the server or run `backend/app.py` from your own shell: it dies with your session. `--force`
  only when the user agreed to cut the running work.
- Frontend changes need only a page reload; backend changes need the restart; the engine runs fresh on every export.

## Working through tools/studio.py

For video production, start with `python3 tools/studio.py work P`: the current frame-to-scene map and pending frames. Read [docs/PRODUCTION_EFFICIENCY.md](docs/PRODUCTION_EFFICIENCY.md) for incremental review, fresh repair sessions and bounded asset selection. The handoff is derived from the saved plan and scene files; it must never become a separately edited plan.

Start here: it answers in a few lines and changes the montage in one checked batch. P is a project id or words that find
one project (`"Горбунов 23"`).

- `python3 tools/studio.py status` — what runs now (the same list `studio_restart.py --check` gives).
- `python3 tools/studio.py summary P [--frames 10-20] [--issues]` — every frame: time, format, picture and its motion,
  accents, the transition out, and problems (gaps, edges off the plan, a photo that leaves the frame uncovered, a video
  too short for its transition, keyframes or words past the clip's end, transitions into text frames, the same
  transition twice in a row, the voice off 100%, the plate not on top).
- `python3 tools/studio.py still P f12` (or `83.4`, `1:23.4`, `f12:start`, `f12:end`) — a PNG of the export at that
  moment, drawn by the export's own renderer, and a link that opens the preview at the same moment (`?t=`). Compare the
  two before saying an edit looks right; Razgon code frames are not drawn in a still.
- `python3 tools/studio.py accent P FRAME KIND` places a director-designed accent. Pick the detail and appearance from the narration, current channel and real frame. Choose `--color` and the appropriate motion (`still`, `fade`, `animated`). A `circle` accepts `--line dashed`; a `text` accepts `--style plain` or `--style card --card-color COLOR --card-opacity FRACTION`. Use `--word` or `--phrase` to synchronize with speech. Coordinates are frame pixels at the middle of the shot, or photo fractions with `--space photo`. `clear-accents P FRAME` removes the accents in that frame.
- `python3 tools/studio.py replace P --frame 12 FILE` — a new picture, with the clip's title, box and motion kept.
- `python3 tools/studio.py plan P [--frames 1-20] [--todo]` — the plan a line a frame: time, format, the director's idea,
  the words and ✓ when the frame is made. Read it instead of the plan's JSON.
- `python3 tools/studio.py undo P` / `redo P`, `remove P 12` (the frame off the timeline with its group),
  `place P all-text` (every text frame not placed yet, one undo step).
- `python3 tools/studio.py place P 12 FILE` (or `--text`, `--asset ID`, `--motion zoom_in|zoom_out|none`) — puts frame 12 of
  the plan on the timeline at its time, in the group «Кадр 12»: a picture or a video, or the frame's words as a full-frame
  text. Both edges sit on whole video frames, a video shorter than its frame is refused, and the clip with its group is
  one undo step. The frame agent of the photo channels builds the film with it.
- `python3 tools/studio.py transitions P [--share 0.7]` — about 70% designed seams by the channel rule (both seams of a host or
  text frame always get one, no transition other than a crossfade twice in a row, enough video for the transition); prints the planned
  and actual counts. Existing transitions stay unless `--replace`.
- `python3 tools/studio.py event-sounds P [--frames 12-20]` — sounds on what comes on screen in the Razgon frames, read
  from their code (`render.mjs --events`): a soft sound when a line of text or a picture comes in, pencils for as long as
  a text is written. It runs by itself when the frames are made (`backend/event_sounds.py`, `soundtrack.appear`).
- `python3 tools/studio.py ops P ops.json` — several operations at once; `--dry-run` on any change shows the actions.
- `python3 tools/studio.py export P` — the running export and the latest ones (starting one stays the user's button).
- `python3 tools/studio.py spend P [--all]` — where the director's and frame agent's runs spent the Claude limits:
  cost, shares of work, the most re-read context, repeated reads, forked helpers, resumed sessions and cache rewrites
  (`backend/spend_report.py`, written after every run; findings in docs/LIMITS_SPEND.md).
- `python3 tools/studio.py sentences P` and `frames P FILE.json [--dry-run]` — the director's frame plan of a photo channel:
  the numbered sentences of the voice with the channel's format shares, then the frames checked and saved
  (`backend/director_plan.py`). Every plan comes from the director: with a script it starts with the narration on times
  estimated from the text (`backend/script_timing.py`, status `script_estimate`), and Whisper's times replace them.

## Working through the API

Prefer the API and scripts to clicking. The main calls:

First read the current project's `plan_mode`. With `direct` («Без плану»), assemble the film through ordinary asset imports and timeline actions. `GET /api/projects/<id>/plan` provides `source` with the narration, script and measured phrase timings, when present. The source tab remains available; an empty montage opens immediately. Group each scene's elements and check timing and media as usual. Frame-plan proportions and opening rules are guidance here. Do not request a director or create a dummy plan. Frame-number commands such as `place`, `frames`, and the legacy Razgon bridge require a frame plan and belong to the `director` workflow. Keep existing code animations and plans when switching modes.

- `GET /api/channels`, `GET /api/projects/<id>` (the project with `tracks`, `scene_groups`, `join_transitions`,
  `production`, `audio_gain`), `GET /api/projects/<id>/plan`, `GET /api/projects/<id>/analysis` (`aligned_words`).
- `POST /api/projects/<id>/actions` with `{"type", "payload", "expected_revision"}`; `"type": "batch"` takes up to 1800
  actions. Clip actions: `add_clip` (each clip opens a layer of its own; `group_id` puts it into a frame group),
  `update_clip`, `move_clip`, `trim_clip`, `replace_clip_asset`, `set_clip_volume`, `delete_clip`, `move_layer`,
  `group_clips`, `set_join_transition` (`"type": "cut"` removes one). Positions are frame fractions of the clip's centre.
- `POST /api/projects/<id>/assets/pick` `{"path"}` imports a file from the episode folder.
- `POST /api/projects/<id>/plan` writes a plan; `GET /api/projects/<id>/export/active` shows a running export.
- The agent's calls behind `tools/studio.py`: `GET /api/studio/status`, `GET /api/projects/<id>/summary`,
  `POST /api/projects/<id>/ops`, `POST /api/projects/<id>/still`, `GET /api/projects/<id>/exports` (backend/README.md).
- Starting an export (`POST /api/projects/<id>/export`) is the user's button: do it only when asked.

## Publishing on YouTube

The blue «Опублікувати» beside an exported episode's check gives a task for a new Claude session. The session follows
docs/YOUTUBE_PUBLISH.md: `python3 tools/youtube_publish.py prepare P` (export, cover, metadata, a local file server),
YouTube Studio in the built-in browser, then `done P VIDEO_ID "date time"` (the card's blue check) and `stop`.

## Rules that are easy to break

- Frames of Razgon 2D animation stay code until the user presses «Експорт MP4»: put them on the timeline as
  «Razgon · кадр NNN» blocks (`razgon_bridge.py slots`), let «Наживо» show them, never render them yourself. The export
  renders the blocks (`razgon_bridge.py export` for an all-Razgon film, `frames` for a mixed one) and builds the video.
  The film's music and effects need no render: the Studio lays them itself after the director and the frame agent
  (`razgon_bridge.py sound`, backend/razgon_sound.py).
- The voice at 100% is the studio's standard level (`audio_level.py`: −16 LUFS, peaks ≤ −1.5 dB); leave the voice clip
  at volume 1.0. The export mix has a −1 dBFS limiter.
- The preview (`frontend/*.js`) and the export (`engine/`) draw the same picture; `engine/tests/test_preview_parity.py`
  runs the preview's own functions in node against the engine. An image or a video keeps its shape in its box and sits
  in the middle (object-fit: contain); a first keyframe later than 0 starts from the clip's own value; a text clip that
  moves or fades carries its timed words, each with its own entrance; transitions run on whole video frames. Change
  both sides together, extend the parity test, and check the result with `studio.py still` against the preview.
- The last entry of `tracks` is the top layer; the channel plate stays on top.
- Keep the user's machine usable: own test renders with one Chromium and `nice`, RAM under 80%.

## Checking changes

- Backend: `bash -c 'python3 -m unittest $(ls backend/tests/test_*.py | sed "s#/#.#g; s#\.py\$##")'`
- Engine: `bash -c 'python3 -m unittest $(ls engine/tests/test_*.py | sed "s#/#.#g; s#\.py\$##")'`
- Tools: `cd tools && bash -c 'python3 -m unittest $(ls tests/test_*.py | sed "s#/#.#g; s#\.py\$##")'`
- Preview against export only: `python3 -m unittest engine.tests.test_preview_parity` (needs node and ffmpeg).
- UI: open the page in the browser, reload, look at the real screen (not only the DOM), check the console.

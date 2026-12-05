// native-preview.js — the native preview of the Mac app (user, 5 December 2026: «роби повноцінну програму»). Inside the
// app, with «Вигляд → Нативний перегляд (бета)» on, the picture of the preview is drawn by the export's own GPU renderer
// (engine/preview_engine.swift through backend/native_preview.py): what the author sees is what «Експорт MP4» writes.
// The page keeps the clock, the playhead and the sound; the engine only draws the moment the page asks for. The film is
// prepared in windows of 20 s: until the window under the playhead is ready, and over Razgon code frames (the engine
// does not draw them), the browser's own preview shows as before, with a small dot in the corner while a window prepares.
(() => {
  const inApp = /Electron/i.test(navigator.userAgent);
  const enabled = () => { try { return inApp && localStorage.getItem('nativePreview') === '1'; } catch { return false; } };
  if (!inApp) return;

  const canvas = document.createElement('canvas');
  canvas.id = 'native-preview-canvas'; canvas.hidden = true;
  const dot = document.createElement('i');
  dot.className = 'native-preview-dot'; dot.hidden = true; dot.title = 'Готуємо нативний перегляд цього місця';
  const composition = $('preview-composition');
  composition.after(canvas, dot);
  const style = document.createElement('style');
  style.textContent = '#native-preview-canvas{position:absolute;inset:0;width:100%;height:100%;z-index:1;pointer-events:none;background:#000}'
    + '#native-preview-canvas[hidden],.native-preview-dot[hidden]{display:none}'
    + '.native-preview-dot{position:absolute;right:10px;top:10px;z-index:5;width:7px;height:7px;border-radius:50%;background:#e7b64a;opacity:.85;animation:nativeDot 1.2s ease-in-out infinite;pointer-events:none}'
    + '@keyframes nativeDot{50%{opacity:.25}}'
    + '.native-preview-on #preview-composition{visibility:hidden}';
  document.head.append(style);

  const WINDOW = 20;
  const windows = new Map();      // `${project}|${revision}|${index}` → {status, project, start, end, asked}
  let socket = null, connecting = null, ready = false, nextId = 1, shownId = 0, lastAsk = '';

  async function connect() {
    if (ready && socket?.readyState === WebSocket.OPEN) return true;
    if (connecting) return connecting;
    connecting = (async () => {
      try {
        const { port, token } = await api('/api/native-preview/engine');
        socket = new WebSocket(`ws://127.0.0.1:${port}`);
        socket.binaryType = 'arraybuffer';
        await new Promise((resolve, reject) => { socket.onopen = resolve; socket.onerror = reject; });
        socket.onmessage = receive;
        socket.onclose = () => { ready = false; socket = null; };
        socket.send(JSON.stringify({ type: 'hello', token }));
        await new Promise((resolve) => { const first = socket.onmessage; socket.onmessage = (event) => { socket.onmessage = first; ready = true; resolve(); }; });
        return true;
      } catch { ready = false; socket = null; return false; } finally { connecting = null; }
    })();
    return connecting;
  }

  async function receive(event) {
    if (typeof event.data === 'string') return;   // an error answer: the browser's picture stays
    const id = new DataView(event.data, 0, 4).getUint32(0, true);
    if (id < shownId) return;                      // an older moment, answered after a newer one
    const picture = await createImageBitmap(new Blob([event.data.slice(4)], { type: 'image/jpeg' }));
    if (id < shownId) { picture.close(); return; }
    shownId = id;
    if (canvas.width !== picture.width || canvas.height !== picture.height) { canvas.width = picture.width; canvas.height = picture.height; }
    canvas.getContext('2d').drawImage(picture, 0, 0);
    picture.close();
    show(true);
  }

  function show(on) {
    canvas.hidden = !on;
    $('preview-content').classList.toggle('native-preview-on', on);
  }

  function windowOf(t) {
    const project = state.project;
    const index = Math.max(0, Math.floor(t / WINDOW));
    const key = `${project.id}|${project.revision}|${index}`;
    let entry = windows.get(key);
    const now = Date.now();
    if (!entry || (entry.status !== 'ready' && now - entry.asked > 1500)) {
      entry = { ...(entry || { status: 'preparing' }), asked: now };
      windows.set(key, entry);
      api(`/api/projects/${encodeURIComponent(project.id)}/native-preview`, 'POST', { time: t })
        .then((answer) => { windows.set(key, { ...answer, asked: Date.now() }); if (answer.status === 'ready' && state.project?.id === project.id) renderPreview(); })
        .catch(() => windows.set(key, { status: 'failed', asked: Date.now() }));
    }
    return entry;
  }

  // the engine has no Razgon code: over a Razgon block the live Razgon view (razgon-live.js) or the browser draws
  const razgonAt = (t) => (state.project?.tracks || []).some((track) => !track.hidden && (track.clips || []).some((clip) =>
    String(clip.title || '').startsWith('Razgon') && t >= Number(clip.start) && t < Number(clip.start) + Number(clip.duration)));

  const base = renderUniversalPreview;
  renderUniversalPreview = function (...args) {
    const t = state.playhead;
    if (!enabled() || !state.project || razgonAt(t)) { show(false); dot.hidden = true; return base.apply(this, args); }
    const entry = windowOf(t);
    if (entry.status !== 'ready' || !(t >= entry.start - 1e-6 && t < entry.end)) {
      dot.hidden = entry.status === 'failed' || entry.status === 'outside';
      show(false);
      return base.apply(this, args);
    }
    dot.hidden = true;
    // the line, the clock and the sound follow the playhead while the engine draws the picture
    updatePreviewClock(); syncStudioAudio();
    // the window ahead is prepared while this one plays
    if (t > entry.end - 8) windowOf(entry.end + .01);
    $('preview-placeholder').hidden = true;
    // the browser's own videos stop decoding while the engine draws (they are muted: the sound plays on its own)
    for (const node of state.previewNodes.values()) for (const video of node?.querySelectorAll?.('video') || []) if (!video.paused) video.pause();
    const width = Math.round(canvas.parentElement.clientWidth * (window.devicePixelRatio || 1));
    const ask = `${entry.project}|${t.toFixed(4)}|${width}`;
    if (ask === lastAsk && !canvas.hidden) return;
    lastAsk = ask;
    connect().then((ok) => {
      if (!ok || !socket) { show(false); return base.apply(this, args); }
      socket.send(JSON.stringify({ type: 'frame', id: nextId++, project: entry.project, time: t, width }));
    });
  };
})();

// VideoKey Studio as a Mac program (user, 5 December 2026: «роби повноцінну програму… для мак силікон, а потім додамо
// вже винду»). The studio itself is unchanged: the window shows the same pages the browser showed, drawn by the same
// Chromium, so the preview and its parity with the export stay as they were. The app adds its own window and Dock icon,
// starts the server when it is off, opens outside links in the default browser and remembers the window's place.
const { app, BrowserWindow, WebContentsView, Menu, shell, session, nativeTheme, dialog, ipcMain } = require('electron');
const fs = require('fs');
const path = require('path');
const launcher = require('./launcher');
const installer = require('./installer');

const ORIGIN = new URL(launcher.URL).origin;
const STATE = () => path.join(app.getPath('userData'), 'window.json');
let main = null;

// a test copy beside the running app (VIDEOKEY_PROFILE=<folder>) keeps its own profile, so the one-window rule lets it run
if (process.env.VIDEOKEY_PROFILE) app.setPath('userData', process.env.VIDEOKEY_PROFILE);
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => { if (main) { if (main.isMinimized()) main.restore(); main.show(); main.focus(); } });
}

function savedBounds() {
  try {
    const saved = JSON.parse(fs.readFileSync(STATE(), 'utf8'));
    if (saved.width >= 900 && saved.height >= 600) return saved;
  } catch {}
  return { width: 1500, height: 940 };
}

function keepBounds(win) {
  let timer = null;
  const save = () => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      if (win.isDestroyed() || win.isMinimized()) return;
      try { fs.writeFileSync(STATE(), JSON.stringify({ ...win.getNormalBounds(), maximized: win.isMaximized() })); } catch {}
    }, 400);
  };
  for (const event of ['resize', 'move', 'maximize', 'unmaximize']) win.on(event, save);
}

const studioPage = url => { try { return new URL(url).origin === ORIGIN; } catch { return false; } };

function guard(contents) {
  // pages of the studio open in the app; everything else (YouTube, claude://, docs) in the default browser or its app
  contents.setWindowOpenHandler(({ url }) => {
    if (studioPage(url)) return { action: 'allow', overrideBrowserWindowOptions: { backgroundColor: BACKGROUND, autoHideMenuBar: true } };
    if (/^(https?|claude|mailto):/i.test(url)) shell.openExternal(url);
    return { action: 'deny' };
  });
  contents.on('will-navigate', (event, url) => {
    if (studioPage(url) || url.startsWith('file:')) return;
    event.preventDefault();
    if (/^(https?|claude|mailto):/i.test(url)) shell.openExternal(url);
  });
  // the timeline zooms with a pinch itself; the page's own zoom stays at 100% (the studio draws its frame at 90%)
  contents.setVisualZoomLevelLimits(1, 1).catch(() => {});
}

// the title bar is the studio's own colour (user, 5 December 2026: «зроби шапку цю кольором як вона»): the window has no
// system bar, its own page (titlebar.html) draws a bar of the same dark with the window buttons on it, and the studio
// lies under the bar in a view of its own, so its layout is exactly what the browser shows
// 28 px: the window buttons where they were (14, 12) and 2 px under them (user, 5 December 2026: «тут отступ сделай маленьким», «до 2пх»; the buttons themselves stay where they were)
const BAR = 28;
const BACKGROUND = '#0b0b0c';

async function open() {
  const bounds = savedBounds();
  main = new BrowserWindow({
    ...bounds,
    minWidth: 1100,
    minHeight: 680,
    backgroundColor: BACKGROUND,
    title: 'VideoKey Studio',
    titleBarStyle: 'hidden',
    trafficLightPosition: { x: 14, y: 12 },
    show: false,
    webPreferences: { contextIsolation: true, sandbox: true, spellcheck: false },
  });
  const view = new WebContentsView({ webPreferences: { contextIsolation: true, sandbox: true, spellcheck: false, backgroundThrottling: false, preload: path.join(__dirname, 'setup-preload.js') } });
  view.setBackgroundColor(BACKGROUND);
  main.contentView.addChildView(view);
  main.studio = view;
  // full screen has no window buttons: the studio takes the whole screen then
  const place = () => {
    const [width, height] = main.getContentSize();
    const top = main.isFullScreen() ? 0 : BAR;
    view.setBounds({ x: 0, y: top, width, height: height - top });
  };
  for (const event of ['resize', 'enter-full-screen', 'leave-full-screen']) main.on(event, place);
  place();
  if (bounds.maximized) main.maximize();
  keepBounds(main);
  main.once('ready-to-show', () => main.show());
  main.on('closed', () => { main = null; });
  main.on('focus', () => view.webContents.focus());
  view.webContents.on('did-finish-load', () => applyNative(view.webContents));
  view.webContents.on('page-title-updated', (event, title) => { if (title === 'retry') { event.preventDefault(); connect(view.webContents); } });
  await main.loadFile(path.join(__dirname, 'titlebar.html'));
  await connect(view.webContents);
}

// The first start on a Mac without the studio (installer.js): the page asks, the installer works. Resolves once the studio
// is installed, or after a failure when the author pressed «Спробувати ще раз».
async function setup(contents) {
  await contents.loadFile(path.join(__dirname, 'setup.html'));
  let pending = null;
  const answered = (event, answer) => { if (event.sender === contents && pending) { const resolve = pending; pending = null; resolve(answer || {}); } };
  ipcMain.on('setup:answer', answered);
  const send = (name, data) => { if (!contents.isDestroyed()) contents.send(`setup:${name}`, data); };
  const page = {
    step: (i, state, text) => send('step', { i, state, text }),
    ask: (kind, data) => new Promise(resolve => { pending = resolve; send('ask', { kind, data }); }),
  };
  try {
    await installer.run(page);
  } catch (error) {
    send('error', String(error?.message || error));
    await new Promise(resolve => { pending = resolve; });
  } finally {
    ipcMain.removeListener('setup:answer', answered);
  }
}

async function connect(contents) {
  // VIDEOKEY_FORCE_SETUP=1 runs the first start beside a working studio (a check of the installer with its own HOME),
  // and quits once it is done instead of starting a second server
  const forced = process.env.VIDEOKEY_FORCE_SETUP === '1';
  if (forced || (!launcher.studioRoot() && !(await launcher.alive()))) {
    await setup(contents);
    if (contents.isDestroyed()) return;
    if (forced) return app.quit();
    return connect(contents);
  }
  await contents.loadFile(path.join(__dirname, 'splash.html'));
  const say = (fn, text) => { if (!contents.isDestroyed()) contents.executeJavaScript(`${fn}(${JSON.stringify(text)})`).catch(() => {}); };
  const error = await launcher.ensureServer(text => say('setStatus', text));
  if (contents.isDestroyed()) return;
  if (error) { say('setError', error); return; }
  // VIDEOKEY_URL opens a studio page of the test copy at start (a project at a moment, for the checks)
  const start = process.env.VIDEOKEY_URL && studioPage(process.env.VIDEOKEY_URL) ? process.env.VIDEOKEY_URL : launcher.URL;
  await contents.loadURL(start).catch(() => {});
  applyNative(contents);
  contents.focus();
  // a check without looking at the author's screen: VIDEOKEY_CAPTURE=<file> saves the studio, and <file>-bar.png the bar
  if (process.env.VIDEOKEY_CAPTURE) {
    setTimeout(async () => {
      fs.writeFileSync(process.env.VIDEOKEY_CAPTURE, (await contents.capturePage()).toPNG());
      // and what drew the preview: the native engine's canvas or the browser
      const drawn = await contents.executeJavaScript("(()=>{const c=document.getElementById('native-preview-canvas');return {native:!!c&&!c.hidden,width:c?.width||0,playhead:window.state?.playhead}})()").catch(String);
      fs.writeFileSync(process.env.VIDEOKEY_CAPTURE.replace(/\.png$/, '.json'), JSON.stringify(drawn));
      if (main) fs.writeFileSync(process.env.VIDEOKEY_CAPTURE.replace(/\.png$/, '-bar.png'), (await main.webContents.capturePage()).toPNG());
      if (process.env.VIDEOKEY_CAPTURE_QUIT) app.quit();
    }, Number(process.env.VIDEOKEY_CAPTURE_DELAY || 4000));
  }
}

// «Вигляд → Нативний перегляд (бета)»: the preview's picture drawn by the export's own GPU renderer
// (frontend/native-preview.js). The choice is kept with the app and handed to the page on every load.
const NATIVE = () => path.join(app.getPath('userData'), 'native-preview.json');
let nativePreview = (() => { try { return JSON.parse(fs.readFileSync(NATIVE(), 'utf8')).on === true; } catch { return false; } })();
function applyNative(contents) {
  if (contents && !contents.isDestroyed() && studioPage(contents.getURL())) {
    contents.executeJavaScript(`try{localStorage.setItem('nativePreview',${nativePreview ? "'1'" : "'0'"});typeof renderPreview==='function'&&state.project&&renderPreview()}catch{}`).catch(() => {});
  }
}

function menu() {
  const template = [
    { role: 'appMenu', submenu: [
      { role: 'about', label: 'Про VideoKey Studio' },
      { type: 'separator' },
      { label: 'Відкрити в браузері', click: () => shell.openExternal(launcher.URL) },
      { label: 'Журнал сервера', click: () => shell.openPath(launcher.LOG) },
      { type: 'separator' },
      { role: 'hide', label: 'Сховати VideoKey Studio' },
      { role: 'hideOthers', label: 'Сховати інші' },
      { role: 'unhide', label: 'Показати всі' },
      { type: 'separator' },
      { role: 'quit', label: 'Вийти з VideoKey Studio' },
    ] },
    // the studio handles Cmd+Z and Cmd+Shift+Z on the timeline itself: a key the page takes never reaches these items
    { label: 'Редагування', submenu: [
      { role: 'undo', label: 'Скасувати' }, { role: 'redo', label: 'Повторити' }, { type: 'separator' },
      { role: 'cut', label: 'Вирізати' }, { role: 'copy', label: 'Копіювати' }, { role: 'paste', label: 'Вставити' },
      { role: 'selectAll', label: 'Виділити все' },
    ] },
    { label: 'Вигляд', submenu: [
      { label: 'Оновити сторінку', accelerator: 'CmdOrCtrl+R', click: () => { const win = BrowserWindow.getFocusedWindow(); (win?.studio?.webContents || win?.webContents)?.reload(); } },
      { role: 'togglefullscreen', label: 'На весь екран' },
      { label: 'Нативний перегляд (бета)', type: 'checkbox', checked: nativePreview, click: (item) => {
        nativePreview = item.checked;
        try { fs.writeFileSync(NATIVE(), JSON.stringify({ on: nativePreview })); } catch {}
        for (const win of BrowserWindow.getAllWindows()) applyNative(win.studio?.webContents || win.webContents);
      } },
      { type: 'separator' },
      { label: 'Інструменти розробника', accelerator: 'Alt+CmdOrCtrl+I', click: () => { const win = BrowserWindow.getFocusedWindow(); (win?.studio?.webContents || win?.webContents)?.toggleDevTools(); } },
    ] },
    { role: 'windowMenu', label: 'Вікно' },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

app.on('web-contents-created', (_, contents) => guard(contents));

app.whenReady().then(async () => {
  nativeTheme.themeSource = 'dark';
  // the microphone records voice examples; notifications and the clipboard for the studio's own pages only
  session.defaultSession.setPermissionRequestHandler((contents, permission, callback) => {
    callback(studioPage(contents.getURL()) && ['media', 'notifications', 'clipboard-read', 'clipboard-sanitized-write', 'fullscreen'].includes(permission));
  });
  menu();
  await open();
});

// a closed window keeps the app in the Dock, as Mac programs do; clicking the icon opens it again
app.on('window-all-closed', () => { if (process.platform !== 'darwin') app.quit(); });
app.on('activate', () => { if (!BrowserWindow.getAllWindows().length) open(); else main?.show(); });

process.on('uncaughtException', error => {
  dialog.showErrorBox('VideoKey Studio', String(error?.stack || error));
});

// VideoKey Studio as a Mac program (user, 5 December 2026: «роби повноцінну програму… для мак силікон, а потім додамо
// вже винду»). The studio itself is unchanged: the window shows the same pages the browser showed, drawn by the same
// Chromium, so the preview and its parity with the export stay as they were. The app adds its own window and Dock icon,
// starts the server when it is off, opens outside links in the default browser and remembers the window's place.
const { app, BrowserWindow, Menu, shell, session, nativeTheme, dialog } = require('electron');
const fs = require('fs');
const path = require('path');
const launcher = require('./launcher');

const ORIGIN = new URL(launcher.URL).origin;
const STATE = () => path.join(app.getPath('userData'), 'window.json');
let main = null;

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
    if (studioPage(url)) return { action: 'allow', overrideBrowserWindowOptions: { backgroundColor: '#0b0b0d', autoHideMenuBar: true } };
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

async function open() {
  const bounds = savedBounds();
  main = new BrowserWindow({
    ...bounds,
    minWidth: 1100,
    minHeight: 680,
    backgroundColor: '#0b0b0d',
    title: 'VideoKey Studio',
    show: false,
    webPreferences: { contextIsolation: true, sandbox: true, spellcheck: false, backgroundThrottling: false },
  });
  if (bounds.maximized) main.maximize();
  keepBounds(main);
  main.once('ready-to-show', () => main.show());
  main.on('closed', () => { main = null; });
  main.on('page-title-updated', (event, title) => { if (title === 'retry') { event.preventDefault(); connect(main); } });
  await connect(main);
}

async function connect(win) {
  await win.loadFile(path.join(__dirname, 'splash.html'));
  const say = (fn, text) => { if (!win.isDestroyed()) win.webContents.executeJavaScript(`${fn}(${JSON.stringify(text)})`).catch(() => {}); };
  const error = await launcher.ensureServer(text => say('setStatus', text));
  if (win.isDestroyed()) return;
  if (error) { say('setError', error); return; }
  await win.loadURL(launcher.URL).catch(() => {});
  // a check without looking at the author's screen: VIDEOKEY_CAPTURE=<file> saves the window once the studio has drawn
  if (process.env.VIDEOKEY_CAPTURE) {
    setTimeout(async () => {
      const image = await win.webContents.capturePage();
      fs.writeFileSync(process.env.VIDEOKEY_CAPTURE, image.toPNG());
      if (process.env.VIDEOKEY_CAPTURE_QUIT) app.quit();
    }, Number(process.env.VIDEOKEY_CAPTURE_DELAY || 4000));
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
      { label: 'Оновити сторінку', accelerator: 'CmdOrCtrl+R', click: () => BrowserWindow.getFocusedWindow()?.webContents.reload() },
      { role: 'togglefullscreen', label: 'На весь екран' },
      { type: 'separator' },
      { role: 'toggleDevTools', label: 'Інструменти розробника' },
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

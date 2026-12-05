// The installed app holds only this starter. Everything else (main.js, launcher.js, splash.html) is read from the studio's
// own folder on every start, so the studio's automatic update from GitHub updates the app too, with nothing to install
// again (user, 5 December 2026: «оновлення… щоб не ставились перевстановленням, а просто оновлювались одразу»). Only a new
// Electron itself needs a new app. A studio folder without desktop/ (an older checkout) falls back to the copy packed here.
const fs = require('fs');
const os = require('os');
const path = require('path');

const SUPPORT = path.join(os.homedir(), 'Library', 'Application Support', 'VideoKey Studio');
const readJson = file => { try { return JSON.parse(fs.readFileSync(file, 'utf8')); } catch { return null; } };

const roots = [
  readJson(path.join(SUPPORT, 'desktop.json'))?.root,
  (() => { const command = readJson(path.join(SUPPORT, 'config.json'))?.command; return command && path.dirname(command); })(),
  readJson(path.join(__dirname, 'studio-root.json'))?.root,
];
const live = roots.map(root => root && path.join(root, 'desktop', 'main.js')).find(file => file && fs.existsSync(file));
require(live || path.join(__dirname, 'main.js'));

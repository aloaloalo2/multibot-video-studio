// Finds the studio's folder on this Mac and starts its server when nobody did, the same way «Запустить студию.command»
// does: the update check at start, then tools/studio_restart.start(), which runs the server in its own session. The
// server is never tied to the app: quitting the app leaves an export or an agent at work (user, 5 December 2026: the
// studio as a real Mac program).
const { spawn } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

const PORT = 8770;
const URL = `http://127.0.0.1:${PORT}/`;
const SUPPORT = path.join(os.homedir(), 'Library', 'Application Support', 'VideoKey Studio');
const LOG = path.join(os.homedir(), 'Library', 'Logs', 'VideoKey Studio', 'server.log');
const PATH = '/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin';

function isStudio(folder) {
  return !!folder && fs.existsSync(path.join(folder, 'backend', 'app.py')) && fs.existsSync(path.join(folder, 'tools', 'studio_restart.py'));
}

function readJson(file) {
  try { return JSON.parse(fs.readFileSync(file, 'utf8')); } catch { return null; }
}

// The folder, in order: the app's own setting, the browser helper's setting (browser-helper/install.py writes the path of
// «Запустить студию.command» there), the folder the app was built in, and the app's own place inside a studio checkout.
function studioRoot() {
  const candidates = [
    readJson(path.join(SUPPORT, 'desktop.json'))?.root,
    (() => { const command = readJson(path.join(SUPPORT, 'config.json'))?.command; return command && path.dirname(command); })(),
    readJson(path.join(__dirname, 'studio-root.json'))?.root,
    path.resolve(__dirname, '..'),
  ];
  return candidates.find(isStudio) || null;
}

async function alive() {
  try {
    const response = await fetch(URL + 'api/health', { signal: AbortSignal.timeout(2000) });
    return response.ok && (await response.text()).includes('multibot-video-studio');
  } catch {
    return false;
  }
}

function run(root, args) {
  return new Promise(resolve => {
    fs.mkdirSync(path.dirname(LOG), { recursive: true });
    const log = fs.openSync(LOG, 'a');
    // the studio's own Python 3.13 (.venv, made by tools/doctor.py --install): the system's 3.9 has none of the packages, and
    // the update check needs them to hand the account's token to git
    const venv = path.join(root, '.venv', 'bin', 'python3');
    const child = spawn(fs.existsSync(venv) ? venv : '/usr/bin/python3', args, { cwd: root, env: { ...process.env, PATH, VIDEOKEY_NO_OPEN: '1' }, stdio: ['ignore', log, log] });
    child.on('error', () => resolve(false));
    child.on('exit', code => { fs.closeSync(log); resolve(code === 0); });
  });
}

// Starts the server when it does not answer; resolves to an error text, or null once the studio answers.
async function ensureServer(onStatus) {
  if (await alive()) return null;
  const root = studioRoot();
  if (!root) return 'Не знайдено папку VideoKey Studio. Запустіть «Встановити студію.command» з папки студії один раз.';
  onStatus('Перевіряємо оновлення…');
  await run(root, ['backend/updater.py', '--at-start']);
  if (await alive()) return null;
  onStatus('Запускаємо студію…');
  await run(root, ['-c', 'import sys; sys.path.insert(0, "tools"); import studio_restart; studio_restart.start()']);
  const end = Date.now() + 60000;
  while (Date.now() < end) {
    if (await alive()) return null;
    await new Promise(resolve => setTimeout(resolve, 500));
  }
  return `Студія не запустилася. Подробиці в журналі: ${LOG}`;
}

module.exports = { URL, LOG, SUPPORT, PATH, studioRoot, isStudio, alive, ensureServer };

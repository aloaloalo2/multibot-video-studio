// The first start on a Mac with no studio yet (user, 5 December 2026: «роби інсталятор», «без входу воно має встановитись
// інсталятором, а далі просто вхід»). The app downloaded from the site holds only itself; here it puts in Homebrew (which
// brings Apple's command line tools and git), downloads the studio's code from the account server (a shallow copy of
// main, open to anyone like the installer itself) and installs everything else through tools/doctor.py --install. Then
// main.js starts the studio, which asks to sign in; its updates come from the closed repository once signed in. Each
// step is skipped when it is done already, so a run after an interruption goes on where it stopped.
const { spawn, execFile } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const launcher = require('./launcher');

const SERVER = (process.env.VIDEOKEY_ACCOUNT_SERVER || 'https://162.35.104.46').replace(/\/+$/, '');
const ROOT = path.join(launcher.SUPPORT, 'App');
const LOG = path.join(os.homedir(), 'Library', 'Logs', 'VideoKey Studio', 'install.log');
const BREW = ['/opt/homebrew/bin/brew', '/usr/local/bin/brew'];
const HOMEBREW_INSTALL = '/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"';
const ENV = () => ({ ...process.env, PATH: `${path.join(os.homedir(), '.local', 'bin')}:${launcher.PATH}`, HOMEBREW_NO_AUTO_UPDATE: '1' });

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
const brew = () => BREW.find(file => fs.existsSync(file)) || null;

function log(line) {
  try { fs.mkdirSync(path.dirname(LOG), { recursive: true }); fs.appendFileSync(LOG, `${new Date().toISOString()} ${line}\n`); } catch {}
}

function quiet(file, args, options = {}) {
  return new Promise(resolve => execFile(file, args, { env: ENV(), timeout: 60000, ...options }, (error, stdout) => resolve({ ok: !error, stdout: String(stdout || '') })));
}

// a command with its output read line by line (git's progress comes on stderr, with \r between the updates)
function stream(file, args, { cwd, env, onLine, input } = {}) {
  return new Promise(resolve => {
    const child = spawn(file, args, { cwd, env: env || ENV(), stdio: [input == null ? 'ignore' : 'pipe', 'pipe', 'pipe'] });
    const read = data => String(data).split(/[\r\n]+/).map(s => s.trim()).filter(Boolean).forEach(line => { log(line); onLine?.(line); });
    child.stdout.on('data', read);
    child.stderr.on('data', read);
    if (input != null) { child.stdin.end(input); }
    child.on('error', error => { log(String(error)); resolve(-1); });
    child.on('exit', code => resolve(code));
  });
}

// in a Terminal window, because these installers ask for the Mac's password there
function inTerminal(name, command) {
  const file = path.join(os.tmpdir(), `videokey-${name}.command`);
  fs.writeFileSync(file, `#!/bin/zsh\necho "VideoKey Studio: ${name}"\n${command}\necho\necho "Готово. Це вікно можна закрити й повернутися до VideoKey Studio."\n`, { mode: 0o755 });
  spawn('/usr/bin/open', ['-a', 'Terminal', file], { detached: true, stdio: 'ignore' }).unref();
}

// The archive through the system's curl (Electron's own fetch broke on a 300 MB stream: undici «assert(!this.paused)»),
// its size watched for the share; then unpacked beside the final folder and moved in at once.
async function download(onShare) {
  const url = process.env.VIDEOKEY_INSTALL_CODE || `${SERVER}/download/studio`;
  const head = await quiet('/usr/bin/curl', ['-sfIL', '--max-time', '30', url]);
  const total = Number((head.stdout.match(/content-length:\s*(\d+)/gi) || []).pop()?.split(':')[1]) || 0;
  const archive = `${ROOT}.tar.gz`;
  fs.rmSync(archive, { force: true });
  const timer = setInterval(() => {
    try { const got = fs.statSync(archive).size; onShare(total ? `${Math.min(99, Math.floor(got * 100 / total))}%` : `${Math.round(got / 1048576)} МБ`); } catch {}
  }, 700);
  const fetched = await stream('/usr/bin/curl', ['-fsSL', '--retry', '3', '--connect-timeout', '30', '-o', archive, url]);
  clearInterval(timer);
  if (fetched !== 0) throw new Error('Не вдалося завантажити студію з сервера VideoKey. Перевірте інтернет і спробуйте ще раз.');
  const partial = `${ROOT}.download`;
  fs.rmSync(partial, { recursive: true, force: true });
  fs.mkdirSync(partial, { recursive: true });
  const code = await stream('/usr/bin/tar', ['-xzf', archive, '-C', partial]);
  fs.rmSync(archive, { force: true });
  if (code !== 0 || !launcher.isStudio(partial)) throw new Error(`Не вдалося розпакувати студію. Подробиці: ${LOG}`);
  fs.renameSync(partial, ROOT);
}

async function waitFor(check, minutes) {
  const end = Date.now() + minutes * 60000;
  while (Date.now() < end) {
    if (await check()) return true;
    await sleep(4000);
  }
  return false;
}

// page: { step(index, state, text), ask(kind, data) → Promise<answer> }
async function run(page) {
  log('--- install');
  // 1. Homebrew, with Apple's command line tools (git, the compilers Python's packages need)
  if (!brew() || !(await quiet('/usr/bin/xcode-select', ['-p'])).ok) {
    page.step(0, 'work', 'Відкрили Термінал: введіть там пароль від Mac і натисніть Return, коли попросить');
    inTerminal('Homebrew', HOMEBREW_INSTALL);
    const ready = await waitFor(async () => !!brew() && (await quiet('/usr/bin/xcode-select', ['-p'])).ok, 90);
    if (!ready) throw new Error('Homebrew не встановився за півтори години. Подивіться вікно Терміналу й відкрийте VideoKey Studio ще раз.');
  }
  page.step(0, 'done', 'Homebrew і інструменти Apple');

  // 2. the studio's code
  if (!launcher.isStudio(ROOT)) {
    fs.mkdirSync(path.dirname(ROOT), { recursive: true });
    page.step(1, 'work', 'Завантажуємо…');
    await download(share => page.step(1, 'work', `Завантажуємо · ${share}`));
  }
  fs.writeFileSync(path.join(launcher.SUPPORT, 'desktop.json'), JSON.stringify({ root: ROOT }, null, 2));
  page.step(1, 'done', 'Студію завантажено');

  // 3. everything else: Python 3.13 with the packages, ffmpeg, node, the Whisper model, VideoKey Motion, Chromium
  page.step(2, 'work', 'Це займе 5–15 хвилин…');
  const missing = [];
  let section = '';
  await stream('/usr/bin/python3', ['tools/doctor.py', '--install'], { cwd: ROOT, env: { ...ENV(), PYTHONUNBUFFERED: '1' }, onLine: line => {
    if (!/^[✓✗·→]/.test(line) && !line.startsWith('Студія:')) section = line;
    if (line.startsWith('✓')) page.step(2, 'work', `${section}: ${line.slice(1).trim()}`);
    if (line.startsWith('✗')) missing.push(line.slice(1).trim());
  } });
  // Claude Code and its sign-in are the client's own (user, 5 December 2026: «клод не нада встановляти»); the doctor
  // still names them, and the studio's own check shows them later
  const notClaude = missing.filter(text => !/Claude/.test(text));
  if (notClaude.length) throw new Error(`Не встановилось: ${notClaude.join('; ')}. Подробиці: ${LOG}`);
  page.step(2, 'done', 'Усе встановлено');
  log('--- installed');
}

module.exports = { run, ROOT, SERVER, LOG };

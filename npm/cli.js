#!/usr/bin/env node
// md-converters для npm: обёртка над Python-приложением.
//
// Приложение написано на Python 3.14. При первом запуске обёртка готовит
// собственное окружение в папке пользователя (не в node_modules, чтобы оно
// пережило переустановку пакета и не требовало прав администратора):
//   Windows: %LOCALAPPDATA%\md-converters\<версия>\venv
//   Linux/macOS: ~/.local/share/md-converters/<версия>/venv
// Зависимости ставятся строго по uv.lock (requirements.txt с хешами,
// собирается при упаковке), сам пакет — из готового колеса в npm/wheel.
//
// Порядок поиска инструмента установки:
//   1. uv в PATH или ранее поставленный обёрткой uv;
//   2. Python 3.14 в системе — venv + pip;
//   3. официальный установщик uv (astral.sh) в папку обёртки, без правки
//      PATH; uv сам скачает Python 3.14.
//
// Запуск: без аргументов или с «gui» — Web-GUI (откроется браузер);
// иначе аргументы передаются команде tomd.
//
// Язык сообщений – как у Python-команд (md_i18n.py): английский по
// умолчанию, русский – --lang ru (--lang=ru) или MD_CONVERTERS_LANG=ru,
// флаг выше окружения. Флаг обёртка снимает с аргументов сама, а язык
// передаёт окну и tomd одной переменной окружения MD_CONVERTERS_LANG.

'use strict';

const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawnSync } = require('child_process');

const PKG = require('../package.json');
const VERSION = PKG.version;
const HERE = __dirname;
const IS_WIN = process.platform === 'win32';
const PY_MINOR = '3.14';

function dataRoot() {
  if (process.env.MD_CONVERTERS_HOME) return process.env.MD_CONVERTERS_HOME;
  if (IS_WIN) {
    const base = process.env.LOCALAPPDATA ||
      path.join(os.homedir(), 'AppData', 'Local');
    return path.join(base, 'md-converters');
  }
  const base = process.env.XDG_DATA_HOME ||
    path.join(os.homedir(), '.local', 'share');
  return path.join(base, 'md-converters');
}

const ROOT = dataRoot();
const HOME = path.join(ROOT, VERSION);
const VENV = path.join(HOME, 'venv');
const MARK = path.join(HOME, 'installed.json');
const BIN = IS_WIN ? path.join(VENV, 'Scripts') : path.join(VENV, 'bin');
const VPY = path.join(BIN, IS_WIN ? 'python.exe' : 'python');

function say(msg) { process.stderr.write(`[md-converters] ${msg}\n`); }

// Ошибка — исключением, а не process.exit: иначе не выполняется finally,
// и блокировка установки остаётся висеть после обрыва сети.
class UserError extends Error {
  constructor(msg, exitCode = 1) {
    super(msg);
    this.exitCode = exitCode;
  }
}

function fail(msg) {
  throw new UserError(msg);
}

// --- язык ---------------------------------------------------------------

// 'RU', 'ru-RU', 'ru_RU.UTF-8' -> 'ru', как md_i18n.normalize(); прочее
// -> null.
function normLang(v) {
  if (typeof v !== 'string') return null;
  const head = v.trim().toLowerCase().replace(/_/g, '-')
    .split('-')[0].split('.')[0];
  return head === 'en' || head === 'ru' ? head : null;
}

let LANG = normLang(process.env.MD_CONVERTERS_LANG) || 'en';

function t(en, ru) { return LANG === 'ru' ? ru : en; }

// Значение флага --lang – только en или ru, регистр не важен. Мягкая
// normLang – для MD_CONVERTERS_LANG: с ней за язык сошло бы имя файла
// ru.pdf, забытое после --lang.
function flagLang(v) {
  if (typeof v !== 'string') return null;
  const s = v.trim().toLowerCase();
  return s === 'en' || s === 'ru' ? s : null;
}

// Флаги tomd со значением – convert_to_md._VALUE_FLAGS (сверяет
// tests/test_npm_cli.py).
const TOMD_VALUE_FLAGS = new Set([
  '-o', '--output', '--only', '--pdf-tables', '--max-input-mb',
  '--max-url-mb', '--url-timeout', '--conversion-timeout',
]);

// Отдаст ли tomd (argparse) токену tok следующий токен как значение,
// как md_i18n._wants_value: флаг со значением целиком или группа
// коротких флагов, где первый флаг со значением последний («-fo» –
// -f и -o без значения). В «-ofoo», «-fofoo», «-fo=x» значение -o –
// остаток токена.
function wantsValue(tok) {
  if (TOMD_VALUE_FLAGS.has(tok)) return true;
  if (tok.length < 2 || tok[0] !== '-' || tok[1] === '-') return false;
  if (tok.includes(' ')) return false; // как argparse: токен с пробелом – позиционный (папка «- Team memo»)
  for (let j = 1; j < tok.length; j++) {
    if (tok[j] === '=') return false;
    if (!/^[A-Za-z]$/.test(tok[j])) return false;
    if (TOMD_VALUE_FLAGS.has('-' + tok[j])) return j === tok.length - 1;
  }
  return false;
}

// Снимает --lang X и --lang=X с аргументов (до «--») и возвращает язык
// первого флага, без флага – null. Иначе «md-converters --lang ru» без
// файлов ушёл бы в tomd, а не в окно. Первый флаг включается сразу:
// ошибка в следующем уже на его языке, как у tomd (peek_lang).
// --lang сразу после флага со значением (-o, --only…) не трогаем, как
// md_i18n.split_lang с _VALUE_FLAGS: иначе «-o --lang ru x.md» снимал
// флаг, и tomd принимал x.md за папку вывода. То же после группы
// коротких флагов с -o последним (-fo, -rfo) – см. wantsValue.
function takeLang(args) {
  let lang = null;
  for (let i = 0; i < args.length && args[i] !== '--';) {
    let v;
    if (i > 0 && wantsValue(args[i - 1])) {
      i++;
      continue;
    }
    if (args[i] === '--lang') {
      v = args[i + 1];
      args.splice(i, 2);
    } else if (args[i].startsWith('--lang=')) {
      v = args[i].slice('--lang='.length);
      args.splice(i, 1);
    } else {
      i++;
      continue;
    }
    const n = flagLang(v);
    if (!n) {
      // Код 2 – как у tomd на неверные аргументы.
      throw new UserError(t('[error] --lang requires en or ru.',
        '[ошибка] Флагу --lang нужно значение en или ru.'), 2);
    }
    if (!lang) {
      lang = n;
      LANG = n;
    }
  }
  return lang;
}

// Дочерний Python пишет в кодировке консоли (cp1252, cp866): путь
// с кириллицей ломался ещё в print(sys.executable). Явный UTF-8.
function baseEnv() {
  return Object.assign({}, process.env,
    { PYTHONIOENCODING: 'utf-8', PYTHONUTF8: '1' });
}

function run(cmd, args, opts = {}) {
  const r = spawnSync(cmd, args, {
    stdio: opts.quiet ? 'pipe' : 'inherit',
    env: opts.env || baseEnv(),
    windowsHide: true,
    encoding: 'utf8',
  });
  return r;
}

function ok(cmd, args, opts) {
  const r = run(cmd, args, opts);
  return !r.error && r.status === 0 ? r : null;
}

// --- инструменты --------------------------------------------------------

function uvEnv() {
  // Корпоративные сети подменяют сертификаты: uv берёт корни из хранилища
  // системы. Python, который скачивает uv, кладём в папку обёртки.
  const env = baseEnv();
  if (!('UV_NATIVE_TLS' in env)) env.UV_NATIVE_TLS = '1';
  if (!('UV_PYTHON_INSTALL_DIR' in env)) {
    env.UV_PYTHON_INSTALL_DIR = path.join(ROOT, 'python');
  }
  return env;
}

function findUv() {
  const own = path.join(ROOT, 'uv', IS_WIN ? 'uv.exe' : 'uv');
  for (const c of [own, 'uv']) {
    if (ok(c, ['--version'], { quiet: true })) return c;
  }
  return null;
}

function findPython314() {
  const probe = ['-c', 'import sys; print(sys.executable); ' +
    'sys.exit(0 if sys.version_info[:2] == (3, 14) else 1)'];
  const cands = IS_WIN
    ? [['py', ['-3.14']], ['python3.14', []], ['python', []]]
    : [['python3.14', []], ['python3', []], ['python', []]];
  for (const [cmd, pre] of cands) {
    const r = ok(cmd, pre.concat(probe), { quiet: true });
    if (r) return r.stdout.trim().split(/\r?\n/).pop();
  }
  return null;
}

function installUv() {
  say(t('Installing uv (the Python manager from Astral) to ',
    'Ставлю uv (менеджер Python от Astral) в ') + path.join(ROOT, 'uv'));
  const env = Object.assign(baseEnv(), {
    UV_INSTALL_DIR: path.join(ROOT, 'uv'),
    UV_NO_MODIFY_PATH: '1',
    INSTALLER_NO_MODIFY_PATH: '1',
  });
  // Запуск из PowerShell 7 передаёт его PSModulePath, и Windows PowerShell
  // 5.1 не загружает свои модули (Get-ExecutionPolicy и др.) — установщик
  // падает. Без переменной 5.1 берёт свои пути сам.
  delete env.PSModulePath;
  const r = IS_WIN
    ? run('powershell', ['-NoProfile', '-ExecutionPolicy', 'Bypass',
      '-Command', 'irm https://astral.sh/uv/install.ps1 | iex'], { env })
    : run('sh', ['-c', 'curl -LsSf https://astral.sh/uv/install.sh | sh'],
      { env });
  if (r.error || r.status !== 0) return null;
  return findUv();
}

// --- установка ----------------------------------------------------------

function wheelPath() {
  const dir = path.join(HERE, 'wheel');
  const w = fs.existsSync(dir)
    ? fs.readdirSync(dir).filter((f) => f.endsWith('.whl')) : [];
  if (w.length !== 1) {
    fail(t(`No Python wheel found in the package (${dir}). ` +
      'Reinstall the package.',
      `В пакете нет колеса Python (${dir}). Переустановите пакет.`));
  }
  return path.join(dir, w[0]);
}

function alive(pid) {
  try {
    process.kill(pid, 0);
    return true;
  } catch (e) {
    return e.code === 'EPERM';
  }
}

// Блокировка установки: папка .lock с владельцем (pid и метка). Чужая
// снимается, только если её процесс мёртв, — возраст папки ничего не
// доказывает (медленная сеть). Снимаем только свою.
function lock() {
  fs.mkdirSync(HOME, { recursive: true });
  const l = path.join(HOME, '.lock');
  const owner = path.join(l, 'owner.json');
  const me = { pid: process.pid, token: `${process.pid}-${Date.now()}-` +
    Math.random().toString(36).slice(2) };
  for (let attempt = 0; attempt < 2; attempt++) {
    try {
      fs.mkdirSync(l);
      fs.writeFileSync(owner, JSON.stringify(me));
      return () => {
        try {
          const cur = JSON.parse(fs.readFileSync(owner, 'utf8'));
          if (cur.token === me.token) {
            fs.rmSync(l, { recursive: true, force: true });
          }
        } catch (e) { /* уже снята */ }
      };
    } catch (e) {
      let other = null;
      try {
        other = JSON.parse(fs.readFileSync(owner, 'utf8'));
      } catch (e2) { /* владелец ещё не записан или файл битый */ }
      const young = Date.now() - fs.statSync(l).mtimeMs < 2 * 60 * 1000;
      if ((other && alive(other.pid)) || (!other && young)) {
        fail(t('Setup is already running in another window. Wait for ' +
               'it to finish, then run again.',
               'Установка уже идёт в другом окне. Дождитесь её и ' +
               'запустите снова.'));
      }
      fs.rmSync(l, { recursive: true, force: true });
    }
  }
  fail(t(`Could not acquire the setup lock: ${l}`,
    `Не удалось захватить блокировку установки: ${l}`));
}

function install() {
  const req = path.join(HERE, 'requirements.txt');
  const whl = wheelPath();
  if (!fs.existsSync(req)) {
    fail(t(`${req} is missing from the package. Reinstall the package.`,
      `В пакете нет ${req}. Переустановите.`));
  }
  say(t(`First run of version ${VERSION}: setting up Python ${PY_MINOR} ` +
      'and libraries (about 400 MB, a few minutes).',
      `Первый запуск версии ${VERSION}: готовлю Python ${PY_MINOR} и ` +
      'библиотеки (около 400 МБ, несколько минут).'));
  say(t(`Folder: ${HOME}`, `Папка: ${HOME}`));
  const unlock = lock();
  try {
    // Старый маркер не должен пережить пересборку: иначе после обрыва
    // сети полусобранное окружение сочтётся готовым.
    fs.rmSync(MARK, { force: true });
    fs.rmSync(VENV, { recursive: true, force: true });
    let uv = findUv();
    const sysPy = uv ? null : findPython314();
    if (!uv && !sysPy) uv = installUv();
    if (uv) {
      const env = uvEnv();
      if (!ok(uv, ['venv', '--python', PY_MINOR, VENV], { env })) {
        fail(t('uv could not create the Python 3.14 environment. Check ' +
               'your internet connection and proxy (HTTPS_PROXY).',
               'uv не смог создать окружение Python 3.14. Проверьте ' +
               'интернет и прокси (HTTPS_PROXY).'));
      }
      if (!ok(uv, ['pip', 'install', '--python', VPY, '-r', req],
        { env })) {
        fail(t('Could not install the libraries. Check your internet ' +
               'connection.',
               'Не удалось поставить библиотеки. Проверьте интернет.'));
      }
      if (!ok(uv, ['pip', 'install', '--python', VPY, '--no-deps', whl],
        { env })) {
        fail(t('Could not install md-converters.',
               'Не удалось поставить md-converters.'));
      }
    } else if (sysPy) {
      say(t(`Using system Python: ${sysPy}`,
        `Использую системный Python: ${sysPy}`));
      if (!ok(sysPy, ['-m', 'venv', VENV])) {
        fail(t('Could not create the Python environment.',
               'Не создалось окружение.'));
      }
      if (!ok(VPY, ['-m', 'pip', 'install', '--disable-pip-version-check',
        '--require-hashes', '-r', req])) {
        fail(t('Could not install the libraries. Check your internet ' +
               'connection.',
               'Не удалось поставить библиотеки. Проверьте интернет.'));
      }
      if (!ok(VPY, ['-m', 'pip', 'install', '--disable-pip-version-check',
        '--no-deps', whl])) {
        fail(t('Could not install md-converters.',
               'Не удалось поставить md-converters.'));
      }
    } else {
      fail(t('Python 3.14 not found and uv could not be installed. ' +
             'Install Python 3.14 from https://www.python.org/downloads/ ' +
             '(check "Add python.exe to PATH") and run again.',
             'Не нашёл Python 3.14 и не смог поставить uv. Поставьте ' +
             'Python 3.14 с https://www.python.org/downloads/ (галочка ' +
             '«Add python.exe to PATH») и запустите снова.'));
    }
    if (!ok(VPY, ['-c', 'import convert_to_md, gui_server'],
      { quiet: true })) {
      fail(t('The environment is set up, but the app cannot be imported.',
             'Окружение собрано, но приложение не импортируется.'));
    }
    fs.writeFileSync(MARK, JSON.stringify({
      version: VERSION, at: new Date().toISOString(),
    }));
    cleanupOld();
    say(t('Done.', 'Готово.'));
  } finally {
    unlock();
  }
}

function older(a, b) {
  const x = a.split('.').map(Number);
  const y = b.split('.').map(Number);
  for (let i = 0; i < 3; i++) if (x[i] !== y[i]) return x[i] < y[i];
  return false;
}

function cleanupOld() {
  // Окружения прежних версий занимают сотни мегабайт. Убираем только свои
  // готовые окружения БОЛЕЕ СТАРЫХ версий (есть installed.json) и только
  // не занятые установкой (нет .lock): более новая версия может работать
  // из другого окна.
  for (const d of fs.readdirSync(ROOT)) {
    const dir = path.join(ROOT, d);
    if (/^\d+\.\d+\.\d+$/.test(d) && older(d, VERSION) &&
        fs.existsSync(path.join(dir, 'installed.json')) &&
        !fs.existsSync(path.join(dir, '.lock'))) {
      try {
        fs.rmSync(dir, { recursive: true, force: true });
      } catch (e) { /* занято другим процессом — уберём в следующий раз */ }
    }
  }
}

// --- запуск -------------------------------------------------------------

function main() {
  const args = process.argv.slice(2);
  const lang = takeLang(args);
  if (args[0] === '-V') args[0] = '--version';  // tomd знает только --version
  if (args[0] === '--version') {
    process.stdout.write(`md-converters ${VERSION} (npm)\n`);
    if (!fs.existsSync(MARK)) return 0;
  }
  if (args[0] === '--where') {
    process.stdout.write(`${HOME}\n`);
    return 0;
  }
  if (args[0] === '--reinstall') {
    fs.rmSync(MARK, { force: true });
    args.shift();
  }
  if (!fs.existsSync(MARK) || !fs.existsSync(VPY)) install();
  const gui = args.length === 0 || args[0] === 'gui';
  const exe = path.join(BIN, (gui ? 'tomd-gui' : 'tomd') +
    (IS_WIN ? '.exe' : ''));
  // Без флага язык окружения доходит до Python-команд сам.
  const env = baseEnv();
  if (lang) env.MD_CONVERTERS_LANG = lang;
  const r = spawnSync(exe, gui ? args.slice(1) : args, {
    stdio: 'inherit', windowsHide: false, env,
  });
  if (r.error) {
    fail(t(`Could not start ${exe}: ${r.error.message}`,
      `Не запустился ${exe}: ${r.error.message}`));
  }
  return r.status === null ? 1 : r.status;
}

try {
  process.exit(main());
} catch (e) {
  say(e instanceof UserError ? e.message : String(e && e.stack || e));
  process.exit(e instanceof UserError ? e.exitCode : 1);
}

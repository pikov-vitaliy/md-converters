"""Язык окна (gui_static/index.html): английский по умолчанию, русский
переключателем.

Как в test_gui_frontend.py: скрипты самой страницы исполняются в node,
без браузера и без [gui]. DOM – маленькая заглушка: элементы с id и
ключами перевода берутся из настоящей разметки (html.parser), а
инлайн-скрипты страницы идут по порядку, как в браузере.
"""
import json
import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
INDEX = ROOT / "gui_static" / "index.html"

needs_node = pytest.mark.skipif(NODE is None, reason="нужен node")

# атрибут с ключом -> куда пишется перевод (как I18N_ATTRS в странице)
KEY_ATTRS = {
    "data-i18n": None,          # textContent
    "data-i18n-html": None,     # innerHTML
    "data-i18n-title": "title",
    "data-i18n-aria-label": "aria-label",
    "data-i18n-placeholder": "placeholder",
    "data-i18n-empty": "data-empty",
}
KEY_RE = re.compile(r"^[a-z]+(?:\.[A-Za-z]+)+$")
PLACEHOLDER_RE = re.compile(r"\{(\w+)\}")
# строка, которую сервер заменяет на язык по умолчанию
DEFAULT_MARK = 'data-default-lang="en"'
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "source", "track", "wbr"}


def _html() -> str:
    return INDEX.read_text(encoding="utf-8")


def _server_default(html: str, lang: str) -> str:
    """Та же подмена, что делает сервер при отдаче index.html."""
    return html.replace(DEFAULT_MARK, f'data-default-lang="{lang}"', 1)


class _Markup(HTMLParser):
    """Элементы с id или ключом перевода: тег, атрибуты, текст и
    внутренний HTML; отдельно атрибуты <html>."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.html_attrs = {}
        self.elements = []
        self._open = []  # (запись или None, тег)

    def _feed_open(self, chunk, text=False):
        for rec, _ in self._open:
            if rec is not None:
                rec["inner"] += chunk
                if text:
                    rec["text"] += chunk

    def handle_starttag(self, tag, attrs):
        attrs = {k: v or "" for k, v in attrs}
        self._feed_open(self.get_starttag_text())
        if tag == "html":
            self.html_attrs = attrs
            return
        rec = None
        if tag not in ("script", "style") and (
                "id" in attrs or any(a in attrs for a in KEY_ATTRS)):
            rec = {"tag": tag, "attrs": attrs, "text": "", "inner": ""}
            self.elements.append(rec)
        if tag not in VOID:
            self._open.append((rec, tag))

    def handle_endtag(self, tag):
        while self._open:
            if self._open.pop()[1] == tag:
                break
        self._feed_open(f"</{tag}>")

    def handle_data(self, data):
        self._feed_open(data, text=True)


def _markup(html: str) -> _Markup:
    parser = _Markup()
    parser.feed(html)
    return parser


def _scripts(html: str) -> list[tuple[str, str]]:
    """Инлайн-скрипты страницы по порядку: (атрибуты тега, код)."""
    return [(m.group(1), m.group(2)) for m in re.finditer(
        r"<script([^>]*)>(.*?)</script>", html, re.S)
        if "src=" not in m.group(1)]


def _dictionary_literal(code: str) -> str:
    start = code.index("const I18N = {")
    return code[start:code.index("\n};\n", start) + 3]


HARNESS = r"""
const vm = require("vm");
const SPEC = __SPEC__;
const SCRIPTS = __SCRIPTS__;
const BOOT_END = __BOOT_END__;
const tick = () => new Promise(r => setImmediate(r));

class El {
  constructor(tag, attrs, text) {
    this.tagName = tag.toUpperCase();
    this.attrs = Object.assign({}, attrs);
    this.children = [];
    this.text = text || "";
    this.html = null;
    this.style = {};
    this.listeners = {};
    this.checked = "checked" in this.attrs;
    this.value = "";
    this.selectedIndex = 0;
    const el = this;
    this.classList = {
      list: () => (el.getAttribute("class") || "").split(/\s+/)
        .filter(Boolean),
      add(c) {
        const l = this.list();
        if (!l.includes(c)) l.push(c);
        el.setAttribute("class", l.join(" "));
      },
      remove(c) {
        el.setAttribute("class",
          this.list().filter(x => x !== c).join(" "));
      },
      contains(c) { return this.list().includes(c); },
    };
  }
  getAttribute(n) {
    return Object.hasOwn(this.attrs, n) ? this.attrs[n] : null;
  }
  setAttribute(n, v) { this.attrs[n] = String(v); }
  hasAttribute(n) { return Object.hasOwn(this.attrs, n); }
  get id() { return this.getAttribute("id") || ""; }
  get title() { return this.getAttribute("title") || ""; }
  set title(v) { this.setAttribute("title", v); }
  get className() { return this.getAttribute("class") || ""; }
  set className(v) { this.setAttribute("class", v); }
  get textContent() {
    return this.text + this.children.map(c => c.textContent).join("");
  }
  set textContent(v) {
    this.text = String(v);
    this.html = null;
    this.children = [];
  }
  get innerHTML() { return this.html === null ? this.text : this.html; }
  set innerHTML(v) {
    this.html = String(v);
    this.text = this.html.replace(/<[^>]*>/g, "");
    this.children = [];
  }
  appendChild(c) {
    this.children.push(c);
    c.parentNode = this;
    return c;
  }
  prepend(c) {
    this.children.unshift(c);
    c.parentNode = this;
  }
  remove() {
    const p = this.parentNode;
    if (p) p.children = p.children.filter(c => c !== this);
  }
  addEventListener(type, fn) {
    (this.listeners[type] = this.listeners[type] || []).push(fn);
  }
  click() { (this.listeners.click || []).forEach(fn => fn({})); }
  scrollIntoView() {}
  *walk() {
    for (const c of this.children) {
      yield c;
      yield* c.walk();
    }
  }
  querySelectorAll(sel) {
    let m = /^\[([\w-]+)\]$/.exec(sel);
    if (m) return [...this.walk()].filter(e => e.hasAttribute(m[1]));
    m = /^\.([\w-]+)$/.exec(sel);
    if (m)
      return [...this.walk()].filter(e => e.classList.contains(m[1]));
    throw new Error("заглушка DOM не знает селектор " + sel);
  }
}

function makeDocument() {
  const root = new El("html", SPEC.html);
  const body = root.appendChild(new El("body", {}));
  for (const e of SPEC.elements)
    body.appendChild(new El(e.tag, e.attrs, e.text));
  const listeners = {};
  return {
    documentElement: root,
    hidden: false,
    getElementById: id => [...root.walk()].find(e => e.id === id) || null,
    querySelectorAll: sel => root.querySelectorAll(sel),
    createElement: tag => new El(tag, {}),
    addEventListener(type, fn) {
      (listeners[type] = listeners[type] || []).push(fn);
    },
    fire(type) { (listeners[type] || []).forEach(fn => fn({})); },
  };
}

// broken: хранилище запрещено (приватное окно, политика браузера)
function makeStorage(init, broken) {
  const data = Object.assign({}, init);
  const deny = () => { throw new Error("SecurityError"); };
  return {
    data,
    getItem: k => broken ? deny()
      : (Object.hasOwn(data, k) ? data[k] : null),
    setItem: (k, v) => broken ? deny() : (data[k] = String(v)),
    removeItem: k => { delete data[k]; },
  };
}

// Открыть страницу: все инлайн-скрипты по порядку (upto – только
// первые), затем DOMContentLoaded. Хранилище переживает «перезагрузку».
function load(storage, upto) {
  const document = makeDocument();
  const page = {document, storage, fetches: [], opened: [], alerts: [],
    intervals: []};
  const sandbox = {
    document,
    localStorage: storage,
    navigator: {},
    console,
    Headers,
    FormData,
    alert: m => page.alerts.push(String(m)),
    setInterval: fn => { page.intervals.push(fn); return 1; },
    setTimeout: () => 1,
    fetch: (url, init) => {
      const h = init && init.headers;
      page.fetches.push({url, method: (init && init.method) || "GET",
        xlang: h && typeof h.get === "function" ? h.get("X-Lang") : null});
      return Promise.resolve({ok: false, status: 400,
        json: async () => ({error: "stub", version: "9.9.9"})});
    },
  };
  sandbox.window = sandbox;
  sandbox.open = u => page.opened.push(u);
  vm.createContext(sandbox);
  for (const code of SCRIPTS.slice(0, upto === undefined
      ? SCRIPTS.length : upto))
    vm.runInContext(code, sandbox);
  if (upto === undefined) document.fire("DOMContentLoaded");
  page.run = code => vm.runInContext(code, sandbox);
  page.toggle = () => document.getElementById("langToggle").click();
  return page;
}

// Что сейчас видно: текст по ключам data-i18n*, атрибуты по ключам
function snapshot(page) {
  const d = page.document;
  const out = {lang: d.documentElement.getAttribute("lang"),
    pending: d.documentElement.classList.contains("i18n-pending"),
    text: {}, html: {}, attr: {}};
  for (const el of d.querySelectorAll("[data-i18n]"))
    out.text[el.getAttribute("data-i18n")] = el.textContent;
  for (const el of d.querySelectorAll("[data-i18n-html]"))
    out.html[el.getAttribute("data-i18n-html")] = el.innerHTML;
  const attrs = [["data-i18n-title", "title"],
    ["data-i18n-aria-label", "aria-label"],
    ["data-i18n-placeholder", "placeholder"],
    ["data-i18n-empty", "data-empty"]];
  for (const [src, dst] of attrs)
    for (const el of d.querySelectorAll("[" + src + "]"))
      out.attr[src + " " + el.getAttribute(src)] = el.getAttribute(dst);
  return out;
}

function byKey(page, key) {
  return page.document.querySelectorAll("[data-i18n]")
    .filter(e => e.getAttribute("data-i18n") === key)
    .map(e => e.textContent).sort();
}

(async () => {
__BODY__
})().catch(e => {
  console.error(e && e.stack || e);
  process.exit(1);
});
"""


def _node(body: str, html: str) -> dict:
    """Исполнить body в обвязке со страницей html; body печатает JSON."""
    markup = _markup(html)
    spec = {"html": markup.html_attrs, "elements": markup.elements}
    scripts = _scripts(html)
    boot_end = next(i for i, (attrs, _) in enumerate(scripts)
                    if 'id="langBoot"' in attrs) + 1
    subs = {
        "SPEC": json.dumps(spec, ensure_ascii=False),
        "SCRIPTS": json.dumps([code for _, code in scripts],
                              ensure_ascii=False),
        "BOOT_END": str(boot_end),
        "BODY": body,
    }
    js = re.sub(r"__(SPEC|SCRIPTS|BOOT_END|BODY)__",
                lambda m: subs[m.group(1)], HARNESS)
    done = subprocess.run(
        [NODE, "-"], input=js, capture_output=True,
        text=True, encoding="utf-8", timeout=60,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def _dictionary(html: str) -> dict:
    """Словарь I18N страницы как есть (через node, без разбора JS)."""
    code = next(c for a, c in _scripts(html) if 'id="i18n"' in a)
    js = _dictionary_literal(code) + "\nconsole.log(JSON.stringify(I18N));"
    done = subprocess.run(
        [NODE, "-"], input=js, capture_output=True,
        text=True, encoding="utf-8", timeout=60,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def _expect_shown(state: dict, words: dict) -> None:
    """Всё помеченное ключами показано из словаря одного языка."""
    for key, text in state["text"].items():
        if isinstance(words[key], str):
            assert text == words[key], key
    for key, html in state["html"].items():
        assert html == words[key], key
    for spot, value in state["attr"].items():
        assert value == words[spot.split(" ", 1)[1]], spot


def test_default_lang_marker_for_server():
    """Сервер подставляет язык заменой строки data-default-lang="en":
    она одна на весь файл и стоит в теге <html>, иначе замена уйдёт
    не туда или не случится."""
    html = _html()
    assert html.count(DEFAULT_MARK) == 1
    tag = re.search(r"<html\b[^>]*>", html).group(0)
    assert DEFAULT_MARK in tag
    assert 'lang="en"' in tag


def test_only_api_fetch_calls_fetch():
    """Запросы к /api/ идут только через apiFetch (он ставит X-Lang):
    голый fetch( остался только внутри неё."""
    html = _html()
    code = "\n".join(c for _, c in _scripts(html))
    start = code.index("function apiFetch(")
    end = code.index("\n}\n", start) + 3
    rest = code[:start] + code[end:]
    assert not re.findall(r"(?<![\w.])fetch\(", rest)
    assert re.search(r"(?<![\w.])fetch\(", code[start:end])


def test_preview_strips_document_data_attributes():
    """В превью чужой документ: его атрибуты data-* (и data-i18n*)
    DOMPurify снимает, иначе смена языка приняла бы их за свои ключи и
    переписала бы текст документа. В node нет DOMPurify, поэтому
    проверяется сам вызов sanitize."""
    code = "\n".join(c for _, c in _scripts(_html()))
    start = code.index("function showPreview(")
    body = code[start:code.index("\n}\n", start)]
    calls = re.findall(r"DOMPurify\.sanitize\((.*?)\);", body, re.S)
    assert calls
    assert all(re.search(r"ALLOW_DATA_ATTR:\s*false", c) for c in calls)


@needs_node
def test_dictionary_matches_markup_and_script():
    """Каждый ключ из разметки и скриптов есть в en и в ru, и лишних
    ключей в словаре нет; подстановки совпадают; строки для innerHTML
    без подстановок (данные туда не попадают)."""
    html = _html()
    words = _dictionary(html)
    assert set(words) == {"en", "ru"}
    assert set(words["en"]) == set(words["ru"])
    assert all(KEY_RE.match(k) for k in words["en"])

    used = set()
    html_keys = set()
    for el in _markup(html).elements:
        for attr in KEY_ATTRS:
            if attr in el["attrs"]:
                used.add(el["attrs"][attr])
                if attr == "data-i18n-html":
                    html_keys.add(el["attrs"][attr])
    for attrs, code in _scripts(html):
        if 'id="i18n"' in attrs:
            code = code.replace(_dictionary_literal(code), "")
        used |= {k for k in re.findall(r'"([^"\n]+)"', code)
                 if KEY_RE.match(k)}
    assert used - set(words["en"]) == set(), "ключей нет в словаре"
    assert set(words["en"]) - used == set(), "лишние ключи словаря"

    def names(value):
        forms = value.values() if isinstance(value, dict) else [value]
        return {n for f in forms for n in PLACEHOLDER_RE.findall(f)}

    for key in words["en"]:
        for lang in ("en", "ru"):
            value = words[lang][key]
            assert value, (lang, key)
            if isinstance(value, dict):
                assert value.get("other"), (lang, key)
        assert names(words["en"][key]) == names(words["ru"][key]), key
    for key in html_keys:
        assert not names(words["en"][key]), key


@needs_node
def test_markup_is_english_dictionary_text():
    """Разметка написана по-английски теми же строками, что в
    словаре en: до скриптов и без них окно английское, а при
    английском языке ничего не меняется на глазах."""
    html = _html()
    en = _dictionary(html)["en"]
    for el in _markup(html).elements:
        attrs = el["attrs"]
        if "data-i18n" in attrs:
            assert el["text"] == en[attrs["data-i18n"]]
        if "data-i18n-html" in attrs:
            assert el["inner"] == en[attrs["data-i18n-html"]]
        for attr, target in KEY_ATTRS.items():
            if target and attr in attrs:
                assert attrs[target] == en[attrs[attr]], attr


@needs_node
def test_empty_output_folder_hint_says_download_only():
    """Пустая «Папка вывода» при загрузке через браузер и по URL – .md
    только для скачивания (сервер пишет во временную папку и удаляет
    её). Видимая подсказка поля обещала «рядом с исходником» – так
    работает лишь режим «С диска», где поле не используется."""
    html = _html()
    words = _dictionary(html)
    field = next(el for el in _markup(html).elements
                 if el["attrs"].get("id") == "outDir")
    assert field["attrs"]["placeholder"] == "Empty: download only"
    assert words["en"]["opt.outDir.placeholder"] == "Empty: download only"
    assert words["ru"]["opt.outDir.placeholder"] == (
        "Пусто: только скачивание")
    # всплывающая подсказка того же поля говорит то же самое
    assert "(empty = download only)" in words["en"]["opt.outDir.title"]
    assert "(пусто = только скачивание)" in words["ru"]["opt.outDir.title"]


@needs_node
def test_english_by_default():
    """Без сохранённого выбора и с языком сервера en: <html lang="en">,
    подписи из словаря en, кнопка языка предлагает RU, класс
    i18n-pending не ставится."""
    html = _html()
    got = _node("""
      const page = load(makeStorage({}));
      await tick();
      console.log(JSON.stringify({state: snapshot(page),
        stored: page.storage.data["mdc-lang"] || null,
        ver: page.document.getElementById("ver").textContent}));
    """, html)
    en = _dictionary(html)["en"]
    state = got["state"]
    assert state["lang"] == "en"
    assert not state["pending"]
    _expect_shown(state, en)
    assert state["text"]["lang.toggle"] == "RU"
    assert got["stored"] is None
    assert got["ver"] == "v9.9.9"


@needs_node
def test_switch_to_russian_survives_reload():
    """Кнопка языка переводит окно без перезагрузки и запоминает выбор
    в localStorage["mdc-lang"]; после перезагрузки окно сразу русское,
    а до перевода разметки страница скрыта (i18n-pending)."""
    html = _html()
    got = _node("""
      const storage = makeStorage({});
      let page = load(storage);
      page.toggle();
      const switched = snapshot(page);
      const boot = snapshot(load(storage, BOOT_END));
      page = load(storage);
      const reloaded = snapshot(page);
      page.toggle();
      console.log(JSON.stringify({switched, boot, reloaded,
        back: snapshot(page), stored: storage.data["mdc-lang"]}));
    """, html)
    words = _dictionary(html)
    for name in ("switched", "reloaded"):
        state = got[name]
        assert state["lang"] == "ru", name
        assert not state["pending"], name
        _expect_shown(state, words["ru"])
        assert state["text"]["lang.toggle"] == "EN"
    assert got["boot"]["lang"] == "ru"
    assert got["boot"]["pending"], "русская страница не скрыта до перевода"
    assert got["back"]["lang"] == "en"
    _expect_shown(got["back"], words["en"])
    assert got["stored"] == "en"


@needs_node
def test_server_default_ru_without_saved_choice():
    """Сервер подставил data-default-lang="ru" (та же замена строки) –
    без сохранённого выбора окно русское и ничего не сохраняет; выбор
    кнопкой (en) сильнее языка сервера."""
    html = _server_default(_html(), "ru")
    got = _node("""
      const fresh = load(makeStorage({}));
      await tick();
      const saved = load(makeStorage({"mdc-lang": "en"}));
      const junk = load(makeStorage({"mdc-lang": "de"}));
      console.log(JSON.stringify({fresh: snapshot(fresh),
        stored: fresh.storage.data["mdc-lang"] || null,
        flags: fresh.fetches.map(f => f.xlang),
        saved: snapshot(saved), junk: snapshot(junk)}));
    """, html)
    words = _dictionary(html)
    assert got["fresh"]["lang"] == "ru"
    _expect_shown(got["fresh"], words["ru"])
    assert got["stored"] is None
    assert got["flags"] == ["ru"]
    assert got["saved"]["lang"] == "en"
    _expect_shown(got["saved"], words["en"])
    # мусор в хранилище не язык: берётся язык сервера
    assert got["junk"]["lang"] == "ru"


@needs_node
def test_storage_unavailable_falls_back_to_server_language():
    """localStorage бросает исключение: окно открывается на языке
    сервера, кнопка всё равно переключает язык (без запоминания)."""
    for server, other in (("en", "ru"), ("ru", "en")):
        html = _server_default(_html(), server)
        got = _node("""
          const page = load(makeStorage({}, true));
          const first = snapshot(page);
          page.toggle();
          console.log(JSON.stringify({first, second: snapshot(page)}));
        """, html)
        assert got["first"]["lang"] == server
        assert not got["first"]["pending"]
        assert got["second"]["lang"] == other


@needs_node
def test_every_api_request_carries_x_lang():
    """Все запросы окна к /api/ (флаги, heartbeat, четыре вида
    конвертации) несут X-Lang текущего языка; ссылки скачивания –
    параметр lang (window.open заголовков не передаёт)."""
    html = _html()
    got = _node("""
      const page = load(makeStorage({}));
      await tick();
      async function everything() {
        page.intervals.forEach(fn => fn());
        page.run('document.getElementById("urlInput").value = "https://e.x"');
        await page.run("convertURL()");
        await page.run("convertPicked('files')");
        await page.run("convertFiles([{name: 'a.pdf', size: 10}])");
        await page.run("convertFolderZip([{name: 'a.pdf', size: 10, "
          + "webkitRelativePath: 'd/a.pdf'}])");
        page.run("download('d 1'); downloadZip('z1')");
        const out = {fetches: page.fetches.slice(),
          opened: page.opened.slice()};
        page.fetches.length = 0;
        page.opened.length = 0;
        return out;
      }
      const en = await everything();
      page.toggle();
      const ru = await everything();
      console.log(JSON.stringify({en, ru}));
    """, html)
    convert = {"/api/heartbeat", "/api/convert/url", "/api/convert/picked",
               "/api/convert/files", "/api/convert/zip"}
    assert {f["url"] for f in got["en"]["fetches"]} == (
        convert | {"/api/flags"})
    assert {f["url"] for f in got["ru"]["fetches"]} == convert
    for lang in ("en", "ru"):
        assert [f["xlang"] for f in got[lang]["fetches"]] == (
            [lang] * len(got[lang]["fetches"]))
        assert got[lang]["opened"] == [
            f"/api/download?dl_id=d%201&lang={lang}",
            f"/api/download_zip?zip_id=z1&lang={lang}",
        ]


@needs_node
def test_script_built_rows_follow_language():
    """Строки, которые строит скрипт, переводятся вместе с окном: строка
    архива (с числом файлов), кнопки «Preview» и «Download all»,
    подсказка кнопки темы; alert о размере – на текущем языке."""
    html = _html()
    got = _node("""
      const page = load(makeStorage({}));
      page.run(`handleSSE({event: "zip", zip_id: "z1", count: 1});
        handleSSE({event: "zip", zip_id: "z2", count: 3});
        handleSSE({event: "done", file: "a.pdf", status: "ok",
          preview: "# A", download_id: "d1"});`);
      const rows = () => ({zip: byKey(page, "zip.ready"),
        download: byKey(page, "zip.download"),
        preview: byKey(page, "res.preview"),
        theme: page.document.getElementById("themeToggle").title});
      const big = "checkSize({name: 'big.pdf', size: 200 * 1048576})";
      page.run(big);
      const en = rows();
      page.toggle();
      page.run(big);
      console.log(JSON.stringify({en, ru: rows(), alerts: page.alerts,
        dark: page.document.documentElement.getAttribute("data-theme")
          === "dark"}));
    """, html)
    assert got["en"]["zip"] == ["📦 Archive ready: 1 file",
                                "📦 Archive ready: 3 files"]
    assert got["ru"]["zip"] == ["📦 Архив готов: 1 файл(ов)",
                                "📦 Архив готов: 3 файл(ов)"]
    assert got["en"]["download"] == ["Download all (.zip)"] * 2
    assert got["ru"]["download"] == ["Скачать всё (.zip)"] * 2
    assert got["en"]["preview"] == ["Preview"]
    assert got["ru"]["preview"] == ["Превью"]
    if got["dark"]:
        assert (got["en"]["theme"], got["ru"]["theme"]) == (
            "Light theme", "Светлая тема")
    else:
        assert (got["en"]["theme"], got["ru"]["theme"]) == (
            "Dark theme", "Тёмная тема")
    assert got["alerts"] == [
        "File big.pdf: 200 MB exceeds the 100 MB limit",
        "Файл big.pdf: 200 МБ — лимит 100 МБ",
    ]

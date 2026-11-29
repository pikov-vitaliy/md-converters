"""Язык окна: X-Lang, параметр lang, --lang и MD_CONVERTERS_LANG.

Английский по умолчанию, русский — по запросу. Каждый запрос идёт на
своём языке (ASGI-middleware + contextvars), включая поток SSE и
работу в потоках (run_in_threadpool, asyncio.to_thread). Проверки
русских текстов самих сценариев — в test_gui.py (X-Lang: ru).
"""
import ast
import asyncio
import io
import json
import os
import re
import string
import subprocess
import sys
import threading
import zipfile
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("uvicorn")

from fastapi.testclient import TestClient  # noqa: E402

import convert_to_md as core  # noqa: E402
import gui_server  # noqa: E402
import md_i18n  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

# Дешёвая проба языка: UNC-путь вывода отвергается ответом 400 ещё до
# сети и конвертации, текст причины — сообщение сервера.
_UNC = "\\\\server\\share"
_EN = "UNC paths are not allowed for the output folder"
_RU = "UNC-пути не разрешены для папки вывода"


@pytest.fixture(autouse=True)
def _english_window(monkeypatch):
    """Чистый старт: ни MD_CONVERTERS_LANG разработчика, ни языка окна,
    оставленного main() в другом тесте."""
    monkeypatch.delenv("MD_CONVERTERS_LANG", raising=False)
    monkeypatch.setattr(gui_server, "_default_lang", None)


@pytest.fixture
def client():
    with TestClient(
        gui_server.app, base_url="http://127.0.0.1:8765"
    ) as c:
        yield c


def _probe(client, headers=None, query=""):
    r = client.post(
        "/api/convert/url" + query,
        data={"url": "https://example.com/", "out_dir": _UNC},
        headers=headers or {},
    )
    assert r.status_code == 400
    return r.json()["error"]


def _events(body):
    return [
        json.loads(p.strip()[6:])
        for p in body.split("\n\n")
        if p.strip().startswith("data: ")
    ]


# --- Каталог сервера: каждый tr() покрыт, подстановки совпадают ---

def _calls(tree, *, attr=None):
    """(строка, шаблон, имена подстановок) у вызовов tr(...) или
    <attr>.tr(...); шаблон None — первый аргумент не литерал."""
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        if attr is None:
            hit = isinstance(f, ast.Name) and f.id == "tr"
        else:
            hit = (isinstance(f, ast.Attribute) and f.attr == "tr"
                   and isinstance(f.value, ast.Name)
                   and f.value.id == attr)
        if not hit:
            continue
        arg = node.args[0] if node.args else None
        text = arg.value if (
            isinstance(arg, ast.Constant) and isinstance(arg.value, str)
        ) else None
        out.append((node.lineno, text, {k.arg for k in node.keywords}))
    return out


def _fields(template):
    return {
        name for _, name, _, _ in string.Formatter().parse(template)
        if name is not None
    }


def _server_tree():
    return ast.parse(
        (ROOT / "gui_server.py").read_text(encoding="utf-8")
    )


def test_every_server_message_is_in_catalog():
    """Шаблон tr() без пары в _RU молча остался бы английским в
    русском режиме — и заметно это было бы только посреди потока."""
    calls = _calls(_server_tree())
    assert calls, "в gui_server нет вызовов tr()"
    for line, text, kw in calls:
        assert text is not None, f"строка {line}: шаблон не литерал"
        assert text in gui_server._RU, f"строка {line}: {text!r}"
        # Подстановки шаблона и аргументы вызова совпадают: без kw
        # translator не форматирует, и {name} ушёл бы пользователю.
        assert _fields(text) == kw, f"строка {line}: {text!r}"
    used = {text for _, text, _ in calls}
    assert set(gui_server._RU) == used, "в _RU есть неиспользуемые"


def test_catalog_values_keep_placeholders():
    for en, ru in gui_server._RU.items():
        assert ru != en, en
        assert _fields(ru) == _fields(en), en


def test_core_message_reused_from_core_catalog():
    """Строку ядра сервер берёт из каталога ядра (core.tr): шаблон
    обязан там быть, иначе русский режим получит английскую строку."""
    calls = _calls(_server_tree(), attr="core")
    assert calls
    for line, text, kw in calls:
        assert text in core.tr.catalog, f"строка {line}: {text!r}"
        assert _fields(text) == kw


# --- Откуда берётся язык запроса ---

def test_default_is_english(client):
    assert _probe(client) == _EN


@pytest.mark.parametrize("value, want", [
    ("ru", _RU), ("RU", _RU), ("ru-RU", _RU), ("en", _EN),
])
def test_x_lang_header(client, value, want):
    assert _probe(client, {"X-Lang": value}) == want


def test_lang_query_param(client):
    assert _probe(client, query="?lang=ru") == _RU
    # заголовок старше параметра
    assert _probe(client, {"X-Lang": "en"}, "?lang=ru") == _EN
    # чужой заголовок — как отсутствующий: дальше параметр
    assert _probe(client, {"X-Lang": "de"}, "?lang=ru") == _RU


@pytest.mark.parametrize("value", ["de", "<script>", "", "ru<script>"])
def test_foreign_value_falls_back_to_window_language(
    client, monkeypatch, value
):
    """Чужое значение не переводит и не ломает: язык окна, и именно
    он (--lang), а не MD_CONVERTERS_LANG."""
    assert _probe(client, {"X-Lang": value}) == _EN
    assert _probe(client, query=f"?lang={value}") == _EN
    monkeypatch.setattr(gui_server, "_default_lang", "ru")
    monkeypatch.setenv("MD_CONVERTERS_LANG", "en")
    assert _probe(client, {"X-Lang": value}) == _RU


def test_env_sets_window_language(client, monkeypatch):
    monkeypatch.setenv("MD_CONVERTERS_LANG", "ru")
    assert _probe(client) == _RU
    assert _probe(client, {"X-Lang": "en"}) == _EN


def test_flag_beats_env(client, monkeypatch):
    monkeypatch.setenv("MD_CONVERTERS_LANG", "ru")
    monkeypatch.setattr(gui_server, "_default_lang", "en")
    assert _probe(client) == _EN


def test_forbidden_answer_is_translated():
    """Middleware языка снаружи _check_origin: и 403 на языке запроса."""
    with TestClient(gui_server.app) as c:
        r = c.get("/", headers={"host": "evil.com", "X-Lang": "ru"})
        assert r.status_code == 403
        assert r.json() == {"error": "доступ запрещён"}
        r = c.get("/", headers={"host": "evil.com"})
        assert r.json() == {"error": "forbidden"}


def test_download_404_follows_lang_param(client):
    """Скачивание окно открывает в новой вкладке, без X-Lang: язык
    ответа об ошибке — из параметра lang."""
    r = client.get("/api/download?dl_id=nope&lang=ru")
    assert r.status_code == 404
    assert r.json() == {"error": "Файл не найден"}
    r = client.get("/api/download?dl_id=nope")
    assert r.json() == {"error": "File not found"}
    r = client.get("/api/download_zip?zip_id=nope&lang=ru")
    assert r.json() == {"error": "не найдено"}
    r = client.get("/api/download_zip?zip_id=nope")
    assert r.json() == {"error": "not found"}


# --- index.html: data-default-lang на корневом <html> ---

_PAGE = (
    "<!DOCTYPE html>\n"
    '<html lang="en" data-default-lang="en">\n'
    '<body><p data-default-lang="en">x</p></body></html>\n'
)


def _root_tag(text):
    return re.search(r"<html\b[^>]*>", text).group(0)


def test_index_default_lang_is_window_language(
    client, monkeypatch, tmp_path
):
    (tmp_path / "index.html").write_text(_PAGE, encoding="utf-8")
    monkeypatch.setattr(gui_server, "_STATIC", tmp_path)
    r = client.get("/")
    assert r.text == _PAGE
    monkeypatch.setattr(gui_server, "_default_lang", "ru")
    text = client.get("/").text
    assert _root_tag(text) == '<html lang="en" data-default-lang="ru">'
    # только корневой тег: прочая разметка не тронута
    assert '<p data-default-lang="en">' in text
    monkeypatch.setattr(gui_server, "_default_lang", None)
    monkeypatch.setenv("MD_CONVERTERS_LANG", "ru")
    assert 'data-default-lang="ru"' in _root_tag(client.get("/").text)


def test_index_ignores_request_values(client, monkeypatch, tmp_path):
    """Атрибут — язык окна, а не запроса; сырое значение заголовка или
    параметра в страницу не попадает."""
    (tmp_path / "index.html").write_text(_PAGE, encoding="utf-8")
    monkeypatch.setattr(gui_server, "_STATIC", tmp_path)
    for headers, query in [
        ({"X-Lang": "<script>"}, ""),
        ({}, "?lang=%3Cscript%3E"),
        ({"X-Lang": "ru"}, "?lang=ru"),
    ]:
        r = client.get("/" + query, headers=headers)
        assert r.text == _PAGE


def test_real_index_gets_window_language(client, monkeypatch):
    """Настоящая страница несёт атрибут, и сервер его подставляет."""
    assert 'data-default-lang="en"' in _root_tag(client.get("/").text)
    monkeypatch.setattr(gui_server, "_default_lang", "ru")
    assert 'data-default-lang="ru"' in _root_tag(client.get("/").text)


# --- tomd-gui --lang ---

@pytest.fixture
def fake_serve(monkeypatch):
    """main() без сети, браузера и авто-выключения.

    После main() _SERVE_MODE остаётся True: внутри теста его сбрасывает
    _after_main, после теста — monkeypatch. Иначе следующий TestClient
    открыл бы браузер и завёл таймер выключения.
    """
    runs = []

    class FakeServer:
        def __init__(self, config):
            self.should_exit = False

        def run(self):
            runs.append(md_i18n.get_lang())

    async def idle(*args):
        return None

    monkeypatch.setattr(gui_server.uvicorn, "Config", lambda *a, **k: k)
    monkeypatch.setattr(gui_server.uvicorn, "Server", FakeServer)
    monkeypatch.setattr(gui_server, "_find_free_port", lambda: 8799)
    monkeypatch.setattr(gui_server, "_open_browser_when_ready", idle)
    monkeypatch.setattr(gui_server, "_auto_shutdown_check", idle)
    monkeypatch.setattr(gui_server, "_SERVE_MODE", False)
    monkeypatch.setattr(gui_server, "_port", gui_server._port)
    monkeypatch.setattr(gui_server, "_uvicorn_server", None)
    return runs


def _after_main(monkeypatch):
    monkeypatch.setattr(gui_server, "_SERVE_MODE", False)


@pytest.mark.parametrize("argv", [["--lang", "ru"], ["--lang=ru"]])
def test_main_lang_flag(fake_serve, monkeypatch, capsys, argv):
    assert gui_server.main(argv) == 0
    _after_main(monkeypatch)
    assert gui_server._default_lang == "ru"
    assert fake_serve == ["ru"]
    out = capsys.readouterr().out
    assert "Окно MD Converter: http://127.0.0.1:8799/" in out
    with TestClient(
        gui_server.app, base_url="http://127.0.0.1:8765"
    ) as c:
        assert _probe(c) == _RU
        assert _probe(c, {"X-Lang": "en"}) == _EN


def test_main_reads_sys_argv(fake_serve, monkeypatch, capsys):
    """console_scripts вызывает main() без аргументов."""
    monkeypatch.setattr(sys, "argv", ["tomd-gui", "--lang", "ru"])
    assert gui_server.main() == 0
    _after_main(monkeypatch)
    assert gui_server._default_lang == "ru"


def test_main_without_flag(fake_serve, monkeypatch, capsys):
    assert gui_server.main([]) == 0
    _after_main(monkeypatch)
    assert "MD Converter GUI: http://127.0.0.1:8799/" in (
        capsys.readouterr().out
    )
    monkeypatch.setenv("MD_CONVERTERS_LANG", "ru")
    assert gui_server.main([]) == 0
    _after_main(monkeypatch)
    assert gui_server._default_lang is None
    assert fake_serve == ["en", "ru"]
    assert "Окно MD Converter" in capsys.readouterr().out


def test_main_flag_beats_env(fake_serve, monkeypatch, capsys):
    monkeypatch.setenv("MD_CONVERTERS_LANG", "ru")
    assert gui_server.main(["--lang=en"]) == 0
    _after_main(monkeypatch)
    assert fake_serve == ["en"]
    assert "MD Converter GUI" in capsys.readouterr().out


@pytest.mark.parametrize("argv", [
    ["--lang", "de"], ["--lang"], ["--lang="], ["--lang=<script>"],
    # Значение – строго en или ru: имя файла на месте забытого значения
    # и тег локали – ошибка, а не язык окна.
    ["--lang", "ru.pdf"], ["--lang=en-zz"],
])
def test_main_rejects_bad_lang(fake_serve, capsys, argv):
    """Неверный --lang — ошибка и код 2, без старта окна."""
    assert gui_server.main(argv) == 2
    assert capsys.readouterr().out.strip() == (
        "[error] --lang requires en or ru."
    )
    assert gui_server._SERVE_MODE is False
    assert gui_server._default_lang is None
    assert fake_serve == []


def test_main_bad_lang_message_in_env_language(
    fake_serve, monkeypatch, capsys
):
    monkeypatch.setenv("MD_CONVERTERS_LANG", "ru")
    assert gui_server.main(["--lang", "de"]) == 2
    assert capsys.readouterr().out.strip() == (
        "[ошибка] Флагу --lang нужно значение en или ru."
    )


def test_main_checks_every_lang_flag(fake_serve, capsys):
    """Действует первый флаг, но проверяется каждый, как у tomd и
    обёртки npm; ошибка — уже на языке первого."""
    assert gui_server.main(["--lang", "ru", "--lang", "de"]) == 2
    assert capsys.readouterr().out.strip() == (
        "[ошибка] Флагу --lang нужно значение en или ru."
    )
    assert gui_server._SERVE_MODE is False
    assert gui_server._default_lang is None
    assert fake_serve == []


@pytest.mark.parametrize("argv, want", [
    ([], None),
    (["--lang", "RU"], "ru"),
    (["other", "--lang=en"], "en"),
    (["--", "--lang", "ru"], None),
    (["--lang", "ru", "x.pdf", "--lang=en"], "ru"),
])
def test_lang_arg(argv, want):
    assert gui_server._lang_arg(argv) == want


# --- Язык в потоках и в подпроцессе диалога ---

@pytest.mark.parametrize("default, headers, want", [
    (None, {}, "en"),
    (None, {"X-Lang": "ru"}, "ru"),
    ("ru", {}, "ru"),
    ("ru", {"X-Lang": "en"}, "en"),
])
def test_threads_see_request_language(
    client, monkeypatch, default, headers, want
):
    """run_in_threadpool (конвертация) и asyncio.to_thread (диалог)
    получают копию контекста запроса — язык в них тот же."""
    monkeypatch.setattr(gui_server, "_default_lang", default)

    def fake_convert_url(url, opts):
        print(f"LANG={md_i18n.get_lang()}")
        return "fail"

    monkeypatch.setattr(gui_server.core, "convert_url", fake_convert_url)
    r = client.post(
        "/api/convert/url", data={"url": "https://example.com/x"},
        headers=headers,
    )
    done = [e for e in _events(r.text) if e["event"] == "done"][0]
    assert f"LANG={want}" in done["log"]

    seen = []

    def fake_pick(kind):
        seen.append(md_i18n.get_lang())
        return []

    monkeypatch.setattr(gui_server, "_has_tkinter", lambda: True)
    monkeypatch.setattr(gui_server, "_native_pick", fake_pick)
    r = client.post(
        "/api/convert/picked", data={"kind": "files"}, headers=headers,
    )
    assert "cancelled" in r.text
    assert seen == [want]


def _asgi_picked(kind, lang):
    """Сырой ASGI-запрос /api/convert/picked (spec 2.3, как uvicorn:
    поток SSE идёт в отдельной задаче StreamingResponse)."""
    body = f"kind={kind}".encode()
    scope = {
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1", "method": "POST", "scheme": "http",
        "path": "/api/convert/picked",
        "raw_path": b"/api/convert/picked", "query_string": b"",
        "root_path": "", "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8765),
        "headers": [
            (b"host", b"127.0.0.1:8765"),
            (b"content-type", b"application/x-www-form-urlencoded"),
            (b"x-lang", lang.encode()),
        ],
    }
    sent = []

    async def run():
        finished = asyncio.Event()
        state = {"sent": False}

        async def receive():
            if not state["sent"]:
                state["sent"] = True
                return {"type": "http.request", "body": body}
            await finished.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            sent.append(message)
            if message.get("type") == "http.response.body" \
                    and not message.get("more_body"):
                finished.set()

        await gui_server.app(scope, receive, send)

    return run, sent


def test_concurrent_requests_keep_their_language(monkeypatch):
    """Два запроса на разных языках одновременно в потоках — каждый
    видит свой язык (contextvars, а не общая переменная)."""
    barrier = threading.Barrier(2, timeout=10)
    seen = {}

    def fake_pick(kind):
        barrier.wait()  # оба потока здесь одновременно
        seen[kind] = md_i18n.get_lang()
        return []

    monkeypatch.setattr(gui_server, "_has_tkinter", lambda: True)
    monkeypatch.setattr(gui_server, "_native_pick", fake_pick)
    run_ru, sent_ru = _asgi_picked("files", "ru")
    run_en, sent_en = _asgi_picked("folder", "en")

    async def both():
        await asyncio.wait_for(asyncio.gather(run_ru(), run_en()), 30)

    asyncio.run(both())
    assert seen == {"files": "ru", "folder": "en"}
    for sent in (sent_ru, sent_en):
        start = next(m for m in sent if m["type"] == "http.response.start")
        assert start["status"] == 200


def test_native_pick_passes_translated_title(monkeypatch):
    """Заголовок диалога уходит в подпроцесс готовой строкой."""
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)

    monkeypatch.setattr(gui_server.subprocess, "run", fake_run)
    assert gui_server._native_pick("folder") == []
    assert gui_server._native_pick("files") == []
    with md_i18n.use_lang("ru"):
        gui_server._native_pick("folder")
        gui_server._native_pick("files")
    assert [(c[2], c[4]) for c in calls] == [
        ("folder", "Select a folder to convert to Markdown"),
        ("files", "Select files to convert to Markdown"),
        ("folder", "Папка для конвертации в Markdown"),
        ("files", "Файлы для конвертации в Markdown"),
    ]


_TK_STUB = '''\
class TclError(Exception):
    pass


class Tk:
    def withdraw(self):
        pass

    def attributes(self, *args):
        pass

    def update(self):
        pass

    def destroy(self):
        pass
'''

_FILEDIALOG_STUB = '''\
def askdirectory(title=None):
    return "dir:" + title


def askopenfilenames(title=None):
    return ("files:" + title,)
'''


@pytest.mark.parametrize("kind, want", [
    ("folder", "dir:Папка для конвертации в Markdown"),
    ("files", "files:Папка для конвертации в Markdown"),
])
def test_picker_script_takes_title_argument(tmp_path, kind, want):
    """Скрипт диалога берёт заголовок из argv (кириллица доходит).

    tkinter подменён заглушкой рядом со скриптом: настоящего окна нет.
    """
    stub = tmp_path / "tkinter"
    stub.mkdir()
    (stub / "__init__.py").write_text(_TK_STUB, encoding="utf-8")
    (stub / "filedialog.py").write_text(_FILEDIALOG_STUB, encoding="utf-8")
    script = tmp_path / "pick.py"
    script.write_text(gui_server._PICKER_CODE, encoding="utf-8")
    out = tmp_path / "out.json"
    env = dict(os.environ, PYTHONPATH=str(tmp_path))
    env.pop("PYTHONSAFEPATH", None)
    done = subprocess.run(
        [sys.executable, str(script), kind, str(out),
         "Папка для конвертации в Markdown"],
        capture_output=True, timeout=60, env=env,
    )
    assert done.returncode == 0, done.stderr.decode(errors="replace")
    assert json.loads(out.read_text(encoding="utf-8")) == [want]


# --- Строка ядра в журнале окна: один источник с ядром ---

@pytest.mark.parametrize("lang", ["en", "ru"])
def test_archive_skip_line_matches_core(client, tmp_path, capsys, lang):
    """[skip] у копии из архива — дословно строка ядра на том же
    языке: текст и перевод не расходятся."""
    src_dir = tmp_path / "core"
    src_dir.mkdir()
    src = src_dir / "one.csv"
    src.write_text("m,v\nA,1\n", encoding="utf-8")
    with md_i18n.use_lang(lang):
        # Ядро пропускает только свой .md (тот же источник в шапке):
        # первый прогон его создаёт, второй — пропускает.
        assert core.convert_file(src, gui_server._gui_opts()) == "ok"
        capsys.readouterr()
        assert core.convert_file(src, gui_server._gui_opts()) == "skip"
    core_line = capsys.readouterr().out.strip()
    assert "one.md" in core_line

    out = tmp_path / "out"
    out.mkdir()
    (out / "one.md").write_text("old", encoding="utf-8")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("one.csv", "m,v\nA,1\n")
    r = client.post(
        "/api/convert/files",
        files={"files": ("b.zip", io.BytesIO(buf.getvalue()),
                         "application/zip")},
        data={"out_dir": str(out)},
        headers={"X-Lang": lang},
    )
    done = [e for e in _events(r.text) if e["event"] == "done"][0]
    assert done["status"] == "skip"
    assert core_line in done["log"].splitlines()

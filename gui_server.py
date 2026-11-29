"""Web-GUI сервер для md-converters.

Запуск: tomd-gui или python -m gui_server
Слушает 127.0.0.1:8765 — только локально, без внешнего доступа.
"""
from __future__ import annotations

import _nostd  # noqa: F401  # ПЕРВЫМ: чинит None-потоки под pythonw
import asyncio
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import uuid
import webbrowser
import zipfile
from collections import OrderedDict
from pathlib import Path
from typing import AsyncGenerator
from urllib.parse import parse_qs, quote

import uvicorn
from fastapi import (
    FastAPI,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
)
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles

# python-multipart — зависимость экстры [gui]; модуль python_multipart
# появился в 0.0.13, нижняя граница в pyproject — 0.0.12.
try:
    from python_multipart.exceptions import FormParserError
    from python_multipart.multipart import (
        MultipartParser,
        parse_options_header,
    )
except ImportError:  # pragma: no cover — python-multipart 0.0.12
    from multipart.exceptions import FormParserError
    from multipart.multipart import MultipartParser, parse_options_header

import convert_to_md as core
import md_i18n

# Сообщения окна по-русски (md_i18n): ключ — английский текст дословно,
# значение — русский. Протокол (статусы ok/skip/fail, имена событий и
# полей SSE) не переводится; тексты ядра в log и в ошибках флагов
# переводит само ядро.
_RU = {
    "UNC paths are not allowed for the output folder":
        "UNC-пути не разрешены для папки вывода",
    "Invalid output path: {exc}": "Некорректный путь вывода: {exc}",
    "Output folder cannot be inside {forbidden}":
        "Папка вывода не может быть внутри {forbidden}",
    "No free port in {first}–{last}":
        "Нет свободного порта в диапазоне {first}–{last}",
    "File exceeds {mb} MB. Upload aborted.":
        "Файл больше {mb} МБ — загрузка прервана",
    "forbidden": "доступ запрещён",
    "File too large: {name} ({mb} MB max)":
        "Файл слишком большой: {name} (максимум {mb} МБ)",
    "<h1>gui_static/index.html not found</h1>":
        "<h1>Не найден файл gui_static/index.html</h1>",
    "uncompressed size exceeds {mb} MB":
        "архив слишком большой в распакованном виде (> {mb} МБ)",
    "uncompressed size is too large ({mb} MB)":
        "архив слишком большой в распакованном виде ({mb} МБ)",
    "unsupported archive format": "неподдерживаемый формат архива",
    "Could not extract the archive: {exc}":
        "Не удалось распаковать архив: {exc}",
    "path leads outside the output folder (junction or symlink)":
        "путь уводит за пределы папки вывода (junction или симлинк)",
    (
        "{name} already exists in the output folder and was not "
        'overwritten. Turn on "Overwrite existing" or use the download '
        "button."
    ): (
        "{name} уже есть в папке вывода — не перезаписан. Включите "
        "«Перезаписать существующие» или скачайте файл кнопкой."
    ),
    (
        "{path} was not saved to the output folder: {error}. "
        "Download it with the ⬇ button."
    ): (
        "{path} не сохранён в папку вывода: {error}. "
        "Скачайте файл кнопкой ⬇."
    ),
    (
        "Archive too large: only some files were added to the combined "
        '.zip. Download the rest one by one or fill in "Output folder".'
    ): (
        "Архив слишком большой — в общий .zip вошла только часть. "
        "Остальные файлы доступны по одному или задайте «Папку вывода»."
    ),
    "Select a folder to convert to Markdown":
        "Папка для конвертации в Markdown",
    "Select files to convert to Markdown":
        "Файлы для конвертации в Markdown",
    "Can't open the file dialog: tkinter is not available":
        "tkinter недоступен — выбор с диска невозможен",
    "No matching files found": "Подходящих файлов не найдено",
    (
        "Archives inside a folder are not extracted. Drag and drop "
        "this archive separately."
    ): (
        "архив внутри папки не разворачивается — подайте его "
        "отдельно, перетаскиванием"
    ),
    " and {n} more": " и ещё {n}",
    (
        "Folder too large: {count} file(s) did NOT fit into the .zip "
        "and cannot be downloaded. Convert them separately (drag and "
        "drop, or use tomd). Not included: {shown}"
    ): (
        "Папка слишком большая: {count} файл(ов) НЕ вошли в .zip и "
        "недоступны для скачивания — конвертируйте их отдельно "
        "(перетаскиванием или через tomd). Не вошли: {shown}"
    ),
    "not found": "не найдено",
    "File not found": "Файл не найден",
    "MD Converter GUI: http://127.0.0.1:{port}/":
        "Окно MD Converter: http://127.0.0.1:{port}/",
    "[error] --lang requires en or ru.":
        "[ошибка] Флагу --lang нужно значение en или ru.",
}
tr = md_i18n.translator(_RU)

_STATIC = Path(__file__).parent / "gui_static"
_PORT_DEFAULT = 8765
_PORT_TRIES = 5
_MAX_UPLOAD_BYTES = 100 * 1024 * 1024
_ALLOWED_HOSTS = {"127.0.0.1", "localhost", "::1"}
_PREVIEW_CHARS = 5000
# Запретные корни для out_dir (защита от записи в системные папки)
_FORBIDDEN_OUT_DIRS = {
    Path("C:\\Windows"), Path("C:\\Program Files"),
    Path("C:\\Program Files (x86)"),
    Path("C:\\ProgramData"),
    Path("C:\\Windows\\System32"),
}


def _validate_out_dir(raw: str | None) -> Path | None:
    """Валидация папки вывода: не системная, не UNC, создава­емая."""
    if not raw or not raw.strip():
        return None
    p = Path(raw.strip())
    if str(p).startswith("\\\\"):
        raise ValueError(
            tr("UNC paths are not allowed for the output folder")
        )
    try:
        resolved = p.resolve()
    except OSError as exc:
        raise ValueError(
            tr("Invalid output path: {exc}", exc=exc)
        ) from exc
    # S1: raise ДОЛЖЕН быть вне try — иначе except его же глушит и
    # запретные папки (C:\Windows и т.п.) молча проходят.
    for forbidden in _FORBIDDEN_OUT_DIRS:
        if resolved == forbidden or forbidden in resolved.parents:
            raise ValueError(tr(
                "Output folder cannot be inside {forbidden}",
                forbidden=forbidden,
            ))
    return p

_port: int = _PORT_DEFAULT
_last_heartbeat = time.time()

# LRU-хранилище для скачивания: {dl_id: (filename, content, timestamp)}
# Максимум 20 записей / 50 МБ суммарно, TTL 30 минут.
_MAX_DL_ENTRIES = 20
_MAX_DL_BYTES = 50 * 1024 * 1024
_DL_TTL = 30 * 60
_downloads: OrderedDict[
    str, tuple[str, str, float]
] = OrderedDict()


def _utf8_len(text: str) -> int:
    """Длина в байтах utf-8 — в них хранится и отдаётся markdown."""
    return len(text.encode("utf-8"))


def _add_download(dl_id: str, filename: str, content: str):
    """Добавляет результат с LRU-очисткой по счётчику и размеру."""
    _downloads[dl_id] = (filename, content, time.time())
    _downloads.move_to_end(dl_id)
    while len(_downloads) > _MAX_DL_ENTRIES:
        _downloads.popitem(last=False)
    # Размер считаем в БАЙТАХ utf-8 (в них же отдаём файл): на
    # кириллице байт вдвое больше, чем символов.
    total = sum(_utf8_len(v[1]) for v in _downloads.values())
    while total > _MAX_DL_BYTES and len(_downloads) > 1:
        # popitem отдаёт ПАРУ (ключ, значение) — распаковка в три
        # цели роняла ValueError прямо в SSE-генераторе.
        _downloads.popitem(last=False)
        total = sum(_utf8_len(v[1]) for v in _downloads.values())


def _purge_expired_downloads():
    """Удаляет записи старше _DL_TTL."""
    now = time.time()
    expired = [
        k for k, v in _downloads.items()
        if now - v[2] > _DL_TTL
    ]
    for k in expired:
        _downloads.pop(k, None)


# --- ③ ZIP-хранилище (папка из браузера → один .zip) ---
# Как и _downloads: счётчик + суммарный размер + TTL. Одного лимита
# по числу записей мало — пять больших архивов держали бы сотни МБ в
# ОЗУ до самого выключения сервера.
_MAX_ZIP_ENTRIES = 5
_MAX_ZIP_BYTES = 200 * 1024 * 1024
_ZIP_TTL = 30 * 60
_ZIP_STORE: OrderedDict[
    str, tuple[str, bytes, float]
] = OrderedDict()


def _add_zip(zip_id: str, filename: str, data: bytes):
    """Добавляет архив с LRU-очисткой по счётчику и размеру."""
    _ZIP_STORE[zip_id] = (filename, data, time.time())
    _ZIP_STORE.move_to_end(zip_id)
    while len(_ZIP_STORE) > _MAX_ZIP_ENTRIES:
        _ZIP_STORE.popitem(last=False)
    total = sum(len(v[1]) for v in _ZIP_STORE.values())
    while total > _MAX_ZIP_BYTES and len(_ZIP_STORE) > 1:
        # последний архив не вытесняем: он и есть результат запроса
        _ZIP_STORE.popitem(last=False)
        total = sum(len(v[1]) for v in _ZIP_STORE.values())


def _purge_expired_zips():
    """Удаляет архивы старше _ZIP_TTL."""
    now = time.time()
    expired = [
        k for k, v in _ZIP_STORE.items()
        if now - v[2] > _ZIP_TTL
    ]
    for k in expired:
        _ZIP_STORE.pop(k, None)


def _unique_path(path: Path, used: set[Path]) -> Path:
    """Разводит СОВПАВШИЕ пути суффиксом ' (2)', ' (3)'...

    В ③ структура папок — сам результат (имена записей .zip), поэтому
    безусловный префикс индексом её сломал бы; трогаем только реальные
    коллизии. Они возникают, когда webkitRelativePath не приехал и все
    файлы падают в fallback-basename: без развода одноимённые затирали
    бы друг друга ещё до конвертации.
    """
    if path not in used:
        return path
    n = 2
    while True:
        cand = path.with_name(f"{path.stem} ({n}){path.suffix}")
        if cand not in used:
            return cand
        n += 1


def _safe_rel(rel_path: str, fallback: str) -> Path:
    """Безопасный ОТНОСИТЕЛЬНЫЙ путь из webkitRelativePath.

    Подпапки сохраняем, '..'/абсолютное/диск-части выкидываем —
    защита от выхода за tmpdir и от zip-slip (имя записи берём
    из md_path.relative_to(tmpdir)).
    """
    parts = []
    for raw in rel_path.replace("\\", "/").split("/"):
        # L-1: вырезаем NUL — на Linux C-рантайм может усечь путь
        raw = raw.replace("\x00", "").strip()
        if raw in ("", ".", "..") or ":" in raw:
            continue
        parts.append(raw)
    if not parts:
        parts = [fallback]
    return Path(*parts)


def _resolves_inside(path: Path, root: Path) -> bool:
    """Реальный путь (junction и симлинки раскрыты) не выходит за root.

    resolve() раскрывает существующую часть пути по файловой системе,
    несуществующий хвост дописывает как есть; сам конечный файл, если
    он симлинк, тоже раскрывается.
    """
    try:
        return path.resolve().is_relative_to(root.resolve())
    except OSError:
        return False


# --- Port finding (BLK-3) ---

def _find_free_port() -> int:
    """Перебор портов 8765, 8766, ... до свободного."""
    for offset in range(_PORT_TRIES):
        port = _PORT_DEFAULT + offset
        with socket.socket(
            socket.AF_INET, socket.SOCK_STREAM
        ) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    msg = tr(
        "No free port in {first}–{last}",
        first=_PORT_DEFAULT, last=_PORT_DEFAULT + _PORT_TRIES - 1,
    )
    raise RuntimeError(msg)


# --- Lifespan ---

# Глобальная ссылка на uvicorn-сервер для graceful shutdown
_uvicorn_server: uvicorn.Server | None = None
# Открывать браузер и авто-выключаться — ТОЛЬКО при реальном запуске
# (main()). Под TestClient/в тестах эти задачи не нужны: иначе каждый
# тест открывал бы вкладку браузера (если порт 8765 кем-то занят) и
# мог бы сам себя выключить.
_SERVE_MODE = False


# Ссылки на фоновые задачи держим сами: event loop хранит на них
# только слабую ссылку, и без этого сборщик мусора вправе убить
# задачу на середине — авто-выключение просто перестало бы работать.
_background_tasks: set[asyncio.Task] = set()


def _spawn_background(coro) -> asyncio.Task:
    task = asyncio.create_task(coro)
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task


@contextlib.asynccontextmanager
async def _lifespan(app: FastAPI):
    if _SERVE_MODE:
        _spawn_background(_open_browser_when_ready(_port))
        _spawn_background(_auto_shutdown_check())
    yield


app = FastAPI(lifespan=_lifespan)
app.mount(
    "/static", StaticFiles(directory=_STATIC), name="static"
)


# --- Browser open after port ready (BLK-2) ---

async def _open_browser_when_ready(port: int) -> None:
    """Ждём пока uvicorn начнёт слушать, потом открываем браузер."""
    for _ in range(20):
        try:
            reader, writer = await asyncio.open_connection(
                "127.0.0.1", port
            )
            writer.close()
            await writer.wait_closed()
            webbrowser.open(f"http://127.0.0.1:{port}/")
            return
        except (ConnectionError, OSError):
            await asyncio.sleep(0.5)


# --- Лимит загрузки ДО приёма тела (c3) ---

class _UploadTooLarge(HTTPException):
    """Часть multipart больше _MAX_UPLOAD_BYTES. HTTPException — чтобы
    FastAPI не подменил причину общим 400 «error parsing the body»."""


@app.exception_handler(_UploadTooLarge)
async def _upload_too_large(request: Request, exc: _UploadTooLarge):
    # фронтенд читает поле error (как у _bad_request), не detail
    return JSONResponse({"error": exc.detail}, status_code=413)


class _UploadLimit:
    """Обрывает приём, как только одна часть multipart больше лимита.

    Starlette пишет файловую часть во временный файл целиком (его
    max_part_size на файлы не действует), а проверка размера в
    _save_upload_streaming шла уже после — 101 МиБ ложились на диск до
    отказа. Здесь каждый кусок тела сначала проходит через свой
    разборщик-счётчик и, если часть перевалила лимит, отвергается ДО
    того, как его получит Starlette. Лимит — на часть, не на запрос:
    несколько файлов по 100 МБ в одной загрузке допустимы, как раньше.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        # ПЕРВЫЙ Content-Type, как берёт Starlette: с dict() побеждал бы
        # последний, и второй заголовок text/plain выключал бы счётчик.
        ctype = next(
            (v for k, v in scope["headers"] if k == b"content-type"), b""
        )
        kind, params = parse_options_header(ctype)
        boundary = params.get(b"boundary")
        if kind != b"multipart/form-data" or not boundary:
            return await self.app(scope, receive, send)
        size = 0

        def on_part_begin():
            nonlocal size
            size = 0

        def on_part_data(data, start, end):
            nonlocal size
            size += end - start
            if size > _MAX_UPLOAD_BYTES:
                raise _UploadTooLarge(413, tr(
                    "File exceeds {mb} MB. Upload aborted.",
                    mb=_MAX_UPLOAD_BYTES // 1048576,
                ))

        try:
            parser = MultipartParser(boundary, {
                "on_part_begin": on_part_begin,
                "on_part_data": on_part_data,
            })
        except FormParserError:
            # boundary длиннее предела: такое тело отвергнет сам
            # Starlette (400), а исключение отсюда стало бы 500
            return await self.app(scope, receive, send)

        async def limited_receive():
            message = await receive()
            if message["type"] == "http.request":
                parser.write(message.get("body", b""))
            return message

        await self.app(scope, limited_receive, send)


# Регистрируем ДО _check_origin — ограничитель окажется ВНУТРИ него.
# Снаружи исключение из receive проходило бы через task group
# BaseHTTPMiddleware, доходило до FastAPI завёрнутым в ExceptionGroup,
# и тот отвечал общим 400 вместо 413 с причиной.
app.add_middleware(_UploadLimit)


# --- DNS rebinding / CSRF protection (BLK-6, S1) ---

def _host_label(value: str) -> str:
    """Имя хоста из Host/Origin: без порта, lower-case, без скобок
    IPv6 ([::1]:8765 → ::1). Раньше split(':')[0] ломался на IPv6 и
    был регистрозависимым (Localhost → 403)."""
    v = value.strip().lower()
    if v.startswith("["):
        return v[1:].split("]")[0]
    return v.split(":")[0]


@app.middleware("http")
async def _check_origin(request: Request, call_next):
    """BLK-6+S1: отвергаем запросы не с localhost.

    Проверяем И Host, И Origin — браузер ставит Host
    автоматически, но Origin защищает от CSRF с
    соседнего сайта.
    """
    host = _host_label(request.headers.get("host", ""))
    if host not in _ALLOWED_HOSTS:
        return JSONResponse(
            {"error": tr("forbidden")}, status_code=403
        )
    origin = request.headers.get("origin", "")
    if origin:
        origin_host = _host_label(
            origin.split("//")[-1].split("/")[0]
        )
        if origin_host not in _ALLOWED_HOSTS:
            return JSONResponse(
                {"error": tr("forbidden")}, status_code=403
            )
    return await call_next(request)


# --- Язык запроса: X-Lang, затем ?lang=, затем язык окна ---

# Язык окна по умолчанию: флаг --lang у tomd-gui (ставит main()), без
# него — MD_CONVERTERS_LANG, иначе английский.
_default_lang: str | None = None


def _server_lang() -> str:
    return _default_lang or md_i18n.env_lang()


def _request_lang(scope) -> str:
    """Язык запроса: заголовок X-Lang (его шлёт каждый fetch страницы),
    затем параметр lang (ссылки, открытые без fetch), затем язык окна.

    Чужое значение («de», «<script>») — как отсутствующее: дальше идут
    только en и ru. Язык окна подставляем сами: set_lang заменил бы
    чужое значение на MD_CONVERTERS_LANG мимо флага --lang.
    """
    header = next(
        (v for k, v in scope["headers"] if k == b"x-lang"), b""
    )
    query = parse_qs(scope.get("query_string", b"").decode("latin-1"))
    return (
        md_i18n.normalize(header.decode("latin-1"))
        or md_i18n.normalize((query.get("lang") or [None])[0])
        or _server_lang()
    )


class _LangMiddleware:
    """Весь запрос — на его языке, включая потоковый ответ SSE.

    Язык живёт в contextvars (md_i18n): задачи и потоки, которые
    порождает запрос (call_next в BaseHTTPMiddleware, StreamingResponse,
    run_in_threadpool, asyncio.to_thread), получают копию контекста.
    Чистый ASGI, без BaseHTTPMiddleware: тот выносит обработку в
    отдельную задачу и заворачивает исключения в ExceptionGroup.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        with md_i18n.use_lang(_request_lang(scope)):
            await self.app(scope, receive, send)


# ПОСЛЕДНИМ — значит, снаружи всех: и 403 из _check_origin, и 413 из
# _UploadLimit уже на языке запроса.
app.add_middleware(_LangMiddleware)


# --- SSE helper ---

def _sse(event: str, data: dict) -> str:
    payload = json.dumps(
        {"event": event, **data}, ensure_ascii=False
    )
    return f"data: {payload}\n\n"


# --- Safe filename (H1) ---

def _safe_filename(name: str) -> str:
    """H1: только basename — защита от traversal. И / и \\ как
    разделители: загрузка может прийти с Windows-клиента на
    Linux-сервер, где Path(...).name не срежет обратные слэши."""
    base = Path(name.replace("\\", "/").split("/")[-1]).name
    # S6: '.'/'..' как имя указывают на каталог/выше — отбрасываем
    if base in ("", ".", ".."):
        return "unknown"
    return base


# --- Streaming upload (BLK-5) ---

async def _save_upload_streaming(
    upload: UploadFile, dest: Path
) -> int:
    """BLK-5: чанки по 1 МБ, без загрузки в RAM."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    total = 0
    with dest.open("wb") as f:
        while True:
            chunk = await upload.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > _MAX_UPLOAD_BYTES:
                f.close()
                dest.unlink(missing_ok=True)
                msg = tr(
                    "File too large: {name} ({mb} MB max)",
                    name=upload.filename,
                    mb=_MAX_UPLOAD_BYTES // 1048576,
                )
                raise ValueError(msg)
            f.write(chunk)
    return total


# --- stdout/stderr capture ---

def _convert_with_capture(
    path: Path, opts: dict
) -> dict:
    """Конвертация с перехватом stdout/stderr."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), \
         contextlib.redirect_stderr(err):
        status = core.convert_file(path, opts)
    return {
        "status": status,
        "log": out.getvalue(),
        "warnings": err.getvalue(),
    }


def _convert_url_with_capture(
    url: str, opts: dict
) -> dict:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), \
         contextlib.redirect_stderr(err):
        status = core.convert_url(url, opts)
    return {
        "status": status,
        "log": out.getvalue(),
        "warnings": err.getvalue(),
    }


# --- Opts adapter (BLK-4: per-request) ---

def _gui_opts(
    force: bool = False,
    frontmatter: bool = True,
    keep_images: bool = False,
    pdf_tables: str = "auto",
    only_spec: str | None = None,
    out_dir: str | None = None,
    verify_ssl: bool = True,
) -> dict:
    """BLK-4: новый opts на каждый запрос."""
    only = None
    if only_spec:
        only = core._suffix_set(only_spec)
    parsed = {
        "force": force,
        "frontmatter": frontmatter,
        "keep_images": keep_images,
        "unsafe_raw_markdown": False,
        "allow_private_url": False,
        "verify_ssl": verify_ssl,
        "url_timeout": core._DEFAULT_URL_TIMEOUT,
        "max_url_mb": core._DEFAULT_MAX_URL_MB,
        "max_input_mb": core._DEFAULT_MAX_INPUT_MB,
        "conversion_timeout": (
            core._DEFAULT_CONVERSION_TIMEOUT
        ),
        "sandbox": True,
        "out_dir": _validate_out_dir(out_dir),
        "mirror": False,
        "only": only,
        "pdf_tables": pdf_tables,
        "errors": [],
    }
    return core._build_opts(parsed, default_only=None)


def _bad_request(exc: Exception) -> JSONResponse:
    """Валидация флагов (out_dir/only) не прошла → 400 с текстом.

    Голый ValueError из _gui_opts вылетал бы вне SSE-генератора и
    долетал до ServerErrorMiddleware — фронтенд получал бы
    непонятный 500 вместо причины.
    """
    return JSONResponse({"error": str(exc)}, status_code=400)


# --- Routes ---

_HTML_TAG = re.compile(r"<html\b[^>]*>", re.IGNORECASE)


def _with_default_lang(page: str) -> str:
    """data-default-lang="en" на корневом <html> → язык окна.

    По нему страница выбирает язык, пока пользователь не выбрал свой.
    Значение — только en или ru из _server_lang(), не из запроса.
    Атрибута нет — страница уходит как есть.
    """
    m = _HTML_TAG.search(page)
    if m is None:
        return page
    tag = m.group(0).replace(
        'data-default-lang="en"',
        f'data-default-lang="{_server_lang()}"', 1,
    )
    return page[:m.start()] + tag + page[m.end():]


@app.get("/", response_class=HTMLResponse)
async def index():
    """Главная страница."""
    index_path = _STATIC / "index.html"
    if not index_path.exists():
        return HTMLResponse(
            tr("<h1>gui_static/index.html not found</h1>"), 500
        )
    return HTMLResponse(
        _with_default_lang(index_path.read_text(encoding="utf-8")),
        headers={
            "Cache-Control": (
                "no-cache, no-store, must-revalidate"
            ),
        },
    )


@app.get("/api/flags")
async def get_flags():
    """Значения флагов по умолчанию."""
    return {
        "force": False,
        "frontmatter": True,
        "keep_images": False,
        "pdf_tables": "auto",
        "only": None,
        "version": core.__version__,
        "supported_formats": sorted(
            core.SUPPORTED_SUFFIXES
        ),
        "max_upload_mb": _MAX_UPLOAD_BYTES // (1024 * 1024),
    }


# Конвертации сериализуем процесс-широко: core печатает через
# print(), а _convert_*_with_capture перенаправляет ГЛОБАЛЬНЫЙ
# sys.stdout — два параллельных перехвата затирают друг друга и
# ломают вывод. Плюс общий opts["planned"]/last_target нельзя
# трогать из двух потоков. Один файл за раз — для локального
# однопользовательского GUI этого достаточно.
_CONVERT_LOCK = asyncio.Lock()


async def _run_conversion(fn, arg, opts: dict) -> dict | None:
    """Сериализованная конвертация + точный target от ядра.

    Возвращает dict результата (status/log/warnings/md_path) или
    None, если to_thread бросил исключение наружу.
    """
    async with _CONVERT_LOCK:
        # Поток не прервать: разрыв SSE отменял только ожидание, лок
        # освобождался, а поток A ещё писал в перехваченный stdout —
        # запрос B запускал второй перехват параллельно (вывод A в логе
        # B, sys.stdout не восстановлен). run_in_threadpool откладывает
        # отмену до конца потока (anyio, abandon_on_cancel=False), так
        # что и временные файлы генераторы удаляют уже после работника.
        result = await run_in_threadpool(fn, arg, opts)
        # last_target ставит ядро (convert_file/convert_url) —
        # точная цель записи, без угадывания по stem.
        result["md_path"] = opts.get("last_target")
    return result


def _read_output(md_path: Path | None) -> tuple[str, str]:
    """Читает .md (полностью + превью). Пусто, если файла нет."""
    if md_path and md_path.exists():
        full = md_path.read_text(encoding="utf-8")
        return full, full[:_PREVIEW_CHARS]
    return "", ""


# --- Архивы: распаковать и конвертировать каждый файл → .zip с .md ---
# Поддержка: .zip, .7z, .tar(.gz/.bz2/.xz). RAR не поддерживаем —
# нужен внешний проприетарный бинарник unrar.
_TAR_SUFFIXES = (
    ".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2",
    ".tar.xz", ".txz",
)
# M-1: потолок суммарного РАСПАКОВАННОГО размера 7z (защита от OOM:
# маленький .7z может развернуться в гигабайты).
_MAX_UNCOMPRESSED = 500 * 1024 * 1024


def _archive_kind(path: Path) -> str | None:
    name = path.name.lower()
    if name.endswith(".zip"):
        return "zip"
    if name.endswith(".7z"):
        return "7z"
    if any(name.endswith(s) for s in _TAR_SUFFIXES):
        return "tar"
    return None


def _is_archive(path: Path) -> bool:
    return _archive_kind(path) is not None


def _extract_archive(src: Path, inner: Path) -> None:
    """Распаковывает архив в inner. zip-slip-safe (_safe_rel): имя
    каждого файла санитизируется, запись только внутрь inner. Бросает
    исключение на битом/неподдерживаемом архиве."""
    kind = _archive_kind(src)
    # M-1: суммарный РАСПАКОВАННЫЙ размер ограничиваем потоково, прямо
    # при записи. Для zip/tar это и есть распаковка, поэтому бомба
    # обрывается на лету; для 7z так же ограничивается перекладка из
    # temp. Это единственный надёжный предел: заголовок архива можно
    # подделать (uncompressed=0), а здесь считаются фактические байты.
    written = 0
    used: set[str] = set()

    def _write(name: str, reader) -> None:
        nonlocal written
        # Windows не различает регистр: Report.csv и report.csv — один
        # файл, второй молча затирал первый ещё до конвертации. Разводим
        # суффиксом, как _unique_path, но без учёта регистра на любой ОС
        # (общий .zip с .md тоже распакуют на Windows) — заодно и точные
        # дубликаты имён, которые zip допускает.
        rel = base = _safe_rel(name, "file")
        n = 2
        while rel.as_posix().lower() in used:
            rel = base.with_name(f"{base.stem} ({n}){base.suffix}")
            n += 1
        used.add(rel.as_posix().lower())
        dest = inner / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("wb") as df:
            while True:
                chunk = reader.read(1024 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > _MAX_UNCOMPRESSED:
                    raise ValueError(tr(
                        "uncompressed size exceeds {mb} MB",
                        mb=_MAX_UNCOMPRESSED // 1048576,
                    ))
                df.write(chunk)

    if kind == "zip":
        with zipfile.ZipFile(src) as zf:
            # По ZipInfo, не по имени: open(имя) у точных дубликатов
            # отдаёт последнюю запись дважды.
            for info in zf.infolist():
                if info.is_dir():
                    continue
                with zf.open(info) as sf:
                    _write(info.filename, sf)
    elif kind == "tar":
        with tarfile.open(src) as tf:
            for m in tf.getmembers():
                if not m.isfile():
                    continue
                sf = tf.extractfile(m)
                if sf is None:
                    continue
                with sf:
                    _write(m.name, sf)
    elif kind == "7z":
        import py7zr
        # Быстрый отказ на честных больших .7z по заголовку (до записи
        # на диск). Подделанный заголовок (uncompressed=0) этот слой
        # обходит — окончательный предел даёт потоковый счётчик в _write
        # при перекладке из temp. py7zr 1.x убрал readall(): extractall
        # на диск (без RAM-словаря) в отдельный temp, затем перекладка в
        # inner через _safe_rel (zip-slip-защита поверх защиты py7zr).
        with py7zr.SevenZipFile(src, "r") as zf:
            total = getattr(zf.archiveinfo(), "uncompressed", 0)
            names = list(dict.fromkeys(
                f.filename for f in zf.list() if not f.is_directory
            ))
        if total and total > _MAX_UNCOMPRESSED:
            raise ValueError(tr(
                "uncompressed size is too large ({mb} MB)",
                mb=total // (1024 * 1024),
            ))
        # Здесь регистр губит файл ещё в extractall: Report.csv и
        # report.csv ложатся в temp одним файлом. Раскладываем имена по
        # «слоям» (в слое они различны и без учёта регистра), каждый
        # слой — в свою папку; одноимённые затем разводит _write. Без
        # коллизий слой один — как прежний extractall.
        layers: list[list[str]] = []
        seen: dict[str, int] = {}
        for name in names:
            k = seen.get(name.lower(), 0)
            seen[name.lower()] = k + 1
            if k == len(layers):
                layers.append([])
            layers[k].append(name)
        raw = Path(tempfile.mkdtemp(prefix="md_7z_"))
        try:
            for i, layer in enumerate(layers):
                part = raw / str(i)
                with py7zr.SevenZipFile(src, "r") as zf:
                    zf.extract(path=part, targets=layer)
                for f in sorted(part.rglob("*")):
                    if f.is_file():
                        with f.open("rb") as sf:
                            _write(f.relative_to(part).as_posix(), sf)
        finally:
            shutil.rmtree(raw, ignore_errors=True)
    else:
        raise ValueError(tr("unsupported archive format"))


# A-6.3: общий .zip собирается в ОЗУ — ограничиваем, чтобы гигантский
# архив не вызвал OOM. Сверх лимита файлы всё равно конвертируются и
# качаются по одному, но в общий .zip не попадают (с предупреждением).
_MAX_ARCHIVE_FILES = 2000
_MAX_ARCHIVE_BYTES = 300 * 1024 * 1024


async def _convert_archive(src: Path, opts: dict, label: str):
    """Распаковывает архив (.zip/.7z/.tar*), конвертирует каждый файл
    внутри в .md.

    Async-gen: per-member SSE (статус + превью + скачивание по одному),
    затем финальный 'zip'. Если задана out_dir — .md копируются туда;
    иначе собирается ОДИН .zip ТОЛЬКО с .md (без исходников).
    zip-slip-safe (_safe_rel). Вложенные архивы не разворачиваем."""
    inner = Path(tempfile.mkdtemp(prefix="md_unzip_"))
    # Конвертируем ВНУТРИ inner (out_dir=None), копию в out_dir — сами.
    member_opts = dict(opts)
    member_opts["out_dir"] = None
    member_opts["planned"] = set()
    out_dir = opts.get("out_dir")
    collected: list[tuple[str, str]] = []
    total_bytes = 0
    truncated = False
    try:
        try:
            await asyncio.to_thread(_extract_archive, src, inner)
        except Exception as exc:
            yield _sse("error", {
                "file": label,
                "error": tr(
                    "Could not extract the archive: {exc}", exc=exc
                ),
            })
            yield _sse("zip", {"zip_id": "", "count": 0})
            return
        scan = opts.get("scan") or core.SUPPORTED_SUFFIXES
        # quiet: поиск идёт вне _CONVERT_LOCK, и печать ядра «не
        # найдено» уходила в перехваченный stdout ЧУЖОЙ конвертации –
        # в её журнал. Сообщаем сами, событием этого запроса.
        files = await asyncio.to_thread(
            core.collect, str(inner), True, scan, quiet=True,
        )
        files = [f for f in files if not _is_archive(f)]
        if not files:
            yield _sse("error", {
                "file": label,
                "error": tr("No matching files found"),
            })
        for member in files:
            yield _sse("start", {"file": member.name})
            try:
                res = await _run_conversion(
                    _convert_with_capture, member, member_opts
                )
            except Exception as exc:
                yield _sse("error", {
                    "file": member.name,
                    "error": f"{type(exc).__name__}: {exc}",
                })
                continue
            md_path = res["md_path"]
            full, preview = _read_output(md_path)
            dl_id = ""
            out_path = None
            status = res["status"]
            log = res["log"]
            note = ""
            error = ""
            if full and md_path:
                rel = md_path.relative_to(inner)
                dl_id = uuid.uuid4().hex[:12]
                _add_download(dl_id, md_path.name, full)
                if out_dir is not None:
                    dest = out_dir / rel
                    if not _resolves_inside(dest, out_dir):
                        # Лексически rel внутри (_safe_rel), но подпапка
                        # папки вывода может быть junction/симлинком
                        # наружу — запись ушла бы по нему. Проверка ДО
                        # mkdir: иначе снаружи появилась бы новая папка.
                        error = tr(
                            "path leads outside the output folder "
                            "(junction or symlink)"
                        )
                    else:
                        try:
                            # mkdir — ОТДЕЛЬНО от записи: если компонент
                            # пути занят файлом, он тоже кидает
                            # FileExistsError, и в общем try это
                            # выдавалось бы за «.md уже есть» (даже при
                            # force).
                            dest.parent.mkdir(parents=True, exist_ok=True)
                        except OSError as exc:
                            error = str(exc)
                    if not error:
                        try:
                            # Ядро без --force существующий .md не
                            # трогает; копия из архива затирала его
                            # молча. Режим "x" (эксклюзивное создание)
                            # вместо проверки exists(): она и запись —
                            # разные шаги, между ними два запроса
                            # успевали затереть чужой результат
                            # (конвертацию сериализует _CONVERT_LOCK,
                            # а копирование — уже нет).
                            mode = "w" if opts.get("force") else "x"
                            with dest.open(
                                mode, encoding="utf-8"
                            ) as fh:
                                fh.write(full)
                            out_path = str(dest)
                        except FileExistsError:
                            # Сам файл остаётся доступен кнопкой
                            # скачивания
                            status = "skip"
                            note = tr(
                                "{name} already exists in the output "
                                "folder and was not overwritten. Turn "
                                'on "Overwrite existing" or use the '
                                "download button.",
                                name=dest.name,
                            )
                            # Строка ядра (convert_file) из его каталога:
                            # текст и перевод живут в одном месте.
                            log += core.tr(
                                "[skip] {name} already exists "
                                "(use -f / --force to overwrite)",
                                name=dest.name,
                            ) + "\n"
                        except OSError as exc:
                            error = str(exc)
                    if error:
                        # Сохранение не удалось — это ошибка, а не «ok»
                        # с пустым output: иначе файл выглядел бы
                        # сохранённым. Скачать его по-прежнему можно.
                        status = "fail"
                        error = tr(
                            "{path} was not saved to the output "
                            "folder: {error}. Download it with the ⬇ "
                            "button.",
                            path=rel.as_posix(), error=error,
                        )
                elif (len(collected) < _MAX_ARCHIVE_FILES
                      and total_bytes + _utf8_len(full)
                      <= _MAX_ARCHIVE_BYTES):
                    collected.append((rel.as_posix(), full))
                    total_bytes += _utf8_len(full)
                else:
                    truncated = True
            yield _sse("done", {
                "file": member.name,
                "status": status,
                "log": log,
                "note": note,
                "error": error,
                "warnings": res["warnings"],
                "preview": preview,
                "download_id": dl_id,
                "output": out_path,
            })
        # Общий .zip только с .md — если выходная папка НЕ задана
        zip_id = ""
        if collected and out_dir is None:
            buf = io.BytesIO()
            with zipfile.ZipFile(
                buf, "w", zipfile.ZIP_DEFLATED
            ) as zf:
                for entry, content in collected:
                    zf.writestr(entry, content)
            zip_id = uuid.uuid4().hex[:12]
            _add_zip(zip_id, src.stem + "_md.zip", buf.getvalue())
        if truncated:
            yield _sse("error", {
                "file": label,
                "error": tr(
                    "Archive too large: only some files were added to "
                    "the combined .zip. Download the rest one by one or "
                    'fill in "Output folder".'
                ),
            })
        yield _sse("zip", {
            "zip_id": zip_id, "count": len(collected),
            "truncated": truncated,
        })
    finally:
        shutil.rmtree(inner, ignore_errors=True)


# --- ② Нативный выбор файла/папки с диска (конвертация на месте) ---

# Запускается отдельным процессом: tkinter + uvicorn в одном loop
# конфликтуют, а подпроцесс изолирует диалог. Путь возвращается
# через файл в UTF-8 (среда кириллическая — не через stdout).
# Заголовок диалога приходит третьим аргументом уже переведённым:
# язык знает запрос, а не подпроцесс.
_PICKER_CODE = '''\
import sys, json
import tkinter as tk
from tkinter import filedialog
kind, outfile, title = sys.argv[1], sys.argv[2], sys.argv[3]
root = tk.Tk()
root.withdraw()
try:
    root.attributes("-topmost", True)
except tk.TclError:
    pass
root.update()
if kind == "folder":
    p = filedialog.askdirectory(title=title)
    res = [p] if p else []
else:
    res = list(filedialog.askopenfilenames(title=title))
root.destroy()
with open(outfile, "w", encoding="utf-8") as f:
    json.dump(res, f)
'''


def _has_tkinter() -> bool:
    """tkinter доступен? (на голом Linux-CI его может не быть)."""
    return importlib.util.find_spec("tkinter") is not None


def _native_pick(kind: str) -> list[str]:
    """Открывает родной диалог ОС и возвращает выбранные пути.

    Путь приходит ТОЛЬКО из диалога, никогда из HTTP-запроса —
    поэтому endpoint не даёт сторонней странице подсунуть путь
    (важно вместе с S1/CSRF). Пусто = отмена/ошибка.
    """
    # Вызов идёт через asyncio.to_thread: поток получил копию контекста
    # запроса, так что tr() здесь — на языке запроса.
    if kind == "folder":
        title = tr("Select a folder to convert to Markdown")
    else:
        title = tr("Select files to convert to Markdown")
    fd, outfile = tempfile.mkstemp(suffix=".json", prefix="md_pick_")
    os.close(fd)
    sd, script = tempfile.mkstemp(suffix=".py", prefix="md_pick_")
    os.close(sd)
    try:
        Path(script).write_text(_PICKER_CODE, encoding="utf-8")
        subprocess.run(
            [sys.executable, script, kind, outfile, title],
            timeout=300, capture_output=True,
        )
        data = Path(outfile).read_text(encoding="utf-8")
        return json.loads(data) if data.strip() else []
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    finally:
        for p in (outfile, script):
            with contextlib.suppress(OSError):
                os.unlink(p)


# B1: Form(...) — параметры читаются из multipart body
@app.post("/api/convert/files")
async def convert_files(
    files: list[UploadFile],
    force: bool = Form(False),
    frontmatter: bool = Form(True),
    keep_images: bool = Form(False),
    pdf_tables: str = Form("auto"),
    only: str | None = Form(None),
    out_dir: str | None = Form(None),
) -> Response:
    """Конвертация файлов с SSE-прогрессом (последовательно)."""
    try:
        opts = _gui_opts(
            force, frontmatter, keep_images,
            pdf_tables, only, out_dir,
        )
    except ValueError as exc:
        return _bad_request(exc)
    has_out_dir = opts.get("out_dir") is not None

    async def generate() -> AsyncGenerator[str, None]:
        tmpdir = Path(tempfile.mkdtemp(prefix="md_gui_"))
        try:
            # 1. Загрузка (последовательно — это поток upload)
            jobs = []
            for idx, upload in enumerate(files):
                name = _safe_filename(
                    upload.filename or "unknown"
                )
                # Своя подпапка на каждую загрузку: одноимённые
                # файлы (drag&drop из разных папок) иначе затирали
                # бы друг друга ещё ДО конвертации — в выдачу
                # уходил контент последнего, дважды.
                src = tmpdir / str(idx) / name
                try:
                    await _save_upload_streaming(upload, src)
                except (ValueError, OSError) as exc:
                    yield _sse("error", {
                        "file": name, "error": str(exc),
                    })
                    continue
                yield _sse("start", {"file": name})
                jobs.append((src, name))

            # 2. Конвертация по одному файлу за раз
            for src, name in jobs:
                # архив (.zip/.7z/.tar*) → распаковать и конвертировать
                if _is_archive(src):
                    async for ev in _convert_archive(
                        src, opts, name
                    ):
                        yield ev
                    continue
                try:
                    res = await _run_conversion(
                        _convert_with_capture, src, opts
                    )
                except Exception as exc:
                    yield _sse("error", {
                        "file": name,
                        "error": f"{type(exc).__name__}: {exc}",
                    })
                    continue
                md_path = res["md_path"]
                full_content, preview = _read_output(md_path)
                dl_id = ""
                if full_content:
                    dl_id = uuid.uuid4().hex[:12]
                    _add_download(
                        dl_id, md_path.name, full_content
                    )
                yield _sse("done", {
                    "file": name,
                    "status": res["status"],
                    "log": res["log"],
                    "warnings": res["warnings"],
                    "preview": preview,
                    "download_id": dl_id,
                    # Реальный путь показываем, только если он
                    # стабилен (out_dir задан); иначе tmp удалится.
                    "output": (
                        str(md_path)
                        if has_out_dir and md_path else None
                    ),
                })
            yield _sse("complete", {})
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    return StreamingResponse(
        generate(), media_type="text/event-stream",
    )


@app.post("/api/convert/url")
async def convert_url_endpoint(
    url: str = Form(...),
    force: bool = Form(False),
    frontmatter: bool = Form(True),
    keep_images: bool = Form(False),
    pdf_tables: str = Form("auto"),
    only: str | None = Form(None),
    out_dir: str | None = Form(None),
    insecure_ssl: bool = Form(False),
) -> Response:
    """Конвертация URL с SSE-прогрессом."""
    try:
        opts = _gui_opts(
            force, frontmatter, keep_images,
            pdf_tables, only, out_dir,
            verify_ssl=not insecure_ssl,
        )
    except ValueError as exc:
        return _bad_request(exc)

    has_out_dir = opts.get("out_dir") is not None

    async def generate() -> AsyncGenerator[str, None]:
        yield _sse("start", {"file": url})
        # Без «Папки вывода» результат только скачивается: ядро без
        # out_dir пишет в Path.cwd() — рабочую папку СЕРВЕРА, где .md
        # оставался мусором. Пишем во временную и удаляем её сами.
        tmpdir = None
        if not has_out_dir:
            tmpdir = Path(tempfile.mkdtemp(prefix="md_url_"))
            opts["out_dir"] = tmpdir
        try:
            try:
                res = await _run_conversion(
                    _convert_url_with_capture, url, opts
                )
            except Exception as exc:
                yield _sse("error", {
                    "file": url,
                    "error": f"{type(exc).__name__}: {exc}",
                })
                yield _sse("complete", {})
                return

            md_path = res["md_path"]
            full_content, preview = _read_output(md_path)
            dl_id = ""
            if full_content:
                dl_id = uuid.uuid4().hex[:12]
                _add_download(dl_id, md_path.name, full_content)

            yield _sse("done", {
                "file": url,
                "status": res["status"],
                "log": res["log"],
                "warnings": res["warnings"],
                "preview": preview,
                "download_id": dl_id,
                "output": (
                    str(md_path)
                    if has_out_dir and md_path else None
                ),
            })
            yield _sse("complete", {})
        finally:
            if tmpdir is not None:
                shutil.rmtree(tmpdir, ignore_errors=True)

    return StreamingResponse(
        generate(), media_type="text/event-stream",
    )


@app.post("/api/convert/picked")
async def convert_picked(
    kind: str = Form("files"),
    force: bool = Form(False),
    frontmatter: bool = Form(True),
    keep_images: bool = Form(False),
    pdf_tables: str = Form("auto"),
    only: str | None = Form(None),
) -> Response:
    """② Выбор файла/папки родным диалогом → конвертация НА МЕСТЕ.

    .md пишется рядом с исходником (out_dir не задаётся). Путь
    берётся только из диалога ОС, не из HTTP-запроса.
    """
    want = "folder" if kind == "folder" else "files"
    try:
        opts = _gui_opts(
            force, frontmatter, keep_images, pdf_tables, only,
            None,
        )
    except ValueError as exc:
        return _bad_request(exc)

    async def generate() -> AsyncGenerator[str, None]:
        if not _has_tkinter():
            yield _sse("error", {
                "file": "—",
                "error": tr(
                    "Can't open the file dialog: tkinter is not available"
                ),
            })
            yield _sse("complete", {})
            return
        picked = await asyncio.to_thread(_native_pick, want)
        if not picked:
            yield _sse("cancelled", {})
            yield _sse("complete", {})
            return
        if want == "folder":
            # quiet: как в _convert_archive – «не найдено» сообщает
            # событие error ниже, а не печать в чужой журнал.
            files = await asyncio.to_thread(
                core.collect, picked[0], True, opts["scan"],
                quiet=True,
            )
        else:
            files = [Path(p) for p in picked]
        if not files:
            yield _sse("error", {
                "file": picked[0],
                "error": tr("No matching files found"),
            })
            yield _sse("complete", {})
            return
        for src in files:
            # архив (.zip/.7z/.tar*) → распаковать и конвертировать
            if _is_archive(src):
                async for ev in _convert_archive(
                    src, opts, src.name
                ):
                    yield ev
                continue
            yield _sse("start", {"file": src.name})
            try:
                res = await _run_conversion(
                    _convert_with_capture, src, opts
                )
            except Exception as exc:
                yield _sse("error", {
                    "file": src.name,
                    "error": f"{type(exc).__name__}: {exc}",
                })
                continue
            md_path = res["md_path"]
            full_content, preview = _read_output(md_path)
            dl_id = ""
            if full_content:
                dl_id = uuid.uuid4().hex[:12]
                _add_download(dl_id, md_path.name, full_content)
            yield _sse("done", {
                "file": src.name,
                "status": res["status"],
                "log": res["log"],
                "warnings": res["warnings"],
                "preview": preview,
                "download_id": dl_id,
                "output": str(md_path) if md_path else None,
            })
        yield _sse("complete", {})

    return StreamingResponse(
        generate(), media_type="text/event-stream",
    )


@app.post("/api/convert/zip")
async def convert_zip(
    files: list[UploadFile],
    paths: str = Form("[]"),
    force: bool = Form(False),
    frontmatter: bool = Form(True),
    keep_images: bool = Form(False),
    pdf_tables: str = Form("auto"),
    only: str | None = Form(None),
) -> Response:
    """③ Папка из браузера → один .zip с .md (структура сохранена).

    Относительные пути приходят отдельным JSON-полем paths
    (параллельно files), НЕ в имени файла — его H1 срезает до
    basename. Дерево зеркалится в tmpdir, .md пишется на месте,
    имя записи zip = md_path относительно tmpdir.
    """
    try:
        opts = _gui_opts(
            force, frontmatter, keep_images, pdf_tables, only,
            None,
        )
    except ValueError as exc:
        return _bad_request(exc)
    try:
        rel_paths = json.loads(paths)
        if not isinstance(rel_paths, list):
            rel_paths = []
    except ValueError:
        rel_paths = []

    async def generate() -> AsyncGenerator[str, None]:
        tmpdir = Path(tempfile.mkdtemp(prefix="md_zip_"))
        collected: list[tuple[str, str]] = []
        total_bytes = 0
        dropped: list[str] = []
        try:
            jobs = []
            used: set[Path] = set()
            for i, upload in enumerate(files):
                base = _safe_filename(
                    upload.filename or f"file{i}"
                )
                rel = rel_paths[i] if i < len(rel_paths) else base
                src = _unique_path(
                    tmpdir / _safe_rel(rel, base), used
                )
                used.add(src)
                if _is_archive(src):
                    # Архив внутри выбранной папки не разворачиваем
                    # (как и при обходе папки в ② и в CLI). Раньше он
                    # уходил в MarkItDown и давал ПУСТУЮ заглушку с
                    # временным путём внутри — содержимое терялось
                    # молча. Теперь пропуск виден пользователю.
                    yield _sse("error", {
                        "file": rel,
                        "error": tr(
                            "Archives inside a folder are not extracted. "
                            "Drag and drop this archive separately."
                        ),
                    })
                    continue
                try:
                    await _save_upload_streaming(upload, src)
                except (ValueError, OSError) as exc:
                    yield _sse("error", {
                        "file": rel, "error": str(exc),
                    })
                    continue
                yield _sse("start", {"file": rel})
                jobs.append((src, rel))
            for src, rel in jobs:
                try:
                    res = await _run_conversion(
                        _convert_with_capture, src, opts
                    )
                except Exception as exc:
                    yield _sse("error", {
                        "file": rel,
                        "error": f"{type(exc).__name__}: {exc}",
                    })
                    continue
                md_path = res["md_path"]
                full_content, preview = _read_output(md_path)
                if full_content and md_path:
                    entry = md_path.relative_to(tmpdir).as_posix()
                    # Считаем БАЙТЫ utf-8: в .zip уходят именно они,
                    # а на кириллице байт вдвое больше, чем символов —
                    # посимвольный счёт пропустил бы ~2x лимита в ОЗУ.
                    size = _utf8_len(full_content)
                    if (len(collected) < _MAX_ARCHIVE_FILES
                            and total_bytes + size
                            <= _MAX_ARCHIVE_BYTES):
                        collected.append((entry, full_content))
                        total_bytes += size
                    else:
                        # Здесь, в отличие от _convert_archive, файл
                        # НИКАК больше не достать: download_id пустой,
                        # out_dir у ③ всегда None. Значит, список
                        # потерянных обязан попасть к пользователю.
                        dropped.append(rel)
                yield _sse("done", {
                    "file": rel,
                    "status": res["status"],
                    "log": res["log"],
                    "warnings": res["warnings"],
                    "preview": preview,
                    "download_id": "",
                })
            zip_id = ""
            if collected:
                buf = io.BytesIO()
                with zipfile.ZipFile(
                    buf, "w", zipfile.ZIP_DEFLATED
                ) as zf:
                    for entry, content in collected:
                        zf.writestr(entry, content)
                zip_id = uuid.uuid4().hex[:12]
                _add_zip(zip_id, "markdown.zip", buf.getvalue())
            if dropped:
                shown = ", ".join(dropped[:5])
                if len(dropped) > 5:
                    shown += tr(" and {n} more", n=len(dropped) - 5)
                yield _sse("error", {
                    "file": "—",
                    "error": tr(
                        "Folder too large: {count} file(s) did NOT fit "
                        "into the .zip and cannot be downloaded. Convert "
                        "them separately (drag and drop, or use tomd). "
                        "Not included: {shown}",
                        count=len(dropped), shown=shown,
                    ),
                })
            yield _sse("zip", {
                "zip_id": zip_id, "count": len(collected),
                "truncated": bool(dropped),
            })
            yield _sse("complete", {})
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    return StreamingResponse(
        generate(), media_type="text/event-stream",
    )


@app.get("/api/download_zip")
async def download_zip(zip_id: str):
    """③ Скачивание собранного .zip из памяти."""
    _purge_expired_zips()
    entry = _ZIP_STORE.get(zip_id)
    if not entry:
        return JSONResponse(
            {"error": tr("not found")}, status_code=404
        )
    filename, data, _ts = entry
    encoded = quote(filename, safe="")
    return StreamingResponse(
        iter([data]),
        media_type="application/zip",
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"{encoded}\"; "
                f"filename*=UTF-8''{encoded}"
            )
        },
    )


@app.post("/api/heartbeat")
async def heartbeat():
    """Heartbeat от вкладки — сервер жив, пока вкладка открыта."""
    global _last_heartbeat
    _last_heartbeat = time.time()
    return {"ok": True}


@app.get("/api/download")
async def download_file(dl_id: str):
    """Скачивание готового .md из памяти."""
    _purge_expired_downloads()
    entry = _downloads.get(dl_id)
    if not entry:
        return JSONResponse(
            {"error": tr("File not found")}, status_code=404
        )
    filename, content, _ts = entry
    encoded = quote(filename, safe="")
    return StreamingResponse(
        iter([content.encode("utf-8")]),
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"{encoded}\"; "
                f"filename*=UTF-8''{encoded}"
            )
        },
    )


# --- Auto-shutdown ---

async def _auto_shutdown_check():
    """Авто-выключение: если вкладка закрыта 60с → graceful stop.

    Порог 60с (не 15): Chrome троттлит JS в фоновых вкладках
    до ~1/мин. 15с приводило к ложному убийству сервера.
    """
    while True:
        await asyncio.sleep(10)
        if time.time() - _last_heartbeat > 60:
            if _uvicorn_server is not None:
                _uvicorn_server.should_exit = True
            else:
                # Fallback для TestClient (без uvicorn server)
                import os
                import signal
                os.kill(
                    os.getpid(), signal.SIGINT
                )
            return


# --- Entrypoint ---

def _lang_arg(argv: list[str]) -> str | None:
    """Значение --lang (--lang ru, --lang=ru); None — флага нет.

    Принимается только en или ru: мягкая md_i18n.normalize рассчитана
    на локали окружения и приняла бы за язык имя файла ru.pdf.
    Действует первый флаг, но проверяется каждый, как у tomd и
    обёртки npm. Неверное значение — ValueError(значение, язык первого
    верного флага или None). Прочие аргументы окно, как и раньше, не
    разбирает. После «--» не ищем, как md_i18n.peek_lang.
    """
    lang = None
    for i, tok in enumerate(argv):
        if tok == "--":
            break
        if tok == "--lang":
            value = argv[i + 1] if i + 1 < len(argv) else ""
        elif tok.startswith("--lang="):
            value = tok.split("=", 1)[1]
        else:
            continue
        flag = value.strip().lower()
        if flag not in md_i18n.LANGS:
            raise ValueError(value, lang)
        lang = lang or flag
    return lang


def main(argv: list[str] | None = None) -> int:
    """Точка входа tomd-gui: старт сервера.

    --lang en|ru — язык окна по умолчанию; без флага —
    MD_CONVERTERS_LANG, иначе английский.
    """
    global _port, _uvicorn_server, _SERVE_MODE, _default_lang
    # Флаг проверяем до побочных эффектов: с неверным значением окно
    # не стартует и порт не занимает.
    try:
        lang = _lang_arg(sys.argv[1:] if argv is None else argv)
    except ValueError as exc:
        # Ошибка — на языке первого верного флага, как у tomd и
        # обёртки npm; без него — на языке окружения.
        with md_i18n.use_lang(exc.args[1]):
            print(tr("[error] --lang requires en or ru."))
        return 2
    _default_lang = lang
    with md_i18n.use_lang(_server_lang()):
        _SERVE_MODE = True  # только тут включаем браузер + авто-выключение
        _port = _find_free_port()
        if sys.stdout.encoding and \
           sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
            sys.stdout.reconfigure(encoding="utf-8")
        print(tr("MD Converter GUI: http://127.0.0.1:{port}/", port=_port))
        config = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=_port,
            log_level="warning",
            server_header=False,
        )
        _uvicorn_server = uvicorn.Server(config)
        _uvicorn_server.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())

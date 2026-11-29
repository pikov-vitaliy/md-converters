# -*- coding: utf-8 -*-
"""Universal document -> Markdown converter (powered by MarkItDown, Microsoft).

Detects the format by extension: PDF, HTML, Word (.docx), Excel (.xlsx),
PowerPoint (.pptx), CSV, JSON, XML, EPUB, Outlook (.msg), Jupyter (.ipynb),
RSS, and web pages by URL.

Usage:
    python convert_to_md.py                      — interactive mode.
    python convert_to_md.py file.docx [...]      — explicit files.
    python convert_to_md.py *                    — all documents in the folder.
    python convert_to_md.py C:\\reports -r        — folder and nested ones.
    python convert_to_md.py https://site/page    — web page by URL.

Flags:
    -r, --recursive    recurse into subfolders (node_modules/.git etc. are
                       skipped automatically).
    -f, --force        overwrite existing .md (by default they are skipped
                       to avoid clobbering manual edits).
    -o, --output DIR   write .md into this folder instead of next to source.
    --mirror, --preserve-tree
                       with -o, preserve the source folder tree under DIR.
    --only EXT[,EXT]   when a glob/folder is given, keep only these
                       extensions (e.g.: --only pdf  or  --only docx,xlsx).
    --pdf-tables MODE  auto (default) | off. PDF table extraction via
                       pdfplumber (geometry-aware). 'off' falls back to the
                       plain MarkItDown text path.
    --keep-images      do not touch images: keep base64 and PPTX phantom
                       image links (by default they are folded into a
                       compact placeholder).
    --unsafe-raw-markdown
                       do not sanitize potentially dangerous links/HTML in
                       the output Markdown (for trusted sources only).
    --allow-private-url
                       allow URLs pointing at localhost / private / link-local
                       addresses.
    --url-timeout SEC  URL fetch timeout (default 20).
    --max-url-mb MB    URL response size cap (default 50).
    --max-input-mb MB  local file size cap (default 100).
    --conversion-timeout SEC
                       per-file conversion timeout (default 120).
    --no-sandbox       convert local files in the main process.
    --no-frontmatter   do not add the YAML header (source/converted).
    --lang LANG        en (default) | ru. Language of messages, help and
                       labels added to the Markdown. Without the flag,
                       MD_CONVERTERS_LANG is used.

Output: same name with .md extension (next to the source or in -o folder).
With -o --mirror, relative subfolders are kept under the output folder. On
name collision a " (2)", " (3)" suffix is appended. The extension can be
omitted at the input. HTML encoding (UTF-8, cp1251, etc.) is detected
automatically.
"""

from __future__ import annotations

import glob
import argparse
import base64
import codecs
import hashlib
import io
import ipaddress
import json
import math
import os
import re
import shutil
import shlex
import socket
import subprocess
import sys
import tempfile
import unicodedata
import warnings
from datetime import date, datetime
from email.message import Message
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse

import md_i18n

# pypdfium2 используется для PDF-диагностики (число страниц и независимая
# проверка текстового слоя). При отсутствии библиотеки остальная
# функциональность продолжает работать.
try:
    import pypdfium2  # noqa: F401  (used in _pdf_page_count)
except ImportError:  # pragma: no cover — pypdfium2 is a runtime dep
    pypdfium2 = None  # type: ignore[assignment]

# pdfplumber извлекает таблицы PDF по геометрии (линии/края заливок) —
# штатный PDF-путь MarkItDown ищет таблицы по координатам слов и теряет
# структуру (колонки слипаются/рвутся). pdfplumber уже стоит как
# транзитивная зависимость markitdown[pdf]; объявлен и напрямую в
# pyproject. Импорт ленивый: без него PDF-таблицы просто не извлекаются,
# остальное работает.
try:
    import pdfplumber  # noqa: F401  (used in PDF table extraction)
except ImportError:  # pragma: no cover — pdfplumber is a runtime dep
    pdfplumber = None  # type: ignore[assignment]

# Windows-консоль бывает в cp1252/cp866/cp1251 — без reconfigure кириллица
# в наших сообщениях уезжает в «кракозябры». Делаем ДО всех импортов, чтобы
# даже предупреждения сторонних библиотек шли в UTF-8.
for _stream in (sys.stdout, sys.stderr):
    _enc = _stream.encoding
    if _enc and _enc.lower() not in ("utf-8", "utf8"):
        try:
            _stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass  # не-текстовые потоки в редких средах

# markitdown тянет pydub, а тот при импорте предупреждает, что нет
# ffmpeg — для конвертации документов он не нужен, глушим.
warnings.filterwarnings("ignore", message="Couldn't find ffmpeg")

try:
    from markitdown import MarkItDown
except ImportError:
    MarkItDown = None


# --------------------------------------------------------------------------
# Язык сообщений (md_i18n): английский по умолчанию, русский — по
# --lang ru или MD_CONVERTERS_LANG=ru. Ключ каталога — английский шаблон
# дословно, поэтому английский вывод прежний: на него опираются тесты и
# пользователи. Русские тексты — из git 32b2c20 (до перевода интерфейса
# на английский); строки, появившиеся позже, переведены в той же манере.
# --------------------------------------------------------------------------

# Русская справка — перевод __doc__; сам __doc__ остаётся английским.
# Колонка флагов та же: описание с 24-й позиции.
HELP_RU = """\
Универсальная конвертация документов в Markdown (MarkItDown, Microsoft).

Понимает формат по расширению: PDF, HTML, Word (.docx), Excel (.xlsx),
PowerPoint (.pptx), CSV, JSON, XML, EPUB, Outlook (.msg), Jupyter (.ipynb),
RSS, а также веб-страницы по URL.

Использование:
    python convert_to_md.py                      — интерактивный режим.
    python convert_to_md.py file.docx [...]      — конкретные файлы.
    python convert_to_md.py *                    — все документы в папке.
    python convert_to_md.py C:\\reports -r        — папка и вложенные.
    python convert_to_md.py https://site/page    — веб-страница по URL.

Флаги:
    -r, --recursive    обходить вложенные папки (node_modules/.git и т.п.
                       пропускаются автоматически).
    -f, --force        перезаписывать существующие .md (по умолчанию они
                       пропускаются, чтобы не затереть правки).
    -o, --output DIR   складывать .md в эту папку, а не рядом с исходником.
    --mirror, --preserve-tree
                       вместе с -o сохранять структуру исходных папок
                       внутри DIR.
    --only EXT[,EXT]   при маске/папке брать только эти расширения
                       (например: --only pdf  или  --only docx,xlsx).
    --pdf-tables MODE  auto (по умолчанию) | off. Таблицы PDF извлекаются
                       через pdfplumber по геометрии страницы. 'off'
                       возвращает штатный текст MarkItDown.
    --keep-images      не трогать картинки: оставить base64 и ссылки-
                       заглушки картинок из .pptx (по умолчанию они
                       сворачиваются в компактный плейсхолдер).
    --unsafe-raw-markdown
                       не очищать потенциально опасные ссылки/HTML в
                       выходном Markdown (для доверенных источников).
    --allow-private-url
                       разрешить URL на localhost/private/link-local адреса.
    --url-timeout SEC  timeout сетевой загрузки URL (по умолчанию 20).
    --max-url-mb MB    максимум данных URL-ответа (по умолчанию 50).
    --max-input-mb MB  максимум размера локального файла (по умолчанию 100).
    --conversion-timeout SEC
                       timeout конвертации одного локального файла
                       (по умолчанию 120).
    --no-sandbox       конвертировать локальные файлы в основном процессе.
    --no-frontmatter   не добавлять YAML-блок (source/converted) в начало.
    --lang LANG        en (по умолчанию) | ru. Язык сообщений, справки и
                       подписей, которые добавляются в Markdown. Без флага
                       язык берётся из MD_CONVERTERS_LANG.

Результат: то же имя, расширение .md (рядом с исходником или в папке -o).
С -o --mirror структура подпапок сохраняется в папке результата. При
совпадении имён результата добавляется суффикс " (2)", " (3)"...
Расширение при вводе можно не указывать. Кодировка HTML (UTF-8, cp1251 и
др.) определяется автоматически.
"""

_RU = {
    "markitdown is not installed. Install it with:":
        "Библиотека markitdown не установлена. Установите командой:",
    # --only: ошибки разбора расширений
    "extension cannot start with '-': {raw}":
        "расширение не может начинаться с '-': {raw}",
    "extension contains a path separator: {raw}":
        "расширение содержит путь: {raw}",
    "extension contains a control character: {raw}":
        "расширение содержит управляющий символ: {raw}",
    "invalid extension: {raw}":
        "недопустимое расширение: {raw}",
    # Поиск файлов
    "[error] No matching files found in subfolders {root}.":
        "[ошибка] В подпапках {root} подходящих файлов не найдено.",
    "[error] No matching files found in folder {root}.":
        "[ошибка] В папке {root} подходящих файлов не найдено.",
    "[error] No matching files for pattern {token}.":
        "[ошибка] По маске {token} подходящих файлов не найдено.",
    # Тексты, которые попадают в сам Markdown-результат
    "### Images from page {page}":
        "### Картинки страницы {page}",
    "![page {page}, image {n}]":
        "![страница {page}, картинка {n}]",
    "_(remaining images omitted: size limit exceeded)_":
        "_(картинки обрезаны: превышен лимит размера)_",
    "embedded image":
        "встроенное изображение",
    # Ход конвертации и пометки в строке «Done»
    "Done: {target}{extra}":
        "Готово: {target}{extra}",
    "re-encoded from {enc}":
        "перекодировано из {enc}",
    "PDF font mapping fixed by glyph outlines ({count} glyph(s))":
        "карта шрифта PDF исправлена по контурам глифов (глифов: {count})",
    "Converting {name} ...":
        "Конвертирую {name} ...",
    "{count} table(s) via pdfplumber":
        "таблиц через pdfplumber: {count}",
    "[error] Failed to convert {name}: {exc}":
        "[ошибка] Не удалось конвертировать {name}: {exc}",
    "repaired broken Cyrillic PDF font mapping":
        "исправлена повреждённая карта кириллических шрифтов PDF",
    "text via pypdfium2":
        "текст через pypdfium2",
    ("[warning] {name}: PDF without a text layer "
     "(only images / scan, {pages} page(s)). "
     "Open in ABBYY FineReader or run "
     "`ocrmypdf {name} {stem}-ocr.pdf` (requires Tesseract)."):
        ("[внимание] {name}: PDF без текстового слоя "
         "(только картинки или скан, страниц: {pages}). "
         "Откройте в ABBYY FineReader или запустите "
         "`ocrmypdf {name} {stem}-ocr.pdf` "
         "(нужен установленный Tesseract)."),
    "[error] Failed to write {name}: {exc}":
        "[ошибка] Не удалось записать {name}: {exc}",
    # Числовые флаги
    "{name} must be a number":
        "{name} должен быть числом",
    "{name} must be a finite number":
        "{name} должен быть конечным числом",
    "{name} must be greater than 0":
        "{name} должен быть больше 0",
    "{name} is too large":
        "{name}: слишком большое значение",
    # Загрузка URL
    "failed to resolve host {hostname!r}":
        "не удалось разрешить host {hostname!r}",
    "only http and https URLs are supported":
        "поддерживаются только http и https URL",
    "URL must contain a hostname":
        "URL должен содержать имя хоста",
    ("URL points to a non-public address ({sample}); "
     "use --allow-private-url only for trusted local scenarios"):
        ("URL указывает на непубличный адрес ({sample}); "
         "используйте --allow-private-url только для доверенного "
         "сценария"),
    "URL response exceeds the limit ({declared} bytes > {max_bytes})":
        "URL-ответ больше лимита ({declared} байт > {max_bytes})",
    "URL response exceeds the limit ({max_bytes} bytes)":
        "URL-ответ больше лимита ({max_bytes} байт)",
    "URL mode requires the 'requests' package":
        "для URL-режима нужен пакет requests",
    "redirect without a Location header":
        "редирект без заголовка Location",
    "too many redirects":
        "слишком много редиректов",
    # Дочерний процесс конвертации
    "[error] Conversion timeout for {name} ({seconds} sec)":
        "[ошибка] Таймаут конвертации {name} ({seconds} сек.)",
    "[error] Worker for {name} produced non-UTF-8 output: {exc}":
        "[ошибка] Worker {name} вывел не UTF-8 данные: {exc}",
    "[error] Invalid internal worker invocation":
        "[ошибка] Некорректный внутренний worker-вызов",
    "[error] Invalid worker options: {exc}":
        "[ошибка] Некорректные worker-настройки: {exc}",
    # Файл и URL
    "[error] File not found: {path}":
        "[ошибка] Файл не найден: {path}",
    "[warning] {name} — format not in the filter list, trying anyway.":
        "[внимание] {name} — формат вне списка, пробую как есть.",
    "[skip] {name} already exists (use -f / --force to overwrite)":
        "[пропуск] {name} уже есть (-f / --force для перезаписи)",
    "[error] {name} exceeds the size limit ({mb} MB)":
        "[ошибка] {name} больше лимита ({mb} МБ)",
    "Downloading {url} ...":
        "Загружаю {url} ...",
    "[error] Failed to download {url}: {exc}":
        "[ошибка] Не удалось загрузить {url}: {exc}",
    # Итог прогона
    "converted {ok} of {total}":
        "сконвертировано {ok} из {total}",
    "skipped {count}":
        "пропущено {count}",
    "failed {count}":
        "ошибок {count}",
    "Total: {parts}.":
        "Итого: {parts}.",
    "Failed to process:":
        "Не удалось обработать:",
    # Разбор аргументов
    "[error] Invalid arguments: {exc}":
        "[ошибка] Некорректные аргументы: {exc}",
    "[error] -o/--output requires a folder path.":
        "[ошибка] Флагу -o/--output нужен путь к папке.",
    "[error] --mirror/--preserve-tree requires -o/--output.":
        "[ошибка] Флагу --mirror/--preserve-tree нужен -o/--output.",
    "[error] --only requires extensions, e.g.: --only pdf,docx.":
        "[ошибка] Флагу --only нужны расширения, например: --only pdf,docx.",
    "[error] Invalid --only: {exc}":
        "[ошибка] Некорректный --only: {exc}",
    "[error] {exc}":
        "[ошибка] {exc}",
    "[error] --pdf-tables requires auto or off.":
        "[ошибка] Флагу --pdf-tables нужно значение auto или off.",
    "[error] --lang requires en or ru.":
        "[ошибка] Флагу --lang нужно значение en или ru.",
    "argument {flag}: expected one argument":
        "флагу {flag} нужно значение",
    "unrecognized arguments: {args}":
        "не распознано: {args}",
    "argument {flag}: ignored explicit argument {value}":
        "флаг {flag} не принимает значение {value}",
    # Интерактивный режим
    "=== Universal converter -> Markdown ===":
        "=== Универсальный конвертер -> Markdown ===",
    "Enter a file, folder, glob, or URL and press Enter.":
        "Введите файл, папку, маску или URL и нажмите Enter.",
    "Formats: PDF, HTML, Word, Excel, PowerPoint, CSV, etc.":
        "Форматы: PDF, HTML, Word, Excel, PowerPoint, CSV и др.",
    "Examples:  *   |   C:\\reports -r   |   https://site/page":
        "Примеры:  *   |   C:\\reports -r   |   https://site/page",
    "Empty line or Ctrl+C to exit.":
        "Пустая строка или Ctrl+C — выход.",
    "\nFile> ":
        "\nФайл> ",
    ("{count} file(s) already have a .md. "
     "Overwrite? (y = yes / Enter = skip): "):
        ("{count} файл(ов) уже имеют .md. "
         "Перезаписать? (y = да / Enter = пропустить): "),
}

tr = md_i18n.translator(_RU)


def _missing_markitdown() -> None:
    # Не [all]: он тянет облачные клиенты и распознавание речи.
    print(tr("markitdown is not installed. Install it with:"))
    print('  pip install "markitdown[pdf,docx,pptx,xlsx,xls,outlook]'
          '>=0.1.9,<1.0.0"')
    sys.exit(1)

# Форматы, которые берём при обходе папки/маски (по одному явному файлу
# конвертируем что угодно — MarkItDown сам разберётся).
SUPPORTED_SUFFIXES = {
    ".pdf", ".html", ".htm", ".docx", ".xlsx", ".pptx",
    ".csv", ".json", ".xml", ".epub", ".msg", ".ipynb", ".rss",
}

_EXTENSION = re.compile(r"^[a-z0-9]+$")

# Папки, которые при рекурсии не имеют смысла — не заходим туда.
EXCLUDE_DIRS = {
    "node_modules", ".next", ".git", ".svn", ".hg",
    "__pycache__", ".venv", "venv", "dist", "build", ".idea",
}

# Встроенная картинка в виде data-URI: огромный base64 в Markdown.
# URI допускает парные скобки (бывают в SVG), но обрывается на первой
# непарной «)» — иначе жадный матч съедал бы соседнюю разметку
# (картинку-ссылку [![alt](data:...)](url), смежные картинки и т.п.).
_DATA_IMG = re.compile(
    r"!\[(?P<alt>[^\]]*)\]"
    r"\(data:image/[^()\s]*(?:\([^()\s]*\)[^()\s]*)*\)")

# Картинка из PPTX: MarkItDown пишет ![alt](ИмяФигуры.jpg), но сам файл
# из презентации не извлекает — ссылка всегда битая, и просмотрщики
# рисуют вместо неё ошибку (EntryNotFound / ENOENT).
_PHANTOM_IMG = re.compile(r"!\[(?P<alt>[^\]]*)\]\((?!data:)[^)]*\)")

# Управляющие символы в тексте офисных форматов: PowerPoint хранит
# перенос строки внутри абзаца (<a:br/>) как vertical tab \x0b — в
# Markdown он виден «квадратиком». Меняем разделители строк на пробел,
# прочий невидимый мусор (C0, DEL, soft hyphen, ZWSP, BOM) убираем.
_CTRL_TO_SPACE = re.compile("[\x0b\x0c\x85\u2028\u2029]")
_CTRL_DROP = re.compile("[\x00-\x08\x0e-\x1f\x7f\xad\u200b\ufeff]")

_MD_LINK = re.compile(r"(!?)\[([^\]\n]*)\]\(([^)\n]*)\)")
_HTML_EVENT_ATTR = re.compile(
    r"\s+on[a-zA-Z0-9_-]+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)")
_HTML_URL_ATTR = re.compile(
    r"""(?ix)
    \s(?P<name>href|src|action|formaction)\s*=\s*
    (?P<quote>["']?)(?P<value>[^"'\s>]+)(?P=quote)
    """
)
_DANGEROUS_BLOCK_TAG = re.compile(
    r"(?is)<\s*(script|iframe|object|embed|style)\b[^>]*>.*?"
    r"</\s*\1\s*>"
)
_DANGEROUS_SINGLE_TAG = re.compile(
    r"(?is)<\s*(script|iframe|object|embed|style|meta|link)\b[^>]*>"
)
_DANGEROUS_AUTOLINK = re.compile(
    r"(?i)<\s*(javascript|vbscript|file|data)\s*:[^>\n]*>")
_REMAINING_DANGEROUS_SCHEME = re.compile(
    r"(?i)\b(?:javascript|vbscript|file|data)\s*:[^\s)\]>]*")
_REMAINING_DANGEROUS_NO_DATA = re.compile(
    r"(?i)\b(?:javascript|vbscript|file)\s*:[^\s)\]>]*")
_DANGEROUS_SCHEMES = {"javascript", "vbscript", "file", "data"}
_SAFE_DATA_IMAGE = re.compile(
    r"^data:image/(?:png|jpeg|jpg|gif|webp|bmp);base64,"
    r"(?:[A-Za-z0-9+/]{4})*"
    r"(?:[A-Za-z0-9+/]{4}|[A-Za-z0-9+/]{3}=|[A-Za-z0-9+/]{2}==)$",
    re.IGNORECASE,
)
_MAX_REDIRECTS = 5
_DEFAULT_URL_TIMEOUT = 20.0
_DEFAULT_MAX_URL_MB = 50.0
_DEFAULT_MAX_INPUT_MB = 100.0
_DEFAULT_CONVERSION_TIMEOUT = 120.0
_SOURCE_ID_HEX_LEN = 32
_LEGACY_SOURCE_ID_HEX_LEN = 16
_SOURCE_ID_RE = re.compile(r"^(?P<kind>[a-z]+):(?P<digest>[0-9a-f]+)$")
_HTML_META_CHARSET = re.compile(
    rb"(?is)<meta[^>]+charset\s*=\s*['\"]?\s*([a-zA-Z0-9._-]+)")
_HTML_HTTP_EQUIV_CHARSET = re.compile(
    rb"(?is)<meta[^>]+content\s*=\s*['\"][^'\"]*charset=([a-zA-Z0-9._-]+)")
_CYRILLIC_ENCODINGS = ("cp1251", "koi8-r", "cp866", "mac_cyrillic")

_converter = None
__version__ = "2.1.0"


def _md() -> MarkItDown:
    global _converter
    if MarkItDown is None:
        _missing_markitdown()
    if _converter is None:
        _converter = MarkItDown()
        xlsx = _text_cells_xlsx_converter()
        if xlsx is not None:
            _converter.register_converter(xlsx)
    return _converter


def _excel_cell(value):
    """Дата без времени — датой, как её показывал и штатный путь."""
    if isinstance(value, datetime) and value.time() == datetime.min.time():
        return value.date()
    return value


def _text_cells_xlsx_converter():
    """XLSX без угадывания типов: текстовая ячейка остаётся текстом.

    Штатный конвертер MarkItDown читает лист через pandas.read_excel с
    выводом типов, и текст менялся: «00123» -> 123, «NA»/«NULL» -> NaN,
    пустая ячейка -> «NaN». Здесь ячейки приходят как есть (dtype=object,
    без списка NA-значений): числа, даты и флаги — своими типами из
    openpyxl, текст — строкой. Регистрируется ПЕРЕД штатным: если это
    чтение упадёт (книга, которую openpyxl открывает только после
    ремонта MarkItDown), MarkItDown сам откатится на штатный конвертер.
    None — если нет pandas: тогда остаётся штатный конвертер, а прочие
    форматы работают как прежде.
    """
    try:
        import pandas as pd
        from markitdown import DocumentConverterResult
        from markitdown.converters import XlsxConverter
    except ImportError:
        return None

    class TextCellsXlsxConverter(XlsxConverter):
        def convert(self, file_stream, stream_info, **kwargs):
            sheets = pd.read_excel(
                file_stream, sheet_name=None, engine="openpyxl",
                dtype=object, keep_default_na=False,
            )
            parts = []
            for name, frame in sheets.items():
                # Не DataFrame.map: он заново выводит типы, и 5 рядом с
                # 6.5 стало бы 5.0. Строки собираются с dtype=object.
                frame = pd.DataFrame(
                    [[_excel_cell(value) for value in row]
                     for row in frame.itertuples(index=False, name=None)],
                    columns=frame.columns, dtype=object,
                )
                html = frame.to_html(index=False)
                table = self._html_converter.convert_string(
                    html, **kwargs
                ).markdown.strip()
                parts.append(f"## {name}\n{table}")
            return DocumentConverterResult(markdown="\n\n".join(parts))

    return TextCellsXlsxConverter()


def _is_url(token) -> bool:
    if not isinstance(token, str):
        return False
    clean = token.strip().strip('"').strip("'")
    return bool(re.match(r"(?i)^https?://", clean))


def _suffix_set(spec: str) -> set[str]:
    """'pdf,docx' -> {'.pdf', '.docx'}."""
    result = set()
    for raw in spec.split(","):
        part = raw.strip().lower()
        if not part:
            continue
        if part.startswith("-"):
            raise ValueError(
                tr("extension cannot start with '-': {raw}", raw=raw))
        if any(ch in part for ch in ("/", "\\", ":")):
            raise ValueError(
                tr("extension contains a path separator: {raw}", raw=raw))
        if any(ord(ch) < 32 for ch in part):
            raise ValueError(tr(
                "extension contains a control character: {raw}", raw=raw))
        if part.startswith("*."):
            part = part[1:]
        if part.startswith("."):
            part = part[1:]
        if not _EXTENSION.fullmatch(part):
            raise ValueError(tr("invalid extension: {raw}", raw=raw))
        result.add("." + part)
    return result


def _tool_name(restrict: set[str] | None) -> str:
    """Имя для поля generator во front-matter — по набору расширений."""
    if restrict == {".pdf"}:
        return "pdf2md"
    if restrict == {".html", ".htm"}:
        return "html2md"
    return "tomd"


# --------------------------------------------------------------------------
# Поиск файлов
# --------------------------------------------------------------------------

def _excluded(path: Path) -> bool:
    return any(part in EXCLUDE_DIRS for part in path.parts)


def scan_dir(root: Path, recursive: bool,
             suffixes: set[str], *, quiet: bool = False) -> list[Path]:
    """quiet: без печати «не найдено». Окну: его поиск идёт в потоке
    без перехвата stdout, и печать попадала в журнал чужого запроса,
    чью конвертацию перехватывал redirect_stdout."""
    files: list[Path] = []
    if recursive:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in EXCLUDE_DIRS]
            for name in filenames:
                if Path(name).suffix.lower() in suffixes:
                    files.append(Path(dirpath) / name)
    else:
        for item in root.iterdir():
            if item.is_file() and item.suffix.lower() in suffixes:
                files.append(item)
    if not files and not quiet:
        # Две целые фразы, а не подстановка слова: по-русски «папка»
        # согласуется с фразой («В подпапках …», «В папке …»).
        if recursive:
            print(tr("[error] No matching files found in subfolders "
                     "{root}.", root=root))
        else:
            print(tr("[error] No matching files found in folder {root}.",
                     root=root))
    return sorted(files)


def _gather_glob(pattern: str, recursive: bool,
                 suffixes: set[str]) -> list[Path]:
    matches = [Path(p) for p in glob.glob(pattern, recursive=recursive)]
    files = [
        p for p in matches
        if p.is_file()
        and p.suffix.lower() in suffixes
        and not _excluded(p)
    ]
    if not files:  # маска без расширения — подставим каждое из suffixes
        for suffix in sorted(suffixes):
            for p in glob.glob(pattern + suffix, recursive=recursive):
                path = Path(p)
                if path.is_file() and not _excluded(path):
                    files.append(path)
    return sorted(set(files))


def collect(token: str, recursive: bool,
            suffixes: set[str], *, quiet: bool = False) -> list[Path]:
    """Раскрывает имя/папку/маску в список путей к файлам.

    quiet: ничего не печатать (окно сообщает «не найдено» сам, в SSE
    своего запроса; см. scan_dir).
    """
    token = token.strip().strip('"').strip("'")
    if not token:
        return []

    path = Path(token)
    if path.is_dir():
        return scan_dir(path, recursive, suffixes, quiet=quiet)
    if path.is_file():  # литеральное имя важнее маски: бывают файлы с [
        return [path]

    if any(ch in token for ch in "*?["):
        pattern = token
        if recursive and "**" not in token:
            parent = path.parent
            if str(parent) in ("", "."):
                pattern = f"**/{path.name}"
            else:
                pattern = str(parent / "**" / path.name)
        files = _gather_glob(pattern, recursive or "**" in pattern, suffixes)
        if not files and not quiet:
            print(tr("[error] No matching files for pattern {token}.",
                     token=token))
        return files

    # обычное имя: расширение можно не вводить
    if not path.exists() and path.suffix == "":
        for suffix in sorted(suffixes):
            candidate = Path(token + suffix)
            if candidate.exists():
                return [candidate]
    return [path]  # существование проверит конвертация


def _path_key(path: Path) -> str:
    return os.path.normcase(str(path.resolve())).lower()


def _glob_root(token: str) -> Path:
    root_parts = []
    for part in Path(token).parts:
        if any(ch in part for ch in "*?["):
            break
        root_parts.append(part)
    if not root_parts:
        return Path.cwd()
    return Path(*root_parts)


def _mirror_root_for_token(token: str) -> Path:
    token = token.strip().strip('"').strip("'")
    path = Path(token)
    if path.is_dir():
        return path
    if path.is_file():
        return path.parent
    if any(ch in token for ch in "*?["):
        return _glob_root(token)
    if path.parent != Path("."):
        return path.parent
    return Path.cwd()


def _mirror_relative(path: Path, root: Path) -> Path:
    try:
        return path.resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        return Path(path.name)


# --------------------------------------------------------------------------
# Сборка Markdown
# --------------------------------------------------------------------------

def _yaml_str(value: str) -> str:
    value = re.sub(r"[\r\n\t]+", " ", value).strip()
    value = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{value}"'


def _source_id(kind: str, value: str) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()
    digest = digest[:_SOURCE_ID_HEX_LEN]
    return f"{kind}:{digest}"


def _source_id_for_path(path: Path) -> str:
    normalized = os.path.normcase(str(path.resolve()))
    return _source_id("path", normalized)


def _source_id_for_url(url: str) -> str:
    return _source_id("url", url.strip())


def _source_id_matches(existing: str | None, expected: str | None) -> bool:
    if not existing or not expected:
        return False
    if existing == expected:
        return True
    existing_match = _SOURCE_ID_RE.fullmatch(existing)
    expected_match = _SOURCE_ID_RE.fullmatch(expected)
    if not existing_match or not expected_match:
        return False
    if existing_match.group("kind") != expected_match.group("kind"):
        return False
    existing_digest = existing_match.group("digest")
    expected_digest = expected_match.group("digest")
    shorter, longer = sorted(
        (existing_digest, expected_digest),
        key=len,
    )
    return (
        len(shorter) >= _LEGACY_SOURCE_ID_HEX_LEN
        and len(shorter) < len(longer)
        and longer.startswith(shorter)
    )


def front_matter(source: str, title: str | None, tool: str,
                 source_path: str | None = None,
                 source_id: str | None = None,
                 pdf_text_layer: str | None = None,
                 pdf_tables: int | None = None) -> str:
    """Build YAML front-matter. pdf_text_layer — PDF-specific diagnostic:
    'present' (text-rich PDF) or 'absent' (image-only / scan, no text).
    pdf_tables — число таблиц, извлечённых через pdfplumber (PDF-путь).
    None — соответствующее поле не пишется (не-PDF форматы)."""
    lines = ["---"]
    if title:
        lines.append(f"title: {_yaml_str(title)}")
    lines.append(f"source: {_yaml_str(source)}")
    lines.append(f"source_name: {_yaml_str(source)}")
    if source_path:
        lines.append(f"source_path: {_yaml_str(source_path)}")
    if source_id:
        lines.append(f"source_id: {_yaml_str(source_id)}")
    if pdf_text_layer is not None:
        lines.append(f"pdf_text_layer: {pdf_text_layer}")
    if pdf_tables is not None:
        lines.append(f"pdf_tables: {pdf_tables}")
    lines.append(f"converted: {date.today().isoformat()}")
    lines.append(f"generator: {tool} {__version__} (MarkItDown)")
    lines.append("---")
    return "\n".join(lines) + "\n\n"


# PDF-диагностика: средняя плотность печатных символов на страницу.
# 20 символов/стр — нижний порог «какой-то осмысленный текст». Ниже —
# либо image-only / scan-only PDF, либо повреждённый файл. Подобрано
# эмпирически: типичный «пустой» PDF (скан без OCR) даёт 0-5 символов
# на страницу (пробелы и NUL); нормальный текстовый PDF — сотни.
_PDF_MIN_CHARS_PER_PAGE = 20
# Граница страниц в тексте pypdfium2: колонтитулы ищутся по страницам
# (`_clean_pdf_text`). Перенос строки перед `\f` сохраняет разбиение
# на строки ровно таким, как при склейке через `\n`: ремонт кириллицы
# построчный, и `\f` внутри строки менял бы его решения.
_PDF_PAGE_BREAK = "\n\f"
_BROKEN_CYRILLIC_ASCII = frozenset(
    "0123456789:;<=>?@ABCDEFGHIJKLMNO"
)
_BROKEN_CYRILLIC_SPAN = re.compile(
    r"[А-Яа-яЁё0-9:;<=>?@A-O]+"
)


def _cp1251_shift(offset: int, low: int, high: int) -> dict[str, str]:
    """Карта «ASCII-код + смещение = cp1251-код буквы»."""
    return {
        chr(code): bytes([code + offset]).decode("cp1251")
        for code in range(low, high + 1)
    }


_BROKEN_CYRILLIC_LOWER = str.maketrans(_cp1251_shift(0xB0, 0x30, 0x4F))
_BROKEN_CYRILLIC_UPPER_CTRL = str.maketrans(
    _cp1251_shift(0xAC, 0x14, 0x1F)
)

# Сноски тех же ведомственных PDF набраны ВТОРЫМ шрифтом, у которого
# сломанная карта сдвинута на четыре буквы: строчные лежат в 0x34..0x53
# (смещение AC), прописные — в управляющих 0x10..0x1F (смещение B0).
# Основная карта такие строки не расшифровывает, а её слепое применение
# превращает текст в другую бессмыслицу, поэтому карта выбирается
# для каждой строки отдельно.
_ALT_CYRILLIC_SRC = {
    **_cp1251_shift(0xAC, 0x34, 0x53),
    **_cp1251_shift(0xB0, 0x10, 0x1F),
}
_ALT_CYRILLIC_TABLE = str.maketrans(_ALT_CYRILLIC_SRC)
_ALT_LATIN = frozenset(chr(code) for code in range(0x41, 0x54))
_ALT_CTRL = frozenset(chr(code) for code in range(0x10, 0x20))
_BROKEN_ANY_ASCII = _BROKEN_CYRILLIC_ASCII | frozenset("PQRS")
_BROKEN_PUNCT = frozenset(":;<=>?@")
_BROKEN_RUN = re.compile(r"[А-Яа-яЁё0-9:;<=>?@A-S\x10-\x1f]+")
# В слоте, где по алфавиту стоял бы «ъ», этот шрифт отдаёт «ю».
# Настоящий «ъ» в русском встречается только перед е/ё/ю/я, поэтому
# «ъ» в любой другой позиции — заведомо буква «ю».
_ALT_HARD_SIGN = re.compile(r"ъ(?![еёюя])")
# Доля корректной кириллицы, ниже которой строка считается набранной
# вторым шрифтом: у обычного текста она около 0.8, у таких сносок — 0.
_ALT_MAX_CYRILLIC_SHARE = 0.15
# Во втором шрифте заглавные Р..Я лежат в печатных 0x20..0x2F: «Р» —
# это пробел, «С» — «!», «Т» — «"». Слепо переводить их нельзя: погибли
# бы настоящие пробелы, а «С/С++» превратилось бы в «СЯСЫЫ». Поэтому
# заглавная возвращается только по улике из самого документа. С «ъ»,
# «ы», «ь» русское слово не начинается — эти три из карты исключены,
# заодно из набора уходят частые «*», «+» и «,».
_ALT_UPPER_PUNCT = {
    src: up
    for src, up in _cp1251_shift(0xB0, 0x20, 0x2F).items()
    if up not in "ЪЫЬ"
}
_ALT_UPPER_ABBR = {
    src: up for src, up in _ALT_UPPER_PUNCT.items() if src != " "
}
_ALT_ABBR_TABLE = str.maketrans(_ALT_UPPER_ABBR)
_ALT_CAP_WORD = re.compile(
    "([" + re.escape("".join(_ALT_UPPER_PUNCT)) + r"])([а-яё]{2,})"
)
_ALT_CAP_ABBR = re.compile(
    "[А-ЯЁ" + re.escape("".join(_ALT_UPPER_ABBR)) + "]{2,}"
)
_ANY_WORD = re.compile(r"[А-Яа-яЁё]{2,}")


def _pdf_page_count(path: Path) -> int | None:
    """Число страниц в PDF, или None, если не удалось открыть (не PDF,
    битый файл, зашифрованный и т.п.). Использует pypdfium2."""
    if pypdfium2 is None:
        return None
    try:
        with pypdfium2.PdfDocument(str(path)) as doc:
            return len(doc)
    except Exception:
        return None


def _close_pdfium(obj) -> None:
    close = getattr(obj, "close", None)
    if close is not None:
        close()


def _pdf_text_layer_probe(path: Path) -> tuple[str, int] | None:
    """Текст PDF и число страниц через pypdfium2, независимо от MarkItDown.

    Диагностика текстового слоя не должна зависеть от качества Markdown-
    извлечения: на кириллических PDF pdfminer/MarkItDown иногда возвращает
    короткий мусор, хотя в самом PDF есть нормальный Unicode-текст.
    """
    if pypdfium2 is None:
        return None
    try:
        doc = pypdfium2.PdfDocument(str(path))
        try:
            page_count = len(doc)
            parts = []
            for index in range(page_count):
                page = doc[index]
                try:
                    textpage = page.get_textpage()
                    try:
                        parts.append(textpage.get_text_range() or "")
                    finally:
                        _close_pdfium(textpage)
                finally:
                    _close_pdfium(page)
            return _PDF_PAGE_BREAK.join(parts), page_count
        finally:
            _close_pdfium(doc)
    except Exception:
        return None


# --- Карта шрифта PDF по контурам глифов ----------------------------------
# Частая порча PDF из Word и издательских систем: встроенный TrueType-шрифт
# цел, а таблица ToUnicode, по которой извлекатели переводят коды в буквы,
# неверна (Методика ФСТЭК России 12.05.2026: «5B>48:0» вместо «методика»,
# прописные — управляющими символами, часть букв теряется вовсе). Угадывать
# карту по тексту ненадёжно; надёжно — сравнить КОНТУР каждого глифа с тем
# же шрифтом, установленным в системе: совпавший контур однозначно даёт
# букву. Работает для любого шрифта и языка, если такой шрифт установлен;
# если нет или контуры не совпали — PDF не трогается и дальше работает
# прежний ремонт по тексту. Исходный файл не меняется: конвейер читает
# исправленную временную копию.

_GLYPH_FIX_MIN_SIGNALS = 5   # сломанных прогонов / управляющих символов
_GLYPH_FIX_PROBE_PAGES = 5
_GLYPH_FIX_MIN_SHARE = 0.2   # доля глифов шрифта, где карта неверна
_SYSTEM_FONTS: dict | None = None


def _pdf_glyph_fix_needed(path: Path) -> bool:
    """Дешёвая проба первых страниц: есть ли признаки битой карты."""
    if pypdfium2 is None:
        return False
    try:
        doc = pypdfium2.PdfDocument(str(path))
    except Exception:
        return False
    try:
        parts = []
        for index in range(min(len(doc), _GLYPH_FIX_PROBE_PAGES)):
            page = doc[index]
            try:
                textpage = page.get_textpage()
                try:
                    parts.append(textpage.get_text_range() or "")
                finally:
                    _close_pdfium(textpage)
            finally:
                _close_pdfium(page)
    except Exception:
        return False
    finally:
        _close_pdfium(doc)
    text = "\n".join(parts)
    # Управляющие коды C0 и C1 (U+007F..U+009F): битая карта даёт и те и
    # другие (ревью Codex: на C1 ремонт не запускался вовсе).
    ctrl = sum(1 for ch in text
               if (ch < " " and ch not in "\t\n\r\f")
               or "\x7f" <= ch <= "\x9f")
    broken = sum(
        1 for m in _BROKEN_RUN.finditer(text)
        if len(m.group()) >= 3 and _run_looks_broken(m.group())
    )
    return ctrl + broken >= _GLYPH_FIX_MIN_SIGNALS


def _font_name_key(name: str) -> str:
    """«ABCDEF+TimesNewRoman,Bold» и «Times New Roman Bold» -> один ключ."""
    name = name.split("+", 1)[-1]
    return re.sub(r"[^0-9a-z]", "", name.lower())


def _font_dirs() -> list[Path]:
    dirs = []
    extra = os.environ.get("MD_CONVERTERS_FONT_DIRS")
    if extra:  # тесты и нестандартные установки
        dirs += [Path(p) for p in extra.split(os.pathsep) if p]
    if sys.platform == "win32":
        dirs.append(Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts")
        local = os.environ.get("LOCALAPPDATA")
        if local:
            dirs.append(Path(local) / "Microsoft" / "Windows" / "Fonts")
    elif sys.platform == "darwin":
        dirs += [Path("/System/Library/Fonts"), Path("/Library/Fonts"),
                 Path.home() / "Library" / "Fonts"]
    else:
        dirs += [Path("/usr/share/fonts"), Path("/usr/local/share/fonts"),
                 Path.home() / ".fonts",
                 Path.home() / ".local" / "share" / "fonts"]
    return [d for d in dirs if d.is_dir()]


def _system_font_index() -> dict:
    """Ключ имени шрифта -> [(файл, номер в коллекции)]; строится раз."""
    global _SYSTEM_FONTS
    if _SYSTEM_FONTS is not None:
        return _SYSTEM_FONTS
    from fontTools.ttLib import TTCollection, TTFont
    index: dict = {}
    for folder in _font_dirs():
        for file in folder.rglob("*"):
            ext = file.suffix.lower()
            if ext not in (".ttf", ".ttc"):
                continue
            try:
                count = (len(TTCollection(str(file), lazy=True).fonts)
                         if ext == ".ttc" else 1)
                for number in range(count):
                    font = TTFont(str(file), fontNumber=number, lazy=True)
                    if "glyf" not in font:
                        continue
                    table = font["name"]
                    family = (table.getDebugName(16)
                              or table.getDebugName(1) or "")
                    style = (table.getDebugName(17)
                             or table.getDebugName(2) or "")
                    names = {table.getDebugName(4), table.getDebugName(6),
                             family + style}
                    if style.lower() in ("regular", "normal", "обычный"):
                        names.add(family)
                    for name in names:
                        if name:
                            index.setdefault(_font_name_key(name), []).append(
                                (str(file), number))
            except Exception:
                continue
    _SYSTEM_FONTS = index
    return index


def _glyph_key(font, name: str, depth: int = 0):
    """Отпечаток контура глифа с шириной; None — пустой или битый глиф."""
    glyph = font["glyf"][name]
    width = font["hmtx"][name][0]
    if glyph.isComposite():
        if depth > 8:
            return None
        parts = []
        for comp in glyph.components:
            sub = _glyph_key(font, comp.glyphName, depth + 1)
            if sub is None:
                return None
            transform = getattr(comp, "transform", None)
            parts.append((sub, comp.x, comp.y,
                          tuple(map(tuple, transform)) if transform else ()))
        return ("c", width, tuple(parts))
    if glyph.numberOfContours <= 0:
        return None  # пробелы и пустые глифы не различаются по контуру
    flags = tuple(f & 1 for f in glyph.flags)
    return ("s", width, tuple(glyph.coordinates),
            tuple(glyph.endPtsOfContours), flags)


def _script(cp: int) -> str:
    if 0x0400 <= cp <= 0x04FF:
        return "cyr"
    if 0x0370 <= cp <= 0x03FF:
        return "greek"
    if cp < 0x0250:
        return "latin"
    return "other"


def _resolve_glyphs(embedded, gids: dict, system_font) -> dict:
    """cid -> (коды Unicode с тем же контуром, коды на том же номере
    глифа в системном шрифте, если они среди кандидатов)."""
    reverse: dict = {}
    for cp, name in system_font.getBestCmap().items():
        reverse.setdefault(system_font.getGlyphID(name), set()).add(cp)
    sys_order = system_font.getGlyphOrder()
    emb_order = embedded.getGlyphOrder()
    # Кандидаты — ВСЕ буквы системного шрифта с тем же контуром и шириной.
    # Номер глифа не доказательство: в другой версии шрифта на том же
    # номере может стоять латинская A с контуром русской А (ревью Codex).
    by_shape: dict = {}
    for sgid, codes in reverse.items():
        try:
            skey = _glyph_key(system_font, sys_order[sgid])
        except Exception:
            continue
        if skey is not None:
            by_shape.setdefault(skey, set()).update(codes)
    found = {}
    for cid, gid in gids.items():
        if gid >= len(emb_order):
            continue
        try:
            key = _glyph_key(embedded, emb_order[gid])
        except Exception:
            continue
        if key is None:
            continue
        cps = {cp for cp in by_shape.get(key, ()) if cp >= 0x20}
        if cps:
            # Тот же номер глифа — подсказка ВЫБОРА среди двойников по
            # контуру (‒ и – в Times), но не доказательство сам по себе.
            same = (reverse.get(gid, set()) & cps
                    if gid < len(sys_order) else set())
            found[cid] = (cps, same)
    return found


def _confirmed(old: str, cps: set) -> bool:
    """Подтверждает ли контур прежнее значение карты: та же буква или
    эквивалентная по NFKC («fi» для ﬁ, «1» для надстрочной ¹)."""
    if not old:
        return False
    flat = unicodedata.normalize("NFKC", old)
    return any(
        old == chr(cp) or unicodedata.normalize("NFKC", chr(cp)) == flat
        for cp in cps
    )


def _choose_codepoints(found: dict, current: dict, own: dict) -> dict:
    """Одна буква на глиф. Правило строгое (три круга ревью Codex):
    меняется ТОЛЬКО то, что контур опровергает.
    1) прежнее значение, подтверждённое контуром (в том числе двойник:
       русская А при контуре A/А, Ё при Ё/Ë, «1» для ¹) или собственной
       Unicode-картой встроенного шрифта для этого глифа, остаётся (у
       системной версии гарнитуры двойника может не быть вовсе);
    2) многосимвольное печатное значение («1/2», «ffi») — сознательное
       раскрытие, остаётся; пустое и управляющие символы — мусор;
    3) для опровергнутых — собственная Unicode-карта встроенного шрифта
       среди двойников, затем тот же номер глифа среди двойников, затем
       письменность однозначных глифов, затем меньший код."""
    votes: dict = {}
    for cps, _same in found.values():
        if len(cps) == 1:
            s = _script(next(iter(cps)))
            votes[s] = votes.get(s, 0) + 1
    chosen = {}
    for cid, (cps, same) in found.items():
        old = current.get(cid)
        # Буква плюс управляющий разделитель («d» + NEL U+0085) — тоже
        # подтверждённое значение: NEL там разделяет слова (ревью Codex).
        core = "".join(ch for ch in old or "" if ch.isprintable())
        if old is not None and (
            _confirmed(old, cps) or _confirmed(old, own.get(cid, set()))
            or (len(old) > 1 and old.isprintable())
            or (core and core != old and _confirmed(core, cps))
        ):
            chosen[cid] = old
            continue
        hint = own.get(cid, set()) & cps
        if hint:
            chosen[cid] = chr(min(hint))
            continue
        if same:
            chosen[cid] = chr(min(same))
            continue
        ranked = sorted(cps, key=lambda cp: (-votes.get(_script(cp), 0), cp))
        chosen[cid] = chr(ranked[0])
    return chosen

def _tounicode_stream(mapping: dict) -> bytes:
    def utf16(text: str) -> str:
        return text.encode("utf-16-be").hex().upper()

    lines = [
        "/CIDInit /ProcSet findresource begin", "12 dict begin",
        "begincmap",
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) "
        "/Supplement 0 >> def",
        "/CMapName /Adobe-Identity-UCS def", "/CMapType 2 def",
        "1 begincodespacerange", "<0000> <FFFF>", "endcodespacerange",
    ]
    items = sorted(mapping.items())
    for start in range(0, len(items), 100):
        chunk = items[start:start + 100]
        lines.append(f"{len(chunk)} beginbfchar")
        lines += [f"<{cid:04X}> <{utf16(text)}>" for cid, text in chunk]
        lines.append("endbfchar")
    lines += ["endcmap", "CMapName currentdict /CMap defineresource pop",
              "end", "end"]
    return "\n".join(lines).encode("ascii")


def _read_tounicode(data: bytes) -> dict:
    from pdfminer.cmapdb import CMapParser, FileUnicodeMap
    umap = FileUnicodeMap()
    CMapParser(umap, io.BytesIO(data)).run()
    return dict(umap.cid2unichr)


def _iter_fonts(resources, seen: set):
    """Шрифты страницы и её форм (XObject), каждый объект — один раз."""
    if not resources:
        return
    resources = resources.get_object()
    fonts = resources.get("/Font")
    if fonts:
        for ref in fonts.get_object().values():
            font = ref.get_object()
            if id(font) not in seen:
                seen.add(id(font))
                yield font
    xobjects = resources.get("/XObject")
    if xobjects:
        for ref in xobjects.get_object().values():
            xobj = ref.get_object()
            if xobj.get("/Subtype") == "/Form" and id(xobj) not in seen:
                seen.add(id(xobj))
                yield from _iter_fonts(xobj.get("/Resources"), seen)


def _fix_type0_font(font, writer) -> int:
    """Чинит ToUnicode одного Type0/CIDFontType2; число исправленных букв."""
    from fontTools.ttLib import TTFont
    from pypdf.generic import NameObject, StreamObject
    if font.get("/Subtype") != "/Type0" or "/ToUnicode" not in font:
        return 0
    # Ключи ToUnicode — коды символов; CID они равны только при Identity.
    # Другая кодировка (CMap «код -> CID») переставила бы буквы.
    encoding = font.get("/Encoding")
    if hasattr(encoding, "get_object"):  # бывает косвенной ссылкой
        encoding = encoding.get_object()
    if str(encoding) not in ("/Identity-H", "/Identity-V"):
        return 0
    desc = font["/DescendantFonts"][0].get_object()
    if desc.get("/Subtype") != "/CIDFontType2":
        return 0
    file2 = desc.get("/FontDescriptor", {}).get_object().get("/FontFile2")
    if file2 is None:
        return 0
    current = _read_tounicode(font["/ToUnicode"].get_object().get_data())
    if not current:
        return 0
    c2g = desc.get("/CIDToGIDMap", "/Identity")
    c2g = c2g.get_object() if hasattr(c2g, "get_object") else c2g
    if c2g == "/Identity":
        gids = {cid: cid for cid in current}
    else:
        raw = c2g.get_data()
        gids = {cid: int.from_bytes(raw[2 * cid:2 * cid + 2], "big")
                for cid in current if 2 * cid + 2 <= len(raw)}
    key = _font_name_key(str(font.get("/BaseFont", "")))
    candidates = _system_font_index().get(key, [])
    if not candidates:
        return 0
    embedded = TTFont(io.BytesIO(file2.get_object().get_data()))
    best: dict = {}
    for file, number in candidates[:4]:
        try:
            system_font = TTFont(file, fontNumber=number)
            found = _resolve_glyphs(embedded, gids, system_font)
        except Exception:
            continue
        if len(found) > len(best):
            best = found
    if not best:
        return 0
    own: dict = {}
    if "cmap" in embedded:  # у подмножества шрифта своей карты обычно нет
        by_gid: dict = {}
        for cp, name in (embedded.getBestCmap() or {}).items():
            by_gid.setdefault(embedded.getGlyphID(name), set()).add(cp)
        # Управляющие коды в своей карте подмножества — такая же порча,
        # как в ToUnicode, а не подтверждение (ревью Codex).
        own = {
            cid: {cp for cp in by_gid[gid]
                  if cp >= 0x20 and not 0x7F <= cp < 0xA0}
            for cid, gid in gids.items() if gid in by_gid
        }
    chosen = _choose_codepoints(best, current, own)
    wrong = {cid: ch for cid, ch in chosen.items() if current.get(cid) != ch}
    # Несколько расхождений бывают и в исправном PDF (лигатуры, двойники):
    # чиним, только если карта неверна у заметной доли глифов.
    if len(wrong) < max(3, _GLYPH_FIX_MIN_SHARE * len(chosen)):
        return 0
    stream = StreamObject()
    stream.set_data(_tounicode_stream({**current, **wrong}))
    font[NameObject("/ToUnicode")] = writer._add_object(stream)
    return len(wrong)


def _pdf_glyph_fixed_copy(path: Path) -> tuple[Path, int] | None:
    """Копия PDF с картой шрифтов по контурам глифов или None."""
    if not _pdf_glyph_fix_needed(path):
        return None
    try:
        from pypdf import PdfWriter
        writer = PdfWriter(clone_from=str(path))
        fixed = 0
        seen: set = set()
        for page in writer.pages:
            for font in _iter_fonts(page.get("/Resources"), seen):
                try:
                    fixed += _fix_type0_font(font, writer)
                except Exception:
                    continue
        if not fixed:
            return None
        folder = Path(tempfile.mkdtemp(prefix="md-converters-pdf-"))
        out = folder / path.name
        try:
            with open(out, "wb") as handle:
                writer.write(handle)
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        return out, fixed
    except Exception:
        return None


def _run_looks_broken(run: str) -> bool:
    """Похож ли прогон символов на сломанное извлечение кириллицы."""
    if any(ch in _BROKEN_PUNCT or ch in _ALT_CTRL for ch in run):
        return True
    has_digit = any(ch.isdigit() for ch in run)
    if has_digit and any(ch in _ALT_LATIN for ch in run):
        return True
    has_lower = any("а" <= ch <= "я" or ch == "ё" for ch in run)
    return has_lower and any(ch in _BROKEN_ANY_ASCII for ch in run)


def _alt_font_evidence(line: str) -> tuple[int, float]:
    """(число длинных сломанных прогонов, доля живой кириллицы)."""
    runs = [
        match.group()
        for match in _BROKEN_RUN.finditer(line)
        if _run_looks_broken(match.group())
    ]
    if not runs:
        return 0, 1.0
    cyrillic = broken = 0
    for run in runs:
        for ch in run:
            if ch in _BROKEN_ANY_ASCII:
                broken += 1
            elif ch.isalpha():
                cyrillic += 1
    total = cyrillic + broken
    long_runs = sum(1 for run in runs if len(run) >= 3)
    share = cyrillic / total if total else 1.0
    return long_runs, share


def _alt_font_line_flags(lines: list[str]) -> list[bool]:
    """Помечает строки, набранные вторым (сносочным) шрифтом.

    Признак строгий: несколько длинных сломанных прогонов и почти
    полное отсутствие уцелевшей кириллицы. Короткие хвосты абзаца
    (одна-две буквы плюс мусор) добираются распространением на
    соседей, иначе они остались бы недоремонтированными.
    """
    evidence = [_alt_font_evidence(line) for line in lines]
    flags = [
        runs >= 2 and share < _ALT_MAX_CYRILLIC_SHARE
        for runs, share in evidence
    ]
    for _ in range(2):
        for index, (runs, share) in enumerate(evidence):
            if flags[index] or runs < 1:
                continue
            if share >= _ALT_MAX_CYRILLIC_SHARE:
                continue
            before = index > 0 and flags[index - 1]
            after = index + 1 < len(flags) and flags[index + 1]
            if before or after:
                flags[index] = True
    return flags


def _repair_alt_font_line(line: str) -> str:
    """Переводит строку второго шрифта, не трогая числа и ссылки."""
    parts = []
    last = 0
    for match in _BROKEN_RUN.finditer(line):
        run = match.group()
        parts.append(line[last:match.start()])
        last = match.end()
        has_letter = any(
            ch in _ALT_LATIN or ch in _ALT_CTRL for ch in run
        )
        covered = all(
            ch in _ALT_CYRILLIC_SRC
            for ch in run
            if ch in _BROKEN_ANY_ASCII
        )
        if run.isdigit() or not has_letter or not covered:
            parts.append(run)
            continue
        decoded = run.translate(_ALT_CYRILLIC_TABLE)
        parts.append(_ALT_HARD_SIGN.sub("ю", decoded))
    parts.append(line[last:])
    return "".join(parts)


# Пробел/конец строки после `:` или `;` означает настоящую пунктуацию, а
# не букву `к`/`л`: в перечислениях таких концовок сотни, и слепой
# перевод превращал «доверия;» в «доверял». Символы `<=>?@` наоборот —
# почти всегда буквы (`м`,`н`,`о`,`п`,`р`), их переводим как раньше.
_TRAIL_PUNCT = frozenset(":;")
_CLEAN_WORD = re.compile(r"[А-Яа-яЁё]{3,}")
# Знак, зажатый между строчными русскими буквами («уя7вимосте9»), —
# улика, что этот документ отдаёт им букву. В обычном тексте так не
# пишут, а число рядом с буквами («10кВт», «Ту154», сноска «атаки2»,
# «P=10кВт», «d<10мм») — пишут постоянно.
_LETTER_MARK = re.compile(r"(?<=[а-яё])[0-9<=>A-O](?=[а-яё])")
# Ведущее число: цифры, перед ними знак сравнения и, возможно, латинская
# буква-обозначение («=10кВт», «<10мм», «I=10мА»). Знак между русским
# словом и числом («Uном=220В») сюда сознательно не входит: в
# сломанных документах это обычный вид слова («о=8» = «они»), и такое
# расширение правила портило их ремонт.
_LEADING_NUMBER = re.compile(r"[A-O]?[<=>]*\d+")


def _letter_marks(text: str) -> frozenset[str]:
    """Знаки, которые документ доказанно ставит на место букв."""
    return frozenset(_LETTER_MARK.findall(text))


def _digits_are_numbers(word: str, letter_marks: frozenset[str]) -> bool:
    """Прогон из цифр и целой кириллицы, где цифры — числа, а не буквы.

    Такой прогон не улика сломанного шрифта: без этого десяток «10кВт»
    в обычном документе проходил порог, и ремонт делал из них «бакВт».
    Ведущее число — число, если хоть один его знак не доказан как
    буква («10кВт», «=10кВт», тогда как «1ыть» = «быть» в сломанном
    документе ремонтируется). Прочие цифры — числа, если ни одна не
    доказана («атаки2» со сноской); иначе прогон чинится как раньше.
    Концевые `:`/`;` — пунктуация («10кВт;»), как и в самом ремонте.
    """
    core = word.rstrip(":;")
    lead = _LEADING_NUMBER.match(core)
    lead = lead.group() if lead else ""
    marks = {ch for ch in core[len(lead):] if ch in _BROKEN_CYRILLIC_ASCII}
    if not all(ch.isdigit() for ch in marks):
        return False
    if lead and not set(lead) <= letter_marks:
        return True
    marks |= set(lead)
    return bool(marks) and not marks & letter_marks


def _clean_word_vocabulary(text: str) -> set[str]:
    """Слова документа, извлечённые без повреждений.

    Служит арбитром для концевых `:`/`;`: если буква-кандидат достраивает
    слово, которое в документе встречается целым, значит это всё-таки
    буква (например «материа;» -> «материал»), а не пунктуация.
    """
    vocab = set()
    for match in _CLEAN_WORD.finditer(text):
        start, end = match.span()
        left = text[start - 1] if start else " "
        right = text[end:end + 1] or " "
        if left in _BROKEN_CYRILLIC_ASCII:
            continue
        if right in _BROKEN_CYRILLIC_ASCII:
            continue
        vocab.add(match.group().lower())
    return vocab


def _split_trailing_punct(
    word: str, after: str, vocab: set[str]
) -> tuple[str, str]:
    """Отделяет концевой `:`/`;`, если это пунктуация, а не буква."""
    if len(word) < 2 or word[-1] not in _TRAIL_PUNCT:
        return word, ""
    if after not in ("", " "):
        return word, ""
    body = word[:-1].translate(_BROKEN_CYRILLIC_LOWER).lower()
    full = word.translate(_BROKEN_CYRILLIC_LOWER).lower()
    if full in vocab and body not in vocab:
        return word, ""
    return word[:-1], word[-1]


def _repair_main_font_line(
    line: str, vocab: set[str], letter_marks: frozenset[str]
) -> str:
    """Переводит строку основного шрифта документа."""
    parts = []
    start = 0
    for match in _BROKEN_CYRILLIC_SPAN.finditer(line):
        word = match.group()
        if not any(ch in _BROKEN_CYRILLIC_ASCII for ch in word):
            continue
        has_lower = any("а" <= ch <= "я" or ch == "ё" for ch in word)
        if has_lower and _digits_are_numbers(word, letter_marks):
            continue
        if not has_lower:
            # Ни одной уцелевшей строчной буквы: обычно это версия,
            # дата или аббревиатура. Чисто цифровой прогон не
            # переводим вовсе: «345» декодируется в частое «где», и
            # словарь ложно подтверждает порчу настоящих чисел
            # (значений подстановок, hex-констант). Прочее переводим,
            # только если результат встречается в документе целым.
            if word.isdigit():
                continue
            decoded = word.translate(_BROKEN_CYRILLIC_LOWER)
            if decoded.lower() not in vocab:
                continue
        left, right = match.span()
        word, tail = _split_trailing_punct(
            word, line[right:right + 1], vocab
        )
        parts.append(line[start:left])
        parts.append(word.translate(_BROKEN_CYRILLIC_LOWER) + tail)
        start = right
    parts.append(line[start:])
    repaired = "".join(parts).translate(_BROKEN_CYRILLIC_UPPER_CTRL)
    repaired = re.sub(r"(?<=[А-ЯЁ])\+(?=[А-ЯЁ])", "Ч", repaired)
    repaired = re.sub(r"(?<=[А-ЯЁ])/(?=\s|$)", "Я", repaired)
    return repaired


def _word_frequency(text: str) -> dict[str, int]:
    """Сколько раз каждое слово встречается в документе."""
    freq: dict[str, int] = {}
    for word in _ANY_WORD.findall(text):
        key = word.lower()
        freq[key] = freq.get(key, 0) + 1
    return freq


def _restore_alt_capitals(line: str, freq: dict[str, int]) -> str:
    """Возвращает заглавные второго шрифта, спрятанные в пунктуации.

    Улика для слова — частота: «азработка» встречается в документе
    реже, чем «Разработка», значит пробел перед ним был буквой, а не
    разделителем. Для аббревиатуры улика — она же целиком где-то в
    документе («Ф!"ЭК» -> «ФСТЭК»). Без улики символ остаётся
    пунктуацией: правило не должно угадывать.
    """

    def word(match: re.Match[str]) -> str:
        char, tail = match.group(1), match.group(2)
        upper = _ALT_UPPER_PUNCT[char]
        if freq.get((upper + tail).lower(), 0) <= freq.get(tail, 0):
            return match.group()
        # Пробел на месте буквы поглощает и разделитель слов, поэтому
        # после буквы или цифры его возвращаем, а после кавычки — нет.
        start = match.start()
        glued = char == " " and start and line[start - 1].isalnum()
        return (" " if glued else "") + upper + tail

    def abbr(match: re.Match[str]) -> str:
        token = match.group()
        if not any(ch in _ALT_UPPER_ABBR for ch in token):
            return token
        if not any("А" <= ch <= "Я" or ch == "Ё" for ch in token):
            return token
        decoded = token.translate(_ALT_ABBR_TABLE)
        if not freq.get(decoded.lower(), 0):
            return token
        return decoded

    return _ALT_CAP_ABBR.sub(abbr, _ALT_CAP_WORD.sub(word, line))


def _repair_pass(
    lines: list[str], alt_flags: list[bool], vocab: set[str],
    letter_marks: frozenset[str],
) -> str:
    """Один полный проход ремонта по строкам исходного текста."""
    return "\n".join(
        _repair_alt_font_line(line)
        if is_alt
        else _repair_main_font_line(line, vocab, letter_marks)
        for line, is_alt in zip(lines, alt_flags)
    )


def _repair_broken_cyrillic_pdf_text(text: str) -> str:
    """Восстанавливает систематически сломанную карту кириллицы в PDF.

    В некоторых ведомственных PDF строчные русские буквы извлекаются
    как ASCII `0`..`O`: байт символа равен cp1251-коду буквы минус B0.
    Ремонт включается только при множестве смешанных слов и заметной
    доле таких символов, поэтому версии, ГОСТы и обычный латинский текст
    не затрагиваются. Строки, набранные вторым шрифтом (сноски со
    сдвигом на четыре буквы), переводятся своей картой и в основной
    ремонт не попадают. Проходов два: восстановленные первым проходом
    слова расширяют словарь-арбитр, и прогоны без уцелевшей кириллицы
    получают подтверждение, которого в сыром тексте не было.
    """
    spans = 0
    bad_chars = 0
    cyrillic_chars = sum(
        ("А" <= ch <= "я") or ch in "Ёё" for ch in text
    )
    letter_marks = _letter_marks(text)
    for match in _BROKEN_CYRILLIC_SPAN.finditer(text):
        word = match.group()
        if not any("а" <= ch <= "я" or ch == "ё" for ch in word):
            continue
        if _digits_are_numbers(word, letter_marks):
            continue
        bad = sum(ch in _BROKEN_CYRILLIC_ASCII for ch in word)
        if bad:
            spans += 1
            bad_chars += bad
    if spans < 10:
        return text
    # Порог плотности 3%: настоящий сломанный шрифт даёт >=7% даже на
    # коротких фрагментах (буквы а-п уходят в ASCII массово; реальный
    # документ — 11.5%), а OCR-шум скана — около 1% (ГОСТ Р 34.11-2012
    # проходил прежний порог 1% впритык, и ремонт портил hex-константы).
    if bad_chars * 100 < max(cyrillic_chars, 1) * 3:
        return text

    lines = text.split("\n")
    alt_flags = _alt_font_line_flags(lines)
    vocab = _clean_word_vocabulary(text)
    repaired = _repair_pass(lines, alt_flags, vocab, letter_marks)
    # Второй проход. Слова, восстановленные первым проходом, — тоже
    # улики: прогон без единой уцелевшей буквы (`<>4C;59`) остаётся
    # без подтверждения, пока то же слово где-то в документе не
    # починится по уцелевшей букве (`м>4C;59`). Перевод делается
    # заново из ОРИГИНАЛА, поэтому карта заведомо не применяется
    # дважды. Проходов ровно два: словарь насыщается за один раунд,
    # третий проход замерен как побайтово тот же вывод. Не делать
    # неограниченным циклом — это только расширяло бы шлюз.
    grown = vocab | _clean_word_vocabulary(repaired)
    if grown != vocab:
        repaired = _repair_pass(lines, alt_flags, grown, letter_marks)
    # Заглавные второго шрифта попадают в печатную пунктуацию, поэтому
    # достаются отдельным шагом и только по уликам готового текста.
    if any(alt_flags):
        freq = _word_frequency(repaired)
        repaired = "\n".join(
            _restore_alt_capitals(line, freq) if is_alt else line
            for line, is_alt in zip(repaired.split("\n"), alt_flags)
        )
    return repaired


def _pdf_text_layer_diagnose(
    text: str, page_count: int | None
) -> str | None:
    """'present' | 'absent' | None (неизвестно).

    None возвращается, если:
    - не PDF (page_count is None) — диагностика не выполняется;
    - PDF без страниц — нет данных.
    Иначе сравнивает печатные символы в результате MarkItDown с порогом
    pages * _PDF_MIN_CHARS_PER_PAGE.
    """
    if not page_count:
        return None
    printable = sum(1 for ch in text if ch.isprintable() and not ch.isspace())
    threshold = page_count * _PDF_MIN_CHARS_PER_PAGE
    if printable < threshold:
        return "absent"
    return "present"


# --------------------------------------------------------------------------
# PDF-таблицы через pdfplumber (по геометрии, а не по координатам слов)
# --------------------------------------------------------------------------

# Только стратегия по линиям/краям заливок (она же ловит безбордюрные
# таблицы с фоновой заливкой — через края прямоугольников). Стратегию по
# тексту (кластеризация слов) НЕ используем: на плотно-расставленном коде/
# SQL и многоколоночной прозе она порождает фейковые мега-«таблицы» и
# крошит текст. Настоящие таблицы в PDF почти всегда разлинованы/с заливкой.
_PDF_TABLE_STRATEGIES = (
    {"vertical_strategy": "lines", "horizontal_strategy": "lines"},
)
# Ячейка длиннее — это, скорее всего, проза, а не табличные данные.
_PDF_LONG_CELL = 60


class _PdfResult:
    """Лёгкая замена результата MarkItDown для PDF-пути с таблицами:
    тот же интерфейс (.text_content/.title), плюс число таблиц."""

    def __init__(self, text_content: str, pdf_tables: int) -> None:
        self.text_content = text_content
        self.title = None
        self.pdf_tables = pdf_tables


def _pdf_cell(value) -> str:
    if value is None:
        return ""
    return str(value).replace("\n", " ").strip()


def _row_populated(row) -> int:
    return sum(1 for c in row if c is not None and str(c).strip())


def _row_text(row) -> str:
    """Текст строки как ПРОЗА (для блоков-склеек, не GFM-ячеек):
    сохраняем внутренние переносы строк ячейки — иначе многострочный
    абзац/заголовок, попавший в таблицу одной ячейкой, схлопнется в
    «простыню» (регрессия)."""
    cells = [str(c).strip() for c in row
             if c is not None and str(c).strip()]
    return "\n".join(cells)


def _drop_empty_columns(rows: list) -> list:
    """Убирает столбцы, пустые во всех строках (артефакт безбордюрных
    таблиц, где заливка добавляет лишнюю колонку)."""
    if not rows:
        return rows
    width = max(len(r) for r in rows)
    keep = [
        col for col in range(width)
        if any(col < len(r) and r[col] is not None
               and str(r[col]).strip() for r in rows)
    ]
    if len(keep) == width:
        return rows
    return [[r[c] if c < len(r) else None for c in keep] for r in rows]


def _looks_like_table(rows: list) -> bool:
    """Отсекает прозу, обёрнутую pdfplumber в «таблицу»: нужно ≥2 колонок,
    ≥2 строк с 2+ заполненными ячейками и не сплошной длинный текст."""
    if not rows or max(len(r) for r in rows) < 2:
        return False
    if sum(1 for r in rows if _row_populated(r) >= 2) < 2:
        return False
    cells = [str(c) for r in rows for c in r
             if c is not None and str(c).strip()]
    if not cells:
        return False
    longish = sum(1 for c in cells if len(c.strip()) > _PDF_LONG_CELL)
    return longish / len(cells) <= 0.5


def _segment_table_rows(rows: list) -> list:
    """Делит «сырые» строки на блоки по порядку чтения: ("table", rows)
    для строк с 2+ ячейками и ("text", str) для строк-склеек (заголовки
    над/под таблицей и между разделами, прилипшие из-за заливки)."""
    blocks: list = []
    current: list = []
    for row in rows:
        if _row_populated(row) >= 2:
            current.append(row)
            continue
        if current:
            blocks.append(("table", current))
            current = []
        text = _row_text(row)
        if text:
            blocks.append(("text", text))
    if current:
        blocks.append(("table", current))
    return blocks


def _table_to_gfm(rows: list) -> str:
    """Строки -> GitHub-flavored Markdown. Экранирует `|`, схлопывает
    переносы, дополняет рваные строки. Без pandas/tabulate — те не
    экранируют `|` и тянут лишние зависимости."""
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    norm = []
    for row in rows:
        cells = [_pdf_cell(c).replace("|", "\\|") for c in row]
        cells += [""] * (width - len(cells))
        norm.append(cells)
    out = ["| " + " | ".join(norm[0]) + " |",
           "| " + " | ".join("---" for _ in norm[0]) + " |"]
    out += ["| " + " | ".join(r) + " |" for r in norm[1:]]
    return "\n".join(out)


# Литеральный текст, который Markdown прочёл бы как HTML: `<`/`>` и `&`
# перед именем сущности (написанное в документе «&lt;» должно остаться
# «&lt;», а не стать «<»). Просмотрщик покажет исходные символы.
_ENTITY_LIKE = re.compile(r"&(?=#?[0-9A-Za-z]+;)")


def _escape_html_text(value: str) -> str:
    value = _ENTITY_LIKE.sub("&amp;", value)
    return value.replace("<", "&lt;").replace(">", "&gt;")


# Ячейка — литеральный текст, но без обратных кавычек-кода её
# содержимое разбирается как Markdown: «`[x](y)`» стал бы ссылкой,
# «`a*b*`» — курсивом без звёздочек. Поэтому литералом становится вся
# встроенная разметка: ` * _ ~ — через `\`, скобки — сущностями
# (`\[` санитизация ссылок приняла бы за начало ссылки и испортила).
# `\` перед ASCII-пунктуацией (кроме нашей `\|`) удваивается, иначе он
# экранировал бы следующий знак, а сам пропал.
_CELL_BACKSLASH_RE = re.compile(r"\\(?=[!-/:-@\[-`{-~])(?!\|)")
_CELL_MARKUP_RE = re.compile(r"[`*_~\[\]]")
_CELL_MARKUP = {"[": "&#91;", "]": "&#93;"}


def _escape_table_cell_text(line: str) -> str:
    line = _escape_html_text(line)
    line = _CELL_BACKSLASH_RE.sub(r"\\\\", line)
    return _CELL_MARKUP_RE.sub(
        lambda m: _CELL_MARKUP.get(m.group(), "\\" + m.group()), line)


def _escape_table_rows(text: str) -> str:
    """Экранирует HTML-символы и разметку в строках GFM-таблиц.

    Ячейка PDF — литеральный текст: «<script>x</script>» санитизация
    вырезала целиком, а «List<T>» просмотрщик рендерил как «List».
    Обратные кавычки — тоже литерал: «`List<T>`» без экранирования
    становился кодом, а в коде сущности не раскрываются, и было видно
    «List&lt;T&gt;»; а раз кода больше нет, литералом становится и
    прочая встроенная разметка. Вызывается ПОСЛЕ ремонта кириллицы: в
    сломанном шрифте «<» и «>» — буквы «м» и «о», и раннее
    экранирование испортило бы их ремонт.
    """
    return "\n".join(
        _escape_table_cell_text(ln) if _GFM_ROW_RE.match(ln) else ln
        for ln in text.split("\n")
    )


def _crop_text(page, top0: float, top1: float) -> str:
    """Текст полосы страницы [top0; top1) — то, что вне таблицы. Так
    содержимое таблицы не дублируется прозой."""
    if top1 - top0 < 2:
        return ""
    # Координаты клампятся к РЕАЛЬНОМУ bbox страницы: у сканов он
    # бывает смещён ((-0.05, -0.2, 594.95, 841.8) у ГОСТ Р 34.11), и
    # crop от (0, ..., page.width) вылетал за край на сотые пункта —
    # pdfplumber поднимал ValueError, except глотал его, и весь текст
    # вне принятых таблиц молча пропадал.
    px0, ptop, px1, pbottom = page.bbox
    top0 = max(ptop, top0)
    top1 = min(pbottom, top1)
    if top1 - top0 < 2:
        return ""
    try:
        crop = page.crop((px0, top0, px1, top1))
        return (crop.extract_text() or "").strip()
    except Exception:
        return ""


def _ranges_overlap(a0: float, a1: float, b0: float, b1: float) -> bool:
    return a0 < b1 and b0 < a1


def _outside_tables(page, boxes: list):
    """Страница без символов, попавших в ячейки принятых таблиц.

    Символ относится к ячейке по своей середине — тем же правилом
    pdfplumber раскладывает символы по ячейкам. Поэтому ни один символ
    не попадает и в таблицу, и в текст, а текст сбоку от таблицы (на её
    высоте, слева или справа) остаётся в полосах `_band_text`. Берутся
    именно ячейки, а не bbox таблицы: у ступенчатой таблицы в bbox есть
    место без ячеек, и подпись там не попадала ни в таблицу, ни в
    текст."""
    def keep(obj) -> bool:
        if obj.get("object_type") != "char":
            return True
        cx = (obj["x0"] + obj["x1"]) / 2
        cy = (obj["top"] + obj["bottom"]) / 2
        return not any(b[0] <= cx < b[2] and b[1] <= cy < b[3]
                       for b in boxes)
    return page.filter(keep)


def _line_middles(page) -> dict:
    """id символа → середина высоты его строки.

    Строки собираются так же, как у `extract_text`: по `top` с допуском
    3 пт. Полосе строка достаётся целиком: по середине символа части
    строки разного кегля на общей базовой линии («LIMIT» 11 пт и «24
    mg» 10 пт) попадали в разные полосы, и таблица разрывала строку."""
    mids: dict = {}
    for line in pdfplumber.utils.cluster_objects(page.chars, "top", 3):
        mid = (min(ch["top"] for ch in line)
               + max(ch["bottom"] for ch in line)) / 2
        for ch in line:
            mids[id(ch)] = mid
    return mids


def _band_text(page, top0: float, top1: float, mids: dict) -> str:
    """Текст полосы [top0; top1): строка входит в полосу по середине
    своей высоты (`_line_middles`). Полосы стыкуются у верхних краёв
    таблиц, и строка, задевающая стык (подпись сбоку у верхней линии
    сетки), иначе вошла бы в обе соседние полосы."""
    def inside(obj) -> bool:
        if obj.get("object_type") != "char":
            return True
        mid = mids.get(id(obj))
        if mid is None:
            mid = (obj["top"] + obj["bottom"]) / 2
        return top0 <= mid < top1
    return _crop_text(page.filter(inside), top0, top1)


def _region_to_blocks(rows: list) -> list:
    """Сегментирует строки региона-таблицы в блоки ("table", rows) /
    ("text", str): псевдо-таблицы из прозы демотятся в текст."""
    out: list = []
    for kind, block in _segment_table_rows(rows):
        if kind == "text":
            out.append(("text", block))
            continue
        block = _drop_empty_columns(block)
        if _looks_like_table(block):
            out.append(("table", block))
        else:
            joined = "\n".join(_row_text(r) for r in block if _row_text(r))
            if joined:
                out.append(("text", joined))
    return out


def _page_blocks(page) -> list:
    """Упорядоченные блоки страницы: ("text", str) / ("table", rows).
    Если настоящих таблиц нет — весь текст страницы одним блоком."""
    regions = []
    for settings in _PDF_TABLE_STRATEGIES:
        try:
            found = page.find_tables(settings)
        except Exception:
            found = []
        for tbl in found:
            try:
                rows = tbl.extract()
            except Exception:
                continue
            has_table = any(
                _looks_like_table(_drop_empty_columns(block))
                for kind, block in _segment_table_rows(rows)
                if kind == "table"
            )
            if has_table:
                regions.append((tbl.bbox, rows, tbl.cells))
        if regions:
            break

    if not regions:
        text = (page.extract_text() or "").strip()
        return [("text", text)] if text else []

    regions.sort(key=lambda r: r[0][1])
    cursor = 0.0
    processed: list = []  # bbox уже выведенных регионов
    emitted: list = []
    cells: list = []  # ячейки выведенных регионов
    for bbox, rows, region_cells in regions:
        x0, top, x1, bottom = bbox[0], bbox[1], bbox[2], bbox[3]
        if top < cursor - 1:  # перекрытие по вертикали с предыдущим
            # Вложение/дубль (пересечение и по X) — пропускаем; таблицы
            # рядом по горизонтали (side-by-side) выводим (M-PDF-02).
            nested = any(
                _ranges_overlap(top, bottom, b[1], b[3])
                and _ranges_overlap(x0, x1, b[0], b[2])
                for b in processed
            )
            if nested:
                continue
        else:
            cursor = max(cursor, bottom)
        processed.append(bbox)
        emitted.append((bbox, rows))
        cells.extend(region_cells)

    # Полосы текста режутся со страницы БЕЗ символов таблиц, и каждая
    # идёт от верха предыдущей таблицы, а не от её низа: полоса на всю
    # ширину страницы между таблицами теряла текст сбоку от таблицы
    # (подпись справа, пометка слева), а символы самих таблиц в неё
    # теперь не попадают и не дублируются.
    outside = _outside_tables(page, cells)
    mids = _line_middles(outside)
    blocks: list = []
    # Внешние края полос открыты: страницу ограничивает её настоящий
    # bbox (`_crop_text`), а не 0 и page.height — при смещённом
    # MediaBox ([0 -100 595 742]) низ страницы 942 при высоте 842, и
    # подпись у нижнего края терялась.
    cursor = float("-inf")
    for bbox, rows in emitted:
        above = _band_text(outside, cursor, bbox[1], mids)
        if above:
            blocks.append(("text", above))
        blocks.extend(_region_to_blocks(rows))
        cursor = max(cursor, bbox[1])
    below = _band_text(outside, cursor, float("inf"), mids)
    if below:
        blocks.append(("text", below))
    return blocks


def _join_continued_tables(blocks: list) -> list:
    """Склеивает таблицы, перенесённые на следующую страницу: соседние
    table-блоки с одинаковым числом колонок, где продолжение повторяет
    строку-заголовок (типично для экспорта из Word/PowerPoint)."""
    merged: list = []
    for kind, content in blocks:
        if (kind == "table" and content and merged
                and merged[-1][0] == "table" and merged[-1][1]):
            prev = merged[-1][1]
            same_cols = (max(len(r) for r in prev) ==
                         max(len(r) for r in content))
            header_repeat = (
                same_cols and content and prev and
                [_pdf_cell(c) for c in content[0]] ==
                [_pdf_cell(c) for c in prev[0]]
            )
            if header_repeat:
                prev.extend(content[1:])
                continue
        merged.append((kind, list(content) if kind == "table" else content))
    return merged


# Строка-номер страницы (только цифры) и ложный ATX-заголовок.
_PDF_PAGE_NUM_RE = re.compile(r"^\s*\d{1,4}\s*$")
_PDF_ATX_RE = re.compile(r"^\s*#{1,6}(?:\s|$)")

# Сколько первых и последних строк страницы составляют её верхнюю и
# нижнюю зону: там стоят колонтитулы и номера страниц. Три строки —
# запас на колонтитул из нескольких строк (название, организация).
_PDF_EDGE_LINES = 3

# --- распознавание строк кода/команд/конфигов для обёртки в ``` ---
_FENCE = "```"
_CODE_SQL_RE = re.compile(
    r"^(CREATE|ALTER|DROP|SELECT|INSERT|UPDATE|DELETE|GRANT|REVOKE|SET|MAC|"
    r"WITH|TRUNCATE|CONNECTION|PUBLICATION|SUBSCRIPTION)\b")
# CLI-вызов: команда (нижний регистр) + флаг -x / плейсхолдер <...> / путь.
_CODE_CLI_RE = re.compile(r"^[a-z][a-z0-9._-]+\s+(?:-{1,2}[a-z]|<|/|\S+\s+-)")
_GFM_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
_CYR_RE = re.compile(r"[А-Яа-яЁё]")
_LAT_RE = re.compile(r"[A-Za-z]")
_CODE_STARTS = ("$", "{", "|-", "sudo ", "su ", "UUID=", "deb ", "./", "../")
_CODE_PUNCT_RE = re.compile(r"[=;{}()<>$\\|/]|--|::")
_BARE_URL_RE = re.compile(r"^https?://\S+$")


def _has_code_marker(s: str) -> bool:
    return bool(_CODE_SQL_RE.match(s) or s.startswith(_CODE_STARTS)
                or s.endswith("\\") or _CODE_CLI_RE.match(s))


def _is_weak_code_line(line: str) -> bool:
    """Латинице-доминантная строка БЕЗ явных маркеров кода — вероятно
    термин/название (Python 3.12, Nginx, Docker, MIT) или одиночный URL.
    Одиночный такой «прогон» не фенсим (FP), но внутри блока кода он
    остаётся (проверка применяется лишь к прогону из 1 строки)."""
    s = line.strip()
    if _has_code_marker(s):
        return False
    if _BARE_URL_RE.match(s):
        return True
    if _CODE_PUNCT_RE.search(s):
        return False
    return len(s.split()) <= 2


def _escape_stray_heading(line: str) -> str:
    """В PDF нет настоящих ATX-заголовков: '# ...' — это литеральный текст
    (комментарий конфига, путь и т.п.), иначе Markdown рендерит его как
    заголовок. Экранируем ведущую решётку. Строки таблиц (`|`) не трогаем."""
    if line.lstrip().startswith("|"):
        return line
    if _PDF_ATX_RE.match(line):
        stripped = line.lstrip()
        indent = line[:len(line) - len(stripped)]
        return f"{indent}\\{stripped}"
    return line


def _classify_code_line(line: str) -> str:
    """code | prose | neutral | blank | gfm. Русская проза — кириллице-
    доминантна; код — латиница/команды/SQL/$VAR/{<...>}/продолжение `\\`."""
    s = line.strip()
    if not s:
        return "blank"
    if _GFM_ROW_RE.match(s) or "│" in s or "┃" in s:
        return "gfm"  # настоящая таблица или псевдографика — граница
    cyr = len(_CYR_RE.findall(s))
    lat = len(_LAT_RE.findall(s))
    if cyr == 0 and lat == 0:
        return "neutral"  # только пунктуация/цифры (часть блока кода)
    if (_CODE_SQL_RE.match(s) or s.startswith(_CODE_STARTS)
            or s.endswith("\\") or _CODE_CLI_RE.match(s)):
        return "code"
    if lat > cyr and lat >= 2:
        return "code"  # латинице-доминантная строка
    return "prose"


def _fence_code_blocks(text: str) -> str:
    """Оборачивает прогоны строк-кода в ```. Код в этих документах
    построчно перемешан с прозой, поэтому фенсы часто короткие. Настоящие
    таблицы (`| ... |`) и псевдографику не трогаем."""
    out: list[str] = []
    run: list[str] = []
    pending: list[str] = []

    def flush() -> None:
        if not run:
            return
        nonblank = [r for r in run if r.strip()]
        # Одиночная слабая строка (термин/URL без маркеров) — не фенсим.
        if len(nonblank) == 1 and _is_weak_code_line(nonblank[0]):
            out.extend(run)
        else:
            out.append(_FENCE)
            out.extend(run)
            out.append(_FENCE)
        run.clear()

    for ln in text.split("\n"):
        cl = _classify_code_line(ln)
        if cl == "code":
            if pending:
                run.extend(pending)
                pending.clear()
            run.append(ln)
        elif cl == "neutral":
            if run:
                if pending:
                    run.extend(pending)
                    pending.clear()
                run.append(ln)
            else:
                out.append(ln)
        elif cl == "blank":
            if run:
                pending.append(ln)  # одиночный пробел внутри блока кода
            else:
                out.append(ln)
        elif cl == "prose" and run and ln.lstrip().startswith("#"):
            # Русскоязычный комментарий внутри блока кода — продолжение,
            # не разрываем фенс (FN-фикс L-CF-03).
            if pending:
                run.extend(pending)
                pending.clear()
            run.append(ln)
        else:  # prose | gfm — граница блока
            flush()
            if pending:
                out.extend(pending)
                pending.clear()
            out.append(ln)
    flush()
    out.extend(pending)
    return "\n".join(out)


def _furniture_marks(pages: list, page_count: int) -> list:
    """Для каждой страницы — индексы строк-колонтитулов и номеров.

    `pages` — строки каждой страницы по порядку чтения; None — не
    строка текста (таблица): место в зоне занимает, но не режется.

    Колонтитул — короткая строка в верхней или нижней зоне страницы
    (`_PDF_EDGE_LINES` строк), повторённая в той же зоне на РАЗНЫХ
    страницах. Прежнее правило считало повторы по всему тексту, и
    частые строки содержания («ANSWER: B» ×15 в тесте, «Практическое
    занятие:» ×10 в тематическом плане) уходили как колонтитул.
    Режется только вхождение в зоне: та же строка в теле остаётся.

    Номер страницы — голое число в той же зоне, идущее в ногу со
    страницами: «значение минус индекс страницы» одинаково на многих
    страницах. Прежде найденный колонтитул разрешал срезать ЛЮБОЕ
    отдельное число — пропадали номера строк таблицы и год на титуле.
    Постоянный сдвиг допускает нумерацию не с первой страницы (у ГОСТ
    арабские номера начинаются с пятой) и выдержку с номерами от 40.
    Перечень 1..N в теле страницы в зону не попадает, а на стыке
    страниц его конец внизу и начало вверху — в разных зонах (так и
    пункт «1» в начале первой страницы не путается с номерами внизу).
    На странице режется только крайнее число группы: строка таблицы
    «5» прямо над номером «5» остаётся.

    Порог для обоих — max(5, page_count // 2) страниц, то есть НЕ
    МЕНЬШЕ пяти: на 3-4-страничных PDF колонтитул и номера остаются —
    на коротком документе легко срезать легитимный повтор, и
    осторожность важнее полноты."""
    threshold = max(5, page_count // 2)
    groups: dict[tuple, list] = {}
    for p, lines in enumerate(pages):
        filled = [i for i, ln in enumerate(lines)
                  if ln is None or ln.strip()]
        bottom = len(filled) - _PDF_EDGE_LINES
        for pos, i in enumerate(filled):
            ln = lines[i]
            if ln is None or ln.lstrip().startswith("|"):
                continue
            if _PDF_EDGE_LINES <= pos < bottom:
                continue  # середина страницы — не колонтитул
            s = ln.strip()
            # На короткой странице зоны перекрываются; строка относится
            # к ближнему краю, иначе номер внизу считался бы и верхним.
            zone = "top" if pos <= len(filled) - 1 - pos else "bottom"
            if _PDF_PAGE_NUM_RE.match(s):
                groups.setdefault((zone, "page", int(s) - p),
                                  []).append((p, i))
            # Строка из одной пунктуации («}» из примеров кода) — не
            # колонтитул: настоящий колонтитул (номер документа,
            # версия) всегда содержит буквы или цифры (Р 71207-2024).
            if len(s) <= 60 and re.search(r"\w", s):
                groups.setdefault((zone, "line", s), []).append((p, i))
    marks: list = [set() for _ in pages]
    for (zone, kind, _), found in groups.items():
        if len({p for p, _ in found}) < threshold:
            continue
        if kind == "page":
            # Крайнее число зоны: сверху первое, снизу последнее.
            found = list({p: i for p, i in (
                reversed(found) if zone == "top" else found)}.items())
        for p, i in found:
            marks[p].add(i)
    return marks


def _strip_pdf_furniture(pages: list, page_count: int) -> list:
    """Страницы (списки строк) без колонтитулов и номеров страниц."""
    marks = _furniture_marks(pages, page_count)
    return [[ln for i, ln in enumerate(lines) if i not in drop]
            for lines, drop in zip(pages, marks)]


def _strip_block_furniture(pages: list, page_count: int) -> list:
    """Колонтитулы на pdfplumber-пути: чистка идёт по блокам каждой
    страницы ДО склейки абзацев и таблиц, пока границы страниц ещё
    известны. Возвращает плоский список блоков документа.

    Опустевший текстовый блок остаётся пустым, а не исчезает: так
    переносная таблица склеивается (или нет) так же, как до чистки."""
    page_lines: list = []
    page_refs: list = []
    for blocks in pages:
        lines: list = []
        refs: list = []
        for b, (kind, content) in enumerate(blocks):
            if kind == "table":
                lines.append(None)
                refs.append((b, -1))
                continue
            for j, ln in enumerate(content.split("\n")):
                lines.append(ln)
                refs.append((b, j))
        page_lines.append(lines)
        page_refs.append(refs)
    marks = _furniture_marks(page_lines, page_count)
    out: list = []
    for blocks, refs, drop in zip(pages, page_refs, marks):
        gone = {refs[i] for i in drop}
        for b, (kind, content) in enumerate(blocks):
            if kind == "text" and gone:
                content = "\n".join(
                    ln for j, ln in enumerate(content.split("\n"))
                    if (b, j) not in gone
                )
            out.append((kind, content))
    return out


def _pdf_page_texts(path: Path) -> list | None:
    """Текст каждой страницы через pdfplumber — тем же вызовом
    `extract_text`, которым MarkItDown 0.1.x извлекает обычные
    (не похожие на форму) страницы."""
    if pdfplumber is None:
        return None
    try:
        texts = []
        with pdfplumber.open(str(path)) as pdf:
            for page in pdf.pages:
                texts.append((page.extract_text() or "").strip())
                page.close()
        return texts
    except Exception:
        return None


def _form_page_segments(text: str, start: int, end: int,
                        missing: list, texts: list) -> list:
    """Границы страниц-форм `missing` в промежутке text[start:end]
    вывода MarkItDown: список (начало, конец, страница).

    MarkItDown склеивает страницы пустой строкой, но пустые строки
    бывают и внутри формы (рабочая тетрадь: 5-8 кусков на две
    страницы), поэтому счёт кусков ничего не даёт. Страница начинается
    с куска, первая строка которого совпадает с первой строкой её
    текста pdfplumber; страницы ищутся по порядку. Если какая-то не
    нашлась или промежуток начинается не с первой из них, границы
    неизвестны — промежуток остаётся как есть: лишний колонтитул
    честнее потерянного текста."""
    pieces = []
    pos = start
    for piece in text[start:end].split("\n\n"):
        if piece.strip():
            head = piece.strip().split("\n", 1)[0].strip()
            pieces.append((pos, pos + len(piece), head))
        pos += len(piece) + 2
    firsts: list = []
    k = 0
    for q in missing:
        head = texts[q].split("\n", 1)[0].strip()
        while k < len(pieces) and pieces[k][2] != head:
            k += 1
        if k == len(pieces):
            return []
        firsts.append(k)
        k += 1
    if firsts[0] != 0:
        return []
    bounds = firsts + [len(pieces)]
    return [(pieces[bounds[n]][0], pieces[bounds[n + 1] - 1][1], q)
            for n, q in enumerate(missing)]


def _strip_markitdown_furniture(text: str, path: Path) -> str:
    """Колонтитулы и номера страниц в тексте фолбэка MarkItDown
    (многостраничного, от трёх страниц).

    Чистке нужны границы страниц. Если MarkItDown шёл через pdfminer,
    страницы разделены `\\f` (в выводе MarkItDown для 8-страничного PDF
    их 7 — число страниц берётся из самого PDF, а не по счёту `\\f`).
    Иначе он склеивает текст страниц пустой строкой и границы теряет;
    тогда текст каждой страницы (pdfplumber) ищется в выводе дословно,
    по порядку и по границам строк. Однострочную страницу ищем только
    вплотную к предыдущей — короткая строка легко найдётся и в чужом
    месте.

    Страницу-форму (MarkItDown выводит её таблицей) так не найти — её
    границы ищет `_form_page_segments`."""
    if "\f" in text:
        pages = [pg.split("\n") for pg in text.split("\f")]
        page_count = _pdf_page_count(path) or len(pages)
        if page_count < 3:
            return text
        pages = _strip_pdf_furniture(pages, page_count)
        return "\f".join("\n".join(pg) for pg in pages)
    texts = _pdf_page_texts(path)
    if not texts or len(texts) < 3:
        return text
    page_count = len(texts)
    spans = []
    cursor = 0
    for p, chunk in enumerate(texts):
        if not chunk:
            continue
        pos = text.find(chunk, cursor)
        end = pos + len(chunk)
        if pos < 0 or not ((pos == 0 or text[pos - 1] == "\n")
                           and (end == len(text) or text[end] == "\n")):
            continue
        if "\n" not in chunk and text[cursor:pos].strip():
            continue
        spans.append((p, pos, end))
        cursor = end
    segs = []
    prev_p, prev_end = -1, 0
    for p, pos, end in spans + [(len(texts), len(text), len(text))]:
        missing = [q for q in range(prev_p + 1, p) if texts[q]]
        if missing:
            segs += _form_page_segments(text, prev_end, pos, missing,
                                        texts)
        if p < len(texts):
            segs.append((pos, end, p))
        prev_p, prev_end = p, end
    pages = [[] for _ in texts]
    for pos, end, p in segs:
        pages[p] = text[pos:end].split("\n")
    pages = _strip_pdf_furniture(pages, page_count)
    out = []
    prev = 0
    for pos, end, p in segs:
        out += [text[prev:pos], "\n".join(pages[p])]
        prev = end
    out.append(text[prev:])
    return "".join(out)


def _clean_pdf_text(text: str, page_count: int) -> str:
    """Чистит типичный мусор PDF-текста и улучшает разметку:
    1) сквозные колонтитулы и страничные номера (многостраничные),
       если страницы разделены `_PDF_PAGE_BREAK`; pdfplumber-путь
       чистит их раньше, по блокам страниц (`_strip_block_furniture`);
    2) обёртка прогонов кода/команд/конфигов в ``` (плейсхолдеры `<...>`
       и спецсимволы рендерятся буквально);
    3) экранирование ложных `#`-заголовков ВНЕ код-блоков."""
    pages = [pg.split("\n") for pg in text.split(_PDF_PAGE_BREAK)]
    if page_count >= 3 and len(pages) > 1:
        pages = _strip_pdf_furniture(pages, page_count)
    text = _fence_code_blocks("\n".join("\n".join(pg) for pg in pages))
    out: list[str] = []
    in_fence = False
    for ln in text.split("\n"):
        if ln.strip() == _FENCE:
            in_fence = not in_fence
            out.append(ln)
        else:
            out.append(ln if in_fence else _escape_stray_heading(ln))
    return "\n".join(out)


_LIST_ITEM_RE = re.compile(
    r"^\s*(?:[а-яёa-z]\)|\d+[.)]|[-–—•*])\s"
)


def _split_list_items(text: str) -> str:
    """Ставит границу абзаца перед каждым пунктом перечисления."""
    out: list[str] = []
    for i, ln in enumerate(text.split("\n")):
        if i and ln.strip() and _LIST_ITEM_RE.match(ln):
            out.append("")
        out.append(ln)
    return "\n".join(out)


def _merge_text_blocks(blocks: list) -> list:
    """Склеивает соседние текстовые блоки в один абзац.

    `_crop_text` отдаёт полосу между таблицами одним блоком (несколько
    строк через `\\n` — это уже один абзац с мягкими переносами), но
    проза из табличных регионов приходит ПОСТРОЧНО, блок на строку. А
    `parts` склеиваются через `\\n\\n`, поэтому каждая такая строка
    становилась отдельным абзацем Markdown, и связный текст рассыпался
    на обрывки по 5 слов. Склейка приводит оба источника к одному
    поведению; таблицы остаются границами абзацев.

    Исключение — пункты перечислений («и) …», «1) …», «– …»). Мягкий
    перенос Markdown схлопывается в пробел, поэтому склейка пунктов в
    один абзац слила бы их в сплошную строку; такой пункт начинает
    новый абзац. Перенос ВНУТРИ пункта остаётся мягким. Правило
    применяется и к строкам внутри блока — иначе полоса `_crop_text`
    вела бы себя иначе, чем построчные блоки."""
    merged: list = []
    for kind, content in blocks:
        if kind == "text" and merged and merged[-1][0] == "text":
            prev = merged[-1][1]
            if prev and content:
                merged[-1] = ("text", f"{prev}\n{content}")
            elif content:
                merged[-1] = ("text", content)
            continue
        merged.append((kind, content))
    return [(kind, _split_list_items(content)) if kind == "text"
            else (kind, content) for kind, content in merged]


def _pdf_tables_result(path: Path):
    """PDF -> _PdfResult с Markdown-таблицами, либо None (pdfplumber нет,
    документ без таблиц, или ничего не извлеклось — тогда вызывающий код
    откатывается на штатный путь MarkItDown)."""
    if pdfplumber is None:
        return None
    try:
        page_blocks: list = []
        page_count = 0
        with pdfplumber.open(str(path)) as pdf:
            page_count = len(pdf.pages)
            for page in pdf.pages:
                page_blocks.append(_page_blocks(page))
                page.close()  # освобождаем кэш страницы сразу
    except Exception:
        return None
    doc_blocks = [blk for blocks in page_blocks for blk in blocks]
    if not any(kind == "table" for kind, _ in doc_blocks):
        return None  # таблиц нет — пусть отработает обычный путь
    if page_count >= 3:
        doc_blocks = _strip_block_furniture(page_blocks, page_count)
    doc_blocks = _join_continued_tables(doc_blocks)
    doc_blocks = _merge_text_blocks(doc_blocks)
    parts = []
    table_count = 0
    for kind, content in doc_blocks:
        if kind == "table":
            parts.append(_table_to_gfm(content))
            table_count += 1
        elif content:
            parts.append(content)
    text = "\n\n".join(p for p in parts if p).strip()
    text = _clean_pdf_text(text, page_count).strip()
    if not text:
        return None
    return _PdfResult(text + "\n", table_count)


_MAX_PDF_IMG_B64 = 60 * 1024 * 1024  # потолок суммарного base64


class _TextResult:
    """Прокси результата с заменённым text_content."""

    def __init__(self, base, text_content: str) -> None:
        object.__setattr__(self, "_base", base)
        object.__setattr__(self, "text_content", text_content)

    def __getattr__(self, name):
        return getattr(self._base, name)


def _pdf_image_png_b64(obj) -> str | None:
    """Встроенная картинка PDF (PdfImage) → base64 PNG, либо None."""
    try:
        bitmap = obj.get_bitmap(render=False)
        pil = bitmap.to_pil()
        buf = io.BytesIO()
        pil.save(buf, format="PNG")
        return base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        return None


def _pdf_images_markdown(path: Path) -> str:
    """Встроенные растровые картинки PDF → Markdown (base64 data-URI,
    сгруппированы по страницам). Пусто, если картинок нет, pypdfium2/
    Pillow недоступны или превышен потолок размера."""
    if pypdfium2 is None:
        return ""
    try:
        pdf = pypdfium2.PdfDocument(str(path))
    except Exception:
        return ""
    img_type = getattr(
        getattr(pypdfium2, "raw", None), "FPDF_PAGEOBJ_IMAGE", 3
    )
    sections: list[str] = []
    total = 0
    capped = False
    try:
        for i in range(len(pdf)):
            page = pdf[i]
            imgs: list[str] = []
            try:
                for obj in page.get_objects():
                    if obj.type != img_type:
                        continue
                    b64 = _pdf_image_png_b64(obj)
                    if not b64:
                        continue
                    if total + len(b64) > _MAX_PDF_IMG_B64:
                        capped = True
                        break
                    total += len(b64)
                    imgs.append(b64)
            except Exception:
                pass
            finally:
                page.close()
            if imgs:
                lines = [tr("### Images from page {page}", page=i + 1)]
                for n, b64 in enumerate(imgs, 1):
                    lines.append(
                        tr("![page {page}, image {n}]", page=i + 1, n=n)
                        + f"(data:image/png;base64,{b64})"
                    )
                sections.append("\n\n".join(lines))
            if capped:
                sections.append(
                    tr("_(remaining images omitted: size limit exceeded)_")
                )
                break
    finally:
        pdf.close()
    return "\n\n".join(sections)


def _img_placeholder(match: re.Match) -> str:
    alt = _markdown_label(match.group("alt") or tr("embedded image"))
    return f"![{alt}]()"


def _markdown_label(value: str) -> str:
    value = re.sub(r"[\r\n\t]+", " ", value).strip()
    value = value.replace("\\", "\\\\")
    value = value.replace("[", "\\[").replace("]", "\\]")
    return value


def _normalized_scheme(value: str) -> str | None:
    clean = value.strip().strip("<>").strip()
    clean = re.sub(r"[\x00-\x20]+", "", clean)
    decoded = unquote(clean)
    decoded = re.sub(r"[\x00-\x20]+", "", decoded)
    if ":" not in decoded:
        return None
    scheme = decoded.split(":", 1)[0].lower()
    if re.fullmatch(r"[a-z][a-z0-9+.-]*", scheme):
        return scheme
    return None


def _safe_markdown_target(value: str, allow_data_images: bool) -> str:
    value = value.strip()
    scheme = _normalized_scheme(value)
    if scheme is None:
        return value
    if scheme == "data" and allow_data_images:
        return value if _SAFE_DATA_IMAGE.fullmatch(value.strip()) else ""
    if scheme in _DANGEROUS_SCHEMES:
        return ""
    return value


def _sanitize_markdown_link(match: re.Match,
                            keep_images: bool) -> str:
    marker, label, target = match.groups()
    safe_target = _safe_markdown_target(
        target,
        allow_data_images=bool(marker) and keep_images,
    )
    return f"{marker}[{_markdown_label(label)}]({safe_target})"


def _sanitize_html_url_attr(match: re.Match,
                            keep_images: bool) -> str:
    value = match.group("value")
    safe = _safe_markdown_target(value, allow_data_images=keep_images)
    if not safe:
        safe = "#"
    quote = match.group("quote") or '"'
    return f' {match.group("name").lower()}={quote}{safe}{quote}'


def _escape_match(match: re.Match) -> str:
    return _escape_html_text(match.group())


def sanitize_markdown(text: str, keep_images: bool) -> str:
    """Нейтрализует опасные ссылки и raw HTML в Markdown-теле.

    Опасные теги (`<script>`, `<iframe>`…) экранируются, а не
    вырезаются: в выводе MarkItDown это литеральный текст документа
    (пример XSS на слайде, `&lt;script&gt;` в HTML), и удаление съедало
    его вместе с содержимым. Экранированный тег просмотрщик покажет
    как текст и не исполнит."""
    text = _DANGEROUS_BLOCK_TAG.sub(_escape_match, text)
    text = _DANGEROUS_SINGLE_TAG.sub(_escape_match, text)
    text = _HTML_EVENT_ATTR.sub("", text)
    text = _HTML_URL_ATTR.sub(
        lambda m: _sanitize_html_url_attr(m, keep_images),
        text,
    )
    text = _DANGEROUS_AUTOLINK.sub("<blocked>", text)
    text = _MD_LINK.sub(
        lambda m: _sanitize_markdown_link(m, keep_images),
        text,
    )
    if keep_images:
        return _REMAINING_DANGEROUS_NO_DATA.sub("blocked", text)
    return _REMAINING_DANGEROUS_SCHEME.sub("blocked", text)


# Псевдографика таблиц (box-drawing, U+2500..U+257F). Такие таблицы рисуют
# символами рамок прямо в тексте (часто — генераторы/ИИ); геометрии у них
# нет, поэтому pdfplumber их не видит, а в Markdown-вьюере они разъезжаются.
# Конвертируем их в GFM на этапе tidy (для любого формата; срабатывает
# только при наличии вертикалей псевдографики — на прозу не влияет).
_BOX_DRAW_CHARS = set(
    "─━│┃┄┅┆┇┈┉┊┋╌╍╎╏"
    "┌┍┎┏┐┑┒┓└┕┖┗┘┙┚┛├┝┞┟┠┡┢┣┤┥┦┧┨┩┪┫"
    "┬┭┮┯┰┱┲┳┴┵┶┷┸┹┺┻┼┽┾┿╀╁╂╃╄╅╆╇╈╉╊╋"
    "═║╔╦╗╠╬╣╚╩╝╒╓╕╖╗╘╙╛╜╞╟╡╢╤╥╧╨╪╫"
)
_BOX_VERTICAL = "│┃"


def _is_box_row(line: str) -> bool:
    return any(ch in line for ch in _BOX_VERTICAL)


def _is_box_border(line: str) -> bool:
    s = line.strip()
    return bool(s) and all(ch in _BOX_DRAW_CHARS or ch.isspace() for ch in s)


def _box_block_to_gfm(block: list) -> str | None:
    """Блок строк псевдографики -> GFM-таблица или None (если непохоже)."""
    rows = []
    for line in block:
        if not _is_box_row(line):
            continue  # строка-граница — пропускаем
        parts = re.split(r"[│┃]", line)
        # срезаем по одной пустой ячейке с краёв (от внешних рамок),
        # внутренние пустые ячейки сохраняем (позиции колонок важны)
        if parts and parts[0].strip() == "":
            parts = parts[1:]
        if parts and parts[-1].strip() == "":
            parts = parts[:-1]
        cells = [p.strip() for p in parts]
        if any(cells):
            rows.append(cells)
    if len(rows) < 2:
        return None
    width = max(len(r) for r in rows)
    if width < 2:
        return None
    rows = [r + [""] * (width - len(r)) for r in rows]
    # строки-продолжения (пустая первая ячейка) сливаем в предыдущую
    merged = [rows[0]]
    for r in rows[1:]:
        if r[0] == "" and any(r):
            prev = merged[-1]
            for k in range(width):
                if r[k]:
                    prev[k] = (prev[k] + " " + r[k]).strip()
        else:
            merged.append(r)
    if len(merged) < 2:
        merged = rows  # после слияния осталась одна шапка — без слияния

    def esc(cell: str) -> str:
        return cell.replace("|", "\\|")
    out = ["| " + " | ".join(esc(c) for c in merged[0]) + " |",
           "| " + " | ".join("---" for _ in merged[0]) + " |"]
    out += ["| " + " | ".join(esc(c) for c in r) + " |" for r in merged[1:]]
    return "\n".join(out)


def _convert_box_tables(text: str) -> str:
    """Заменяет блоки псевдографики таблиц на GFM. Быстрый выход, если
    вертикалей псевдографики нет (на обычный текст и GFM с ASCII `|` не
    влияет — ищем только `│`/`┃`)."""
    if not any(ch in text for ch in _BOX_VERTICAL):
        return text
    lines = text.split("\n")
    out: list[str] = []
    i = 0
    n = len(lines)
    while i < n:
        if _is_box_row(lines[i]) or _is_box_border(lines[i]):
            j = i
            block = []
            while j < n and (_is_box_row(lines[j])
                             or _is_box_border(lines[j])):
                block.append(lines[j])
                j += 1
            gfm = _box_block_to_gfm(block)
            if gfm and any(_is_box_row(b) for b in block):
                out.append(gfm)
            else:
                out.extend(block)
            i = j
        else:
            out.append(lines[i])
            i += 1
    return "\n".join(out)


# Ограда кода по CommonMark: ``` или ~~~ от трёх знаков, после ограды —
# язык. Раньше узнавалась только голая ```, и содержимое ```html и ~~~
# санитизация вычищала как прозу. У ``` в строке языка не бывает
# обратных кавычек: это уже встроенный код. Ограда с отступом до трёх
# пробелов — обычная. С отступом 4+ (так MarkItDown пишет код во
# вложенном списке) — только после пустой строки: иначе это
# продолжение абзаца, и текст под ней живой. Её содержимое кончается
# на строке с меньшим отступом — эта строка уже вне пункта списка.
_FENCE_OPEN_RE = re.compile(
    r"^(?P<indent>[ \t]*)(?P<fence>`{3,}(?=[^`]*$)|~{3,})")
_FENCE_CLOSE_RE = re.compile(
    r"^(?P<indent>[ \t]*)(?P<fence>`{3,}|~{3,})[ \t]*$")
# Сырой HTML-блок: строка начинается с тега (в том числе внутри цитаты
# `>` или пункта списка), и до конца блока Markdown не разбирается —
# ни ограда, ни обратные кавычки кодом не становятся, а `<script>`
# внутри живой. Конец блока — по CommonMark: свой закрывающий признак
# у script/pre/style/textarea, комментария, `<?`, CDATA и `<!`, у
# остальных — пустая строка. Начало взято с запасом: лишний
# «HTML-блок» лишь санитизируется, как раньше.
_HTML_PREFIX = r"^[ \t]*(?:(?:>|[-*+]|\d{1,9}[.)])[ \t]*)*"
_HTML_BLOCK_START = re.compile(_HTML_PREFIX + r"<[A-Za-z/!?]")
_HTML_BLOCK_ENDS = (
    (re.compile("(?i)" + _HTML_PREFIX
                + r"<(?:script|pre|style|textarea)(?:[\s>]|$)"),
     re.compile(r"(?i)</(?:script|pre|style|textarea)>")),
    (re.compile(_HTML_PREFIX + r"<!--"), re.compile(r"-->")),
    (re.compile(_HTML_PREFIX + r"<\?"), re.compile(r"\?>")),
    (re.compile(_HTML_PREFIX + r"<!\[CDATA\["), re.compile(r"\]\]>")),
    (re.compile(_HTML_PREFIX + r"<![A-Za-z]"), re.compile(r">")),
)
_BLANK_LINE = re.compile(r"^\s*$")
# Встроенный код и то, что CommonMark разбирает раньше него: HTML-тег,
# комментарий, автоссылка. Обратная кавычка внутри тега кода не
# открывает (`<a title="`" onclick=…>` — живой тег), поэтому тег
# поглощается первым: до `>` вне кавычек, до пустой строки или до
# конца. Это шире стандарта, но лишнее совпадение лишь оставляет текст
# под санитизацией, а без закрывающих границ разбор был бы
# квадратичным. Код прячется, только если он целиком в одной строке и
# без неэкранированной `|`: многострочный мог бы склеить кавычки
# соседних блоков (заголовка и абзаца), а `|` в строке GFM-таблицы
# делит ячейки раньше, чем разбирается код. Кавычка после `\` —
# литерал, не код; код длиннее 4096 знаков не прячется — граница
# времени разбора.
_INLINE_CODE_OR_TAG = re.compile(
    r"(?P<tag><[A-Za-z/!?](?:[^>\"'\n]|\n(?![ \t]*\n)"
    r"|\"(?:[^\"\n]|\n(?![ \t]*\n))*+\"?"
    r"|'(?:[^'\n]|\n(?![ \t]*\n))*+'?)*+>?)"
    r"|(?<![`\\])(?P<ticks>`+)(?!`)"
    r"(?:[^\n|\\]|\\.){1,4096}?(?<!`)(?P=ticks)(?!`)"
)


def _indent_width(prefix: str) -> int:
    return len(prefix.expandtabs(4))
_CODE_PLACEHOLDER = re.compile("\x00(\\d+)\x00")


def _mask_inline_code(lines: list, spans: list) -> str:
    """Прячет встроенный код за метками `\\x00N\\x00` (их не бывает в
    тексте: управляющие символы tidy() уже вычистил). Строки сырого
    HTML-блока не трогаются — там обратные кавычки не код."""
    out: list[str] = []
    run: list[str] = []

    def code(match: re.Match) -> str:
        if match.group("tag"):
            return match.group()
        spans.append(match.group())
        return f"\x00{len(spans) - 1}\x00"

    def flush() -> None:
        if run:
            out.append(_INLINE_CODE_OR_TAG.sub(code, "\n".join(run)))
            run.clear()

    for line, in_html in lines:
        if in_html:
            flush()
            out.append(line)
        else:
            run.append(line)
    flush()
    return "\n".join(out)


def _apply_outside_fences(text: str, fn) -> str:
    """Применяет fn к тексту ВНЕ кода, оставляя код нетронутым: ограды
    ```/~~~ с языком и без, встроенный `код`. Так sanitize/конвертация
    псевдографики/сворачивание картинок не искажают технический контент
    (важно для базы знаний по ИБ: `<script>`, `javascript:`, `data:` в
    примерах). Контент вне кода по-прежнему санитизируется — посторонняя
    активная разметка не проходит (код рендерится инертно)."""
    out: list[str] = []
    prose: list[tuple[str, bool]] = []
    fence = None      # (открывающая ограда, её отступ)
    html_end = None   # признак конца текущего HTML-блока
    prev_blank = True

    def flush() -> None:
        if prose:
            spans: list[str] = []
            done = fn(_mask_inline_code(prose, spans))
            out.append(_CODE_PLACEHOLDER.sub(
                lambda m: spans[int(m.group(1))], done))
            prose.clear()

    for line in text.split("\n"):
        if fence is not None:
            run, indent = fence
            close = _FENCE_CLOSE_RE.match(line)
            low, high = (0, 3) if indent <= 3 else (indent - 3, indent + 3)
            if (close and close.group("fence")[0] == run[0]
                    and len(close.group("fence")) >= len(run)
                    and low <= _indent_width(close.group("indent")) <= high):
                out.append(line)
                fence = None
                prev_blank = False
                continue
            width = _indent_width(line[:len(line) - len(line.lstrip())])
            if indent <= 3 or not line.strip() or width >= indent:
                out.append(line)
                prev_blank = not line.strip()
                continue
            fence = None  # строка левее ограды из списка — уже не код
        if html_end is None:
            opened = _FENCE_OPEN_RE.match(line)
            width = _indent_width(opened.group("indent")) if opened else 0
            if opened and (width <= 3 or prev_blank):
                flush()
                out.append(line)
                fence = (opened.group("fence"), width)
                prev_blank = False
                continue
            if _HTML_BLOCK_START.match(line):
                html_end = next(
                    (end for start, end in _HTML_BLOCK_ENDS
                     if start.match(line)),
                    _BLANK_LINE,
                )
        prose.append((line, html_end is not None))
        if html_end is not None and html_end.search(line):
            html_end = None
        prev_blank = not line.strip()
    flush()
    return "\n".join(out)


def _normalize_controls(text: str) -> str:
    """Переводы строк и управляющие символы — как их видит tidy().

    Переводы строк — до разбора кода: с «\\r» на конце закрывающая
    ограда не узнавалась, а одиночный «\\r» прятал границу строки от
    правил кода и HTML-блоков, хотя просмотрщик видит там две строки."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _CTRL_TO_SPACE.sub(" ", text)
    return _CTRL_DROP.sub("", text)


def _is_single_fence(text: str) -> bool:
    """Весь текст — одна ограда кода: первая строка её открывает, а
    закрывает только последняя (по тем же правилам CommonMark, что и
    _apply_outside_fences для ограды без отступа)."""
    lines = text.split("\n")
    opened = _FENCE_OPEN_RE.match(lines[0])
    if not opened or opened.group("indent") or len(lines) < 2:
        return False
    run = opened.group("fence")
    for index, line in enumerate(lines[1:], 1):
        close = _FENCE_CLOSE_RE.match(line)
        if (close and close.group("fence")[0] == run[0]
                and len(close.group("fence")) >= len(run)
                and _indent_width(close.group("indent")) <= 3):
            return index == len(lines) - 1
    return False


def tidy(text: str, keep_images: bool, phantom_images: bool = False,
         safe_markdown: bool = True, data_fence: bool = False) -> str:
    """Прибирает вывод: чистит управляющие символы, конвертирует
    псевдографику таблиц в GFM, убирает хвостовые пробелы, схлопывает
    пустые строки, обрезает края и (по умолчанию) сворачивает base64-
    картинки и битые картинки-заглушки из PPTX. Конвертация псевдографики,
    сворачивание картинок и санитизация применяются только ВНЕ кода
    (ограды ```/~~~ и встроенный `код`), чтобы не искажать технический
    контент в примерах кода."""
    text = _normalize_controls(text)
    if data_fence and _is_single_fence(text.strip("\n")):
        # Весь текст — ограда с JSON/XML (_fence_data): пробелы в концах
        # строк и пустые строки внутри — значения, их не трогаем. Если
        # данные всё же закрыли ограду раньше, текст после неё —
        # обычная проза и проходит всю санитизацию ниже.
        return text.strip("\n") + "\n"

    def _transform_prose(seg: str) -> str:
        seg = _convert_box_tables(seg)
        if not keep_images:
            seg = _DATA_IMG.sub(_img_placeholder, seg)
            if phantom_images:
                seg = _PHANTOM_IMG.sub(_img_placeholder, seg)
        if safe_markdown:
            seg = sanitize_markdown(seg, keep_images)
        return seg

    text = _apply_outside_fences(text, _transform_prose)
    out: list[str] = []
    blank = False
    for line in text.split("\n"):
        line = line.rstrip()
        if line == "":
            if not blank:
                out.append("")
            blank = True
        else:
            out.append(line)
            blank = False
    while out and out[0] == "":
        out.pop(0)
    while out and out[-1] == "":
        out.pop()
    return "\n".join(out) + "\n"


def _yaml_unquote(value: str) -> str:
    if value.startswith('"') and value.endswith('"'):
        return re.sub(r"\\(.)", r"\1", value[1:-1])
    return value


def _existing_frontmatter(target: Path) -> dict[str, str]:
    """Простое чтение YAML front-matter, который пишет эта утилита."""
    try:
        with target.open(encoding="utf-8") as fh:
            first = fh.readline()
            if first.strip() != "---":
                return {}
            values = {}
            for line in fh:
                if line.strip() == "---":
                    break
                key, sep, value = line.partition(":")
                if sep:
                    values[key.strip()] = _yaml_unquote(value.strip())
            return values
    except OSError:
        return {}


def _existing_source(target: Path) -> str | None:
    """Значение source из front-matter готового .md (или None)."""
    return _existing_frontmatter(target).get("source")


def _existing_source_id(target: Path) -> str | None:
    """Значение source_id из front-matter готового .md (или None)."""
    return _existing_frontmatter(target).get("source_id")


def _plan_target(stem: str, dest_dir: Path, planned: set[str],
                 source: str | None = None,
                 source_id: str | None = None,
                 allow_legacy_source_match: bool = False,
                 match_unmarked: bool = False) -> Path:
    """Путь к .md; совпадения имён (report.docx и report.pdf рядом)
    разводит суффиксами (2), (3)..., чтобы не затирать друг друга.
    Сверяет и план текущего запуска, и source в уже лежащих на диске
    .md — чтобы повторный прогон части файлов попал в «свои» цели.
    match_unmarked (запуск без front-matter): .md без шапки считается
    своим — опознать его больше нечем, а без этого каждый повтор
    плодил «имя (2).md» и --force ничего не перезаписывал."""
    target = dest_dir / (stem + ".md")
    n = 2
    while True:
        if str(target).lower() not in planned:
            if not target.exists():
                break
            if match_unmarked and not _existing_frontmatter(target):
                break
            existing_id = _existing_source_id(target)
            if _source_id_matches(existing_id, source_id):
                break  # наш же файл (или сверять нечего) — берём
            src = _existing_source(target)
            if (not source_id and source and src == source):
                break
            if allow_legacy_source_match and source and src == source:
                break
        target = dest_dir / f"{stem} ({n}).md"
        n += 1
    planned.add(str(target).lower())
    return target


def _plan_file_target(path: Path, opts: dict,
                      planned: set[str]) -> tuple[Path, str]:
    source_id = _source_id_for_path(path)
    dest_dir = opts.get("out_dir") or path.parent
    if opts.get("out_dir") and opts.get("mirror"):
        roots = opts.get("mirror_roots", {})
        root = roots.get(_path_key(path))
        if root is not None:
            dest_dir = opts["out_dir"] / _mirror_relative(path, root).parent
    target = _plan_target(
        path.stem,
        dest_dir,
        planned,
        path.name,
        source_id,
        allow_legacy_source_match=opts.get("out_dir") is None,
        match_unmarked=not opts.get("frontmatter", True),
    )
    return target, source_id


def _plan_url_target(url: str, opts: dict,
                     planned: set[str]) -> tuple[Path, str]:
    source_id = _source_id_for_url(url)
    target = _plan_target(
        _url_stem(url),
        opts["out_dir"] or Path.cwd(),
        planned,
        url,
        source_id,
        allow_legacy_source_match=True,
        match_unmarked=not opts.get("frontmatter", True),
    )
    return target, source_id


def _emit(target: Path, result, source: str, frontmatter: bool,
          keep_images: bool, tool: str, note: str | None,
          phantom_images: bool = False,
          source_path: str | None = None,
          source_id: str | None = None,
          safe_markdown: bool = True,
          pdf_text_layer: str | None = None) -> None:
    text = tidy(
        result.text_content,
        keep_images,
        phantom_images,
        safe_markdown=safe_markdown,
        data_fence=getattr(result, "data_fence", False),
    )
    if frontmatter:
        title = getattr(result, "title", None)
        text = front_matter(
            source, title, tool, source_path, source_id,
            pdf_text_layer=pdf_text_layer,
            pdf_tables=getattr(result, "pdf_tables", None),
        ) + text
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    extra = f" ({note})" if note else ""
    print(tr("Done: {target}{extra}", target=target, extra=extra))


# --------------------------------------------------------------------------
# Конвертация
# --------------------------------------------------------------------------

def _decode_with(raw: bytes, encoding: str) -> str | None:
    try:
        return raw.decode(encoding)
    except (LookupError, UnicodeDecodeError):
        return None


def _meta_charset(raw: bytes) -> str | None:
    head = raw[:4096]
    for pattern in (_HTML_META_CHARSET, _HTML_HTTP_EQUIV_CHARSET):
        match = pattern.search(head)
        if match:
            try:
                return match.group(1).decode("ascii").lower()
            except UnicodeDecodeError:
                return None
    return None


def _cyrillic_score(text: str) -> int:
    letters = [ch for ch in text if "\u0400" <= ch <= "\u04ff"]
    cyrillic = len(letters)
    lowercase = sum(1 for ch in letters if ch.islower())
    uppercase = sum(1 for ch in letters if ch.isupper())
    non_russian = sum(
        1 for ch in letters
        if not ("а" <= ch.lower() <= "я" or ch.lower() == "ё")
    )
    replacement = text.count("\ufffd")
    score = cyrillic * 2 + lowercase - uppercase
    score -= non_russian * 5 + replacement * 10
    return score


def _best_cyrillic_decode(raw: bytes) -> tuple[str, str] | None:
    candidates: list[tuple[int, str, str]] = []
    for encoding in _CYRILLIC_ENCODINGS:
        text = _decode_with(raw, encoding)
        if text is not None:
            candidates.append((_cyrillic_score(text), encoding, text))
    if not candidates:
        return None
    score, encoding, text = max(candidates, key=lambda item: item[0])
    if score > 0:
        return text, encoding
    return None


# Метки кодировок, которые в HTML означают другую кодировку, чем в
# Python (стандарт WHATWG Encoding, его применяют браузеры):
# «iso-8859-1»/«ascii» — это windows-1252, иначе «€» и типографские
# кавычки становились управляющими U+0080..U+009F. Так же latin5 ->
# windows-1254 и tis-620 -> windows-874.
_WHATWG_LABELS = {
    **dict.fromkeys((
        "ansi_x3.4-1968", "ascii", "cp819", "csisolatin1", "ibm819",
        "iso-8859-1", "iso-ir-100", "iso8859-1", "iso88591",
        "iso_8859-1", "iso_8859-1:1987", "l1", "latin1", "us-ascii",
    ), "windows-1252"),
    **dict.fromkeys((
        "csisolatin5", "iso-8859-9", "iso-ir-148", "iso8859-9",
        "iso88599", "iso_8859-9", "iso_8859-9:1989", "l5", "latin5",
    ), "windows-1254"),
    **dict.fromkeys((
        "dos-874", "iso-8859-11", "iso8859-11", "iso885911", "tis-620",
    ), "windows-874"),
}


def _html_encoding(label: str) -> str:
    return _WHATWG_LABELS.get(label.strip().lower(), label)


# Однобайтовые кодировки WHATWG (имена кодеков Python). Браузер такую
# страницу читает всегда: незанятый байт 0x80..0x9F — управляющий
# U+0080..U+009F, прочий — U+FFFD. Кодек Python на нём падает, и
# документ уходил в угадывание кодировки (тайский текст в windows-874
# с одним 0x81 становился кашей koi8-r).
_WHATWG_SINGLE_BYTE = frozenset(
    codecs.lookup(name).name for name in (
        "cp866", "iso8859-2", "iso8859-3", "iso8859-4", "iso8859-5",
        "iso8859-6", "iso8859-7", "iso8859-8", "iso8859-10",
        "iso8859-13", "iso8859-14", "iso8859-15", "iso8859-16",
        "koi8-r", "koi8-u", "mac-roman", "mac-cyrillic", "cp874",
        "cp1250", "cp1251", "cp1252", "cp1253", "cp1254", "cp1255",
        "cp1256", "cp1257", "cp1258",
    )
)


def _decode_html_label(raw: bytes, encoding: str) -> str | None:
    """Декодирует по метке HTML; однобайтовые кодировки — как браузер,
    без отказа на незанятых байтах (см. _WHATWG_SINGLE_BYTE)."""
    try:
        name = codecs.lookup(encoding).name
    except LookupError:
        return None
    if name in _WHATWG_SINGLE_BYTE:
        return raw.decode(encoding, errors="whatwg-single-byte")
    return _decode_with(raw, encoding)


def _whatwg_single_byte(error: UnicodeDecodeError) -> tuple[str, int]:
    chunk = error.object[error.start:error.end]
    text = "".join(
        chr(byte) if 0x80 <= byte <= 0x9F else "\ufffd" for byte in chunk
    )
    return text, error.end


codecs.register_error("whatwg-single-byte", _whatwg_single_byte)


def decode_html_bytes(raw: bytes,
                      http_charset: str | None = None) -> tuple[str, str]:
    """Декодирует HTML с приоритетом BOM/meta и русскоязычных кодировок.

    http_charset — кодировка из заголовка Content-Type (HTML по URL). По
    HTML-стандарту она важнее <meta>, но уступает BOM — так читает и
    браузер. Метки заголовка и <meta> читаются по таблице WHATWG."""
    if raw.startswith(b"\xef\xbb\xbf"):
        text = _decode_with(raw, "utf-8-sig")
        if text is not None:
            return text, "utf-8-sig"
    # UTF-32 BOM проверяем ДО UTF-16: UTF-32-LE начинается с того же
    # \xff\xfe, что и UTF-16-LE, иначе декодировалось бы в мусор.
    if raw.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff")):
        text = _decode_with(raw, "utf-32")
        if text is not None:
            return text, "utf-32"
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = _decode_with(raw, "utf-16")
        if text is not None:
            return text, "utf-16"

    if http_charset:
        http_charset = _html_encoding(http_charset)
        text = _decode_html_label(raw, http_charset)
        if text is not None:
            return text, http_charset

    declared = _meta_charset(raw)
    if declared:
        declared = _html_encoding(declared)
        text = _decode_html_label(raw, declared)
        if text is not None:
            return text, declared

    cyrillic = _best_cyrillic_decode(raw)
    if cyrillic is not None:
        return cyrillic

    try:
        from charset_normalizer import from_bytes
        best = from_bytes(raw).best()
    except Exception:
        best = None
    if best is not None:
        return str(best), best.encoding

    return raw.decode("cp1251", errors="replace"), "cp1251-replace"


def _convert_reencoded(raw: bytes) -> tuple:
    """HTML не в UTF-8: определяем кодировку и гоним через UTF-8 temp."""
    text, enc = decode_html_bytes(raw)
    fd, tmp = tempfile.mkstemp(suffix=".html")
    try:
        os.write(fd, text.encode("utf-8"))
    finally:
        os.close(fd)  # иначе при ошибке записи утёк бы дескриптор
    try:
        result = _md().convert(tmp)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass
    return result, tr("re-encoded from {enc}", enc=enc)


def _data_language(suffix: str | None,
                   mimetype: str | None = None) -> str | None:
    """'json' | 'xml' для форматов-данных, иначе None.

    Тип ответа сервера главнее расширения пути: news.json с
    application/rss+xml — лента, а не JSON (ревью Codex).
    """
    suffix = (suffix or "").lower()
    mimetype = (mimetype or "").lower()
    for kind in ("json", "xml"):
        if (mimetype in (f"application/{kind}", f"text/{kind}")
                or mimetype.endswith(f"+{kind}")):
            return kind
    return {".json": "json", ".xml": "xml"}.get(suffix)


# Начало разметки: «<» перед именем, «!», «?» или «/». Знак сравнения
# в строке диагностики («row count 7 < 12») разметкой не считается.
_MARKUP_START = re.compile(rb"<[A-Za-z_:!?/]")

_XML_DECL_ENCODING = re.compile(
    rb"""(?m)^<\?xml[^>]*?\sencoding\s*=\s*["']([A-Za-z][A-Za-z0-9._-]*)""")


def _decode_data(raw: bytes) -> str | None:
    """Исходник JSON/XML так, как его читает парсер: BOM, порядок байтов
    по началу «<?xml» (XML 1.0, приложение F: UTF-16/32 без BOM), затем
    encoding из объявления, иначе UTF-8. None — не декодируется."""
    for start, encoding in ((b"\xef\xbb\xbf", "utf-8-sig"),
                            (b"\xff\xfe\x00\x00", "utf-32"),
                            (b"\x00\x00\xfe\xff", "utf-32"),
                            (b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16"),
                            (b"<\0\0\0?\0\0\0", "utf-32-le"),
                            (b"\0\0\0<\0\0\0?", "utf-32-be"),
                            (b"<\0?\0x\0", "utf-16-le"),
                            (b"\0<\0?\0x", "utf-16-be"),
                            # без объявления: корневой «<» в UTF-16
                            # (на Linux MarkItDown такой файл не берёт)
                            (b"<\0", "utf-16-le"), (b"\0<", "utf-16-be")):
        if raw.startswith(start):
            text = _decode_with(raw, encoding)
            break
    else:
        # Объявление ищется и в начале строки в первом килобайте: перед
        # выгрузкой бывает строка диагностики («Warning: export
        # incomplete»), и файл windows-1251 читался как UTF-8 (ревью
        # Codex).
        declared = _XML_DECL_ENCODING.search(raw[:1024])
        # Только до начала разметки: пример объявления внутри CDATA —
        # не объявление документа, и UTF-8 читался как windows-1251.
        if declared and _MARKUP_START.search(raw, 0, declared.start()):
            declared = None
        encoding = declared.group(1).decode("ascii") if declared else "utf-8"
        text = _decode_with(raw, encoding)
    # NUL в JSON/XML недопустим: он значит, что кодировка угадана неверно
    # (UTF-16 без «<?xml» формально проходит как UTF-8, и кириллица
    # вычищалась вместе с NUL). Тогда — текст MarkItDown.
    if text is None or "\0" in text:
        return None
    return text


def _fence_data(result, language: str, raw: bytes | None = None):
    """Сырой JSON/XML -> ограда кода с языком.

    MarkItDown отдаёт их сырым текстом, а это данные, не проза:
    санитизация портила значения («"data:field"» -> «blocked»,
    «<script>» внутри строки вырезался), многострочный JSON во вьюере
    схлопывался в абзац. В ограде они инертны и сохраняют вид. XML,
    разобранный MarkItDown как RSS/Atom, уже Markdown — его не трогаем.
    Ограда длиннее любого прогона ` внутри, чтобы данные её не закрыли.

    В ограду идёт исходник (raw), а не текст MarkItDown: тот срезает
    пробелы в концах строк и сжимает пустые строки, а в значениях
    (CDATA, xml:space) это данные. Не декодируется — текст MarkItDown.
    tidy() внутри такой ограды пробелы тоже не трогает (data_fence).

    Управляющие символы нормализуются ДО выбора длины ограды: tidy()
    всё равно вырежет, например, ZWSP, и две кавычки, ZWSP и третья
    кавычка внутри данных стали бы «```», закрыли бы ограду, а остаток
    вышел бы прозой мимо санитизации.
    """
    text = result.text_content.strip("\n")
    # Не «<» в начале — лента, которую MarkItDown уже превратил в
    # Markdown. Исходник (_RawResult) огораживается всегда: строка
    # диагностики перед XML не повод отдавать данные без ограды.
    if (language == "xml" and not isinstance(result, _RawResult)
            and not text.lstrip().startswith("<")):
        return result
    source = _decode_data(raw) if raw is not None else None
    if source is not None:
        text = source
    text = _normalize_controls(text).strip("\n")
    ticks = max((len(run) for run in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, ticks + 1)
    fenced = _TextResult(result, f"{fence}{language}\n{text}\n{fence}\n")
    fenced.data_fence = True
    return fenced


def _convert_file_data(path: Path) -> tuple:
    """(result, note). Для HTML — с автоопределением кодировки, JSON и
    XML — в ограде кода."""
    if path.suffix.lower() in (".html", ".htm"):
        raw = path.read_bytes()
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError:
            return _convert_reencoded(raw)
    language = _data_language(path.suffix)
    if language:
        return _convert_data(path.read_bytes(), language,
                             lambda: _md().convert(str(path))), None
    return _md().convert(str(path)), None


def _convert_data(raw: bytes, language: str, convert,
                  url: str | None = None):
    """JSON/XML: лента RSS/Atom — в Markdown через MarkItDown, всё
    остальное — исходник дословно в ограде.

    MarkItDown выбирает конвертер XML по MIME-таблице системы: на Linux
    .xml уходил в HTML-конвертер (теги вырезались) или не брался вовсе
    (CI 2.0.1), на Windows — в текстовый. Поэтому решение принимается
    здесь, один раз: лентой считается то, что принимает RssConverter
    самого MarkItDown (_is_feed). Лента, которую MarkItDown не смог
    превратить в текст, тоже идёт в ограду. Исходник не декодируется —
    текст MarkItDown, как раньше.
    """
    if language == "xml" and _is_feed(raw):
        try:
            result = _feed_markdown(raw, url)
        except Exception:
            result = None
        if result is not None and (result.text_content or "").strip():
            return result
    source = _decode_data(raw)
    if source is not None:
        return _fence_data(_RawResult(source), language, raw)
    return _fence_data(convert(), language, raw)


class _RawResult:
    """Результат без MarkItDown: исходный текст данных."""

    title = None

    def __init__(self, text: str) -> None:
        self.text_content = text


def _feed_markdown(raw: bytes, url: str | None):
    """Лента -> Markdown самим RssConverter MarkItDown, с той же
    нормализацией строк, что делает MarkItDown после конвертера.

    Без повторного выбора конвертера: по URL «news.txt» с типом
    application/rss+xml MarkItDown брал текстовый конвертер, и сырой XML
    уходил прозой мимо ограды (ревью Codex).
    """
    from markitdown import StreamInfo
    from markitdown.converters import RssConverter

    result = RssConverter().convert(
        io.BytesIO(raw), StreamInfo(extension=".xml", url=url))
    lines = re.split(r"\r?\n", result.text_content)
    text = "\n".join(line.rstrip() for line in lines)
    result.text_content = re.sub(r"\n{3,}", "\n\n", text)
    return result


def _is_feed(raw: bytes) -> bool:
    """Лента — то, что принимает RssConverter MarkItDown: корень <rss>
    или Atom <feed> хотя бы с одной <entry> (с префиксом, комментариями
    и DOCTYPE — это решает XML-парсер). RDF и Atom без записей — данные.

    Atom, у записей которого content не текст (_ATOM_TEXT_CONTENT) или
    ссылается на ресурс (src), тоже данные: MarkItDown сводит поля OData
    m:properties в одну строку («7125»), дробь MathML — в «12», а адрес
    src теряет (ревью Codex).
    """
    from defusedxml import minidom
    from markitdown import StreamInfo
    from markitdown.converters import RssConverter

    try:
        if not RssConverter().accepts(io.BytesIO(raw),
                                      StreamInfo(extension=".xml")):
            return False
        root = minidom.parse(io.BytesIO(raw)).documentElement
    except Exception:
        return False
    if root.localName != "feed":
        return True
    for entry in root.childNodes:
        if (entry.nodeType != entry.ELEMENT_NODE
                or entry.localName != "entry"
                or entry.namespaceURI != root.namespaceURI):
            continue
        for node in entry.childNodes:
            if (node.nodeType != node.ELEMENT_NODE
                    or node.localName != "content"
                    or node.namespaceURI != root.namespaceURI):
                continue
            media = node.getAttribute("type").split(";")[0].strip().lower()
            if (node.hasAttribute("src")
                    or media not in _ATOM_TEXT_CONTENT):
                return False
    return True


# Типы content записи Atom, которые MarkItDown передаёт текстом или
# разметкой без потерь. Белый список, а не чёрный: каждый новый тип
# (XML, MathML в application/xhtml+xml, медиа по src рядом с полями
# OData) давал новую потерю (круги Codex K–N).
_ATOM_TEXT_CONTENT = frozenset(
    ("", "text", "html", "xhtml", "text/plain", "text/html"))


def _positive_float(value: str, name: str) -> float:
    try:
        number = float(value)
    except ValueError as exc:
        raise ValueError(tr("{name} must be a number", name=name)) from exc
    # float() принимает «nan» и «inf»: nan проходил проверку `<= 0`, и
    # дальше _build_opts падал на int(nan) (inf — на OverflowError),
    # а тайм-ауты уходили в настройки бесконечными.
    if not math.isfinite(number):
        raise ValueError(tr("{name} must be a finite number", name=name))
    if number <= 0:
        raise ValueError(tr("{name} must be greater than 0", name=name))
    return number


def _positive_mb(value: str, name: str) -> float:
    """Мегабайты: 1e308 конечно, но в байтах это уже бесконечность, и
    int() в _build_opts падал OverflowError (ревью Codex)."""
    number = _positive_float(value, name)
    size = number * 1024 * 1024
    if not math.isfinite(size) or size >= 2 ** 63:
        raise ValueError(tr("{name} is too large", name=name))
    return number


# CGNAT / shared address space (RFC 6598). На Python <3.13 он ошибочно
# проходит ip.is_global=True (исправлено в 3.13); отвергаем явно, чтобы
# SSRF-проверка не зависела от версии Python.
_SHARED_ADDRESS_SPACE = ipaddress.ip_network("100.64.0.0/10")


def _is_public_ip(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if not ip.is_global:
        return False
    if ip.version == 4 and ip in _SHARED_ADDRESS_SPACE:
        return False
    return True


def _resolved_ips(hostname: str) -> set[str]:
    try:
        infos = socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError(tr("failed to resolve host {hostname!r}",
                            hostname=hostname)) from exc
    return {info[4][0] for info in infos}


def _check_url_allowed(url: str, allow_private: bool) -> None:
    parsed = urlparse(url)
    if parsed.scheme.lower() not in {"http", "https"}:
        raise ValueError(tr("only http and https URLs are supported"))
    if not parsed.hostname:
        raise ValueError(tr("URL must contain a hostname"))
    if allow_private:
        return
    blocked = [ip for ip in _resolved_ips(parsed.hostname)
               if not _is_public_ip(ip)]
    if blocked:
        sample = ", ".join(sorted(blocked)[:3])
        raise ValueError(tr(
            "URL points to a non-public address ({sample}); "
            "use --allow-private-url only for trusted local scenarios",
            sample=sample,
        ))


def _read_limited_response(response, max_bytes: int) -> bytes:
    header = response.headers.get("content-length")
    if header:
        try:
            declared = int(header)
        except ValueError:
            declared = None
        if declared is not None and declared > max_bytes:
            raise ValueError(tr(
                "URL response exceeds the limit "
                "({declared} bytes > {max_bytes})",
                declared=declared, max_bytes=max_bytes,
            ))

    chunks = []
    total = 0
    for chunk in response.iter_content(chunk_size=65536):
        if not chunk:
            continue
        total += len(chunk)
        if total > max_bytes:
            raise ValueError(tr(
                "URL response exceeds the limit ({max_bytes} bytes)",
                max_bytes=max_bytes,
            ))
        chunks.append(chunk)
    return b"".join(chunks)


def _download_url(url: str, timeout: float, max_bytes: int,
                  allow_private: bool,
                  verify_ssl: bool = True
                  ) -> tuple[bytes, str, str | None, str | None]:
    """(тело, итоговый URL, расширение пути, заголовок Content-Type)."""
    try:
        import requests
    except ImportError as exc:
        raise ValueError(
            tr("URL mode requires the 'requests' package")) from exc
    if not verify_ssl:
        # явный opt-in: гасим InsecureRequestWarning от urllib3
        try:
            import urllib3
            urllib3.disable_warnings(
                urllib3.exceptions.InsecureRequestWarning)
        except Exception:
            pass

    current = url.strip()
    session = requests.Session()
    session.trust_env = False
    session.headers.update({
        "Accept": "text/markdown, text/html;q=0.9, "
                  "text/plain;q=0.8, */*;q=0.1",
        "User-Agent": f"md-converters/{__version__}",
    })
    try:
        for _ in range(_MAX_REDIRECTS + 1):
            # Проверяем ровно тот адрес, что уйдёт в сеть: urlparse и
            # requests разбирают URL по-разному. В
            # http://127.0.0.1:8080\@93.184.216.34/ для urlparse хост —
            # публичный 93.184.216.34, а requests соединяется с
            # 127.0.0.1. Подготовленный запрос requests уже нормализовал
            # — его и проверяем, его и отправляем (на каждом hop).
            prepared = session.prepare_request(
                requests.Request("GET", current)
            )
            _check_url_allowed(prepared.url, allow_private)
            response = session.send(
                prepared,
                allow_redirects=False,
                stream=True,
                timeout=(timeout, timeout),
                verify=verify_ssl,
            )
            try:
                if 300 <= response.status_code < 400:
                    location = response.headers.get("location")
                    if not location:
                        raise ValueError(
                            tr("redirect without a Location header"))
                    current = urljoin(prepared.url, location)
                    continue
                response.raise_for_status()
                final_url = response.url or prepared.url
                _check_url_allowed(final_url, allow_private)
                data = _read_limited_response(response, max_bytes)
                suffix = Path(urlparse(final_url).path).suffix or None
                content_type = response.headers.get("content-type")
                return data, final_url, suffix, content_type
            finally:
                response.close()
        raise ValueError(tr("too many redirects"))
    finally:
        session.close()


def _content_type(header: str | None) -> tuple[str | None, str | None]:
    """(MIME-тип, charset) из заголовка Content-Type."""
    if not header:
        return None, None
    message = Message()
    message["content-type"] = header
    return message.get_content_type(), message.get_content_charset()


def _convert_url_data(url: str, opts: dict) -> tuple:
    data, final_url, suffix, content_type = _download_url(
        url,
        timeout=opts["url_timeout"],
        max_bytes=opts["max_url_bytes"],
        allow_private=opts["allow_private_url"],
        verify_ssl=opts.get("verify_ssl", True),
    )
    mimetype, charset = _content_type(content_type)
    if mimetype:
        is_html = mimetype in ("text/html", "application/xhtml+xml")
    else:
        is_html = (suffix or "").lower() in (".html", ".htm")
    language = None if is_html else _data_language(suffix, mimetype)
    if language:
        # JSON/XML — как файл (_convert_data): выбор конвертера MarkItDown
        # зависит от MIME-таблицы системы.
        return _convert_data(data, language, lambda: _md().convert_stream(
            io.BytesIO(data), file_extension=suffix, url=final_url,
        ), url=final_url), final_url
    if is_html and (charset or _decode_with(data, "utf-8") is None):
        # Кодировка из заголовка до MarkItDown не доходила: он угадывал
        # её по байтам, и страница в windows-1251 становилась кашей
        # («Ďđčâĺň»). Декодируем как локальный HTML (BOM, затем
        # заголовок, затем <meta>) и отдаём UTF-8 с явной кодировкой.
        text, _ = decode_html_bytes(data, http_charset=charset)
        md = _md()
        from markitdown import StreamInfo
        result = md.convert_stream(
            io.BytesIO(text.encode("utf-8")),
            stream_info=StreamInfo(mimetype="text/html", charset="utf-8",
                                   extension=".html", url=final_url),
        )
    else:
        result = _md().convert_stream(
            io.BytesIO(data),
            file_extension=suffix,
            url=final_url,
        )
    return result, final_url


def _file_too_large(path: Path, max_bytes: int) -> bool:
    try:
        return path.stat().st_size > max_bytes
    except OSError:
        return False


def _convert_file_to_target(path: Path, target: Path, opts: dict,
                            suffix: str, source_id: str) -> str:
    if suffix == ".pdf":
        fixed = _pdf_glyph_fixed_copy(path)
        if fixed is not None:
            src, count = fixed
            try:
                return _convert_file_to_target_from(
                    path, src, target, opts, suffix, source_id,
                    tr("PDF font mapping fixed by glyph outlines "
                       "({count} glyph(s))", count=count),
                )
            finally:
                shutil.rmtree(src.parent, ignore_errors=True)
    return _convert_file_to_target_from(
        path, path, target, opts, suffix, source_id, None
    )


def _convert_file_to_target_from(path: Path, src: Path, target: Path,
                                 opts: dict, suffix: str, source_id: str,
                                 glyph_note: str | None) -> str:
    """src — что читать (для PDF может быть исправленной копией), path —
    исходный файл: его имя в сообщениях и в front matter."""
    print(tr("Converting {name} ...", name=path.name))
    result = None
    note = glyph_note
    # PDF: сначала пытаемся извлечь таблицы по геометрии (pdfplumber).
    # Если документ без таблиц или pdfplumber недоступен — откат на
    # штатный путь MarkItDown ниже (поведение не меняется).
    if suffix == ".pdf" and opts.get("pdf_tables", "auto") != "off":
        try:
            pdf_result = _pdf_tables_result(src)
        except Exception:
            pdf_result = None
        if pdf_result is not None:
            result = pdf_result
            tables_note = tr("{count} table(s) via pdfplumber",
                             count=pdf_result.pdf_tables)
            note = f"{note}; {tables_note}" if note else tables_note
    if result is None:
        try:
            result, data_note = _convert_file_data(src)
            if data_note:
                note = f"{note}; {data_note}" if note else data_note
        except Exception as exc:
            print(tr("[error] Failed to convert {name}: {exc}",
                     name=path.name, exc=exc))
            return "fail"
        if suffix == ".pdf":
            # Фолбэк MarkItDown идёт мимо _clean_pdf_text:
            # колонтитулы и номера страниц оставались в .md
            # (Р 71207-2024, 19 шт.), тогда как pdfplumber-путь их
            # срезает. Применяем ТОЛЬКО чистку колонтитулов:
            # фенсинг и экранирование настроены на pdfplumber-текст
            # и на фолбэк не переносятся. Чистка — ДО ремонта
            # кириллицы, как на pdfplumber-пути: страницы ищутся по
            # дословному тексту, а ремонт его меняет («Меры по ЗИ» с
            # --pdf-tables off не находили ни одной страницы).
            text = result.text_content
            kept = _strip_markitdown_furniture(text, src)
            if kept != text:
                result = _TextResult(result, kept)

    if suffix == ".pdf":
        repaired = _repair_broken_cyrillic_pdf_text(result.text_content)
        if repaired != result.text_content:
            result = _TextResult(result, repaired)
            repair_note = tr("repaired broken Cyrillic PDF font mapping")
            note = f"{note}; {repair_note}" if note else repair_note

    # PDF-специфичная диагностика: image-only / scan-only PDF.
    # Если у PDF нет текстового слоя — MarkItDown вернёт пустой/мусорный
    # Markdown, и пользователь должен знать, почему.
    pdf_text_layer = None
    if suffix == ".pdf":
        probe = _pdf_text_layer_probe(src)
        if probe is None:
            text_for_diagnose = result.text_content
            page_count = _pdf_page_count(src)
        else:
            pdfium_text, page_count = probe
            text_for_diagnose = pdfium_text
            markdown_layer = _pdf_text_layer_diagnose(
                result.text_content, page_count
            )
            pdfium_layer = _pdf_text_layer_diagnose(
                pdfium_text, page_count
            )
            if markdown_layer == "absent" and pdfium_layer == "present":
                clean = pdfium_text.replace("\r\n", "\n").replace(
                    "\r", "\n"
                )
                clean = _repair_broken_cyrillic_pdf_text(clean)
                clean = _clean_pdf_text(clean, page_count).strip()
                if clean:
                    result = _TextResult(result, clean + "\n")
                    fallback_note = tr("text via pypdfium2")
                    note = (
                        f"{note}; {fallback_note}"
                        if note else fallback_note
                    )
        if page_count is not None:
            pdf_text_layer = _pdf_text_layer_diagnose(
                text_for_diagnose, page_count
            )
            if pdf_text_layer == "absent":
                print(
                    tr("[warning] {name}: PDF without a text layer "
                       "(only images / scan, {pages} page(s)). "
                       "Open in ABBYY FineReader or run "
                       "`ocrmypdf {name} {stem}-ocr.pdf` "
                       "(requires Tesseract).",
                       name=path.name, pages=page_count, stem=path.stem),
                    file=sys.stderr,
                )
        escaped = _escape_table_rows(result.text_content)
        if escaped != result.text_content:
            result = _TextResult(result, escaped)

    # PDF: «Сохранить картинки» извлекает встроенные растровые
    # изображения из PDF и дописывает их (base64) в .md по страницам.
    # Без галочки PDF-картинки не трогаем (их в тексте и так нет).
    if suffix == ".pdf" and opts.get("keep_images"):
        img_md = _pdf_images_markdown(path)
        if img_md:
            combined = result.text_content.rstrip() + "\n\n" + img_md
            try:
                result.text_content = combined
            except (AttributeError, TypeError):
                result = _TextResult(result, combined)

    try:
        _emit(target, result, path.name, opts["frontmatter"],
              opts["keep_images"], opts["tool"], note,
              phantom_images=(suffix == ".pptx"),
              source_path=str(path), source_id=source_id,
              safe_markdown=not opts.get("unsafe_raw_markdown", False),
              pdf_text_layer=pdf_text_layer)
    except OSError as exc:
        print(tr("[error] Failed to write {name}: {exc}",
                 name=target.name, exc=exc))
        return "fail"
    return "ok"


def _worker_payload(opts: dict) -> str:
    payload = {
        "frontmatter": opts["frontmatter"],
        "keep_images": opts["keep_images"],
        "unsafe_raw_markdown": opts.get("unsafe_raw_markdown", False),
        "tool": opts["tool"],
        "pdf_tables": opts.get("pdf_tables", "auto"),
        # Язык — явно: окно выбирает его на каждый запрос, а
        # унаследованная переменная окружения у работника общая.
        "lang": md_i18n.get_lang(),
    }
    return json.dumps(payload, ensure_ascii=False)


def _convert_file_subprocess(path: Path, target: Path, opts: dict,
                             suffix: str, source_id: str) -> str:
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--_worker-convert",
        str(path),
        str(target),
        suffix,
        source_id,
        _worker_payload(opts),
    ]
    try:
        completed = subprocess.run(
            command,
            text=True,
            encoding="utf-8",
            errors="strict",
            capture_output=True,
            timeout=opts["conversion_timeout"],
            check=False,
        )
    except subprocess.TimeoutExpired:
        print(tr(
            "[error] Conversion timeout for {name} ({seconds} sec)",
            name=path.name, seconds=opts["conversion_timeout"],
        ))
        return "fail"
    except UnicodeDecodeError as exc:
        print(tr(
            "[error] Worker for {name} produced non-UTF-8 output: {exc}",
            name=path.name, exc=exc,
        ))
        return "fail"
    if completed.stdout:
        print(completed.stdout, end="")
    if completed.stderr:
        print(completed.stderr, end="", file=sys.stderr)
    return "ok" if completed.returncode == 0 else "fail"


def _worker_convert(argv: list[str]) -> int:
    # Две служебные ошибки ниже идут на языке окружения: язык родителя
    # приходит в тех самых настройках, которые здесь не разобрались.
    if len(argv) != 5:
        print(tr("[error] Invalid internal worker invocation"))
        return 2
    path = Path(argv[0])
    target = Path(argv[1])
    suffix = argv[2]
    source_id = argv[3]
    try:
        worker_opts = json.loads(argv[4])
    except json.JSONDecodeError as exc:
        print(tr("[error] Invalid worker options: {exc}", exc=exc))
        return 2
    with md_i18n.use_lang(worker_opts.get("lang")):
        status = _convert_file_to_target(path, target, worker_opts,
                                         suffix, source_id)
    return 0 if status == "ok" else 1


def convert_file(path: Path, opts: dict) -> str:
    # last_target: реальная цель записи .md, чтобы вызывающий (GUI)
    # не угадывал путь по stem. Сбрасываем в начале — иначе при
    # early-return останется цель предыдущего файла в общем opts.
    opts["last_target"] = None
    if not path.exists():
        print(tr("[error] File not found: {path}", path=path.resolve()))
        return "fail"
    suffix = path.suffix.lower()
    if suffix not in opts["scan"]:
        print(tr("[warning] {name} — format not in the filter list, "
                 "trying anyway.", name=path.name))

    target, source_id = _plan_file_target(path, opts, opts["planned"])
    opts["last_target"] = target
    if target.exists() and not opts["force"]:
        print(tr("[skip] {name} already exists "
                 "(use -f / --force to overwrite)", name=target.name))
        return "skip"

    max_bytes = opts.get("max_input_bytes", 0)
    if max_bytes > 0 and _file_too_large(path, max_bytes):
        print(tr(
            "[error] {name} exceeds the size limit ({mb} MB)",
            name=path.name, mb=opts["max_input_mb"],
        ))
        return "fail"

    if opts.get("sandbox", False):
        return _convert_file_subprocess(path, target, opts, suffix, source_id)
    return _convert_file_to_target(path, target, opts, suffix, source_id)


def _url_stem(url: str) -> str:
    parsed = urlparse(url)
    name = parsed.path.rstrip("/").split("/")[-1] or parsed.netloc
    name = re.sub(r"[^\w.-]+", "-", name).strip("-")
    stem = Path(name).stem
    return stem or parsed.netloc.replace(".", "-") or "page"


def convert_url(url: str, opts: dict) -> str:
    opts["last_target"] = None
    target, source_id = _plan_url_target(url, opts, opts["planned"])
    opts["last_target"] = target
    if target.exists() and not opts["force"]:
        print(tr("[skip] {name} already exists "
                 "(use -f / --force to overwrite)", name=target.name))
        return "skip"
    print(tr("Downloading {url} ...", url=url))
    try:
        result, final_url = _convert_url_data(url, opts)
    except Exception as exc:
        print(tr("[error] Failed to download {url}: {exc}", url=url, exc=exc))
        return "fail"
    try:
        _emit(target, result, url, opts["frontmatter"],
              opts["keep_images"], opts["tool"], None,
              source_path=final_url, source_id=source_id,
              safe_markdown=not opts.get("unsafe_raw_markdown", False))
    except OSError as exc:
        print(tr("[error] Failed to write {name}: {exc}",
                 name=target.name, exc=exc))
        return "fail"
    return "ok"


def run(items: list, opts: dict) -> list:
    ok = skipped = 0
    failed = []
    for item in items:
        if _is_url(item):
            status = convert_url(item, opts)
        else:
            status = convert_file(item, opts)
        if status == "ok":
            ok += 1
        elif status == "skip":
            skipped += 1
        else:
            failed.append(item)

    if len(items) > 1:
        parts = [tr("converted {ok} of {total}", ok=ok, total=len(items))]
        if skipped:
            parts.append(tr("skipped {count}", count=skipped))
        if failed:
            parts.append(tr("failed {count}", count=len(failed)))
        print(tr("Total: {parts}.", parts=", ".join(parts)))
        if failed:
            print(tr("Failed to process:"))
            for item in failed:
                print(f"  - {item}")
    return failed


# --------------------------------------------------------------------------
# Разбор аргументов / режимы
# --------------------------------------------------------------------------

class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise ValueError(message)


def _argparse_reason(message: str) -> str:
    """Причина ошибки argparse на языке сообщений.

    Свои тексты argparse не переводит (gettext без каталога), поэтому
    по-русски строка была наполовину английской. Переведены частые
    случаи; остальное остаётся текстом argparse.
    """
    m = re.fullmatch(r"argument (\S+): expected one argument", message)
    if m:
        return tr("argument {flag}: expected one argument", flag=m[1])
    m = re.fullmatch(r"unrecognized arguments: (.*)", message, re.DOTALL)
    if m:
        return tr("unrecognized arguments: {args}", args=m[1])
    m = re.fullmatch(r"argument (\S+): ignored explicit argument (.*)",
                     message, re.DOTALL)
    if m:
        return tr("argument {flag}: ignored explicit argument {value}",
                  flag=m[1], value=m[2])
    return message


def _make_parser() -> _ArgumentParser:
    parser = _ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("-f", "--force", action="store_true")
    parser.add_argument("-r", "--recursive", action="store_true")
    parser.add_argument("--no-frontmatter", dest="frontmatter",
                        action="store_false", default=True)
    parser.add_argument("--keep-images", action="store_true")
    parser.add_argument("--unsafe-raw-markdown", action="store_true")
    parser.add_argument("--allow-private-url", action="store_true")
    parser.add_argument("--url-timeout",
                        default=str(_DEFAULT_URL_TIMEOUT))
    parser.add_argument("--max-url-mb",
                        default=str(_DEFAULT_MAX_URL_MB))
    parser.add_argument("--max-input-mb",
                        default=str(_DEFAULT_MAX_INPUT_MB))
    parser.add_argument("--conversion-timeout",
                        default=str(_DEFAULT_CONVERSION_TIMEOUT))
    parser.add_argument("--no-sandbox", dest="sandbox",
                        action="store_false", default=True)
    parser.add_argument("-o", "--output", dest="out_dir")
    parser.add_argument("--mirror", "--preserve-tree", dest="mirror",
                        action="store_true")
    parser.add_argument("--only")
    parser.add_argument("--pdf-tables", dest="pdf_tables", default="auto")
    # --lang в парсере нет: его вынимает md_i18n.split_lang до argparse.
    # Иначе «tomd a.html --lang ru b.html» обрывал список файлов
    # (patterns nargs="*" не продолжается после флага).
    parser.add_argument("-h", "--help", action="store_true")
    parser.add_argument("--version", action="store_true")
    parser.add_argument("patterns", nargs="*")
    return parser


# Флаги со значением: «-o --lang ru» – ошибка «-o без значения», а не
# папка вывода «ru» (см. md_i18n.split_lang).
_VALUE_FLAGS = frozenset(
    flag for action in _make_parser()._actions
    if action.option_strings and action.nargs is None
    for flag in action.option_strings
)


def _lang_values(tokens: list) -> list[str]:
    return md_i18n.split_lang(tokens, _VALUE_FLAGS)[0]


def _strict_lang(values: list[str]) -> str | None:
    """Первый --lang, если КАЖДОЕ значение – ровно en или ru; иначе None.

    Мягкая normalize рассчитана на локали окружения (ru_RU.UTF-8) и
    приняла бы за язык имя файла ru.pdf, забытое после --lang.
    """
    langs = [v.strip().lower() for v in values]
    if not langs or any(v not in md_i18n.LANGS for v in langs):
        return None
    return langs[0]


def _parse(tokens: list) -> dict:
    errors: list[str] = []
    lang_values, tokens = md_i18n.split_lang(tokens, _VALUE_FLAGS)
    parser = _make_parser()
    try:
        parsed = parser.parse_args(tokens)
    except ValueError as exc:
        errors.append(tr("[error] Invalid arguments: {exc}",
                         exc=_argparse_reason(str(exc))))
        parsed = parser.parse_args([])
    # Проверка каждого --lang – до раннего выхода справки и версии:
    # «tomd --help --lang de» иначе завершался с кодом 0.
    lang_ok = not lang_values or _strict_lang(lang_values) is not None

    if parsed.help and lang_ok:
        print(HELP_RU if md_i18n.get_lang() == "ru" else __doc__)
        sys.exit(0)
    if parsed.version and lang_ok:
        print(f"md-converters {__version__}")
        sys.exit(0)

    out_dir = None
    if parsed.out_dir is not None:
        val = parsed.out_dir.strip().strip('"').strip("'")
        if val and not val.startswith("-"):
            out_dir = Path(val)
        else:
            errors.append(tr("[error] -o/--output requires a folder path."))
    if parsed.mirror and out_dir is None:
        errors.append(
            tr("[error] --mirror/--preserve-tree requires -o/--output."))

    only = None
    if parsed.only is not None:
        spec = parsed.only.strip().strip('"').strip("'")
        if not spec or spec.startswith("-"):
            errors.append(tr("[error] --only requires extensions, "
                             "e.g.: --only pdf,docx."))
        else:
            try:
                only = _suffix_set(spec) or None
            except ValueError as exc:
                errors.append(tr("[error] Invalid --only: {exc}", exc=exc))
            if only is None and not errors:
                errors.append(tr("[error] --only requires extensions, "
                                 "e.g.: --only pdf,docx."))
    try:
        url_timeout = _positive_float(parsed.url_timeout, "--url-timeout")
    except ValueError as exc:
        errors.append(tr("[error] {exc}", exc=exc))
        url_timeout = _DEFAULT_URL_TIMEOUT

    try:
        max_url_mb = _positive_mb(parsed.max_url_mb, "--max-url-mb")
    except ValueError as exc:
        errors.append(tr("[error] {exc}", exc=exc))
        max_url_mb = _DEFAULT_MAX_URL_MB

    try:
        max_input_mb = _positive_mb(parsed.max_input_mb, "--max-input-mb")
    except ValueError as exc:
        errors.append(tr("[error] {exc}", exc=exc))
        max_input_mb = _DEFAULT_MAX_INPUT_MB

    try:
        conversion_timeout = _positive_float(
            parsed.conversion_timeout,
            "--conversion-timeout",
        )
    except ValueError as exc:
        errors.append(tr("[error] {exc}", exc=exc))
        conversion_timeout = _DEFAULT_CONVERSION_TIMEOUT

    pdf_tables = (parsed.pdf_tables or "auto").strip().strip('"').strip("'")
    pdf_tables = pdf_tables.lower()
    if pdf_tables not in ("auto", "off"):
        errors.append(tr("[error] --pdf-tables requires auto or off."))
        pdf_tables = "auto"

    # Язык сообщений выбран до разбора (мягкий peek_lang в _main и
    # interactive). Здесь строгая проверка каждого флага – en или ru.
    if not lang_ok:
        errors.append(tr("[error] --lang requires en or ru."))

    return {
        "patterns": parsed.patterns, "force": parsed.force,
        "recursive": parsed.recursive, "frontmatter": parsed.frontmatter,
        "keep_images": parsed.keep_images,
        "unsafe_raw_markdown": parsed.unsafe_raw_markdown,
        "allow_private_url": parsed.allow_private_url,
        "url_timeout": url_timeout,
        "max_url_mb": max_url_mb,
        "max_input_mb": max_input_mb,
        "conversion_timeout": conversion_timeout,
        "sandbox": parsed.sandbox,
        "out_dir": out_dir, "mirror": parsed.mirror,
        "only": only, "pdf_tables": pdf_tables, "errors": errors,
    }


def _build_opts(parsed: dict, default_only: list | None) -> dict:
    only = parsed["only"]
    if only is None and default_only:
        only = _suffix_set(",".join(default_only))
    scan = only or SUPPORTED_SUFFIXES
    return {
        "force": parsed["force"],
        "frontmatter": parsed["frontmatter"],
        "keep_images": parsed["keep_images"],
        "unsafe_raw_markdown": parsed["unsafe_raw_markdown"],
        "allow_private_url": parsed["allow_private_url"],
        "verify_ssl": parsed.get("verify_ssl", True),
        "url_timeout": parsed["url_timeout"],
        "max_url_bytes": int(parsed["max_url_mb"] * 1024 * 1024),
        "max_input_mb": parsed["max_input_mb"],
        "max_input_bytes": int(parsed["max_input_mb"] * 1024 * 1024),
        "conversion_timeout": parsed["conversion_timeout"],
        "sandbox": parsed["sandbox"],
        "out_dir": parsed["out_dir"],
        "mirror": parsed["mirror"],
        "mirror_roots": {},
        "scan": scan,
        "pdf_tables": parsed.get("pdf_tables", "auto"),
        "tool": _tool_name(only),
        "planned": set(),
    }


def _items_from(patterns: list, recursive: bool, scan: set,
                opts: dict | None = None) -> list:
    items = []
    seen = set()
    for pattern in patterns:
        if _is_url(pattern):
            items.append(pattern.strip().strip('"').strip("'"))
            continue
        mirror_root = _mirror_root_for_token(pattern)
        for path in collect(pattern, recursive, scan):
            key = _path_key(path)
            if key not in seen:
                seen.add(key)
                items.append(path)
                if opts and opts.get("mirror"):
                    opts["mirror_roots"][key] = mirror_root
    return items


def interactive(default_only: list | None) -> None:
    print(tr("=== Universal converter -> Markdown ==="))
    print(tr("Enter a file, folder, glob, or URL and press Enter."))
    print(tr("Formats: PDF, HTML, Word, Excel, PowerPoint, CSV, etc."))
    print(tr("Examples:  *   |   C:\\reports -r   |   https://site/page"))
    print(tr("Empty line or Ctrl+C to exit."))
    while True:
        try:
            line = input(tr("\nFile> "))
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not line.strip():
            break

        # shlex с posix=False уважает кавычки (пути с пробелами при
        # перетаскивании файла) и не трогает обратные слэши Windows.
        try:
            tokens = shlex.split(line, posix=False)
        except ValueError:
            tokens = line.split()
        # --lang в строке переключает язык до конца сеанса: это выбор
        # интерфейса, а не настройка одного прогона, как -r или -f.
        # Пределы — у вызова _main (use_lang), наружу язык не уходит.
        # Только верное значение: «--lang ru.pdf» – ошибка, и язык
        # сеанса остаётся прежним; её текст – мягко, как в _main.
        lang = _strict_lang(_lang_values(tokens))
        if lang:
            md_i18n.set_lang(lang)
        with md_i18n.use_lang(md_i18n.peek_lang(tokens)
                              or md_i18n.get_lang()):
            parsed = _parse(tokens)
            for msg in parsed["errors"]:
                print(msg)
        if parsed["errors"]:
            continue
        opts = _build_opts(parsed, default_only)
        items = _items_from(parsed["patterns"], parsed["recursive"],
                            opts["scan"], opts)
        if not items:
            continue

        force = parsed["force"]
        if not force:
            # Предсказываем цели той же логикой, что и сам прогон
            # (черновой planned), иначе вопрос не совпадёт с делом.
            sim: set[str] = set()
            existing = []
            for it in items:
                if _is_url(it):
                    _plan_url_target(it, opts, sim)
                    continue
                t, _ = _plan_file_target(it, opts, sim)
                if t.exists():
                    existing.append(it)
            if existing:
                answer = input(tr(
                    "{count} file(s) already have a .md. "
                    "Overwrite? (y = yes / Enter = skip): ",
                    count=len(existing),
                ))
                force = answer.strip().lower() in ("y", "yes", "д", "да")
        opts["force"] = force
        run(items, opts)


def _main(argv: list, default_only: list | None = None) -> int:
    if argv and argv[0] == "--_worker-convert":
        return _worker_convert(argv[1:])
    # Язык — до разбора, чтобы и ошибки разбора шли на выбранном. На
    # время вызова, а не насовсем: _main зовут и тесты в одном процессе.
    # Без --lang остаётся текущий язык (MD_CONVERTERS_LANG или en).
    with md_i18n.use_lang(md_i18n.peek_lang(argv) or md_i18n.get_lang()):
        parsed = _parse(argv)
        if parsed["errors"]:
            for msg in parsed["errors"]:
                print(msg)
            return 2
        if parsed["patterns"]:
            opts = _build_opts(parsed, default_only)
            items = _items_from(parsed["patterns"], parsed["recursive"],
                                opts["scan"], opts)
            failed = run(items, opts)
            return 1 if (failed or not items) else 0
        interactive(default_only)
        return 0


# Точки входа для pip (console_scripts) и прямого запуска.
def cli_tomd() -> int:
    return _main(sys.argv[1:], default_only=None)


def cli_pdf() -> int:
    return _main(sys.argv[1:], default_only=["pdf"])


def cli_html() -> int:
    return _main(sys.argv[1:], default_only=["html", "htm"])


if __name__ == "__main__":
    sys.exit(cli_tomd())

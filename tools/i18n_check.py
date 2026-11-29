"""Сверка переводов md-converters (md_i18n.py): каталоги, словарь окна
и кириллица вне переводов.

    python tools/i18n_check.py [--root ПАПКА]

Код выхода 0 — нарушений нет, 1 — есть: каждое печатается строкой
«файл:строка: что не так». Только стандартная библиотека и разбор
исходников (ast, html.parser, свои сканеры JS и PowerShell): модули
проекта не импортируются, поэтому проверка идёт и без экстры [gui].

1. Python (convert_to_md.py, gui_server.py). Первый аргумент tr(...)
   и core.tr(...) — строковый литерал из каталога _RU своего модуля
   (у core.tr — каталог ядра); f-строка или переменная — ошибка.
   Подстановки {имя} ключа, русского значения и именованных
   аргументов вызова совпадают; ключ каталога без вызова — ошибка.
2. Окно (gui_static/index.html). Ключи разметки data-i18n* и ключи,
   к которым обращается скрипт, есть в I18N.en и I18N.ru; лишних
   ключей нет; подстановки en и ru совпадают.
3. Кириллица в convert_to_md.py, gui_server.py, npm/cli.js и
   install.ps1 — только в комментариях, докстрингах, каталогах
   переводов (_RU и HELP_RU, второй аргумент t() и Select-Lang,
   запись ru словаря) и в служебных литералах из ALLOWED.
"""

from __future__ import annotations

import argparse
import ast
import io
import re
import string
import sys
import tokenize
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PY_FILES = ("convert_to_md.py", "gui_server.py")
HTML_FILE = "gui_static/index.html"
JS_FILE = "npm/cli.js"
PS_FILE = "install.ps1"

CYR = re.compile("[\u0400-\u04ff]")
# Атрибуты разметки, значение которых — ключ словаря окна
KEY_ATTRS = (
    "data-i18n", "data-i18n-html", "data-i18n-title",
    "data-i18n-aria-label", "data-i18n-placeholder", "data-i18n-empty",
)
KEY_RE = re.compile(r"^[a-z]+(?:\.[A-Za-z]+)+$")
# Ключ внутри HTML-строки скрипта: ' data-i18n="prev.meta">'
KEY_IN_HTML_RE = re.compile(
    r'data-i18n(?:-(?!vars\b)[a-z-]+)?="([^"]+)"')
JS_FIELD_RE = re.compile(r"\{(\w+)\}")

# Служебная кириллица: данные для сравнения, а не текст для человека.
# Новый кириллический литерал вне каталога сюда попадает только
# осознанно, с причиной.
ALLOWED = {
    "convert_to_md.py": frozenset({
        # Ремонт кириллицы PDF и детектор прозы: классы букв, буквы
        # для сравнения диапазонов и замены (docs/known-limitations.md;
        # CLAUDE.md: кириллические регексы не переписывать).
        r"[А-Яа-яЁё0-9:;<=>?@A-O]+",
        r"[А-Яа-яЁё0-9:;<=>?@A-S\x10-\x1f]+",
        r"ъ(?![еёюя])",
        "ЪЫЬ",
        r"])([а-яё]{2,})",
        "[А-ЯЁ",
        r"[А-Яа-яЁё]{2,}",
        r"[А-Яа-яЁё]{3,}",
        r"(?<=[а-яё])[0-9<=>A-O](?=[а-яё])",
        r"(?<=[А-ЯЁ])\+(?=[А-ЯЁ])",
        r"(?<=[А-ЯЁ])/(?=\s|$)",
        r"[А-Яа-яЁё]",
        r"^\s*(?:[а-яёa-z]\)|\d+[.)]|[-–—•*])\s",
        "а", "я", "ё", "ю", "Ч", "Я", "А", "Ё", "Ёё",
        # границы блока «Кириллица» (U+0400–U+04FF) в оценке декодировки
        "\u0400", "\u04ff",
        # Имя начертания шрифта: сравнивается с «regular» и «normal»
        "обычный",
        # Ответ «да» на вопрос о перезаписи в интерактивном режиме
        "д", "да",
    }),
    "install.ps1": frozenset({
        # Чистка профиля: прежняя строка-комментарий «# Конвертеры…»
        r"^\s*#\s*Конвертер(ы)? .*Markdown",
        # Ответ «да» на вопрос [Y/n] о пунктах меню
        "д", "Д", "да", "Да", "ДА",
    }),
}


@dataclass
class Tok:
    kind: str   # comment, string, template, regex, name, num, punct
    text: str
    line: int


def _short(text: str) -> str:
    text = " ".join(text.split())
    return repr(text if len(text) <= 60 else text[:57] + "...")


# --- Python ------------------------------------------------------------


def _fields(text: str) -> set[tuple[str, str | None, str]]:
    """Подстановки шаблона: (имя, преобразование, формат). Текст,
    который str.format не разбирает, — без подстановок: tr() без
    именованных аргументов отдаёт его как есть."""
    try:
        return {
            (name, conv, spec)
            for _, name, spec, conv in string.Formatter().parse(text)
            if name
        }
    except ValueError:
        return set()


def _module_value(tree: ast.Module, name: str) -> ast.expr | None:
    """Значение присваивания `name = ...` на уровне модуля."""
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == name
                for t in node.targets):
            return node.value
        if (isinstance(node, ast.AnnAssign) and node.value is not None
                and isinstance(node.target, ast.Name)
                and node.target.id == name):
            return node.value
    return None


def _is_str(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def _docstrings(tree: ast.Module) -> set[int]:
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                             ast.AsyncFunctionDef)):
            body = node.body
            if (body and isinstance(body[0], ast.Expr)
                    and _is_str(body[0].value)):
                out.add(id(body[0].value))
    return out


class _PyModule:
    def __init__(self, rel: str, source: str, errors: list) -> None:
        self.rel = rel
        self.source = source
        self.tree = ast.parse(source, rel)
        self.catalog: dict[str, str] = {}
        self.lines: dict[str, int] = {}
        self.catalog_node = _module_value(self.tree, "_RU")
        node = self.catalog_node
        if not isinstance(node, ast.Dict):
            errors.append((rel, 1, "нет каталога _RU = {...} на уровне "
                                   "модуля"))
            return
        for key, value in zip(node.keys, node.values):
            line = (key or value).lineno
            if not (_is_str(key) and _is_str(value)):
                errors.append((rel, line, "ключ и значение _RU – "
                                          "строковые литералы"))
                continue
            if key.value in self.catalog:
                errors.append((rel, line, "ключ _RU повторяется: "
                                          + _short(key.value)))
            self.catalog[key.value] = value.value
            self.lines[key.value] = line

    def aliases(self) -> dict[str, str]:
        """Имя в модуле -> файл другого проверяемого модуля:
        `import convert_to_md as core` -> {"core": "convert_to_md.py"}."""
        out = {}
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    rel = alias.name + ".py"
                    if rel in PY_FILES:
                        out[alias.asname or alias.name] = rel
        return out


def _check_catalog(mod: _PyModule, errors: list) -> None:
    for key, ru in mod.catalog.items():
        line = mod.lines[key]
        if _fields(key) != _fields(ru):
            errors.append((mod.rel, line, "подстановки ключа и перевода "
                                          "расходятся: " + _short(key)))
        if ru == key:
            errors.append((mod.rel, line, "перевод совпадает с ключом: "
                                          + _short(key)))
        if not ru.strip():
            errors.append((mod.rel, line, "пустой перевод: "
                                          + _short(key)))


def _check_tr_calls(mods: dict[str, _PyModule], errors: list) -> None:
    used: dict[str, set[str]] = {rel: set() for rel in mods}
    for mod in mods.values():
        aliases = mod.aliases()
        callee: set[int] = set()
        for node in ast.walk(mod.tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Name) and func.id == "tr":
                target = mod.rel
            elif (isinstance(func, ast.Attribute) and func.attr == "tr"
                    and isinstance(func.value, ast.Name)
                    and func.value.id in aliases):
                target = aliases[func.value.id]
            else:
                continue
            callee.add(id(func))
            where = (mod.rel, node.lineno)
            if len(node.args) != 1:
                errors.append((*where, "tr() ждёт один позиционный "
                                       "аргумент – шаблон"))
                continue
            arg = node.args[0]
            if isinstance(arg, ast.JoinedStr):
                errors.append((*where, "f-строка первым аргументом tr(): "
                                       "подстановки – именованными "
                                       "аргументами"))
                continue
            if not _is_str(arg):
                errors.append((*where, "первый аргумент tr() – не "
                                       "строковый литерал: "
                                       + ast.unparse(arg)))
                continue
            key = arg.value
            if target not in mods:
                continue
            used[target].add(key)
            if key not in mods[target].catalog:
                errors.append((*where, f"нет в каталоге _RU {target}: "
                                       + _short(key)))
            if any(kw.arg is None for kw in node.keywords):
                errors.append((*where, "**аргументы у tr(): подстановки "
                                       "не проверить"))
                continue
            names = {kw.arg for kw in node.keywords}
            want = {name for name, _, _ in _fields(key)}
            if names != want:
                errors.append((*where, "аргументы tr() не совпадают с "
                                       f"подстановками {sorted(want)}: "
                                       + _short(key)))
        # tr без вызова (передан как функция): ключ не проверить
        for node in ast.walk(mod.tree):
            bare = (
                isinstance(node, ast.Name) and node.id == "tr"
                and isinstance(node.ctx, ast.Load)
            ) or (
                isinstance(node, ast.Attribute) and node.attr == "tr"
                and isinstance(node.value, ast.Name)
                and node.value.id in aliases
            )
            if bare and id(node) not in callee:
                errors.append((mod.rel, node.lineno,
                               "tr без вызова: шаблон не проверить"))
    for rel, mod in mods.items():
        for key in mod.catalog:
            if key not in used[rel]:
                errors.append((rel, mod.lines[key],
                               "ключ каталога нигде не используется: "
                               + _short(key)))


def _check_py_cyrillic(mod: _PyModule, errors: list) -> None:
    allowed_ids = _docstrings(mod.tree)
    for name in ("_RU", "HELP_RU"):
        value = _module_value(mod.tree, name)
        if value is not None:
            allowed_ids |= {id(n) for n in ast.walk(value)}
    allowed = ALLOWED.get(mod.rel, frozenset())
    for node in ast.walk(mod.tree):
        if (_is_str(node) and CYR.search(node.value)
                and id(node) not in allowed_ids
                and node.value not in allowed):
            errors.append((mod.rel, node.lineno, "кириллица вне каталога "
                                                 "переводов: "
                                                 + _short(node.value)))
    readline = io.StringIO(mod.source).readline
    for tok in tokenize.generate_tokens(readline):
        if tok.type == tokenize.NAME and CYR.search(tok.string):
            errors.append((mod.rel, tok.start[0], "кириллица в имени: "
                                                  + tok.string))


def check_python(sources: dict[str, str]) -> list:
    errors: list = []
    mods = {}
    for rel, source in sources.items():
        try:
            mods[rel] = _PyModule(rel, source, errors)
        except SyntaxError as exc:
            errors.append((rel, exc.lineno or 1, f"не разобрать: {exc}"))
    for mod in mods.values():
        _check_catalog(mod, errors)
        _check_py_cyrillic(mod, errors)
    _check_tr_calls(mods, errors)
    return errors


# --- JavaScript --------------------------------------------------------

_JS_REGEX_AFTER = set("(,=:[!&|?{};+-*%<>~^")
_JS_REGEX_KEYWORDS = {
    "return", "typeof", "case", "do", "else", "in", "of", "new", "delete",
    "void", "throw", "instanceof", "yield", "await",
}
_JS_NAME = re.compile(r"[A-Za-z_$][\w$]*")
_JS_NUM = re.compile(r"\d[\w.]*")


def _js_string_end(code: str, i: int) -> int:
    quote, n = code[i], len(code)
    j = i + 1
    while j < n:
        ch = code[j]
        if ch == "\\":
            j += 2
            continue
        if ch == quote or ch == "\n":
            return j + 1 if ch == quote else j
        j += 1
    return n


def _js_braces_end(code: str, i: int) -> int:
    """Конец ${...} шаблона: i — позиция после «${»."""
    depth, n = 1, len(code)
    j = i
    while j < n:
        ch = code[j]
        if ch in "'\"":
            j = _js_string_end(code, j)
            continue
        if ch == "`":
            j = _js_template_end(code, j)
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return n


def _js_template_end(code: str, i: int) -> int:
    n = len(code)
    j = i + 1
    while j < n:
        ch = code[j]
        if ch == "\\":
            j += 2
            continue
        if ch == "`":
            return j + 1
        if code.startswith("${", j):
            j = _js_braces_end(code, j + 2)
            continue
        j += 1
    return n


def _js_regex_end(code: str, i: int) -> int:
    n = len(code)
    j, in_class = i + 1, False
    while j < n:
        ch = code[j]
        if ch == "\\":
            j += 2
            continue
        if ch == "\n":
            return j
        if ch == "[":
            in_class = True
        elif ch == "]":
            in_class = False
        elif ch == "/" and not in_class:
            j += 1
            break
        j += 1
    while j < n and code[j].isalpha():
        j += 1
    return j


def js_tokens(code: str, line: int = 1) -> list[Tok]:
    """Лексемы JS: хватает для npm/cli.js и скриптов окна (строки,
    шаблоны с ${...}, комментарии, регулярные выражения)."""
    out: list[Tok] = []
    prev: Tok | None = None
    i, n = 0, len(code)
    while i < n:
        ch = code[i]
        if ch.isspace():
            line += ch == "\n"
            i += 1
            continue
        if code.startswith("//", i):
            j = code.find("\n", i)
            j = n if j < 0 else j
            kind = "comment"
        elif code.startswith("/*", i):
            j = code.find("*/", i + 2)
            j = n if j < 0 else j + 2
            kind = "comment"
        elif ch in "'\"":
            j, kind = _js_string_end(code, i), "string"
        elif ch == "`":
            j, kind = _js_template_end(code, i), "template"
        elif ch == "/" and (
                prev is None
                or (prev.kind == "punct" and prev.text in _JS_REGEX_AFTER)
                or (prev.kind == "name"
                    and prev.text in _JS_REGEX_KEYWORDS)):
            j, kind = _js_regex_end(code, i), "regex"
        elif _JS_NAME.match(code, i):
            j, kind = _JS_NAME.match(code, i).end(), "name"
        elif ch.isdigit():
            j, kind = _JS_NUM.match(code, i).end(), "num"
        else:
            j, kind = i + 1, "punct"
        tok = Tok(kind, code[i:j], line)
        out.append(tok)
        if kind != "comment":
            prev = tok
        line += code.count("\n", i, j)
        i = j
    return out


_JS_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "b": "\b", "f": "\f",
               "v": "\v", "0": "\0"}


def js_string_value(text: str) -> str:
    """Значение строкового литерала JS или шаблона без ${...}."""
    body, out, i = text[1:-1], [], 0
    while i < len(body):
        ch = body[i]
        if ch != "\\":
            out.append(ch)
            i += 1
            continue
        nxt = body[i + 1:i + 2]
        if nxt == "u" and body[i + 2:i + 3] == "{":
            end = body.index("}", i)
            out.append(chr(int(body[i + 3:end], 16)))
            i = end + 1
        elif nxt == "u":
            out.append(chr(int(body[i + 2:i + 6], 16)))
            i += 6
        elif nxt == "x":
            out.append(chr(int(body[i + 2:i + 4], 16)))
            i += 4
        elif nxt == "\n":
            i += 2
        else:
            out.append(_JS_ESCAPES.get(nxt, nxt))
            i += 2
    return "".join(out)


class _JsObject(dict):
    """Объект-литерал словаря окна; lines — строка каждого ключа."""

    def __init__(self) -> None:
        super().__init__()
        self.lines: dict[str, int] = {}


def _js_literal(toks: list[Tok], i: int) -> tuple[object, int]:
    """Строка или объект {ключ: значение, ...} с позиции i (лексемы
    без комментариев); возвращает (значение, позицию за ним)."""
    tok = toks[i]
    if tok.kind == "string" or (tok.kind == "template"
                                and "${" not in tok.text):
        return js_string_value(tok.text), i + 1
    if tok.text != "{":
        raise ValueError(f"строка {tok.line}: в словаре ожидалась "
                         f"строка или объект, а не {tok.text!r}")
    obj = _JsObject()
    i += 1
    while toks[i].text != "}":
        key = toks[i]
        if key.kind == "string":
            name = js_string_value(key.text)
        elif key.kind == "name":
            name = key.text
        else:
            raise ValueError(f"строка {key.line}: ожидался ключ, а не "
                             f"{key.text!r}")
        if toks[i + 1].text != ":":
            raise ValueError(f"строка {key.line}: после ключа нет «:»")
        if name in obj:
            raise ValueError(f"строка {key.line}: ключ повторяется: "
                             f"{name}")
        value, i = _js_literal(toks, i + 2)
        obj[name] = value
        obj.lines[name] = key.line
        if toks[i].text == ",":
            i += 1
        elif toks[i].text != "}":
            raise ValueError(f"строка {toks[i].line}: ожидалась «,» "
                             "или «}»")
    return obj, i + 1


def _js_fields(value: object) -> set[str]:
    forms = value.values() if isinstance(value, dict) else [value]
    return {name for form in forms for name in JS_FIELD_RE.findall(form)}


class _Markup(HTMLParser):
    """Ключи разметки: (атрибут, ключ, строка, есть ли data-i18n-vars)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.keys: list[tuple[str, str, int, bool]] = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        line = self.getpos()[0]
        for attr in KEY_ATTRS:
            if attr in attrs:
                self.keys.append((attr, attrs[attr] or "", line,
                                  "data-i18n-vars" in attrs))


def _object_names(toks: list[Tok], i: int) -> set[str] | None:
    """Имена свойств объекта-литерала с позиции i («{»): {a: 1, b} ->
    {"a", "b"}; не объект — None."""
    if i >= len(toks) or toks[i].text != "{":
        return None
    names, depth = set(), 0
    for j in range(i, len(toks)):
        tok = toks[j]
        if tok.text in "([{" and tok.kind == "punct":
            depth += 1
        elif tok.text in ")]}" and tok.kind == "punct":
            depth -= 1
            if depth == 0:
                return names
        elif depth == 1 and tok.kind in ("name", "string") and (
                toks[j - 1].text in "{,"
                and toks[j + 1].text in (":", ",", "}")):
            names.add(js_string_value(tok.text)
                      if tok.kind == "string" else tok.text)
    return names


def check_html(rel: str, html: str) -> list:
    errors: list = []
    scripts = [
        (m.group(1), m.group(2), html.count("\n", 0, m.start(2)) + 1)
        for m in re.finditer(r"<script([^>]*)>(.*?)</script>", html,
                             re.S)
        if "src=" not in m.group(1)
    ]
    i18n = [s for s in scripts if re.search(r'\bid="i18n"', s[0])]
    if len(i18n) != 1:
        return [(rel, 1, 'нужен ровно один <script id="i18n"> со '
                         "словарём I18N")]
    _, code, base = i18n[0]
    toks = [t for t in js_tokens(code, base) if t.kind != "comment"]
    start = next((k for k in range(len(toks) - 2)
                  if toks[k].text == "I18N" and toks[k + 1].text == "="
                  and toks[k + 2].text == "{"), None)
    if start is None:
        return [(rel, base, "нет словаря const I18N = {...}")]
    try:
        words, end = _js_literal(toks, start + 2)
    except (ValueError, IndexError) as exc:
        return [(rel, base, f"словарь I18N не разобрать: {exc}")]
    if set(words) != {"en", "ru"}:
        return [(rel, words.lines.get(next(iter(words), ""), base),
                 "в I18N нужны ровно разделы en и ru")]
    en, ru = words["en"], words["ru"]
    for lang, other in ((en, ru), (ru, en)):
        name = "en" if lang is en else "ru"
        for key in lang:
            if key not in other:
                errors.append((rel, lang.lines[key],
                               f"ключ есть в {name}, но нет в "
                               f"{'ru' if name == 'en' else 'en'}: "
                               + key))
    for lang in (en, ru):
        for key, value in lang.items():
            if not isinstance(value, dict):
                continue
            forms = {frozenset(JS_FIELD_RE.findall(f))
                     for f in value.values()}
            if "other" not in value or len(forms) > 1:
                errors.append((rel, lang.lines[key],
                               "формы числа: нужна other и одинаковые "
                               "подстановки во всех формах: " + key))
    for key in set(en) & set(ru):
        if _js_fields(en[key]) != _js_fields(ru[key]):
            errors.append((rel, ru.lines[key], "подстановки en и ru "
                                               "расходятся: " + key))

    used: dict[str, int] = {}

    def use(key: str, line: int) -> None:
        used.setdefault(key, line)
        if key not in en or key not in ru:
            errors.append((rel, line, "ключа нет в словаре I18N "
                                      f"(en и ru): {key}"))

    markup = _Markup()
    markup.feed(html)
    for attr, key, line, has_vars in markup.keys:
        use(key, line)
        fields = _js_fields(en.get(key, ""))
        if fields and (attr != "data-i18n" or not has_vars):
            errors.append((rel, line, f"{attr}={key}: подстановки "
                                      f"{sorted(fields)} без значений"))

    spaces = {key.split(".", 1)[0] for key in en}
    for script in scripts:
        _, code, base = script
        toks = [t for t in js_tokens(code, base) if t.kind != "comment"]
        if script is i18n[0]:
            # сам словарь не считается обращением к ключам
            toks = toks[:start] + toks[end:]
        for k, tok in enumerate(toks):
            if tok.kind not in ("string", "template") or "${" in tok.text:
                continue
            value = js_string_value(tok.text)
            before = toks[k - 2:k]
            by_call = (
                len(before) == 2 and before[1].text == "("
                and before[0].text in ("t", "i18nBtn")
                and (k < 3 or toks[k - 3].text not in (".", "function"))
            )
            if by_call or (KEY_RE.match(value)
                           and value.split(".", 1)[0] in spaces):
                use(value, tok.line)
            for key in KEY_IN_HTML_RE.findall(value):
                use(key, tok.line)
            if (by_call and before[0].text == "t"
                    and value in en and k + 2 < len(toks)
                    and toks[k + 1].text == ","):
                given = _object_names(toks, k + 2)
                missing = _js_fields(en[value]) - (given or set())
                if given is not None and missing:
                    errors.append((rel, tok.line, f"t({value}): нет "
                                                  "значений для "
                                                  f"{sorted(missing)}"))
    for key in en:
        if key not in used:
            errors.append((rel, en.lines[key], "лишний ключ словаря: "
                                               "нигде не используется: "
                                               + key))
    return errors


def check_js_cyrillic(rel: str, code: str) -> list:
    """Кириллица в JS — только в комментариях и во втором аргументе
    t(en, ru)."""
    errors: list = []
    allowed = ALLOWED.get(rel, frozenset())
    stack: list[list] = []   # [скобка, это t(, номер аргумента]
    prev: list[Tok] = []
    for tok in js_tokens(code):
        if tok.kind == "comment":
            continue
        if tok.kind == "punct" and tok.text in "([{":
            is_t = (
                tok.text == "(" and prev and prev[-1].text == "t"
                and prev[-1].kind == "name"
                and not (len(prev) > 1
                         and prev[-2].text in (".", "function"))
            )
            stack.append([tok.text, is_t, 0])
        elif tok.kind == "punct" and tok.text in ")]}":
            if stack:
                stack.pop()
        elif (tok.kind == "punct" and tok.text == "," and stack
                and stack[-1][0] == "("):
            stack[-1][2] += 1
        if CYR.search(tok.text):
            frame = next((f for f in reversed(stack) if f[1]), None)
            in_ru = (tok.kind in ("string", "template")
                     and frame is not None and frame[2] == 1)
            value = (js_string_value(tok.text)
                     if tok.kind in ("string", "template") else tok.text)
            if not in_ru and value not in allowed:
                errors.append((rel, tok.line, "кириллица вне второго "
                                              "аргумента t(): "
                                              + _short(tok.text)))
        prev = prev[-1:] + [tok]
    return errors


# --- PowerShell --------------------------------------------------------

_PS_SQ = "'\u2018\u2019\u201a\u201b"    # кавычки, как ' для PowerShell
_PS_DQ = '"\u201c\u201d\u201e'
_PS_PUNCT = "(){}[];,|="


def _ps_sq_end(code: str, i: int) -> int:
    n = len(code)
    j = i + 1
    while j < n:
        if code[j] in _PS_SQ:
            if j + 1 < n and code[j + 1] in _PS_SQ:
                j += 2
                continue
            return j + 1
        j += 1
    return n


def _ps_sub_end(code: str, i: int) -> int:
    """Конец $( ... ) внутри строки: i — позиция после «$(»."""
    depth, n = 1, len(code)
    j = i
    while j < n:
        ch = code[j]
        if ch == "`":
            j += 2
            continue
        if ch in _PS_SQ:
            j = _ps_sq_end(code, j)
            continue
        if ch in _PS_DQ:
            j = _ps_dq_end(code, j)
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    return n


def _ps_dq_end(code: str, i: int) -> int:
    n = len(code)
    j = i + 1
    while j < n:
        ch = code[j]
        if ch == "`":
            j += 2
            continue
        if code.startswith("$(", j):
            j = _ps_sub_end(code, j + 2)
            continue
        if ch in _PS_DQ:
            if j + 1 < n and code[j + 1] in _PS_DQ:
                j += 2
                continue
            return j + 1
        j += 1
    return n


def ps_tokens(code: str) -> list[Tok]:
    """Лексемы PowerShell: комментарии (# и <# #>), строки в одинарных
    и двойных кавычках с $(...), here-строки, слова и знаки."""
    out: list[Tok] = []
    line, i, n = 1, 0, len(code)
    while i < n:
        ch = code[i]
        if ch.isspace() or ch == "\ufeff":
            line += ch == "\n"
            i += 1
            continue
        here = re.match("@([" + _PS_SQ + _PS_DQ + "])[ \t]*\r?\n",
                        code[i:i + 64])
        if code.startswith("<#", i):
            j = code.find("#>", i + 2)
            j, kind = (n if j < 0 else j + 2), "comment"
        elif ch == "#":
            j = code.find("\n", i)
            j, kind = (n if j < 0 else j), "comment"
        elif here:
            close = "[" + (_PS_DQ if here.group(1) in _PS_DQ
                           else _PS_SQ) + "]@"
            m = re.compile(r"\n" + close).search(code, i + here.end())
            j, kind = (m.end() if m else n), "string"
        elif ch in _PS_SQ:
            j, kind = _ps_sq_end(code, i), "string"
        elif ch in _PS_DQ:
            j, kind = _ps_dq_end(code, i), "string"
        elif ch in _PS_PUNCT:
            j, kind = i + 1, "punct"
        else:
            j = i
            while (j < n and not code[j].isspace()
                   and code[j] not in _PS_PUNCT + _PS_SQ + _PS_DQ):
                j += 1
            kind = "word"
        out.append(Tok(kind, code[i:j], line))
        line += code.count("\n", i, j)
        i = j
    return out


def _ps_string_value(text: str) -> str:
    """Содержимое строки без кавычек (here-строки — без @ и строк
    открытия и закрытия)."""
    if text.startswith("@"):
        return text.split("\n", 1)[1].rsplit("\n", 1)[0]
    return text[1:-1]


def check_ps_cyrillic(rel: str, code: str) -> list:
    """Кириллица в PowerShell — только в комментариях, во втором
    аргументе Select-Lang и в записи ru = '...' словаря языков."""
    errors: list = []
    allowed = ALLOWED.get(rel, frozenset())
    prev: list[Tok] = []
    for tok in ps_tokens(code):
        if tok.kind == "comment":
            continue
        if CYR.search(tok.text):
            ok = False
            if tok.kind == "string":
                ok = (
                    (len(prev) == 2 and prev[0].kind == "word"
                     and prev[0].text.lower() == "select-lang"
                     and prev[1].kind == "string")
                    or (len(prev) == 2 and prev[0].text.lower() == "ru"
                        and prev[1].text == "=")
                    or _ps_string_value(tok.text) in allowed
                )
            if not ok:
                errors.append((rel, tok.line, "кириллица вне второго "
                                              "аргумента Select-Lang: "
                                              + _short(tok.text)))
        prev = prev[-1:] + [tok]
    return errors


# --- Запуск --------------------------------------------------------------


def run(root: Path) -> list[str]:
    """Все проверки над файлами в root; список «файл:строка: текст»."""
    errors: list = []
    texts: dict[str, str] = {}
    for rel in (*PY_FILES, HTML_FILE, JS_FILE, PS_FILE):
        path = root / rel
        if not path.is_file():
            errors.append((rel, 1, "файл не найден"))
            continue
        texts[rel] = path.read_text(encoding="utf-8-sig")
    errors += check_python({r: texts[r] for r in PY_FILES if r in texts})
    if HTML_FILE in texts:
        errors += check_html(HTML_FILE, texts[HTML_FILE])
    if JS_FILE in texts:
        errors += check_js_cyrillic(JS_FILE, texts[JS_FILE])
    if PS_FILE in texts:
        errors += check_ps_cyrillic(PS_FILE, texts[PS_FILE])
    return [f"{rel}:{line}: {msg}" for rel, line, msg in sorted(
        set(errors), key=lambda e: (e[0], e[1], e[2]))]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Сверка каталогов переводов md-converters.")
    parser.add_argument("--root", type=Path, default=ROOT,
                        help="корень репозитория (по умолчанию – этот)")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    problems = run(args.root)
    for line in problems:
        print(line)
    if problems:
        print(f"i18n: нарушений – {len(problems)}")
        return 1
    print("i18n: нарушений нет")
    return 0


if __name__ == "__main__":
    sys.exit(main())

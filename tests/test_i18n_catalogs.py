"""tools/i18n_check.py: каталоги переводов, словарь окна и кириллица
вне переводов.

Проверка на репозитории обязана проходить. Каждое правило проверено
порчей копии файлов: одна порча – одно нарушение с файлом и строкой;
без правила тест краснеет.
"""
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from tools import i18n_check

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "i18n_check.py"
FILES = (*i18n_check.PY_FILES, i18n_check.HTML_FILE, i18n_check.JS_FILE,
         i18n_check.PS_FILE)
PWSH = shutil.which("pwsh")


def _copy(tmp_path: Path) -> Path:
    for rel in FILES:
        dest = tmp_path / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, dest)
    return tmp_path


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig")


def _spoil(root: Path, rel: str, subs) -> str:
    """Замены в копии файла; возвращает новый текст."""
    path = root / rel
    text = _read(path)
    for old, new in subs:
        assert text.count(old) >= 1, old
        text = text.replace(old, new, 1)
    path.write_text(text, encoding="utf-8")
    return text


def _line(text: str, anchor: str, nth: int = 1) -> int:
    pos = -1
    for _ in range(nth):
        pos = text.index(anchor, pos + 1)
    return text.count("\n", 0, pos) + 1


def test_repository_passes():
    r = subprocess.run(
        [sys.executable, str(TOOL)], capture_output=True, text=True,
        encoding="utf-8", timeout=120,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert r.stdout.strip().endswith("i18n: нарушений нет")


def test_copy_without_changes_passes(tmp_path):
    assert i18n_check.run(_copy(tmp_path)) == []


def test_cli_reports_file_line_and_exit_code(tmp_path):
    root = _copy(tmp_path)
    text = _spoil(root, "convert_to_md.py", [(
        "tr = md_i18n.translator(_RU)\n",
        'tr = md_i18n.translator(_RU)\n_X = tr("Brand new message")\n',
    )])
    line = _line(text, '_X = tr("Brand new message")')
    r = subprocess.run(
        [sys.executable, str(TOOL), "--root", str(root)],
        capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    assert r.returncode == 1
    assert (f"convert_to_md.py:{line}: нет в каталоге _RU "
            "convert_to_md.py: 'Brand new message'") in r.stdout


TR_LINE = "tr = md_i18n.translator(_RU)\n"

# (файл, замены, фрагмент сообщения, якорь строки, номер вхождения)
SPOILS = {
    # --- Python: вызовы tr() и каталог ---
    "py-key-not-in-catalog": (
        "convert_to_md.py",
        [(TR_LINE, TR_LINE + '_X = tr("Brand new message")\n')],
        "нет в каталоге _RU convert_to_md.py: 'Brand new message'",
        '_X = tr("Brand new message")', 1),
    "py-unused-key": (
        "convert_to_md.py",
        [("_RU = {\n",
          '_RU = {\n    "Unused message": "Неиспользуемое сообщение",\n')],
        "ключ каталога нигде не используется: 'Unused message'",
        '"Unused message"', 1),
    "py-fstring-argument": (
        "convert_to_md.py",
        [(TR_LINE, TR_LINE + '_X = tr(f"Converting {__name__} ...")\n')],
        "f-строка первым аргументом tr()",
        '_X = tr(f"', 1),
    "py-variable-argument": (
        "convert_to_md.py",
        [(TR_LINE, TR_LINE + "_X = tr(__name__)\n")],
        "первый аргумент tr() – не строковый литерал: __name__",
        "_X = tr(__name__)", 1),
    "py-placeholders-key-vs-ru": (
        "convert_to_md.py",
        [('"Готово: {target}{extra}"', '"Готово: {target}{more}"')],
        "подстановки ключа и перевода расходятся: "
        "'Done: {target}{extra}'",
        '"Done: {target}{extra}":', 1),
    "py-call-kwargs-vs-placeholders": (
        "convert_to_md.py",
        [('tr("Converting {name} ...", name=path.name)',
          'tr("Converting {name} ...", file=path.name)')],
        "аргументы tr() не совпадают с подстановками ['name']",
        'tr("Converting {name} ...", file=path.name)', 1),
    "py-untranslated": (
        "convert_to_md.py",
        [('"Готово: {target}{extra}"', '"Done: {target}{extra}"')],
        "перевод совпадает с ключом: 'Done: {target}{extra}'",
        '"Done: {target}{extra}":', 1),
    "py-duplicate-key": (
        "convert_to_md.py",
        [("_RU = {\n", '_RU = {\n    "Converting {name} ...": '
                      '"Конвертирую {name} ...",\n')],
        "ключ _RU повторяется: 'Converting {name} ...'",
        '"Converting {name} ...":', 2),
    "py-tr-without-call": (
        "convert_to_md.py",
        [(TR_LINE, TR_LINE + "_X = tr\n")],
        "tr без вызова: шаблон не проверить",
        "_X = tr\n", 1),
    "py-cyrillic-literal": (
        "convert_to_md.py",
        [(TR_LINE, TR_LINE + '_X = "Готово"\n')],
        "кириллица вне каталога переводов: 'Готово'",
        '_X = "Готово"', 1),
    "py-cyrillic-fstring": (
        "convert_to_md.py",
        [(TR_LINE, TR_LINE + '_X = f"Файл {__name__}"\n')],
        "кириллица вне каталога переводов: 'Файл'",
        '_X = f"Файл', 1),
    "py-cyrillic-name": (
        "convert_to_md.py",
        [(TR_LINE, TR_LINE + "_ГОТОВО = 1\n")],
        "кириллица в имени: _ГОТОВО",
        "_ГОТОВО = 1", 1),
    "gui-core-tr-checks-core-catalog": (
        "gui_server.py",
        [(TR_LINE, TR_LINE + '_X = core.tr("forbidden")\n')],
        "нет в каталоге _RU convert_to_md.py: 'forbidden'",
        '_X = core.tr("forbidden")', 1),
    "gui-tr-checks-own-catalog": (
        "gui_server.py",
        [(TR_LINE, TR_LINE + '_X = tr("Converting {name} ...", '
                             'name="x")\n')],
        "нет в каталоге _RU gui_server.py: 'Converting {name} ...'",
        '_X = tr("Converting', 1),
    "gui-cyrillic-literal": (
        "gui_server.py",
        [(TR_LINE, TR_LINE + '_X = "Привет"\n')],
        "кириллица вне каталога переводов: 'Привет'",
        '_X = "Привет"', 1),
    # --- окно: словарь I18N, разметка и скрипт ---
    "html-key-missing-in-ru": (
        "gui_static/index.html",
        [('    "foot.source": "Исходный код на GitHub",\n', "")],
        "ключ есть в en, но нет в ru: foot.source",
        '"foot.source": "Source on GitHub"', 1),
    "html-unused-key": (
        "gui_static/index.html",
        [('    "foot.source": "Source on GitHub",\n',
          '    "foot.source": "Source on GitHub",\n'
          '    "foot.extra": "Extra",\n'),
         ('    "foot.source": "Исходный код на GitHub",\n',
          '    "foot.source": "Исходный код на GitHub",\n'
          '    "foot.extra": "Лишнее",\n')],
        "лишний ключ словаря: нигде не используется: foot.extra",
        '"foot.extra": "Extra"', 1),
    "html-placeholders-en-vs-ru": (
        "gui_static/index.html",
        [("лимит {max} МБ", "лимит {limit} МБ")],
        "подстановки en и ru расходятся: alert.tooBig",
        '"alert.tooBig": "Файл', 1),
    "html-markup-unknown-key": (
        "gui_static/index.html",
        [('data-i18n="drop.title"', 'data-i18n="drop.titel"')],
        "ключа нет в словаре I18N (en и ru): drop.titel",
        'data-i18n="drop.titel"', 1),
    "html-script-unknown-key": (
        "gui_static/index.html",
        [('t("alert.tooBig",', 't("alert.tooLarge",')],
        "ключа нет в словаре I18N (en и ru): alert.tooLarge",
        't("alert.tooLarge"', 1),
    "html-script-missing-value": (
        "gui_static/index.html",
        [("{name: file.name,", "{nam: file.name,")],
        "t(alert.tooBig): нет значений для ['name']",
        'alert(t("alert.tooBig"', 1),
    "html-key-only-in-ternary": (
        "gui_static/index.html",
        [('dark ? "theme.light" : "theme.dark"',
          'dark ? "theme.light" : "theme.light"')],
        "лишний ключ словаря: нигде не используется: theme.dark",
        '"theme.dark": "Dark theme"', 1),
    # --- npm/cli.js: кириллица только во втором аргументе t() ---
    "js-cyrillic-in-first-argument": (
        "npm/cli.js",
        [("t('Done.', 'Готово.')", "t('Готово.', 'Готово.')")],
        "кириллица вне второго аргумента t(): \"'Готово.'\"",
        "t('Готово.', 'Готово.')", 1),
    "js-cyrillic-outside-t": (
        "npm/cli.js",
        [("function t(en, ru) {", "const GREETING = 'Привет';\n"
                                  "function t(en, ru) {")],
        "кириллица вне второго аргумента t(): \"'Привет'\"",
        "const GREETING", 1),
    # --- install.ps1: кириллица только во втором аргументе Select-Lang ---
    "ps-cyrillic-without-select-lang": (
        "install.ps1",
        [('$block = @"\n', 'Write-Host "Привет"\n$block = @"\n')],
        "кириллица вне второго аргумента Select-Lang: '\"Привет\"'",
        'Write-Host "Привет"', 1),
    "ps-cyrillic-in-first-argument": (
        "install.ps1",
        [('Select-Lang "Python 3.14 not found."',
          'Select-Lang "Python 3.14 не найден."')],
        "кириллица вне второго аргумента Select-Lang: "
        "'\"Python 3.14 не найден.\"'",
        'Select-Lang "Python 3.14 не найден."', 1),
    "ps-cyrillic-in-here-string": (
        "install.ps1",
        [("function tomd    {", "# Привет\nfunction tomd    {")],
        "кириллица вне второго аргумента Select-Lang: '@\"",
        '$block = @"', 1),
    "ps-dictionary-entry-not-ru": (
        "install.ps1",
        [("ru = 'Конвертировать в Markdown'",
          "de = 'Конвертировать в Markdown'")],
        "кириллица вне второго аргумента Select-Lang: "
        "\"'Конвертировать в Markdown'\"",
        "$menuTitles = [ordered]", 1),
}


@pytest.mark.parametrize("case", sorted(SPOILS))
def test_spoiled_copy_is_reported(tmp_path, case):
    rel, subs, fragment, anchor, nth = SPOILS[case]
    root = _copy(tmp_path)
    text = _spoil(root, rel, subs)
    want = f"{rel}:{_line(text, anchor, nth)}: "
    errors = i18n_check.run(root)
    assert any(e.startswith(want) and fragment in e for e in errors), (
        want + fragment, errors)


@pytest.mark.parametrize("rel, subs", [
    ("convert_to_md.py", [(TR_LINE, TR_LINE + "# Готово\n")]),
    ("npm/cli.js", [("function t(en, ru) {",
                     "// Привет, /* мир */ 'нет'\nfunction t(en, ru) {")]),
    ("install.ps1", [('$block = @"\n',
                      '# Привет "мир"\n<# Блок #>\n$block = @"\n')]),
    ("install.ps1", [('$block = @"\n',
                      'Write-Host (Select-Lang "Hi" "Привет")\n'
                      '$block = @"\n')]),
])
def test_cyrillic_in_comments_and_ru_argument_is_allowed(tmp_path, rel,
                                                          subs):
    root = _copy(tmp_path)
    _spoil(root, rel, subs)
    assert i18n_check.run(root) == []


def _gaps_are_blank(code: str, toks) -> None:
    pos = 0
    for tok in toks:
        j = code.index(tok.text, pos)
        assert not code[pos:j].strip("\ufeff \t\r\n"), (tok, code[pos:j])
        pos = j + len(tok.text)
    assert not code[pos:].strip()


def test_scanners_lose_nothing():
    """Лексемы покрывают весь код: между ними только пробелы. Иначе
    строка или комментарий разобраны не там, где кончаются."""
    js = _read(ROOT / i18n_check.JS_FILE)
    _gaps_are_blank(js, i18n_check.js_tokens(js))
    html = _read(ROOT / i18n_check.HTML_FILE)
    for m in re.finditer(r"<script[^>]*>(.*?)</script>", html, re.S):
        _gaps_are_blank(m.group(1), i18n_check.js_tokens(m.group(1)))
    ps = _read(ROOT / i18n_check.PS_FILE)
    _gaps_are_blank(ps, i18n_check.ps_tokens(ps))


# Трудные места разбора PowerShell: # и кавычки внутри строк, $( ) с
# вложенными строками, удвоенные и экранированные кавычки, блочный
# комментарий на две строки, here-строки, типографские кавычки.
TRICKY_PS = (
    "$a = 'it''s # не комментарий'   # комментарий с 'кавычкой'\n"
    "$b = \"x $('y' + \"з\") `\" и\"   <# блок\n"
    "комментарий #>\n"
    "$c = @\"\n"
    "\"цитата\" и 'апостроф' # не комментарий\n"
    "\"@\n"
    "$d = @'\n"
    "одиночные \"кавычки\" #\n"
    "'@\n"
    "Write-Host \u2018типографские\u2019 \u201cкавычки\u201d   # хвост\n"
    "$e = \"конец\"\n"
)


@pytest.mark.skipif(PWSH is None, reason="нужен pwsh")
@pytest.mark.parametrize("sample", ["install.ps1", "tricky"])
def test_powershell_scanner_matches_powershell(tmp_path, sample):
    """Сканер видит те же строки и комментарии с кириллицей, что
    токенизатор самого PowerShell, на тех же строках."""
    target = ROOT / i18n_check.PS_FILE
    if sample == "tricky":
        target = tmp_path / "tricky.ps1"
        target.write_text(TRICKY_PS, encoding="utf-8-sig")
    probe = tmp_path / "tokens.ps1"
    probe.write_text(
        "param([string]$Path)\n"
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\n"
        "$t = $null; $e = $null\n"
        "[void][System.Management.Automation.Language.Parser]::"
        "ParseFile($Path, [ref]$t, [ref]$e)\n"
        "\"errors=$($e.Count)\"\n"
        "foreach ($x in $t) { if ($x.Text -match '[\\u0400-\\u04FF]') {\n"
        "  '{0}|{1}' -f $x.Extent.StartLineNumber, $x.Kind } }\n",
        encoding="utf-8-sig",
    )
    r = subprocess.run(
        [PWSH, "-NoProfile", "-NonInteractive", "-File", str(probe),
         str(target)],
        capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    assert r.returncode == 0, r.stderr
    lines = r.stdout.splitlines()
    assert lines[0] == "errors=0"
    theirs = Counter()
    for row in lines[1:]:
        line, kind = row.split("|")
        theirs[int(line), "comment" if kind == "Comment"
               else "string"] += 1
    code = _read(target)
    mine = Counter((t.line, t.kind) for t in i18n_check.ps_tokens(code)
                   if i18n_check.CYR.search(t.text))
    assert sum(mine.values()) >= (10 if sample == "tricky" else 100)
    assert mine == theirs

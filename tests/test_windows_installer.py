import codecs
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PWSH = shutil.which("pwsh")
# Windows PowerShell 5.1 есть только на Windows; pwsh – и в Linux CI.
POWERSHELL = shutil.which("powershell")


@pytest.fixture(autouse=True)
def _no_lang_env(monkeypatch):
    """Язык задаёт сам тест: MD_CONVERTERS_LANG разработчика не мешает."""
    monkeypatch.delenv("MD_CONVERTERS_LANG", raising=False)


def _section(start: str, end: str) -> str:
    """Кусок install.ps1 между маркерами (без самого end)."""
    script = (ROOT / "install.ps1").read_text(encoding="utf-8-sig")
    i = script.index(start)
    return script[i:script.index(end, i)]


def _lang(lang: str = "") -> str:
    """Блок языка install.ps1, как при запуске с -Lang <lang>; пустой
    lang – запуск без -Lang. Блок смотрит $PSBoundParameters, поэтому
    куску без param() параметр «передаётся» вручную."""
    bound = f"$PSBoundParameters['Lang'] = '{lang}'\n" if lang else ""
    return f"$Lang = '{lang}'\n" + bound + _section(
        "# --- 0) Язык", "# Скрипту нужен PowerShell 7.2+")


def _head() -> str:
    """Начало install.ps1 с настоящим param(): справка, язык, проверки
    версии и флагов – до первого действия с системой."""
    script = (ROOT / "install.ps1").read_text(encoding="utf-8-sig")
    head = script[:script.index("# Папка комплекта =")]
    for word in ("& $python", "Set-Content", "Remove-Item", "New-Item",
                 "Set-ItemProperty"):
        assert word not in head, word
    return head + "exit 0\n"


def _run_pwsh(tmp_path: Path, body: str, *args: str, exe: str | None = None,
              prelude: bool = True) -> subprocess.CompletedProcess:
    """Только переданный кусок, в pwsh -NoProfile: профиль не читается
    и не пишется, настоящий install.ps1 не запускается. prelude=False –
    для куска со своим param() (он обязан идти первым)."""
    probe = tmp_path / "probe.ps1"
    probe.write_text(
        ("[Console]::OutputEncoding = [System.Text.Encoding]::UTF8\n"
         if prelude else "") + body,
        encoding="utf-8-sig",
    )
    cmd = [exe or PWSH, "-NoProfile", "-NonInteractive"]
    if exe == POWERSHELL:
        # У 5.1 на клиентской Windows политика по умолчанию Restricted.
        cmd += ["-ExecutionPolicy", "Bypass"]
    return subprocess.run(
        [*cmd, "-File", str(probe), *args],
        capture_output=True, text=True, encoding="utf-8", timeout=120,
    )


# Заглушка python: pip install отвечает кодом FAKE_PIP, всё прочее
# (импорт модулей) — FAKE_IMPORT. Вызовы копятся в $global:calls.
_FAKE_PYTHON = """
$global:calls = @()
$python = {
    $line = $args -join ' '
    $global:calls += $line
    if ($line -like '-m pip install*') {
        $global:LASTEXITCODE = [int]$env:FAKE_PIP
    } else {
        $global:LASTEXITCODE = [int]$env:FAKE_IMPORT
    }
}
$kit = 'C:\\kit'
"""


@pytest.mark.skipif(PWSH is None, reason="нужен pwsh")
@pytest.mark.parametrize("lang, done_msg, fail_msg", [
    ("ru", "Комплект установлен.", "Не удалось установить"),
    ("en", "md-converters installed.", "Could not install or import"),
])
@pytest.mark.parametrize("pip_code, ok", [(1, False), (0, True)])
def test_install_reports_pip_failure(tmp_path, monkeypatch, pip_code, ok,
                                     lang, done_msg, fail_msg):
    """c8: упавший pip не превращается в «Комплект установлен.».

    Импорт ранее стоявших модулей проходил и затирал $LASTEXITCODE
    ошибки pip — установщик рапортовал успех со старым пакетом.
    """
    block = _section("# --- 2)", "# --- 3)")
    monkeypatch.setenv("FAKE_PIP", str(pip_code))
    monkeypatch.setenv("FAKE_IMPORT", "0")
    done = _run_pwsh(tmp_path,
                     _lang(lang) + _FAKE_PYTHON + block + "\nexit 0\n")
    if ok:
        assert done.returncode == 0, done.stdout + done.stderr
        assert done_msg in done.stdout
    else:
        assert done.returncode == 1, done.stdout + done.stderr
        assert done_msg not in done.stdout
        assert fail_msg in done.stdout


@pytest.mark.skipif(PWSH is None, reason="нужен pwsh")
def test_profile_block_keeps_dollar_and_quotes_in_paths(
    tmp_path, monkeypatch
):
    """c9: путь с `$имя` и кавычками доходит до команды дословно.

    Пути вставлялись в профиль в двойных кавычках, и при запуске
    профиля `$null` из «C:\\папка с $null» раскрывался повторно.
    Исполняется только генератор $block; вызов & в функциях
    подменяется выводом аргументов — профиль не пишется.
    """
    # Генератор — всё между концом цикла чистки профиля и закрытием
    # here-string $block (граница общая для прежнего и нового кода).
    script = (ROOT / "install.ps1").read_text(encoding="utf-8-sig")
    start = script.index("\n}\n", script.index("$clean.Add($line)")) + 3
    gen = script[start:script.index('\n"@', start)] + '\n"@\n'
    assert "Set-Content" not in gen
    kit = "C:\\папка с $null и 'апостроф’ом"
    python = kit + "\\python.exe"
    monkeypatch.setenv("FAKE_KIT", kit)
    monkeypatch.setenv("FAKE_PY", python)
    body = (
        _lang() + "$python = $env:FAKE_PY\n$kit = $env:FAKE_KIT\n" + gen
        + "$probe = $block -replace '\\{\\s*&\\s', '{ Write-Output '\n"
        + "Invoke-Expression $probe\n"
        + "[Console]::Out.WriteLine((@(tomd) | ConvertTo-Json))\n"
    )
    done = _run_pwsh(tmp_path, body)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == [
        python, kit + "\\convert_to_md.py",
    ]


@pytest.mark.skipif(PWSH is None, reason="нужен pwsh")
@pytest.mark.parametrize("lang, env_before, seen", [
    ("ru", None, "ru"),
    ("en", "ru", "en"),
    ("", "ru", "ru"),
])
def test_smoke_conversion_follows_lang(tmp_path, monkeypatch, lang,
                                       env_before, seen):
    """Проверочная конвертация идёт на языке установки, а
    MD_CONVERTERS_LANG сессии после неё прежний: .\\install.ps1 из
    открытой сессии работает в её процессе."""
    if env_before:
        monkeypatch.setenv("MD_CONVERTERS_LANG", env_before)
    monkeypatch.setenv("FAKE_KIT", str(tmp_path))
    body = (
        _lang(lang)
        + "function Test-Path { $true }\n"
        + "$python = { $global:seen = \"$env:MD_CONVERTERS_LANG\" }\n"
        + "$kit = $env:FAKE_KIT\n"
        + _section("# --- 5)", "# --- 6)")
        + "[Console]::Out.WriteLine("
        + "\"$global:seen|$env:MD_CONVERTERS_LANG\")\n"
    )
    done = _run_pwsh(tmp_path, body)
    assert done.returncode == 0, done.stdout + done.stderr
    last = done.stdout.strip().splitlines()[-1]
    assert last == f"{seen}|{env_before or ''}"


@pytest.mark.skipif(PWSH is None, reason="нужен pwsh")
@pytest.mark.parametrize("lang, lang_line", [
    ("en", None),
    ("ru", 'if not defined MD_CONVERTERS_LANG set "MD_CONVERTERS_LANG=ru"'),
])
def test_menu_cmd_converts_in_install_language(tmp_path, lang, lang_line):
    """Пункты меню запускают sendto-convert.cmd. С -Lang ru он задаёт
    MD_CONVERTERS_LANG=ru, только если переменной нет: заданная
    пользователем главнее. Английский .cmd прежний."""
    body = (
        _lang(lang)
        + "$python = 'C:\\py\\python.exe'\n$kit = 'C:\\kit'\n"
        + "$cmdPath = 'C:\\kit\\sendto-convert.cmd'\n"
        + _section("$cmdLine = ", "    try {")
        + "[Console]::Out.WriteLine(($cmdText | ConvertTo-Json))\n"
    )
    done = _run_pwsh(tmp_path, body)
    assert done.returncode == 0, done.stdout + done.stderr
    text = json.loads(done.stdout.strip().splitlines()[-1])
    want = ["@echo off", "chcp 65001 >nul",
            '"C:\\py\\python.exe" "C:\\kit\\convert_to_md.py" %*',
            "echo.", "pause"]
    if lang_line:
        want.insert(2, lang_line)
    assert text.splitlines() == want


@pytest.mark.skipif(PWSH is None, reason="нужен pwsh")
@pytest.mark.parametrize("lang, args, hint", [
    ("en", "-m gui_server", "Help:  tomd --help"),
    ("ru", "-m gui_server --lang ru", "Справка:  tomd --help --lang ru"),
])
def test_gui_shortcut_and_help_hint_follow_lang(tmp_path, lang, args,
                                                hint):
    """Ярлык окна и последняя подсказка – на языке установки: иначе
    после -Lang ru окно с ярлыка открывалось по-английски, а команда
    из русской подсказки печатала английскую справку."""
    lines = (ROOT / "install.ps1").read_text(
        encoding="utf-8-sig").splitlines()
    shortcut = [s for s in lines if "$sc2.Arguments" in s]
    hint_line = [s for s in lines if '"Help:  tomd --help"' in s]
    assert len(shortcut) == len(hint_line) == 1
    body = (
        _lang(lang) + "$sc2 = @{}\n" + shortcut[0].strip() + "\n"
        + "[Console]::Out.WriteLine('ARGS=' + $sc2.Arguments)\n"
        + hint_line[0].strip() + "\n"
    )
    done = _run_pwsh(tmp_path, body)
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"ARGS={args}\n" in done.stdout, done.stdout
    assert done.stdout.rstrip().endswith(hint), done.stdout


def test_sendto_shortcut_gets_explicit_icon_location():
    script = (ROOT / "install.ps1").read_text(encoding="utf-8-sig")
    start = script.index("# --- 4-1) Send to")
    end = script.index("# --- 4-2)")
    sendto_block = script[start:end]

    assert "$lnk.IconLocation     = $iconValue" in sendto_block
    assert sendto_block.index("$lnk.IconLocation") < sendto_block.index(
        "$lnk.Save()",
    )
    assert "$check.IconLocation -ine $iconValue" in sendto_block


@pytest.mark.skipif(PWSH is None, reason="нужен pwsh")
@pytest.mark.parametrize("args, lang_env, msg", [
    (["-Menu", "-NoMenu"], None,
     "-Menu and -NoMenu cannot be used together. Choose one."),
    (["-Menu", "-NoMenu", "-Lang", "ru"], None,
     "Флаги -Menu и -NoMenu несовместимы. Выберите один."),
    (["-Lang", "RU", "-Menu", "-NoMenu"], None,
     "Флаги -Menu и -NoMenu несовместимы."),
    (["-Menu", "-NoMenu"], "ru_RU.UTF-8",
     "Флаги -Menu и -NoMenu несовместимы."),
    (["-Menu", "-NoMenu", "-Lang", "en"], "ru",
     "-Menu and -NoMenu cannot be used together."),
    (["-Lang", "de"], None, "-Lang requires en or ru."),
    (["-Lang", "de"], "ru", "Параметру -Lang нужно значение en или ru."),
    # Явный -Lang – целиком en или ru: имя файла или локаль на его месте
    # не включают русский (раньше доходило до проверки -Menu/-NoMenu).
    (["-Lang", "ru.pdf", "-Menu", "-NoMenu"], None,
     "-Lang requires en or ru."),
    (["-Lang", "ru_RU.UTF-8", "-Menu", "-NoMenu"], None,
     "-Lang requires en or ru."),
    (["-Lang", "en-GB", "-Menu", "-NoMenu"], "ru",
     "Параметру -Lang нужно значение en или ru."),
    # Явно пустой -Lang '' – тоже ошибка, а не язык окружения (раньше
    # if ($Lang) пропускал пустую строку до проверки -Menu/-NoMenu).
    (["-Lang", "", "-Menu", "-NoMenu"], None, "-Lang requires en or ru."),
    (["-Lang", "", "-Menu", "-NoMenu"], "ru",
     "Параметру -Lang нужно значение en или ru."),
])
def test_lang_param_and_env(tmp_path, monkeypatch, args, lang_env, msg):
    """-Lang выше MD_CONVERTERS_LANG, без обоих – английский. Проверка
    через настоящий param() и ранний выход до действий с системой."""
    if lang_env:
        monkeypatch.setenv("MD_CONVERTERS_LANG", lang_env)
    done = _run_pwsh(tmp_path, _head(), *args, prelude=False)
    assert done.returncode == 1, done.stdout + done.stderr
    assert msg in done.stdout, done.stdout


@pytest.mark.skipif(PWSH is None, reason="нужен pwsh")
def test_lang_is_not_positional(tmp_path):
    """«install.ps1 ru» – ошибка разбора, а не тихий -Lang ru."""
    done = _run_pwsh(tmp_path, _head(), "ru", "-Menu", "-NoMenu",
                     prelude=False)
    assert done.returncode != 0
    assert "-Menu" not in done.stdout, done.stdout


@pytest.mark.skipif(POWERSHELL is None, reason="нужен Windows PowerShell")
@pytest.mark.parametrize("args, msg, cmd", [
    ([], "PowerShell 7.2+ (pwsh) is required. Run:",
     "  pwsh -ExecutionPolicy Bypass -File .\\install.ps1\n"),
    (["-Lang", "ru"], "Нужен PowerShell 7.2+ (pwsh). Запустите так:",
     "  pwsh -ExecutionPolicy Bypass -File .\\install.ps1 -Lang ru\n"),
])
def test_windows_powershell_gets_pwsh_hint(tmp_path, args, msg, cmd):
    """В 5.1 вместо ошибок – подсказка про pwsh на выбранном языке."""
    done = _run_pwsh(tmp_path, _head(), *args, exe=POWERSHELL,
                     prelude=False)
    assert done.returncode == 1, done.stdout + done.stderr
    assert msg in done.stdout, done.stdout
    assert cmd in done.stdout, done.stdout


def test_nomenu_example_says_existing_items_are_removed():
    """-NoMenu снимает ранее добавленные пункты (подготовительная фаза
    4-pre идёт всегда). Пример обещал «контекстное меню не трогать» –
    после него пропадали оба ярлыка «Отправить» и записи реестра."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    script = (ROOT / "install.ps1").read_text(encoding="utf-8-sig")
    flat = " ".join(readme.split())
    assert ("# Install only the commands, remove previously added context "
            "menu items and # do not create new ones (CI / minimal): "
            "pwsh -ExecutionPolicy Bypass -File .\\install.ps1 -NoMenu"
            ) in flat
    assert ("# Установить только команды, удалить ранее добавленные пункты "
            "контекстного # меню и не создавать новые (CI / минимальная): "
            "pwsh -ExecutionPolicy Bypass -File .\\install.ps1 -NoMenu"
            ) in flat
    example = " ".join(_section(
        "install.ps1 -NoMenu\n", ".EXAMPLE").split())
    assert example == (
        "install.ps1 -NoMenu # Install the commands only; remove previously "
        "added menu items # and do not create new ones. # Установить только "
        "команды; удалить ранее добавленные пункты # и не создавать новые."
    )
    for text in (readme, script):
        assert "leave the context menu alone" not in text
        assert "контекстное меню не трогать" not in text


def test_install_ps1_keeps_bom():
    """Без BOM Windows PowerShell 5.1 читает файл как ANSI: на кириллице
    27 ошибок разбора, и подсказка про pwsh не показывается."""
    raw = (ROOT / "install.ps1").read_bytes()
    assert raw.startswith(codecs.BOM_UTF8)


@pytest.mark.skipif(POWERSHELL is None, reason="нужен Windows PowerShell")
def test_install_ps1_parses_in_windows_powershell():
    """Весь файл разбирается в 5.1: BOM и синтаксис без особенностей 7.x."""
    cmd = ("$e = $null; [void][System.Management.Automation.Language."
           "Parser]::ParseFile($env:INSTALL_PS1, [ref]$null, [ref]$e);"
           " $e.Count")
    done = subprocess.run(
        [POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", cmd],
        capture_output=True, text=True, timeout=120,
        env={**os.environ, "INSTALL_PS1": str(ROOT / "install.ps1")},
    )
    assert done.stdout.strip() == "0", done.stdout + done.stderr


# Подмена файловых и реестровых команд и вопроса: ничего не снимается,
# вызовы копятся. Функция в PowerShell важнее одноимённого командлета.
_FAKE_MENU = """
$global:removed = @()
function Test-Path { param([string]$LiteralPath) return $true }
function Remove-Item {
    param([string]$LiteralPath, [switch]$Recurse, [switch]$Force)
    $global:removed += $LiteralPath
}
function Read-Host { param([string]$Prompt) $global:prompt = $Prompt; 'n' }
$env:APPDATA = $env:FAKE_APPDATA
$Menu = $false
$NoMenu = $false
"""


@pytest.mark.skipif(PWSH is None, reason="нужен pwsh")
@pytest.mark.parametrize("lang, title, question, prompt", [
    ("en", "Convert to Markdown",
     "Add items to the File Explorer context menu?", "  Add them? [Y/n]"),
    ("ru", "Конвертировать в Markdown",
     "Хотите добавить пункты в контекстное меню Проводника?",
     "  Добавить? [Y/n]"),
])
def test_menu_follows_lang_and_cleanup_takes_both_names(
    tmp_path, monkeypatch, lang, title, question, prompt
):
    """Ярлык Send to называется на языке установки, а снимаются оба
    имени: после переустановки на другом языке (или с -NoMenu) в
    «Отправить» не остаётся второго пункта. Test-Path, Remove-Item и
    Read-Host подменены – реестр и папка SendTo не трогаются."""
    monkeypatch.setenv("FAKE_APPDATA", str(tmp_path / "appdata"))
    block = _section("# --- 4)", "if ($installMenu) {")
    body = (
        _lang(lang) + _FAKE_MENU + block
        + "[Console]::Out.WriteLine((ConvertTo-Json -Compress @{"
        + " removed = $global:removed; final = $finalLnk;"
        + " prompt = $global:prompt; menu = $installMenu }))\n"
    )
    done = _run_pwsh(tmp_path, body)
    assert done.returncode == 0, done.stdout + done.stderr
    out = json.loads(done.stdout.strip().splitlines()[-1])
    assert question in done.stdout
    assert out["prompt"] == prompt
    assert out["menu"] is False

    def ends(path: str, name: str) -> bool:
        return path.replace("\\", "/").endswith(f"SendTo/{name}.lnk")

    assert ends(out["final"], title)
    for name in ("Convert to Markdown", "Конвертировать в Markdown"):
        assert any(ends(p, name) for p in out["removed"]), out["removed"]

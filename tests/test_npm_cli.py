"""npm-обёртка npm/cli.js: язык сообщений и флаг --lang.

Python-окружение тесты не ставят. Копия cli.js лежит во временном
пакете без колеса: без готового окружения обёртка останавливается на
первой проверке пакета. «Готовое окружение» – маркер installed.json и
пустой python; вместо tomd-gui в нём копия node, которая читает
программу-зонд из stdin. Настоящего tomd нет, его запуск падает с
понятной ошибкой, где виден путь.
"""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
EXE = ".exe" if os.name == "nt" else ""

pytestmark = pytest.mark.skipif(NODE is None, reason="нужен node")

# Зонд для «tomd-gui»: кем запущен и какой язык получил.
_PROBE = (
    "const p = require('path');"
    "process.stdout.write(JSON.stringify({"
    "exe: p.basename(process.execPath, p.extname(process.execPath)),"
    "lang: process.env.MD_CONVERTERS_LANG || null}));"
)


@pytest.fixture(scope="module")
def pkg(tmp_path_factory) -> Path:
    """Пакет из одного cli.js, версия 0.0.1."""
    pkg = tmp_path_factory.mktemp("pkg")
    (pkg / "npm").mkdir()
    shutil.copy(ROOT / "npm" / "cli.js", pkg / "npm" / "cli.js")
    (pkg / "package.json").write_text('{"version": "0.0.1"}', "utf-8")
    return pkg


@pytest.fixture(scope="module")
def installed(tmp_path_factory):
    """Папка данных с «готовым» окружением версии 0.0.1."""
    home = tmp_path_factory.mktemp("home")
    bin_dir = home / "0.0.1" / "venv" / ("Scripts" if EXE else "bin")
    bin_dir.mkdir(parents=True)
    (home / "0.0.1" / "installed.json").write_text("{}", "utf-8")
    (bin_dir / f"python{EXE}").write_bytes(b"")
    gui = bin_dir / f"tomd-gui{EXE}"
    shutil.copy2(os.path.realpath(NODE), gui)
    yield home
    gui.unlink()  # копия node – около 100 МБ, не оставляем


def _run(pkg, home, *args, lang_env=None, stdin=""):
    env = {k: v for k, v in os.environ.items()
           if k.upper() != "MD_CONVERTERS_LANG"}
    env["MD_CONVERTERS_HOME"] = str(home)
    if lang_env is not None:
        env["MD_CONVERTERS_LANG"] = lang_env
    return subprocess.run(
        [NODE, str(pkg / "npm" / "cli.js"), *args],
        input=stdin, capture_output=True, text=True, encoding="utf-8",
        env=env, timeout=60,
    )


@pytest.mark.parametrize("args, lang_env, ru", [
    (["x.md"], None, False),
    (["--lang", "ru", "x.md"], None, True),
    (["x.md", "--lang=RU"], None, True),
    (["x.md"], "ru", True),
    (["x.md"], "ru_RU.UTF-8", True),
    (["--lang", "en", "x.md"], "ru", False),
    (["x.md"], "de", False),
])
def test_wrapper_messages_follow_lang(pkg, tmp_path, args, lang_env, ru):
    """Английский по умолчанию; --lang выше MD_CONVERTERS_LANG."""
    done = _run(pkg, tmp_path, *args, lang_env=lang_env)
    assert done.returncode == 1, done.stderr
    want = ("[md-converters] В пакете нет колеса Python" if ru else
            "[md-converters] No Python wheel found in the package")
    assert want in done.stderr, done.stderr


@pytest.mark.parametrize("args", [
    ["--lang", "de"], ["--lang"], ["--lang="], ["x.md", "--lang", "--"],
    # Значение – строго en или ru: «--lang ru.pdf» иначе снимал оба
    # токена и открывал окно вместо конвертации.
    ["--lang", "ru.pdf"], ["--lang=en-zz"],
    # Неверный флаг перед верным тоже ошибка.
    ["--lang", "de", "--lang", "ru"], ["--lang=xx", "--lang", "en"],
])
def test_bad_lang_value_is_an_error(pkg, tmp_path, args):
    done = _run(pkg, tmp_path, *args)
    assert done.returncode == 2, done.stderr
    assert "[error] --lang requires en or ru." in done.stderr
    done = _run(pkg, tmp_path, *args, lang_env="ru")
    assert done.returncode == 2, done.stderr
    assert "[ошибка] Флагу --lang нужно значение en или ru." in done.stderr


def test_first_lang_flag_wins(pkg, tmp_path):
    """Как peek_lang у tomd: действует первый флаг, и ошибка во втором
    уже на его языке."""
    done = _run(pkg, tmp_path, "--lang", "ru", "--lang", "de")
    assert done.returncode == 2, done.stderr
    assert "[ошибка] Флагу --lang нужно значение en или ru." in done.stderr
    done = _run(pkg, tmp_path, "--lang", "ru", "x.md", "--lang=en")
    assert "В пакете нет колеса Python" in done.stderr, done.stderr


_CLI_VALUE_FLAGS = re.compile(
    r"const TOMD_VALUE_FLAGS = new Set\(\[(.*?)\]\);", re.S)


def test_value_flags_match_tomd():
    """Флаги со значением в cli.js – те же, что у tomd: новый флаг
    иначе тихо развёл бы обёртку и ядро."""
    import convert_to_md

    src = (ROOT / "npm" / "cli.js").read_text(encoding="utf-8")
    m = _CLI_VALUE_FLAGS.search(src)
    assert m, "в cli.js нет TOMD_VALUE_FLAGS"
    flags = set(re.findall(r"'([^']+)'", m.group(1)))
    assert flags == set(convert_to_md._VALUE_FLAGS)


@pytest.mark.parametrize("flag", [
    "-o", "--output", "--only", "--pdf-tables", "--max-input-mb",
    "--max-url-mb", "--url-timeout", "--conversion-timeout",
])
@pytest.mark.parametrize("lang_args", [["--lang", "ru"], ["--lang=ru"]])
def test_lang_after_value_flag_stays_for_tomd(pkg, tmp_path, flag,
                                              lang_args):
    """«-o --lang ru x.md»: --lang остаётся tomd, как у split_lang с
    _VALUE_FLAGS (tomd скажет, что -o нужна папка). Обёртка его не
    снимает: иначе tomd получал «-o x.md» и принимал x.md за папку
    вывода."""
    done = _run(pkg, tmp_path, flag, *lang_args, "x.md")
    assert done.returncode == 1, done.stderr
    assert "No Python wheel found in the package" in done.stderr, \
        done.stderr


@pytest.mark.parametrize("args", [
    ["-o", "--lang", "de", "x.md"], ["--only", "--lang"],
    ["--pdf-tables", "--lang=xx"],
])
def test_lang_after_value_flag_is_not_checked(pkg, tmp_path, args):
    """Такой --lang обёртка не проверяет: это значение чужого флага,
    ошибку разбора выдаст tomd."""
    done = _run(pkg, tmp_path, *args)
    assert done.returncode == 1, done.stderr
    assert "No Python wheel found in the package" in done.stderr, \
        done.stderr


@pytest.mark.parametrize("args", [
    ["-fo", "--lang", "ru", "x.md"], ["-rfo", "--lang=ru", "x.md"],
    ["-fo", "--lang", "de", "x.md"],
])
def test_lang_after_short_group_ending_in_value_flag(pkg, tmp_path, args):
    """«-fo --lang ru x.md»: последний флаг группы – -o, tomd отдаст ему
    следующий токен. Раньше обёртка снимала --lang, и tomd принимал
    x.md за папку вывода."""
    done = _run(pkg, tmp_path, *args)
    assert done.returncode == 1, done.stderr
    assert "No Python wheel found in the package" in done.stderr, \
        done.stderr


@pytest.mark.parametrize("args", [
    ["-of", "--lang", "ru", "x.md"], ["-foout", "--lang=ru", "x.md"],
    ["-ofo", "--lang", "ru", "x.md"],
    # папка с пробелом – позиционный аргумент, --lang свой (07f522b)
    ["- Team memo", "--lang", "ru"], ["-x.o", "--lang", "ru"],
])
def test_lang_after_group_with_attached_value_is_taken(pkg, tmp_path,
                                                       args):
    """У -o уже есть значение в той же группе – --lang снова флаг
    обёртки."""
    done = _run(pkg, tmp_path, *args)
    assert done.returncode == 1, done.stderr
    assert "В пакете нет колеса Python" in done.stderr, done.stderr


def test_lang_after_flag_value_is_taken(pkg, tmp_path):
    """После «-o out» --lang снова флаг обёртки."""
    done = _run(pkg, tmp_path, "-o", "out", "--lang", "ru", "x.md")
    assert done.returncode == 1, done.stderr
    assert "В пакете нет колеса Python" in done.stderr, done.stderr
    done = _run(pkg, tmp_path, "-o", "--lang", "ru", "--lang", "ru",
                "x.md")
    assert "В пакете нет колеса Python" in done.stderr, done.stderr


def test_lang_flag_is_not_a_command(pkg, tmp_path):
    """--lang в любом месте не мешает --where и --version."""
    done = _run(pkg, tmp_path, "--lang", "ru", "--where")
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == str(tmp_path / "0.0.1")
    done = _run(pkg, tmp_path, "--version", "--lang=en")
    assert done.returncode == 0, done.stderr
    assert done.stdout == "md-converters 0.0.1 (npm)\n"


@pytest.mark.parametrize("args, lang_env, lang", [
    (["--lang", "ru"], None, "ru"),
    (["gui", "--lang=en"], "ru", "en"),
    (["gui"], "ru", "ru"),
    ([], None, None),
])
def test_lang_reaches_window(pkg, installed, args, lang_env, lang):
    """Один --lang открывает окно; язык идёт переменной окружения,
    без флага окружение не трогается."""
    done = _run(pkg, installed, *args, lang_env=lang_env, stdin=_PROBE)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {"exe": "tomd-gui", "lang": lang}


def test_files_go_to_tomd(pkg, installed):
    done = _run(pkg, installed, "--lang", "ru", "x.md")
    assert done.returncode == 1
    assert "[md-converters] Не запустился " in done.stderr, done.stderr
    assert f"tomd{EXE}: " in done.stderr
    done = _run(pkg, installed, "x.md")
    assert "[md-converters] Could not start " in done.stderr, done.stderr


@pytest.mark.skipif(shutil.which("npm") is None, reason="нужен npm")
def test_package_has_every_local_readme_link():
    """README в установленном пакете ссылается на docs/gui-guide.md и
    скриншоты: всё это должно лежать в архиве (package.json → files),
    иначе ссылка – в отсутствующий файл. --ignore-scripts: prepack
    пересобрал бы колесо и requirements.txt в рабочем дереве."""
    done = subprocess.run(
        [shutil.which("npm"), "pack", "--dry-run", "--json",
         "--ignore-scripts"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
        timeout=120,
    )
    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout)
    # npm 11+ – объект по имени пакета, раньше – список
    entry = report[0] if isinstance(report, list) else next(
        iter(report.values()))
    packed = {f["path"] for f in entry["files"]}
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    links = set(re.findall(r"\]\((docs/[^)#\s]+)", readme))
    assert "docs/gui-guide.md" in links
    assert links - packed == set()

"""Язык сообщений ядра: английский по умолчанию, русский по --lang ru
или MD_CONVERTERS_LANG=ru (md_i18n).

Английский вывод обязан остаться прежним дословно: на него опираются
тесты, окно и пользователи. Русский — из каталога convert_to_md._RU.
"""

import ast
import builtins
import json
import re
import string
from pathlib import Path

import pytest

import convert_to_md as c
import md_i18n

SOURCE = Path(c.__file__).read_text(encoding="utf-8")

# Однопиксельный PNG для data-URI в HTML.
PNG_1PX = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgAAAAAgAB"
    "VKJPXQAAAABJRU5ErkJggg=="
)


@pytest.fixture(autouse=True)
def _no_env_language(monkeypatch):
    # Язык задаёт сам тест: MD_CONVERTERS_LANG разработчика не мешает.
    monkeypatch.delenv(md_i18n.ENV_VAR, raising=False)


def _fields(template: str) -> set[tuple[str, str | None]]:
    return {
        (name, conv)
        for _, name, _, conv in string.Formatter().parse(template)
        if name is not None
    }


def _template(node: ast.expr) -> str | None:
    """Строковый литерал или f-строка как шаблон ({} вместо выражений)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(
            v.value if isinstance(v, ast.Constant) else "{}"
            for v in node.values
        )
    return None


def _calls(name: str) -> list[ast.Call]:
    return [
        node for node in ast.walk(ast.parse(SOURCE))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name) and node.func.id == name
    ]


# --- каталог -------------------------------------------------------------

def test_every_tr_call_has_a_catalog_entry_and_matching_kwargs():
    keys = set()
    for call in _calls("tr"):
        assert len(call.args) == 1, ast.unparse(call)
        key = call.args[0]
        assert isinstance(key, ast.Constant), ast.unparse(call)
        keys.add(key.value)
        # tr() форматирует шаблон, только если переданы подстановки:
        # шаблон с {} без них ушёл бы пользователю с фигурными скобками.
        kwargs = {kw.arg for kw in call.keywords}
        assert kwargs == {n for n, _ in _fields(key.value)}, ast.unparse(call)
    assert keys == set(c._RU), keys ^ set(c._RU)


def test_russian_entries_keep_placeholders_and_are_translated():
    for en, ru in c._RU.items():
        assert _fields(ru) == _fields(en), en
        assert ru != en, en


def test_user_messages_go_through_tr():
    # Сторож: новое сообщение литералом мимо каталога не уйдёт в
    # английском виде к пользователю, выбравшему русский.
    allowed = {
        # команда установки, переводить нечего
        '  pip install "markitdown[pdf,docx,pptx,xlsx,xls,outlook]'
        '>=0.1.9,<1.0.0"',
        "md-converters {}",  # --version
        "  - {}",            # пункт списка «Failed to process:»
    }
    bare = []
    for node in ast.walk(ast.parse(SOURCE)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        is_message = (
            isinstance(func, ast.Name)
            and func.id in ("print", "input", "ValueError")
        ) or (
            isinstance(func, ast.Attribute) and func.attr == "append"
            and isinstance(func.value, ast.Name)
            and func.value.id == "errors"
        )
        if not is_message:
            continue
        for arg in node.args:
            text = _template(arg)
            if text is not None and text not in allowed:
                bare.append(ast.unparse(node))
    assert bare == []


# --- выбор языка в командной строке --------------------------------------

@pytest.mark.parametrize("lang_args", [
    ["--lang", "ru"],
    ["--lang=ru"],
])
@pytest.mark.parametrize("flag_first", [True, False])
def test_lang_flag_switches_cli_to_russian(lang_args, flag_first, tmp_path,
                                           capsys):
    missing = tmp_path / "нет.html"
    rest = [str(missing), "--no-sandbox"]
    argv = lang_args + rest if flag_first else rest + lang_args

    assert c._main(argv) == 1

    assert capsys.readouterr().out == (
        f"[ошибка] Файл не найден: {missing.resolve()}\n"
    )
    assert md_i18n.get_lang() == "en"  # язык не пережил вызов _main


def test_env_switches_cli_to_russian(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv(md_i18n.ENV_VAR, "ru")
    missing = tmp_path / "missing.html"

    assert c._main([str(missing), "--no-sandbox"]) == 1

    assert capsys.readouterr().out == (
        f"[ошибка] Файл не найден: {missing.resolve()}\n"
    )


def test_lang_en_beats_env(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv(md_i18n.ENV_VAR, "ru")
    missing = tmp_path / "missing.html"

    assert c._main([str(missing), "--no-sandbox", "--lang", "en"]) == 1

    assert capsys.readouterr().out == (
        f"[error] File not found: {missing.resolve()}\n"
    )


def test_parse_errors_follow_lang_given_after_them(capsys):
    # --lang стоит после ошибочного флага: язык выбирается до разбора.
    assert c._main(["x.html", "--url-timeout", "nan", "--lang", "ru"]) == 2
    assert capsys.readouterr().out == (
        "[ошибка] --url-timeout должен быть конечным числом\n"
    )

    assert c._main(["--bogus", "--lang=ru"]) == 2
    assert capsys.readouterr().out == (
        "[ошибка] Некорректные аргументы: не распознано: --bogus\n"
    )


@pytest.mark.parametrize("argv, en, ru", [
    (["x.html", "-o"],
     "[error] Invalid arguments: argument -o/--output: "
     "expected one argument\n",
     "[ошибка] Некорректные аргументы: флагу -o/--output нужно "
     "значение\n"),
    (["--bogus", "x.html", "--zzz"],
     "[error] Invalid arguments: unrecognized arguments: --bogus --zzz\n",
     "[ошибка] Некорректные аргументы: не распознано: --bogus --zzz\n"),
    (["--force=true", "x.html"],
     "[error] Invalid arguments: argument -f/--force: ignored explicit "
     "argument 'true'\n",
     "[ошибка] Некорректные аргументы: флаг -f/--force не принимает "
     "значение 'true'\n"),
])
def test_argparse_reasons_are_translated(argv, en, ru, capsys):
    """Причина ошибки argparse – тоже на выбранном языке, а не только
    префикс; английский текст прежний дословно."""
    assert c._main(argv) == 2
    assert capsys.readouterr().out == en
    assert c._main(["--lang", "ru", *argv]) == 2
    assert capsys.readouterr().out == ru


@pytest.mark.parametrize("bad", [
    ["--lang", "de"],
    ["--lang=xx"],
    ["--lang="],
    ["--lang"],
])
def test_invalid_lang_is_an_argument_error(bad, monkeypatch, capsys):
    assert c._main(["x.html", *bad]) == 2
    assert capsys.readouterr().out == "[error] --lang requires en or ru.\n"

    monkeypatch.setenv(md_i18n.ENV_VAR, "ru")
    assert c._main(["x.html", *bad]) == 2
    assert capsys.readouterr().out == (
        "[ошибка] Флагу --lang нужно значение en или ru.\n"
    )


def test_valid_lang_is_not_an_error():
    for value in ("en", "ru"):
        assert c._parse(["x.html", "--lang", value])["errors"] == []


def _no_interactive(prompt=""):
    raise AssertionError(f"интерактивный режим: {prompt!r}")


@pytest.mark.parametrize("bad, ru", [
    (["--lang", "ru.pdf"], True),
    (["--lang=ru_report.docx"], True),
    (["--lang", "en-zz"], False),
])
def test_lang_value_is_exactly_en_or_ru(bad, ru, monkeypatch, capsys):
    """Имя файла на месте забытого значения – ошибка, а не язык: иначе
    «tomd --lang ru.pdf» уходил в интерактивный режим с кодом 0, ничего
    не сконвертировав. Выбор языка (peek_lang) мягкий, поэтому ошибка
    уже на языке, с которого начинается значение."""
    monkeypatch.setattr(builtins, "input", _no_interactive)
    assert c._main(bad) == 2
    assert capsys.readouterr().out == (
        "[ошибка] Флагу --lang нужно значение en или ru.\n" if ru
        else "[error] --lang requires en or ru.\n"
    )


@pytest.mark.parametrize("flags, ru", [
    (["--lang", "de", "--lang", "ru"], False),
    (["--lang=xx", "--lang", "en"], False),
    (["--lang", "ru", "--lang", "de"], True),
])
def test_every_lang_flag_is_checked(flags, ru, capsys):
    """argparse хранит последнее значение, peek_lang берёт первое:
    неверное значение не проходит молча ни на каком месте. Ошибка – на
    языке первого флага, если он верный, иначе на языке окружения."""
    assert c._main(["x.html", *flags]) == 2
    assert capsys.readouterr().out == (
        "[ошибка] Флагу --lang нужно значение en или ru.\n" if ru
        else "[error] --lang requires en or ru.\n"
    )


@pytest.mark.parametrize("lang_args", [["--lang", "ru"], ["--lang=ru"]])
def test_lang_between_files_converts_both(lang_args, tmp_path, capsys):
    """«tomd a.html --lang ru b.html»: раньше argparse обрывал список
    файлов на флаге – код 2, «unrecognized arguments: b.html» и ни
    одного .md."""
    a, b = tmp_path / "a.html", tmp_path / "b.html"
    a.write_text("<p>A</p>", encoding="utf-8")
    b.write_text("<p>B</p>", encoding="utf-8")

    assert c._main([str(a), *lang_args, str(b), "--no-sandbox"]) == 0

    out = capsys.readouterr().out
    assert "Конвертирую a.html ...\n" in out
    assert "Конвертирую b.html ...\n" in out
    assert "Итого: сконвертировано 2 из 2.\n" in out
    assert (tmp_path / "a.md").exists() and (tmp_path / "b.md").exists()


def test_lang_after_value_flag_does_not_become_its_value(monkeypatch,
                                                         capsys):
    """--lang вынимается до argparse, но не из-под флага со значением:
    иначе «-o --lang ru x.html» превращался в «-o x.html» – папка
    вывода x.html и интерактивный режим вместо ошибки. Язык ошибки –
    всё равно по этому --lang."""
    monkeypatch.setattr(builtins, "input", _no_interactive)
    assert c._main(["-o", "--lang", "ru", "x.html"]) == 2
    assert capsys.readouterr().out == (
        "[ошибка] Некорректные аргументы: флагу -o/--output нужно "
        "значение\n"
    )
    assert c._main(["x.html", "--only", "--lang=en"]) == 2
    assert capsys.readouterr().out == (
        "[error] Invalid arguments: argument --only: "
        "expected one argument\n"
    )


@pytest.mark.parametrize("group", ["-fo", "-rfo", "-ro"])
def test_lang_after_short_group_ending_in_value_flag(group, monkeypatch,
                                                      capsys):
    """«-fo --lang ru x.html»: последний флаг группы – -o, argparse
    отдаёт ему следующий токен. Раньше split_lang сверял предыдущий
    токен только целиком, снимал --lang, и x.html становилась папкой
    вывода – интерактивный режим с кодом 0 вместо ошибки."""
    monkeypatch.setattr(builtins, "input", _no_interactive)
    assert c._main([group, "--lang", "ru", "x.html"]) == 2
    assert capsys.readouterr().out == (
        "[ошибка] Некорректные аргументы: флагу -o/--output нужно "
        "значение\n"
    )


@pytest.mark.parametrize("argv, values, rest", [
    (["-fo", "--lang", "ru", "a"], [], ["-fo", "--lang", "ru", "a"]),
    (["-rfo", "--lang=ru"], [], ["-rfo", "--lang=ru"]),
    # -o не последний: остаток токена – его значение, --lang свободен
    (["-of", "--lang", "ru", "a"], ["ru"], ["-of", "a"]),
    # последний символ – o, но первый -o уже забрал «fo» как значение
    (["-ofo", "--lang", "ru"], ["ru"], ["-ofo"]),
    (["-foout", "--lang=ru"], ["ru"], ["-foout"]),
    (["-fo=out", "--lang", "ru"], ["ru"], ["-fo=out"]),
    (["-fr", "--lang", "ru"], ["ru"], ["-fr"]),
    (["--fo", "--lang", "ru"], ["ru"], ["--fo"]),
    # имя папки с пробелом – позиционный аргумент, как у argparse
    (["- Team memo", "--lang", "ru"], ["ru"], ["- Team memo"]),
    (["-x.o", "--lang", "ru"], ["ru"], ["-x.o"]),
])

def test_split_lang_short_flag_groups(argv, values, rest):
    """Группа коротких флагов ждёт значения, только если флаг со
    значением в ней последний – как разбирает argparse."""
    assert md_i18n.split_lang(argv, c._VALUE_FLAGS) == (values, rest)


def test_lang_after_group_with_attached_value_is_taken(tmp_path, capsys):
    """«-fo<папка> --lang ru a.html»: у -o уже есть значение, --lang –
    флаг языка."""
    a, out = tmp_path / "a.html", tmp_path / "out"
    a.write_text("<p>A</p>", encoding="utf-8")
    assert c._main([f"-fo{out}", "--lang", "ru", str(a),
                    "--no-sandbox"]) == 0
    assert "Конвертирую a.html ...\n" in capsys.readouterr().out
    assert (out / "a.md").exists()


def test_lang_after_double_dash_is_a_file_name():
    parsed = c._parse(["a.html", "--", "--lang", "ru", "--lang=en"])
    assert parsed["errors"] == []
    assert parsed["patterns"] == ["a.html", "--lang", "ru", "--lang=en"]


@pytest.mark.parametrize("argv, ru", [
    (["--help", "--lang", "de"], False),
    (["-h", "--lang", "ru", "--lang", "xx"], True),
    (["--version", "--lang", "ru.pdf"], True),
    (["--lang=", "--version"], False),
])
def test_help_and_version_check_lang_too(argv, ru, capsys):
    """Справка и версия выходят рано, но неверный --lang – всё равно
    ошибка с кодом 2, а не код 0."""
    assert c._main(argv) == 2
    assert capsys.readouterr().out == (
        "[ошибка] Флагу --lang нужно значение en или ru.\n" if ru
        else "[error] --lang requires en or ru.\n"
    )


def test_first_lang_flag_wins(tmp_path, capsys):
    missing = tmp_path / "missing.html"
    argv = [str(missing), "--no-sandbox", "--lang", "ru", "--lang=en"]
    assert c._main(argv) == 1
    assert capsys.readouterr().out == (
        f"[ошибка] Файл не найден: {missing.resolve()}\n"
    )


# --- справка --------------------------------------------------------------

def _help(argv, capsys) -> str:
    with pytest.raises(SystemExit) as exc:
        c._main(argv)
    assert exc.value.code == 0
    return capsys.readouterr().out


def test_help_is_english_by_default_and_russian_on_request(monkeypatch,
                                                           capsys):
    assert _help(["--help"], capsys) == c.__doc__ + "\n"
    assert _help(["--lang", "ru", "--help"], capsys) == c.HELP_RU + "\n"
    assert _help(["-h", "--lang=ru"], capsys) == c.HELP_RU + "\n"

    monkeypatch.setenv(md_i18n.ENV_VAR, "ru")
    assert _help(["-h"], capsys) == c.HELP_RU + "\n"
    assert _help(["-h", "--lang", "en"], capsys) == c.__doc__ + "\n"


def test_russian_help_lists_the_same_flags_in_the_same_column():
    # Колонка флагов: отступ 4, описание с 24-й позиции. Справки не
    # должны разойтись при добавлении флага в одну из них.
    column = re.compile(r"(?m)^    (-\S(?:.*?\S)?)(?:  +\S|$)")
    assert column.findall(c.HELP_RU) == column.findall(c.__doc__)
    assert "--lang LANG" in column.findall(c.__doc__)
    flag = re.compile(r"(?<![\w-])--?[a-z][\w-]*")
    assert set(flag.findall(c.HELP_RU)) == set(flag.findall(c.__doc__))


# --- дочерний процесс конвертации ----------------------------------------

def test_worker_payload_carries_current_language():
    opts = {"frontmatter": True, "keep_images": False, "tool": "tomd"}

    assert json.loads(c._worker_payload(opts))["lang"] == "en"
    with md_i18n.use_lang("ru"):
        assert json.loads(c._worker_payload(opts))["lang"] == "ru"


def test_worker_convert_applies_payload_language(monkeypatch, tmp_path):
    seen = []

    def fake_convert(path, target, opts, suffix, source_id):
        seen.append(md_i18n.get_lang())
        return "ok"

    monkeypatch.setattr(c, "_convert_file_to_target", fake_convert)
    payload = json.dumps({"frontmatter": True, "keep_images": False,
                          "tool": "tomd", "lang": "ru"})

    assert c._worker_convert([str(tmp_path / "in.html"),
                              str(tmp_path / "out.md"), ".html",
                              "path:abc", payload]) == 0
    assert seen == ["ru"]
    assert md_i18n.get_lang() == "en"


def test_sandbox_worker_speaks_russian(tmp_path, capsys):
    """Настоящий дочерний процесс (песочница по умолчанию, без
    --no-sandbox): и сообщения, и заглушка картинки в .md — по-русски.
    Переменной окружения нет, язык доходит только через настройки
    работника."""
    src = tmp_path / "pic.html"
    src.write_text(
        f'<p>x <img src="data:image/png;base64,{PNG_1PX}"></p>',
        encoding="utf-8",
    )

    assert c._main([str(src), "--lang", "ru"]) == 0

    out = capsys.readouterr().out
    assert "Конвертирую pic.html ...\n" in out
    assert "Готово: " in out
    md = (tmp_path / "pic.md").read_text(encoding="utf-8")
    assert "![встроенное изображение]()" in md


def test_sandbox_worker_language_beats_inherited_env(monkeypatch, tmp_path,
                                                     capsys):
    # Работник наследует MD_CONVERTERS_LANG=ru, но язык родителя — en.
    monkeypatch.setenv(md_i18n.ENV_VAR, "ru")
    src = tmp_path / "data.csv"
    src.write_text("col\nx\n", encoding="utf-8")

    assert c._main([str(src), "--lang", "en"]) == 0

    out = capsys.readouterr().out
    assert "Converting data.csv ...\n" in out
    assert "Done: " in out
    assert "Конвертирую" not in out


# --- прогон и итог ---------------------------------------------------------

def test_run_summary_english_unchanged_and_russian(tmp_path, capsys):
    data = tmp_path / "data.csv"
    data.write_text("col\nx\n", encoding="utf-8")
    missing = tmp_path / "missing.html"
    argv = [str(data), str(missing), "--no-sandbox", "--force"]

    assert c._main(argv) == 1
    assert capsys.readouterr().out == (
        "Converting data.csv ...\n"
        f"Done: {tmp_path / 'data.md'}\n"
        f"[error] File not found: {missing.resolve()}\n"
        "Total: converted 1 of 2, failed 1.\n"
        "Failed to process:\n"
        f"  - {missing}\n"
    )

    assert c._main(argv + ["--lang", "ru"]) == 1
    assert capsys.readouterr().out == (
        "Конвертирую data.csv ...\n"
        f"Готово: {tmp_path / 'data.md'}\n"
        f"[ошибка] Файл не найден: {missing.resolve()}\n"
        "Итого: сконвертировано 1 из 2, ошибок 1.\n"
        "Не удалось обработать:\n"
        f"  - {missing}\n"
    )


def test_skip_and_folder_messages_in_russian(tmp_path, capsys):
    data = tmp_path / "data.csv"
    data.write_text("col\nx\n", encoding="utf-8")
    assert c._main([str(data), "--no-sandbox"]) == 0
    capsys.readouterr()

    with md_i18n.use_lang("ru"):
        opts = c._build_opts(c._parse([str(data)]), None)
        assert c.convert_file(data, opts) == "skip"
        empty = tmp_path / "empty"
        empty.mkdir()
        assert c.scan_dir(empty, True, {".pdf"}) == []
        assert c.scan_dir(empty, False, {".pdf"}) == []

    assert capsys.readouterr().out == (
        "[пропуск] data.md уже есть (-f / --force для перезаписи)\n"
        f"[ошибка] В подпапках {empty} подходящих файлов не найдено.\n"
        f"[ошибка] В папке {empty} подходящих файлов не найдено.\n"
    )


# --- интерактивный режим --------------------------------------------------

def _fake_input(monkeypatch, answers):
    prompts = []
    replies = iter(answers)

    def fake_input(prompt=""):
        prompts.append(prompt)
        return next(replies)

    monkeypatch.setattr(builtins, "input", fake_input)
    return prompts


def test_interactive_mode_in_russian(monkeypatch, tmp_path, capsys):
    src = tmp_path / "doc.html"
    src.write_text("<h1>ok</h1>", encoding="utf-8")
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "doc.md").write_text(
        c.front_matter(src.name, title=None, tool="tomd",
                       source_path=str(src),
                       source_id=c._source_id_for_path(src)),
        encoding="utf-8",
    )
    prompts = _fake_input(monkeypatch, [f"{src} -o {out_dir}", "y", ""])
    runs = []
    monkeypatch.setattr(c, "run",
                        lambda items, opts: runs.append(opts["force"]))

    assert c._main(["--lang", "ru"]) == 0

    assert capsys.readouterr().out == (
        "=== Универсальный конвертер -> Markdown ===\n"
        "Введите файл, папку, маску или URL и нажмите Enter.\n"
        "Форматы: PDF, HTML, Word, Excel, PowerPoint, CSV и др.\n"
        "Примеры:  *   |   C:\\reports -r   |   https://site/page\n"
        "Пустая строка или Ctrl+C — выход.\n"
    )
    assert prompts == [
        "\nФайл> ",
        "1 файл(ов) уже имеют .md. "
        "Перезаписать? (y = да / Enter = пропустить): ",
        "\nФайл> ",
    ]
    assert runs == [True]


def test_interactive_lang_line_switches_rest_of_session(monkeypatch,
                                                        capsys):
    prompts = _fake_input(monkeypatch,
                          ["--lang ru", "x.pdf --pdf-tables bad", ""])

    assert c._main([]) == 0

    out = capsys.readouterr().out
    assert out.startswith("=== Universal converter -> Markdown ===\n")
    assert out.endswith(
        "[ошибка] Флагу --pdf-tables нужно значение auto или off.\n"
    )
    assert prompts == ["\nFile> ", "\nФайл> ", "\nФайл> "]
    assert md_i18n.get_lang() == "en"  # за пределы _main не ушло


@pytest.mark.parametrize("line, error", [
    ("--lang ru.pdf", "[ошибка] Флагу --lang нужно значение en или ru.\n"),
    ("--lang de", "[error] --lang requires en or ru.\n"),
    ("x.pdf --lang ru --lang xx",
     "[ошибка] Флагу --lang нужно значение en или ru.\n"),
])
def test_interactive_rejected_lang_keeps_session_language(line, error,
                                                          monkeypatch,
                                                          capsys):
    """Отклонённая строка не переключает язык сеанса: раньше после
    «--lang ru.pdf» с ошибкой приглашение становилось «Файл>». Текст
    самой ошибки – мягко по первому флагу, как у _main."""
    prompts = _fake_input(monkeypatch, [line, ""])

    assert c._main([]) == 0

    assert capsys.readouterr().out.endswith(error)
    assert prompts == ["\nFile> ", "\nFile> "]


# --- тексты внутри Markdown-результата ------------------------------------

def test_image_placeholder_follows_language():
    data_img = f"![](data:image/png;base64,{PNG_1PX})\n"
    phantom = "![](Picture 1.jpg)\n"

    assert c.tidy(data_img, keep_images=False) == "![embedded image]()\n"
    assert c.tidy(phantom, False, phantom_images=True) == (
        "![embedded image]()\n"
    )
    with md_i18n.use_lang("ru"):
        assert c.tidy(data_img, keep_images=False) == (
            "![встроенное изображение]()\n"
        )
        assert c.tidy(phantom, False, phantom_images=True) == (
            "![встроенное изображение]()\n"
        )
    # свой alt картинки не переводится
    assert c.tidy("![схема](data:image/png;base64,AAAA)\n", False) == (
        "![схема]()\n"
    )


def test_pdf_images_section_follows_language(tmp_path, monkeypatch):
    image = pytest.importorskip("PIL.Image")
    pdf = tmp_path / "pic.pdf"
    image.new("RGB", (24, 24), (200, 50, 50)).save(str(pdf), "PDF")

    assert c._pdf_images_markdown(pdf).startswith(
        "### Images from page 1\n\n"
        "![page 1, image 1](data:image/png;base64,"
    )
    with md_i18n.use_lang("ru"):
        assert c._pdf_images_markdown(pdf).startswith(
            "### Картинки страницы 1\n\n"
            "![страница 1, картинка 1](data:image/png;base64,"
        )

    monkeypatch.setattr(c, "_MAX_PDF_IMG_B64", 1)
    assert c._pdf_images_markdown(pdf) == (
        "_(remaining images omitted: size limit exceeded)_"
    )
    with md_i18n.use_lang("ru"):
        assert c._pdf_images_markdown(pdf) == (
            "_(картинки обрезаны: превышен лимит размера)_"
        )


def test_folder_named_like_flag_group_converts(tmp_path, monkeypatch):
    """Папка «- Team memo» с a.html и --lang после неё: конвертация
    проходит (на 07f522b – «не распознано: --lang ru», код 2)."""
    d = tmp_path / "- Team memo"
    d.mkdir()
    (d / "a.html").write_text("<p>x</p>", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert c._main(["- Team memo", "--lang", "ru", "--no-sandbox"]) == 0
    assert (d / "a.md").exists()

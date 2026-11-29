"""Язык сообщений md-converters: английский по умолчанию, русский по запросу.

Откуда берётся язык (по убыванию приоритета):

1. явный выбор в текущем контексте – use_lang() / set_lang(): флаг
   --lang у команды, заголовок X-Lang (или параметр lang) у запроса
   окна;
2. переменная окружения MD_CONVERTERS_LANG (en или ru);
3. английский.

Каталог переводов каждый модуль держит у себя: translator(_RU)
возвращает функцию tr(). Ключ каталога – английский шаблон дословно,
значение – русский вариант. Подстановки именованные ({name}),
str.format; литеральные фигурные скобки в шаблоне с подстановками
удваиваются ({{ }}). Без подстановок шаблон отдаётся как есть.

Язык хранится в contextvars: поток из пула (run_in_threadpool,
asyncio.to_thread) получает копию контекста запроса, поэтому
одновременные запросы окна на разных языках не мешают друг другу.
Дочерний процесс конвертации язык получает явно (параметр работника).
"""

from __future__ import annotations

import contextlib
import contextvars
import os
from collections.abc import (
    Callable, Collection, Generator, Mapping, Sequence,
)

LANGS = ("en", "ru")
DEFAULT_LANG = "en"
ENV_VAR = "MD_CONVERTERS_LANG"

_current: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "md_converters_lang", default=None)


def normalize(value: object) -> str | None:
    """'ru', 'RU', 'ru-RU', 'ru_RU.UTF-8' -> 'ru'; 'en-GB' -> 'en'.

    Всё остальное (пусто, другой язык, не строка) -> None.
    """
    if not isinstance(value, str):
        return None
    head = value.strip().lower().replace("_", "-")
    head = head.split("-", 1)[0].split(".", 1)[0]
    return head if head in LANGS else None


def env_lang() -> str:
    """Язык из MD_CONVERTERS_LANG или английский."""
    return normalize(os.environ.get(ENV_VAR)) or DEFAULT_LANG


def get_lang() -> str:
    """Язык текущего контекста: выбранный явно, иначе из окружения."""
    return _current.get() or env_lang()


def set_lang(value: object) -> contextvars.Token[str | None]:
    """Выбрать язык для текущего контекста.

    Неизвестное значение (None, 'de') – язык окружения. Возвращает
    токен для reset_lang().
    """
    return _current.set(normalize(value) or env_lang())


def reset_lang(token: contextvars.Token[str | None]) -> None:
    _current.reset(token)


@contextlib.contextmanager
def use_lang(value: object) -> Generator[str]:
    """Язык на время блока: with use_lang("ru"): ..."""
    token = set_lang(value)
    try:
        yield get_lang()
    finally:
        _current.reset(token)


def _wants_value(tok: str, value_flags: Collection[str]) -> bool:
    """Отдаст ли argparse токену tok следующий токен как значение.

    Да – флаг из value_flags целиком (-o, --only) или группа коротких
    флагов, где первый флаг со значением стоит последним: «-fo» – это
    -f и -o без значения. В «-ofoo», «-fofoo» и «-fo=x» значение -o –
    остаток токена, следующий токен свободен.
    """
    if tok in value_flags:
        return True
    if len(tok) < 2 or tok[0] != "-" or tok[1] == "-":
        return False
    if " " in tok:  # как argparse: с пробелом – позиционный («- Team memo»)
        return False
    for j in range(1, len(tok)):
        if tok[j] == "=":
            return False
        if not tok[j].isascii() or not tok[j].isalpha():
            return False
        if "-" + tok[j] in value_flags:
            return j == len(tok) - 1
    return False


def split_lang(argv: Sequence[str],
               value_flags: Collection[str] = ()) -> tuple[list[str],
                                                           list[str]]:
    """Все значения --lang из argv и argv без них: (значения, остаток).

    Понимает «--lang ru» и «--lang=ru» в любом месте среди файлов;
    после «--» не ищет. «--lang» без значения (в конце или перед
    другим флагом) даёт значение "" и следующий токен не забирает.
    «--lang» сразу после флага из value_flags (-o, --only…) остаётся
    в остатке: argparse сообщит, что тому флагу нужно значение, а не
    примет следующий токен за папку вывода. Так же – после группы
    коротких флагов, где флаг со значением последний (-fo, -rfo); см.
    _wants_value.
    """
    values: list[str] = []
    rest: list[str] = []
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok == "--":
            rest.extend(argv[i:])
            break
        is_lang = tok == "--lang" or tok.startswith("--lang=")
        if not is_lang or (i and _wants_value(argv[i - 1], value_flags)):
            rest.append(tok)
            i += 1
            continue
        if tok != "--lang":
            values.append(tok.split("=", 1)[1])
            i += 1
        elif i + 1 < len(argv) and not argv[i + 1].startswith("-"):
            values.append(argv[i + 1])
            i += 2
        else:
            values.append("")
            i += 1
    return values, rest


def peek_lang(argv: Sequence[str]) -> str | None:
    """Язык первого --lang из argv до полного разбора аргументов.

    Мягкий (normalize): нужен, чтобы сообщения разбора аргументов уже
    шли на выбранном языке, – и в «-o --lang ru», где флаг остаётся
    argparse (split_lang с value_flags). Строгую проверку значений
    делает разбор.
    """
    values, _ = split_lang(argv)
    return normalize(values[0]) if values else None


Translator = Callable[..., str]


def translator(catalog: Mapping[str, str]) -> Translator:
    """Функция tr(шаблон, **подстановки) для каталога модуля."""

    def tr(text: str, /, **kw: object) -> str:
        if get_lang() == "ru":
            text = catalog.get(text, text)
        return text.format(**kw) if kw else text

    tr.catalog = catalog  # type: ignore[attr-defined]  # для проверки
    return tr

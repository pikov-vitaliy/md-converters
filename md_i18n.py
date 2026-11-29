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
from collections.abc import Callable, Generator, Mapping, Sequence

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


def peek_lang(argv: Sequence[str]) -> str | None:
    """Значение --lang из argv до полного разбора аргументов.

    Понимает «--lang ru» и «--lang=ru»; после «--» не ищет. Нужен, чтобы
    сообщения разбора аргументов уже шли на выбранном языке.
    """
    for i, tok in enumerate(argv):
        if tok == "--":
            break
        if tok == "--lang" and i + 1 < len(argv):
            return normalize(argv[i + 1])
        if tok.startswith("--lang="):
            return normalize(tok.split("=", 1)[1])
    return None


Translator = Callable[..., str]


def translator(catalog: Mapping[str, str]) -> Translator:
    """Функция tr(шаблон, **подстановки) для каталога модуля."""

    def tr(text: str, /, **kw: object) -> str:
        if get_lang() == "ru":
            text = catalog.get(text, text)
        return text.format(**kw) if kw else text

    tr.catalog = catalog  # type: ignore[attr-defined]  # для проверки
    return tr

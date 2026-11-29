import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def _english_by_default(monkeypatch):
    # Тесты ждут язык по умолчанию — английский: MD_CONVERTERS_LANG=ru
    # в окружении разработчика не должна их ронять. Русский тест
    # включает сам (monkeypatch.setenv, --lang ru, md_i18n.use_lang).
    monkeypatch.delenv("MD_CONVERTERS_LANG", raising=False)

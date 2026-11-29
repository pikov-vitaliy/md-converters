"""Состав колеса Python: README ссылается на docs/gui-guide.md, и в
колесе (оно же лежит внутри пакета npm) руководство должно быть, а не
только в архиве npm."""
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
UV = shutil.which("uv")


@pytest.mark.skipif(UV is None, reason="нужен uv")
def test_wheel_has_gui_guide(tmp_path):
    done = subprocess.run(
        [UV, "build", "--wheel", "--out-dir", str(tmp_path), str(ROOT)],
        capture_output=True, text=True, encoding="utf-8", timeout=300,
    )
    assert done.returncode == 0, done.stderr
    wheels = list(tmp_path.glob("*.whl"))
    assert len(wheels) == 1, wheels
    with zipfile.ZipFile(wheels[0]) as whl:
        guides = [n for n in whl.namelist()
                  if n.endswith("/gui-guide.md")]
        assert len(guides) == 1, whl.namelist()
        data = whl.read(guides[0])
    assert data == (ROOT / "docs" / "gui-guide.md").read_bytes()

"""Тесты Web-GUI сервера.

Запускаются только если установлен fastapi (опциональная зависимость
[gui]). В CI без [gui] — пропускаются.
"""
import io
import json
import os
import tarfile
import zipfile
from collections import OrderedDict

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("uvicorn")

from fastapi.testclient import TestClient  # noqa: E402

import gui_server  # noqa: E402


@pytest.fixture(autouse=True)
def _english_window(monkeypatch):
    """Язык окна по умолчанию — английский, что бы ни стояло в
    окружении разработчика (MD_CONVERTERS_LANG) и что бы ни оставил
    main() в другом тесте."""
    monkeypatch.delenv("MD_CONVERTERS_LANG", raising=False)
    monkeypatch.setattr(gui_server, "_default_lang", None)


def _lang_headers(lang):
    """X-Lang, как его шлёт окно; None — без заголовка (по умолчанию)."""
    return {"X-Lang": lang} if lang else {}


@pytest.fixture
def client():
    """TestClient с localhost base_url (BLK-6+S1 middleware проходит)."""
    with TestClient(
        gui_server.app,
        base_url="http://127.0.0.1:8765",
    ) as c:
        yield c


def test_index_returns_html(client):
    """GET / возвращает HTML-страницу."""
    r = client.get("/")
    assert r.status_code == 200
    assert "md-converters" in r.text


def test_flags_defaults(client):
    """GET /api/flags возвращает значения по умолчанию."""
    r = client.get("/api/flags")
    assert r.status_code == 200
    data = r.json()
    assert data["force"] is False
    assert data["frontmatter"] is True
    assert data["pdf_tables"] == "auto"
    assert ".pdf" in data["supported_formats"]


def test_heartbeat(client):
    """POST /api/heartbeat возвращает ok."""
    r = client.post("/api/heartbeat")
    assert r.status_code == 200
    assert r.json() == {"ok": True}


def test_origin_check_rejects_non_localhost():
    """BLK-6: запрос не с localhost → 403."""
    with TestClient(gui_server.app) as c:
        r = c.get("/", headers={"host": "evil.com:8765"})
        assert r.status_code == 403


def test_origin_check_rejects_cross_site():
    """S1: Origin с внешнего сайта → 403."""
    with TestClient(
        gui_server.app,
        base_url="http://127.0.0.1:8765",
    ) as c:
        r = c.get(
            "/",
            headers={
                "host": "127.0.0.1:8765",
                "origin": "https://evil.com",
            },
        )
        assert r.status_code == 403


def test_origin_check_rejects_null_origin():
    """S1: Origin: null (sandbox-iframe / file://) → 403."""
    with TestClient(
        gui_server.app,
        base_url="http://127.0.0.1:8765",
    ) as c:
        r = c.get(
            "/",
            headers={
                "host": "127.0.0.1:8765",
                "origin": "null",
            },
        )
        assert r.status_code == 403


def test_convert_csv_file(client):
    """Конвертация CSV через upload → SSE с done."""
    csv_data = b"a,b\n1,2\n"
    files = {
        "files": ("test.csv", io.BytesIO(csv_data), "text/csv"),
    }
    r = client.post("/api/convert/files", files=files)
    assert r.status_code == 200
    body = r.text
    assert '"done"' in body
    assert "test.csv" in body
    assert "download_id" in body


def test_b1_form_params_actually_work(client):
    """B1: frontmatter=False передаётся через Form, не теряется."""
    csv_data = b"a,b\n1,2\n"
    files = {
        "files": ("b1test.csv", io.BytesIO(csv_data), "text/csv"),
    }
    data = {
        "frontmatter": "false",
        "force": "true",
    }
    r = client.post(
        "/api/convert/files", files=files, data=data
    )
    assert r.status_code == 200
    for line in r.text.split("\n"):
        line = line.strip()
        if line.startswith("data: ") and "done" in line:
            payload = json.loads(line[6:])
            dl_id = payload.get("download_id", "")
            assert dl_id, "download_id пустой"
            r2 = client.get(
                "/api/download",
                params={"dl_id": dl_id},
            )
            assert r2.status_code == 200
            content = r2.text
            # CSV → GFM таблица
            assert "| a | b |" in content or "a,b" in content
            # front-matter не должен генерироваться
            assert not content.startswith("---"), (
                "front-matter не должен генерироваться"
            )
            break


def test_download_works_after_tmpdir_cleanup(client):
    """B2: файл доступен для скачивания после удаления tmpdir."""
    csv_data = b"x,y\n3,4\n"
    files = {
        "files": ("b2test.csv", io.BytesIO(csv_data), "text/csv"),
    }
    r = client.post("/api/convert/files", files=files)
    assert r.status_code == 200
    for line in r.text.split("\n"):
        line = line.strip()
        if line.startswith("data: ") and "done" in line:
            payload = json.loads(line[6:])
            dl_id = payload.get("download_id", "")
            assert dl_id, "download_id пустой"
            r2 = client.get(
                "/api/download",
                params={"dl_id": dl_id},
            )
            assert r2.status_code == 200
            # CSV → GFM таблица
            assert "| x | y |" in r2.text or "x,y" in r2.text
            break


def test_h1_path_traversal_filename(client):
    """H1: имя файла с .. санитизируется до basename."""
    csv_data = b"h1test\n"
    files = {
        "files": (
            "..\\..\\evil.csv",
            io.BytesIO(csv_data),
            "text/csv",
        ),
    }
    r = client.post("/api/convert/files", files=files)
    assert r.status_code == 200
    # Файл должен быть сохранён как evil.csv
    assert "evil.csv" in r.text
    # Имя файла в SSE не должно содержать ..
    for line in r.text.split("\n"):
        line = line.strip()
        if line.startswith("data: ") and "done" in line:
            payload = json.loads(line[6:])
            # file field — только basename, без пути
            assert ".." not in payload.get("file", "")
            break


def test_download_not_found(client):
    """GET /api/download с несуществующим dl_id → 404."""
    r = client.get(
        "/api/download",
        params={"dl_id": "nonexistent123"},
    )
    assert r.status_code == 404


def _done_events(body):
    return [
        json.loads(p[6:])
        for p in body.split("\n\n")
        if p.strip().startswith("data: ")
        and json.loads(p.strip()[6:]).get("event") == "done"
    ]


def test_same_stem_batch_no_cross_assignment(client):
    """HIGH#1: файлы с ОДИНАКОВЫМ stem в батче не путают контент.

    report.csv + report.html + report.json — у каждого свой маркер;
    превью и скачивание каждого должны отдавать ИМЕННО его контент,
    а не чужой (раньше угадывание по stem отдавало report.md всем).
    """
    files = [
        ("files", ("report.csv",
                   io.BytesIO(b"m,v\nCSVUNIQUE,1\n"), "text/csv")),
        ("files", ("report.html",
                   io.BytesIO(b"<p>HTMLUNIQUE</p>"), "text/html")),
        ("files", ("report.json",
                   io.BytesIO(b'{"k":"JSONUNIQUE"}'),
                   "application/json")),
    ]
    r = client.post("/api/convert/files", files=files)
    assert r.status_code == 200
    dones = _done_events(r.text)
    assert len(dones) == 3
    markers = {
        "csv": "CSVUNIQUE",
        "html": "HTMLUNIQUE",
        "json": "JSONUNIQUE",
    }
    for d in dones:
        ext = d["file"].rsplit(".", 1)[-1]
        want = markers[ext]
        dl_id = d.get("download_id", "")
        assert dl_id, f"нет download_id для {d['file']}"
        content = client.get(
            "/api/download", params={"dl_id": dl_id}
        ).text
        assert want in content, (
            f"{d['file']}: ожидался {want}, получен чужой контент"
        )
        # И превью того же файла — его собственное
        assert want in d.get("preview", "")


def test_picked_folder_converts_in_place(
    client, tmp_path, monkeypatch
):
    """②: папка из родного диалога → .md рядом с исходниками."""
    (tmp_path / "alpha.csv").write_text(
        "m,v\nA,1\n", encoding="utf-8"
    )
    (tmp_path / "beta.html").write_text(
        "<p>B</p>", encoding="utf-8"
    )
    monkeypatch.setattr(gui_server, "_has_tkinter", lambda: True)
    monkeypatch.setattr(
        gui_server, "_native_pick", lambda kind: [str(tmp_path)]
    )
    r = client.post(
        "/api/convert/picked", data={"kind": "folder"}
    )
    assert r.status_code == 200
    made = sorted(p.name for p in tmp_path.glob("*.md"))
    assert made == ["alpha.md", "beta.md"]
    assert '"output"' in r.text


def test_picked_cancelled(client, monkeypatch):
    """②: отмена диалога → событие cancelled, без падений."""
    monkeypatch.setattr(gui_server, "_has_tkinter", lambda: True)
    monkeypatch.setattr(
        gui_server, "_native_pick", lambda kind: []
    )
    r = client.post(
        "/api/convert/picked", data={"kind": "files"}
    )
    assert r.status_code == 200
    assert "cancelled" in r.text


def test_url_endpoint_reads_form_not_query(client):
    """URL и флаги читаются из тела (Form), а не из query → не 422.

    Приватный адрес отвергается SSRF-контролем, но это SSE-error
    (200), а не 422 — значит Form-параметр url принят из тела.
    """
    r = client.post(
        "/api/convert/url", data={"url": "http://127.0.0.1:9/x"}
    )
    assert r.status_code == 200
    assert '"event"' in r.text


def _zip_id(body):
    for line in body.split("\n"):
        line = line.strip()
        if line.startswith("data: ") and '"zip"' in line:
            return json.loads(line[6:]).get("zip_id")
    return None


def test_zip_folder_preserves_tree_and_dedups(client):
    """③: папка из браузера → zip, структура и dedup сохранены."""
    files = [
        ("files", ("report.csv",
                   io.BytesIO(b"m,v\nA,1\n"), "text/csv")),
        ("files", ("report.html",
                   io.BytesIO(b"<p>B</p>"), "text/html")),
        ("files", ("data.json",
                   io.BytesIO(b'{"k":"C"}'), "application/json")),
    ]
    paths = [
        "proj/a/report.csv",
        "proj/a/report.html",
        "proj/b/data.json",
    ]
    r = client.post(
        "/api/convert/zip", files=files,
        data={"paths": json.dumps(paths)},
    )
    assert r.status_code == 200
    zid = _zip_id(r.text)
    assert zid
    zr = client.get("/api/download_zip", params={"zip_id": zid})
    assert zr.status_code == 200
    assert zr.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(zr.content))
    assert sorted(z.namelist()) == [
        "proj/a/report (2).md",
        "proj/a/report.md",
        "proj/b/data.md",
    ]


def test_zip_paths_traversal_sanitized(client):
    """③: '..'/абсолютные части в путях не дают выйти за дерево."""
    files = [
        ("files", ("x.csv",
                   io.BytesIO(b"a,b\n1,2\n"), "text/csv")),
    ]
    paths = ["../../evil/x.csv"]
    r = client.post(
        "/api/convert/zip", files=files,
        data={"paths": json.dumps(paths)},
    )
    assert r.status_code == 200
    zid = _zip_id(r.text)
    assert zid
    z = zipfile.ZipFile(io.BytesIO(
        client.get(
            "/api/download_zip", params={"zip_id": zid}
        ).content
    ))
    for n in z.namelist():
        assert ".." not in n
        assert not n.startswith("/")


def test_download_zip_not_found(client):
    """③: неизвестный zip_id → 404."""
    r = client.get(
        "/api/download_zip", params={"zip_id": "nope123"}
    )
    assert r.status_code == 404


def test_zip_upload_expands_to_md_zip(client):
    """Загрузка .zip: распаковка + конвертация каждого → .zip с .md."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("report.csv", "m,v\nA,1\n")
        z.writestr("sub/data.json", '{"k":"B"}')
    r = client.post(
        "/api/convert/files",
        files={"files": (
            "bundle.zip", io.BytesIO(buf.getvalue()),
            "application/zip",
        )},
    )
    assert r.status_code == 200
    zid = _zip_id(r.text)
    assert zid, "архив не дал zip_id"
    z = zipfile.ZipFile(io.BytesIO(
        client.get(
            "/api/download_zip", params={"zip_id": zid}
        ).content
    ))
    assert sorted(z.namelist()) == ["report.md", "sub/data.md"]


def test_zip_upload_per_file_download(client):
    """Загрузка .zip: у каждого файла свой download_id (по одному)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("a.csv", "m,v\nAAA,1\n")
        z.writestr("b.html", "<p>BBB</p>")
    r = client.post(
        "/api/convert/files",
        files={"files": (
            "bundle.zip", io.BytesIO(buf.getvalue()),
            "application/zip",
        )},
    )
    assert r.status_code == 200
    dones = _done_events(r.text)
    assert len(dones) == 2
    for d in dones:
        dl = d.get("download_id", "")
        assert dl, f"нет download_id у {d['file']}"
        content = client.get(
            "/api/download", params={"dl_id": dl}
        ).text
        marker = "AAA" if d["file"].endswith(".csv") else "BBB"
        assert marker in content


def test_zip_upload_to_outdir_copies(client, tmp_path):
    """Загрузка .zip с «Папкой вывода»: .md копируются туда, без zip."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("one.csv", "m,v\nA,1\n")
        z.writestr("sub/two.json", '{"k":"B"}')
    r = client.post(
        "/api/convert/files",
        files={"files": (
            "bundle.zip", io.BytesIO(buf.getvalue()),
            "application/zip",
        )},
        data={"out_dir": str(tmp_path)},
    )
    assert r.status_code == 200
    made = sorted(
        p.relative_to(tmp_path).as_posix()
        for p in tmp_path.rglob("*.md")
    )
    assert made == ["one.md", "sub/two.md"]
    # при заданной out_dir общий zip НЕ собирается
    assert not _zip_id(r.text)


def test_testclient_does_not_open_browser(monkeypatch):
    """Под TestClient lifespan НЕ открывает браузер и не авто-выключает.

    Иначе каждый тест/агент-аудитор открывал бы вкладку браузера
    (если порт 8765 занят запущенным GUI). Браузер/авто-выключение —
    только при реальном запуске main() (_SERVE_MODE)."""
    assert gui_server._SERVE_MODE is False
    called = {"b": False, "s": False}

    async def fake_b(port):
        called["b"] = True

    async def fake_s():
        called["s"] = True

    monkeypatch.setattr(gui_server, "_open_browser_when_ready", fake_b)
    monkeypatch.setattr(gui_server, "_auto_shutdown_check", fake_s)
    with TestClient(
        gui_server.app, base_url="http://127.0.0.1:8765"
    ):
        pass
    assert called["b"] is False
    assert called["s"] is False


def test_background_task_is_referenced():
    """A6: фоновая задача держится ссылкой, пока не завершится.

    event loop хранит на задачи только слабую ссылку — без своего
    множества сборщик мусора вправе убить задачу на середине, и
    авто-выключение молча перестало бы работать.
    """
    import asyncio as aio

    async def scenario():
        started = aio.Event()
        release = aio.Event()

        async def work():
            started.set()
            await release.wait()

        task = gui_server._spawn_background(work())
        await started.wait()
        # пока задача жива — ссылка на неё у модуля
        assert task in gui_server._background_tasks
        release.set()
        await task
        # завершилась — ссылка снята, утечки нет
        assert task not in gui_server._background_tasks

    aio.run(scenario())


def test_lifespan_spawns_through_tracker(monkeypatch):
    """A6: lifespan заводит задачи через отслеживаемый спавнер.

    Прямой asyncio.create_task оставлял бы задачи без ссылок — тест
    ловит именно проводку, а не только сам хелпер.
    """
    spawned = []

    def fake_spawn(coro):
        coro.close()  # не запускаем, только фиксируем вызов
        spawned.append(coro)
        return None

    monkeypatch.setattr(gui_server, "_SERVE_MODE", True)
    monkeypatch.setattr(gui_server, "_spawn_background", fake_spawn)
    with TestClient(
        gui_server.app, base_url="http://127.0.0.1:8765"
    ):
        pass
    assert len(spawned) == 2


def test_targz_upload_expands(client):
    """.tar.gz распаковывается и конвертируется в .md (stdlib)."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for nm, data in [("a.csv", b"m,v\nA,1\n"),
                         ("sub/b.html", b"<p>B</p>")]:
            info = tarfile.TarInfo(nm)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    r = client.post(
        "/api/convert/files",
        files={"files": (
            "bundle.tar.gz", io.BytesIO(buf.getvalue()),
            "application/gzip",
        )},
    )
    assert r.status_code == 200
    zid = _zip_id(r.text)
    assert zid, "tar.gz не дал zip_id"
    z = zipfile.ZipFile(io.BytesIO(
        client.get(
            "/api/download_zip", params={"zip_id": zid}
        ).content
    ))
    assert sorted(z.namelist()) == ["a.md", "sub/b.md"]


def test_7z_upload_expands(client, tmp_path):
    """.7z распаковывается и конвертируется в .md (py7zr)."""
    py7zr = pytest.importorskip("py7zr")
    arc = tmp_path / "bundle.7z"
    with py7zr.SevenZipFile(arc, "w") as z:
        z.writef(io.BytesIO(b"m,v\nC,1\n"), "c.csv")
        z.writef(io.BytesIO(b"<p>D</p>"), "d.html")
    r = client.post(
        "/api/convert/files",
        files={"files": (
            "bundle.7z", arc.read_bytes(),
            "application/x-7z-compressed",
        )},
    )
    assert r.status_code == 200
    zid = _zip_id(r.text)
    assert zid, "7z не дал zip_id"
    z = zipfile.ZipFile(io.BytesIO(
        client.get(
            "/api/download_zip", params={"zip_id": zid}
        ).content
    ))
    assert sorted(z.namelist()) == ["c.md", "d.md"]


def _case_clash_archive(kind, tmp_path):
    """Архив с Report.csv и report.csv (+ точный дубликат в zip)."""
    members = [("Report.csv", b"m,v\nFIRSTMARK,1\n"),
               ("report.csv", b"m,v\nSECONDMARK,1\n")]
    if kind == "zip":
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for nm, data in members:
                z.writestr(nm, data)
            with pytest.warns(UserWarning, match="Duplicate name"):
                z.writestr("report.csv", b"m,v\nTHIRDMARK,1\n")
        return "bundle.zip", buf.getvalue()
    if kind == "tar":
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tf:
            for nm, data in members:
                info = tarfile.TarInfo(nm)
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))
        return "bundle.tar", buf.getvalue()
    py7zr = pytest.importorskip("py7zr")
    arc = tmp_path / "bundle.7z"
    with py7zr.SevenZipFile(arc, "w") as z:
        for nm, data in members:
            z.writef(io.BytesIO(data), nm)
    return "bundle.7z", arc.read_bytes()


@pytest.mark.parametrize("kind", ["zip", "tar", "7z"])
def test_archive_case_only_names_keep_both(client, tmp_path, kind):
    """c2: имена, различающиеся только регистром, не теряют документ.

    На Windows Report.csv и report.csv — один файл: второй молча
    затирал первый ещё при распаковке (у 7z — уже в extractall).
    """
    name, data = _case_clash_archive(kind, tmp_path)
    r = client.post(
        "/api/convert/files",
        files={"files": (name, io.BytesIO(data), "application/x")},
    )
    assert r.status_code == 200
    want = ["FIRSTMARK", "SECONDMARK"]
    if kind == "zip":
        want.append("THIRDMARK")
    dones = _done_events(r.text)
    assert len(dones) == len(want)
    bodies = " ".join(
        client.get(f"/api/download?dl_id={d['download_id']}").text
        for d in dones
    )
    for marker in want:
        assert marker in bodies, f"{kind}: потерян {marker}"
    names = zipfile.ZipFile(io.BytesIO(client.get(
        "/api/download_zip", params={"zip_id": _zip_id(r.text)}
    ).content)).namelist()
    # в общем .zip имена различны и без учёта регистра
    assert len({n.lower() for n in names}) == len(want)


def test_extract_archive_caps_uncompressed_zip(tmp_path, monkeypatch):
    """M-1: zip сверх лимита распаковки обрывается потоково в _write
    (у zip/tar заголовочной проверки нет вовсе — спасает счётчик)."""
    z = tmp_path / "big.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("a.txt", "x" * (200 * 1024))
    monkeypatch.setattr(gui_server, "_MAX_UNCOMPRESSED", 100 * 1024)
    inner = tmp_path / "inner"
    inner.mkdir()
    with pytest.raises(ValueError):
        gui_server._extract_archive(z, inner)


def test_extract_archive_7z_forged_zero_header(tmp_path, monkeypatch):
    """M-1: подделанный заголовок 7z (uncompressed=0) НЕ обходит лимит —
    заголовочная проверка пропускается, но потоковый счётчик в _write
    всё равно отвергает бомбу."""
    py7zr = pytest.importorskip("py7zr")
    arc = tmp_path / "bomb.7z"
    with py7zr.SevenZipFile(arc, "w") as z:
        z.writef(io.BytesIO(b"x" * (300 * 1024)), "big.bin")

    class _Info:
        uncompressed = 0

    monkeypatch.setattr(
        py7zr.SevenZipFile, "archiveinfo", lambda self: _Info()
    )
    monkeypatch.setattr(gui_server, "_MAX_UNCOMPRESSED", 100 * 1024)
    inner = tmp_path / "inner"
    inner.mkdir()
    with pytest.raises(ValueError):
        gui_server._extract_archive(arc, inner)


@pytest.mark.parametrize("lang, text", [
    (None, "Could not extract the archive"),
    ("ru", "распаковать архив"),
])
def test_zip_over_cap_emits_error_event(client, monkeypatch, lang, text):
    """M-1 end-to-end: zip-бомба сверх лимита → чистое error-событие
    (status 200, без 500/обрыва стрима). _convert_archive ловит
    ValueError из _extract_archive и отдаёт его как ошибку SSE."""
    monkeypatch.setattr(gui_server, "_MAX_UNCOMPRESSED", 100 * 1024)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("big.txt", "x" * (200 * 1024))
    r = client.post(
        "/api/convert/files",
        files={"files": (
            "bomb.zip", io.BytesIO(buf.getvalue()),
            "application/zip",
        )},
        headers=_lang_headers(lang),
    )
    assert r.status_code == 200
    assert '"error"' in r.text
    assert text in r.text


def test_validate_out_dir_rejects_forbidden(tmp_path, monkeypatch):
    """S1 (BLOCKER): _validate_out_dir реально отклоняет запретную
    папку. Раньше raise был внутри try с except ValueError: pass —
    проверка молча проходила. (_FORBIDDEN — Windows-пути, поэтому
    подменяем на tmp_path для кроссплатформенного теста.)"""
    monkeypatch.setattr(
        gui_server, "_FORBIDDEN_OUT_DIRS", {tmp_path}
    )
    with pytest.raises(ValueError):
        gui_server._validate_out_dir(str(tmp_path))
    with pytest.raises(ValueError):
        gui_server._validate_out_dir(str(tmp_path / "sub" / "x"))
    assert gui_server._validate_out_dir("") is None


def test_safe_filename_rejects_dotdot():
    """S6: '.'/'..' как имя → unknown; путь сводится к basename."""
    assert gui_server._safe_filename("..") == "unknown"
    assert gui_server._safe_filename(".") == "unknown"
    assert gui_server._safe_filename("../../x.csv") == "x.csv"
    assert gui_server._safe_filename("a\\b\\c.pdf") == "c.pdf"


def test_origin_check_ipv6_and_case():
    """S2/S3: [::1] и Localhost (любой регистр) — 200, чужой — 403."""
    with TestClient(gui_server.app) as c:
        assert c.get(
            "/", headers={"host": "Localhost:8765"}
        ).status_code == 200
        assert c.get(
            "/", headers={"host": "LOCALHOST"}
        ).status_code == 200
        assert c.get(
            "/", headers={"host": "[::1]:8765"}
        ).status_code == 200
        assert c.get(
            "/", headers={"host": "evil.com"}
        ).status_code == 403


def test_insecure_ssl_flag_reaches_download(client, monkeypatch):
    """insecure_ssl=true → verify_ssl=False доходит до _download_url."""
    cap = {}

    def fake(url, timeout, max_bytes, allow_private,
             verify_ssl=True):
        cap["v"] = verify_ssl
        raise ValueError("stop")

    monkeypatch.setattr(gui_server.core, "_download_url", fake)
    r = client.post(
        "/api/convert/url",
        data={"url": "https://example.com/x",
              "insecure_ssl": "true"},
    )
    assert r.status_code == 200
    assert cap.get("v") is False


def test_ssl_verified_by_default(client, monkeypatch):
    """Без флага verify_ssl=True (строгая проверка по умолчанию)."""
    cap = {}

    def fake(url, timeout, max_bytes, allow_private,
             verify_ssl=True):
        cap["v"] = verify_ssl
        raise ValueError("stop")

    monkeypatch.setattr(gui_server.core, "_download_url", fake)
    client.post(
        "/api/convert/url", data={"url": "https://example.com/x"}
    )
    assert cap.get("v") is True


def test_url_without_outdir_leaves_no_file_in_cwd(
    client, tmp_path, monkeypatch
):
    """c6: URL без «Папки вывода» только скачивается.

    Ядро без out_dir пишет в Path.cwd() — раньше page.md оставался в
    рабочей папке сервера, хотя SSE показывал output=null.
    """
    import tempfile
    from types import SimpleNamespace

    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    monkeypatch.setattr(
        gui_server.core, "_convert_url_data",
        lambda url, opts: (
            SimpleNamespace(text_content="PAGEMARKER\n", title=None),
            url,
        ),
    )
    made = []
    real_mkdtemp = tempfile.mkdtemp

    def spy_mkdtemp(*args, **kwargs):
        made.append(real_mkdtemp(*args, **kwargs))
        return made[-1]

    monkeypatch.setattr(tempfile, "mkdtemp", spy_mkdtemp)
    r = client.post(
        "/api/convert/url", data={"url": "https://example.com/page"}
    )
    assert r.status_code == 200
    done = _done_events(r.text)[0]
    assert done["status"] == "ok"
    assert done["output"] is None
    assert list(cwd.iterdir()) == []
    got = client.get(f"/api/download?dl_id={done['download_id']}")
    assert "PAGEMARKER" in got.text
    # временная папка убрана после ответа
    assert made and not any(os.path.exists(p) for p in made)


# --- A1 (workplan): ValueError из _gui_opts → 400, не голый 500 ---

def _events(body):
    return [
        json.loads(p.strip()[6:])
        for p in body.split("\n\n")
        if p.strip().startswith("data: ")
    ]


def test_zip_folder_truncates_and_warns(client, monkeypatch):
    """A3: общий .zip не растёт без предела, отсечённое названо.

    В ③ отсечённый файл недостижим (download_id пустой, out_dir нет),
    поэтому предупреждение обязано перечислить потерянные имена.
    """
    monkeypatch.setattr(gui_server, "_MAX_ARCHIVE_FILES", 1)
    files = [
        ("files", ("a.csv", io.BytesIO(b"col\nAAA\n"), "text/csv")),
        ("files", ("b.csv", io.BytesIO(b"col\nBBB\n"), "text/csv")),
    ]
    r = client.post(
        "/api/convert/zip", files=files,
        data={"paths": json.dumps(["a.csv", "b.csv"])},
    )
    assert r.status_code == 200
    events = _events(r.text)
    zip_ev = [e for e in events if e.get("event") == "zip"][0]
    assert zip_ev["count"] == 1
    assert zip_ev["truncated"] is True
    errs = [e for e in events if e.get("event") == "error"]
    assert any("b.csv" in e.get("error", "") for e in errs)


def test_zip_folder_byte_limit_counts_utf8(client, monkeypatch):
    """A3: лимит .zip считает БАЙТЫ utf-8, а не символы.

    На кириллице байт вдвое больше, чем символов, — посимвольный
    счёт пропускал бы в ОЗУ примерно вдвое больше лимита. Порог
    подбираем строго между длиной в символах и в байтах.
    """
    payload = ("col\n" + "Я" * 200 + "\n").encode("utf-8")

    def run():
        return client.post(
            "/api/convert/zip",
            files=[("files", ("cyr.csv", io.BytesIO(payload),
                              "text/csv"))],
            data={"paths": json.dumps(["cyr.csv"]),
                  "frontmatter": "false"},
        )

    zip_ev = [
        e for e in _events(run().text) if e.get("event") == "zip"
    ][0]
    got = client.get(f"/api/download_zip?zip_id={zip_ev['zip_id']}")
    zf = zipfile.ZipFile(io.BytesIO(got.content))
    md = zf.read(zf.namelist()[0]).decode("utf-8")
    chars, byts = len(md), len(md.encode("utf-8"))
    assert byts > chars
    monkeypatch.setattr(
        gui_server, "_MAX_ARCHIVE_BYTES", (chars + byts) // 2
    )
    zip2 = [
        e for e in _events(run().text) if e.get("event") == "zip"
    ][0]
    # по символам файл бы прошёл, по байтам — отсекается
    assert zip2["count"] == 0
    assert zip2["truncated"] is True
    assert zip2["zip_id"] == ""


def test_zip_folder_skips_archives(client):
    """Архив внутри выбранной папки пропускается ЗАМЕТНО.

    Раньше он уходил в MarkItDown и давал пустую заглушку .md с
    временным путём сервера внутри — содержимое терялось молча.
    """
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as z:
        z.writestr("secret.csv", "col\nВНУТРИ_АРХИВА\n")
    files = [
        ("files", ("inner.zip", io.BytesIO(inner.getvalue()),
                   "application/zip")),
        ("files", ("doc.csv", io.BytesIO(b"col\nDOCOK\n"),
                   "text/csv")),
    ]
    r = client.post(
        "/api/convert/zip", files=files,
        data={"paths": json.dumps(["f/inner.zip", "f/doc.csv"])},
    )
    assert r.status_code == 200
    events = _events(r.text)
    errs = [e for e in events if e.get("event") == "error"]
    assert any("inner.zip" in e.get("file", "") for e in errs)
    zip_ev = [e for e in events if e.get("event") == "zip"][0]
    got = client.get(f"/api/download_zip?zip_id={zip_ev['zip_id']}")
    names = zipfile.ZipFile(io.BytesIO(got.content)).namelist()
    assert names == ["f/doc.md"]


@pytest.mark.parametrize("lang, text", [
    (None, "was not saved to the output folder"),
    ("ru", "не сохранён в папку вывода"),
])
def test_archive_outdir_mkdir_conflict_is_not_skip(
    client, tmp_path, lang, text
):
    """Занятый файлом путь — это ошибка записи, а не «уже есть».

    mkdir тоже кидает FileExistsError; в общем try он выдавался бы
    за «.md не перезаписан» — даже с включённым force. И не «ok»
    с пустым output (c7): несохранённый файл выглядел сохранённым.
    """
    (tmp_path / "sub").write_text("я файл, а не папка", encoding="utf-8")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("sub/one.csv", "m,v\nFRESH,1\n")
    r = client.post(
        "/api/convert/files",
        files={"files": (
            "bundle.zip", io.BytesIO(buf.getvalue()),
            "application/zip",
        )},
        data={"out_dir": str(tmp_path), "force": "true"},
        headers=_lang_headers(lang),
    )
    assert r.status_code == 200
    done = _done_events(r.text)[0]
    assert done["status"] == "fail"
    assert text in done["error"]
    assert not done.get("note")
    assert done["output"] is None
    # сам результат по-прежнему скачивается
    got = client.get(f"/api/download?dl_id={done['download_id']}")
    assert "FRESH" in got.text


def _dir_link(link, target):
    """Junction на Windows (без прав админа), симлинк — на прочих ОС."""
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link, target_is_directory=True)


@pytest.mark.parametrize("lang, text", [
    (None, "outside the output folder"),
    ("ru", "за пределы папки вывода"),
])
def test_archive_outdir_does_not_follow_junction(
    client, tmp_path, lang, text
):
    """c1: копия из архива не уходит наружу через junction в out_dir.

    В папке вывода заранее лежит подпапка-junction на соседний
    каталог; архив с sub/... писал .md туда (и создавал там папки).
    """
    out_dir = tmp_path / "out"
    outside = tmp_path / "outside"
    out_dir.mkdir()
    outside.mkdir()
    _dir_link(out_dir / "sub", outside)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("sub/one.csv", "m,v\nLEAKONE,1\n")
        z.writestr("sub/deep/two.csv", "m,v\nLEAKTWO,1\n")
    r = client.post(
        "/api/convert/files",
        files={"files": (
            "bundle.zip", io.BytesIO(buf.getvalue()),
            "application/zip",
        )},
        data={"out_dir": str(out_dir), "force": "true"},
        headers=_lang_headers(lang),
    )
    assert r.status_code == 200
    assert list(outside.iterdir()) == []  # ни файлов, ни папок снаружи
    dones = _done_events(r.text)
    assert len(dones) == 2
    for done in dones:
        assert done["status"] == "fail"
        assert text in done["error"]
        assert done["output"] is None
        assert done["download_id"]


def test_zip_folder_keeps_subfolder_structure(client):
    """A3: одинаковые имена в РАЗНЫХ подпапках не переименовываются."""
    files = [
        ("files", ("dup.csv",
                   io.BytesIO(b"col\nSUBAAA\n"), "text/csv")),
        ("files", ("dup.csv",
                   io.BytesIO(b"col\nSUBBBB\n"), "text/csv")),
    ]
    r = client.post(
        "/api/convert/zip", files=files,
        data={"paths": json.dumps(["top/a/dup.csv", "top/b/dup.csv"])},
    )
    assert r.status_code == 200
    zip_ev = [
        e for e in _events(r.text) if e.get("event") == "zip"
    ][0]
    got = client.get(f"/api/download_zip?zip_id={zip_ev['zip_id']}")
    names = zipfile.ZipFile(io.BytesIO(got.content)).namelist()
    assert sorted(names) == ["top/a/dup.md", "top/b/dup.md"]


def test_zip_folder_same_name_without_paths(client):
    """A3: без валидного paths одноимённые файлы не затирают друг друга."""
    files = [
        ("files", ("dup.csv",
                   io.BytesIO(b"col\nNOPATHA\n"), "text/csv")),
        ("files", ("dup.csv",
                   io.BytesIO(b"col\nNOPATHB\n"), "text/csv")),
    ]
    r = client.post(
        "/api/convert/zip", files=files, data={"paths": "не-json"},
    )
    assert r.status_code == 200
    zip_ev = [
        e for e in _events(r.text) if e.get("event") == "zip"
    ][0]
    assert zip_ev["count"] == 2
    got = client.get(f"/api/download_zip?zip_id={zip_ev['zip_id']}")
    zf = zipfile.ZipFile(io.BytesIO(got.content))
    bodies = " ".join(
        zf.read(n).decode("utf-8") for n in zf.namelist()
    )
    assert "NOPATHA" in bodies
    assert "NOPATHB" in bodies


def _archive_to_outdir(client, out_dir, force=False, lang=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("one.csv", "m,v\nFRESH,1\n")
    data = {"out_dir": str(out_dir)}
    if force:
        data["force"] = "true"
    return client.post(
        "/api/convert/files",
        files={"files": (
            "bundle.zip", io.BytesIO(buf.getvalue()),
            "application/zip",
        )},
        data=data,
        headers=_lang_headers(lang),
    )


@pytest.mark.parametrize("lang, log_text, note_text", [
    (None, "already exists", "was not overwritten"),
    ("ru", "уже есть", "не перезаписан"),
])
def test_archive_outdir_copy_respects_force(
    client, tmp_path, lang, log_text, note_text
):
    """A5: копия .md из архива уважает «Перезаписывать существующие».

    Раньше dest.write_text затирал существующий файл безусловно —
    вразрез с [skip]-семантикой ядра.
    """
    dest = tmp_path / "one.md"
    dest.write_text("РУЧНАЯ ПРАВКА", encoding="utf-8")

    r = _archive_to_outdir(client, tmp_path, lang=lang)
    assert r.status_code == 200
    assert dest.read_text(encoding="utf-8") == "РУЧНАЯ ПРАВКА"
    done = _done_events(r.text)[0]
    assert done["status"] == "skip"
    assert log_text in done["log"]
    # причина уходит в UI отдельным полем (без временных путей лога)
    assert note_text in done["note"]
    # сам результат всё равно доступен по кнопке скачивания
    assert done["download_id"]
    got = client.get(f"/api/download?dl_id={done['download_id']}")
    assert "FRESH" in got.text

    # с force — перезаписываем
    r2 = _archive_to_outdir(client, tmp_path, force=True, lang=lang)
    assert r2.status_code == 200
    assert "FRESH" in dest.read_text(encoding="utf-8")
    assert _done_events(r2.text)[0]["status"] == "ok"


def test_zip_store_evicts_by_total_bytes(monkeypatch):
    """A4: у _ZIP_STORE есть потолок в байтах, не только по числу.

    Пять больших архивов иначе держали бы сотни МБ в ОЗУ до
    выключения сервера (лимит был только на 5 записей).
    """
    monkeypatch.setattr(gui_server, "_ZIP_STORE", OrderedDict())
    monkeypatch.setattr(gui_server, "_MAX_ZIP_BYTES", 100)
    for i in range(4):
        gui_server._add_zip(f"z{i}", f"a{i}.zip", b"x" * 60)
    assert "z3" in gui_server._ZIP_STORE
    assert "z0" not in gui_server._ZIP_STORE
    total = sum(len(v[1]) for v in gui_server._ZIP_STORE.values())
    assert total <= 100


def test_zip_store_purges_expired(client, monkeypatch):
    """A4: архив старше TTL не отдаётся и освобождает память."""
    monkeypatch.setattr(gui_server, "_ZIP_STORE", OrderedDict())
    monkeypatch.setattr(gui_server, "_ZIP_TTL", 0)
    gui_server._add_zip("old", "old.zip", b"PK-stub")
    r = client.get("/api/download_zip?zip_id=old")
    assert r.status_code == 404
    assert gui_server._ZIP_STORE == {}


def test_download_bytes_limit_counts_utf8(monkeypatch):
    """A4: лимит _downloads тоже в байтах utf-8, а не в символах."""
    monkeypatch.setattr(gui_server, "_downloads", OrderedDict())
    monkeypatch.setattr(gui_server, "_MAX_DL_BYTES", 100)
    # Две записи по 30 символов кириллицы: 60 символов (лимит НЕ
    # превышен) против 120 байт (превышен вдвое). Посимвольный счёт
    # оставил бы обе, побайтовый вытесняет старую.
    gui_server._add_download("a", "a.md", "Я" * 30)
    gui_server._add_download("b", "b.md", "Я" * 30)
    assert "a" not in gui_server._downloads
    assert "b" in gui_server._downloads


def test_downloads_evict_by_total_bytes(monkeypatch):
    """A8: вытеснение по суммарному размеру не падает с ValueError.

    _downloads.popitem() отдаёт ПАРУ (ключ, значение); прежняя
    распаковка в три цели роняла ValueError, как только сумма
    контента переваливала _MAX_DL_BYTES — прямо в SSE-генераторе.
    """
    monkeypatch.setattr(gui_server, "_downloads", OrderedDict())
    monkeypatch.setattr(gui_server, "_MAX_DL_BYTES", 100)
    for i in range(4):
        gui_server._add_download(f"id{i}", f"f{i}.md", "x" * 60)
    # старые вытеснены, последний на месте, лимит соблюдён
    assert "id3" in gui_server._downloads
    assert "id0" not in gui_server._downloads
    total = sum(
        len(v[1]) for v in gui_server._downloads.values()
    )
    assert total <= 100


def test_same_filename_batch_keeps_both(client):
    """A2: два файла с ОДИНАКОВЫМ именем не затирают друг друга.

    Раньше оба upload'а писались в tmpdir/<имя> — второй перезаписывал
    первый ещё до конвертации, и оба результата содержали контент
    второго файла (тихая потеря данных).
    """
    files = [
        ("files", ("dup.csv",
                   io.BytesIO(b"col\nFIRSTUNIQUE\n"), "text/csv")),
        ("files", ("dup.csv",
                   io.BytesIO(b"col\nSECONDUNIQUE\n"), "text/csv")),
    ]
    r = client.post("/api/convert/files", files=files)
    assert r.status_code == 200
    dones = _done_events(r.text)
    assert len(dones) == 2
    previews = " ".join(d.get("preview", "") for d in dones)
    assert "FIRSTUNIQUE" in previews
    assert "SECONDUNIQUE" in previews
    # и скачивание каждого отдаёт СВОЙ контент
    bodies = []
    for d in dones:
        dl_id = d.get("download_id", "")
        assert dl_id
        got = client.get(f"/api/download?dl_id={dl_id}")
        assert got.status_code == 200
        bodies.append(got.text)
    assert any("FIRSTUNIQUE" in b for b in bodies)
    assert any("SECONDUNIQUE" in b for b in bodies)


# UNC-путь отвергается на любой ОС, а список запретных корней
# (_FORBIDDEN_OUT_DIRS) — чисто windows-овый: на ubuntu-раннере
# "C:\Windows" — обычное относительное имя, и проверка не срабатывает.
_BAD_OUT_DIR = "\\\\server\\share"


def test_bad_out_dir_returns_400_files(client):
    """Недопустимая папка вывода в /files → 400 с текстом причины."""
    files = {
        "files": ("a.html", io.BytesIO(b"<p>x</p>"), "text/html"),
    }
    r = client.post(
        "/api/convert/files",
        data={"out_dir": _BAD_OUT_DIR},
        files=files,
    )
    assert r.status_code == 400
    assert "UNC" in r.json()["error"]


def test_bad_out_dir_returns_400_url(client):
    """Недопустимая папка вывода в /url → 400 ещё до сети."""
    r = client.post(
        "/api/convert/url",
        data={"url": "https://example.com/",
              "out_dir": _BAD_OUT_DIR},
    )
    assert r.status_code == 400
    assert "UNC" in r.json()["error"]


@pytest.mark.skipif(
    os.name != "nt", reason="запретные корни заданы путями Windows"
)
@pytest.mark.parametrize("lang, text", [
    (None, "Output folder cannot be inside"),
    ("ru", "Папка вывода"),
])
def test_forbidden_out_dir_returns_400(client, lang, text):
    """Системная папка вывода (C:\\Windows) → 400, не запись в систему."""
    files = {
        "files": ("a.html", io.BytesIO(b"<p>x</p>"), "text/html"),
    }
    r = client.post(
        "/api/convert/files",
        data={"out_dir": "C:\\Windows"},
        files=files,
        headers=_lang_headers(lang),
    )
    assert r.status_code == 400
    assert text in r.json()["error"]


def test_bad_only_returns_400_picked(client):
    """Кривой only (-pdf) в /picked → 400 до открытия диалога."""
    r = client.post(
        "/api/convert/picked",
        data={"kind": "files", "only": "-pdf"},
    )
    assert r.status_code == 400
    assert "-pdf" in r.json()["error"]


def test_bad_only_returns_400_zip(client):
    """Кривой only в /zip → 400 с текстом причины."""
    files = {
        "files": ("a.csv", io.BytesIO(b"a,b\n1,2\n"), "text/csv"),
    }
    r = client.post(
        "/api/convert/zip",
        data={"only": "-pdf"},
        files=files,
    )
    assert r.status_code == 400
    assert "-pdf" in r.json()["error"]


# --- Сырой ASGI: TestClient отдаёт тело одним сообщением и не умеет
# рвать SSE посреди ответа, поэтому разрыв и «тело кусками» — так ---

def _asgi_scope(path, content_type):
    # spec_version 2.3 — как у uvicorn: StreamingResponse тогда слушает
    # http.disconnect и отменяет генератор (на 2.4 этой ветки нет).
    return {
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1", "method": "POST", "scheme": "http",
        "path": path, "raw_path": path.encode(), "query_string": b"",
        "root_path": "", "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8765),
        "headers": [
            (b"host", b"127.0.0.1:8765"),
            (b"content-type", content_type.encode()),
        ],
    }


def test_sse_disconnect_keeps_lock_until_worker_ends(monkeypatch):
    """c4: разрыв SSE не отпускает _CONVERT_LOCK, пока поток жив.

    Раньше отмена ожидания освобождала лок: запрос B стартовал при
    работающем A, ловил вывод A в свой лог, sys.stdout оставался
    чужим StringIO.
    """
    import asyncio
    import sys
    import threading

    monkeypatch.setattr(gui_server, "_CONVERT_LOCK", asyncio.Lock())
    a_started = threading.Event()
    release_a = threading.Event()
    b_started = threading.Event()

    def fake_convert_url(url, opts):
        if url.endswith("/a"):
            a_started.set()
            print("MARKER_A")
            release_a.wait(10)
            print("MARKER_A_END")
        else:
            b_started.set()
        return "fail"

    monkeypatch.setattr(gui_server.core, "convert_url", fake_convert_url)
    real_stdout = sys.stdout

    async def request(url, disconnect, sent):
        body = {"done": False}

        async def receive():
            if not body["done"]:
                body["done"] = True
                return {"type": "http.request",
                        "body": b"url=" + url.encode()}
            await disconnect.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            sent.append(message)
            if message.get("type") == "http.response.body" \
                    and not message.get("more_body"):
                disconnect.set()

        await gui_server.app(
            _asgi_scope("/api/convert/url",
                        "application/x-www-form-urlencoded"),
            receive, send,
        )

    async def scenario():
        disc_a, disc_b = asyncio.Event(), asyncio.Event()
        sent_a, sent_b = [], []
        task_a = asyncio.create_task(
            request("http://a.test/a", disc_a, sent_a))
        assert await asyncio.to_thread(a_started.wait, 5)
        disc_a.set()  # браузер закрыл вкладку посреди конвертации A
        await asyncio.sleep(0.2)
        task_b = asyncio.create_task(
            request("http://b.test/b", disc_b, sent_b))
        # пока поток A жив, B не должен начать конвертацию
        early = await asyncio.to_thread(b_started.wait, 0.5)
        release_a.set()
        await asyncio.wait_for(task_a, 10)
        await asyncio.wait_for(task_b, 10)
        return early, sent_b

    early, sent_b = asyncio.run(scenario())
    assert early is False, "B стартовал, пока работал поток A"
    assert b_started.is_set()
    body_b = b"".join(
        m.get("body", b"") for m in sent_b
        if m.get("type") == "http.response.body"
    ).decode("utf-8")
    assert "MARKER_A" not in body_b
    assert sys.stdout is real_stdout


@pytest.mark.parametrize("lang, text", [
    (None, "Upload aborted"),
    ("ru", "загрузка прервана"),
])
@pytest.mark.parametrize("second_ctype", [False, True])
def test_upload_limit_stops_reading_body_early(
    monkeypatch, second_ctype, lang, text
):
    """c3: файл сверх лимита отвергается, не дочитывая тело.

    Раньше Starlette принимал multipart-часть во временный файл
    целиком, а лимит проверялся уже после: 101 МиБ ложились на диск.
    Тело отдаётся кусками по 1 КБ при лимите 4 КБ — приложение должно
    перестать читать задолго до конца и ответить 413 с причиной.
    Второй заголовок Content-Type (text/plain) счётчик не выключает:
    Starlette разбирает тело по ПЕРВОМУ.
    """
    import asyncio

    monkeypatch.setattr(gui_server, "_MAX_UPLOAD_BYTES", 4096)
    saved = []

    async def fake_save(upload, dest):
        saved.append(dest)
        raise ValueError("File too large")  # прежний, поздний отказ

    monkeypatch.setattr(gui_server, "_save_upload_streaming", fake_save)
    boundary = "LIMITBOUNDARY"
    chunks = [(
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="files"; '
        'filename="big.csv"\r\n'
        "Content-Type: text/csv\r\n\r\n"
    ).encode()]
    chunks += [b"a" * 1024] * 64
    chunks.append(f"\r\n--{boundary}--\r\n".encode())
    state = {"read": 0}
    sent = []

    async def receive():
        if state["read"] < len(chunks):
            state["read"] += 1
            return {"type": "http.request",
                    "body": chunks[state["read"] - 1],
                    "more_body": state["read"] < len(chunks)}
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    scope = _asgi_scope("/api/convert/files",
                        f"multipart/form-data; boundary={boundary}")
    if second_ctype:
        scope["headers"].append((b"content-type", b"text/plain"))
    if lang:
        scope["headers"].append((b"x-lang", lang.encode()))
    asyncio.run(gui_server.app(scope, receive, send))
    start = next(m for m in sent if m["type"] == "http.response.start")
    assert start["status"] == 413
    body = b"".join(m.get("body", b"") for m in sent
                    if m["type"] == "http.response.body")
    assert text in json.loads(body)["error"]
    # шапка части + 4 куска до лимита + кусок, на котором он сработал
    assert state["read"] <= 6, f"прочитано {state['read']} из {len(chunks)}"
    assert saved == []


def _asgi_post_chunks(boundary, body, size):
    """POST /api/convert/files телом по `size` байт (как под uvicorn);
    после тела receive ждёт конца ответа. → (status, текст ответа)."""
    import asyncio

    chunks = [body[i:i + size] for i in range(0, len(body), size)]
    sent = []

    async def scenario():
        finished = asyncio.Event()
        state = {"i": 0}

        async def receive():
            if state["i"] < len(chunks):
                state["i"] += 1
                return {"type": "http.request",
                        "body": chunks[state["i"] - 1],
                        "more_body": state["i"] < len(chunks)}
            await finished.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            sent.append(message)
            if message.get("type") == "http.response.body" \
                    and not message.get("more_body"):
                finished.set()

        await gui_server.app(
            _asgi_scope("/api/convert/files",
                        f"multipart/form-data; boundary={boundary}"),
            receive, send,
        )

    asyncio.run(scenario())
    start = next(m for m in sent if m["type"] == "http.response.start")
    text = b"".join(m.get("body", b"") for m in sent
                    if m["type"] == "http.response.body").decode("utf-8")
    return start["status"], text


def _multipart_csv(boundary, data):
    return (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="files"; '
        'filename="x.csv"\r\n\r\n'
    ).encode() + data + f"\r\n--{boundary}--\r\n".encode()


def test_upload_limit_passes_chunked_legal_upload():
    """c3: счётчик не мешает обычной загрузке, пришедшей кусками.

    Под uvicorn тело всегда приходит частями; здесь куски по 7 байт,
    так что и boundary, и шапка части разорваны между сообщениями.
    """
    boundary = "SPLITBOUNDARY"
    status, text = _asgi_post_chunks(
        boundary, _multipart_csv(boundary, b"col\nCHUNKOK\n"), 7
    )
    assert status == 200
    done = _done_events(text)[0]
    assert done["status"] == "ok"
    assert "CHUNKOK" in done["preview"]


def test_upload_limit_long_boundary_is_400_not_crash():
    """c3: boundary длиннее предела python-multipart (256) — 400.

    Счётчик создавал разборщик вне try, и его FormParserError вылетал
    из приложения (500); раньше такой запрос отвергал Starlette (400).
    """
    boundary = "B" * 300
    status, _ = _asgi_post_chunks(
        boundary, _multipart_csv(boundary, b"a,b\n1,2\n"), 64
    )
    assert status == 400


@pytest.mark.parametrize("source", ["archive", "folder"])
def test_empty_search_does_not_leak_into_other_request_log(
    monkeypatch, tmp_path, source
):
    """Поиск файлов идёт вне _CONVERT_LOCK. Ядро печатало «не найдено»
    в sys.stdout, а его в это время перехватывала конвертация другого
    запроса: строка про чужой архив или папку попадала в её журнал.
    Сообщение о пустом поиске – событием своего запроса."""
    import asyncio
    import threading

    monkeypatch.setattr(gui_server, "_CONVERT_LOCK", asyncio.Lock())
    a_started = threading.Event()
    release_a = threading.Event()

    def fake_convert_url(url, opts):
        a_started.set()
        print("MARKER_A")
        release_a.wait(10)
        return "fail"

    monkeypatch.setattr(gui_server.core, "convert_url", fake_convert_url)

    if source == "archive":
        src = tmp_path / "empty.zip"
        with zipfile.ZipFile(src, "w") as zf:
            zf.writestr("notes.xyz", "не поддерживается")

        async def search_b():
            return [ev async for ev in gui_server._convert_archive(
                src, gui_server._gui_opts(), "empty.zip")]
        label = "empty.zip"
    else:
        empty = tmp_path / "empty"
        empty.mkdir()
        monkeypatch.setattr(gui_server, "_has_tkinter", lambda: True)
        monkeypatch.setattr(gui_server, "_native_pick",
                            lambda kind: [str(empty)])

        async def search_b():
            resp = await gui_server.convert_picked(
                kind="folder", force=False, frontmatter=True,
                keep_images=False, pdf_tables="auto", only=None,
            )
            return [ev async for ev in resp.body_iterator]
        label = str(empty)

    async def scenario():
        task_a = asyncio.create_task(gui_server._run_conversion(
            gui_server._convert_url_with_capture, "http://a.test/a",
            gui_server._gui_opts(),
        ))
        assert await asyncio.to_thread(a_started.wait, 5)
        try:
            events_b = await asyncio.wait_for(search_b(), 10)
        finally:
            release_a.set()
        return await asyncio.wait_for(task_a, 10), events_b

    res_a, events_b = asyncio.run(scenario())
    assert res_a["log"] == "MARKER_A\n"
    errors = [json.loads(ev[len("data: "):]) for ev in events_b]
    errors = [e for e in errors if e["event"] == "error"]
    assert errors == [{"event": "error", "file": label,
                       "error": "No matching files found"}]

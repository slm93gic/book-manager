import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.catalog import edit_book_tags, replace_book_titles, update_book
from app.main import create_app
from app.metadata import parse_epub, parse_opf_bytes


def _epub(path: Path, title: str, authors: list[str] | None = None, tags: list[str] | None = None):
    path.parent.mkdir(parents=True, exist_ok=True)
    authors = authors if authors is not None else ["EPUB作者"]
    tags = tags if tags is not None else []
    container = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>"""
    creators = "".join(f"<dc:creator>{name}</dc:creator>" for name in authors)
    subjects = "".join(f"<dc:subject>{tag}</dc:subject>" for tag in tags)
    opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="2.0" xmlns:opf="http://www.idpf.org/2007/opf">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:title>{title}</dc:title>{creators}{subjects}<dc:language>zh</dc:language>
</metadata>
<manifest><item id="c" href="c.xhtml" media-type="application/xhtml+xml"/></manifest>
<spine><itemref idref="c"/></spine>
</package>"""
    with zipfile.ZipFile(path, "w") as zf:
        info = zipfile.ZipInfo("mimetype")
        info.compress_type = zipfile.ZIP_STORED
        zf.writestr(info, "application/epub+zip")
        zf.writestr("META-INF/container.xml", container)
        zf.writestr("OEBPS/content.opf", opf)
        zf.writestr("OEBPS/c.xhtml", "<html><body>x</body></html>")


def _wait(app, client, job):
    app.state.core.jobs.thread.join(60)
    return client.get(f"/api/jobs/{job['id']}").json()


def test_update_book_rolls_back_when_writeback_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    root = tmp_path / "library" / "收件箱" / "张三 - 海边"
    _epub(root / "book.epub", "海边", authors=["张三"], tags=["旧标签"])
    app = create_app(tmp_path / "data")
    with TestClient(app) as client:
        client.post("/api/auth/login", json={"password": "123456"})
        client.put("/api/settings", json={"library_root": str(tmp_path / "library")})
        done = _wait(app, client, client.post("/api/jobs/scan").json())
        assert done["status"] == "completed", done
        book_id = client.get("/api/books", params={"page_size": 20}).json()["items"][0]["id"]

        def boom(*_args, **_kwargs):
            raise OSError("磁盘只读")

        monkeypatch.setattr("app.metadata.write_book_fields", boom)
        result = update_book(app.state.core.db, book_id, {"title": "新海边", "lock_title": True})
        assert result["title"] == "海边"
        assert result["lock_title"] == 0
        assert "meta_error" in result
        assert "磁盘只读" in result["meta_error"]
        assert parse_epub(str(root / "book.epub"))["title"] == "海边"
        assert result.get("opf_written") is True
        opf = parse_opf_bytes((root / "metadata.opf").read_bytes())
        assert opf["title"] == "新海边"


def test_edit_tags_rolls_back_when_writeback_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    root = tmp_path / "library" / "收件箱" / "张三 - 海边"
    _epub(root / "book.epub", "海边", authors=["张三"], tags=["旧标签"])
    app = create_app(tmp_path / "data")
    with TestClient(app) as client:
        client.post("/api/auth/login", json={"password": "123456"})
        client.put("/api/settings", json={"library_root": str(tmp_path / "library")})
        done = _wait(app, client, client.post("/api/jobs/scan").json())
        assert done["status"] == "completed", done
        book_id = client.get("/api/books", params={"page_size": 20}).json()["items"][0]["id"]

        def boom(*_args, **_kwargs):
            raise OSError("写标签失败")

        monkeypatch.setattr("app.metadata.write_book_tags", boom)
        report = edit_book_tags(app.state.core.db, [book_id], "replace", ["小说"])
        assert report["updated"] == 0
        assert report["written"] == 0
        assert report["failed"]
        detail = client.get(f"/api/books/{book_id}").json()
        assert detail["tags"] == ["旧标签"]
        assert detail["lock_tags"] == 0
        assert parse_epub(str(root / "book.epub"))["tags"] == ["旧标签"]
        assert report.get("opf_written", 0) >= 1 or (root / "metadata.opf").is_file()
        opf = parse_opf_bytes((root / "metadata.opf").read_bytes())
        assert opf["tags"] == ["小说"]


def test_replace_title_rolls_back_when_writeback_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    root = tmp_path / "library" / "收件箱" / "张三 - 海边（精校）"
    _epub(root / "book.epub", "海边（精校）", authors=["张三"], tags=["科幻"])
    app = create_app(tmp_path / "data")
    with TestClient(app) as client:
        client.post("/api/auth/login", json={"password": "123456"})
        client.put("/api/settings", json={"library_root": str(tmp_path / "library")})
        done = _wait(app, client, client.post("/api/jobs/scan").json())
        assert done["status"] == "completed", done
        book_id = client.get("/api/books", params={"page_size": 20}).json()["items"][0]["id"]

        def boom(*_args, **_kwargs):
            raise OSError("回写失败")

        monkeypatch.setattr("app.metadata.write_book_fields", boom)
        report = replace_book_titles(app.state.core.db, [book_id], "（精校）", "")
        assert report["updated"] == 0
        assert report["written"] == 0
        assert report["failed"]
        detail = client.get(f"/api/books/{book_id}").json()
        assert detail["title"] == "海边（精校）"
        assert detail["lock_title"] == 0
        assert parse_epub(str(root / "book.epub"))["title"] == "海边（精校）"

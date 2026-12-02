from pathlib import Path

from app.ai import apply_ai_fix_batch, normalize_suggestion, build_suggestion_prompt, verify_ai_config
from app.catalog import get_book, list_books, read_config, rename_book_filename, save_settings
from app.db import Database
from app.scan import scan_library


def test_normalize_suggestion_parses_lists():
    book = {
        "title": "旧名",
        "relative_path": "inbox/old.epub",
        "files": [{"relative_path": "inbox/old.epub", "is_primary": 1}],
    }
    result = normalize_suggestion(
        {
            "title": "新书名",
            "authors": "甲、乙",
            "tags": "小说,历史",
            "filename": "dir/新书名.epub",
            "publisher": "某社",
            "isbn": "",
            "description": "简介",
            "series": "",
            "series_index": "",
        },
        book,
    )
    assert result["title"] == "新书名"
    assert result["authors"] == ["甲", "乙"]
    assert result["tags"] == ["小说", "历史"]
    assert "filename" not in result


def test_prompt_includes_current_path():
    messages = build_suggestion_prompt(
        {
            "title": "Shi Ti",
            "authors": [],
            "tags": [],
            "relative_path": "Shi Ti.mobi",
            "files": [{"relative_path": "Shi Ti.mobi", "is_primary": 1}],
            "primary_format": "mobi",
            "metadata_source": "filename",
        }
    )
    assert messages[0]["role"] == "system"
    assert "不要建议或输出文件名" in messages[0]["content"]
    assert "Shi Ti.mobi" in messages[1]["content"]


def test_rename_book_filename_keeps_folder(tmp_path: Path):
    root = tmp_path / "library"
    folder = root / "名作"
    folder.mkdir(parents=True)
    (folder / "book.epub").write_bytes(b"epub")
    db = Database(tmp_path / "book.db")
    db.set_setting("library_root", str(root))
    assert scan_library(db, read_config(db)) == "completed"
    book = list_books(db, {"page_size": 10})["items"][0]
    result = rename_book_filename(db, book["id"], "中国现当代散文")
    assert result["renamed"] is True
    assert result["filename"] == "中国现当代散文.epub"
    assert folder.is_dir()
    assert (folder / "中国现当代散文.epub").is_file()
    assert not (folder / "book.epub").exists()
    detail = get_book(db, book["id"])
    assert detail["files"][0]["relative_path"].endswith("中国现当代散文.epub")


def test_ai_settings_roundtrip(tmp_path: Path):
    db = Database(tmp_path / "book.db")
    db.set_setting("library_root", str(tmp_path))
    status = save_settings(
        db,
        {
            "ai_base_url": "https://example.com/v1",
            "ai_model": "demo-model",
            "ai_api_key": "secret-key",
        },
    )
    assert status["ai_base_url"] == "https://example.com/v1"
    assert status["ai_model"] == "demo-model"
    assert status["ai_api_key_set"] is True
    assert status["ai_enabled"] is True


def test_verify_ai_config_success(tmp_path: Path, monkeypatch):
    db = Database(tmp_path / "book.db")
    db.set_setting("ai_base_url", "https://example.com/v1")
    db.set_setting("ai_model", "demo-model")
    db.set_setting("ai_api_key", "secret-key")

    class FakeResponse:
        status_code = 200

        def json(self):
            return {"choices": [{"message": {"content": "ok"}}]}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, headers=None, json=None):
            assert url.endswith("/chat/completions")
            assert headers["Authorization"] == "Bearer secret-key"
            assert json["model"] == "demo-model"
            return FakeResponse()

    monkeypatch.setattr("app.ai.httpx.Client", FakeClient)
    result = verify_ai_config(db)
    assert result["ok"] is True
    assert result["message"] == "配置通过"
    assert result["ai_model"] == "demo-model"


def test_verify_ai_config_requires_key(tmp_path: Path):
    db = Database(tmp_path / "book.db")
    try:
        verify_ai_config(db, {"ai_base_url": "https://example.com/v1", "ai_model": "demo"})
        assert False, "should fail"
    except ValueError as exc:
        assert "API Key" in str(exc)


def test_apply_ai_fix_batch_updates_and_writes(tmp_path: Path, monkeypatch):
    root = tmp_path / "library"
    folder = root / "旧书"
    folder.mkdir(parents=True)
    (folder / "book.epub").write_bytes(b"epub")
    db = Database(tmp_path / "book.db")
    db.set_setting("library_root", str(root))
    db.set_setting("ai_base_url", "https://example.com/v1")
    db.set_setting("ai_model", "demo-model")
    db.set_setting("ai_api_key", "secret-key")
    assert scan_library(db, read_config(db)) == "completed"
    book = list_books(db, {"page_size": 10})["items"][0]

    def fake_suggest(target_db, book_id, settings_db=None):
        assert book_id == book["id"]
        return {
            "title": "新书名",
            "authors": ["新作者"],
            "tags": ["科幻"],
            "series": "系列",
            "series_index": "1",
            "publisher": "出版社",
            "isbn": "9781234567890",
            "description": "简介",
            "model": "demo-model",
        }

    monkeypatch.setattr("app.ai.suggest_book_metadata", fake_suggest)
    monkeypatch.setattr(
        "app.catalog.write_back_fields",
        lambda target_db, book_id, fields: {"written": 1, "failed": [], "opf_written": False, "opf_error": None},
    )
    result = apply_ai_fix_batch(db, [book["id"]], settings_db=db)
    assert result["failed"] == []
    assert result["updated"] == 1
    assert result["written"] == 1
    assert len(result["changes"]) == 1
    change = result["changes"][0]
    assert change["title"] == "新书名"
    assert [item["field"] for item in change["fields"]] == ["title"]
    title_change = change["fields"][0]
    assert title_change["after"] == "新书名"
    assert title_change["before"]
    detail = get_book(db, book["id"])
    assert detail["title"] == "新书名"
    assert detail["authors"] == ["新作者"]
    assert detail["tags"] == ["科幻"]
    assert detail["lock_title"] == 1

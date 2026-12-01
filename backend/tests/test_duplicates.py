from app.catalog import (
    ignore_duplicate_group,
    ignore_duplicate_group_combined,
    list_duplicates,
    list_duplicates_combined,
)
from app.db import Database


def _add(db: Database, title: str, isbn: str, path: str, series_index: str = "") -> int:
    with db.transaction() as conn:
        cur = conn.execute(
            "INSERT INTO folders(relative_path, name, is_book) VALUES (?, ?, 1)",
            (path, path),
        )
        book = conn.execute(
            """
            INSERT INTO books(
                folder_id, relative_path, folder_name, title, isbn, series_index, missing, seen
            )
            VALUES (?, ?, ?, ?, ?, ?, 0, 1)
            """,
            (cur.lastrowid, path, path, title, isbn, series_index),
        )
        return int(book.lastrowid)


def test_duplicates_group_same_title_and_isbn(tmp_path):
    db = Database(tmp_path / "book.db")
    _add(db, "汉书", "", "a")
    _add(db, "《汉书》", "", "b")
    _add(db, "另一本", "", "c")
    _add(db, "银河帝国", "9781234567890", "d")
    _add(db, "基地", "978-1234567890", "e")

    result = list_duplicates(db)
    labels = {group["label"] for group in result["groups"]}

    assert result["group_count"] == 2
    assert result["book_count"] == 4
    assert "汉书" in labels
    assert any("银河帝国" in group["label"] and "基地" in group["label"] for group in result["groups"])
    assert all(group["count"] >= 2 for group in result["groups"])

    _add(db, "红楼梦（上册）", "9780000000001", "f", "1")
    _add(db, "红楼梦（下册）", "9780000000001", "g", "2")
    _add(db, "三体", "9780000000002", "h", "1")
    _add(db, "三体", "9780000000003", "i", "1.0")
    _add(db, "三体", "", "j", "2")
    separated = list_duplicates(db)
    separated_labels = [group["label"] for group in separated["groups"]]
    assert not any("红楼梦" in label for label in separated_labels)
    santi = [group for group in separated["groups"] if group["label"] == "三体"]
    assert len(santi) == 1
    assert santi[0]["count"] == 2
    assert {book["series_index"] for book in santi[0]["books"]} == {"1", "1.0"}

    han = next(group for group in result["groups"] if group["label"] == "汉书")
    ignore_duplicate_group(db, [book["id"] for book in han["books"]])
    again = list_duplicates(db)
    assert again["group_count"] == 2
    assert all(group["label"] != "汉书" for group in again["groups"])

    paged = list_duplicates(db, page=1, page_size=1)
    assert paged["group_count"] == 2
    assert paged["page"] == 1
    assert paged["page_size"] == 1
    assert len(paged["groups"]) == 1
    second = list_duplicates(db, page=2, page_size=1)
    assert len(second["groups"]) == 1
    assert second["groups"][0]["label"] != paged["groups"][0]["label"]


def test_duplicates_combined_across_library_and_shelf(tmp_path):
    library = Database(tmp_path / "book.db")
    shelf = Database(tmp_path / "shelf.db")
    _add(library, "同名书", "", "lib-a")
    _add(shelf, "同名书", "", "shelf-a")
    _add(library, "独有未分类", "", "lib-only")
    _add(shelf, "独有已整理", "", "shelf-only")

    only_library = list_duplicates(library, store="library")
    only_shelf = list_duplicates(shelf, store="shelf")
    assert only_library["group_count"] == 0
    assert only_shelf["group_count"] == 0

    combined = list_duplicates_combined(library, shelf)
    assert combined["group_count"] == 1
    assert combined["book_count"] == 2
    group = combined["groups"][0]
    assert group["label"] == "同名书"
    assert {book["store"] for book in group["books"]} == {"library", "shelf"}

    ignore_duplicate_group_combined(
        library,
        shelf,
        [{"id": book["id"], "store": book["store"]} for book in group["books"]],
    )
    again = list_duplicates_combined(library, shelf)
    assert again["group_count"] == 0

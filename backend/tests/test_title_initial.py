from app.catalog import list_books, title_initial
from app.db import Database


def test_title_initial_groups():
    assert title_initial("Apple") == "A"
    assert title_initial("《banana》") == "B"
    assert title_initial("123 指南") == "0-9"
    assert title_initial("史记") == "S"
    assert title_initial("《红楼梦》") == "H"
    assert title_initial("") == "#"
    assert title_initial("  「C语言」") == "C"
    assert title_initial("※备注") == "#"


def test_title_initial_filter_and_suggestions(tmp_path):
    db = Database(tmp_path / "book.db")
    with db.transaction() as conn:
        conn.execute("INSERT INTO folders(relative_path, name) VALUES ('', '书库')")
        folder_id = conn.execute("SELECT id FROM folders").fetchone()["id"]
        for path, title in (
            ("a", "Apple Book"),
            ("b", "《banana》"),
            ("c", "123 Tips"),
            ("d", "史记"),
            ("e", "Cool"),
            ("f", "红楼梦"),
        ):
            conn.execute(
                "INSERT INTO books(folder_id, relative_path, folder_name, title, missing) VALUES (?, ?, ?, ?, 0)",
                (folder_id, path, path, title),
            )

    listed = list_books(db, {"unclassified": True, "title_index": True, "page_size": 20})
    names = {item["name"]: item["count"] for item in listed["suggestions"]}
    assert names["A"] == 1
    assert names["B"] == 1
    assert names["C"] == 1
    assert names["0-9"] == 1
    assert names["S"] == 1
    assert names["H"] == 1
    assert "#" not in names

    only_s = list_books(db, {"unclassified": True, "title_index": True, "title_initial": "S", "page_size": 20})
    assert [item["title"] for item in only_s["items"]] == ["史记"]

    only_h = list_books(db, {"unclassified": True, "title_index": True, "title_initial": "H", "page_size": 20})
    assert [item["title"] for item in only_h["items"]] == ["红楼梦"]

    digits = list_books(db, {"unclassified": True, "title_index": True, "title_initial": "0-9", "page_size": 20})
    assert [item["title"] for item in digits["items"]] == ["123 Tips"]

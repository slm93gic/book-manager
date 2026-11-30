from app.catalog import list_books, set_title_initial_hidden, title_initial
from app.db import Database


def test_title_initial_groups():
    assert title_initial("Apple") == "A"
    assert title_initial("《banana》") == "B"
    assert title_initial("123 指南") == "1"
    assert title_initial("９章练习") == "9"
    assert title_initial("史记") == "S"
    assert title_initial("《红楼梦》") == "H"
    assert title_initial("步行者日记") == "B"
    assert title_initial("") == "#"
    assert title_initial("  「C语言」") == "C"
    assert title_initial("\ufeff从零开始") == "C"
    assert title_initial("** 第一章 绪论") == "D"
    assert title_initial(".孙路弘") == "S"
    assert title_initial("__Du Zhe __ 2013") == "D"
    assert title_initial("<九州·英雄>") == "J"
    assert title_initial("※备注") == "#"
    assert title_initial("こんにちは") == "#"
    assert title_initial("한글") == "#"
    assert title_initial("Äpfel") == "#"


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
            ("g", "※备注"),
            ("h", ""),
            ("i", "こんにちは"),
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
    assert names["1"] == 1
    assert names["S"] == 1
    assert names["H"] == 1
    assert names["#"] == 3
    assert "#/※" not in names
    assert all(item["books_hidden"] == 0 for item in listed["suggestions"])

    only_s = list_books(db, {"unclassified": True, "title_index": True, "title_initial": "S", "page_size": 20})
    assert [item["title"] for item in only_s["items"]] == ["史记"]

    others = list_books(db, {"unclassified": True, "title_index": True, "title_initial": "#", "page_size": 20})
    assert sorted(item["title"] for item in others["items"]) == ["", "※备注", "こんにちは"]

    legacy = list_books(db, {"unclassified": True, "title_index": True, "title_initial": "#/※", "page_size": 20})
    assert sorted(item["title"] for item in legacy["items"]) == ["", "※备注", "こんにちは"]

    set_title_initial_hidden(db, "#", True)
    after_hide = list_books(db, {"unclassified": True, "title_index": True, "page_size": 20})
    assert "※备注" not in [item["title"] for item in after_hide["items"]]
    assert "" not in [item["title"] for item in after_hide["items"]]
    hidden_flags = {item["name"]: item["books_hidden"] for item in after_hide["suggestions"]}
    assert hidden_flags["#"] == 1

    set_title_initial_hidden(db, None, True)
    all_hidden = list_books(db, {"unclassified": True, "title_index": True, "page_size": 20})
    assert all_hidden["total"] == 0
    assert all(item["books_hidden"] == 1 for item in all_hidden["suggestions"])

    set_title_initial_hidden(db, None, False)
    restored = list_books(db, {"unclassified": True, "title_index": True, "page_size": 20})
    assert restored["total"] == 9

"""目录、书目、标签与检索。"""

from __future__ import annotations

import json
import os
import re
from typing import Any

from .db import Database, json_list, now
from .paths import (
    FORMAT_RANK,
    confined,
    display_path,
    excluded_name,
    join_rel,
    leaf_name,
    name_error,
    name_taken,
    parent_rel,
    rel_posix,
    replace_prefix,
    to_long,
    writable_dir,
)

SORTS = {
    "name": "b.folder_name COLLATE NOCASE",
    "title": "b.title COLLATE NOCASE",
    "author": "b.authors_text COLLATE NOCASE",
    "size": "b.size",
    "format": "b.primary_format COLLATE NOCASE",
    "path": "b.relative_path COLLATE NOCASE",
    "mtime": "b.mtime",
    "series": "b.series COLLATE NOCASE, b.series_index_num, b.title COLLATE NOCASE",
}
def series_num(value: str | None) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except ValueError:
        return None


def refresh_fts(conn, book_id: int) -> None:
    row = conn.execute("SELECT * FROM books WHERE id=?", (book_id,)).fetchone()
    conn.execute("DELETE FROM book_fts WHERE rowid=?", (book_id,))
    if not row or row["missing"]:
        return
    conn.execute(
        """
        INSERT INTO book_fts(rowid, title, authors, series, tags, isbn, folder_name)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            book_id,
            row["title"] or "",
            row["authors_text"] or "",
            row["series"] or "",
            row["tags_text"] or "",
            row["isbn"] or "",
            row["folder_name"] or "",
        ),
    )


def _link_names(conn, book_id: int, table: str, link: str, id_col: str, names: list[str]) -> str:
    cleaned: list[str] = []
    for name in names:
        name = (name or "").strip()
        if name and name not in cleaned:
            cleaned.append(name)
    conn.execute(f"DELETE FROM {link} WHERE book_id=?", (book_id,))
    for name in cleaned:
        conn.execute(f"INSERT INTO {table}(name) VALUES (?) ON CONFLICT(name) DO NOTHING", (name,))
        row = conn.execute(f"SELECT id FROM {table} WHERE name=?", (name,)).fetchone()
        conn.execute(
            f"INSERT INTO {link}(book_id, {id_col}) VALUES (?, ?)",
            (book_id, row["id"]),
        )
    return "、".join(cleaned)


def set_authors(conn, book_id: int, names: list[str]) -> None:
    text = _link_names(conn, book_id, "authors", "book_authors", "author_id", names)
    conn.execute("UPDATE books SET authors_text=? WHERE id=?", (text, book_id))


def set_tags(conn, book_id: int, names: list[str]) -> None:
    text = _link_names(conn, book_id, "tags", "book_tags", "tag_id", names)
    conn.execute("UPDATE books SET tags_text=? WHERE id=?", (text, book_id))


def _rewrite_text(conn, book_id: int) -> None:
    authors = conn.execute(
        """
        SELECT a.name FROM authors a
        JOIN book_authors ba ON ba.author_id = a.id
        WHERE ba.book_id=? ORDER BY a.name
        """,
        (book_id,),
    ).fetchall()
    tags = conn.execute(
        """
        SELECT t.name FROM tags t
        JOIN book_tags bt ON bt.tag_id = t.id
        WHERE bt.book_id=? ORDER BY t.name
        """,
        (book_id,),
    ).fetchall()
    conn.execute(
        "UPDATE books SET authors_text=?, tags_text=? WHERE id=?",
        ("、".join(row["name"] for row in authors), "、".join(row["name"] for row in tags), book_id),
    )
    refresh_fts(conn, book_id)


def apply_parsed(conn, book_id: int, meta: dict) -> None:
    row = conn.execute("SELECT * FROM books WHERE id=?", (book_id,)).fetchone()
    if not row:
        return
    if meta.get("source") == "filename" and (row["metadata_source"] or "") not in ("", "filename"):
        return
    assignments: dict[str, Any] = {}
    if not row["lock_title"]:
        if meta.get("title"):
            assignments["title"] = meta["title"]
        if meta.get("subtitle"):
            assignments["subtitle"] = meta["subtitle"]
    if not row["lock_series"]:
        if meta.get("series"):
            assignments["series"] = meta["series"]
        if meta.get("series_index"):
            assignments["series_index"] = str(meta["series_index"])
            assignments["series_index_num"] = series_num(str(meta["series_index"]))
    for column in ("language", "publisher", "pubdate", "isbn", "description", "rating"):
        if meta.get(column):
            assignments[column] = meta[column]
    if assignments or meta.get("source"):
        assignments["metadata_source"] = meta.get("source")
        assignments["confidence"] = meta.get("confidence")
    if assignments:
        sets = ", ".join(f"{key}=?" for key in assignments)
        conn.execute(f"UPDATE books SET {sets} WHERE id=?", (*assignments.values(), book_id))
    if not row["lock_authors"] and meta.get("authors"):
        set_authors(conn, book_id, list(meta["authors"]))
    if not row["lock_tags"] and meta.get("tags") is not None and meta.get("source") != "filename":
        if meta.get("tags") or meta.get("source") in {"epub", "pdf", "mobi"}:
            set_tags(conn, book_id, list(meta.get("tags") or []))
    refresh_fts(conn, book_id)


def clear_index(conn) -> None:
    conn.execute("DELETE FROM book_files")
    conn.execute("DELETE FROM book_authors")
    conn.execute("DELETE FROM book_tags")
    conn.execute("DELETE FROM book_fts")
    conn.execute("DELETE FROM books")
    conn.execute("DELETE FROM folders")


def clear_scan_records(db: Database) -> dict:
    """清掉本机扫描索引和任务记录。不删除书库里的文件。"""
    with db.transaction() as conn:
        books = conn.execute("SELECT COUNT(*) AS n FROM books").fetchone()["n"]
        clear_index(conn)
        conn.execute("DELETE FROM authors")
        conn.execute("DELETE FROM tags")
        conn.execute("DELETE FROM jobs")
        conn.execute(
            "INSERT INTO settings(key, value) VALUES('last_scan_at', '') ON CONFLICT(key) DO UPDATE SET value=excluded.value"
        )
    removed = 0
    covers = db.path.parent / "covers"
    if covers.is_dir():
        for item in covers.glob("*.jpg"):
            if db.path.stem == "shelf":
                if not item.name.startswith("shelf-"):
                    continue
            elif item.name.startswith("shelf-"):
                continue
            try:
                item.unlink()
                removed += 1
            except OSError:
                continue
    if db.path.stem != "shelf":
        logs = db.path.parent / "logs"
        if logs.is_dir():
            for item in logs.glob("job-*.log"):
                try:
                    item.unlink()
                    removed += 1
                except OSError:
                    continue
    return {"books": books, "removed_files": removed}


def sync_shelf(main: Database, shelf: Database) -> None:
    """让分类库的根目录指向 books 共享，不改书库索引。"""
    root = main.setting("classify_root").strip()
    if root and shelf.setting("library_root") != root:
        shelf.set_setting("library_root", root)
    for key in ("extensions", "excludes", "includes"):
        value = main.setting(key)
        if value and shelf.setting(key) != value:
            shelf.set_setting(key, value)


def _share_prefix_count(conn, table: str, share: str) -> int:
    return int(
        conn.execute(
            f"SELECT COUNT(*) AS n FROM {table} WHERE relative_path=? OR substr(relative_path, 1, ?)=?",
            (share, len(share) + 1, share + "/"),
        ).fetchone()["n"]
    )


def split_mixed_index(main: Database, shelf: Database) -> None:
    """把曾经写进书库索引的 books/ 记录搬到分类库，只做一次。"""
    share = main.setting("classify_share").strip().strip("/") or "books"
    if main.setting("shelf_split") != "1":
        with main.transaction() as conn:
            node = conn.execute("SELECT id FROM folders WHERE relative_path=?", (share,)).fetchone()
            children = []
            if node:
                children = conn.execute(
                    "SELECT relative_path, name FROM folders WHERE parent_id=? ORDER BY length(relative_path)",
                    (node["id"],),
                ).fetchall()
        sync_shelf(main, shelf)
        if children:
            with shelf.transaction() as conn:
                parent_id = root_folder(conn, shelf.setting("library_root") or share)
            for child in children:
                transfer_tree(main, shelf, child["relative_path"], child["name"], parent_id)
        main.set_setting("shelf_split", "1")
    with main.transaction() as conn:
        if _share_prefix_count(conn, "books", share):
            return
        if _share_prefix_count(conn, "folders", share):
            conn.execute(
                "DELETE FROM folders WHERE relative_path=? OR substr(relative_path, 1, ?)=?",
                (share, len(share) + 1, share + "/"),
            )


def transfer_tree(src: Database, dst: Database, src_prefix: str, dst_prefix: str, parent_id: int) -> None:
    """把一棵目录从书库索引搬到分类索引，或反向搬回。两个库的编号互不影响。"""
    src_prefix = (src_prefix or "").strip("/")
    dst_prefix = (dst_prefix or "").strip("/")
    if not src_prefix:
        raise ValueError("不能搬移书库根")
    with src.transaction() as conn:
        folders = conn.execute(
            """
            SELECT * FROM folders
            WHERE relative_path=? OR substr(relative_path, 1, ?)=?
            ORDER BY length(relative_path), relative_path
            """,
            (src_prefix, len(src_prefix) + 1, src_prefix + "/"),
        ).fetchall()
        books = conn.execute(
            """
            SELECT * FROM books
            WHERE relative_path=? OR substr(relative_path, 1, ?)=?
            """,
            (src_prefix, len(src_prefix) + 1, src_prefix + "/"),
        ).fetchall()
        book_ids = [int(row["id"]) for row in books]
        files = []
        authors: dict[int, list[str]] = {}
        tags: dict[int, list[str]] = {}
        if book_ids:
            marks = ",".join("?" for _ in book_ids)
            files = conn.execute(
                f"SELECT * FROM book_files WHERE book_id IN ({marks})",
                book_ids,
            ).fetchall()
            for row in conn.execute(
                f"""
                SELECT ba.book_id, a.name FROM book_authors ba
                JOIN authors a ON a.id=ba.author_id
                WHERE ba.book_id IN ({marks})
                """,
                book_ids,
            ):
                authors.setdefault(int(row["book_id"]), []).append(row["name"])
            for row in conn.execute(
                f"""
                SELECT bt.book_id, t.name FROM book_tags bt
                JOIN tags t ON t.id=bt.tag_id
                WHERE bt.book_id IN ({marks})
                """,
                book_ids,
            ):
                tags.setdefault(int(row["book_id"]), []).append(row["name"])
    if not folders and not books:
        return
    id_map: dict[int, int] = {}
    with dst.transaction() as conn:
        for folder in folders:
            new_rel = replace_prefix(folder["relative_path"], src_prefix, dst_prefix)
            if new_rel is None:
                continue
            new_parent = parent_id if folder["relative_path"] == src_prefix else id_map.get(folder["parent_id"])
            name = leaf_name(new_rel) or folder["name"]
            existing = conn.execute("SELECT id FROM folders WHERE relative_path=?", (new_rel,)).fetchone()
            if existing:
                conn.execute(
                    "UPDATE folders SET parent_id=?, name=?, is_book=?, missing=0 WHERE id=?",
                    (new_parent, name, folder["is_book"], existing["id"]),
                )
                new_id = int(existing["id"])
            else:
                cur = conn.execute(
                    """
                    INSERT INTO folders(relative_path, parent_id, name, is_book, is_classified, missing, scan_gen)
                    VALUES (?, ?, ?, ?, ?, 0, ?)
                    """,
                    (new_rel, new_parent, name, folder["is_book"], folder["is_classified"], folder["scan_gen"]),
                )
                new_id = int(cur.lastrowid)
            id_map[int(folder["id"])] = new_id
        book_map: dict[int, int] = {}
        for book in books:
            new_rel = replace_prefix(book["relative_path"], src_prefix, dst_prefix)
            if new_rel is None:
                continue
            data = dict(book)
            old_id = int(data.pop("id"))
            data["relative_path"] = new_rel
            data["folder_id"] = id_map.get(int(book["folder_id"])) if book["folder_id"] is not None else None
            data["folder_name"] = leaf_name(new_rel) or data.get("folder_name") or ""
            data["missing"] = 0
            columns = list(data)
            cur = conn.execute(
                f"INSERT INTO books({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)})",
                [data[column] for column in columns],
            )
            book_map[old_id] = int(cur.lastrowid)
        for file in files:
            new_book = book_map.get(int(file["book_id"]))
            new_rel = replace_prefix(file["relative_path"], src_prefix, dst_prefix)
            if not new_book or new_rel is None:
                continue
            conn.execute(
                """
                INSERT INTO book_files(book_id, relative_path, ext, size, mtime, is_primary)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (new_book, new_rel, file["ext"], file["size"], file["mtime"], file["is_primary"]),
            )
        for old_id, names in authors.items():
            if old_id in book_map:
                set_authors(conn, book_map[old_id], names)
        for old_id, names in tags.items():
            if old_id in book_map:
                set_tags(conn, book_map[old_id], names)
        for new_id in book_map.values():
            refresh_fts(conn, new_id)
    with src.transaction() as conn:
        for old_id in book_ids:
            conn.execute("DELETE FROM book_fts WHERE rowid=?", (old_id,))
            conn.execute("DELETE FROM books WHERE id=?", (old_id,))
        for folder in sorted(folders, key=lambda row: len(row["relative_path"]), reverse=True):
            conn.execute("DELETE FROM folders WHERE id=?", (folder["id"],))


def classify_destination(db: Database) -> tuple[str, str]:
    """分类文件夹所在的共享。已配置时用配置；只配了原始书库时，默认落到同主机的 books。"""
    share = db.setting("classify_share").strip().strip("/")
    root = db.setting("classify_root").strip()
    if root and share:
        return root, share
    host = db.setting("smb_host").strip()
    if not host:
        return "", ""
    if os.name != "nt":
        mounted = "/shelf"
        if not os.path.isdir(mounted):
            raise ValueError("容器里找不到迁移目标目录 /shelf")
        share = share or "books"
        if not writable_dir(mounted):
            raise ValueError("迁移目标目录不可写")
        if db.setting("classify_share") != share:
            db.set_setting("classify_share", share)
        if db.setting("classify_root") != mounted:
            db.set_setting("classify_root", mounted)
        return mounted, share
    share = share or "books"
    subpath = db.setting("classify_path").strip().strip("/\\")
    from .smb import build_unc, connect_share

    target = build_unc(host, share, subpath)
    if not os.path.isdir(target):
        connect_share(host, share, db.setting("smb_username"), db.setting("smb_password"), force=False)
    if not os.path.isdir(target):
        raise ValueError("分类共享 books 不存在")
    if not writable_dir(target):
        raise ValueError("分类共享 books 不可写")
    if db.setting("classify_share") != share:
        db.set_setting("classify_share", share)
    if db.setting("classify_root") != target:
        db.set_setting("classify_root", target)
    return target, share


def ensure_connected(db: Database) -> None:
    host = db.setting("smb_host").strip()
    if not host:
        return
    if os.name != "nt":
        root = db.setting("library_root").strip()
        if root and os.path.isdir(root):
            return
        raise ValueError("容器里找不到书库目录，请确认 /library 已经挂载")
    username = db.setting("smb_username")
    password = db.setting("smb_password")
    if not host:
        return
    from .smb import connect_share

    shares = []
    for key in ("smb_share", "classify_share"):
        share = db.setting(key).strip()
        if share and share not in shares:
            shares.append(share)
    for share in shares:
        connect_share(host, share, username, password, force=False)


def read_config(db: Database) -> dict:
    return {
        "library_root": db.setting("library_root"),
        "classify_root": db.setting("classify_root"),
        "classify_share": db.setting("classify_share"),
        "extensions": [item.lower().lstrip(".") for item in json_list(db.setting("extensions"))],
        "excludes": json_list(db.setting("excludes")),
        "includes": json_list(db.setting("includes")),
        "inbox": json_list(db.setting("inbox")),
        "concurrency": max(1, int(db.setting("concurrency") or "6")),
        "batch_threshold": max(1, int(db.setting("batch_threshold") or "50")),
        "last_scan_at": db.setting("last_scan_at"),
    }


def library_status(db: Database) -> dict:
    config = read_config(db)
    root = config["library_root"]
    with db.transaction() as conn:
        books = conn.execute("SELECT COUNT(*) AS n FROM books WHERE missing=0").fetchone()["n"]
        folders = conn.execute(
            "SELECT COUNT(*) AS n FROM folders WHERE missing=0 AND is_book=0"
        ).fetchone()["n"]
    readable = bool(root) and __import__("os").path.isdir(root)
    from .ai import read_ai_config

    status = {
        "library_root": config["library_root"],
        "extensions": config["extensions"],
        "excludes": config["excludes"],
        "includes": config["includes"],
        "inbox": config["inbox"],
        "concurrency": config["concurrency"],
        "batch_threshold": config["batch_threshold"],
        "last_scan_at": config["last_scan_at"],
        "smb_host": db.setting("smb_host"),
        "smb_share": db.setting("smb_share"),
        "smb_path": db.setting("smb_path"),
        "smb_username": db.setting("smb_username"),
        "smb_password_set": bool(db.setting("smb_password")),
        "classify_share": db.setting("classify_share"),
        "classify_path": db.setting("classify_path"),
        "classify_root": db.setting("classify_root"),
        "classify_display": display_path(db.setting("classify_root")) if db.setting("classify_root") else "",
        "book_count": books,
        "folder_count": folders,
        "db_path": str(db.path),
        "readable": readable,
        "writable": readable and writable_dir(root),
        "root_display": display_path(root) if root else "",
    }
    status.update(read_ai_config(db))
    return status


def _put_setting(conn, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )


def _existing_dir(path: str, label: str) -> str:
    if not os.path.isdir(path):
        raise ValueError(f"{label}路径不存在")
    if not writable_dir(path):
        raise ValueError(f"{label}目录不可写")
    return path


def _container_dir(explicit: str, fallback: str, label: str) -> str:
    chosen = explicit or fallback
    if os.path.isdir(chosen):
        return _existing_dir(chosen, label)
    if explicit:
        raise ValueError(f"{label}路径不存在：{explicit}")
    raise ValueError(f"容器里找不到{label}目录 {fallback}，请确认已经挂载")


def _save_local_settings(conn, payload: dict) -> None:
    """保存不依赖 NAS 连通的本地配置（扫描项、AI 等）。"""
    for key, field in (
        ("extensions", "extensions"),
        ("excludes", "excludes"),
        ("includes", "includes"),
        ("inbox", "inbox"),
    ):
        if field in payload:
            values = payload[field]
            if isinstance(values, str):
                values = [line.strip() for line in values.splitlines() if line.strip()]
            conn.execute(
                "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, json.dumps(list(values), ensure_ascii=False)),
            )
    if "concurrency" in payload:
        conn.execute(
            "INSERT INTO settings(key, value) VALUES('concurrency', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (str(max(1, min(16, int(payload["concurrency"])))),),
        )
    if "batch_threshold" in payload:
        conn.execute(
            "INSERT INTO settings(key, value) VALUES('batch_threshold', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (str(max(1, int(payload["batch_threshold"]))),),
        )
    if "ai_base_url" in payload:
        base = str(payload.get("ai_base_url") or "").strip().rstrip("/") or "https://api.openai.com/v1"
        _put_setting(conn, "ai_base_url", base)
    if "ai_model" in payload:
        model = str(payload.get("ai_model") or "").strip() or "gpt-4o-mini"
        _put_setting(conn, "ai_model", model)
    if "ai_api_key" in payload:
        from .ai import sanitize_api_key

        key = sanitize_api_key(payload.get("ai_api_key"))
        if key:
            _put_setting(conn, "ai_api_key", key)


def save_settings(db: Database, payload: dict) -> dict:
    # AI / 扫描配置先落库，避免 NAS 暂连不上时整单保存失败导致“配置没生效”
    with db.transaction() as conn:
        _save_local_settings(conn, payload)

    previous = db.setting("library_root")
    previous_classify = db.setting("classify_root")
    previous_share = db.setting("classify_share")
    previous_smb_share = db.setting("smb_share")
    previous_smb_path = db.setting("smb_path")
    previous_classify_path = db.setting("classify_path")
    smb_host = str(payload.get("smb_host") if "smb_host" in payload else "").strip()
    smb_share = str(payload.get("smb_share") if "smb_share" in payload else previous_smb_share or "").strip()
    smb_path = str(payload.get("smb_path") if "smb_path" in payload else previous_smb_path or "").strip().strip("/\\")
    smb_username = str(payload.get("smb_username") or "").strip()
    classify_share = str(
        payload.get("classify_share") if "classify_share" in payload else previous_share or ""
    ).strip()
    classify_path = str(
        payload.get("classify_path") if "classify_path" in payload else previous_classify_path or ""
    ).strip().strip("/\\")
    smb_root = ""
    classify_root = ""
    direct_library = ""
    direct_classify = ""
    if smb_host:
        from .smb import connect_and_prepare, is_filesystem_path, parse_smb_location, split_share_path

        parsed_host, parsed_share, parsed_path = parse_smb_location(smb_host)
        if parsed_host:
            smb_host = parsed_host
        if "source_path" in payload:
            source = str(payload.get("source_path") or "").strip()
            if is_filesystem_path(source):
                direct_library = source
            else:
                smb_share, smb_path = split_share_path(source)
        elif parsed_share:
            smb_share = parsed_share
            if parsed_path:
                smb_path = parsed_path
        if "target_path" in payload:
            target = str(payload.get("target_path") or "").strip()
            if is_filesystem_path(target):
                direct_classify = target
                if not classify_share:
                    classify_share = previous_share.strip() or "books"
            else:
                classify_share, classify_path = split_share_path(target)
        else:
            parsed_classify_host, parsed_classify_share, parsed_classify_path = parse_smb_location(classify_share)
            if parsed_classify_share:
                classify_share = parsed_classify_share
                if parsed_classify_path:
                    classify_path = parsed_classify_path
        password = payload.get("smb_password")
        if not password:
            password = db.setting("smb_password")
        if os.name != "nt":
            smb_root = _container_dir(direct_library, "/library", "原始数据")
            if classify_share or direct_classify or previous_classify:
                classify_root = _container_dir(direct_classify, "/shelf", "迁移目标")
        else:
            if direct_library:
                smb_root = _existing_dir(direct_library, "原始数据")
            else:
                smb_root = connect_and_prepare(smb_host, smb_share, smb_path, smb_username, password or "")
            if direct_classify:
                classify_root = _existing_dir(direct_classify, "迁移目标")
            elif classify_share:
                classify_host = smb_host
                classify_root = connect_and_prepare(
                    classify_host, classify_share, classify_path, smb_username, password or ""
                )
    with db.transaction() as conn:
        if smb_host:
            _put_setting(conn, "smb_host", smb_host)
            _put_setting(conn, "smb_share", smb_share)
            _put_setting(conn, "smb_path", smb_path)
            _put_setting(conn, "smb_username", smb_username)
            if payload.get("smb_password"):
                _put_setting(conn, "smb_password", str(payload["smb_password"]))
            root = smb_root
            if root != previous or (previous_classify and classify_root != previous_classify):
                clear_index(conn)
                _put_setting(conn, "last_scan_at", "")
            _put_setting(conn, "library_root", root)
            _put_setting(conn, "classify_share", classify_share)
            _put_setting(conn, "classify_path", classify_path)
            _put_setting(conn, "classify_root", classify_root)
        elif "library_root" in payload or "classify_root" in payload:
            root = str(payload["library_root"] if "library_root" in payload else previous).strip()
            next_classify = str(payload["classify_root"] if "classify_root" in payload else previous_classify).strip()
            if root or next_classify:
                if root and not os.path.isdir(root):
                    raise ValueError("书库目录不存在")
                if root and not writable_dir(root):
                    raise ValueError("书库目录不可写")
                if next_classify and not os.path.isdir(next_classify):
                    raise ValueError("分类目录不存在")
                if next_classify and not writable_dir(next_classify):
                    raise ValueError("分类目录不可写")
            if root != previous or next_classify != previous_classify:
                clear_index(conn)
                _put_setting(conn, "last_scan_at", "")
            _put_setting(conn, "library_root", root)
            _put_setting(conn, "classify_root", next_classify)
            if "classify_share" in payload or not previous_share.strip():
                share = str(payload.get("classify_share") or "books").strip() or "books"
                _put_setting(conn, "classify_share", share)
            if "smb_host" in payload:
                _put_setting(conn, "smb_host", "")
                _put_setting(conn, "smb_share", "")
                _put_setting(conn, "smb_path", "")
                _put_setting(conn, "smb_username", "")
                _put_setting(conn, "smb_password", "")
                _put_setting(conn, "classify_path", "")
    return library_status(db)


def ensure_share_node(conn, library_root: str, share: str) -> int:
    parent_id = root_folder(conn, library_root)
    row = conn.execute("SELECT * FROM folders WHERE relative_path=?", (share,)).fetchone()
    if row:
        conn.execute(
            "UPDATE folders SET parent_id=?, name=?, is_book=0, is_classified=1, missing=0 WHERE id=?",
            (parent_id, share, row["id"]),
        )
        return row["id"]
    cur = conn.execute(
        """
        INSERT INTO folders(relative_path, parent_id, name, is_book, is_classified, missing, scan_gen)
        VALUES (?, ?, ?, 0, 1, 0, 0)
        """,
        (share, parent_id, share),
    )
    return int(cur.lastrowid)


def _place(db: Database, relative: str) -> str:
    from .paths import placed_path

    return placed_path(
        db.setting("library_root"),
        db.setting("classify_root"),
        db.setting("classify_share"),
        relative,
    )


def root_folder(conn, root: str) -> int:
    row = conn.execute("SELECT id FROM folders WHERE relative_path=''").fetchone()
    if row:
        return row["id"]
    name = leaf_name(display_path(root).replace("\\", "/")) or "书库"
    cur = conn.execute(
        "INSERT INTO folders(relative_path, parent_id, name, is_book, is_classified, missing, scan_gen) VALUES ('', NULL, ?, 0, 0, 0, 0)",
        (name,),
    )
    return int(cur.lastrowid)


def list_folders(db: Database, parent_id: int | None, classify: bool = False) -> list[dict]:
    classify_share = ""
    if classify:
        _root, classify_share = classify_destination(db)
        if not classify_share:
            return []
    with db.transaction() as conn:
        if classify:
            row = conn.execute(
                "SELECT id FROM folders WHERE relative_path=? AND missing=0",
                (classify_share,),
            ).fetchone()
            if not row:
                ensure_share_node(conn, db.setting("library_root"), classify_share)
                row = conn.execute(
                    "SELECT id FROM folders WHERE relative_path=? AND missing=0",
                    (classify_share,),
                ).fetchone()
            if not row:
                return []
            parent_id = row["id"]
        elif parent_id is None:
            root = conn.execute("SELECT id FROM folders WHERE relative_path=''").fetchone()
            if not root:
                return []
            parent_id = root["id"]
        rows = conn.execute(
            """
            SELECT id, relative_path, name, is_classified, books_hidden
            FROM folders
            WHERE parent_id=? AND missing=0 AND is_book=0
            ORDER BY name COLLATE NOCASE
            """,
            (parent_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def create_folder(db: Database, parent_id: int | None, name: str) -> dict:
    error = name_error(name)
    if error:
        raise ValueError(error)
    root = db.setting("library_root")
    if not root:
        raise ValueError("尚未设置书库路径")
    classify = ""
    share = ""
    if parent_id is None:
        classify, share = classify_destination(db)
    ensure_connected(db)
    with db.transaction() as conn:
        if parent_id is None and classify and share:
            parent_id = ensure_share_node(conn, root, share)
        elif parent_id is None:
            parent_id = root_folder(conn, root)
        parent = conn.execute(
            "SELECT * FROM folders WHERE id=? AND missing=0 AND is_book=0",
            (parent_id,),
        ).fetchone()
        if not parent:
            raise ValueError("父目录不存在")
        relative = join_rel(parent["relative_path"], name)
        parent_abs = _place(db, parent["relative_path"])
        if name_taken(parent_abs, name):
            raise ValueError("同名文件夹已存在")
        import os

        os.mkdir(_place(db, relative))
        cur = conn.execute(
            """
            INSERT INTO folders(relative_path, parent_id, name, is_book, is_classified, missing, scan_gen)
            VALUES (?, ?, ?, 0, 1, 0, 0)
            """,
            (relative, parent_id, name),
        )
        folder_id = int(cur.lastrowid)
    return {"id": folder_id, "relative_path": relative, "name": name, "is_classified": 1}


def set_folders_books_hidden(db: Database, hidden: bool) -> dict:
    value = 1 if hidden else 0
    with db.transaction() as conn:
        cur = conn.execute(
            """
            UPDATE folders
            SET books_hidden=?
            WHERE missing=0 AND is_book=0 AND ifnull(relative_path, '')!=''
            """,
            (value,),
        )
        updated = int(cur.rowcount or 0)
    return {"updated": updated, "books_hidden": value}


def update_folder(db: Database, folder_id: int, payload: dict) -> dict:
    root = db.setting("library_root")
    ensure_connected(db)
    with db.transaction() as conn:
        folder = conn.execute("SELECT * FROM folders WHERE id=? AND missing=0", (folder_id,)).fetchone()
        if not folder or folder["is_book"]:
            raise ValueError("分类目录不存在")
        if folder["relative_path"] == "" and "name" in payload:
            raise ValueError("不能重命名书库根目录")
        share = db.setting("classify_share").strip()
        if share and folder["relative_path"] == share and payload.get("name"):
            raise ValueError("不能重命名分类共享根目录")
        if "is_classified" in payload:
            value = 1 if payload["is_classified"] else 0
            ids = [folder_id]
            if payload.get("cascade"):
                prefix = folder["relative_path"]
                rows = conn.execute(
                    """
                    SELECT id FROM folders
                    WHERE is_book=0 AND missing=0 AND (relative_path=? OR substr(relative_path, 1, ?)=?)
                    """,
                    (prefix, len(prefix) + 1, prefix + "/"),
                ).fetchall()
                ids = [row["id"] for row in rows]
            conn.executemany("UPDATE folders SET is_classified=? WHERE id=?", [(value, item) for item in ids])
        if "books_hidden" in payload:
            if folder["relative_path"] == "":
                raise ValueError("不能隐藏书库根目录")
            conn.execute(
                "UPDATE folders SET books_hidden=? WHERE id=?",
                (1 if payload["books_hidden"] else 0, folder_id),
            )
        if payload.get("name") and payload["name"] != folder["name"]:
            error = name_error(payload["name"])
            if error:
                raise ValueError(error)
            parent = parent_rel(folder["relative_path"]) or ""
            parent_abs = _place(db, parent)
            if name_taken(parent_abs, payload["name"]):
                raise ValueError("同名文件夹已存在")
            new_rel = join_rel(parent, payload["name"])
            import os

            os.rename(_place(db, folder["relative_path"]), _place(db, new_rel))
            _move_prefix(conn, folder["relative_path"], new_rel)
            conn.execute("UPDATE folders SET name=? WHERE relative_path=?", (payload["name"], new_rel))
        row = conn.execute("SELECT * FROM folders WHERE id=?", (folder_id,)).fetchone()
    return dict(row)


def delete_folder(db: Database, folder_id: int) -> None:
    root = db.setting("library_root")
    ensure_connected(db)
    with db.transaction() as conn:
        folder = conn.execute("SELECT * FROM folders WHERE id=? AND missing=0", (folder_id,)).fetchone()
        share = db.setting("classify_share").strip()
        if not folder or folder["is_book"] or folder["relative_path"] in {"", share}:
            raise ValueError("只能删除空的分类目录")
        child = conn.execute(
            "SELECT COUNT(*) AS n FROM folders WHERE parent_id=? AND missing=0",
            (folder_id,),
        ).fetchone()["n"]
        books = conn.execute(
            "SELECT COUNT(*) AS n FROM books WHERE folder_id=? AND missing=0",
            (folder_id,),
        ).fetchone()["n"]
        if child or books:
            raise ValueError("目录不为空")
        import os

        target = _place(db, folder["relative_path"])
        try:
            os.rmdir(target)
        except OSError as exc:
            raise ValueError("目录不为空或无法删除") from exc
        conn.execute("DELETE FROM folders WHERE id=?", (folder_id,))


_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
_SIDECAR_NAMES = {"metadata.opf"}
_JUNK_NAMES = {".ds_store", "thumbs.db", "desktop.ini"}


def _ebook_exts(db: Database) -> set[str]:
    from .paths import DEFAULT_EXTENSIONS, FORMAT_RANK

    configured = {f".{item.lower().lstrip('.')}" for item in json_list(db.setting("extensions"))}
    return set(FORMAT_RANK) | configured | {f".{item}" for item in DEFAULT_EXTENSIONS}


def _is_ebook_name(name: str, ebook_exts: set[str]) -> bool:
    return os.path.splitext(name)[1].lower() in ebook_exts


def _is_discardable_name(name: str) -> bool:
    lower = name.lower()
    if lower in _SIDECAR_NAMES or lower in _JUNK_NAMES:
        return True
    return os.path.splitext(lower)[1] in _IMAGE_EXTS


def _folder_has_other_ebooks(folder: str, ebook_exts: set[str], skip_names: set[str] | None = None) -> bool:
    """文件夹里是否还有其他电子书格式（不删这些文件时用于判断是否保留目录）。"""
    skip = {item.lower() for item in (skip_names or set())}
    try:
        with os.scandir(folder) as scan:
            for entry in scan:
                if entry.name.lower() in skip:
                    continue
                if entry.is_symlink():
                    continue
                if entry.is_file(follow_symlinks=False) and _is_ebook_name(entry.name, ebook_exts):
                    return True
                if entry.is_dir(follow_symlinks=False):
                    if _folder_has_other_ebooks(entry.path, ebook_exts):
                        return True
    except OSError:
        return False
    return False


def _folder_only_sidecars(folder: str, ebook_exts: set[str]) -> bool:
    """只剩 opf、图片、垃圾文件或空子目录时，可以删掉整个文件夹。"""
    try:
        with os.scandir(folder) as scan:
            entries = list(scan)
    except OSError:
        return False
    if not entries:
        return True
    for entry in entries:
        if entry.is_symlink():
            return False
        if entry.is_file(follow_symlinks=False):
            if _is_ebook_name(entry.name, ebook_exts):
                return False
            if not _is_discardable_name(entry.name):
                return False
            continue
        if entry.is_dir(follow_symlinks=False):
            if not _folder_only_sidecars(entry.path, ebook_exts):
                return False
            continue
        return False
    return True


def _delete_book_files(folder: str, files: list, ebook_exts: set[str]) -> list[str]:
    """只删除该书的电子书格式文件，返回已删文件名。"""
    removed: list[str] = []
    for row in files:
        ext = (row["ext"] or "").lower()
        if ext and not ext.startswith("."):
            ext = "." + ext
        if ext not in ebook_exts:
            continue
        name = str(row["relative_path"] or "").rsplit("/", 1)[-1]
        if not name:
            continue
        path = os.path.join(folder, name)
        if not os.path.isfile(path):
            continue
        os.remove(path)
        removed.append(name)
    return removed


def delete_books(db: Database, book_ids: list[int], on_progress=None, runner=None) -> dict:
    """删除所选图书的电子书文件并清索引。

    若文件夹里还有其他格式电子书，保留文件夹；
    若只剩 metadata.opf / 封面图片等附属文件，再删除所在文件夹。
    """
    from .paths import _rmtree

    deleted = 0
    failed: list[dict] = []
    stopped = False
    total = len(book_ids)
    ensure_connected(db)
    ebook_exts = _ebook_exts(db)

    def report(index: int, current: str = "") -> None:
        if on_progress:
            on_progress(
                {
                    "phase": "delete",
                    "done": index,
                    "total": total,
                    "deleted": deleted,
                    "failed": len(failed),
                    "current": current,
                }
            )

    for index, book_id in enumerate(book_ids, start=1):
        if runner is not None and runner.checkpoint() == "cancelled":
            stopped = True
            break
        with db.transaction() as conn:
            row = conn.execute(
                "SELECT id, relative_path, folder_name FROM books WHERE id=? AND missing=0",
                (book_id,),
            ).fetchone()
            files = (
                conn.execute(
                    "SELECT relative_path, ext FROM book_files WHERE book_id=?",
                    (book_id,),
                ).fetchall()
                if row
                else []
            )
        if not row or not str(row["relative_path"] or "").strip("/"):
            failed.append({"id": book_id, "error": "图书不存在"})
            report(index)
            continue
        relative = row["relative_path"]
        try:
            target = _place(db, relative)
        except ValueError as exc:
            failed.append({"id": book_id, "error": str(exc)})
            report(index, relative)
            continue
        parent_rel = relative.rsplit("/", 1)[0] if "/" in relative else ""
        removed_container = ""
        try:
            if os.path.isdir(target):
                _delete_book_files(target, files, ebook_exts)
                # 还有其他电子书格式 → 保留文件夹；只剩 opf/图片 → 删除文件夹
                if not _folder_has_other_ebooks(target, ebook_exts) and (
                    _folder_only_sidecars(target, ebook_exts) or not os.listdir(target)
                ):
                    _rmtree(target)
                    removed_container = relative
            elif os.path.isfile(target):
                os.remove(target)
                # 文件级图书：删完后若父目录只剩附属文件则一并清掉
                parent_dir = os.path.dirname(target)
                if parent_dir and os.path.isdir(parent_dir) and not _folder_has_other_ebooks(parent_dir, ebook_exts):
                    if _folder_only_sidecars(parent_dir, ebook_exts) or not os.listdir(parent_dir):
                        _rmtree(parent_dir)
                        removed_container = parent_rel
        except OSError as exc:
            failed.append({"id": book_id, "error": f"无法删除：{exc}"})
            report(index, relative)
            continue
        with db.transaction() as conn:
            # 文件级图书只删自身；文件夹图书顺带清理其下遗留路径
            if os.path.splitext(relative)[1].lower() in ebook_exts:
                rows = conn.execute("SELECT id FROM books WHERE id=?", (book_id,)).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id FROM books
                    WHERE relative_path=? OR substr(relative_path, 1, ?)=?
                    """,
                    (relative, len(relative) + 1, relative + "/"),
                ).fetchall()
            for item in rows:
                conn.execute("DELETE FROM book_fts WHERE rowid=?", (item["id"],))
                conn.execute("DELETE FROM books WHERE id=?", (item["id"],))
            if removed_container:
                folders = conn.execute(
                    """
                    SELECT id, relative_path FROM folders
                    WHERE relative_path=? OR substr(relative_path, 1, ?)=?
                    """,
                    (removed_container, len(removed_container) + 1, removed_container + "/"),
                ).fetchall()
                for folder in sorted(folders, key=lambda item: len(item["relative_path"]), reverse=True):
                    conn.execute("DELETE FROM folders WHERE id=?", (folder["id"],))
            else:
                # 文件夹保留：目录节点留给下次扫描；文件级图书对应父目录 is_book 已是 0
                folder_key = parent_rel if os.path.splitext(relative)[1].lower() in ebook_exts else relative
                if folder_key:
                    conn.execute(
                        "UPDATE folders SET is_book=0 WHERE relative_path=?",
                        (folder_key,),
                    )
            remaining = conn.execute(
                "SELECT id FROM books WHERE folder_name=? AND name_conflict=1 AND missing=0",
                (row["folder_name"],),
            ).fetchall()
            if len(remaining) == 1:
                conn.execute("UPDATE books SET name_conflict=0 WHERE id=?", (remaining[0]["id"],))
        cache = db.path.parent / "covers"
        name = f"shelf-{book_id}.jpg" if db.path.stem == "shelf" else f"{book_id}.jpg"
        try:
            (cache / name).unlink(missing_ok=True)
        except OSError:
            pass
        deleted += 1
        report(index, relative)
    return {"deleted": deleted, "failed": failed, "stopped": stopped}


def _move_prefix(conn, old: str, new: str) -> None:
    folders = conn.execute(
        """
        SELECT id, relative_path, name FROM folders
        WHERE relative_path=? OR substr(relative_path, 1, ?)=?
        """,
        (old, len(old) + 1, old + "/"),
    ).fetchall()
    for row in folders:
        updated = replace_prefix(row["relative_path"], old, new)
        if updated is None:
            continue
        conn.execute("UPDATE folders SET relative_path=? WHERE id=?", (updated, row["id"]))
    books = conn.execute(
        """
        SELECT id, relative_path, folder_name FROM books
        WHERE relative_path=? OR substr(relative_path, 1, ?)=?
        """,
        (old, len(old) + 1, old + "/"),
    ).fetchall()
    for row in books:
        updated = replace_prefix(row["relative_path"], old, new)
        if updated is None:
            continue
        conn.execute(
            "UPDATE books SET relative_path=?, folder_name=? WHERE id=?",
            (updated, leaf_name(updated), row["id"]),
        )
        refresh_fts(conn, row["id"])
    files = conn.execute("SELECT id, relative_path FROM book_files").fetchall()
    for row in files:
        updated = replace_prefix(row["relative_path"], old, new)
        if updated is not None:
            conn.execute("UPDATE book_files SET relative_path=? WHERE id=?", (updated, row["id"]))


_SEARCH_COLUMNS = (
    "b.title",
    "b.authors_text",
    "b.series",
    "b.tags_text",
    "b.isbn",
    "b.publisher",
    "b.folder_name",
    "b.relative_path",
    "b.suggested_category",
)


_CN_DIGITS = "零一二三四五六七八九"
_VOLUME_ORD = re.compile(r"第\s*([0-9]{1,3}|[一二三四五六七八九十两]+)\s*([册卷部集篇])")
_VOLUME_SIDE = re.compile(r"(上|中|下)\s*[册卷部集篇]")
_VOLUME_PAREN = re.compile(r"[（(]\s*(上|中|下)\s*[）)]")
_VOLUME_SET = re.compile(r"上\s*中?\s*下\s*[册卷]")


def _cn_number(text: str) -> str:
    if text.isdigit():
        return str(int(text))
    if text == "十":
        return "10"
    if "十" in text:
        left, _, right = text.partition("十")
        tens = _CN_DIGITS.find(left) if left else 1
        ones = _CN_DIGITS.find(right) if right else 0
        if tens < 0 or ones < 0:
            return text
        return str(tens * 10 + ones)
    if len(text) == 1 and text in _CN_DIGITS:
        return str(_CN_DIGITS.find(text))
    return text


def _volume_mark(title: str) -> str:
    """从上册、下卷、第3册这类字样取出册次。套装上下册记成一整套。"""
    text = title or ""
    if _VOLUME_SET.search(text):
        return "全"
    ordinals = [
        f"{_cn_number(matched.group(1))}{matched.group(2)}"
        for matched in _VOLUME_ORD.finditer(text)
    ]
    if ordinals:
        return "".join(ordinals)
    matched = _VOLUME_SIDE.search(text) or _VOLUME_PAREN.search(text)
    return matched.group(1) if matched else ""


def _norm_series_index(value: str) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    try:
        number = float(text)
    except ValueError:
        return text.casefold()
    if number == int(number):
        return str(int(number))
    return str(number)


def _split_distinct_parts(members: list) -> list[list]:
    """册次不同，或同一册次里丛书序号不同，就拆开。缺了标记的副本仍留在唯一的那一组里。"""
    by_volume: dict[str, list[tuple]] = {}
    for row in members:
        volume = _volume_mark(row["title"] or "")
        index = _norm_series_index(row["series_index"] or "")
        by_volume.setdefault(volume, []).append((row, index))
    known_volumes = [key for key in by_volume if key]
    chosen = {key: by_volume[key] for key in known_volumes} if len(known_volumes) > 1 else by_volume
    result: list[list] = []
    for rows in chosen.values():
        known_indexes = {index for _, index in rows if index}
        if len(known_indexes) <= 1:
            result.append([row for row, _ in rows])
            continue
        buckets: dict[str, list] = {}
        for row, index in rows:
            if index:
                buckets.setdefault(index, []).append(row)
        result.extend(buckets.values())
    return result


def _norm_title(value: str) -> str:
    text = (value or "").strip().casefold()
    for mark in ("《", "》", "「", "」", "『", "』"):
        text = text.replace(mark, "")
    return " ".join(text.split())


def _norm_isbn(value: str) -> str:
    return "".join(ch for ch in (value or "").upper() if ch.isalnum())


def _duplicate_source_rows(db: Database, store: str) -> list[dict]:
    with db.transaction() as conn:
        rows = conn.execute(
            """
            SELECT id, title, authors_text, primary_format, size, relative_path, isbn, folder_name,
                   series, series_index
            FROM books
            WHERE missing=0
            ORDER BY relative_path COLLATE NOCASE, id
            """
        ).fetchall()
    return [{**dict(row), "store": store} for row in rows]


def _duplicate_ignores(db: Database) -> set[str]:
    with db.transaction() as conn:
        return {
            row["signature"]
            for row in conn.execute("SELECT signature FROM duplicate_ignores").fetchall()
        }


def _duplicate_signature(members: list[dict], *, prefixed: bool) -> str:
    if prefixed:
        return ",".join(
            f"{row['store']}:{int(row['id'])}"
            for row in sorted(members, key=lambda item: (str(item["store"]), int(item["id"])))
        )
    return ",".join(str(int(row["id"])) for row in sorted(members, key=lambda item: int(item["id"])))


def _build_duplicate_groups(
    rows: list[dict],
    *,
    prefixed: bool,
    ignored: set[str] | None = None,
    ignored_by_store: dict[str, set[str]] | None = None,
) -> list[dict]:
    parent = list(range(len(rows)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(left: int, right: int) -> None:
        left, right = find(left), find(right)
        if left != right:
            parent[right] = left

    seen_title: dict[str, int] = {}
    seen_isbn: dict[str, int] = {}
    for index, row in enumerate(rows):
        title = _norm_title(row.get("title") or "")
        isbn = _norm_isbn(row.get("isbn") or "")
        if title:
            previous = seen_title.get(title)
            if previous is None:
                seen_title[title] = index
            else:
                union(index, previous)
        if len(isbn) >= 10:
            previous = seen_isbn.get(isbn)
            if previous is None:
                seen_isbn[isbn] = index
            else:
                union(index, previous)

    grouped: dict[int, list] = {}
    for index, row in enumerate(rows):
        grouped.setdefault(find(index), []).append(row)

    ignored = ignored or set()
    ignored_by_store = ignored_by_store or {}
    groups = []
    for members in grouped.values():
        for part_members in _split_distinct_parts(members):
            if len(part_members) < 2:
                continue
            signature = _duplicate_signature(part_members, prefixed=prefixed)
            if signature in ignored:
                continue
            if prefixed:
                stores = {str(row.get("store") or "library") for row in part_members}
                if len(stores) == 1:
                    only = next(iter(stores))
                    plain = _duplicate_signature(part_members, prefixed=False)
                    if plain in ignored_by_store.get(only, set()):
                        continue
            titles: list[str] = []
            for row in part_members:
                title = (row.get("title") or row.get("folder_name") or "未命名").strip() or "未命名"
                if title not in titles:
                    titles.append(title)
            same_title = len({_norm_title(title) for title in titles}) == 1
            label = min(titles, key=len) if same_title else " / ".join(titles[:3])
            groups.append(
                {
                    "label": label,
                    "count": len(part_members),
                    "signature": signature,
                    "books": [dict(row) for row in part_members],
                }
            )
    groups.sort(key=lambda item: (-item["count"], item["label"].casefold()))
    return groups


def _paginate_duplicate_groups(groups: list[dict], page: int | None, page_size: int | None) -> dict:
    total_groups = len(groups)
    book_count = sum(item["count"] for item in groups)
    if page_size is None:
        shown = groups
        current = 1
        size = total_groups
    else:
        size = max(1, min(int(page_size), 100))
        pages = max(1, (total_groups + size - 1) // size)
        current = min(max(1, int(page or 1)), pages)
        start = (current - 1) * size
        shown = groups[start : start + size]
    return {
        "groups": shown,
        "group_count": total_groups,
        "book_count": book_count,
        "page": current,
        "page_size": size,
    }


def _attach_duplicate_formats(db_by_store: dict[str, Database], groups: list[dict]) -> None:
    ids_by_store: dict[str, list[int]] = {}
    for group in groups:
        for book in group["books"]:
            store = str(book.get("store") or "library")
            ids_by_store.setdefault(store, []).append(int(book["id"]))
    formats_by_store: dict[str, dict[int, list[str]]] = {}
    for store, book_ids in ids_by_store.items():
        db = db_by_store.get(store)
        if not db:
            formats_by_store[store] = {}
            continue
        with db.transaction() as conn:
            formats_by_store[store] = _formats_for_books(conn, book_ids)
    for group in groups:
        for book in group["books"]:
            store = str(book.get("store") or "library")
            formats = formats_by_store.get(store, {}).get(int(book["id"])) or []
            if not formats and book.get("primary_format"):
                formats = [str(book["primary_format"]).lstrip(".").lower()]
            book["formats"] = formats


def list_duplicates(
    db: Database,
    page: int | None = None,
    page_size: int | None = None,
    store: str = "library",
) -> dict:
    """书名相同，或 ISBN 相同，合成一组。丛书序号或上下册不同的分开。"""
    selected = "shelf" if store == "shelf" else "library"
    rows = _duplicate_source_rows(db, selected)
    groups = _build_duplicate_groups(rows, prefixed=False, ignored=_duplicate_ignores(db))
    result = _paginate_duplicate_groups(groups, page, page_size)
    _attach_duplicate_formats({selected: db}, result["groups"])
    return result


def list_duplicates_combined(
    library: Database,
    shelf: Database,
    page: int | None = None,
    page_size: int | None = None,
) -> dict:
    """未分类 + 已整理一起找重复。"""
    rows = _duplicate_source_rows(library, "library") + _duplicate_source_rows(shelf, "shelf")
    library_ignored = _duplicate_ignores(library)
    shelf_ignored = _duplicate_ignores(shelf)
    groups = _build_duplicate_groups(
        rows,
        prefixed=True,
        ignored=library_ignored,
        ignored_by_store={"library": library_ignored, "shelf": shelf_ignored},
    )
    result = _paginate_duplicate_groups(groups, page, page_size)
    _attach_duplicate_formats({"library": library, "shelf": shelf}, result["groups"])
    return result


def ignore_duplicate_group(db: Database, book_ids: list[int]) -> dict:
    """记下这一组的成员。成员不变时不再出现在重复列表，不删除文件。"""
    ids = sorted({int(book_id) for book_id in book_ids})
    if len(ids) < 2:
        raise ValueError("至少选择两本才能忽视")
    signature = ",".join(str(book_id) for book_id in ids)
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO duplicate_ignores(signature, created_at) VALUES (?, ?) ON CONFLICT(signature) DO NOTHING",
            (signature, now()),
        )
    return {"ok": True, "signature": signature}


def ignore_duplicate_group_combined(
    library: Database,
    shelf: Database,
    books: list[dict],
) -> dict:
    """跨库忽视：签名带 store，并在单库组里同步写入对应库。"""
    cleaned: list[dict] = []
    seen: set[tuple[str, int]] = set()
    for item in books:
        store = "shelf" if str(item.get("store") or "") == "shelf" else "library"
        book_id = int(item.get("id") or 0)
        if book_id <= 0:
            continue
        key = (store, book_id)
        if key in seen:
            continue
        seen.add(key)
        cleaned.append({"store": store, "id": book_id})
    if len(cleaned) < 2:
        raise ValueError("至少选择两本才能忽视")
    signature = _duplicate_signature(cleaned, prefixed=True)
    with library.transaction() as conn:
        conn.execute(
            "INSERT INTO duplicate_ignores(signature, created_at) VALUES (?, ?) ON CONFLICT(signature) DO NOTHING",
            (signature, now()),
        )
    stores = {item["store"] for item in cleaned}
    if len(stores) == 1:
        only = next(iter(stores))
        target = shelf if only == "shelf" else library
        ignore_duplicate_group(target, [item["id"] for item in cleaned])
    return {"ok": True, "signature": signature}


def refresh_suggestions(library: Database, shelf: Database | None = None, standard_path: Path | None = None) -> dict:
    """只给还没匹配过的书算一次推荐分类，结果写入 suggested_category。"""
    from pathlib import Path as PathType

    from .clc import suggest_clc

    del shelf
    source = standard_path if isinstance(standard_path, PathType) else None
    with library.transaction() as conn:
        rows = conn.execute(
            """
            SELECT id, title, tags_text
            FROM books
            WHERE missing=0 AND suggested_ready=0
            """
        ).fetchall()
        if not rows:
            return {"updated": 0, "unchanged": True}
        changes = []
        for row in rows:
            suggestion = suggest_clc(row["title"], row["tags_text"], source)
            changes.append((suggestion, int(row["id"])))
        conn.executemany(
            "UPDATE books SET suggested_category=?, suggested_ready=1 WHERE id=?",
            changes,
        )
    return {"updated": len(changes), "unchanged": False}


def _like_term(term: str) -> tuple[str, list]:
    """按原文片段匹配。三字以下的中文用全文索引会一条都搜不到。"""
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    pattern = f"%{escaped}%"
    clause = "(" + " OR ".join(f"ifnull({column}, '') LIKE ? ESCAPE '\\'" for column in _SEARCH_COLUMNS) + ")"
    return clause, [pattern] * len(_SEARCH_COLUMNS)


_TITLE_STRIP_CHARS = (
    "《「『【〔［（(\"[“‘〈》」』】〕］）)]\"'”’"
    " \t\r\n\u3000\ufeff\u200b\u200c\u200d\ufeff"
    "_*·•．.。、，,;；:：!！?？~～—–-<>{}【】「」『』…⋯`´'"
)
_OTHER_BUCKET = "#"
_HIDDEN_TITLE_INITIALS_KEY = "hidden_title_initials"


def _normalize_initial_char(ch: str) -> str:
    code = ord(ch)
    if 0xFF10 <= code <= 0xFF19:
        return chr(code - 0xFF10 + ord("0"))
    if 0xFF21 <= code <= 0xFF3A:
        return chr(code - 0xFF21 + ord("A"))
    if 0xFF41 <= code <= 0xFF5A:
        return chr(code - 0xFF41 + ord("A"))
    return ch


def _pinyin_letter(ch: str) -> str:
    try:
        from pypinyin import Style, lazy_pinyin
    except ImportError:
        return ""
    try:
        letters = lazy_pinyin(ch, style=Style.FIRST_LETTER, errors="ignore")
        if letters and letters[0] and letters[0][0].isalpha():
            return letters[0][0].upper()
    except Exception:
        return ""
    return ""


def title_initial(title: str | None) -> str:
    """取书名首字母：英文/数字原样，汉字转拼音首字母；跳过前导符号与 BOM。"""
    text = str(title or "").strip()
    i = 0
    length = len(text)
    while i < length and text[i] in _TITLE_STRIP_CHARS:
        i += 1
    if i >= length:
        return _OTHER_BUCKET
    ch = _normalize_initial_char(text[i])
    if ch.isascii() and ch.isalpha():
        return ch.upper()
    if ch.isdigit():
        return ch
    letter = _pinyin_letter(ch)
    if letter:
        return letter
    return _OTHER_BUCKET


def _normalize_title_initial_key(key: str | None) -> str:
    token = str(key or "").strip()
    if not token:
        return ""
    if token == "其他" or token.startswith("其他/") or token == "#" or token.startswith("#/"):
        return _OTHER_BUCKET
    if token.isdigit() and len(token) == 1:
        return token
    return token.upper()


def _matches_title_initial(title: str | None, token: str) -> bool:
    return title_initial(title) == token


def _hidden_title_initials(db: Database) -> set[str]:
    """旧版「其他/字符」键合并为单一 #。"""
    raw = set(json_list(db.setting(_HIDDEN_TITLE_INITIALS_KEY)))
    out: set[str] = set()
    other = False
    for item in raw:
        text = str(item or "")
        if text == "#" or text.startswith("#/"):
            other = True
        elif text:
            out.add(text)
    if other:
        out.add(_OTHER_BUCKET)
    return out


def _is_title_initial_hidden(value: str, hidden: set[str]) -> bool:
    if value.startswith("#/"):
        return _OTHER_BUCKET in hidden
    return value in hidden


def _save_hidden_title_initials(db: Database, hidden: set[str]) -> None:
    db.set_setting(
        _HIDDEN_TITLE_INITIALS_KEY,
        json.dumps(sorted(hidden), ensure_ascii=False),
    )


def _all_title_initials(db: Database) -> set[str]:
    with db.transaction() as conn:
        rows = conn.execute(f"SELECT b.title {_from_sql()} WHERE b.missing=0").fetchall()
    values = {title_initial(row["title"]) for row in rows}
    values.discard("")
    return values


def set_title_initial_hidden(db: Database, key: str | None, hidden: bool) -> dict:
    current = _hidden_title_initials(db)
    if key is None:
        current = _all_title_initials(db) if hidden else set()
        _save_hidden_title_initials(db, current)
        return {"books_hidden": 1 if hidden else 0, "keys": sorted(current), "updated": len(current)}

    token = _normalize_title_initial_key(key)
    if not token:
        raise ValueError("目录无效")
    if hidden:
        current.add(token)
    else:
        current.discard(token)
    _save_hidden_title_initials(db, current)
    return {"key": token, "books_hidden": 1 if hidden else 0, "keys": sorted(current)}


def _restrict_title_initial(conn, where: str, params: list, key: str | None) -> tuple[str, list]:
    token = _normalize_title_initial_key(key)
    if not token:
        return where, params
    rows = conn.execute(f"SELECT b.id, b.title {_from_sql()} WHERE {where}", params).fetchall()
    ids = [int(row["id"]) for row in rows if _matches_title_initial(row["title"], token)]
    if not ids:
        return "1=0", []
    marks = ",".join("?" for _ in ids)
    return f"({where}) AND b.id IN ({marks})", [*params, *ids]


def _exclude_hidden_title_initials(conn, db: Database, where: str, params: list) -> tuple[str, list]:
    hidden = _hidden_title_initials(db)
    if not hidden:
        return where, params
    rows = conn.execute(f"SELECT b.id, b.title {_from_sql()} WHERE {where}", params).fetchall()
    ids = [
        int(row["id"])
        for row in rows
        if not _is_title_initial_hidden(title_initial(row["title"]), hidden)
    ]
    if not ids:
        return "1=0", []
    marks = ",".join("?" for _ in ids)
    return f"({where}) AND b.id IN ({marks})", [*params, *ids]


def _title_initial_suggestions(conn, db: Database, where: str, params: list) -> list[dict]:
    from collections import Counter

    rows = conn.execute(f"SELECT b.title {_from_sql()} WHERE {where}", params).fetchall()
    counts = Counter(title_initial(row["title"]) for row in rows)
    hidden = _hidden_title_initials(db)

    def sort_key(name: str) -> tuple:
        if name.isdigit():
            return (1, name)
        if name == _OTHER_BUCKET:
            return (2, name)
        return (0, name)

    return [
        {
            "name": name,
            "count": counts[name],
            "books_hidden": 1 if _is_title_initial_hidden(name, hidden) else 0,
        }
        for name in sorted(counts, key=sort_key)
    ]


def _filters(conn, args: dict, config: dict) -> tuple[str, list]:
    clauses = ["b.missing=0"]
    params: list = []
    if args.get("folder_id"):
        if args.get("recursive"):
            row_path = args.get("_folder_path")
            if row_path:
                clauses.append("(b.relative_path=? OR substr(b.relative_path, 1, ?)=?)")
                params.extend([row_path, len(row_path) + 1, row_path + "/"])
        else:
            clauses.append("f.parent_id=?")
            params.append(args["folder_id"])
    if args.get("classified"):
        prefix = (config.get("classify_prefix") or "").strip("/")
        if prefix:
            clauses.append("(b.relative_path=? OR substr(b.relative_path, 1, ?)=?)")
            params.extend([prefix, len(prefix) + 1, prefix + "/"])
        else:
            clauses.append("ifnull(p.is_classified, 0)=1")
    if args.get("unclassified"):
        inbox_sql = ["ifnull(p.is_classified, 0)=0"]
        for prefix in config.get("inbox") or []:
            inbox_sql.append("(b.relative_path=? OR substr(b.relative_path, 1, ?)=?)")
            params.extend([prefix, len(prefix) + 1, prefix + "/"])
        clauses.append("(" + " OR ".join(inbox_sql) + ")")
    if args.get("tag"):
        clauses.append(
            "EXISTS (SELECT 1 FROM book_tags bt JOIN tags t ON t.id=bt.tag_id WHERE bt.book_id=b.id AND t.name=?)"
        )
        params.append(args["tag"])
    if args.get("author"):
        clauses.append(
            "EXISTS (SELECT 1 FROM book_authors ba JOIN authors a ON a.id=ba.author_id WHERE ba.book_id=b.id AND a.name=?)"
        )
        params.append(args["author"])
    if args.get("series"):
        clauses.append("b.series=?")
        params.append(args["series"])
    if args.get("language"):
        clauses.append("b.language=?")
        params.append(args["language"])
    if args.get("format"):
        clauses.append("b.primary_format=?")
        params.append(args["format"].lower().lstrip("."))
    if args.get("source"):
        clauses.append("b.metadata_source=?")
        params.append(args["source"])
    if args.get("suggest"):
        clauses.append("b.suggested_category=?")
        params.append(str(args["suggest"]))
    if args.get("path_prefix"):
        prefix = str(args["path_prefix"]).strip("/")
        clauses.append("(b.relative_path=? OR substr(b.relative_path, 1, ?)=?)")
        params.extend([prefix, len(prefix) + 1, prefix + "/"])
    if args.get("ids"):
        marks = ",".join("?" for _ in args["ids"])
        clauses.append(f"b.id IN ({marks})")
        params.extend(args["ids"])
    for term in str(args.get("q") or "").split():
        clause, extra = _like_term(term)
        clauses.append(clause)
        params.extend(extra)
    if conn is not None and not args.get("include_hidden"):
        hidden = conn.execute(
            """
            SELECT relative_path FROM folders
            WHERE missing=0 AND is_book=0 AND books_hidden=1 AND ifnull(relative_path, '')!=''
            """
        ).fetchall()
        for row in hidden:
            prefix = str(row["relative_path"] or "").strip("/")
            if not prefix:
                continue
            clauses.append("NOT (b.relative_path=? OR substr(b.relative_path, 1, ?)=?)")
            params.extend([prefix, len(prefix) + 1, prefix + "/"])
    return " AND ".join(clauses), params


def _from_sql() -> str:
    return """
        FROM books b
        JOIN folders f ON f.id = b.folder_id
        LEFT JOIN folders p ON p.id = f.parent_id
    """


def _with_classify_prefix(db: Database, args: dict, config: dict) -> tuple[dict, dict]:
    config = dict(config)
    if args.get("classified"):
        share = (config.get("classify_share") or "").strip().strip("/")
        if not share and db.setting("smb_host").strip():
            share = "books"
        config["classify_prefix"] = share
    return args, config


def list_books(db: Database, args: dict) -> dict:
    from .metadata import suggest_title
    config = read_config(db)
    args, config = _with_classify_prefix(db, args, config)
    searching = bool(str(args.get("q") or "").strip())
    unpaged = searching or bool(str(args.get("suggest") or "").strip())
    page = max(1, int(args.get("page") or 1))
    page_size = min(1000, max(1, int(args.get("page_size") or 40)))
    sort = SORTS.get(args.get("sort") or "title", SORTS["title"])
    order = "DESC" if str(args.get("order") or "").lower() == "desc" else "ASC"
    use_title_index = bool(args.get("unclassified") or args.get("title_index"))
    with db.transaction() as conn:
        if args.get("folder_id") and args.get("recursive"):
            folder = conn.execute("SELECT relative_path FROM folders WHERE id=?", (args["folder_id"],)).fetchone()
            args = dict(args)
            args["_folder_path"] = folder["relative_path"] if folder else ""
        filter_args = dict(args)
        title_key = filter_args.pop("title_initial", None)
        where, params = _filters(conn, filter_args, config)
        if title_key:
            where, params = _restrict_title_initial(conn, where, params, title_key)
        if use_title_index and not args.get("include_hidden"):
            where, params = _exclude_hidden_title_initials(conn, db, where, params)
        total = conn.execute(f"SELECT COUNT(*) AS n {_from_sql()} WHERE {where}", params).fetchone()["n"]
        limit_sql = "" if unpaged else "LIMIT ? OFFSET ?"
        limit_params = () if unpaged else (page_size, (page - 1) * page_size)
        rows = conn.execute(
            f"""
            SELECT b.id, b.title, b.authors_text, b.publisher, b.isbn, b.tags_text, b.series, b.series_index,
                   b.primary_format, b.relative_path, b.metadata_source, b.confidence,
                   b.language, b.mtime, b.size, b.name_conflict, b.suggested_category,
                   CASE WHEN ifnull(p.is_classified, 0)=0 THEN 1 ELSE 0 END AS parent_open
            {_from_sql()}
            WHERE {where}
            ORDER BY {sort} {order}, b.id
            {limit_sql}
            """,
            (*params, *limit_params),
        ).fetchall()
        if unpaged:
            page = 1
            page_size = total
        if use_title_index:
            facet_where, facet_params = _filters(conn, filter_args, config)
            suggestions = _title_initial_suggestions(conn, db, facet_where, facet_params)
        else:
            suggestion_rows = conn.execute(
                """
                SELECT suggested_category AS name, COUNT(*) AS n
                FROM books
                WHERE missing=0 AND ifnull(suggested_category, '')!=''
                GROUP BY suggested_category
                ORDER BY n DESC, suggested_category
                """
            ).fetchall()
            suggestions = [{"name": row["name"], "count": row["n"]} for row in suggestion_rows]
    items = []
    inbox = config["inbox"]
    book_ids = [int(row["id"]) for row in rows]
    with db.transaction() as conn:
        formats_map = _formats_for_books(conn, book_ids)
    for row in rows:
        item = dict(row)
        unclassified = bool(item.pop("parent_open"))
        path = item["relative_path"]
        if any(path == prefix or path.startswith(prefix + "/") for prefix in inbox):
            unclassified = True
        item["unclassified"] = unclassified
        formats = formats_map.get(int(item["id"])) or []
        if not formats and item.get("primary_format"):
            formats = [str(item["primary_format"]).lstrip(".").lower()]
        item["formats"] = formats
        fix = suggest_title(item.get("title"))
        item["title_issue"] = fix["issue"]
        item["title_suggestion"] = fix["title"] if fix["issue"] else ""
        items.append(item)
    return {"items": items, "total": total, "page": page, "page_size": page_size, "suggestions": suggestions}


def list_book_ids(db: Database, args: dict) -> dict:
    config = read_config(db)
    args, config = _with_classify_prefix(db, args, config)
    with db.transaction() as conn:
        if args.get("folder_id") and args.get("recursive"):
            folder = conn.execute("SELECT relative_path FROM folders WHERE id=?", (args["folder_id"],)).fetchone()
            args = dict(args)
            args["_folder_path"] = folder["relative_path"] if folder else ""
        filter_args = dict(args)
        title_key = filter_args.pop("title_initial", None)
        where, params = _filters(conn, filter_args, config)
        if title_key:
            where, params = _restrict_title_initial(conn, where, params, title_key)
        if bool(args.get("unclassified") or args.get("title_index")) and not args.get("include_hidden"):
            where, params = _exclude_hidden_title_initials(conn, db, where, params)
        rows = conn.execute(f"SELECT b.id {_from_sql()} WHERE {where} ORDER BY b.id", params).fetchall()
    ids = [int(row["id"]) for row in rows]
    return {"ids": ids, "total": len(ids)}


def facets(db: Database, args: dict) -> dict:
    config = read_config(db)
    args, config = _with_classify_prefix(db, args, config)
    with db.transaction() as conn:
        if args.get("folder_id") and args.get("recursive"):
            folder = conn.execute("SELECT relative_path FROM folders WHERE id=?", (args["folder_id"],)).fetchone()
            args = dict(args)
            args["_folder_path"] = folder["relative_path"] if folder else ""
        where, params = _filters(conn, args, config)
        total = conn.execute(f"SELECT COUNT(*) AS n {_from_sql()} WHERE {where}", params).fetchone()["n"]

        def grouped(sql: str) -> list[dict]:
            rows = conn.execute(sql, params).fetchall()
            return [{"name": row["name"], "count": row["n"]} for row in rows]

        tags = grouped(
            f"""
            SELECT t.name AS name, COUNT(*) AS n
            {_from_sql()}
            JOIN book_tags bt ON bt.book_id=b.id
            JOIN tags t ON t.id=bt.tag_id
            WHERE {where}
            GROUP BY t.id ORDER BY n DESC, t.name LIMIT 40
            """
        )
        authors = grouped(
            f"""
            SELECT a.name AS name, COUNT(*) AS n
            {_from_sql()}
            JOIN book_authors ba ON ba.book_id=b.id
            JOIN authors a ON a.id=ba.author_id
            WHERE {where}
            GROUP BY a.id ORDER BY n DESC, a.name LIMIT 40
            """
        )
        formats = grouped(
            f"""
            SELECT b.primary_format AS name, COUNT(*) AS n
            {_from_sql()} WHERE {where} AND b.primary_format IS NOT NULL
            GROUP BY b.primary_format ORDER BY n DESC LIMIT 20
            """
        )
        languages = grouped(
            f"""
            SELECT b.language AS name, COUNT(*) AS n
            {_from_sql()} WHERE {where} AND b.language IS NOT NULL AND b.language != ''
            GROUP BY b.language ORDER BY n DESC LIMIT 20
            """
        )
    return {"total": total, "tags": tags, "authors": authors, "formats": formats, "languages": languages}


def get_book(db: Database, book_id: int) -> dict:
    with db.transaction() as conn:
        row = conn.execute("SELECT * FROM books WHERE id=?", (book_id,)).fetchone()
        if not row:
            raise ValueError("图书不存在")
        files = conn.execute(
            f"""
            SELECT relative_path, ext, size, mtime, is_primary
            FROM book_files WHERE book_id=?
            ORDER BY is_primary DESC, {_format_rank_sql()}, relative_path
            """,
            (book_id,),
        ).fetchall()
        authors = conn.execute(
            "SELECT a.name FROM authors a JOIN book_authors ba ON ba.author_id=a.id WHERE ba.book_id=? ORDER BY a.name",
            (book_id,),
        ).fetchall()
        tags = conn.execute(
            "SELECT t.name FROM tags t JOIN book_tags bt ON bt.tag_id=t.id WHERE bt.book_id=? ORDER BY t.name",
            (book_id,),
        ).fetchall()
        formats = _formats_for_books(conn, [book_id]).get(book_id) or []
    data = dict(row)
    data["files"] = [dict(item) for item in files]
    data["authors"] = [item["name"] for item in authors]
    data["tags"] = [item["name"] for item in tags]
    if not formats and data.get("primary_format"):
        formats = [str(data["primary_format"]).lstrip(".").lower()]
    data["formats"] = formats
    return data


def _split_stored(text: str | None) -> list[str]:
    return [item for item in (text or "").split("、") if item]


def _format_rank_sql() -> str:
    return """
        CASE lower(ext)
            WHEN '.epub' THEN 0 WHEN '.pdf' THEN 1 WHEN '.mobi' THEN 2
            WHEN '.azw3' THEN 3 WHEN '.azw' THEN 4 WHEN '.azw4' THEN 5
            ELSE 99
        END
    """


def _ebook_files(conn, book_id: int) -> list:
    return conn.execute(
        f"""
        SELECT relative_path, ext, is_primary FROM book_files
        WHERE book_id=? AND lower(ext) IN ('.epub', '.pdf', '.mobi', '.azw', '.azw3', '.azw4', '.fb2', '.djvu', '.cbz', '.cbr', '.kfx')
        ORDER BY {_format_rank_sql()}, relative_path
        """,
        (book_id,),
    ).fetchall()


def _writable_files(conn, book_id: int) -> list:
    from .metadata import is_writable_ext

    return [row for row in _ebook_files(conn, book_id) if is_writable_ext(row["ext"])]


def _primary_file(conn, book_id: int):
    row = conn.execute(
        """
        SELECT relative_path, ext FROM book_files
        WHERE book_id=? AND is_primary=1
        ORDER BY id LIMIT 1
        """,
        (book_id,),
    ).fetchone()
    if row:
        return row
    files = _ebook_files(conn, book_id)
    return files[0] if files else None


def _formats_for_books(conn, book_ids: list[int]) -> dict[int, list[str]]:
    if not book_ids:
        return {}
    marks = ",".join("?" for _ in book_ids)
    rows = conn.execute(
        f"""
        SELECT book_id, ext FROM book_files
        WHERE book_id IN ({marks})
          AND lower(ext) IN ('.epub', '.pdf', '.mobi', '.azw', '.azw3', '.azw4', '.fb2', '.djvu', '.cbz', '.cbr', '.kfx')
        ORDER BY book_id, {_format_rank_sql()}, relative_path
        """,
        book_ids,
    ).fetchall()
    result: dict[int, list[str]] = {}
    for row in rows:
        book_id = int(row["book_id"])
        ext = (row["ext"] or "").lower().lstrip(".")
        if not ext:
            continue
        bucket = result.setdefault(book_id, [])
        if ext not in bucket:
            bucket.append(ext)
    return result


def _write_target(conn, book_id: int):
    """只回写当前图书的主格式；同书其他格式文件不动。"""
    from .metadata import is_writable_ext

    primary = _primary_file(conn, book_id)
    if primary and is_writable_ext(primary["ext"]):
        return primary
    writable = _writable_files(conn, book_id)
    return writable[0] if writable else None


_META_SNAPSHOT_COLUMNS = (
    "title",
    "subtitle",
    "series",
    "series_index",
    "language",
    "publisher",
    "pubdate",
    "isbn",
    "description",
    "rating",
    "lock_title",
    "lock_authors",
    "lock_tags",
    "lock_series",
)


def _snapshot_book_meta(conn, book_id: int, row=None) -> dict | None:
    """回写前记下索引字段，失败时用于还原。"""
    current = row or conn.execute("SELECT * FROM books WHERE id=?", (book_id,)).fetchone()
    if not current:
        return None
    data = {key: current[key] for key in _META_SNAPSHOT_COLUMNS}
    data["id"] = int(current["id"])
    data["authors"] = _split_stored(current["authors_text"])
    data["tags"] = _split_stored(current["tags_text"])
    return data


def _restore_book_meta(db: Database, snapshot: dict | None) -> None:
    """回写失败后把索引/锁/作者标签关系滚回写前状态。"""
    if not snapshot:
        return
    book_id = int(snapshot["id"])
    with db.transaction() as conn:
        exists = conn.execute("SELECT id FROM books WHERE id=?", (book_id,)).fetchone()
        if not exists:
            return
        assignments = {
            key: snapshot.get(key) or (0 if key.startswith("lock_") else "")
            for key in _META_SNAPSHOT_COLUMNS
        }
        assignments["series_index_num"] = series_num(str(assignments.get("series_index") or ""))
        sets = ", ".join(f"{key}=?" for key in assignments)
        conn.execute(f"UPDATE books SET {sets} WHERE id=?", (*assignments.values(), book_id))
        set_authors(conn, book_id, list(snapshot.get("authors") or []))
        set_tags(conn, book_id, list(snapshot.get("tags") or []))
        refresh_fts(conn, book_id)


def _opf_seed_fields(row, fields: dict) -> dict:
    """新建 metadata.opf 时用索引补齐书名/作者/标签。"""
    seeded = dict(fields)
    if "title" not in seeded:
        seeded["title"] = row["title"] or ""
    if "authors" not in seeded:
        seeded["authors"] = _split_stored(row["authors_text"])
    if "tags" not in seeded:
        seeded["tags"] = _split_stored(row["tags_text"])
    return seeded


def _write_sidecar_opf(db: Database, row, fields: dict) -> tuple[bool, str | None]:
    """始终尝试写图书目录 metadata.opf；返回 (是否成功, 错误信息)。"""
    from .metadata import sidecar_opf_path, write_opf_fields

    try:
        folder = _place(db, row["relative_path"])
        opf_path = sidecar_opf_path(folder)
        payload = dict(fields)
        if not os.path.isfile(opf_path):
            payload = _opf_seed_fields(row, fields)
        write_opf_fields(opf_path, payload)
        return True, None
    except (OSError, ValueError) as exc:
        return False, str(exc)


def write_back_fields(db: Database, book_id: int, fields: dict) -> dict:
    """回写主格式源文件，并同步写入 metadata.opf；主格式失败时仍尝试 OPF 兜底。"""
    from .metadata import write_book_fields

    if not fields:
        return {"written": 0, "failed": [], "opf_written": False, "opf_error": None}
    ensure_connected(db)
    with db.transaction() as conn:
        row = conn.execute("SELECT * FROM books WHERE id=?", (book_id,)).fetchone()
        target = _write_target(conn, book_id) if row and not row["missing"] else None
    if not row or row["missing"]:
        return {
            "written": 0,
            "failed": [{"id": book_id, "error": "图书不存在或已缺失"}],
            "opf_written": False,
            "opf_error": None,
        }

    written = 0
    failed: list[dict] = []
    if target:
        try:
            path = _place(db, target["relative_path"])
            write_book_fields(path, target["ext"] or "", dict(fields))
            written = 1
        except (OSError, ValueError) as exc:
            failed.append({"id": book_id, "error": str(exc)})
    else:
        failed.append({"id": book_id, "error": "没有可回写的电子书文件"})

    opf_written, opf_error = _write_sidecar_opf(db, row, dict(fields))
    return {
        "written": written,
        "failed": failed,
        "opf_written": opf_written,
        "opf_error": opf_error,
    }


def write_back_tags(db: Database, book_ids: list[int]) -> dict:
    """把索引里的标签写回主格式，并同步 metadata.opf；主格式失败时仍尝试 OPF 兜底。"""
    from .metadata import write_book_tags

    ids = [int(item) for item in book_ids]
    if not ids:
        raise ValueError("请先选择图书")
    ensure_connected(db)
    marks = ",".join("?" for _ in ids)
    with db.transaction() as conn:
        rows = conn.execute(
            f"""
            SELECT id, relative_path, title, authors_text, tags_text, missing
            FROM books WHERE id IN ({marks})
            """,
            ids,
        ).fetchall()
        targets = {book_id: _write_target(conn, book_id) for book_id in ids}
    found = {int(row["id"]): row for row in rows}
    written = 0
    failed: list[dict] = []
    opf_written = 0
    opf_failed: list[dict] = []
    for book_id in ids:
        row = found.get(book_id)
        if not row or row["missing"]:
            failed.append({"id": book_id, "error": "图书不存在或已缺失"})
            continue
        tags = [item for item in (row["tags_text"] or "").split("、") if item]
        fields = {"tags": tags}
        target = targets.get(book_id)
        primary_ok = False
        if target:
            try:
                path = _place(db, target["relative_path"])
                write_book_tags(path, target["ext"] or "", tags)
                primary_ok = True
                written += 1
            except (OSError, ValueError) as exc:
                failed.append({"id": book_id, "error": str(exc)})
        else:
            failed.append({"id": book_id, "error": "没有可回写的电子书文件"})

        ok, err = _write_sidecar_opf(db, row, fields)
        if ok:
            opf_written += 1
        elif err:
            opf_failed.append({"id": book_id, "error": err})
            # 主格式已成功但 OPF 失败时，不把该书算进 failed（failed 只表示主格式）
            if primary_ok:
                pass
    return {
        "written": written,
        "failed": failed,
        "opf_written": opf_written,
        "opf_failed": opf_failed,
    }


def _clean_tag_names(tags: list[str]) -> list[str]:
    names: list[str] = []
    for tag in tags:
        text = (tag or "").strip()
        if text and text not in names:
            names.append(text)
    return names


def edit_book_tags(db: Database, book_ids: list[int], mode: str, tags: list[str]) -> dict:
    """增删或替换选中图书的标签。只有标签实际变化时才锁定并回写电子书源数据。"""
    action = (mode or "").strip()
    if action not in {"add", "remove", "replace"}:
        raise ValueError("请选择添加、移除或替换")
    ids = [int(item) for item in book_ids]
    if not ids:
        raise ValueError("请先选择图书")
    incoming = _clean_tag_names(tags)
    if action != "remove" and not incoming:
        raise ValueError("请填写标签")
    marks = ",".join("?" for _ in ids)
    changed: list[int] = []
    failed: list[dict] = []
    snapshots: dict[int, dict] = {}
    with db.transaction() as conn:
        rows = conn.execute(
            f"SELECT * FROM books WHERE id IN ({marks})",
            ids,
        ).fetchall()
        found = {int(row["id"]): row for row in rows}
        for book_id in ids:
            row = found.get(book_id)
            if not row or row["missing"]:
                failed.append({"id": book_id, "error": "图书不存在或已缺失"})
                continue
            current = [item for item in (row["tags_text"] or "").split("、") if item]
            if action == "add":
                updated = current + [name for name in incoming if name not in current]
            elif action == "remove":
                drop = set(incoming)
                updated = [name for name in current if name not in drop]
            else:
                updated = list(incoming)
            if updated == current:
                continue
            snap = _snapshot_book_meta(conn, book_id, row)
            if snap:
                snapshots[book_id] = snap
            set_tags(conn, book_id, updated)
            conn.execute("UPDATE books SET lock_tags=1 WHERE id=?", (book_id,))
            refresh_fts(conn, book_id)
            changed.append(book_id)
    report = write_back_tags(db, changed) if changed else {"written": 0, "failed": [], "opf_written": 0, "opf_failed": []}
    rolled_back = 0
    for item in report["failed"]:
        snap = snapshots.get(int(item["id"]))
        if not snap:
            continue
        _restore_book_meta(db, snap)
        rolled_back += 1
    return {
        "updated": len(changed) - rolled_back,
        "written": report["written"],
        "failed": failed + report["failed"],
        "unchanged": len(ids) - len(changed) - len(failed),
        "opf_written": report.get("opf_written", 0),
        "opf_failed": report.get("opf_failed", []),
    }


_FOLDER_NAME_LIMIT = 80


def rename_marked_books(db: Database, book_ids: list[int]) -> dict:
    """把带《》或拼音的书名改干净：只改索引并回写电子书源数据，不改磁盘文件夹/文件名。"""
    from .metadata import suggest_title

    ids = [int(item) for item in book_ids]
    if not ids:
        raise ValueError("请先选择图书")
    ensure_connected(db)
    renamed = 0
    written = 0
    failed: list[dict] = []
    for book_id in ids:
        with db.transaction() as conn:
            snap = _snapshot_book_meta(conn, book_id)
        try:
            outcome = _rename_marked_book(db, book_id, suggest_title)
        except (OSError, ValueError) as exc:
            failed.append({"id": book_id, "error": str(exc)})
            continue
        if outcome.get("skipped"):
            continue
        if outcome.get("error"):
            failed.append({"id": book_id, "error": outcome["error"]})
            continue
        report = write_back_fields(db, book_id, outcome["fields"])
        if report["failed"]:
            _restore_book_meta(db, snap)
            failed.append({"id": book_id, "error": report["failed"][0]["error"]})
            continue
        if outcome.get("changed"):
            renamed += 1
        written += report["written"]
    return {"renamed": renamed, "written": written, "failed": failed}


def rename_leading_numbers(db: Database, book_ids: list[int]) -> dict:
    """去掉书名开头的数字：只改索引并回写电子书源数据，不改磁盘文件夹/文件名。"""
    ids = [int(item) for item in book_ids]
    if not ids:
        raise ValueError("请先选择图书")
    ensure_connected(db)
    renamed = 0
    written = 0
    failed: list[dict] = []
    for book_id in ids:
        with db.transaction() as conn:
            snap = _snapshot_book_meta(conn, book_id)
        try:
            outcome = _rename_one_leading_number(db, book_id)
        except (OSError, ValueError) as exc:
            failed.append({"id": book_id, "error": str(exc)})
            continue
        if outcome.get("skipped"):
            continue
        if outcome.get("error"):
            failed.append({"id": book_id, "error": outcome["error"]})
            continue
        report = write_back_fields(db, book_id, outcome["fields"])
        if report["failed"]:
            _restore_book_meta(db, snap)
            failed.append({"id": book_id, "error": report["failed"][0]["error"]})
            continue
        if outcome.get("changed"):
            renamed += 1
        written += report["written"]
    return {"renamed": renamed, "written": written, "failed": failed}


def _rename_one_leading_number(db: Database, book_id: int) -> dict:
    from .metadata import strip_leading_number

    with db.transaction() as conn:
        row = conn.execute("SELECT * FROM books WHERE id=? AND missing=0", (book_id,)).fetchone()
        if not row:
            return {"error": "图书不存在或已缺失"}
        new_title = strip_leading_number(row["title"])
        if not new_title or new_title == (row["title"] or ""):
            return {"skipped": True}
        conn.execute("UPDATE books SET title=?, lock_title=1 WHERE id=?", (new_title, book_id))
        refresh_fts(conn, book_id)
    return {"changed": True, "fields": {"title": new_title}}


def _replace_terms(find: str, finds: list[str] | None) -> list[str]:
    terms = [item for item in (finds or []) if item != ""]
    if not terms and find != "":
        terms = [find]
    unique = list(dict.fromkeys(terms))
    unique.sort(key=len, reverse=True)
    return unique


def prepare_replace(book_ids: list[int], find: str, field: str, finds: list[str] | None = None) -> None:
    if not [int(item) for item in book_ids]:
        raise ValueError("请先选择图书")
    if not _replace_terms(find, finds):
        raise ValueError("请填写要替换的文字")
    if field not in {"title", "author"}:
        raise ValueError("只能替换书名或作者")


def replace_book_titles(
    db: Database,
    book_ids: list[int],
    find: str,
    replace: str,
    field: str = "title",
    finds: list[str] | None = None,
    on_progress=None,
    runner=None,
) -> dict:
    """把选中图书的书名或作者里的一段或多段文字换成另一段，并回写电子书源数据。不改文件夹名。"""
    ids = [int(item) for item in book_ids]
    prepare_replace(ids, find, field, finds)
    terms = _replace_terms(find, finds)
    ensure_connected(db)
    updated = 0
    written = 0
    unchanged = 0
    failed: list[dict] = []
    stopped = False
    total = len(ids)

    def report(done: int) -> None:
        if on_progress:
            on_progress(
                {
                    "phase": "replace",
                    "done": done,
                    "total": total,
                    "updated": updated,
                    "written": written,
                    "failed": len(failed),
                    "unchanged": unchanged,
                }
            )

    report(0)
    for index, book_id in enumerate(ids, start=1):
        if runner is not None and runner.checkpoint() == "cancelled":
            stopped = True
            break
        with db.transaction() as conn:
            snap = _snapshot_book_meta(conn, book_id)
        try:
            outcome = (
                _replace_one_title(db, book_id, terms, replace)
                if field == "title"
                else _replace_one_author(db, book_id, terms, replace)
            )
        except (OSError, ValueError) as exc:
            failed.append({"id": book_id, "error": str(exc)})
            report(index)
            continue
        if outcome.get("skipped"):
            unchanged += 1
        elif outcome.get("error"):
            failed.append({"id": book_id, "error": outcome["error"]})
        else:
            back = write_back_fields(db, book_id, outcome["fields"])
            if back["failed"]:
                _restore_book_meta(db, snap)
                failed.append({"id": book_id, "error": back["failed"][0]["error"]})
            else:
                updated += 1
                written += back["written"]
        report(index)
    return {
        "updated": updated,
        "written": written,
        "unchanged": unchanged,
        "failed": failed,
        "stopped": stopped,
    }


def _apply_terms(value: str, terms: list[str], replace: str) -> str:
    for term in terms:
        value = value.replace(term, replace)
    return value.strip()


def _replace_one_title(db: Database, book_id: int, terms: list[str], replace: str) -> dict:
    with db.transaction() as conn:
        row = conn.execute("SELECT id, title FROM books WHERE id=? AND missing=0", (book_id,)).fetchone()
        if not row:
            return {"error": "图书不存在或已缺失"}
        title = row["title"] or ""
        if not any(term in title for term in terms):
            return {"skipped": True}
        new_title = _apply_terms(title, terms, replace)
        if not new_title:
            return {"error": "改后的书名为空"}
        if new_title == title:
            return {"skipped": True}
        conn.execute("UPDATE books SET title=?, lock_title=1 WHERE id=?", (new_title, book_id))
        refresh_fts(conn, book_id)
    return {"fields": {"title": new_title}}


def _replace_one_author(db: Database, book_id: int, terms: list[str], replace: str) -> dict:
    with db.transaction() as conn:
        row = conn.execute("SELECT id, authors_text FROM books WHERE id=? AND missing=0", (book_id,)).fetchone()
        if not row:
            return {"error": "图书不存在或已缺失"}
        names = _split_stored(row["authors_text"])
        if not any(term in name for name in names for term in terms):
            return {"skipped": True}
        updated = []
        for name in names:
            changed = _apply_terms(name, terms, replace)
            if changed:
                updated.append(changed)
        if not updated:
            return {"error": "改后的作者为空"}
        if updated == names:
            return {"skipped": True}
        set_authors(conn, book_id, updated)
        conn.execute("UPDATE books SET lock_authors=1 WHERE id=?", (book_id,))
        refresh_fts(conn, book_id)
    return {"fields": {"authors": updated}}


def _rename_marked_book(db: Database, book_id: int, suggest_title) -> dict:
    with db.transaction() as conn:
        row = conn.execute("SELECT * FROM books WHERE id=? AND missing=0", (book_id,)).fetchone()
        if not row:
            return {"error": "图书不存在或已缺失"}
        fix = suggest_title(row["title"])
        if not fix["issue"]:
            return {"skipped": True}
        new_title = (fix["title"] or "").strip()
        if not new_title:
            return {"error": "改后的书名为空"}
        changed = new_title != (row["title"] or "") or fix["authors"] is not None
        conn.execute("UPDATE books SET title=?, lock_title=1 WHERE id=?", (new_title, book_id))
        if fix["authors"] is not None:
            set_authors(conn, book_id, fix["authors"])
            conn.execute("UPDATE books SET lock_authors=1 WHERE id=?", (book_id,))
        refresh_fts(conn, book_id)
        tags = _split_stored(row["tags_text"])
    fields: dict = {"title": new_title}
    if fix["authors"] is not None:
        fields["authors"] = fix["authors"]
    if tags:
        fields["tags"] = tags
    return {"changed": changed, "fields": fields}


def rename_book_filename(db: Database, book_id: int, new_stem: str) -> dict:
    """只改主格式电子书文件名（及文件级图书的 relative_path），不改所在文件夹。"""
    stem = (new_stem or "").strip()
    if not stem:
        raise ValueError("文件名不能为空")
    if "/" in stem or "\\" in stem:
        raise ValueError("文件名不能包含路径")
    err = name_error(stem)
    if err:
        raise ValueError(err)
    ensure_connected(db)
    with db.transaction() as conn:
        book = conn.execute("SELECT * FROM books WHERE id=? AND missing=0", (book_id,)).fetchone()
        if not book:
            raise ValueError("图书不存在或已缺失")
        primary = _primary_file(conn, book_id)
        if not primary:
            raise ValueError("没有可改名的电子书文件")
        old_rel = primary["relative_path"]
        old_name = leaf_name(old_rel)
        ext = os.path.splitext(old_name)[1]
        if not ext and primary["ext"]:
            ext = primary["ext"] if str(primary["ext"]).startswith(".") else f".{primary['ext']}"
        new_name = f"{stem}{ext}"
        if new_name == old_name:
            return {"renamed": False, "filename": old_name, "relative_path": old_rel}
        if name_error(new_name):
            raise ValueError(name_error(new_name))
        parent = parent_rel(old_rel) or ""
        new_file_rel = join_rel(parent, new_name) if parent is not None else new_name
        old_abs = _place(db, old_rel)
        new_abs = _place(db, new_file_rel)
        if not os.path.isfile(old_abs):
            raise ValueError("源文件不存在")
        if os.path.exists(new_abs):
            raise ValueError("同名文件已存在")
        os.rename(old_abs, new_abs)
        conn.execute(
            "UPDATE book_files SET relative_path=? WHERE book_id=? AND relative_path=?",
            (new_file_rel, book_id, old_rel),
        )
        book_rel = book["relative_path"]
        file_level = os.path.splitext(book_rel)[1].lower() in FORMAT_RANK
        if file_level and book_rel == old_rel:
            conn.execute(
                "UPDATE books SET relative_path=? WHERE id=?",
                (new_file_rel, book_id),
            )
        refresh_fts(conn, book_id)
    return {"renamed": True, "filename": new_name, "relative_path": new_file_rel}


def update_book(db: Database, book_id: int, payload: dict) -> dict:
    filename = payload.get("filename")
    with db.transaction() as conn:
        row = conn.execute("SELECT * FROM books WHERE id=?", (book_id,)).fetchone()
        if not row:
            raise ValueError("图书不存在")
        snapshot = _snapshot_book_meta(conn, book_id, row)
        assignments: dict[str, Any] = {}
        if "title" in payload:
            assignments["title"] = (payload.get("title") or "").strip()
            assignments["lock_title"] = 1 if payload.get("lock_title", True) else 0
        elif "lock_title" in payload:
            assignments["lock_title"] = 1 if payload["lock_title"] else 0
        if "series" in payload or "series_index" in payload:
            if "series" in payload:
                assignments["series"] = (payload.get("series") or "").strip()
            if "series_index" in payload:
                assignments["series_index"] = str(payload.get("series_index") or "")
                assignments["series_index_num"] = series_num(assignments["series_index"])
            assignments["lock_series"] = 1 if payload.get("lock_series", True) else 0
        elif "lock_series" in payload:
            assignments["lock_series"] = 1 if payload["lock_series"] else 0
        for column in ("subtitle", "language", "publisher", "pubdate", "isbn", "description", "rating"):
            if column in payload:
                assignments[column] = payload.get(column) or ""
        if assignments:
            sets = ", ".join(f"{key}=?" for key in assignments)
            conn.execute(f"UPDATE books SET {sets} WHERE id=?", (*assignments.values(), book_id))
        if "authors" in payload:
            set_authors(conn, book_id, list(payload.get("authors") or []))
            lock = 1 if payload.get("lock_authors", True) else 0
            conn.execute("UPDATE books SET lock_authors=? WHERE id=?", (lock, book_id))
        elif "lock_authors" in payload:
            conn.execute(
                "UPDATE books SET lock_authors=? WHERE id=?",
                (1 if payload["lock_authors"] else 0, book_id),
            )
        if "tags" in payload:
            set_tags(conn, book_id, list(payload.get("tags") or []))
            lock = 1 if payload.get("lock_tags", True) else 0
            conn.execute("UPDATE books SET lock_tags=? WHERE id=?", (lock, book_id))
        elif "lock_tags" in payload:
            conn.execute(
                "UPDATE books SET lock_tags=? WHERE id=?",
                (1 if payload["lock_tags"] else 0, book_id),
            )
        refresh_fts(conn, book_id)
    changed = _changed_meta_fields(row, payload)
    result = get_book(db, book_id)
    if changed:
        report = write_back_fields(db, book_id, changed)
        if report["failed"]:
            _restore_book_meta(db, snapshot)
            result = get_book(db, book_id)
            result["meta_error"] = report["failed"][0]["error"]
        elif report["written"]:
            result["meta_written"] = True
            result["meta_fields"] = list(changed)
        if report.get("opf_written"):
            result["opf_written"] = True
            result["opf_fields"] = list(changed)
        if report.get("opf_error"):
            result["opf_error"] = report["opf_error"]
    if filename is not None:
        try:
            renamed = rename_book_filename(db, book_id, str(filename))
            result["file_renamed"] = renamed.get("renamed", False)
            result["filename"] = renamed.get("filename")
            if renamed.get("renamed"):
                kept = {
                    key: result[key]
                    for key in ("meta_written", "meta_fields", "meta_error", "opf_written", "opf_fields", "opf_error")
                    if key in result
                }
                result = get_book(db, book_id)
                result.update(kept)
                result["file_renamed"] = True
                result["filename"] = renamed.get("filename")
        except (OSError, ValueError) as exc:
            result["file_rename_error"] = str(exc)
    return result


def _changed_meta_fields(row, payload: dict) -> dict:
    """只收集图书详情里真正改过、需要回写的字段。"""
    changed: dict = {}
    if "title" in payload:
        title = (payload.get("title") or "").strip()
        if title != (row["title"] or ""):
            changed["title"] = title
    if "authors" in payload:
        authors = _clean_tag_names(list(payload.get("authors") or []))
        if authors != _split_stored(row["authors_text"]):
            changed["authors"] = authors
    if "tags" in payload:
        tags = _clean_tag_names(list(payload.get("tags") or []))
        if tags != _split_stored(row["tags_text"]):
            changed["tags"] = tags
    for column in ("publisher", "isbn", "description", "series", "series_index"):
        if column not in payload:
            continue
        value = str(payload.get(column) or "").strip()
        if value != str(row[column] or "").strip():
            changed[column] = value
    return changed


def list_tags(db: Database) -> list[dict]:
    with db.transaction() as conn:
        rows = conn.execute(
            """
            SELECT t.id, t.name, COUNT(bt.book_id) AS count
            FROM tags t
            JOIN book_tags bt ON bt.tag_id=t.id
            JOIN books b ON b.id=bt.book_id AND b.missing=0
            GROUP BY t.id
            ORDER BY count DESC, t.name
            """
        ).fetchall()
    return [dict(row) for row in rows]


def rename_tag(db: Database, tag_id: int, name: str) -> dict:
    name = (name or "").strip()
    if not name:
        raise ValueError("标签名无效")
    snapshots: dict[int, dict] = {}
    with db.transaction() as conn:
        current = conn.execute("SELECT * FROM tags WHERE id=?", (tag_id,)).fetchone()
        if not current:
            raise ValueError("标签不存在")
        other = conn.execute("SELECT id FROM tags WHERE name=? AND id<>?", (name, tag_id)).fetchone()
        if other:
            raise ValueError("已有同名标签，请改用合并")
        books = conn.execute("SELECT book_id FROM book_tags WHERE tag_id=?", (tag_id,)).fetchall()
        for row in books:
            book_id = int(row["book_id"])
            snap = _snapshot_book_meta(conn, book_id)
            if snap:
                snapshots[book_id] = snap
        conn.execute("UPDATE tags SET name=? WHERE id=?", (name, tag_id))
        for row in books:
            _rewrite_text(conn, row["book_id"])
            conn.execute("UPDATE books SET lock_tags=1 WHERE id=?", (row["book_id"],))
        book_ids = [int(row["book_id"]) for row in books]
    report = write_back_tags(db, book_ids) if book_ids else {"written": 0, "failed": []}
    for item in report["failed"]:
        _restore_book_meta(db, snapshots.get(int(item["id"])))
    return {"id": tag_id, "name": name, "written": report["written"], "failed": report["failed"]}


def merge_tags(db: Database, source_id: int, target_id: int) -> dict:
    if source_id == target_id:
        raise ValueError("不能把标签合并到自己")
    snapshots: dict[int, dict] = {}
    with db.transaction() as conn:
        source = conn.execute("SELECT * FROM tags WHERE id=?", (source_id,)).fetchone()
        target = conn.execute("SELECT * FROM tags WHERE id=?", (target_id,)).fetchone()
        if not source or not target:
            raise ValueError("标签不存在")
        links = conn.execute("SELECT book_id FROM book_tags WHERE tag_id=?", (source_id,)).fetchall()
        for row in links:
            book_id = int(row["book_id"])
            snap = _snapshot_book_meta(conn, book_id)
            if snap:
                snapshots[book_id] = snap
        for row in links:
            exists = conn.execute(
                "SELECT 1 FROM book_tags WHERE book_id=? AND tag_id=?",
                (row["book_id"], target_id),
            ).fetchone()
            if exists:
                conn.execute(
                    "DELETE FROM book_tags WHERE book_id=? AND tag_id=?",
                    (row["book_id"], source_id),
                )
            else:
                conn.execute(
                    "UPDATE book_tags SET tag_id=? WHERE book_id=? AND tag_id=?",
                    (target_id, row["book_id"], source_id),
                )
            conn.execute("UPDATE books SET lock_tags=1 WHERE id=?", (row["book_id"],))
            _rewrite_text(conn, row["book_id"])
        conn.execute("DELETE FROM tags WHERE id=?", (source_id,))
        book_ids = [int(row["book_id"]) for row in links]
    report = write_back_tags(db, book_ids) if book_ids else {"written": 0, "failed": []}
    for item in report["failed"]:
        _restore_book_meta(db, snapshots.get(int(item["id"])))
    return {"id": target_id, "name": target["name"], "written": report["written"], "failed": report["failed"]}


def outermost(paths: list[str]) -> list[str]:
    kept: list[str] = []
    for path in sorted(set(paths), key=len):
        if any(path == item or path.startswith(item + "/") for item in kept):
            continue
        kept.append(path)
    return kept


def book_paths(conn, book_ids: list[int]) -> list[str]:
    """返回可移动的图书路径；文件级多格式图书归一到所在文件夹。"""
    if not book_ids:
        return []
    marks = ",".join("?" for _ in book_ids)
    rows = conn.execute(
        f"SELECT relative_path FROM books WHERE id IN ({marks}) AND missing=0",
        book_ids,
    ).fetchall()
    paths: list[str] = []
    for row in rows:
        relative = str(row["relative_path"] or "")
        ext = os.path.splitext(relative)[1].lower()
        if ext in FORMAT_RANK and "/" in relative:
            paths.append(relative.rsplit("/", 1)[0])
        else:
            paths.append(relative)
    return paths


def folder_paths(conn, folder_ids: list[int]) -> list[str]:
    if not folder_ids:
        return []
    marks = ",".join("?" for _ in folder_ids)
    rows = conn.execute(
        f"SELECT relative_path FROM folders WHERE id IN ({marks}) AND missing=0 AND is_book=0 AND relative_path<>''",
        folder_ids,
    ).fetchall()
    return [row["relative_path"] for row in rows]

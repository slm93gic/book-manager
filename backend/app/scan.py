"""三阶段扫描：走目录、解析 EPUB/PDF/MOBI/AZW3 等电子书源数据。"""

from __future__ import annotations

import os
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from .catalog import apply_parsed, refresh_fts, root_folder, set_authors, set_tags
from .db import Database, now
from .metadata import clean_text, head_hash, parse_book_folder, parse_formats
from .paths import (
    FORMAT_RANK,
    confined,
    excluded_name,
    from_long,
    included_book,
    io_kind,
    join_rel,
    link_escapes,
    list_children,
)


class Runner:
    def checkpoint(self) -> str:
        return "running"

    def pause(self, message: str = "") -> None:
        return None


def _extensions(config: dict) -> set[str]:
    return {item.lower().lstrip(".") for item in config["extensions"]}


def _is_book(files, extensions: set[str]) -> bool:
    for entry in files:
        ext = os.path.splitext(entry.name)[1].lower().lstrip(".")
        if ext in extensions:
            return True
    return False


def _choose_primary(files, extensions: set[str]):
    candidates = []
    for entry in files:
        ext = os.path.splitext(entry.name)[1].lower()
        if ext.lstrip(".") in extensions:
            candidates.append((FORMAT_RANK.get(ext, 99), entry.name.lower(), entry))
    if not candidates:
        return None
    candidates.sort()
    return candidates[0][2]


def _parse_task(task: dict) -> dict:
    result = {"id": task["id"], "hash": None, "meta": None, "error": None}
    try:
        sources = list(task.get("sources") or [])
        if not sources and task.get("primary_path"):
            sources = [{"path": task["primary_path"], "ext": task.get("ext") or ""}]
        if sources:
            result["hash"] = head_hash(sources[0]["path"])
            result["meta"] = parse_formats(sources)
    except Exception as exc:  # 单本失败不能打断整库扫描
        result["error"] = str(exc)
    return result


def scan_library(db: Database, config: dict, runner: Runner | None = None, on_progress=None, on_error=None) -> str:
    runner = runner or Runner()
    root = config["library_root"]
    if not root or not os.path.isdir(root):
        raise ValueError("书库目录不存在")
    extensions = _extensions(config)
    excludes = config["excludes"]
    includes = config["includes"]
    progress = {"phase": "walk", "dirs": 0, "books": 0, "parsed": 0, "failed": 0, "current": ""}

    def bump(force: bool = False) -> None:
        if on_progress:
            on_progress(dict(progress), force)

    with db.transaction() as conn:
        current = conn.execute("SELECT COALESCE(MAX(scan_gen), 0) AS n FROM folders").fetchone()["n"]
        gen = int(current) + 1
        conn.execute("UPDATE books SET seen=0")
        root_folder(conn, root)

    tasks: list[dict] = []
    buffer: list[dict] = []
    visited: set[str] = set()
    workers = max(1, int(config.get("concurrency") or 1))
    pool = ThreadPoolExecutor(max_workers=workers)
    inflight: dict = {}
    areas = [(root, "")]

    def apply_done(done: set) -> None:
        rows = []
        for future in done:
            task = inflight.pop(future, None)
            if task is None:
                continue
            try:
                result = future.result()
            except Exception as exc:
                result = {"id": task["id"], "hash": None, "meta": None, "error": str(exc)}
            rows.append(result)
        if not rows:
            return
        with db.transaction() as conn:
            for result in rows:
                if result.get("error"):
                    progress["failed"] += 1
                    if on_error:
                        on_error(str(result.get("id")), result["error"])
                if result.get("hash"):
                    conn.execute(
                        "UPDATE books SET head_hash=? WHERE id=?",
                        (result["hash"], result["id"]),
                    )
                if result.get("meta"):
                    apply_parsed(conn, result["id"], result["meta"])
                progress["parsed"] += 1
        bump(progress["parsed"] % 10 == 0)

    def drain(block: bool) -> str | None:
        if not inflight:
            return None
        if not block:
            done = {future for future in inflight if future.done()}
            if done:
                apply_done(done)
            return None
        pending = set(inflight)
        while pending:
            if runner.checkpoint() == "cancelled":
                return "cancelled"
            done, pending = wait(pending, timeout=0.4, return_when=FIRST_COMPLETED)
            if done:
                apply_done(done)
        return None

    def enqueue(new_tasks: list[dict]) -> None:
        for task in new_tasks:
            future = pool.submit(_parse_task, task)
            inflight[future] = task
    def flush() -> None:
        if not buffer:
            return
        before = len(tasks)
        with db.transaction() as conn:
            for item in buffer:
                _upsert(conn, item, gen, tasks)
        buffer.clear()
        enqueue(tasks[before:])
        drain(False)
        bump(True)

    try:
        for disk_root, prefix in areas:
            stack: list[tuple[str, bool]] = [("", False)]
            while stack:
                state = runner.checkpoint()
                if state == "cancelled":
                    flush()
                    return "cancelled"
                inner, inside_book = stack.pop()
                rel = join_rel(prefix, inner) if prefix else inner
                progress["dirs"] += 1
                progress["current"] = rel or "/"
                if progress["dirs"] % 25 == 0:
                    drain(False)
                    bump()
                try:
                    abs_path = confined(disk_root, inner)
                    real = os.path.normcase(os.path.realpath(from_long(abs_path)))
                    if real in visited:
                        continue
                    visited.add(real)
                    children = list_children(abs_path)
                except OSError as exc:
                    kind = io_kind(exc)
                    if kind == "断线":
                        stack.append((inner, inside_book))
                        progress["dirs"] -= 1
                        runner.pause("SMB 断开，已暂停，可继续")
                        continue
                    progress["failed"] += 1
                    if on_error:
                        on_error(rel or "/", f"{kind}: {exc}")
                    continue
                files = []
                subdirs = []
                for entry in children:
                    child_rel = join_rel(rel, entry.name)
                    if entry.is_dir:
                        if excluded_name(entry.name, excludes):
                            continue
                        if entry.is_link and link_escapes(disk_root, entry.path):
                            progress["failed"] += 1
                            if on_error:
                                on_error(child_rel, "符号链接越出书库")
                            continue
                        subdirs.append(entry)
                    elif entry.is_link and link_escapes(disk_root, entry.path):
                        continue
                    else:
                        files.append(entry)
                detected = _is_book(files, extensions) and inner != ""
                if detected and not included_book(rel, includes):
                    detected = False
                if detected:
                    progress["books"] += 1
                if prefix and inner == "":
                    display_name = prefix
                elif rel:
                    display_name = rel.split("/")[-1]
                else:
                    display_name = os.path.basename(os.path.abspath(disk_root)) or "书库"
                if detected or not inside_book:
                    buffer.append(
                        {
                            "rel": rel,
                            "name": display_name,
                            "is_book": detected,
                            "files": files,
                            "abs_path": abs_path,
                        }
                    )
                if len(buffer) >= 80:
                    flush()
                child_inside = inside_book or detected
                for entry in sorted(subdirs, key=lambda item: item.name.lower(), reverse=True):
                    stack.append((join_rel(inner, entry.name), child_inside))
        flush()
        progress["phase"] = "parse"
        bump(True)
        if drain(True) == "cancelled":
            return "cancelled"

        with db.transaction() as conn:
            conn.execute("UPDATE books SET missing=1 WHERE seen=0")
            conn.execute("UPDATE folders SET missing=1 WHERE scan_gen<? AND relative_path<>''", (gen,))
            conn.execute("UPDATE folders SET missing=0, scan_gen=? WHERE relative_path=''", (gen,))
        progress["phase"] = "relink"
        bump(True)
        with db.transaction() as conn:
            _relink(conn, gen)
        with db.transaction() as conn:
            conn.execute(
                "INSERT INTO settings(key, value) VALUES('last_scan_at', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (now(),),
            )
            progress["phase"] = "done"
            bump(True)
            return "completed"
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def scan_library_store(library: Database, config: dict, runner: Runner | None = None, on_progress=None, on_error=None) -> str:
    """只扫描未分类书库（原始数据目录）。"""
    library_config = dict(config)
    library_config["classify_root"] = ""
    library_config["classify_share"] = ""
    return scan_library(library, library_config, runner, on_progress, on_error)


def scan_shelf_store(library: Database, shelf: Database, config: dict, runner: Runner | None = None, on_progress=None, on_error=None) -> str:
    """只扫描已整理目录（迁移目标 / books）。"""
    from .catalog import classify_destination, sync_shelf

    try:
        root, _share = classify_destination(library)
    except ValueError as exc:
        raise ValueError(str(exc) or "未设置迁移目标目录") from exc
    if not root or not os.path.isdir(root):
        raise ValueError("迁移目标目录不存在")
    sync_shelf(library, shelf)
    shelf_config = dict(config)
    shelf_config["classify_root"] = ""
    shelf_config["classify_share"] = ""
    shelf_config["library_root"] = root
    return scan_library(shelf, shelf_config, runner, on_progress, on_error)


def scan_stores(library: Database, shelf: Database, config: dict, runner: Runner | None = None, on_progress=None, on_error=None) -> str:
    """依次扫描未分类和已整理；测试或需要全量刷新时使用。"""
    status = scan_library_store(library, config, runner, on_progress, on_error)
    if status != "completed":
        return status
    try:
        return scan_shelf_store(library, shelf, config, runner, on_progress, on_error)
    except ValueError:
        return status


def _ranked_ebooks(files) -> list:
    ranked = []
    for entry in files:
        ext = os.path.splitext(entry.name)[1].lower()
        if ext in FORMAT_RANK:
            ranked.append((FORMAT_RANK[ext], entry.name.lower(), entry))
    ranked.sort()
    return ranked


def _upsert_one_book(
    conn,
    *,
    book_rel: str,
    folder_id: int,
    folder_name: str,
    title_hint: str,
    parent_name: str,
    primary,
    attachments: list,
    sources: list[dict],
    gen: int,
    tasks: list[dict],
    file_level: bool = False,
) -> None:
    """写入/更新一本图书。file_level=True 时 book_rel 指向具体电子书文件。"""
    primary_ext = os.path.splitext(primary.name)[1].lower()
    total_size = sum(entry.size for entry in attachments)
    mtime = max((entry.mtime for entry in attachments), default=primary.mtime)
    sig = f"{primary.size}:{primary.mtime}:{primary.name.lower()}"
    book = conn.execute("SELECT * FROM books WHERE relative_path=?", (book_rel,)).fetchone()
    if book:
        conn.execute(
            """
            UPDATE books
            SET folder_id=?, folder_name=?, size=?, mtime=?, file_sig=?, primary_format=?,
                missing=0, seen=1, scan_gen=?
            WHERE id=?
            """,
            (
                folder_id,
                folder_name,
                total_size,
                mtime,
                sig,
                primary_ext.lstrip("."),
                gen,
                book["id"],
            ),
        )
        book_id = book["id"]
        source = book["metadata_source"] or ""
        if not clean_text(book["title"]):
            source = "filename"
        skip = book["file_sig"] == sig and source not in ("", "filename") and book["head_hash"]
        if source in ("", "filename"):
            apply_parsed(conn, book_id, parse_book_folder(title_hint, parent_name))
    else:
        cur = conn.execute(
            """
            INSERT INTO books(
              folder_id, relative_path, folder_name, size, mtime, file_sig, primary_format,
              missing, seen, born_gen, scan_gen, metadata_source, confidence, title
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 1, ?, ?, 'filename', 'low', ?)
            """,
            (
                folder_id,
                book_rel,
                folder_name,
                total_size,
                mtime,
                sig,
                primary_ext.lstrip("."),
                gen,
                gen,
                title_hint,
            ),
        )
        book_id = int(cur.lastrowid)
        apply_parsed(conn, book_id, parse_book_folder(title_hint, parent_name))
        skip = False
    conn.execute("DELETE FROM book_files WHERE book_id=?", (book_id,))
    for entry in attachments:
        ext = os.path.splitext(entry.name)[1].lower()
        file_rel = book_rel if file_level else join_rel(book_rel, entry.name)
        is_primary = entry.name == primary.name
        conn.execute(
            """
            INSERT INTO book_files(book_id, relative_path, ext, size, mtime, is_primary)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (book_id, file_rel, ext, entry.size, entry.mtime, 1 if is_primary else 0),
        )
    if not skip:
        tasks.append(
            {
                "id": book_id,
                "primary_path": primary.path,
                "ext": primary_ext,
                "sources": sources,
                "sig": sig,
            }
        )


def _upsert(conn, item: dict, gen: int, tasks: list[dict]) -> None:
    rel = item["rel"]
    parent = None if rel == "" else (rel.rsplit("/", 1)[0] if "/" in rel else "")
    parent_id = None
    if parent is not None:
        row = conn.execute("SELECT id FROM folders WHERE relative_path=?", (parent,)).fetchone()
        parent_id = row["id"] if row else None
    ranked = _ranked_ebooks(item["files"]) if item["is_book"] else []
    # 同夹多格式时，目录只作容器；每种格式单独成书，方便列表展示和后续删除
    folder_is_book = 1 if item["is_book"] and len(ranked) <= 1 else 0
    existing = conn.execute("SELECT id FROM folders WHERE relative_path=?", (rel,)).fetchone()
    if existing:
        conn.execute(
            """
            UPDATE folders
            SET parent_id=?, name=?, is_book=?, missing=0, scan_gen=?
            WHERE id=?
            """,
            (parent_id, item["name"], folder_is_book, gen, existing["id"]),
        )
        folder_id = existing["id"]
    else:
        cur = conn.execute(
            """
            INSERT INTO folders(relative_path, parent_id, name, is_book, is_classified, missing, scan_gen)
            VALUES (?, ?, ?, ?, 0, 0, ?)
            """,
            (rel, parent_id, item["name"], folder_is_book, gen),
        )
        folder_id = int(cur.lastrowid)
    if not item["is_book"] or not ranked:
        return
    parent_name = parent.rsplit("/", 1)[-1] if parent else ""
    if len(ranked) == 1:
        primary = ranked[0][2]
        _upsert_one_book(
            conn,
            book_rel=rel,
            folder_id=folder_id,
            folder_name=item["name"],
            title_hint=item["name"],
            parent_name=parent_name,
            primary=primary,
            attachments=item["files"],
            sources=[{"path": primary.path, "ext": os.path.splitext(primary.name)[1].lower()}],
            gen=gen,
            tasks=tasks,
            file_level=False,
        )
        return
    # 多格式：每种格式一条记录；书名仍用文件夹名，避免卡片显示成 book.epub 的文件名
    for _, _, entry in ranked:
        ext = os.path.splitext(entry.name)[1].lower()
        book_rel = join_rel(rel, entry.name)
        _upsert_one_book(
            conn,
            book_rel=book_rel,
            folder_id=folder_id,
            folder_name=item["name"],
            title_hint=item["name"],
            parent_name=parent_name,
            primary=entry,
            attachments=[entry],
            sources=[{"path": entry.path, "ext": ext}],
            gen=gen,
            tasks=tasks,
            file_level=True,
        )


def _relink(conn, gen: int) -> None:
    missing = conn.execute(
        """
        SELECT * FROM books
        WHERE missing=1 AND head_hash IS NOT NULL AND head_hash != ''
        """
    ).fetchall()
    used: set[int] = set()
    for old in missing:
        rows = conn.execute(
            """
            SELECT * FROM books
            WHERE missing=0 AND born_gen=? AND head_hash=? AND ifnull(size, -1)=ifnull(?, -1)
              AND ifnull(title, '')=ifnull(?, '') AND ifnull(authors_text, '')=ifnull(?, '')
            """,
            (gen, old["head_hash"], old["size"], old["title"] or "", old["authors_text"] or ""),
        ).fetchall()
        rows = [row for row in rows if row["id"] not in used and row["id"] != old["id"]]
        if len(rows) != 1:
            continue
        new = rows[0]
        used.add(new["id"])
        if old["lock_title"]:
            conn.execute(
                "UPDATE books SET title=?, subtitle=?, lock_title=1 WHERE id=?",
                (old["title"], old["subtitle"], new["id"]),
            )
        if old["lock_series"]:
            conn.execute(
                """
                UPDATE books
                SET series=?, series_index=?, series_index_num=?, lock_series=1
                WHERE id=?
                """,
                (old["series"], old["series_index"], old["series_index_num"], new["id"]),
            )
        if old["lock_authors"]:
            names = conn.execute(
                """
                SELECT a.name FROM authors a
                JOIN book_authors ba ON ba.author_id=a.id
                WHERE ba.book_id=?
                """,
                (old["id"],),
            ).fetchall()
            set_authors(conn, new["id"], [row["name"] for row in names])
            conn.execute("UPDATE books SET lock_authors=1 WHERE id=?", (new["id"],))
        if old["lock_tags"]:
            names = conn.execute(
                """
                SELECT t.name FROM tags t
                JOIN book_tags bt ON bt.tag_id=t.id
                WHERE bt.book_id=?
                """,
                (old["id"],),
            ).fetchall()
            set_tags(conn, new["id"], [row["name"] for row in names])
            conn.execute("UPDATE books SET lock_tags=1 WHERE id=?", (new["id"],))
        refresh_fts(conn, new["id"])
        conn.execute("DELETE FROM book_fts WHERE rowid=?", (old["id"],))
        conn.execute("DELETE FROM books WHERE id=?", (old["id"],))

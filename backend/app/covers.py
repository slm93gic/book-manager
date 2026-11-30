"""封面缩略图缓存在本机，不在扫描过程中生成。"""

from __future__ import annotations

import io
import os
import subprocess
import sys
import zipfile
from pathlib import Path

from .db import Database, json_list
from .paths import DEFAULT_EXTENSIONS, placed_path


def cover_path(db: Database, book_id: int) -> Path | None:
    with db.transaction() as conn:
        book = conn.execute("SELECT * FROM books WHERE id=? AND missing=0", (book_id,)).fetchone()
        if not book:
            return None
        files = conn.execute(
            "SELECT relative_path, ext, is_primary, mtime FROM book_files WHERE book_id=?",
            (book_id,),
        ).fetchall()
    root = db.setting("library_root")
    classify = db.setting("classify_root")
    share = db.setting("classify_share")
    if not root:
        return None
    extensions = {item.lower().lstrip(".") for item in json_list(db.setting("extensions"))} or set(DEFAULT_EXTENSIONS)
    source = _find_source(root, book["relative_path"], files, extensions, classify, share)
    if not source:
        return None
    name = f"shelf-{book_id}.jpg" if db.path.stem == "shelf" else f"{book_id}.jpg"
    cache = db.path.parent / "covers" / name
    failed = cache.with_suffix(".fail")
    try:
        source_mtime = os.path.getmtime(source[0])
    except OSError:
        return None
    if cache.exists() and cache.stat().st_mtime >= source_mtime:
        return cache
    if failed.exists() and failed.stat().st_mtime >= source_mtime:
        return None
    try:
        _write_thumb(source, cache)
    except Exception:
        failed.parent.mkdir(parents=True, exist_ok=True)
        failed.write_bytes(b"")
        return None
    failed.unlink(missing_ok=True)
    return cache if cache.exists() else None


_COVER_NAMES = {"cover.jpg", "cover.jpeg", "cover.png", "cover.webp"}


def _named_cover(directory: str) -> str | None:
    matches = []
    try:
        with os.scandir(directory) as scan:
            for entry in scan:
                if not entry.is_file(follow_symlinks=False):
                    continue
                name = entry.name.lower()
                if name in _COVER_NAMES:
                    matches.append((0 if name == "cover.jpg" else 1, entry.path))
    except OSError:
        return None
    if not matches:
        return None
    matches.sort()
    return matches[0][1]


def _directory_is_book(directory: str, extensions: set[str]) -> bool:
    try:
        with os.scandir(directory) as scan:
            for entry in scan:
                if not entry.is_file(follow_symlinks=False):
                    continue
                ext = os.path.splitext(entry.name)[1].lower().lstrip(".")
                if ext in extensions:
                    return True
    except OSError:
        return False
    return False


def _nested_cover(directory: str, extensions: set[str]) -> str | None:
    try:
        with os.scandir(directory) as scan:
            children = [entry for entry in scan if entry.is_dir(follow_symlinks=False)]
    except OSError:
        return None
    for entry in children:
        if _directory_is_book(entry.path, extensions):
            continue
        found = _named_cover(entry.path)
        if found:
            return found
    return None


def _find_source(root: str, folder: str, files, extensions: set[str], classify_root: str = "", classify_share: str = "") -> tuple[str, str] | None:
    folder_abs = placed_path(root, classify_root, classify_share, folder)
    # 多格式拆成文件级图书时，relative_path 指向具体文件，封面仍在父目录
    cover_dir = os.path.dirname(folder_abs) if os.path.isfile(folder_abs) else folder_abs
    named = _named_cover(cover_dir) or _nested_cover(cover_dir, extensions)
    if named:
        return named, "image"
    images = []
    ebook_candidates: list[tuple[int, str, str]] = []
    rank = {".epub": 0, ".pdf": 1, ".mobi": 2, ".azw3": 3, ".azw": 4, ".azw4": 5}
    for row in files:
        ext = (row["ext"] or "").lower()
        if ext and not ext.startswith("."):
            ext = "." + ext
        path = placed_path(root, classify_root, classify_share, row["relative_path"])
        name = row["relative_path"].rsplit("/", 1)[-1].lower()
        if ext in {".jpg", ".jpeg", ".png", ".webp"}:
            images.append((0 if name == "cover.jpg" else 1 if "cover" in name else 2, name, path))
        if ext in rank:
            # 主格式优先，同优先级按格式排序；同书多格式时依次尝试取封面
            primary_boost = 0 if row["is_primary"] else 10
            ebook_candidates.append((primary_boost + rank[ext], ext, path))
    images.sort()
    if images:
        return images[0][2], "image"
    ebook_candidates.sort()
    for _, ext, path in ebook_candidates:
        if ext == ".epub":
            return path, "epub"
        if ext == ".pdf":
            return path, "pdf"
        if ext in {".mobi", ".azw", ".azw3", ".azw4"}:
            return path, "mobi"
    return None


def _write_thumb(source: tuple[str, str], dest: Path) -> None:
    from PIL import Image

    path, kind = source
    dest.parent.mkdir(parents=True, exist_ok=True)
    if kind == "image":
        image = Image.open(path)
    elif kind == "epub":
        raw = _epub_cover_bytes(path)
        if not raw:
            raise FileNotFoundError("epub 没有封面")
        image = Image.open(io.BytesIO(raw))
    elif kind == "mobi":
        raw = _mobi_cover_bytes(path)
        if not raw:
            raise FileNotFoundError("mobi 没有封面")
        image = Image.open(io.BytesIO(raw))
    else:
        _write_pdf_thumb(path, dest)
        return
    image = image.convert("RGB")
    image.thumbnail((320, 480))
    image.save(dest, "JPEG", quality=80)


def _epub_cover_bytes(path: str) -> bytes | None:
    try:
        with zipfile.ZipFile(path) as zf:
            names = [
                name
                for name in zf.namelist()
                if name.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))
            ]
            names.sort(key=lambda name: (0 if "cover" in name.lower() else 1, name))
            if not names:
                return None
            return zf.read(names[0])
    except (OSError, zipfile.BadZipFile):
        return None


def _mobi_cover_bytes(path: str) -> bytes | None:
    """从 MOBI/AZW/AZW3 的 PalmDB 记录里取出封面图（EXTH 201/202）。"""
    try:
        with open(path, "rb") as fh:
            data = fh.read()
    except OSError:
        return None
    if len(data) < 86:
        return None
    nrec = int.from_bytes(data[76:78], "big")
    if nrec < 2 or 78 + nrec * 8 > len(data):
        return None
    offsets = [int.from_bytes(data[78 + i * 8 : 82 + i * 8], "big") for i in range(nrec)]
    r0_start = offsets[0]
    r0_end = offsets[1] if nrec > 1 else len(data)
    if not (0 <= r0_start < r0_end <= len(data)):
        return None
    record0 = data[r0_start:r0_end]
    at = record0.find(b"MOBI")
    if at < 0 or at + 0x70 > len(record0):
        return None
    header_len = int.from_bytes(record0[at + 4 : at + 8], "big")
    if header_len < 0x6C:
        return None
    first_image = int.from_bytes(record0[at + 0x6C : at + 0x70], "big")
    cover_off = None
    thumb_off = None
    exth_at = at + header_len
    has_exth = at + 0x84 <= len(record0) and (int.from_bytes(record0[at + 0x80 : at + 0x84], "big") & 0x40)
    if has_exth and exth_at + 12 <= len(record0) and record0[exth_at : exth_at + 4] == b"EXTH":
        count = int.from_bytes(record0[exth_at + 8 : exth_at + 12], "big")
        pos = exth_at + 12
        for _ in range(min(count, 200)):
            if pos + 8 > len(record0):
                break
            kind = int.from_bytes(record0[pos : pos + 4], "big")
            length = int.from_bytes(record0[pos + 4 : pos + 8], "big")
            if length < 8 or pos + length > len(record0):
                break
            payload = record0[pos + 8 : pos + length]
            if kind == 201 and len(payload) >= 4 and cover_off is None:
                cover_off = int.from_bytes(payload[:4], "big")
            elif kind == 202 and len(payload) >= 4 and thumb_off is None:
                thumb_off = int.from_bytes(payload[:4], "big")
            pos += length
    for offset in (cover_off, thumb_off):
        if offset is None:
            continue
        index = first_image + offset
        if index < 0 or index >= nrec:
            continue
        start = offsets[index]
        end = offsets[index + 1] if index + 1 < nrec else len(data)
        if not (0 <= start < end <= len(data)):
            continue
        blob = data[start:end]
        if _looks_like_image(blob):
            return blob
    return None


def _looks_like_image(blob: bytes) -> bool:
    if len(blob) < 8:
        return False
    if blob.startswith(b"\xff\xd8\xff"):
        return True
    if blob.startswith(b"\x89PNG\r\n\x1a\n"):
        return True
    if blob.startswith((b"GIF87a", b"GIF89a")):
        return True
    if blob.startswith(b"RIFF") and blob[8:12] == b"WEBP":
        return True
    return False


def _write_pdf_thumb(path: str, dest: Path) -> None:
    """PDF 封面放在子进程里生成。坏文件会让渲染库直接退出，不能带上网页进程。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    completed = subprocess.run(
        [sys.executable, "-m", "app.covers", path, str(dest)],
        cwd=str(Path(__file__).resolve().parent.parent),
        timeout=25,
        capture_output=True,
    )
    if completed.returncode != 0 or not dest.exists():
        dest.unlink(missing_ok=True)
        raise RuntimeError("pdf 封面生成失败")


def _render_pdf_file(path: str, dest: str) -> None:
    import fitz
    from PIL import Image

    doc = fitz.open(path)
    try:
        page = doc[0]
        pix = page.get_pixmap(matrix=fitz.Matrix(0.4, 0.4), alpha=False)
        image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    finally:
        doc.close()
    image.thumbnail((320, 480))
    Path(dest).parent.mkdir(parents=True, exist_ok=True)
    image.save(dest, "JPEG", quality=80)


if __name__ == "__main__":
    _render_pdf_file(sys.argv[1], sys.argv[2])

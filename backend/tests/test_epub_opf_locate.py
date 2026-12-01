import zipfile
from pathlib import Path

from app.metadata import _epub_opf_name, parse_epub, write_epub_fields


def _make_epub(path: Path, *, container_path: str | None, opf_name: str, opf_body: str | None = None):
    path.parent.mkdir(parents=True, exist_ok=True)
    opf = opf_body or """<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf" version="2.0">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>旧书名</dc:title>
    <dc:creator>作者</dc:creator>
  </metadata>
  <manifest><item id="c" href="c.xhtml" media-type="application/xhtml+xml"/></manifest>
  <spine><itemref idref="c"/></spine>
</package>
"""
    with zipfile.ZipFile(path, "w") as zf:
        info = zipfile.ZipInfo("mimetype")
        info.compress_type = zipfile.ZIP_STORED
        zf.writestr(info, "application/epub+zip")
        if container_path is not None:
            zf.writestr(
                "META-INF/container.xml",
                f"""<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles>
    <rootfile full-path="{container_path}" media-type="application/oebps-package+xml"/>
  </rootfiles>
</container>
""",
            )
        zf.writestr(opf_name, opf)
        zf.writestr("OEBPS/c.xhtml" if "OEBPS" in opf_name.replace("\\", "/") else "c.xhtml", "<html><body>x</body></html>")


def test_epub_opf_case_mismatch(tmp_path: Path):
    epub = tmp_path / "case.epub"
    # container 写大写路径，zip 成员实际是小写
    _make_epub(epub, container_path="OEBPS/content.opf", opf_name="oebps/content.opf")
    with zipfile.ZipFile(epub) as zf:
        assert _epub_opf_name(zf) == "oebps/content.opf"
    write_epub_fields(str(epub), {"title": "新书名"})
    assert parse_epub(str(epub))["title"] == "新书名"


def test_epub_opf_without_container(tmp_path: Path):
    epub = tmp_path / "bare.epub"
    _make_epub(epub, container_path=None, opf_name="OPS/package.opf")
    with zipfile.ZipFile(epub) as zf:
        assert _epub_opf_name(zf) == "OPS/package.opf"
    write_epub_fields(str(epub), {"title": "无容器书"})
    assert parse_epub(str(epub))["title"] == "无容器书"


def test_epub_opf_wrong_container_path_falls_back(tmp_path: Path):
    epub = tmp_path / "fallback.epub"
    _make_epub(epub, container_path="missing/content.opf", opf_name="EPUB/content.opf")
    with zipfile.ZipFile(epub) as zf:
        assert _epub_opf_name(zf) == "EPUB/content.opf"
    write_epub_fields(str(epub), {"title": "兜底定位"})
    assert parse_epub(str(epub))["title"] == "兜底定位"

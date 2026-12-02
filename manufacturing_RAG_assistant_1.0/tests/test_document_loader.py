"""PDF 解析与文本清洗测试。"""

from pathlib import Path

import pymupdf
import pytest

from app.services.document_cleaner import clean_pages, clean_text
from app.services.document_loader import DocumentLoadError, DocumentLoader, PageContent


def make_pdf(path: Path, page_texts: list[str]) -> Path:
    doc = pymupdf.open()
    for text in page_texts:
        page = doc.new_page()
        if text:
            page.insert_text((72, 72), text, fontsize=12)
    doc.save(path)
    doc.close()
    return path


def make_page(content: str, page: int = 1, document_id: str = "doc") -> PageContent:
    return PageContent(
        content=content,
        source=f"{document_id}.pdf",
        page=page,
        file_path=f"/tmp/{document_id}.pdf",
        document_id=document_id,
    )


def test_load_pdf_skips_empty_pages_and_keeps_page_number(tmp_path):
    pdf_path = make_pdf(tmp_path / "manual.pdf", ["First page content", "", "Third page content"])
    loader = DocumentLoader(tmp_path)

    pages = loader.load_pdf(pdf_path)

    assert len(pages) == 2
    assert [page.page for page in pages] == [1, 3]
    assert pages[0].source == "manual.pdf"
    assert pages[0].document_id == "manual"
    assert "First page content" in pages[0].content
    assert pages[0].to_metadata()["page"] == 1


def test_load_pdf_rejects_non_pdf_and_missing_file(tmp_path):
    txt = tmp_path / "note.txt"
    txt.write_text("hello", encoding="utf-8")
    loader = DocumentLoader(tmp_path)

    with pytest.raises(DocumentLoadError):
        loader.load_pdf(txt)
    with pytest.raises(DocumentLoadError):
        loader.load_pdf(tmp_path / "missing.pdf")


def test_list_documents_and_find(tmp_path):
    make_pdf(tmp_path / "a.pdf", ["A"])
    nested = tmp_path / "nested"
    nested.mkdir()
    make_pdf(nested / "b.pdf", ["B"])
    (tmp_path / "ignore.txt").write_text("x", encoding="utf-8")

    loader = DocumentLoader(tmp_path)

    assert [path.stem for path in loader.list_documents()] == ["a", "b"]
    assert loader.find_document("b").name == "b.pdf"
    with pytest.raises(DocumentLoadError):
        loader.find_document("nope")


def test_clean_text_normalizes_whitespace_and_control_chars():
    raw = "  设备\x00名称\t\tVMC-01  \r\n\r\n\r\n  检查\u00a0油位  "

    cleaned = clean_text(raw)

    assert cleaned == "设备名称 VMC-01\n\n检查 油位"


def test_clean_pages_removes_header_footer_and_page_numbers():
    pages = [
        make_page(f"设备维修手册 VMC-01\n第 {index} 页\n正文第 {index} 条：检查油位。\n- {index} -")
        for index in range(1, 6)
    ]

    cleaned = clean_pages(pages)

    assert len(cleaned) == 5
    assert all("设备维修手册 VMC-01" not in page.content for page in cleaned)
    assert all("第 1 页" not in page.content for page in cleaned)
    assert all("检查油位。" in page.content for page in cleaned)
    assert cleaned[0].page == 1


def test_clean_pages_drops_empty_pages():
    pages = [make_page("页眉\n正文内容。\n页眉"), make_page("- 2 -")]

    cleaned = clean_pages(pages, remove_repeated=False)

    assert len(cleaned) == 1
    assert "正文内容。" in cleaned[0].content

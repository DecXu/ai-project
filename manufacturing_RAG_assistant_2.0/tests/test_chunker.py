"""文本切块测试。"""

from app.services.chunker import TextChunker
from app.services.document_loader import PageContent


def make_page(content: str, page: int = 1, document_id: str = "manual") -> PageContent:
    return PageContent(
        content=content,
        source=f"{document_id}.pdf",
        page=page,
        file_path=f"/tmp/{document_id}.pdf",
        document_id=document_id,
    )


def build_long_text(rounds: int = 25) -> str:
    return "".join(
        f"第{index}条：检查设备油位、气压与急停开关，确认无异常后记录。"
        for index in range(1, rounds + 1)
    )


def test_split_pages_respects_chunk_size_and_ids():
    chunker = TextChunker(chunk_size=120, chunk_overlap=20)
    text = build_long_text()

    chunks = chunker.split_pages([make_page(text)])

    assert len(chunks) > 1
    assert all(len(chunk.content) <= 120 for chunk in chunks)
    assert len({chunk.chunk_id for chunk in chunks}) == len(chunks)
    assert [chunk.metadata["chunk_index"] for chunk in chunks] == list(range(len(chunks)))
    assert all(chunk.metadata["page"] == 1 for chunk in chunks)
    assert all(chunk.metadata["document_id"] == "manual" for chunk in chunks)


def test_split_pages_covers_all_sentences():
    chunker = TextChunker(chunk_size=120, chunk_overlap=20)
    text = build_long_text(rounds=10)

    chunks = chunker.split_pages([make_page(text)])
    merged = "".join(chunk.content for chunk in chunks)

    for index in range(1, 11):
        assert f"第{index}条" in merged


def test_split_pages_keeps_multiple_pages_separate():
    chunker = TextChunker(chunk_size=200, chunk_overlap=20)
    pages = [make_page("第一页内容。" * 20, page=1), make_page("第二页内容。" * 20, page=2)]

    chunks = chunker.split_pages(pages)

    page_numbers = {chunk.metadata["page"] for chunk in chunks}
    assert page_numbers == {1, 2}
    assert len({chunk.chunk_id for chunk in chunks}) == len(chunks)


def test_empty_text_produces_no_chunks():
    chunker = TextChunker(chunk_size=100, chunk_overlap=10)

    assert chunker.split_text("   ") == []
    assert chunker.split_pages([make_page("   ")]) == []


def test_invalid_overlap_rejected():
    try:
        TextChunker(chunk_size=100, chunk_overlap=100)
    except ValueError as exc:
        assert "chunk_overlap" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("应当拒绝非法重叠参数")

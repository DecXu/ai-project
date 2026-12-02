"""文本切块：按中英文标点递归切分，保留页码与顺序信息。"""

from __future__ import annotations

from dataclasses import dataclass

from langchain_text_splitters import RecursiveCharacterTextSplitter

from .document_loader import PageContent

DEFAULT_SEPARATORS = [
    "\n\n",
    "\n",
    "。",
    "！",
    "？",
    "；",
    "，",
    "、",
    " ",
    "",
]


@dataclass(slots=True)
class Chunk:
    chunk_id: str
    content: str
    metadata: dict

    def to_metadata(self) -> dict:
        return dict(self.metadata)


class TextChunker:
    def __init__(
        self,
        chunk_size: int = 600,
        chunk_overlap: int = 100,
        separators: list[str] | None = None,
    ):
        if chunk_overlap >= chunk_size:
            raise ValueError("chunk_overlap 必须小于 chunk_size")
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self._splitter = RecursiveCharacterTextSplitter(
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            add_start_index=True,
            separators=separators or DEFAULT_SEPARATORS,
        )

    def split_text(self, text: str) -> list[str]:
        if not text or not text.strip():
            return []
        return [piece for piece in self._splitter.split_text(text) if piece.strip()]

    def split_pages(self, pages: list[PageContent]) -> list[Chunk]:
        chunks: list[Chunk] = []
        for page in pages:
            for index, text in enumerate(self.split_text(page.content)):
                chunk_id = f"{page.document_id}_p{page.page}_c{index}"
                chunks.append(
                    Chunk(
                        chunk_id=chunk_id,
                        content=text,
                        metadata={
                            **page.to_metadata(),
                            "chunk_id": chunk_id,
                            "chunk_index": index,
                        },
                    )
                )
        return chunks

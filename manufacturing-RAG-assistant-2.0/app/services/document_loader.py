"""PDF 解析：逐页抽取文本，保留来源、页码等元数据。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pymupdf


class DocumentLoadError(RuntimeError):
    """PDF 无法读取时抛出，消息可直接返回给接口调用方。"""


# 文档 ID (doc_id 前缀) 到设备编号的映射，用于在检索结果里带回 equipment_id。
_DOCUMENT_EQUIPMENT_MAP: dict[str, str] = {
    "FC-001": "VMC-01",
    "OP-001": "VMC-01",
    "MT-001": "VMC-01",
    "SOP-M01": "VMC-01",
    "SOP-M04": "VMC-01",
    "FC-003": "AC-01",
    "OP-003": "AC-01",
    "MT-003": "AC-01",
}


def _equipment_id_of(document_id: str) -> str | None:
    doc_id = document_id.split("_")[0] if document_id else ""
    return _DOCUMENT_EQUIPMENT_MAP.get(doc_id)


@dataclass(slots=True)
class PageContent:
    content: str
    source: str
    page: int
    file_path: str
    document_id: str
    equipment_id: str | None = None

    def to_metadata(self) -> dict:
        metadata: dict = {
            "document_id": self.document_id,
            "source": self.source,
            "page": self.page,
            "file_path": self.file_path,
        }
        if self.equipment_id:
            metadata["equipment_id"] = self.equipment_id
        return metadata


class DocumentLoader:
    """从目录或单个文件加载 PDF 文本。"""

    def __init__(self, raw_dir: str | Path):
        self.raw_dir = Path(raw_dir)

    def list_documents(self) -> list[Path]:
        if not self.raw_dir.exists():
            return []
        return sorted(path for path in self.raw_dir.rglob("*.pdf") if path.is_file())

    def find_document(self, document_id: str) -> Path:
        for path in self.list_documents():
            if path.stem == document_id:
                return path
        raise DocumentLoadError(f"未找到文档「{document_id}」")

    def load_pdf(self, file_path: str | Path) -> list[PageContent]:
        path = Path(file_path)
        if not path.exists():
            raise DocumentLoadError(f"文件不存在：{path.name}")
        if path.suffix.lower() != ".pdf":
            raise DocumentLoadError(f"仅支持 PDF 文件：{path.name}")

        pages: list[PageContent] = []
        try:
            with pymupdf.open(path) as pdf:
                if pdf.needs_pass:
                    raise DocumentLoadError(f"PDF 已加密，无法解析：{path.name}")
                document_id = path.stem
                equipment_id = _equipment_id_of(document_id)
                for page_index, page in enumerate(pdf):
                    text = page.get_text("text", sort=True)
                    if not text or not text.strip():
                        continue
                    pages.append(
                        PageContent(
                            content=text,
                            source=path.name,
                            page=page_index + 1,
                            file_path=str(path),
                            document_id=document_id,
                            equipment_id=equipment_id,
                        )
                    )
        except DocumentLoadError:
            raise
        except Exception as exc:  # pymupdf 的异常类型较多，统一收敛
            raise DocumentLoadError(f"解析失败 {path.name}：{exc}") from exc

        if not pages:
            raise DocumentLoadError(f"PDF 中没有可提取的文本：{path.name}")
        return pages

    def load_directory(self) -> tuple[list[PageContent], list[str]]:
        """加载目录下全部 PDF，返回 (页面列表, 失败文件名列表)。"""
        all_pages: list[PageContent] = []
        failed: list[str] = []
        for path in self.list_documents():
            try:
                all_pages.extend(self.load_pdf(path))
            except DocumentLoadError:
                failed.append(path.name)
        return all_pages, failed

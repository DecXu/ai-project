"""离线入库脚本：不启动 API 也能把 data/raw 下的 PDF 写入 Chroma。

用法示例：
    python scripts/ingest.py --reset
    python scripts/ingest.py --path data/raw/manuals --force
    python scripts/ingest.py --dry-run
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.config import get_settings  # noqa: E402
from app.services import (  # noqa: E402
    TextChunker,
    build_embedding_client,
    build_indexing_service,
    build_vector_store,
)
from app.services.document_cleaner import clean_pages  # noqa: E402
from app.services.document_loader import DocumentLoader  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="PDF 知识库离线入库")
    parser.add_argument("--path", help="PDF 文件或目录，默认 data/raw")
    parser.add_argument(
        "--document-ids",
        nargs="*",
        default=None,
        help="只处理指定文档 ID（文件名去扩展名）",
    )
    parser.add_argument("--force", action="store_true", help="已入库文档重新解析并覆盖")
    parser.add_argument("--reset", action="store_true", help="入库前清空向量库")
    parser.add_argument("--dry-run", action="store_true", help="只解析和切块，不调用向量模型")
    return parser.parse_args()


def dry_run(raw_path: Path, document_ids: list[str] | None) -> dict:
    settings = get_settings()
    loader = DocumentLoader(raw_path)
    chunker = TextChunker(settings.chunk_size, settings.chunk_overlap)

    documents = []
    for path in loader.list_documents():
        if document_ids and path.stem not in document_ids:
            continue
        paths = [path]
        pages = []
        failed = []
        for item in paths:
            try:
                pages.extend(loader.load_pdf(item))
            except Exception as exc:
                failed.append(str(exc))
        cleaned = clean_pages(pages)
        chunks = chunker.split_pages(cleaned)
        documents.append(
            {
                "document_id": path.stem,
                "pages": len(cleaned),
                "chunks": len(chunks),
                "avg_chunk_chars": round(
                    sum(len(chunk.content) for chunk in chunks) / len(chunks), 1
                )
                if chunks
                else 0,
            }
        )
        if failed:
            documents[-1]["errors"] = failed

    return {
        "dry_run": True,
        "documents": documents,
        "document_count": len(documents),
        "page_count": sum(item["pages"] for item in documents),
        "chunk_count": sum(item["chunks"] for item in documents),
    }


def main() -> int:
    args = parse_args()
    logging.basicConfig(
        level=getattr(logging, get_settings().log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    settings = get_settings()
    settings.ensure_dirs()

    if args.path:
        target = Path(args.path).expanduser().resolve()
        if not target.exists():
            print(f"路径不存在：{target}", file=sys.stderr)
            return 1
        loader = DocumentLoader(target if target.is_dir() else target.parent)
        document_ids = args.document_ids
        if target.is_file():
            document_ids = [target.stem]
    else:
        loader = DocumentLoader(settings.raw_path)
        document_ids = args.document_ids

    if args.dry_run:
        result = dry_run(loader.raw_dir, document_ids)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    sample = loader.list_documents()
    if not sample:
        print(f"目录中没有 PDF：{loader.raw_dir}", file=sys.stderr)
        return 1

    vector_store = build_vector_store(settings)
    service = build_indexing_service(
        settings,
        embedding_client=build_embedding_client(settings),
        vector_store=vector_store,
    )
    # 用自定义目录时替换 loader，保持与 --path 一致
    service.loader = loader

    summary = service.index_all(
        document_ids=document_ids,
        force=args.force,
        reset=args.reset,
    )
    print(json.dumps(summary.to_dict(), ensure_ascii=False, indent=2))
    return 0 if not summary.errors else 2


if __name__ == "__main__":
    raise SystemExit(main())

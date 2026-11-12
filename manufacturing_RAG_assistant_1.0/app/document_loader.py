from pathlib import Path

import pymupdf
import re


def clean_text(text: str) -> str:
    text = text.replace("\x00", "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)

    return text.strip()

def load_pdf(file_path: str) -> list[dict]:
    documents = []

    path = Path(file_path)

    with pymupdf.open(path) as pdf:

        for page_index, page in enumerate(pdf):

            text = page.get_text("text", sort=True)

            if not text.strip():
                continue

            documents.append({
                "content": text,
                "metadata": {
                    "source": path.name,
                    "page": page_index + 1,
                    "file_path": str(path),
                }
            })

    return documents

def load_directory(directory: str):
    results = []

    for file_path in Path(directory).rglob("*.pdf"):
        try:
            pages = load_pdf(str(file_path))

            for page in pages:
                page["content"] = clean_text(
                    page["content"]
                )

            results.extend(
                page for page in pages
                if page["content"]
            )

        except Exception as exc:
            print(f"解析失败：{file_path.name}: {exc}")

    return results

print(load_directory("/Users/decxu/ai-learning/manufacturing_RAG_assistant_1.0/manufacturing-rag/data/raw"))
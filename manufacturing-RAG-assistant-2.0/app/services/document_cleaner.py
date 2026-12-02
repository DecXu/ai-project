"""文本清洗：去除控制字符、页眉页脚、页码并规整空白。"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import replace

from .document_loader import PageContent

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_PAGE_NUMBER_LINE = re.compile(
    r"^(?:[-—–~·\s]*\d{1,4}[-—–~·\s]*|第\s*\d+\s*页(?:\s*[/，,]?\s*共\s*\d+\s*页)?|page\s*\d+(?:\s*(?:/|of)\s*\d+)?)$",
    re.IGNORECASE,
)


def _is_page_number(line: str) -> bool:
    return bool(_PAGE_NUMBER_LINE.match(line.strip()))


def clean_text(text: str) -> str:
    """单段文本清洗：保留中文标点与段落结构。"""
    if not text:
        return ""
    text = text.replace("\ufeff", "").replace("\x00", "").replace("\u00a0", " ")
    text = _CONTROL_CHARS.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t\u3000]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _candidate_header_footer_lines(text: str) -> list[str]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return []
    head = lines[:2]
    tail = lines[-2:] if len(lines) > 2 else []
    return head + tail


def _repeated_lines(pages: list[PageContent]) -> set[str]:
    """找出在多数页面首尾重复出现的行，视为页眉 / 页脚。"""
    if len(pages) < 3:
        return set()
    counter: Counter[str] = Counter()
    for page in pages:
        for line in set(_candidate_header_footer_lines(page.content)):
            counter[line] += 1
    threshold = max(3, math.ceil(len(pages) * 0.6))
    repeated: set[str] = set()
    for line, count in counter.items():
        if count < threshold:
            continue
        # 过长的行可能是正文，不按页眉处理
        if len(line) > 100:
            continue
        # 以句末标点结尾的多为正文句子
        if line.endswith(("。", "！", "？", "；", "：", ".", "!", "?", ";", ":")):
            continue
        repeated.add(line)
    return repeated


def clean_pages(pages: list[PageContent], remove_repeated: bool = True) -> list[PageContent]:
    repeated = _repeated_lines(pages) if remove_repeated else set()
    cleaned: list[PageContent] = []
    for page in pages:
        kept_lines: list[str] = []
        for line in page.content.splitlines():
            stripped = line.strip()
            if not stripped or _is_page_number(stripped):
                continue
            if stripped in repeated:
                continue
            kept_lines.append(stripped)
        content = clean_text("\n".join(kept_lines))
        if content:
            cleaned.append(replace(page, content=content))
    return cleaned

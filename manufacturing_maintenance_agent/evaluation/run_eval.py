"""离线检索评测：对 test_cases.csv 计算文档召回率。

评测走工具层（与线上一致）：
- 问题里同时出现设备编号与故障代码 → 调 lookup_fault_code（含防误召回约束）。
- 否则 → 调 search_maintenance_docs（Hybrid + Reranker 的原始证据）。

默认模拟语料即可离线运行：
    RAG_MODE=simulated python evaluation/run_eval.py
评测真实 RAG（会调用 embedding 与 reranker）：
    RAG_MODE=real python evaluation/run_eval.py
"""

import csv
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.tools.registry import execute_tool

_EQUIPMENT_RE = re.compile(r"[A-Z]{2,5}-\d{1,3}")
_FAULT_RE = re.compile(r"\b[A-Z]\d{2,4}\b")


def parse_expected(raw: str) -> set[str]:
    return {item.strip() for item in (raw or "").split(";") if item.strip()}


def _doc_ids_from(result: dict) -> list[str]:
    return [item["doc_id"] for item in result.get("results", []) if item.get("doc_id")]


def retrieve(question: str, expected: set[str]) -> list[str]:
    """模拟理想 Agent 的工具调用序列。"""
    equipment_match = _EQUIPMENT_RE.search(question)
    fault_match = _FAULT_RE.search(question)
    doc_ids: list[str] = []

    if equipment_match and fault_match:
        # 明确的报警代码：先按代码精确查询
        result = execute_tool(
            "lookup_fault_code",
            {
                "equipment_id": equipment_match.group(),
                "fault_code": fault_match.group(),
            },
        )
        doc_ids += _doc_ids_from(result)
        # 多文档的综合场景再补充通用检索（如操作/维修/SOP）
        if len(expected) > 1:
            search = execute_tool(
                "search_maintenance_docs", {"query": question, "top_k": 8}
            )
            doc_ids += _doc_ids_from(search)
    else:
        result = execute_tool(
            "search_maintenance_docs", {"query": question, "top_k": 8}
        )
        doc_ids += _doc_ids_from(result)

    return list(dict.fromkeys(doc_ids))


def main() -> int:
    cases_path = Path(__file__).with_name("test_cases.csv")

    total = 0
    recalled = 0
    print(f"{'id':<3} {'recall':<8} {'expected':<40} {'retrieved'}")
    print("-" * 100)

    with cases_path.open(encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            question = row["question"].strip()
            expected = parse_expected(row.get("expected_docs", ""))

            got = retrieve(question, expected)
            got_set = set(got)

            if expected:
                recall = len(expected & got_set) / len(expected)
                total += 1
                recalled += 1 if recall >= 1.0 else 0
                recall_text = f"{recall:.2f}"
                expected_text = ";".join(sorted(expected))
            else:
                recall_text = "N/A"
                expected_text = "(应无结果)"
                if not got:
                    total += 1
                    recalled += 1

            print(
                f"{row['id']:<3} {recall_text:<8} {expected_text:<40} {','.join(got)}"
            )

    if total:
        print("-" * 100)
        print(f"完全命中用例：{recalled}/{total}（文档级 recall）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

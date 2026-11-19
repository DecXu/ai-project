"""Agent 运行时状态与结果容器。"""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class AgentState:
    question: str
    messages: list[dict[str, Any]] = field(default_factory=list)
    trace: list[dict[str, Any]] = field(default_factory=list)
    citations: list[dict[str, Any]] = field(default_factory=list)
    safety_notes: list[str] = field(default_factory=list)
    steps_used: int = 0

    def add_citation(self, item: dict[str, Any]) -> None:
        key = (item.get("doc_id"), item.get("page"), item.get("content"))
        existing = {
            (c.get("doc_id"), c.get("page"), c.get("content")) for c in self.citations
        }
        if key not in existing:
            self.citations.append(item)


@dataclass
class AgentResult:
    answer: str
    state: AgentState
    model_alias: str
    model: str
    usage: dict[str, int]
    latency_ms: int

    def to_response_dict(self) -> dict[str, Any]:
        return {
            "answer": self.answer,
            "citations": self.state.citations,
            "trace": self.state.trace,
            "steps_used": self.state.steps_used,
            "model_alias": self.model_alias,
            "model": self.model,
            "safety_notes": self.state.safety_notes,
            "latency_ms": self.latency_ms,
            "usage": self.usage,
        }

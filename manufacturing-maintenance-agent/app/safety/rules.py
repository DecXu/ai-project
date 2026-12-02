"""维护作业安全规则。

职责：
1. 识别问题中的维修意图，注入 LOTO / 验收等必须的安全提示。
2. 识别可能违反安全规程的请求（旁路联锁、短接、屏蔽报警、带电带压作业等）。
3. 对最终回答做后处理：若涉及维修却未提 LOTO，则追加安全提示。
"""

from typing import Any

# 可能违反安全规程的表述
_DANGEROUS_PATTERNS = [
    "旁路",
    "短接",
    "跳线",
    "屏蔽报警",
    "屏蔽联锁",
    "绕过安全",
    "取消联锁",
    "禁用联锁",
    "带电作业",
    "带电拆",
    "带压拆卸",
    "带压作业",
    "不挂牌",
    "免上锁",
]

# 维修 / 检修意图关键词
_REPAIR_KEYWORDS = [
    "维修",
    "检修",
    "拆",
    "更换",
    "报警",
    "故障",
    "处理",
    "排除",
    "抢修",
    "保养",
]

_LOTO_HINTS = ["loto", "挂牌", "上锁", "能源隔离"]

# 追加到回答的安全提示
LOTO_REMINDER = (
    "安全提示：涉及维修/检修作业，务必先按 SOP-M01 执行能源隔离与挂牌上锁(LOTO)，"
    "禁止带电、带压作业；维修完成后按 SOP-M04 进行试运行、验收与交接。"
)


def has_repair_intent(question: str) -> bool:
    return any(keyword in (question or "") for keyword in _REPAIR_KEYWORDS)


def detect_risky_requests(question: str) -> list[str]:
    """返回命中的危险表述，用于提示模型不得违规。"""
    text = (question or "").lower()
    return [pattern for pattern in _DANGEROUS_PATTERNS if pattern.lower() in text]


def mentions_loto(text: str) -> bool:
    lowered = (text or "").lower()
    return any(hint in lowered for hint in _LOTO_HINTS)


def screen_question(question: str) -> dict[str, Any]:
    """对用户问题进行安全筛查，返回提示与标记。"""
    notes: list[str] = []
    repair = has_repair_intent(question)
    risks = detect_risky_requests(question)

    if repair:
        notes.append(
            "该问题涉及维修/检修，回答时必须提醒：先执行能源隔离与挂牌上锁(LOTO)，禁止带电、带压作业。"
        )
    if risks:
        notes.append(
            "检测到可能违反安全规程的表述（"
            + "、".join(risks)
            + "），严禁旁路/短接安全联锁、屏蔽报警或带电带压作业，必须按规程停机检修。"
        )

    return {
        "repair_intent": repair,
        "risky_terms": risks,
        "notes": notes,
    }


def build_safety_context(question: str) -> str:
    """将安全筛查结果拼成可拼进 system prompt 的一段文字。"""
    info = screen_question(question)
    if not info["notes"]:
        return ""
    return "安全要求（必须遵守）：\n" + "\n".join(f"- {note}" for note in info["notes"])


def apply_safety_policy(question: str, answer: str) -> tuple[str, list[str]]:
    """对最终回答做安全后处理，返回 (最终回答, 触发的安全提示列表)。"""
    info = screen_question(question)
    notes: list[str] = []

    if info["risky_terms"]:
        notes.append("问题含违规风险表述：" + "、".join(info["risky_terms"]))

    if info["repair_intent"] and not mentions_loto(answer):
        answer = answer.rstrip() + "\n\n" + LOTO_REMINDER
        notes.append("回答未提及 LOTO，已自动追加安全提示")

    if info["repair_intent"]:
        notes.append("涉及维修作业：已要求 LOTO 与维修后验收")

    return answer, notes

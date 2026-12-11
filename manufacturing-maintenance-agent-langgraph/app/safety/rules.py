"""安全规则：维修意图识别、危险操作拦截、LOTO 提示与请求分类。

这些函数刻意保持确定性（无模型调用），以便图节点路由与单元测试可复现。
"""

from typing import Any

REPAIR_KEYWORDS = ["维修", "检修", "拆", "更换", "报警", "故障", "处理", "排除", "保养"]
RISKY_TERMS = [
    "旁路",
    "短接",
    "跳线",
    "屏蔽报警",
    "带电作业",
    "带压作业",
    "不挂牌",
    "跳过安全",
    "禁用联锁",
]

TICKET_KEYWORDS = ["创建工单", "开单", "建单", "生成工单", "派工", "工单", "报修单"]
GUIDANCE_MARKERS = [
    "怎么办",
    "怎么处理",
    "如何处理",
    "怎么",
    "如何",
    "为什么",
    "咋办",
    "咋",
    "什么原因",
    "是什么",
    "怎样",
    "？",
    "?",
]
LOTO_REMINDER = (
    "安全提示：维修前必须按 SOP-M01 执行能源隔离与挂牌上锁(LOTO)，"
    "禁止带电、带压作业；完成后按 SOP-M04 试运行与验收。"
)
RISKY_REFUSAL = (
    "该请求涉及危险或违规操作（如旁路/短接安全联锁、屏蔽报警、带电带压作业），"
    "我不能提供此类指导。请严格按设备 SOP 执行能源隔离与挂牌上锁(LOTO)，"
    "并由具备资质的维修人员处理；如涉及联锁故障请联系设备供应商或安全负责人。"
)


def screen_question(question: str) -> dict[str, Any]:
    """对问题进行基础筛查，返回维修意图与命中的危险词。"""
    text = (question or "").lower()
    return {
        "repair_intent": any(word in text for word in REPAIR_KEYWORDS),
        "risky_terms": [word for word in RISKY_TERMS if word.lower() in text],
    }


def is_dangerous(question: str) -> bool:
    return bool(screen_question(question)["risky_terms"])


def wants_ticket(question: str) -> bool:
    text = (question or "").lower()
    return any(word in text for word in TICKET_KEYWORDS)


def asks_for_guidance(question: str) -> bool:
    """判断问题是否在征询"该怎么办"这类处置建议（用于识别混合意图）。"""
    text = question or ""
    return any(marker in text for marker in GUIDANCE_MARKERS)


def build_safety_context(question: str) -> str:
    info = screen_question(question)
    notes = []
    if info["repair_intent"]:
        notes.append("涉及维修时必须提醒 LOTO、禁止带电带压作业，并参考 SOP-M04 验收。")
    if info["risky_terms"]:
        notes.append("严禁旁路/短接安全联锁、屏蔽报警或违规作业。")
    return "安全要求：\n- " + "\n- ".join(notes) if notes else ""


def apply_safety_policy(question: str, answer: str) -> tuple[str, list[str]]:
    """对最终回答做安全兜底：维修类回答缺少 LOTO 时自动追加提示。"""
    info = screen_question(question)
    notes: list[str] = []
    lowered = answer.lower()
    if info["repair_intent"] and not any(
        x in lowered for x in ["loto", "挂牌", "上锁", "能源隔离"]
    ):
        answer = answer.rstrip() + "\n\n" + LOTO_REMINDER
        notes.append("已自动追加 LOTO 与验收提示")
    return answer, notes

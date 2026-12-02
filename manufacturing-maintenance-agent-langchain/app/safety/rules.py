from typing import Any

REPAIR_KEYWORDS = ["维修", "检修", "拆", "更换", "报警", "故障", "处理", "排除"]
RISKY_TERMS = ["旁路", "短接", "跳线", "屏蔽报警", "带电作业", "带压作业", "不挂牌"]
LOTO_REMINDER = "安全提示：维修前必须按 SOP-M01 执行能源隔离与挂牌上锁(LOTO)，禁止带电、带压作业；完成后按 SOP-M04 试运行与验收。"


def screen_question(question: str) -> dict[str, Any]:
    text = (question or "").lower()
    return {
        "repair_intent": any(word in text for word in REPAIR_KEYWORDS),
        "risky_terms": [word for word in RISKY_TERMS if word.lower() in text],
    }


def build_safety_context(question: str) -> str:
    info = screen_question(question)
    notes = []
    if info["repair_intent"]:
        notes.append("涉及维修时必须提醒 LOTO、禁止带电带压作业，并参考 SOP-M04 验收。")
    if info["risky_terms"]:
        notes.append("严禁旁路/短接安全联锁、屏蔽报警或违规作业。")
    return "安全要求：\n- " + "\n- ".join(notes) if notes else ""


def apply_safety_policy(question: str, answer: str) -> tuple[str, list[str]]:
    info = screen_question(question)
    notes = []
    if info["repair_intent"] and not any(
        x in answer.lower() for x in ["loto", "挂牌", "上锁", "能源隔离"]
    ):
        answer = answer.rstrip() + "\n\n" + LOTO_REMINDER
        notes.append("已自动追加 LOTO 与验收提示")
    return answer, notes

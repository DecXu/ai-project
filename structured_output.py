"""结构化输出实验：让模型返回的内容直接变成可编程的 Python 对象。

四个步骤对应文件里的四块代码：
1. 用 Pydantic 定义数据契约（Schema 的唯一事实来源）
2. 把 model_json_schema() 拼进提示词，让模型知道有哪些字段
3. response_format={"type": "json_object"} 强制模型输出 JSON
4. json.loads + model_validate 做校验，不合格就报错，绝不带着脏数据往下跑

运行：python structured_output.py
"""

import json
import os

from dotenv import load_dotenv
from openai import OpenAI
from pydantic import BaseModel, ConfigDict, Field, ValidationError

load_dotenv()

MODEL_NAME = os.getenv("LLM_MODEL")
TEMPERATURE = 0  # 结构化抽取不需要创造性，0 能让字段取值更稳定
MAX_TOKENS = 2000  # 一旦输出被截断，JSON 必然残缺，报错时先看 finish_reason


class EvidenceItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str = Field(
        description="提取出来的业务信息"
    )

    evidence: str | None = Field(
        description="客户原文中的依据，没有则为 null"
    )


class SalesLeadAnalysis(BaseModel):
    model_config = ConfigDict(extra="forbid")

    company_industry: str | None

    company_background: str | None

    business_pains: list[EvidenceItem]

    potential_ai_scenarios: list[EvidenceItem]

    deployment_requirements: list[str]

    missing_information: list[str]

    recommended_next_steps: list[str]

    risk_flags: list[str]


# 注意：response_format 只保证「是合法 JSON」，不保证「符合你的 Schema」，
# 所以下面把 model_json_schema() 直接拼进提示词，让模型知道字段和类型。
SYSTEM_PROMPT = f"""你是一名企业 AI 解决方案售前顾问。

你的任务是分析客户提供的沟通记录，提取业务背景、业务痛点、潜在 AI 应用场景等信息。

请遵守以下约束：
1. 只能根据客户提供的信息提取事实，不允许编造预算、企业规模和技术环境。
2. 无法确定的信息填写 null，不要猜测。
3. business_pains 和 potential_ai_scenarios 中的每一项，evidence 字段必须摘自客户原文，
   找不到原文依据时填 null。
4. 不要直接认定客户一定需要 RAG 或 Agent。
5. 只输出 JSON 对象，不要输出解释文字。

必须严格符合以下 JSON Schema，字段名和类型不能改动，不能增加额外字段：
{json.dumps(SalesLeadAnalysis.model_json_schema(), ensure_ascii=False, indent=2)}
"""

CUSTOMER_RECORD = """我们是本地一家城市商业银行，做零售信贷，客户经理大概有两百多人。
现在最头疼的是写尽职调查报告，一份报告要翻企业征信、流水、工商信息，
还有行内的风控政策，一个客户经理写一份要两三个小时，质量还参差不齐，
风控那边经常打回来重写。
我们行里对数据管得很严，所有系统都在内网，外部 API 调用都要走安全评估。
想问问能不能用大模型帮客户经理把报告初稿写出来。
我们科技部有十几个人，今年预算还没批下来。"""


def parse_model_output(raw_text: str) -> SalesLeadAnalysis:
    """把模型返回的文本变成 SalesLeadAnalysis 对象，不合格直接抛错。"""
    if not raw_text or not raw_text.strip():
        raise ValueError("模型返回内容为空")

    text = raw_text.strip()
    # 兜底：有些模型即使开了 json_object，也会套一层 Markdown 代码块
    if text.startswith("```"):
        text = text.removeprefix("```json").removeprefix("```").strip()
        if text.endswith("```"):
            text = text[:-3].strip()

    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"模型返回的不是合法 JSON：{exc}") from exc

    try:
        return SalesLeadAnalysis.model_validate(data)
    except ValidationError as exc:
        # 带上字段级错误信息，方便判断该改提示词还是该重试
        raise ValueError(f"模型返回的 JSON 不符合 Schema：{exc}") from exc


def call_model(client: OpenAI, messages: list[dict]) -> str:
    response = client.chat.completions.create(
        model=MODEL_NAME,
        messages=messages,
        response_format={"type": "json_object"},
        temperature=TEMPERATURE,
        max_tokens=MAX_TOKENS,
    )
    choice = response.choices[0]
    if choice.finish_reason == "length":
        # 截断的 JSON 一定解析失败，提前给出可读的原因
        raise ValueError(f"输出被 max_tokens={MAX_TOKENS} 截断，JSON 不完整，请调大该值")
    return choice.message.content or ""


def demo_validation() -> None:
    """不调用模型，演示校验环节到底拦住了什么。"""
    print("\n--- 校验行为演示（本地，不调用模型）---")
    valid = {
        "company_industry": "物流",
        "company_background": None,
        "business_pains": [{"content": "手动查多个系统", "evidence": "需要手动查询多个系统"}],
        "potential_ai_scenarios": [],
        "deployment_requirements": [],
        "missing_information": [],
        "recommended_next_steps": [],
        "risk_flags": [],
    }

    # 这五种是模型最常见的坏输出：多字段、缺字段、套代码块、根本不是 JSON
    cases = {
        "合法数据": json.dumps(valid, ensure_ascii=False),
        "多了未知字段": json.dumps({**valid, "budget": 100}, ensure_ascii=False),
        "少了必填字段": json.dumps(
            {k: v for k, v in valid.items() if k != "risk_flags"}, ensure_ascii=False
        ),
        "被 Markdown 包裹": "```json\n" + json.dumps(valid, ensure_ascii=False) + "\n```",
        "不是 JSON": "客户是一家物流企业，建议做智能客服。",
    }

    for name, raw in cases.items():
        try:
            parse_model_output(raw)
        except ValueError as exc:
            print(f"  [拦截] {name}：{str(exc).splitlines()[0]}")
        else:
            print(f"  [通过] {name}")


def main() -> None:
    client = OpenAI(
        api_key=os.getenv("LLM_API_KEY"),
        base_url=os.getenv("LLM_BASE_URL"),
    )
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": CUSTOMER_RECORD},
    ]

    raw_text = call_model(client, messages)
    result = parse_model_output(raw_text)

    print("=== 解析后的对象（model_dump_json）===")
    print(result.model_dump_json(indent=2))

    print("\n=== 当作普通 Python 对象使用 ===")
    print(f"行业：{result.company_industry}")
    print(f"业务痛点 {len(result.business_pains)} 条：")
    for item in result.business_pains:
        has_evidence = "有原文依据" if item.evidence else "无原文依据"
        print(f"  - {item.content}（{has_evidence}）")
    print(f"待确认信息 {len(result.missing_information)} 条")
    print(f"风险标记：{result.risk_flags or '无'}")

    demo_validation()


if __name__ == "__main__":
    main()

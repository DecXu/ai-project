"""项目收益计算器：用 Pydantic 定义工具参数，让模型自动选函数并填参数。

流程：
    用户提问 → 模型从 TOOL_REGISTRY 里选工具 → 参数用 Pydantic 校验
    → 校验通过才执行 → 结果回传 → 模型组织成回答

Pydantic 在这里做三件事：
1. 生成 JSON Schema 给模型看（不用手写 parameters）
2. 校验模型返回的参数（类型、范围、必填）
3. 校验失败时把具体原因回传给模型，让它自己重试
"""

import json
import os
import sys

from dotenv import load_dotenv
from openai import OpenAI
from pydantic import BaseModel, Field, ValidationError

from tool_registry import TOOL_REGISTRY

load_dotenv()

MODEL_NAME = os.getenv("LLM_MODEL")
MAX_ROUNDS = 5

client = OpenAI(
    api_key=os.getenv("LLM_API_KEY"),
    base_url=os.getenv("LLM_BASE_URL"),
)


# ---------------------------------------------------------------- 参数模型


class SearchCatalogArgs(BaseModel):
    """查询解决方案目录的参数。"""

    industry: str = Field(min_length=1, description="客户所属行业，例如：物流、制造业")
    scenario: str = Field(min_length=1, description="希望改善的业务场景，例如：客户咨询自动化")


class SavingsArgs(BaseModel):
    """收益测算的参数。所有数值都按"单人单周"口径填写。"""

    employees: int = Field(gt=0, le=100000, description="参与这项工作的员工人数")
    hours_per_week: float = Field(
        gt=0, le=168, description="每人每周花在这项工作上的小时数"
    )
    hourly_cost: float = Field(
        gt=0, le=10000, description="每人每小时的综合人力成本，单位：元"
    )
    reduction_rate: float = Field(
        gt=0, le=1, description="AI 能替代的工作量比例，用 0~1 的小数表示，例如 60% 写成 0.6"
    )


# 函数名 → 参数模型
ARG_MODELS: dict[str, type[BaseModel]] = {
    "search_solution_catalog": SearchCatalogArgs,
    "calculate_savings": SavingsArgs,
}

# 函数名 → 给模型看的用途说明
TOOL_DESCRIPTIONS = {
    "search_solution_catalog": "根据行业和业务场景，查询本地企业 AI 解决方案目录。当客户想了解有哪些方案时使用",
    "calculate_savings": (
        "根据人数、工时、人力成本和替代比例，测算 AI 项目每年能节省多少钱。"
        "当客户问「能省多少」「多久回本」「收益测算」时使用"
    ),
}


def build_tools() -> list[dict]:
    """把 Pydantic 模型转成 OpenAI 的 tools 声明。"""
    return [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": TOOL_DESCRIPTIONS.get(name, ""),
                "parameters": model.model_json_schema(),
            },
        }
        for name, model in ARG_MODELS.items()
    ]


TOOLS = build_tools()


# ---------------------------------------------------------------- 执行工具


def _format_validation_error(exc: ValidationError) -> list[dict]:
    """把 Pydantic 的报错整理成模型能看懂的样子。"""
    return [
        {
            "field": ".".join(str(part) for part in error["loc"]) or "(整体)",
            "message": error["msg"],
        }
        for error in exc.errors()
    ]


def call_tool(function_name: str, raw_arguments: str) -> object:
    """校验参数并执行工具。任何失败都转成 dict 返回，不抛给调用方。"""

    arg_model = ARG_MODELS.get(function_name)
    if arg_model is None:
        return {"error": f"没有为函数 {function_name} 定义参数模型"}

    # 1. 先校验：类型不对、超出范围、缺字段都会在这里被拦住
    try:
        args = arg_model.model_validate_json(raw_arguments or "{}")
    except ValidationError as exc:
        return {
            "error": "参数校验未通过，请修正后重新调用",
            "details": _format_validation_error(exc),
        }

    # 2. 校验通过才执行
    function = TOOL_REGISTRY.get(function_name)
    if function is None:
        return {"error": f"TOOL_REGISTRY 里没有 {function_name}"}

    try:
        return function(**args.model_dump())
    except Exception as exc:
        return {"error": f"工具执行失败：{type(exc).__name__}: {exc}"}


# ---------------------------------------------------------------- 对话主流程


def run(question: str) -> None:
    messages = [
        {
            "role": "system",
            "content": (
                "你是一位企业 AI 解决方案顾问。"
                "涉及金额测算时调用 calculate_savings，涉及方案查询时调用 search_solution_catalog。"
                "参数必须来自用户明确提供的信息：人数、工时、成本、替代比例缺一不可，"
                "缺失时先追问，不要自己假设。"
            ),
        },
        {"role": "user", "content": question},
    ]

    for round_no in range(1, MAX_ROUNDS + 1):
        response = client.chat.completions.create(
            model=MODEL_NAME,
            messages=messages,
            tools=TOOLS,
            tool_choice="auto",
        )
        assistant_message = response.choices[0].message

        if not assistant_message.tool_calls:
            print(f"\n=== 第 {round_no} 轮：模型直接回答 ===")
            print(assistant_message.content)
            return

        print(f"\n=== 第 {round_no} 轮：模型请求 {len(assistant_message.tool_calls)} 个工具 ===")
        messages.append(assistant_message)

        for tool_call in assistant_message.tool_calls:
            name = tool_call.function.name
            raw = tool_call.function.arguments

            print(f"  函数  ：{name}")
            print(f"  原始参数：{raw}")

            result = call_tool(name, raw)

            if isinstance(result, dict) and "error" in result:
                print(f"  失败  ：{json.dumps(result, ensure_ascii=False)}")
            else:
                print(f"  结果  ：{json.dumps(result, ensure_ascii=False)}")

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tool_call.id,
                    "content": json.dumps(result, ensure_ascii=False),
                }
            )

    print(f"\n达到最大轮数 {MAX_ROUNDS}，终止")


DEFAULT_QUESTION = (
    "客户是一家物流企业，希望改善客户咨询自动化，有没有合适的方案？"
    "有 50 名客服，每人每周处理咨询大约 20 小时，"
    "人均综合成本 45 元/小时。如果用 AI 替代 60% 的工作量，一年能省多少钱？"
)

if __name__ == "__main__":
    run(sys.argv[1] if len(sys.argv) > 1 else DEFAULT_QUESTION)

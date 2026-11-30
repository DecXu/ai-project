"""Token 成本统计。

设计要点：
- 单价不硬编码：从 Settings.prices（data/model_prices.json，来源各服务商价格页）读取；
- 无价格配置时成本统计降级为 None，不编造通用价格；
- 计算函数：compute_cost(model, prompt_tokens, completion_tokens) -> CostInfo | None。
"""

from __future__ import annotations

from dataclasses import dataclass

from app.config import Settings
from app.schemas import CostInfo, UsageInfo


@dataclass
class CostBreakdown:
    model: str
    currency: str
    input_cost: float
    output_cost: float
    total_cost: float


def compute_cost(
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    settings: Settings,
) -> CostInfo | None:
    """按模型单价计算 Token 成本。

    单价来自 settings.prices（即 data/model_prices.json，配置自服务商价格页）。
    若该模型无价格配置，返回 None（提示调用方去校准价格，不硬编码通用价格）。
    """
    price = settings.price_for(model)
    if price is None:
        return None

    input_cost = round(prompt_tokens / 1_000_000 * price.input_per_1m, 6)
    output_cost = round(completion_tokens / 1_000_000 * price.output_per_1m, 6)
    total_cost = round(input_cost + output_cost, 6)

    return CostInfo(
        model=model,
        currency=price.currency,
        input_cost=input_cost,
        output_cost=output_cost,
        total_cost=total_cost,
    )


def accumulate_usage(existing: UsageInfo, added: UsageInfo) -> UsageInfo:
    """累加多次调用（含重试）的 Token 用量。"""
    existing.prompt_tokens += added.prompt_tokens
    existing.completion_tokens += added.completion_tokens
    existing.total_tokens += added.total_tokens
    return existing

"""ROI 收益测算工具。

参数用 Pydantic 定义，供模型生成 JSON Schema 并用于参数校验。
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.tools.registry import register


class SavingsArgs(BaseModel):
    """收益测算的参数。所有数值按“单人单周”口径填写。"""

    employees: int = Field(gt=0, le=100000, description="参与这项工作的员工人数")
    hours_per_week: float = Field(
        gt=0, le=168, description="每人每周花在这项工作上的小时数"
    )
    hourly_cost: float = Field(
        gt=0, le=10000, description="每人每小时的综合人力成本，单位：元"
    )
    reduction_rate: float = Field(
        gt=0,
        le=1,
        description="AI 能替代的工作量比例，用 0~1 的小数表示，例如 60% 写成 0.6",
    )


def calculate_savings(
    employees: int,
    hours_per_week: float,
    hourly_cost: float,
    reduction_rate: float,
) -> dict:
    """测算 AI 替代部分工作量后每年能节省的人力成本。"""
    weekly_savings = employees * hours_per_week * hourly_cost * reduction_rate
    annual_savings = weekly_savings * 52
    return {
        "weekly_savings": round(weekly_savings, 2),
        "annual_savings": round(annual_savings, 2),
        "currency": "CNY",
        "assumption": ("按每年 52 周估算，未扣除 AI 项目采购、部署和运维成本"),
    }


register(
    name="calculate_savings",
    function=calculate_savings,
    arg_model=SavingsArgs,
    description="根据人数、每人每周工时、人均小时成本和替代比例，测算 AI 项目每年能节省多少钱。当客户问「能省多少」「多久回本」「收益测算」时使用",
)

import json
import os


def search_solution_catalog(
    industry: str,
    scenario: str
) -> list[dict]:

    # 用 __file__ 拼出同目录下的文件，避免依赖当前工作目录
    with open(
        os.path.dirname(__file__) + "/solution_catalog.json",
        encoding="utf-8"
    ) as file:
        catalog = json.load(file)

    results = []

    for item in catalog:
        if (
            industry in item["industry"]
            or scenario in item["scenario"]
        ):
            results.append(item)

    return results


def calculate_savings(
    employees: int,
    hours_per_week: float,
    hourly_cost: float,
    reduction_rate: float,
) -> dict:

    if employees <= 0:
        raise ValueError("人数必须大于 0")

    if hours_per_week < 0 or hourly_cost < 0:
        raise ValueError("工时和成本不能为负数")

    if not 0 <= reduction_rate <= 1:
        raise ValueError("节省比例必须在 0 到 1 之间")

    weekly_savings = (
        employees
        * hours_per_week
        * hourly_cost
        * reduction_rate
    )

    annual_savings = weekly_savings * 52

    return {
        "weekly_savings": round(weekly_savings, 2),
        "annual_savings": round(annual_savings, 2),
        "assumption": (
            "按每年 52 周估算，"
            "未扣除 AI 项目采购、部署和运维成本"
        )
    }


# 必须在函数定义之后，否则导入时名字还不存在
TOOL_REGISTRY = {
    "search_solution_catalog": search_solution_catalog,
    "calculate_savings": calculate_savings,
}

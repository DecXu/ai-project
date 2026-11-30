"""搜索解决方案目录工具。

参数用 Pydantic 定义，供模型生成 JSON Schema 并用于参数校验。
"""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, Field

from app.tools.registry import register

CATALOG_PATH = (
    Path(__file__).resolve().parent.parent.parent / "data" / "solution_catalog.json"
)


class SearchCatalogArgs(BaseModel):
    """查询解决方案目录的参数。"""

    industry: str = Field(
        min_length=1, description="客户所属行业，例如：物流、制造业、金融、通用"
    )
    scenario: str = Field(
        min_length=1,
        description="希望改善的业务场景，例如：客户咨询自动化、设备维修知识查询",
    )


def search_solution_catalog(industry: str, scenario: str) -> list[dict]:
    """根据行业与场景匹配本地解决方案目录（不区分大小写、子串匹配）。"""
    with open(CATALOG_PATH, encoding="utf-8") as f:
        catalog = json.load(f)

    industry_l = industry.lower()
    scenario_l = scenario.lower()
    results = []
    for item in catalog:
        if (
            industry_l in item.get("industry", "").lower()
            or scenario_l in item.get("scenario", "").lower()
        ):
            results.append(item)
    return results


register(
    name="search_solution_catalog",
    function=search_solution_catalog,
    arg_model=SearchCatalogArgs,
    description="根据行业和业务场景，查询本地企业 AI 解决方案目录。当客户想了解有哪些方案可用时使用",
)

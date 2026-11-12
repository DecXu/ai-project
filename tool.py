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

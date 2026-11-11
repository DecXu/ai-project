import json
import os


def _bigrams(text: str) -> set[str]:
    """把中文切成两字片段，用于估算相似度。"""
    text = text.strip()
    if len(text) < 2:
        return {text} if text else set()
    return {text[i:i + 2] for i in range(len(text) - 1)}


def _similarity(query: str, target: str) -> float:
    """0~1 之间，越大越相似。"""
    if not query or not target:
        return 0.0
    if query == target:
        return 1.0
    # 双向包含：物流 ⊂ 物流行业 / 物流行业 ⊃ 物流 都算命中
    if query in target or target in query:
        return 0.8
    # 部分重叠：客服咨询 与 客户咨询自动化 共享"咨询"
    q, t = _bigrams(query), _bigrams(target)
    if not q or not t:
        return 0.0
    return len(q & t) / min(len(q), len(t))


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

    scored = []

    for item in catalog:
        score = (
            _similarity(industry, item["industry"])
            + _similarity(scenario, item["scenario"])
        )
        if score > 0:
            scored.append((score, item))

    # 分数高的排前面，模型会优先看到最相关的方案
    scored.sort(key=lambda pair: pair[0], reverse=True)

    results = [item for _, item in scored]

    print("调用传出结果")
    print(results)
    return results

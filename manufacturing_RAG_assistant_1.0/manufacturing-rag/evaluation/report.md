# RAG 评测报告

## 1. 评测环境

| 项目 | 值 |
| --- | --- |
| 评测日期 | 待填写 |
| 文档集合 | `data/raw` 下 30 份 PDF（操作手册 8、维修手册 8、故障代码 5、FAQ 5、SOP 4） |
| 切块参数 | `CHUNK_SIZE=600`，`CHUNK_OVERLAP=100` |
| 向量模型 | `qwen3.7-text-embedding` |
| 文本模型 | `qwen3.8-flash`（默认） |
| 检索参数 | `TOP_K=5`，`MIN_SCORE=0.0` |
| 问题数 | 12（`questions.jsonl`） |

> 说明：本报告为模板。完成入库后按第 3 节步骤实际请求接口，将结果填回表格；未实测的格子保持“待填写”，不要估算冒充真实结果。

## 2. 指标定义

| 指标 | 定义 |
| --- | --- |
| Recall@K | Top-K 来源中包含任一期望文档的题目数 / 总题数 |
| 来源命中率 | Top-1 来源属于期望文档的题目数 / 总题数 |
| 答案要点命中率 | 回答覆盖 `answer_points` 的平均比例（人工或关键词判定） |
| 无依据率 | 回答出现 `must_not_include` 或明显编造内容的题目数 / 总题数 |
| 平均延迟 | `latency_ms` 的算术平均值 |
| 平均 Token | `usage.total_tokens` 的算术平均值 |

## 3. 评测步骤

1. 配置 `.env`，执行 `python scripts/ingest.py --reset` 完成全量入库。
2. 启动服务：`uvicorn app.main:app --port 8000`。
3. 逐条读取 `evaluation/questions.jsonl`，请求 `POST /rag/query`：

```bash
python - <<'PY'
import json, httpx
for line in open("evaluation/questions.jsonl", encoding="utf-8"):
    case = json.loads(line)
    resp = httpx.post("http://127.0.0.1:8000/rag/query", json={
        "question": case["question"],
        "top_k": case["top_k"],
    }, timeout=120)
    data = resp.json()
    print(case["id"], [s["document_id"] for s in data.get("sources", [])])
PY
```

4. 将每次返回的 `sources`、`answer`、`latency_ms`、`usage` 与 `expected_results.jsonl` 对照，填写下表。

## 4. 结果明细

| ID | 问题摘要 | Top-1 来源 | 期望来源命中 | Recall@5 | 答案要点覆盖 | 延迟(ms) | Tokens |
| --- | --- | --- | --- | --- | --- | --- | --- |
| q1 | VMC-01 开机检查 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |
| q2 | VMC-01 主轴报警 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |
| q3 | AC-01 日常保养 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |
| q4 | 空压机排气温度高 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |
| q5 | RB-01 作业前安全确认 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |
| q6 | LOTO 流程 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |
| q7 | LM-01 激光安全 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |
| q8 | 注塑机故障代码 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |
| q9 | 班前点检 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |
| q10 | 维修后验收 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |
| q11 | 润滑与易耗件周期 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |
| q12 | CV-01 皮带跑偏 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 | 待填写 |

## 5. 汇总

| 指标 | 结果 |
| --- | --- |
| Recall@5 | 待填写 |
| 来源命中率（Top-1） | 待填写 |
| 答案要点命中率 | 待填写 |
| 无依据率 | 待填写 |
| 平均延迟 | 待填写 |
| 平均 Token | 待填写 |

## 6. 问题与改进

评测后在此记录失败案例，例如：

- 检索未命中：问题表述与手册用语差异大 → 考虑加入同义词、BM25 混合检索或 rerank。
- 来源正确但答案不完整：Top-K 太小或切块过碎 → 调整 `TOP_K` / `CHUNK_SIZE`。
- 多文档冲突：不同手册版本并存 → 入库时保留版本元数据，检索时按设备型号过滤。
- 延迟偏高：prompt 过长 → 降低 `TOP_K`、压缩上下文或使用更快的 `flash` 模型。

## 7. 结论

待完成实测后填写：系统是否满足“答案可追溯、无资料时明确拒答”的基本要求，以及下一步优化优先级。

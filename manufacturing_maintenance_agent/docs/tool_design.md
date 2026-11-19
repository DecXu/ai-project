# 工具设计说明

四个工具通过 `app/tools/registry.py` 统一注册、校验与分发。参数模型定义在 `app/schemas/tools.py`，既用于运行时校验，也用于生成 OpenAI `tools` 的 JSON Schema。

| 工具 | 数据来源 | 作用 |
|------|----------|------|
| `get_equipment_profile` | 设备信息配置表 `data/equipment_registry.json` | 查询设备基本信息与关联文档 |
| `lookup_fault_code` | 现有 RAG 检索服务 | 查询指定设备和报警代码 |
| `search_maintenance_docs` | 现有 RAG 检索服务 | 按关键词和设备类型检索手册、SOP |
| `create_maintenance_ticket_draft` | 本地 SQLite | 生成维修工单草稿 |

## 参数与返回

### get_equipment_profile
- 入参：`equipment_id: str`
- 返回：`{success, data: {name, status, common_fault_codes, related_docs, ...}}`

### lookup_fault_code
- 入参：`equipment_id: str`, `fault_code: str`
- 返回：`{success, equipment_id, fault_code, count, results: [Evidence...]}`
- 防误召回：设备必须存在于台账；结果正文必须包含该故障代码，`content` 里没有该代码则视为无信息。

### search_maintenance_docs
- 入参：`query: str`, `equipment_type?: str`, `doc_type?: str`, `top_k: int = 5`
- 返回：`{success, count, results: [...]}`，`results` 结构与下一致：

```json
{
  "results": [
    {
      "doc_id": "FC-001",
      "page": 1,
      "equipment_id": "VMC-01",
      "doc_type": "fault_code",
      "section": "故障代码速查表",
      "content": "匹配到的文档片段",
      "score": 0.92,
      "is_simulated": true
    }
  ]
}
```

> 工具**只返回原始证据片段**，不在内部再生成答案——生成交给上层 Agent 模型。

### create_maintenance_ticket_draft
- 入参：`equipment_id, title, fault_code?, symptoms?, suspected_cause?, suggested_actions?[], related_docs?[], priority?`
- 返回：`{success, message, ticket: {...}}`（写入 SQLite）

## RAG 适配层（services/rag_client.py）

把「`manufacturing_RAG_assistant_2.0`」的检索能力包装成 `RagClient.search()`：

1. **两种真实后端**：
   - **HTTP（推荐）**：调用 RAG 服务的 `POST /rag/retrieve`，只做 Hybrid + Reranker、返回完整证据，服务解耦。
   - **进程内**：通过 importlib 以别名包 `manufacturing_rag` 导入 RAG 项目（避免与本项目 `app` 同名冲突），直接调用其 `HybridRetriever`（向量 + BM25 + RRF）与 `RerankerClient`（qwen3-rerank）。
2. **不生成答案**：只做「召回 → 重排 → 映射为证据」，生成在 Agent 层。
3. **元数据映射**：从 RAG 的 `document_id` 解析 `doc_id`（如 `FC-001`）与 `doc_type`（OP/MT/FC/SOP/FAQ 前缀），结合设备台账推断 `equipment_id`；HTTP 后端会多召回候选再按 `doc_type`/`equipment_id` 过滤后截取 Top-K。
4. **四种模式**（`RAG_MODE`）：
   - `http`：只走 RAG 服务 HTTP。
   - `real`：只走进程内。
   - `simulated`：只用本地模拟语料 `data/simulated_docs.json`（离线演示/测试，标记 `is_simulated=true`）。
   - `auto`：`http → 进程内 → 模拟` 逐级降级。

> RAG 2.0 新增的 `/rag/retrieve` 响应结构（完整 `content`）：
> ```json
> {"results":[{"doc_id":"FC-001","page":1,"content":"完整片段…","score":0.81,"rerank_score":0.81,"vector_score":0.6,"bm25_score":0.7}],"retrieval_mode":"hybrid","rerank":{"applied":true}}
> ```

## 注册与执行

`registry.execute_tool(name, args)`：

1. 工具不存在 → `{success:false, error:"未授权的工具"}`
2. 参数用 Pydantic 校验 → 失败返回字段级 `details`
3. 执行 Python 函数 → 异常统一转 `{success:false, error:"工具执行失败: ..."}`

任何失败都不会抛给 Agent 循环，保证推理不中断。

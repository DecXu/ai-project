# Manufacturing Maintenance Agent LangChain

这是 `manufacturing_maintenance_agent` 原生 Agent 的 LangChain 学习版。它保留相同的制造维修业务、安全规则、RAG 与工单能力，同时使用 LangChain 的组件完成模型、工具、Agent、消息历史、LCEL Chain 和结构化输出。

## LangChain 学习地图

| 文件 | 学习内容 |
|---|---|
| `app/services/model_factory.py` | `ChatOpenAI`、OpenAI 兼容接口、`with_structured_output` |
| `app/tools/*.py` | `@tool`、工具 docstring、Pydantic 参数 schema |
| `app/agent/langchain/agent.py` | `create_agent`、middleware、消息历史、Agent 循环 |
| `app/agent/langchain/chains.py` | `ChatPromptTemplate`、LCEL 的 `prompt | model`、结构化链 |
| `app/services/session_service.py` | LangChain `BaseMessage` 序列化与 SQLite 持久化 |

## 运行

```bash
cp .env.example .env
# 填写 LLM_API_KEY；如使用 RAG HTTP，确认 RAG_BASE_URL
uvicorn app.main:app --host 127.0.0.1 --port 8011
```

接口：

- Swagger：http://127.0.0.1:8011/docs
- `POST /api/agent/run`：多轮对话；`session_id` 相同即共享历史，不同即隔离
- `DELETE /api/agent/sessions/{session_id}`：清除会话
- `GET /api/health`：健康检查

请求示例：

```json
{
  "session_id": "operator-a-tab-1",
  "question": "VMC-01 出现 V101 报警，先查询原因。"
}
```

第二次请求继续使用同一个 `session_id`：

```json
{
  "session_id": "operator-a-tab-1",
  "question": "那维修后需要参考哪些文件？"
}
```

## RAG

默认 `RAG_MODE=auto`，先调用 RAG 2.0 的 `POST /rag/retrieve`，失败后回退本地模拟语料。RAG 服务需单独启动：

```bash
cd ../manufacturing_RAG_assistant_2.0
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## 与原生版本对照

`app/agent/native/controller.py` 是对照入口；实际 LangChain 编排位于 `app/agent/langchain/agent.py`。原生与 LangChain 评估结果文件分别放在 `evaluation/native_results.csv` 和 `evaluation/langchain_results.csv`。

# Manufacturing Maintenance Agent

制造业设备维修 Agent 应用服务。基于 **OpenAI 兼容接口的 tool calling Agent Loop**，调用
「设备台账 / 故障代码 / 知识库检索 / 维修工单」四类工具，并用 **FastAPI** 对外提供接口。
知识库检索复用既有 `manufacturing_RAG_assistant_2.0` 的 **Hybrid Search（向量 + BM25 + RRF）+ Reranker**，
工具只返回原始证据片段，不在工具内部生成答案。

## 目录结构

```
manufacturing_maintenance_agent/
├── app/
│   ├── main.py                 # FastAPI 入口（含 /health）
│   ├── config.py               # 配置（.env）
│   ├── api/agent.py            # 三个接口：run / tools / tickets
│   ├── agent/
│   │   ├── controller.py       # Agent 主循环
│   │   ├── state.py            # 运行状态与结果
│   │   └── prompts.py          # 系统提示词
│   ├── services/
│   │   ├── llm_client.py       # 文本模型封装
│   │   └── rag_client.py       # RAG 适配层（Hybrid + Reranker）
│   ├── tools/
│   │   ├── registry.py         # 工具注册 / 校验 / 分发
│   │   ├── equipment_tools.py  # get_equipment_profile
│   │   ├── fault_code_tools.py # lookup_fault_code
│   │   ├── knowledge_tools.py  # search_maintenance_docs
│   │   └── ticket_tools.py     # create_maintenance_ticket_draft
│   ├── schemas/                # 请求/响应与工具参数模型
│   ├── safety/rules.py         # 安全规则（LOTO / 违规识别 / 后处理）
│   └── storage/database.py     # SQLite 工单草稿
├── data/
│   ├── equipment_registry.json # 设备台账
│   └── simulated_docs.json     # 模拟证据语料（离线演示/测试）
├── tests/                      # 离线测试
├── evaluation/
│   ├── test_cases.csv
│   ├── run_eval.py
│   └── evaluation_report.md
├── docs/
│   ├── agent_architecture.md
│   ├── tool_design.md
│   └── security_design.md
├── requirements.txt
└── README.md
```

## 快速开始

```bash
cd manufacturing_maintenance_agent
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 配置模型密钥（复制模板后填入）
cp .env.example .env
# 编辑 .env：LLM_API_KEY / LLM_BASE_URL / LLM_MODELS ...

# 启动服务
uvicorn app.main:app --reload --port 8010
# 打开 http://127.0.0.1:8010/docs 在线调试
```

## 三个接口

| 方法 | 路径 | 作用 |
|------|------|------|
| POST | `/api/agent/run` | 提交用户问题并运行 Agent，返回答案 + 引用 + 工具调用轨迹 |
| GET  | `/api/agent/tools` | 查看已注册的工具清单及其参数 Schema |
| GET  | `/api/tickets` | 查看已生成的维修工单草稿（SQLite） |

另提供 `GET /health` 作为运维健康检查。

### 调用示例

```bash
curl -X POST http://127.0.0.1:8010/api/agent/run \
  -H "Content-Type: application/json" \
  -d '{"question": "VMC-01 出现 V101 报警，请查询原因，并告诉我维修后需要参考哪些文件。"}'
```

返回结构：

```json
{
  "answer": "...（含来源标注，如 FC-001 第1页）",
  "citations": [
    {"doc_id": "FC-001", "page": 1, "doc_type": "fault_code", "score": 0.9, "is_simulated": true, "content": "..."}
  ],
  "trace": [
    {"step": 1, "tool_name": "lookup_fault_code", "arguments": {"equipment_id": "VMC-01", "fault_code": "V101"}, "ok": true}
  ],
  "steps_used": 2,
  "model_alias": "flash",
  "model": "qwen3.8-flash",
  "safety_notes": ["涉及维修作业：已要求 LOTO 与维修后验收"],
  "usage": {"total_tokens": 1234},
  "latency_ms": 14021
}
```

## 四个工具

| 工具 | 作用 | 数据来源 |
|------|------|----------|
| `get_equipment_profile` | 设备基本信息与关联文档 | `data/equipment_registry.json` |
| `lookup_fault_code` | 指定设备 + 报警代码的原因与处理 | RAG 检索服务 |
| `search_maintenance_docs` | 按关键词/设备类型检索手册、SOP | RAG 检索服务 |
| `create_maintenance_ticket_draft` | 生成维修工单草稿 | 本地 SQLite |

`search_maintenance_docs` 返回：

```json
{"results": [{"doc_id":"FC-001","page":1,"equipment_id":"VMC-01","doc_type":"fault_code","section":"故障代码速查表","content":"...","score":0.92,"is_simulated":true}]}
```

## RAG 集成（services/rag_client.py）

通过 `RAG_MODE` 控制：

| 模式 | 行为 |
|------|------|
| `auto`（默认） | `http → 进程内 → 模拟`，逐级降级 |
| `http` | 通过 HTTP 调用 RAG 服务 `POST /rag/retrieve`（服务解耦，推荐） |
| `real` | 进程内复用 Hybrid + Reranker（importlib 别名导入） |
| `simulated` | 只用 `data/simulated_docs.json`（离线演示/测试） |

**HTTP 方式（推荐）**：RAG 2.0 已提供仅检索端点 `POST /rag/retrieve`，只做 Hybrid + Reranker、
返回**完整证据片段、不生成答案**。先启动 RAG 服务，再将 `RAG_MODE=http`（或 `auto`）并配置
`RAG_BASE_URL`：

```bash
# 终端 1：启动 RAG 知识库服务
cd manufacturing_RAG_assistant_2.0
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

**进程内方式**：通过 importlib 以别名包 `manufacturing_rag` 导入同级
`manufacturing_RAG_assistant_2.0`（避免与本项目 `app` 包名冲突），直接调用其
`HybridRetriever` 与 `RerankerClient`。`auto` 模式下若 RAG 服务未启动，会自动降级到此方式或模拟。

## 测试与评测

```bash
# 单元测试（离线，模拟 RAG，无网络）
pytest -q

# 检索评测（离线）
RAG_MODE=simulated python evaluation/run_eval.py
```

当前结果：`pytest` 24 passed；评测文档级 recall 5/5（含「不编造」用例）。详见 `evaluation/evaluation_report.md`。

## 配置项（.env）

| 变量 | 说明 |
|------|------|
| `LLM_API_KEY` / `LLM_BASE_URL` | 文本模型密钥与地址 |
| `LLM_MODELS` | `别名:模型ID` 逗号分隔，如 `flash:qwen3.8-flash,strong:qwen3.8-max` |
| `LLM_DEFAULT_MODEL` | 默认别名 |
| `AGENT_MAX_STEPS` | Agent 最大推理步数（默认 6） |
| `RAG_MODE` | `auto` / `http` / `real` / `simulated` |
| `RAG_BASE_URL` | RAG 服务地址（默认 `http://127.0.0.1:8000`） |
| `RAG_TIMEOUT` / `RAG_RETRIES` | HTTP 超时（秒）与重试次数 |
| `RAG_PROJECT_ROOT` | RAG 项目目录（进程内方式，默认同级 `../manufacturing_RAG_assistant_2.0`） |
| `RAG_SEARCH_CANDIDATE_K` | Hybrid 召回候选数（送重排前） |
| `SQLITE_PATH` | 工单库路径（默认 `data/agent.db`） |

## 设计文档

- `docs/agent_architecture.md`：分层与请求流程
- `docs/tool_design.md`：工具与 RAG 适配细节
- `docs/security_design.md`：安全策略与防编造

# Manufacturing Maintenance Agent LangChain

一个面向制造业设备维修场景的智能 Agent 服务。基于 **FastAPI** 对外提供接口，使用 **LangChain**（`create_agent`、`@tool`、LCEL Chain、结构化输出）编排一个大模型工具调用循环，帮助车间设备工程师与维修班组查询设备信息、排查报警代码、检索维修资料并生成维修工单草稿。

所有真实信息（设备型号、报警代码、维修步骤、文档来源）都必须通过工具查询获得，工具只返回带来源的证据片段，不在工具内部编造答案；涉及维修时强制提示能源隔离与挂牌上锁（LOTO）。

## 核心特性

- **多轮会话**：以 `session_id` 区分会话，相同即共享历史、不同即隔离；会话消息以 LangChain `BaseMessage` 序列化后持久化到 SQLite。
- **四个维修业务工具**：
  - `get_equipment_profile`：查询设备台账（名称、状态、常见故障码、关联文档）。
  - `lookup_fault_code`：查询指定设备的报警/故障代码含义与处理依据；设备或代码未验证时明确返回「未找到」。
  - `search_maintenance_docs`：检索维修手册、操作手册、SOP、故障代码、FAQ，返回含来源与页码的原始证据。
  - `create_maintenance_ticket_draft`：把排查结论落库为维修工单草稿（仅用户明确要求时调用）。
- **RAG 检索适配**：`RAG_MODE` 支持 `auto` / `http` / `simulated` 三种后端，`auto` 在远端 RAG 服务不可用时可回退到本地模拟语料。
- **安全规则**：自动识别维修意图与危险操作，对维修类问题追加 LOTO / 验收提示，明确禁止旁路、短接安全联锁或屏蔽报警。
- **结构化输出**：通过 LCEL 链把维修结论整理成结构化结果（`with_structured_output`）。

## 技术栈

- **Web**：FastAPI + Uvicorn
- **Agent 编排**：LangChain 1.x（`langchain`、`langchain-core`、`langchain-openai`）
- **模型**：DashScope / OpenAI 兼容接口（`ChatOpenAI`）
- **数据校验**：Pydantic v2（工具参数与结构化输出 Schema）
- **存储**：SQLite（会话历史、工单草稿）

## LangChain 组件地图

| 文件 | 用到的 LangChain 能力 |
|---|---|
| `app/services/model_factory.py` | `ChatOpenAI`、OpenAI 兼容接口、`with_structured_output` |
| `app/tools/*.py` | `@tool`、工具 docstring、Pydantic `args_schema` 参数约束 |
| `app/agent/langchain/agent.py` | `create_agent`、middleware、消息历史、Agent 工具调用循环 |
| `app/agent/langchain/chains.py` | `ChatPromptTemplate`、LCEL `prompt | model`、结构化输出链 |
| `app/services/session_service.py` | `BaseMessage`（`messages_to_dict` / `messages_from_dict`）序列化与 SQLite 持久化 |

## 目录结构

```
manufacturing-maintenance-agent-langchain/
├── app/
│   ├── main.py                 # FastAPI 入口
│   ├── config.py               # 配置（.env）
│   ├── api/agent.py            # 接口：run / sessions / health
│   ├── agent/
│   │   ├── langchain/
│   │   │   ├── agent.py        # create_agent 编排 + 会话编排
│   │   │   ├── chains.py       # LCEL 链与结构化输出
│   │   │   └── prompts.py      # 系统提示词
│   │   └── native/controller.py# 对照用的原生实现入口
│   ├── services/
│   │   ├── model_factory.py    # 模型工厂（ChatOpenAI / 结构化模型）
│   │   ├── rag_client.py       # RAG 检索适配层
│   │   └── session_service.py  # 会话历史存储
│   ├── tools/                  # 四个业务工具
│   ├── schemas/                # 请求/响应与工具参数模型
│   └── safety/rules.py         # 安全规则（LOTO / 危险操作识别）
├── data/
│   ├── equipment_registry.json # 设备台账
│   └── simulated_docs.json     # 本地模拟知识库语料
└── evaluation/                 # 检索评测用例与结果
```

## 运行

```bash
# 安装依赖
pip install -r requirements.txt

# 配置环境变量
cp .env.example .env
# 至少填写 LLM_API_KEY；使用远端 RAG 时确认 RAG_BASE_URL 与 RAG_MODE

# 启动服务
uvicorn app.main:app --host 127.0.0.1 --port 8011
```

启动后可访问：

- Swagger 文档：http://127.0.0.1:8011/docs
- 健康检查：`GET /api/health`

## 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| `POST` | `/api/agent/run` | 运行一轮对话；`session_id` 相同即共享历史 |
| `DELETE` | `/api/agent/sessions/{session_id}` | 清除指定会话历史 |
| `GET` | `/api/health` | 健康检查（含当前会话数） |

请求示例：

```json
{
  "session_id": "operator-a-tab-1",
  "question": "VMC-01 出现 V101 报警，先查询原因。"
}
```

再次请求同一会话，复用同一个 `session_id` 即可延续上下文：

```json
{
  "session_id": "operator-a-tab-1",
  "question": "那维修后需要参考哪些文件？"
}
```

响应示例：

```json
{
  "session_id": "operator-a-tab-1",
  "answer": "V101 为主轴驱动过载报警（FC-001 第1页）……维修前须执行 LOTO……",
  "citations": [
    {"doc_id": "FC-001", "page": 1, "content": "...", "score": 0.9, "is_simulated": true}
  ],
  "steps_used": 2,
  "model": "qwen3.8-flash",
  "thread_id": "operator-a-tab-1"
}
```

## RAG 检索

检索能力封装在 `app/services/rag_client.py`，由 `RAG_MODE` 控制后端：

| 模式 | 行为 |
|---|---|
| `auto`（默认） | 先调用远端 RAG 服务 `POST /rag/retrieve`，失败后回退到本地模拟语料 |
| `http` | 只调用远端 RAG 服务 |
| `simulated` | 只使用本地模拟语料 `data/simulated_docs.json`（离线演示/学习） |

使用远端 RAG 时需先单独启动 RAG 服务：

```bash
cd ../manufacturing-RAG-assistant-2.0
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## 配置项（.env）

| 变量 | 说明 |
|---|---|
| `LLM_API_KEY` / `LLM_BASE_URL` | 文本模型密钥与 OpenAI 兼容地址 |
| `LLM_MODELS` | 模型别名映射，逗号分隔，如 `flash:qwen3.8-flash,strong:qwen3.8-max` |
| `LLM_DEFAULT_MODEL` | 默认模型别名 |
| `LLM_TEMPERATURE` / `LLM_MAX_TOKENS` / `LLM_TIMEOUT` | 模型温度、最大 token、超时 |
| `AGENT_MAX_STEPS` | Agent 最大推理步数（默认 6） |
| `RAG_MODE` | `auto` / `http` / `simulated` |
| `RAG_BASE_URL` | RAG 服务地址（默认 `http://127.0.0.1:8000`） |
| `RAG_TIMEOUT` / `RAG_RETRIES` | RAG HTTP 超时与重试次数 |
| `RAG_SEARCH_CANDIDATE_K` | Hybrid 召回候选数（送重排前） |
| `RAG_USE_QUERY_REWRITE` | 是否启用查询改写 |

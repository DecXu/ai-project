# AI Project

## 项目简介

这是一个 AI 应用开发项目集合，围绕大模型 API 能力封装、结构化输出、RAG 检索增强、Agent 编排与工具调用、MCP 协议以及前端集成，落地了多个可直接运行的 AI 应用：

- **制造业设备维修系列**：从知识库 RAG（1.0 / 2.0）到 Agent（手写循环 → LangChain → LangGraph），再到独立 MCP 工具服务与一体化前端。
- **企业 AI 销售助手系列**：结构化线索分析 API（1.0）与多工具、流式、成本统计的对话助手（2.0）。
- **通用 LLM 能力**：命令行多模型聊天程序，以及若干独立示例脚本。

每个子项目都有独立的 `README.md`，包含接口、配置、测试与设计说明。

## 子项目一览

| 子项目 | 定位 | 技术栈 | 默认端口 |
| --- | --- | --- | --- |
| [`manufacturing-RAG-assistant-1.0/`](manufacturing-RAG-assistant-1.0/README.md) | 基础 RAG：PDF 解析 → 清洗 → 切块 → Embedding → Chroma 检索 → 生成 | FastAPI、Chroma、PyMuPDF | 8000 |
| [`manufacturing-RAG-assistant-2.0/`](manufacturing-RAG-assistant-2.0/README.md) | 进阶 RAG：Query Rewrite → 向量 + BM25 混合召回 → RRF → Rerank → 生成 | FastAPI、Chroma、rank_bm25、qwen3-rerank | 8000 |
| [`manufacturing-RAG-assistant-2.0/frontend/`](manufacturing-RAG-assistant-2.0/README.md) | RAG 2.0 配套前端：知识问答、文档管理、系统设置 | React 19、Vite、TypeScript、Tailwind CSS | 5173 |
| [`manufacturing-maintenance-agent/`](manufacturing-maintenance-agent/README.md) | 维修 Agent 第 1 版：手写 tool-calling Agent Loop | FastAPI、OpenAI 兼容接口 | 8000 |
| [`manufacturing-maintenance-agent-langchain/`](manufacturing-maintenance-agent-langchain/README.md) | 维修 Agent 第 2 版：`create_agent`、`@tool`、LCEL、结构化输出 | LangChain、SQLite | 8000 |
| [`manufacturing-maintenance-agent-langgraph/`](manufacturing-maintenance-agent-langgraph/README.md) | 维修 Agent 第 3 版：LangGraph 显式图 + Checkpointer 有状态人工审批 | LangGraph、FastAPI、SQLite | 8012 |
| [`manufacturing-maintenance-mcp/`](manufacturing-maintenance-mcp/README.md) | 独立 MCP 服务：把四个维修工具暴露为标准 MCP 工具（stdio / HTTP） | FastMCP | 8765（HTTP） |
| [`manufacturing-maintenance-frontend/`](manufacturing-maintenance-frontend/) | 维修 Agent 配套前端：对话、任务列表、审批页面 | React 18、Vite、Tailwind CSS | 5173 |
| [`ai-sales-assistant/`](ai-sales-assistant/README.md) | 销售线索分析 API 1.0：沟通记录 → 严格 Schema 的 JSON | FastAPI、Pydantic v2 | 8000 |
| [`ai-sales-assistant-2.0/`](ai-sales-assistant-2.0/README.md) | 企业 AI 销售助手 2.0：多工具调用、流式输出、会话管理、Token 成本统计 | FastAPI、SQLite、SSE | 8000 |
| [`poly-llm-chat/`](poly-llm-chat/README.md) | 命令行多模型聊天程序：多模型切换、多用户上下文隔离、用量统计 | openai、python-dotenv | CLI |

## 制造业设备维修系列

围绕「设备维修知识问答 → 排查建议 → 工单创建与审批」一条业务主线，逐步演进：

```text
基础检索问答
  manufacturing-RAG-assistant-1.0 ──▶ manufacturing-RAG-assistant-2.0（+ frontend/）
                                          │ 混合检索 / Rerank / 仅检索接口
                                          ▼
Agent 能力演进
  manufacturing-maintenance-agent（手写循环）
        ──▶ manufacturing-maintenance-agent-langchain（LangChain 抽象）
        ──▶ manufacturing-maintenance-agent-langgraph（LangGraph 显式图 + 有状态审批）
                ├── 工具后端可切换：原生工具 / manufacturing-maintenance-mcp
                └── 前端：manufacturing-maintenance-frontend
```

核心设计要点：

- **来源可追溯**：检索片段与工具结果均携带文档、页码、分数等溯源信息，提示词约束「只依据证据回答」。
- **安全硬约束**：危险操作拦截、维修类回答强制 LOTO 与验收提示。
- **有状态审批**：LangGraph 版通过 `SqliteSaver` + `interrupt()` / `Command(resume=...)` 实现任务暂停、人工审批、恢复执行与审计。
- **可降级链路**：Query Rewrite 失败回退原问题、Rerank 失败保留 RRF 顺序、BM25 无命中退化为纯向量检索。
- **端到端可运行**：后端 FastAPI + 前端 React，Vite 代理 `/api` 到后端端口。

## 企业 AI 销售助手系列

- **`ai-sales-assistant/`**：把客户沟通记录转换为严格符合 Pydantic Schema 的销售线索分析 JSON，提供模型白名单、有限重试、错误分类、`request_id` 追踪与结构化日志。
- **`ai-sales-assistant-2.0/`**：在此基础上扩展为多轮对话助手，支持多工具调用（解决方案目录检索、ROI 测算）、流式输出、SQLite 会话上下文管理与按模型统计的 Token 成本。

## 通用 LLM 能力

- **`poly-llm-chat/`**：命令行多模型聊天程序，支持别名模型切换、多用户会话隔离、上下文自动裁剪、用量统计与调用失败回滚。

## 根目录示例脚本

根目录保留了各阶段的核心能力示例，均使用 OpenAI 兼容接口，配置统一来自根目录 `.env`：

| 主题 | 文件 | 说明 |
| --- | --- | --- |
| Prompt 工程 | `prompt.py` | 售前沟通记录的单次结构化提取 |
| | `prompt_new.py` | 同一输入下 V1 / V2 / V3 三版提示词的输出对比 |
| 结构化输出 | `structured_output.py` | Pydantic + JSON Schema 强约束 + 截断识别 + 语义证据校验 |
| Function Calling | `funtion_calling.py` | 工具声明 → `tool_calls` → 本地执行 → 回传结果的完整流程 |
| | `function_calling_new.py` | tool calling 链路演示（含 `role="tool"` 回传） |
| | `function_calling_2.py` | 收益计算器：Pydantic 参数校验 + 工具注册表 |
| | `tool.py`、`tool_registry.py` | 工具定义与注册表 |
| 多轮与流式 | `chat.py` | 单文件调用示例 |
| | `mutil_chat.py` | 多轮对话示例 |
| | `chat_stream.py` | 流式响应包装为 SSE 的 FastAPI 示例 |
| 会话服务 | `session_service.py`、`session_app.py` | SQLite 会话存储层与会话管理 HTTP 接口 |
| LangChain / LangGraph | `langchain_test.py` | `create_agent` 调用示例 |
| | `langchain_RAG.py` | LangChain RAG 核心抽象串联示例 |
| | `basic_graph.py` | LangGraph 基础状态图 |
| | `mini_interrupt.py` | LangGraph `interrupt` 人工中断与恢复 |
| 其它 | `text_statistics.py` | 最简文本统计示例 |

## 技术栈

- **语言与运行时**：Python 3.11、Node.js（前端）
- **Web 框架**：FastAPI + Uvicorn
- **模型调用**：OpenAI 兼容接口（DashScope 等，兼容 Qwen 系列模型）、`openai` SDK、`langchain-openai`
- **编排与工具**：LangChain、LangGraph、MCP（FastMCP）
- **检索**：Chroma、rank_bm25、jieba、qwen 系列 Embedding / Rerank
- **数据校验**：Pydantic v2
- **存储**：SQLite（会话、工单、审批、审计、Checkpointer）
- **前端**：React、Vite、TypeScript、Tailwind CSS、React Router、axios
- **测试**：pytest / unittest（离线假实现，不消耗 API 额度）
- **环境**：macOS、Cursor、Git / GitHub

## 快速开始

### 环境准备

```bash
python -m venv .venv
source .venv/bin/activate
pip install openai python-dotenv pydantic
```

在根目录创建 `.env`（不入库）：

```text
LLM_API_KEY=...
LLM_BASE_URL=...

# 多模型：别名:模型ID，逗号分隔
LLM_MODELS=flash:qwen3.8-flash,strong:qwen3.8-max
LLM_DEFAULT_MODEL=flash
```

### 运行示例脚本

```bash
python structured_output.py
python funtion_calling.py
cd poly-llm-chat && python -m app.main
```

### 运行子项目

每个子项目独立维护依赖，按各自 README 启动。以 RAG 2.0 + 前端为例：

```bash
# 后端
cd manufacturing-RAG-assistant-2.0
pip install -r requirements.txt
cp .env.example .env          # 填入 DASHSCOPE_API_KEY 与 LLM_API_KEY
uvicorn app.main:app --reload --port 8000

# 前端
cd frontend
npm install
npm run dev                   # http://localhost:5173
```

以 LangGraph 维修 Agent + 前端为例：

```bash
# 后端
cd manufacturing-maintenance-agent-langgraph
pip install -r requirements.txt
cp .env.example .env          # 填入 LLM_API_KEY 等
uvicorn app.main:app --host 127.0.0.1 --port 8012

# 前端
cd ../manufacturing-maintenance-frontend
npm install
npm run dev                   # /api 代理到 127.0.0.1:8012
```

### 测试

各子项目均支持离线测试（不发起真实网络请求）：

```bash
cd manufacturing-RAG-assistant-2.0 && pytest -q
cd manufacturing-maintenance-agent-langgraph && PYTHONPATH=. python -m pytest tests/ -q
cd ai-sales-assistant && python -m pytest -q
```

## 目录结构

```text
ai-project/
├── ai-sales-assistant/                     # 销售线索分析 API（1.0）
├── ai-sales-assistant-2.0/                 # 企业 AI 销售助手（多工具 / 流式 / 成本统计）
├── manufacturing-RAG-assistant-1.0/        # 基础 RAG
├── manufacturing-RAG-assistant-2.0/        # 进阶 RAG（含 frontend/）
├── manufacturing-maintenance-agent/        # 维修 Agent（手写循环）
├── manufacturing-maintenance-agent-langchain/  # 维修 Agent（LangChain）
├── manufacturing-maintenance-agent-langgraph/  # 维修 Agent（LangGraph + 有状态审批）
├── manufacturing-maintenance-mcp/          # 独立 MCP 工具服务
├── manufacturing-maintenance-frontend/     # 维修 Agent 前端
├── poly-llm-chat/                          # 命令行多模型聊天程序
├── basic_graph.py                          # LangGraph 基础示例
├── chat.py / mutil_chat.py / chat_stream.py # 调用、多轮与流式示例
├── prompt.py / prompt_new.py               # Prompt 工程示例
├── structured_output.py                    # 结构化输出示例
├── funtion_calling.py / function_calling_new.py / function_calling_2.py  # 工具调用示例
├── tool.py / tool_registry.py              # 工具定义与注册表
├── session_service.py / session_app.py     # 会话存储与 HTTP 接口
├── langchain_test.py / langchain_RAG.py    # LangChain 示例
├── mini_interrupt.py                       # LangGraph interrupt 示例
├── text_statistics.py / solution_catalog.json
├── logs/                                   # 运行日志（不入库）
├── .env                                    # 密钥与模型配置（不入库）
├── .gitignore
└── README.md
```

## 后续计划

- 持续完善现有子项目的评测集与自动化测试。
- 围绕制造业场景扩展更多工具与业务流程，并完善前端交互体验。
- 补充项目部署与可观测性能力（容器化、监控、成本治理）。

# Manufacturing Maintenance MCP Service

一个独立的 **MCP（Model Context Protocol）服务**，把制造业设备维修场景里的四个工具
暴露为标准的 MCP 工具，供任意 MCP 客户端（例如 `manufacturing-maintenance-agent-langgraph`
项目）通过 stdio 或 HTTP 调用。

它与业务 Agent 项目解耦：自带上游设备台账与模拟语料，也可连接到外部 RAG 服务。

## 提供的 MCP 工具

| 工具 | 入参 | 返回 | 说明 |
|---|---|---|---|
| `get_equipment_profile` | `equipment_id` | `{success, data}` | 查询设备台账（名称/状态/常见故障码/关联文档） |
| `lookup_fault_code` | `equipment_id`, `fault_code` | `{success, results[]}` | 查询故障代码含义与处理依据，未命中明确返回未找到 |
| `search_maintenance_docs` | `query`, `equipment_type?`, `doc_type?`, `top_k=5` | `{success, count, results[]}` | 检索维修资料，返回带 `doc_id`/`page` 的原始证据 |
| `request_maintenance_ticket` | `equipment_id?`, `fault_code?`, `reason?` | `{success, intent, ...}` | 登记"建单意图"，**不会直接建单**，交由审批流程 |

> 四个工具的返回结构与 `manufacturing-maintenance-agent-langgraph` 的原生工具完全一致，
> 因此两个后端可以无缝切换。

## 目录结构

```
manufacturing-maintenance-mcp/
├── server.py         # FastMCP 服务与四个工具定义、CLI 入口
├── rag_client.py     # RAG 检索适配（http / simulated / auto）
├── config.py         # 配置（数据目录、RAG、HTTP 传输）
├── data/
│   ├── equipment_registry.json  # 设备台账
│   └── simulated_docs.json      # 模拟知识库（离线 RAG）
├── requirements.txt
└── .env.example
```

## 安装

```bash
pip install -r requirements.txt
cp .env.example .env   # 按需修改
```

## 运行

### 1. stdio（默认，供本地 MCP 客户端以子进程拉起）

```bash
python server.py
```

调用方（如 langgraph 项目）会把本服务作为子进程启动，通过标准输入输出交换 JSON-RPC。

### 2. streamable-http（网络服务）

```bash
python server.py --transport http --host 127.0.0.1 --port 8765
```

服务端点默认：`http://127.0.0.1:8765/mcp`

## 配置项（.env）

| 变量 | 默认 | 说明 |
|---|---|---|
| `DATA_DIR` | `./data` | 台账与模拟语料目录 |
| `RAG_MODE` | `auto` | `auto` / `http` / `simulated` |
| `RAG_BASE_URL` | `http://127.0.0.1:8000` | 外部 RAG 服务地址（`http`/`auto` 时使用） |
| `RAG_TIMEOUT` | `30` | RAG 请求超时（秒） |
| `RAG_SEARCH_CANDIDATE_K` | `20` | 候选召回数量 |
| `RAG_USE_QUERY_REWRITE` | `false` | 是否启用查询改写 |
| `HOST` / `PORT` | `127.0.0.1` / `8765` | HTTP 传输监听地址 |

`RAG_MODE=simulated` 时完全离线，使用 `data/simulated_docs.json` 做关键词相似度检索，
适合演示与学习；`http` 模式需要先启动外部 RAG 服务（例如同仓库的 `manufacturing-RAG-assistant-2.0`）。

## 在其它 MCP 客户端中使用（示例）

Claude Desktop / Cursor 等客户端可在 MCP 配置中登记：

```json
{
  "mcpServers": {
    "manufacturing-maintenance": {
      "command": "python",
      "args": ["/absolute/path/to/manufacturing-maintenance-mcp/server.py"],
      "env": { "RAG_MODE": "simulated" }
    }
  }
}
```

## 与业务 Agent 项目的关系

`manufacturing-maintenance-agent-langgraph` 通过 `TOOL_BACKEND` 开关在两种后端间切换：

- `TOOL_BACKEND=native`：直接调用项目内原生工具；
- `TOOL_BACKEND=mcp`：通过 MCP 客户端调用本服务。

两者工具名称、参数与返回结构一致，业务图（路由 / ToolNode / 引用收集）无需改动。

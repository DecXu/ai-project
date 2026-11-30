# AI Sales Assistant 2.0

企业 AI 销售助手 2.0：普通对话、多工具调用（方案目录检索、ROI 测算）、会话管理、流式输出、Token 成本统计。

## 项目结构

```
ai-sales-assistant-2.0/
├── app/
│   ├── main.py            # FastAPI 入口：/sessions /chat /chat/stream /messages /sessions
│   ├── config.py          # 环境变量、模型与价格配置
│   ├── llm_client.py      # OpenAI 兼容客户端：带重试、超时、Token 统计
│   ├── prompts.py         # 多工具系统提示词
│   ├── schemas.py         # Pydantic 数据契约
│   ├── logger.py          # 统一日志
│   ├── services/
│   │   ├── chat_service.py      # /chat 与 /chat/stream 业务编排
│   │   ├── session_service.py   # SQLite 会话与上下文控制
│   │   ├── tool_service.py      # 多工具编排、Pydantic 参数校验、轮数限制
│   │   └── usage_tracker.py     # Token 成本计算
│   ├── tools/
│   │   ├── registry.py        # 工具注册表（仅允许注册表中的工具）
│   │   ├── solution_catalog.py# 解决方案目录检索工具
│   │   └── roi_calculator.py  # 收益测算工具
│   └── __init__.py
├── data/
│   ├── solution_catalog.json  # 本地方案目录
│   └── model_prices.json      # 模型单价（来自服务商价格页，非通用硬编码）
├── tests/
│   ├── test_chat.py
│   ├── test_tools.py
│   ├── test_sessions.py
│   └── test_api.py
├── .env.example
├── .gitignore
├── requirements.txt
└── README.md
```

## 快速开始

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env      # 填入真实的 LLM_API_KEY 与 LLM_BASE_URL
uvicorn app.main:app --reload
```

启动后打开 <http://127.0.0.1:8000/docs> 可直接调试接口。

## 接口

| 方法 | 路径 | 作用 |
| --- | --- | --- |
| POST | `/sessions` | 创建会话 |
| POST | `/chat` | 普通对话和工具调用 |
| POST | `/chat/stream` | 流式对话 |
| GET | `/sessions/{id}/messages` | 获取历史消息 |
| DELETE | `/sessions/{id}` | 删除会话 |

## 核心安全与设计约定

1. **只允许调用注册表中的工具**：`tools/registry.py` 是唯一可执行入口，模型不能调用任意函数。
2. **工具参数先解析、再校验**：模型返回的 JSON 参数先用 Pydantic `model_validate_json` 解析，再做范围/必填校验，失败将具体错误回传给模型。
3. **限制工具调用轮数**：`MAX_TOOL_ROUNDS`（默认 5），达到上限终止，避免无限循环。
4. **不允许模型直接执行系统命令或任意 Python 代码**：工具固定为 `search_solution_catalog`、`calculate_savings`，均不触及系统。
5. **未来接入 CRM 写入、发邮件或创建工单**：必须在 `tools/registry.py` 中显式注册，并增加权限校验与人工确认步骤，模型不可自主触发。
6. **模型单价不硬编码**：读取 `data/model_prices.json`（单价来源标注为服务商价格页 URL），未来按需从页面重新抓取并更新该文件。

## 成本计算

`usage_tracker.compute_cost(model, prompt_tokens, completion_tokens)` 按 `data/model_prices.json` 中的 `input_per_1m` / `output_per_1m`（每 1M 令币价格）计算，单位与配置一致（默认 CNY）。

## 测试

```bash
python -m pytest -q    # 全部不联网，使用假 LLM 客户端
```

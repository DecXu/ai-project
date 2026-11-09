# AI Learning

## 项目简介

这是我的 AI 应用开发学习项目。

通过持续学习 Python、Prompt Engineering、LLM API 和 AI 工作流，逐步掌握 AI 工具的应用与开发能力。

## 学习目标

- 掌握 Python 基础知识
- 理解 LLM、Token 和 Context Window 等基本概念
- 学习 Prompt Engineering
- 学习调用大语言模型 API
- 探索 AI 自动化工作流
- 尝试开发自己的 AI 应用

## 技术环境

- 操作系统：macOS
- Python：3.11
- 编辑器：Cursor
- 版本管理：Git / GitHub

## 项目结构

```text
ai-learning/
├── .venv/                  # Python 虚拟环境（不上传 GitHub）
├── app/                    # 多模型聊天应用包
│   ├── __init__.py
│   ├── config.py           # 配置：多模型、日志、对话参数
│   ├── llm_client.py       # LLM 调用封装：异常处理、日志、token 用量统计
│   ├── session.py          # 会话管理：多轮上下文、切换模型、清空会话
│   └── main.py             # 程序入口（命令行交互）
├── tests/                  # 单元测试目录
│   ├── __init__.py
│   └── test_session.py     # 单元测试（不发起真实网络请求）
├── prompt.py               # Prompt 练习：售前沟通记录的结构化提取
├── prompt_new.py           # Prompt 对比：V1/V2/V3 三版提示词的效果差异
├── structured_output.py    # 结构化输出：Pydantic + JSON Schema + 结果校验
├── funtion_calling.py      # Function Calling 练习：工具声明与调用
├── ai-sales-assistant/     # 子项目：销售线索分析 API 服务（FastAPI，详见其 README）
├── chat.py                 # 早期单文件调用示例
├── mutil_chat.py           # 早期多轮对话示例
├── text_statistics.py      # Python 最简单 NLP
├── logs/                   # 运行日志（不上传 GitHub）
├── .env                    # 密钥与模型配置（不上传 GitHub）
├── .gitignore              # Git 忽略规则
└── README.md               # 项目说明文档
```

## 依赖

```bash
pip install openai python-dotenv pydantic
```

当前使用版本：`openai 3.46.0`、`python-dotenv 1.2.4`、`pydantic 2.14.3`。

## 多模型聊天程序

### 配置

在 `.env` 中配置（`.env` 不入库）：

```text
LLM_API_KEY=...
LLM_BASE_URL=...

# 多模型：别名:模型ID，逗号分隔
LLM_MODELS=flash:qwen3.8-flash,strong:qwen-max
LLM_DEFAULT_MODEL=flash

LLM_TEMPERATURE=0.3
LLM_MAX_ROUNDS=10        # 每个会话最多保留的对话轮数
LOG_FILE=logs/chat.log
LOG_LEVEL=INFO
```

### 运行

在项目根目录执行（`app` 是包，用 `-m` 方式运行）：

```bash
python -m app.main
```

交互命令：

| 命令 | 作用 |
| --- | --- |
| `/models` | 查看已配置的模型 |
| `/model <别名>` | 切换当前会话使用的模型 |
| `/user <名字>` | 切换用户（各自独立的多轮上下文） |
| `/clear` | 清空当前会话历史 |
| `/history` | 查看当前会话轮数 |
| `/usage` | 查看各模型 token 用量 |
| `/exit` | 退出 |

### 测试

```bash
python -m unittest discover -s tests -t . -v
# 或者
python -m unittest tests.test_session -v
```

## Prompt 练习

### `prompt.py`：单次调用与结构化提取

单文件脚本，自行读取 `.env`，把一份售前沟通记录交给模型，要求输出行业、背景、痛点、潜在场景、部署要求、待确认问题、销售建议七个字段。

```bash
python prompt.py
```

要点：

- 提示词里明确「只能提取事实」「不确定填 null」，实测模型不会编造未提及的预算
- 要求纯文本输出、禁用 Markdown，避免终端里出现 `**` 和行尾空格
- 模型 ID 直接取 `LLM_MODEL`，换模型只需改 `.env` 或临时覆盖：
  `LLM_MODEL=qwen-max python prompt.py`

### `prompt_new.py`：三版提示词对比

同一个输入，分别用三版提示词调用，观察约束和 Few-shot 带来的差异：

| 版本 | 内容 | 实测结果 |
| --- | --- | --- |
| V1 | 只有角色和任务 | 输出自由发挥的 Markdown 长报告（约 700 行），出现推测性结论 |
| V2 | 加约束和输出字段 | 稳定输出 JSON（约 28 行），字段齐全，可解析 |
| V3 | V2 + 2 组 Few-shot | 字段风格收敛，条目更短更平，贴近示例的粒度 |

```bash
python prompt_new.py
```

Few-shot 示例用真实的 `user` / `assistant` 消息表达（而不是写进 system 提示），效果更稳定。

## 结构化输出

`structured_output.py` 的目标：让模型输出**直接变成可编程的 Python 对象**，而不是「一段看起来像 JSON 的文本」。

完整链路：

```
Pydantic 模型 → schema 拼进提示词 → json_object 强约束 → json.loads + model_validate → Python 对象
```

```bash
python structured_output.py
```

关键点：

- `response_format={"type": "json_object"}` 只保证「是合法 JSON」，**不保证符合你的字段结构**，所以必须把 `model_json_schema()` 拼进提示词
- `extra="forbid"` 让模型多塞的字段直接报错，而不是被静默丢弃
- `finish_reason == "length"` 说明输出被 `max_tokens` 截断，此时 JSON 必然残缺，要单独识别
- `EvidenceItem.evidence` 把「不许编造」从软约束变成可校验的结构要求，下游可据此过滤无依据的条目
- schema 本身约 2237 字符（≈1100 tokens），每次请求都会带上，属于固定成本

## Function Calling 练习

`funtion_calling.py` 演示工具调用的完整流程：声明 `tools` → 模型返回 `tool_calls` → 本地执行函数 → 把结果回传给模型生成最终回答。

```bash
python funtion_calling.py
```

## 学习笔记

### Prompt 设计

- 「角色 + 任务」只够得到一份看起来专业的文本，不可解析、不可对比
- 输出字段和格式约束才是决定可用性的关键
- Few-shot 真正教的是**粒度和措辞**，格式本身用 schema 约束更可靠
- 约束和 schema 必须对齐，否则模型只能把标签硬塞进字符串

### 结构化输出

- `json_object` 管语法，Pydantic 管结构，两者缺一不可
- Pydantic 在 LLM 场景承担四个角色：输出契约、运行时校验、schema 生成、序列化
- 它只校验结构，不校验语义（例如不会验证 evidence 是否真出现在原文里）
- 失败要能定位到层：截断 → 调大 max_tokens；字段不符 → 改 schema 或提示词；内容不可靠 → 加语义校验

## 子项目：AI Sales Assistant

`ai-sales-assistant/` 把结构化分析封装成可被其他系统调用的 HTTP API（FastAPI），
支持请求参数切换模型、耗时与 token 观测、有限次数重试，以及空输出/非法 JSON/校验失败的分类处理。

```bash
cd ai-sales-assistant
pip install -r requirements.txt
cp .env.example .env      # 填入 LLM_API_KEY 与 LLM_BASE_URL
uvicorn app.main:app --reload
# 打开 http://127.0.0.1:8000/docs
```

详细接口、错误码与评测结果见 `ai-sales-assistant/README.md` 和 `ai-sales-assistant/reports/week2_eval.md`。

## 后续计划

持续更新代码练习和 AI 应用项目。
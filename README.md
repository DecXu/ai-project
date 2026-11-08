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
├── .venv/             # Python 虚拟环境（不上传 GitHub）
├── app/               # 多模型聊天应用包
│   ├── config.py      # 配置：多模型、日志、对话参数
│   ├── llm_client.py  # LLM 调用封装：异常处理、日志、token 用量统计
│   ├── session.py     # 会话管理：多轮上下文、切换模型、清空会话
│   └── main.py        # 程序入口（命令行交互）
├── tests/             # 单元测试目录
│   └── test_session.py# 单元测试（不发起真实网络请求）
├── chat.py            # 早期单文件调用示例
├── mutil_chat.py      # 早期多轮对话示例
├── text_statistics.py # Python 最简单NLP
├── logs/              # 运行日志（不上传 GitHub）
├── .gitignore         # Git 忽略规则
└── README.md          # 项目说明文档
```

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

## 后续计划

持续更新代码练习和 AI 应用项目。
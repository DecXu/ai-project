# poly-llm-chat

一个命令行多模型聊天程序：基于 OpenAI 兼容接口（如 DashScope），支持**一套配置里切换多个模型**、多用户隔离的多轮上下文、会话清空、按模型统计 token 用量。

## 特性

- 多模型：用 `alias:model_id` 配置多个模型，运行时 `/model` 随时切换
- 多轮上下文：每个用户一段独立会话，自动裁剪只保留最近 N 轮
- 多用户：`/user` 切换用户，各自上下文隔离
- 用量统计：按别名统计请求次数与 token（prompt / completion / total）
- 健壮性：调用失败自动回滚本轮用户消息；兼容返回中不带 usage 的兼容层
- 日志：控制台 + 文件双输出

## 目录结构

```
poly-llm-chat/
├── app/
│   ├── config.py        # 配置加载与校验（.env → AppConfig）
│   ├── llm_client.py    # LLM 调用封装、异常收敛、用量统计
│   ├── session.py       # 会话/多用户管理、上下文裁剪、模型切换
│   └── main.py          # 命令行入口与交互命令
├── tests/
│   └── test_session.py  # 配置层 + 会话层单元测试（用假 client，不联网）
├── .env.example
└── README.md
```

## 安装

需要 Python 3.10+。依赖：`openai`、`python-dotenv`。

```bash
cd poly-llm-chat
pip install openai python-dotenv
```

## 配置

复制模板并填入你的密钥：

```bash
cp .env.example .env
```

关键项：

| 变量 | 说明 |
| --- | --- |
| `LLM_API_KEY` | 模型 API Key（必填） |
| `LLM_BASE_URL` | OpenAI 兼容接口地址（必填） |
| `LLM_MODELS` | 模型列表，格式 `别名:模型ID,别名:模型ID` |
| `LLM_DEFAULT_MODEL` | 默认模型别名，缺省取列表首个 |
| `LLM_TEMPERATURE` | 采样温度，默认 `0.3` |
| `LLM_MAX_ROUNDS` | 保留最近多少轮历史，默认 `10` |
| `LLM_SYSTEM_PROMPT` | 系统提示，缺省内置 |
| `LOG_FILE` / `LOG_LEVEL` | 日志文件与级别 |

## 运行

```bash
cd poly-llm-chat
python -m app.main
```

交互命令：

```
/help            显示帮助
/models          查看已配置的模型
/model <别名>     切换当前会话使用的模型
/user <名字>      切换用户（各自独立的多轮上下文）
/clear           清空当前会话历史
/history         查看当前会话的消息条数
/usage           查看各模型 token 用量
/exit            退出
```

## 测试

```bash
cd poly-llm-chat
python -m unittest discover -s tests -v
```

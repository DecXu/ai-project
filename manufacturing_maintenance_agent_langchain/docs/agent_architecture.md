# Agent 架构

请求从 FastAPI 进入 `run_turn`：加载 `session_id` 历史 → 创建安全上下文 → `create_agent` 循环调用模型与工具 → 收集工具证据 → 安全后处理 → 使用 `messages_to_dict` 持久化消息。

LangChain 负责 Agent graph、工具循环和消息对象；业务代码负责安全规则、RAG 适配和工单落库。

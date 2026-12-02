# Week 10 总结

本版本用于学习如何把一个原生 tool-calling Agent 迁移到 LangChain：

1. 用 `ChatOpenAI` 统一模型配置。
2. 用 `@tool` 和 docstring 声明工具。
3. 用 `create_agent` 替代手写 while 循环。
4. 用 `BaseMessage`、`messages_to_dict`、`messages_from_dict` 保存多轮会话。
5. 用 LCEL 构建独立问答链和结构化总结链。
6. 用 middleware 限制模型调用次数。
7. 保持安全策略和 RAG 边界在业务代码中，而不是交给模型自行保证。

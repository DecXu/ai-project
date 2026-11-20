# 原生 Agent 与 LangChain Agent 对比

## 对比维度

- 工具调用是否命中正确工具
- RAG 引用的文档与页码
- 安全提示（LOTO、SOP-M04）是否保留
- 多轮会话是否按 `session_id` 隔离
- 步数、延迟、token 使用量

## 运行方式

将相同问题分别交给两个实现，记录到 `native_results.csv` 与 `langchain_results.csv`，再比较上述指标。当前文件提供输出表头，避免把一次偶然的模型回答误当成固定基准。

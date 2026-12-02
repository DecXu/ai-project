# RAG 集成

LangChain Agent 的 `search_maintenance_docs` 工具调用 `RagClient`。RAG 客户端优先 HTTP 调用 RAG 2.0 `/rag/retrieve`，获得完整证据片段；`auto` 模式不可用时回退模拟语料。

RAG 只负责 embedding、Hybrid Search、Reranker 和证据返回，不负责最终回答生成。最终回答仍由 LangChain Agent 组织。

# LangChain 组件学习

## `@tool`

工具函数的 docstring 会成为工具描述，类型注解和 Pydantic 参数共同生成 schema。模型依赖这些描述决定是否调用工具。

## `create_agent`

`create_agent` 构建一个循环：模型返回普通文本时结束；模型返回 tool call 时执行工具，再把 `ToolMessage` 回传模型。

## LCEL

`chains.py` 展示 `ChatPromptTemplate | ChatOpenAI`。竖线表示 Runnable 组合，输入经过 prompt 格式化后传给模型。

## 结构化输出

`build_structured_model` 使用 `with_structured_output(..., method="json_schema")`。它适合后置抽取维修总结；不要把这个包装后的模型直接拿去承担工具 Agent 的全部职责。

## Middleware

`ModelCallLimitMiddleware` 限制模型调用次数，避免工具循环失控。

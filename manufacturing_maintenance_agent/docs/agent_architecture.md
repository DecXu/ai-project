# Agent 架构说明

## 分层

```
API 层 (app/api/agent.py)         HTTP 接口：run / tools / tickets
   │
Agent 编排层 (app/agent/)          controller 主循环 + state + prompts
   │
工具层 (app/tools/)                4 个工具 + registry（校验/分发）
   │
服务适配层 (app/services/)         llm_client（模型）+ rag_client（RAG 接入）
   │
数据/存储 (data, storage, safety)  设备台账 / 模拟语料 / SQLite / 安全规则
```

## 一次请求的处理流程

```
POST /api/agent/run {question}
  → AgentController.run(question)
     1) safety.build_safety_context(question)   # 注入 LOTO / 违规提醒
     2) 组装 messages: [system(+安全上下文), user]
     3) 循环 step=1..max_steps:
          response = llm_client.chat(messages, tools=TOOL_SPECS)
          if 无 tool_calls:
              answer = message.content; break
          messages.append(assistant 完整消息)
          for call in tool_calls:
              args = json.loads(call.arguments)
              result = registry.execute_tool(name, args)
              trace.append(...); collect_citations(result)
              messages.append({"role":"tool", call_id, content: json.dumps(result)})
     4) 超过 max_steps 仍未结束 → 兜底提示
     5) safety.apply_safety_policy(question, answer)   # 缺 LOTO 则补齐
  → AgentRunResponse{answer, citations, trace, steps_used, model, safety_notes, usage, latency_ms}
```

## 关键设计点

- **推理循环（ReAct 式）**：模型自选工具，工具结果以 `role=tool` 回填，直到不再请求工具才输出最终答案。
- **完整消息回填**：回填 assistant 消息必须整条 `model_dump`（含 `tool_calls`），否则下一轮会报
  `tool message must follow an assistant message with tool_calls`。
- **步数上限**：`AGENT_MAX_STEPS` 防止模型反复调工具停不下来，超限返回兜底话术。
- **证据收集（citations）**：从工具返回的 `results[]` 中抽取 `doc_id/page/equipment_id/doc_type/section/content/score/is_simulated`，去重后随响应返回，便于追溯与展示。
- **安全后处理**：即便模型漏提安全事项，也会在回答后追加 LOTO / 验收提示。
- **可注入**：`AgentController(settings, llm_client, executor, tool_specs)` 全部可注入，测试时用假 LLM 离线验证循环。

## 状态对象

- `AgentState`：`messages / trace / citations / safety_notes / steps_used`。
- `AgentResult`：在 state 基础上附加 `answer / model_alias / model / usage / latency_ms`，并提供 `to_response_dict()`。

## 与 RAG 项目的关系

`services/rag_client.py` 负责把 `manufacturing_RAG_assistant_2.0` 的 retrieval 能力（Hybrid Search + Reranker）适配成本项目工具可直接调用的检索接口，详见 `docs/tool_design.md`。

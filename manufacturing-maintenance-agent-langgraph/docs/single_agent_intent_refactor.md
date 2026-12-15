# 重构说明：从"进门预判意图"到"单 Agent 端到端决策"

本文记录一次架构重构：**去掉进图前的意图预览，把意图判定完全交给 LLM（单 Agent 节点）**，一次调用即可决定"咨询直接答 / 建单转审批"。安全拦截保持不变（确定性硬闸）。

## 一、重构前的问题

旧流程在 `run_entry` 里做了两件与意图相关的事：

1. **进门预览意图**（`_preview_intent` → `nodes.classify_intent`，确定性关键词规则）；
2. **进门按意图分流**：咨询复用 `session` thread，工单用独立 `task-xxxx` thread，**`request_intake` 再判一次意图驱动 `route_entry`**。

由此带来三处耦合/缺陷：

- **预览是被逼出来的**：`thread_id`（Checkpointer 的现场地址）必须在 `graph.invoke` 之前定死，而选 thread 又依赖"是不是工单"，但真正的意图判定在图里。于是只能在图外先跑一遍规则——这就是预览存在的唯一理由。**thread 归属依赖意图 → 意图必须提前 → 被迫预览**，三者是一条链。
- **确定性规则易误判**：如"帮我登记一下，安排维修"不含"工单"等词，会被判成咨询，进不了审批。
- **混合意图要绕**：靠 `ticket_requested` / `wants_guidance` + `route_final` 额外判断"答完是否还要建单"，逻辑分散（这些旧字段/路由已在重构中移除，此处仅记录问题来源）。

## 二、重构目标

1. 进门前**不再预览意图**；
2. 意图由 **LLM 判断**，且"咨询给建议 / 建单建单"**一步到位**，不分两步；
3. **安全拦截**保持确定性，不交给模型。

## 三、重构后的设计

### 1. 单 Agent 决策（意图 = 输出形态）

`agent` 节点绑定只读检索工具 + 建单意图信号工具 `request_maintenance_ticket`。System Prompt 规定两条互斥出口：

- 咨询 → 直接输出维修建议（含 LOTO），结束；
- 建单 → 调用 `request_maintenance_ticket`（不直接建单），转审批。

于是意图就体现在**模型输出的形态**里：**调用了建单工具 = 工单；只给文本 = 咨询**。不再需要任何前置意图分类。

### 2. 连续性 / 现场地址彻底分离（去掉预览的关键）

不再"复用 session thread 攒历史"。两类职责各归其位：

- **现场地址 = thread_id**：每次 `run_entry` 都生成**独立的新 thread**（`task-xxxx`），Checkpointer 只用它保存"这一次执行"的存档与暂停/恢复点，**绝不跨请求复用**。选 thread 不再依赖任何意图或现场状态——预览存在的理由消失了，也不会有"暂停态污染下一次请求"。
- **对话连续性 = session 记忆**：新增 `SessionMemoryService`，按 `session_id` 维护一条问答 transcript。进门时 `_build_messages` 把历史显式拼进输入，结束 `append_turn` 回写。多轮记忆来自**显式搬运的历史**，而非 thread 复用。
- transcript 只存 user/assistant 文本（不含工具调用），回放不会有悬空 `tool_calls`；system 提示每轮现建，带本轮安全上下文。

### 3. 图结构简化（路由分两段：收集/收尾 + 是否审批）

```
START → safety_gate → route_after_safety
   ├─ 危险 → safe_response → END
   └─ 其余 → agent → route_after_agent
         ├─ 还有只读工具 → tool_node → agent（循环）
         └─ 收尾 → verify_answer（引用/安全兜底）
                    └─ route_after_verify
                         ├─ 本轮出现过信号 → apply_ticket_signal → retrieve…（审批）
                         └─ 无信号        → END
```

- 删除 `route_entry` / `route_final`；
- 业务分流拆为两段：`route_after_agent`（继续收集 / 收尾）与 `route_after_verify`（收尾后是否转审批）——保证"咨询建议（含引用/LOTO）在审批前先产出"；
- `request_intake` 已移除：设备号/故障码在入口 `run_entry` 抽取后注入 `inputs`，图从 `START` 直接进入 `safety_gate`。

### 4. 安全仍是确定性硬闸

`safety_gate` 用关键词/规则拦截危险表述，命中直接 `safe_response`，**绝不交给模型**。危险请求根本进不了 Agent。这是不随意图判定方式改变的红线。

## 四、关键改动清单

| 文件 | 改动 |
|---|---|
| `app/graph/maintenance_graph.py` | 删除 `_preview_intent`；每次请求独立 `thread_id`（不再依赖意图/暂停态）；连续性由 `SessionMemoryService` 显式搬运 transcript；`kind` 改为 invoke 之后按真实结果回填 |
| `app/services/memory_service.py` | 新增：按 `session_id` 维护问答 transcript（`session_memory` 表），进门拼进输入、结束回写 |
| `app/graph/nodes.py` | 移除 `request_intake`（改由入口抽取设备号/故障码）与 `classify_intent`/`ask_clarification`；`safety_gate` 命中即写 `intent=dangerous`；`verify_answer` 取本轮末段有文本的 AI 消息为答案（含"建议+信号"同消息）、引用只统计**本轮**（最后一条人类消息之后，避免多轮串味）、有建议文本时套 LOTO 兜底、意图兜底（本轮有信号→`ticket_request`，否则 `consultation`）；`apply_ticket_signal` 只并入信号参数（`intent` 由 verify 写入并驱动路由，节点不再重复写；答案/引用也已由 verify 就绪）；System Prompt 改为"二选一出口" |
| `app/graph/routers.py` | 删除 `route_entry` / `route_final`；新增 `route_after_safety`；`route_after_agent` 负责"继续收集 / 收尾"，新增 `route_after_verify` 负责"收尾后是否转审批"（保证咨询建议在审批前先产出） |
| `app/graph/builder.py` | 重构图：START→safety_gate→agent；`verify_answer` 直接到 END |
| `app/graph/state.py` | 更新文档说明（意图在运行期由节点写入） |
| `tests/*` | 适配新语义：建单类用例用假模型模拟一次建单信号工具调用；移除 `route_entry`/`route_final` 用例；新增 `route_after_safety` 用例 |

## 五、行为变化与取舍

- **建单一律经 Agent**：纯工单请求现在也要经过一次模型调用（由模型调用建单信号工具）。好处是意图判定更贴合上下文；代价是比"关键词直判"多一次 LLM 调用。
- **连续性 / 现场地址彻底分离**：每次请求都开**独立 thread**（`task-xxxx`），只用它保存/暂停/恢复"这一次执行"；多轮对话记忆改由 `SessionMemoryService` 按 `session_id` 维护一条问答 transcript，进门显式拼进输入、结束回写。于是：
  - thread 绝不复用 → 不存在"暂停态污染下一次请求"，也不需要为选 thread 预览意图；
  - 多轮记忆来自显式搬运的历史，而非 thread 复用；
  - transcript 只存问/答文本，不含工具调用，回放不会有悬空 `tool_calls`；system 提示每轮现建（含本轮安全上下文）。
- **安全不变**：危险词拦截仍在前置节点确定性完成，模型无法绕过。

## 六、验证

```bash
cd manufacturing-maintenance-agent-langgraph
python3.11 -m pytest tests -q
# 38 passed
```

覆盖：咨询工具循环、危险拒绝（且不触发模型调用）、澄清由 Agent 处理、纯工单/混合意图暂停与恢复、建单信号携带设备号、**thread 不复用但历史连续的职责分离**、多轮临时状态隔离、审批幂等与可重入恢复。

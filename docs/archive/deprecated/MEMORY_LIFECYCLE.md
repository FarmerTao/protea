# Memory lifecycle

一个服务、两个客户端适配器。客户端共享同一份存储与身份体系；skill 只经 cluster / Dream 两条学习路径发布：

```
                     protein_memory 服务
                （唯一存储、唯一索引、唯一治理）
                    ▲                     ▲
                    │ HTTP                │ HTTP / stdio
                    │                     │
             HarnessBackend              MCP server
       自动 recall/store，零 agent 工具    4–5 个只读/咨询工具
                    ▲                     ▲
              AgentLoop              外部 agent（Claude Code 等）
```

| 路径 | 谁触发 | 能否写科学证据 | 工具 |
|---|---|---|---|
| Harness 自动路径 | 宿主（`AgentLoop` / orchestrator） | ✅ 受信 | **零** |
| MCP 外部路径 | 外部模型 | ❌ 绝不 | 4–5 个只读/咨询 |
| 运维 CLI | 操作者 | ✅ 受信 | 无（命令行 JSON） |

## 1. Harness 自动路径（零工具）

`protein_memory.adapters.harness.HarnessBackend` 只暴露 `MemoryBackend`
五方法，不注册任何 `memory_*` 工具：

```python
class HarnessBackend:
    owns_profile = False
    agent_track = True

    async def start(self): ...
    async def stop(self): ...
    async def recall(self, query, *, user_id=None, agent_id=None, top_k=5): ...
    async def store(self, session_id, messages, *, metadata=None) -> bool: ...
    async def feedback(self, signals): ...
```

内部钩子（直接调用，不是工具）：`recall_scoped`、`consult`、`observe`、
`record_cycle`、`record_task_completion`、`checkpoint`、`context`、
`trial_context`、`dream_proposal`、`status`、`maintain`、`export_skill`。

关键约束：

* `recall(user_id=...)` 仅委托配置的 conversation backend；缺少该 backend 时返回
  `[]`，**绝不静默改查 agent 记忆**。用户消息无法投递时 `store` 返回失败。
* `recall(agent_id=...)` 与 `recall_scoped(...)` 都读取配置 agent 的统一 case/skill 集合。
* `store` 身份由构造函数固定；不同 `app_id`/`project_id` 的 metadata 被拒绝，不能切换 agent。
* case 的蛋白设计属性由结构化字段识别，不会自动写入另一个 `protein-design` agent。

## 2. MCP 外部路径（只读/咨询）

工具契约唯一来源：`src/protein_memory/mcp/spec.py`。两个 MCP 宿主都从它生成
工具，不允许各写一份。

| Profile | 工具 |
|---|---|
| `core` | status、search、get、recommendations |
| `standard`（默认） | core + export_skill |
| `admin` | standard + distillation status/skills |

身份由进程环境绑定（`PROTEIN_BASE_URL` / `PROTEIN_SCOPE` / `PROTEIN_APP_ID` /
`PROTEIN_AGENT_ID`），**不是工具参数**。`user_id`、`agent_id`、`app_id`、
`project_id`、`scope` 等一律拒绝。

MCP 不暴露 `remember` / `evolve` / `observe` / `manage` / `checkpoint` /
`context` / `sync` / `maintain`。详见 [docs/mcp.md](docs/mcp.md)。

只有 `protein_get_recommendations` 与 `protein_export_skill` 标注为非只读：
它们可能触发 consolidation 并写下 consultation 回执。

## 3. 生命周期步骤

| 步骤 | 触发方 | 落点 |
|---|---|---|
| `observe` / `record_cycle` | Harness | `memories` + `pm_designs` + `design_provenance` |
| `consolidate` | observe 内部自动，或 `retry_pending` 显式重试 | `pm_evolution` / `pm_policy` / `pm_links` / `pm_audit` |
| `consult` | Harness `DesignMemory` 或 MCP（只读咨询） | `pm_consults`（回执） |
| `feedback` | Harness（`protein_memory_feedback_v1`） | `pm_adherence` |
| `cluster` / `dream` | 服务离线 worker | 两条学习队列、发布历史、`agents/<agent>/skills/` |
| `checkpoint` / `context` | Harness 在 compaction 前/后 | `pm_checkpoints` |

注意：`observe` 会同步刷新 target-local lesson，因此**不需要**"每 10–20 次手动
consolidate"。手动 `consolidate(retry_pending=true)` 的用途是：新证据出现后，
重新评估裁决器之前 hold 的决策。

## 4. 学习依赖 Laya

lesson 派生、cluster 归组与 `consult` 的适用性判定依赖本地 Laya 服务。
PROTEA 已关闭在线自动 skill 派生与手动 skill 发布；skill 只由 cluster / Dream 生成。
cluster 使用 EverOS 配置的 text embedding，生物 case 先做 Foldseek-interface / MMseqs2
门槛检查；Dream 仍是独立路径，数值轨迹必须有真实历史回放证据。

- `status().learning_degraded == true`：Laya 不可用（探活失败）。此时只记录、
  不派生 lesson。
- `status().judgment_health` 给出探活状态、fallback 类型与错误码。
- 证据充分性判定按批发送（每批 ≤20KB），避免超过裁决器的 24KB 状态预算；多批
  必须**全体一致**才 promote，否则 hold。这既解决了预算问题，也没有把判定退化成
  多数投票。

## 5. 身份与分区

```text
namespace: ["protea", <project>, <configured-agent>]
protea/<project>/
  users/<user>/...                         # 原生用户记忆
  agents/<configured-agent>/.cases/...     # 通用和蛋白设计 case 共存
  agents/<configured-agent>/skills/...     # cluster / Dream 发布
  runs/<configured-agent>/<task>/...
```

- `default` 是未配置时的默认 agent；`protein-design` 仍可显式配置，不再由领域自动选取；
- case 内容决定 `case_kind`，不改变所有权；不同 agent 的数据不会自动共享或迁移；
- `source` 只记录宿主来源；身份由服务端配置绑定，模型无法选择。

## 6. 相关文档

- [docs/mcp.md](docs/mcp.md) — 外部 MCP 契约、profile、transport、身份
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — 模块与存储布局
- [docs/agent_case_discriminative.md](docs/agent_case_discriminative.md) — 双路径实现、兼容与验证边界

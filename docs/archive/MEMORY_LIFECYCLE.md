# Memory Lifecycle（Tool-Native 方案）

本文档是记忆生命周期的**唯一**权威说明，取代旧的
`TOOL_NATIVE_LIFECYCLE.md`、`IMPLEMENTATION_SUMMARY.md`、`QUICKSTART.md` 和
`INTEGRATION_GUIDE.md`。文中示例均已在本仓库测试双端上实际跑通。

## 一、设计原则

记忆的所有操作都通过 **Agent 工具接口** 完成，Agent 是主动决策方，后端只做透明
执行、不做暗中自动化：

```
Agent (LLM)
  └─ 调用 memory_* 工具
       └─ AgentTools 分发
            └─ EverOSMemory / Evolution / Governance
```

- 工具描述引导 Agent，但不强制行为。
- `status()` 提供可观测性（观察数、技能数、consolidation 建议、`learning_degraded`）。
- 所有判断（Laya）都是**建议性**的：`advisory_only`，绝不自动把"预测分"当"生物成功"。

## 二、核心操作

| 工具 | 动作 | 语义 |
|------|------|------|
| `memory_evolve(action="observe")` | 记录一次完成的实验 | 建立 parent-child 对比链，**并立即刷新 target-local lesson** |
| `memory_evolve(action="consolidate")` | 重新评估 | `retry_pending=true` 时重新评估 Laya 之前 hold 的决策 |
| `memory_consult` | 咨询 | 返回 `items`（建议列表），`advisory_only=true` |
| `memory_evolve(action="feedback")` | 反馈 | 登记 follow / override / unused |
| `memory_evolve(action="validate")` | 验证技能 | 独立运行证据，发布需 ≥3 次独立成功 |
| `memory_status` | 状态 | `lifecycle_stats` + `learning_degraded` |

### 关键行为（务必理解）

1. **observe 会自动刷新 lesson**。`observe()` 内部会调用 `consolidate()`，因此不需要
   "每 10–20 次手动 consolidate"。手动 `consolidate(retry_pending=true)` 的用途是：
   当新证据出现后，重新评估 Laya 之前判定为 `hold`（pending）的决策。
2. **consult 返回的是 `items`，不是 `recommendations`**。每条 item 含 `id`、
   `direction`、`net`、`applicability` 等字段。
3. **`evaluation` 必须恰好包含 7 个键**（见下），`observe` 会严格校验。
4. **`parent_id` 是证据 ID，不是 run_id**。根观察的返回值 `record["id"]` 才是子观察
   该填的 `parent_id`。
5. **`intervention` 必须是受控词表**，例如 `adjust_loop`（`mutate_cdr` 不在词表内）。

## 三、可运行示例

```python
from protein_memory import MemoryStore

store = MemoryStore("storage/example.sqlite3", scope="example", base_url="http://127.0.0.1:18792")

EVAL = {
    "provenance": "evaluator:v1",
    "metric": "objective",
    "direction": "lower",
    "min_delta": 0.01,
    "pose_max": 2.0,
    "basis": "predicted",
    "settings": {"seeds": [1, 2, 3], "aggregation": "mean"},
}
CONDITIONS = {"binder_type": "nanobody", "target_chain": "A"}

# 根观察：experiment_group 必填，无 parent_id
root = store.evolve(
    "observe",
    run_id="cycle_1",
    target="IL1B",
    experiment_group="exp_IL1B",
    conditions=CONDITIONS,
    evaluation=EVAL,
    scores={"objective": 5.0},
    intervention="adjust_loop",
    single_change=True,
    procedure=["inverse_folding", "alphafold_prediction"],
)["record"]["id"]

# 子观察：parent_id 填根观察的证据 ID，experiment_group 由父级继承
store.evolve(
    "observe",
    run_id="cycle_2",
    target="IL1B",
    parent_id=root,
    conditions=CONDITIONS,
    evaluation=EVAL,
    scores={"objective": 4.7},
    intervention="adjust_loop",
    single_change=True,
    irmsd_to_parent=1.2,
    procedure=["inverse_folding", "alphafold_prediction", "rosetta_relax"],
)

# 咨询：返回 items，advisory_only
advice = store.consult(
    target="IL1B",
    conditions=CONDITIONS,
    intervention="adjust_loop",
    evaluation=EVAL,
)
print(advice["evidence_status"])      # "unknown" 直到有足够可比证据
for item in advice["items"]:
    print(item["id"], item["direction"], item["net"])

# 状态：观察学习进度与 Laya 可用性
status = store.status()
print(status["learning_degraded"])    # False 表示已配置 Laya
print(status["lifecycle_stats"])      # observations_recorded / skills_available / last_consolidation ...
```

`status()` 返回的关键字段：

- `learning_degraded`：Laya 未配置时为 `true`，此时只记录、不派生 lesson。
- `learning_provider`：`"laya"` 或 `"rules"`。
- `lifecycle_stats.observations_recorded` / `lessons_extracted` / `skills_available`。
- `lifecycle_stats.last_consolidation`：最近一次 consolidate 的审计时间（非空）。
- `lifecycle_stats.consolidation_recommended` 及对应 `recommendation`。

## 四、学习依赖 Laya（重要）

lesson / skill 的派生（`consolidate` 中的充分性判定、`consult` 中的适用性判定）依赖
**本地 Laya 裁决服务**。判裁决器不可用时，`judge()` 降级为 `provider="rules"`，
`consolidate` 会安全地把决策保持为 `pending`——即"只记录、不学习"。

- `status().learning_degraded == true` 表示 Laya **未配置**（`base_url` 与 `transport`
  均为空），此时必然无法派生 lesson。
- Laya **配置了但暂时不可达**时，每次 `judge()` 的结果里 `provider="rules"` 并带
  `fallback` 原因（`OSError` / `HTTPError` / `not_configured`），决策保持 `hold`，
  可从审计日志（`pm_audit`）和 `consolidate()`/`consult()` 返回的 `judgment` 里看到。
  `learning_degraded` 是静态配置判断，不做每次 `status()` 的存活探测。

## 五、集成方式

只需把下面的生命周期指导加入 protein design agent 的 system prompt，工具描述
（`memory_evolve` / `memory_status` / `memory_consult` 等）已经内置在 `AgentTools` 中：

```text
MEMORY LIFECYCLE:
- After evaluating candidates each cycle, call memory_evolve(action="observe", ...)
  and ALWAYS include parent_id (the previous best's evidence id) to build comparison chains.
- observe already refreshes lessons automatically; no need to consolidate by hand.
- If you later collect more evidence, call memory_evolve(action="consolidate", data={"retry_pending": true})
  to re-evaluate decisions the judge previously held.
- Before a design decision, call memory_consult(target=..., conditions=..., intervention=..., evaluation=...)
  and read the returned items as advisory-only.
- Report whether advice helped via memory_evolve(action="feedback", ...).
- Check memory_status periodically to monitor learning progress and learning_degraded.
```

周期性提醒（可选）可在编排层根据 `status()["lifecycle_stats"]` 自行注入一条 system
message，本项目不再维护独立的 patch/manager 组件。

## 六、验证

以下断言在本仓库测试双端上跑通（见 `tests/test_evolution.py`）：

- 7 键 `evaluation` 的 observe 正常写入；
- `parent_id` 为证据 ID 时构建对比链；
- `consult` 返回 `items` 且 `advisory_only == true`；
- `status()["learning_degraded"]` 与 Laya 配置一致；
- `status()["lifecycle_stats"]["last_consolidation"]` 非空（consolidate 写入审计）。

全量回归（2026-10-18）：`610 passed, 6 skipped, 15 subtests passed`；6 个失败仅出现在
`test_comparative_dream.py` / `test_contrastive_dream.py`，原因是本环境缺少可选依赖
`scipy`，与本次改动无关。

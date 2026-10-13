# 五层 Memory 0.3 使用说明

EverOS 仍是生产文本检索和经历提炼引擎。新增的是同一证据附件库中的状态、来源关系、技能试验、任务检查点与审计表，不另建文本检索引擎，也不引入后台模型服务。

Python 下 `memory` 按 README 创建；CLI 参数为 stdin JSON。MCP 的 `memory_manage` 使用 `{ "action": "...", "data": { ... } }`，CLI/Python manage 的 action 与其余字段平铺。Pi 扩展的 operation 与 CLI 相同。

## 1. 工作记忆：压缩前保存，恢复时限量读取

```python
memory.checkpoint("campaign-1", {
    "goal": "Compare candidate binders for T-A",
    "constraints": ["Compare only BLI evidence", "Do not treat prediction as experiment"],
    "progress": "Expression assay completed",
    "next_step": "Review binding evidence",
    "evidence_ids": [record["id"]],
}, expected_revision=0)  # 更新时用上次读取的 revision

state = memory.checkpoint("campaign-1")
context_json = memory.context(
    "binder expression", task_id="campaign-1", max_bytes=8000,
    target="T-A", conditions={"assay": "BLI"},
)
```

`context` 返回 JSON 字符串，其 UTF-8 编码不超过 max_bytes；不宣称这是精确 tokenizer token 数。保留整个任务检查点，装不下直接报错，避免静默丢失关键约束。记忆放不下会计入 omitted，可通过 get 展开。检查点内证据会标明当前状态，已撤回证据仍可用于理解历史，但不能当作当前支持依据。

宿主应在压缩/交接前调用 checkpoint，在开始或恢复任务时调用 context。MCP/CLI/Pi 工具已提供这些入口；本版不劫持 Codex/Claude/Pi 的内部压缩流程，也没有自动摘要器。未注册自动宿主钩子，不能宣称所有客户端已自动保存进度。

## 2. 情景记忆：记录真实结果

```python
record = memory.remember(
    "Binder B1 showed binding under this BLI assay.", target="T-A",
    conditions={"assay": "BLI"},
    outcome={"status": "measured_positive", "evidence_type": "measured"},
    sources=["run-1/result.json"],
)
```

不要把表达失败写成结合阴性。大型工具产物以文件引用保存，完整设计 case 可存 metadata。原文保持不变；更正另写记录，再建立关系。发送和抽取仍有耗时，submitted 不等于 indexed。

## 3. 语义记忆：有条件、有来源的事实

```python
fact = memory.manage("fact", entity="B1", relation="binds", value=True,
    basis="measured", unit="", target="T-A", conditions={"assay":"BLI"},
    source_ids=[record["id"]])
```

必须显式提供 entity/relation/value/basis/unit/target/conditions/source_ids。
来源须为同一项目下的有效证据，target 和事实 conditions 必须与来源一致；basis 必须匹配来源的 outcome.evidence_type（measured/predicted/reported）或来源事实的 basis。不能从预测来源创建 measured 事实，也不能省略 assay 以暗示泛化。

事实身份是 target + conditions + entity + relation + basis + unit。同一身份的值不同，所有相关事实标记 **conflict**，带 conflict_ids 返回；这是“需要复核的潜在冲突”，不是自动裁决两次测量是否统计不一致。不同单位暂不自动换算，不同实体别名不自动合并。

Agent 显式提出事实，系统验证结构和来源状态；本版不自动证明文本证据真的蕴含该结论。事实与方法也发送给 EverOS 供检索，远端尚未抽取时可用已知 ID 的 get 审计，不降级到本地文本搜索。

## 4. 程序记忆：候选、验证、发布、回滚

```python
skill = memory.manage("propose_skill", name="screen-binder", version=1,
    steps=["Check assay", "Run the specified evaluation"],
    preconditions={"assay":"BLI"}, success_criteria="Held-out BLI check passed",
    failure_modes=["Assay mismatch"], target="T-A", source_ids=[record["id"]])

# 每次实际执行后记录真实结果；不可复制同一 run 来凑次数。
run = memory.remember("Run r1 passed the declared check", target="T-A",
    conditions={"assay":"BLI"}, outcome={
        "run_id":"r1", "skill_name":"screen-binder", "skill_version":1,
        "success_criteria":"Held-out BLI check passed", "status":"passed",
    }, sources=["run-r1/result.json"])
memory.manage("validate_skill", memory_id=skill["id"], evidence_id=run["id"], success=True)
# 至少三个不同 run，且该版本无失败记录后：
memory.manage("publish_skill", memory_id=skill["id"], reason="Declared checks passed")
```

必须准确绑定技能名、版本和成功标准；同一 run 不重复计数。`failed/failure` 记录对应 success=False，`success/passed` 对应 True；失败会使已发布方法退回 candidate，当前保守策略要求失败后修订新版本再验证。

发布新版本使相同 name/target/preconditions 的已发布旧版变为 superseded。回滚用 `rollback_skill(memory_id=旧ID, reason=...)`；旧版来源必须仍有效且验证门槛仍通过。回滚不能复活撤回或失效的证据。

执行方法时，recall/context 必须提供匹配的 target 与 preconditions，否则不返回该受管方法。保留原生旧 skill 的审计读取能力，但它不是已验证方法；原生 source_case_ids 中已知的失效来源会阻止返回，未知来源标记 unverified，context 和 Harness 不自动采用它。

三次成功是可审计的工程门槛，不是跨靶点科学证明。独立目标/序列簇、实验标签、成本与准确性评价仍需实际任务提供。评分器改进可以复用这个版本流程，但系统不会自动训练、校准或证明 AF3 分数改进。

## 5. 遗忘：改变使用资格，保留证据

```python
memory.manage("policy", memory_id=record["id"],
    expires_at="2026-12-31T00:00:00Z", pinned=False, reason="Revalidate this context later")
memory.manage("archive", memory_id=record["id"], reason="Campaign closed")
memory.manage("restore", memory_id=record["id"], reason="Reopen campaign")
# expires_at=None 可显式取消 TTL；pin 不复活已撤回记录。
memory.manage("retract", memory_id=record["id"], reason="Sample identity was wrong")
# 或对已独立建立的新记录：supersede(memory_id=旧ID, replacement_id=新ID, reason=...)
audit = memory.manage("audit", memory_id=record["id"])
maintenance = memory.maintain()
```

- 默认无 TTL，科研证据永久留档；只对明确设置的条目执行过期。固定保留 pin 只阻止 TTL，不覆盖撤回/更正。
- archive 可恢复；restore 不清除过期时间，需显式续期。retract 不可通过 archive/restore 绕过，修正须另写新证据。
- supersede 要求匹配 target/conditions/事实身份，禁止用依赖旧证据的结论替代其自身来源。技能版本使用专门的 publish/rollback。
- 默认召回排除 candidate、expired、archived、retracted、superseded、blocked；conflict 会明确标记，而不会静默挑一个当真。
- 依赖传播覆盖受管事实/方法、映射的远端 episode/case、缓存快照状态、ESM/Foldseek 候选。原文 get 始终保留并附当前治理状态。
- 维护在 recall/context 时执行；到期资格读取时立即生效，不依赖 sweep。空闲时没有内置守护进程。可由部署方定时执行 `python -m protein_memory maintain`（环境变量同 README，无需 stdin）；`maintain` 幂等并记录维护审计。

## 已知边界

旧 EverOS 记录未关联本地来源时不能追溯完整失效关系：raw recall/get 标记 unverified，context 排除它们。本适配层不会修改服务器原数据库；绕过适配层直接查询 EverOS 不受此处治理保护。

事实和方法的提案/验证由调用者明确提供，不是自动发现科学真理。当前治理快照扫描本项目证据，面向小型研究项目；未通过 10K 条目负载或多主机并发性能验收。文本仍受 EverOS 候选池上限影响。科学评价与研究者判断不可由记忆状态代替。

## 复现验收

```bash
uv run python benchmarks/five_layers.py --output benchmark-results/five-layers
# 真实 EverOS，隔离合成项目；会写入并撤回测试证据：
PROTEIN_MEMORY_LIVE_URL=http://127.0.1.1:18791 \
PROTEIN_MEMORY_LIVE_OUTPUT=benchmark-results/five-layer-live \
uv run pytest tests/test_live_everos.py -q
```

第一个脚本使用明确的 HTTP 替身，报告软件行为；第二个实际调用 EverOS。两者均不代表蛋白设计效果提升。

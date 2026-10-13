# 构建记录
EFFORT=balanced; ASK=never; assurance=draft。

| Rung | Feature | Acceptance check | Tier | Status |
|---|---|---|---|---|
| F0 | 真实schema入口到工程artifact | python -m benchmarks.agent_policy_memory.checks spine | MUST | passed |
| F1 | 原生概率选择与约束 | python -m benchmarks.agent_policy_memory.checks selector | MUST | passed |
| F2 | 事实、可选策略、预算与检索参考 | python -m benchmarks.agent_policy_memory.checks controller | MUST | passed |
| F3 | 冻结9轨迹/护栏 | python -m benchmarks.agent_policy_memory.checks registration | MUST | passed |
| F4 | 真实工程pair/Laya/Dream和启动核验 | python -m benchmarks.agent_policy_memory.witness --check | MUST | passed |

## Run record
每层修复最多5次；全部已通过检查积累运行。
## Deferred
跨靶点普适验证与生物实验：本次仅方法探索。
## Blockers
无。现有源码无Git HEAD，不初始化、不创建包含无关文件的提交；记录文件清单。

F0: remote05 existing runtime, exit0, schema_smoke.json exists, fix attempts0. No Git commit: unborn repository.

F1: cumulative checks exit0; fixtures exercise native chain order B,A and fixed/rare positions; fix attempts0.

F2 cumulative checks exit0, fix attempts0; failed rsync was transport/sandbox, reran same upload with escalation; no scientific provider calls.

F3: cumulative registration check exit0, nine legal parameter combinations accepted and altered budgets/seeds rejected; fixes0.

F4 attempt1: 1backbone/2MPNN/2refold真实完成；非零真实tensor/probability变化，序列相同。首次真实Dream action=hold，但未知pair ID导致校验失败；工程原件封存。修复计数1，无重跑fold；新增Dream-only复演使用相同证据与续接预算。

F4 fix2: Dream-only复演漏设Node路径，provider no_node导致失败；该attempt保留，无新增模型成功响应/折叠。下一attempt显式设置既有路径，续接调用并保守扣减8000（不假设0 token）。

Phase4 round1: gaps, undeclared3/semantic2/stale2；代码修复全部明确，第二轮复核待回。文档CPU复演exit0且无偏差。

F4 fix3: Dream-only a2真实响应达到8000 output cap，被记录截断并停止，无隐式加长/新fold。第二轮复核发现纠正字段锁定范围不足及跨attempt重新推理；已改成全部科学字段不可变与封存hold的格式修复。复核预算2/2用尽，此后修复由执行者验证，保持same-family/provisional。

F4 passed: witness --check exit0。最终selector实际重算一致，非零tensor6/最大概率变化0.3286339342594147；2refold completed；same sequence，admission均失败。Laya真实完成，Dream原始hold经科学字段锁定的ID纠正完成；0candidate，真实候选链尚未验证。总工程新增refold2，不导入科学。工程fix attempts3/5，最新pipeline全部检查通过。
Final fresh agent doc replay: single verbatim CPU command exit0, no divergences. Independent sweep final verdict remains gaps（2失配），post-sweep executor fixes/tests已记录，非独立清白结论。无live stubs。

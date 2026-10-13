# Dream 经历组织修复与验证

2026-10-01。正式代码已修改到八号机 `/data/tyy/dev/protein_memory`。本轮没有启动新 Fold 实验、重启运行服务或发布 Skill。旧实验结果不改写，旧终态完整审计仍需单独收尾。

## 修改

1. 保存 Agent 当时的假设、预期和策略，连接实际父子操作、分数及质量准入。假设是 Agent 陈述，不是机制事实。原文保留，判断视图截断明确标注 excerpt。
2. experience_packets 将直接父子、同父本、同位置对比放入最多两事实小包，避免成功/反例被机械分块拆开。重叠事实不是独立支持。
3. Laya 分组需与组内成员逐项一致，停止相邻案例的传递合并。未分组案例后续仍可比较，不强制归组。判断成本可能增加，须实测。
4. 分开经历审查与技能发布，记录 review 事件类型；调用失败仍报错误。父本标识改为稳定完整序列哈希。
5. 最早第10步在线审查，取消检查点无条件审查；保留停滞、新证据和次数限制。质量/门槛拒绝的低分不重置停滞；最终离线收尾保留。
6. Skill 仍由 Laya 判断、Agent 自由拒绝；不强制生成或覆盖动作。目前仍是单点突变适配，未实现 diffusion 执行器。

## 验证与限制

- 最终全仓402 passed、2 skipped、9 subtests passed；1条既有FastAPI/httpx弃用警告。
- 最终重点回归39 passed，本次新增6个轨迹回归用例；Ruff通过。
- 第一轮12次、最终15次真实Laya调用全部provider=laya/context_complete，最高1693输入tokens。两个探针结果分别保留。
- 最终四案例全部unassigned，review仍hold。接口成功不等于判断正确，没有证据证明本次修改改善了判断准确率或设计结果。
- 探针只重放已完成经历，不写实验scope、不发布技能、0新增Fold。发布/适用性诊断候选不能算实际技能收益。

## 后续

先用独立标注经历集验证判断，再开展固定历史和预算的设计任务。benchmark草案位于主仓库docs/benchmark-20261001/BENCHMARK-DESIGN.md，本地artifacts/protein-memory-benchmark-20261001/BENCHMARK-DESIGN.md。尚未登记或启动批次。

本地最终源码快照final-sources.tar、manifest.json、final.diff保存了实际版本。测试是工程证据，不是科学收益。

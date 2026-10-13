# Pipeline Summary

**Problem**：蛋白设计的昂贵编辑评估如何帮助新父本，避免只重放旧序列。
**Final Method Thesis**：把真实父子编辑与背景差异/相关失败整理成不绑定坐标、可被Agent拒绝的编辑程序记忆。
**Final Verdict**：REVISE（设计基本闭合，实证/贡献待验证）
**Date**：2026-09-29

## Deliverables
FINAL_PROPOSAL.md、REVIEW_SUMMARY.md、REFINEMENT_REPORT.md、EXPERIMENT_PLAN.md、EXPERIMENT_TRACKER.md；全部位于本目录，同名latest保存在refine-logs。

## Contribution Snapshot
主贡献：由具体案例到可迁移程序的经验表示。背景解释为支持。Dream只是可删除的卡生成实现；联合embedding训练/世界模型/强制动作/跨靶点通用性不作为贡献。

## Must-Prove Claims
C1：同事实和预算，程序记忆优于具体案例，改善包含新序列。
C2：同卡同失败事实，背景差异说明有额外作用。

## First Runs
1. 零新Fold的证据/独立scope/程序实例化机会sanity。
2. GB1/TrpB真实标签准入与标签隔离，小规模P0/P1/P2接口检查。
3. 冻结同数据基线后做已测标签比较，再登记真实Fold配对试验。

## Main Risks
程序可能只是改写；远程上位性；真实历史不足；Dream无增益；单靶点泛化不足。用P0/P1/P2拆分与失败保留检验，没效果就删机制。

## Next Action
主开发目录实现缺失的共享证据包/程序schema/数据适配与sanity；通过后另行注册实验。不能按此计划直接启动整套预算。既有20轮pilot保持原样，本文没有新收益结果。原A–G设计保留。

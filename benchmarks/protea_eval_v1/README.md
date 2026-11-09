# ProteaEval v1

面向蛋白设计 Agent 的 Harbor 评测协议，重点测量 **记忆的增量价值**。

**状态：设计与离线验收工具已提供，正式评测数据尚未冻结，禁止把模板当作已完成的 benchmark。** 不改变正在运行的 IL6 30轮试验。BioDesignBench 私有题目未获得；VibeProteinBench 数据入口本次未能访问。不声称复现两者官方分数。

- [完整方案](refine-logs/EXPERIMENT_PLAN.md)：任务、对照、预算、评分、统计、执行阶段。
- [执行清单](refine-logs/EXPERIMENT_TRACKER.md)：哪些已完成、哪些仍阻塞。
- [文献对照](protocol/SOURCES.md)：核验范围与版本差异。
- [Harbor部署契约](protocol/HARBOR.md)：隔离、可信评分、资源及费用记账。
- `configs/campaign.json`：正式主实验108次/每个Harness；只生成计划，不启动。
- `configs/targets.json`：6个待绑定、独立的正式靶点槽位；IL6仅开发集。
- `runtime/evaluate.py`：对可信评估收据计算通过率、搜索曲线、预算和调用费用。
- `runtime/plan.py`：导出试验矩阵并检查发布门槛。
- `templates/`：任务/可信收据字段说明；没有伪造题目或GT。

本地验证（标准库，无GPU、无付费调用）：

```bash
python3 -m unittest discover -s benchmarks/protea_eval_v1/tests -v
python3 benchmarks/protea_eval_v1/runtime/plan.py --output /tmp/protea-trials.csv
python3 benchmarks/protea_eval_v1/runtime/plan.py --check-release
```

最后一条命令当前应拒绝发布：真实数据、独立评分器、预算代理和跨Harness接线还未验收。这不是一个已完成科学实验的结果报告。

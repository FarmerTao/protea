# 三组跨会话记忆实机实验已启动

正式代码：ssh zkln-08 /data/tyy/dev/protein_memory/benchmarks/agent_memory。
运行根：/home/zkln/.opendde_harness/protea/agent-memory-20261001。

## 实查启动

2026-10-01T15:30:20UTC（北京时间23:30），三原PID匹配，snapshot/run_status均running，各初始Fold提交1次、0/20新候选、尚无loss。这里只确认启动，实际scope/journal/provider首条输入仍需随后核验。

|组别|任务|PID|条件|
|---|---|---|---|
|none|315fae7130cf58668e0446b4189ab020|2025795|无跨会话历史，保留当前状态|
|text|9a0a41dfae0d508d9658d24e684dda45|2025796|同一冻结历史的原生文本检索|
|protein|3c13d34f5cb353fa8c33cfdd31c600e2|2025797|同历史+蛋白上下文/Laya+事件Dream|

每组20新+初始最多21Fold，总63。Agent并行，Fold max1。各组同模型、CRLF2、seed42/Fold973520、新会话起点（历史r3），不补失败不重抽。开发性warm-start pilot，不是未见蛋白验证或统计确认。

## 启动前证据

- 历史20边含成功/失败，21CIF原子序列、SHA、Fold账本及journal序列绑定通过，历史成本21Fold另列。
- 6个回归测试通过；独立审查发现未接入历史wrapper，已修复；顶层与metadata起始序列已同步。
- 同一实际builder的真实检索预检：none/text/protein提供0/5/5条，后两组ID相同；输入历史4494/5755字节，protein Laya完整成功，0额外Fold/设计LLM。
- 新独立memory服务18799/PID2015404，383来源冻结；历史检索只读原18798源身份并过滤冻结ID。
- 自有Fold容器确实缺失后官方同版本GPU6恢复，三次余量32953MiB；健康空队列租约、启动锁内再次现查通过。

## 限制与记录

当前ESM检索未配置，本批不称完整多模态。protein额外判断与Dream成本单列，是组合机制不能单独归因。Agent可拒绝建议，不覆盖动作。历史与当前重复、质量合格曲线和原始分数分开报告。原始预测loss不代表实测亲和力。

本地PROTOCOL.md/EXPERIMENT_PLAN.md、preflight.json、launch-results.json、startup-watch.json和compute-recovery.json保存依据。远端每组registration.json、results/history-offers.jsonl、procedural-offers/decisions、design_calls、fold_ledger和task search_history记录真实运行。collect.py输出curve.csv/metrics.json，指标在完整审计前标为provisional。

启动仅一次。当前运行中不改源码、策略、模型或提示；观测失败核原PID，不重启。终态补完整结构/provider/scope/技能审计，旧负结果和alpha不改写。

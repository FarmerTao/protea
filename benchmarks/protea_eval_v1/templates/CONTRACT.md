# 任务与可信收据契约

以下是接口定义，不包含真实测试题、伪造GT或可直接启动的正式任务。

## Task（受信任配置）

| 字段 | 含义 |
|---|---|
| task_id | 不变题目ID；同时绑定target family、split及任务类型 |
| protocol_sha256 | 全部科学配置、工具版本、权重、阈值和门控定义的规范序列化哈希 |
| initial_sha256 | 共享初始序列/结构/评价工件清单的哈希 |
| candidate_budget | 正整数，主集120 |
| minimize | 严格布尔值；不能靠符号猜方向 |
| initial_objective | 各臂共享的有限初始值 |
| calibration_iqr | 独立开发校准得到的非负尺度；0表示不报告标准化AUC |
| goal | 按任务预先确定的目标值 |
| required_checks | 必须满足的门控名，包括序列、长度、固定残基、编辑范围、结构一致性、接口/表位等 |

任务另外需要：来源和许可、目标/亲本工件、链与残基编号、公开instruction、专家检查、split与泄露排查。存在这些元数据不意味着工件已下载。

## Result（可信collector规范化后）

身份字段须与Task一致。status只能completed/failed/censored/not_evaluable。

- candidate_slots_used：实际预留的候选槽数。每槽都有一个observation，包括失败或unknown。
- observations：按slot连续排序，包含request_id、status(ok/failed/unknown)。成功评价另含sequence_sha256、有限objective、所有required_checks的布尔结果。不同request_id允许相同sequence_sha256。
- calls：每个模型/评价请求一条最终收据，request_id唯一，component为workflow/summary/case/skill/dream/independent_evaluation，cost_usd为已知非负费用或null。准备阶段已知未发生调用时可以为空；不能因为日志缺失把它写成空数组冒充零成本。

原始事件需额外保留token、缓存计费、请求/完成时间、模型、输入输出工件哈希、异常和运行身份。evaluate.py只处理规范结果，并不从日志猜测缺失事件，也不计算全部过程指标。

## 完整性规则

候选结果或成本账本缺失时必须先标记not_evaluable/unknown并报告原因。已完成科学评分的失败运行仍可拥有通过候选；workflow_completed和success分开。独立评估因基础设施故障缺失不重试未知付费请求。

# 执行清单

| Run ID | 阶段 | 目的 | 数量 | 状态 | 放行依赖 |
|---|---|---|---:|---|---|
| DEV-IL6 | M0 | 已有Harbor30轮试运行 | 2 | 已启动；本方案不修改 | 收尾与Dream曝光审计 |
| LOCAL-SCORE | M0 | 可信收据计分边界测试 | 8测试 | 通过 | 仅合成fixture，不是科学成绩 |
| DATA | M1 | 6独立正式靶点、每靶点2任务 | 12题 | 待绑定 | 来源/许可/结构/阈值/专家审核 |
| ACCEPT | M2 | 三组干预验收 | 3 | 未启动 | 摘要基线、组件开关、预算代理、独立评分 |
| MAIN-OD | M3 | OpenDDE主实验 | 108 | 未启动 | 冻结数据、校准预算与完整链路 |
| MAIN-PI | M4 | Pi同工具主实验 | 108 | 未启动 | Pi真实工具/记忆/结果契约验收 |
| ABLATION | M5 | case和skill/Dream增量 | 36/选定Harness | 未启动 | 主结果锁定，预选3靶点 |
| TRANSFER | 扩展 | support→query迁移 | 6 episode，运行量另核算 | 未启动 | 无泄露的冻结support库 |

configs/planned_trials.csv仅是216行配置矩阵，所有status=planned_not_launched；不是运行结果。

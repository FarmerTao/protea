# 蛋白设计归档搜索树回放（离线原型）

借鉴 Dream-RSI 的历史搜索树回放思路，不是官方实现复现。

- Node记录已真实评估父子关系、loss和归档提案顺序。
- replay每步只让策略看到已揭示父本loss和可用归档孩子的ID/顺序；选择后才读取孩子loss并计一次历史查询。
- 提供recorded_order/best_parent/least_tried_parent三种父本调度，内部子候选固定原序。
- select_and_validate只在training任务上选策略，held_out只报告；调用者必须预冻结谱系隔离、同目标尺度与数据出处。函数不凭ID证明独立。
- 历史不足时complete_budget=false、均值null，不能补结果或排除失败后挑胜者。
- 历史树属于已实现提案空间。父本揭示时开放其归档孩子，是有限提案菜单假设，未证明新Agent会生成相同候选。不含重新生成提案成本，不能称无偏off-policy评估。
- 没有新Fold，没有线上策略部署，没有强制Agent动作。要部署只生成可拒绝建议，再做真实同预算对照。

本次单树功能演示，尚无训练/留出验证。三策略每步只有一个有归档待测孩子的父本，故父本调度没有区分机会；不代表兄弟候选排序没有空间，也不证明策略无效。

测试：在本目录运行python -m pytest -q test_replay.py，10项通过。
来源：https://github.com/zhengkid/Dream-RSI

# Laya语义判断新版对照（待登记，尚未启动）

## 假设
在同样的事件驱动Dream和Agent自由选择下，按决策问题组织经历、正确关联已有方法并在使用前判断适用性，可能减少无意义技能/错误建议，提高固定Fold预算下搜索效率。不能保证收益。

## 固定探索性设计
一对并行Agent：event（procedure-v4）与semantic（procedure-v5）；都保留普通记忆与同一精确已完成轨迹输入。各20新候选+初始最多21真实Fold，共42；Fold并发1。CRLF2/seed42/Fold973520，独立空scope，无额外历史池。不重抽、不补失败、不提前停、不扩样。
两臂事件审查机会相同：10完成或5连续未刷新best，至少5fresh，最多2online；第20终态审查。Laya review/hold和publish/retain/hold/archive两臂共同保留。semantic新增经历分组、方法归属、使用前适用性；这是组合机制筛选，不可单独归因某个门控。模型随机性不受控；事件时机可能随轨迹变化。
主指标A6–20（含初始incumbent），辅以A10/A20/A11–20、前5轮差异、最终best、2.0/1.8/1.6阈值、失败、时间/调用/token成本。首5轮无Dream干预，不归因。单对不能宣称稳定收益。

## 过程证据
保存全部已完成轨迹；语义分组不改变独立样本数、不丢反例。记录Laya输入/输出/不确定与失败、分组、方法家族关系、Dream草稿、发布/保留、适用性判断及真实provider提供。区分技能数/版本/提供/提及/动作匹配/父子loss，Agent原样输出。候选不自动验证。

## 启动与终态
测试和审查后生成冻结sources及独立登记；启动锁内确认无旧活动任务、service health、queue/leases空、GPU6>=24000MiB；同镜像同代码，串行Fold。实际scope/journal/provider需运行后核验。新记忆服务/新数据库，旧任务不重启。终态核PID退出、snapshot/run_status双终态、最后Dream状态、42Fold上限/CIF序列SHA/合法编辑/scope/真实输入/源码。独立audit/curve/manifest/中文报告。

## 现存阻断
此前自动审批要求明确授权外部文本模型 api.yunjintao.com 处理蛋白轨迹/序列/评分上下文。本次已提出明确授权问题；未获授权前禁止真实生成及启动，不以更换入口绕过。旧v3三臂方案被替代，不执行旧launcher。

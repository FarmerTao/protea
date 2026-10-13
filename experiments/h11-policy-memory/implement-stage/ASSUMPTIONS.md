# Assumption Ledger
<!-- ASK mode: never -->

| ID | Under-determined by the request | Chosen | Class | Source |
|---|---|---|---|---|
| A-001 | 修改范围 | 保留原生检索/私有证据/可选候选；去除固定残基偏好、长自由反思、终轮不可测试候选 | semantic | user |
| A-002 | 比较与数据 | PDL1；种子108/109/110；strong_text、typed_memory、typed_dream；仅固定H4历史及本轨迹过去数据，无跨臂候选 | semantic | default |
| A-003 | 工具公平性 | 三组使用完全相同compare_policy工具；Agent自主选择none或plausible_alternative、温度.1/.2/.3、强度0/.5/1；可拒绝Skill | semantic | default |
| A-004 | 概率感知含义 | 以本pair未加偏好MPNN真实条件概率和实际样本为输入，在可编辑位点选概率至少.05的最大概率替代AA；当前AA权重.5，替代AA权重2；按局部估计TV排序最多3位点；不读复折叠评分选位点；无合格位点则空偏好 | semantic | default |
| A-005 | 概率估计限制 | 基于baseline条件前缀的局部重加权估计；不是新自回归序列分布预测。实际kernel与实现概率变化分别记录 | semantic | default |
| A-006 | 可执行策略接口 | SamplingPolicy含mode/temperature/strength；候选被选时三个字段须与记录精确匹配；固定mapping/作用域/已知ID硬校验；无Laya使用时否决 | interface | default |
| A-007 | 反思与事实 | Dream机会仅r2/5/8；Laya只判断新已观测结果是否待反思；typed_memory无Laya/Dream；所有臂共享确定性成对事实及最多480字符reflection；假设和首次预期不可被事实表覆盖 | semantic | default |
| A-008 | 预算 | 每轨迹10轮×2pair×2refold=40；三组×三种子360；失败/未调用占槽不补跑。共享100000已报告completion token上限、36次已记录provider调用上限；每次max_tokens<=8000，Dream schema至多2次；不声称实际总token相同 | semantic | default |
| A-009 | 预算与错误 | 达到预算后停止模型调用，剩余槽标not_attempted；未提供可信completion usage则中止而不假设0；隐藏网络重试不纳入已记录调用计数 | interface | default |
| A-010 | 测量 | 主指标沿用固定40槽admitted best-so-far AUC（无admitted记0）；比较三个配对种子的差值并逐种子呈现；次指标peak/admission/diversity/实际策略序列改变/费用；三种子为探索性，非通用效益证明 | semantic | default |
| A-011 | 检索参考 | 每轮使用过去已admitted最高proxy结果的真实序列/结构查询；无则原始source；仅查询reference，非生成parent；typed_memory与typed_dream采用相同选择函数 | semantic | default |
| A-012 | 工程隔离 | CPU夹具仅写engineering；一次真实工程pair至多2refold与Laya/Dream用于ready，候选不导入科学轨迹。工程种子901，不计360 | semantic | default |
| A-013 | 运行环境 | 08主源码；05沿用现有Laya环境和模型；新冻结root /data/tyy/protea-policy-memory-h11-20261006；只用已授权01–09，绝不用10；GPU最少24GiB余量/独占自身lease，不驱逐其他进程 | interface | default |
| A-014 | 共享输入链 | NPZ链顺序读取native chain_order；AA字母顺序ACDEFGHIKLMNPQRSTVWYX；保持固定区/抗原精确不变 | interface | default |
| A-015 | H10真实响应含5412个completion token，其中4990为推理；过低单次额度造成空响应 | design/Dream单次max_tokens=8000且不扩张；length记录为失败，禁止框架隐式倍增重试；schema纠正最多2次，计入共享预算 | interface | default |
| A-016 | 工程见证是否自主选择温度 | 工程固定.3/plausible_alternative/1以核验非零kernel；科学臂参数由Agent自主；工程排除统计 | interface | default |
| A-017 | 并发与顺序 | 05三块GPU各负责一个臂，按108→109→110顺序执行；每身份一次性claim，前一条失败不补跑但继续下一独立注册；不动态挑选结果或预算 | interface | default |
| A-018 | 工程实际Dream引用了pair_id而非允许slot ID，完整反思校验失败 | 将既有证据ID/active-action硬校验接入session output_validator，最多一次纠正计入同一共享预算；真实pair封存，以单独Dream-only工程见证复演，无新增折叠 | interface | sweep |
| A-019 | 工程合法hold是否强制改成candidate | 不强制propose；真实Laya和完整有效Dream（含hold）证明反思链；候选可选消费结构用CPU检查，真实新候选若未产生明确标未验证，科学轨迹按自主决策继续 | semantic | sweep |
| A-020 | 模型预算用完后Laya是否仍调用 | 仅在共享模型额度仍可保留一次调用时启动Laya/Dream；无额度记录not_invoked_model_budget_exhausted；Laya独立最多3个注册机会，不宣称其token纳入DeepSeek额度 | interface | sweep |
| A-021 | guard在worker启动前因lease/资源失败 | scheduler负责封存无run-status的原始注册，所有40槽not_attempted并保留controller exit code；绝不重跑；已有worker终态不覆盖 | interface | sweep |
| A-022 | 单条可用候选的生命周期 | 每轨迹只提供最新active候选；propose/revise替换该候选，hold保留，suspend撤下；历史版本和原始预期永久保留但不提供选择；不成为已验证Skill | semantic | sweep |
| A-023 | 证据ID纠正可能改变科学决策 | 首个schema-valid响应后，纠正只允许修正证据等格式字段，action/policy/hypothesis/expected_result/contradiction必须保持精确相同；无法合法保持则失败，绝不hold改propose制造候选 | semantic | default |
| A-024 | Dream-only复演启动漏设既有Node路径，provider返回no_node且无usage | 复演显式沿用guard的OPENDDE_HARNESS_NODE；已失败复演保留。分类为provider错误，不伪装hold；无usage的错误按该次保留额度8000保守扣减，与实际已报告completion分开记录；无usage的成功响应仍阻断 | interface | default |
| A-025 | 工程修复重试范围 | 最多5次工程修复、零新增fold；每次独立attempt目录不可覆盖；续接此前所有已记录调用和预算扣减；科学原始注册绝不重试 | interface | default |

## 复核说明
Round1发现3个未声明决策（2个semantic）和2条失配：对应A-018/019/020/021/022，全部已声明且必要代码修复。复核为same-family/provisional，只能提示缺陷，不能证明方法正确。

A-023补充：同一session锁定首个schema-valid决策的全部五个科学字段；工程跨attempt也从封存a1原始hold锁定这些字段，只修正证据ID。不会通过重新推理把hold改成propose。科学session不跨轮锁定不同新证据下的独立决策。第二轮复核指出的两个失配在复核轮数用尽后修复；由执行者检查，不宣称第三轮独立审查。

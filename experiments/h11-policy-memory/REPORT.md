# H11 改进与启动记录

更新时间：2026-10-07T00:22:30.076133+08:00。主源码08，执行05；原始调度器PID 1936484。已冻结九条新注册、360科学评价槽，三组种子108正在并行运行，后续109/110按原队列继续。现阶段没有收益结论。

## 为什么这样改

H10的已用Skill改变了概率却没有改变任何配对序列，领先也几乎完全来自baseline；固定残基偏好与长反思没有体现增益。H11保留可追溯的历史检索、真实序列/结构、私有证据、可执行候选和Agent自主选择，把策略改成依当前骨架概率执行的程序。

| 保留/修改 | 本次实现 |
|---|---|
| 原生序列/结构检索 | 每轮查询本轨迹此前最高合格结果的实际序列与结构；无则source。生成条件保持固定，查询不伪造parent |
| 私有候选与出处 | 只读已发生证据，作用域绑定；仅最新active候选可选，旧版假设与原始预测保留 |
| 可执行Skill | mode、温度、强度组成短policy；采纳时三字段精确加载，Agent可拒绝 |
| 固定残基偏好 | 改为读取本pair baseline真实NPZ和序列；选概率至少.05的最大替代AA，在至多3个CDR位点抑制当前AA/增强替代AA；选择时还未复折叠，不能偷看评分 |
| 容易写错的反思 | 三组共享确定性成对事实，准确列出AA差异、概率变化、评分与失败；reflection限制480字符 |
| 预测被事后改写 | 格式/ID纠正锁定原始action/policy/hypothesis/expected_result/contradiction；观测另存，不把未达预期改写成成功 |
| 终轮无可用候选 | Dream只在r2/5/8有机会；Laya只决定调用，候选使用时没有Laya语义否决 |
| 推理开销 | 三组同样100000 output预算、36已记录调用上限、单次8000；失败/未尝试槽不补；实际token与无usage错误的保守额度分开报告 |

局部重加权只是baseline解码前缀下的估计，实际自回归概率与序列仍需记录。工具三组共同拥有，因此其改进不会被算成Dream专有收益。

## 正式比较

| 臂 | 历史检索 | Dream |
|---|---|---|
| strong_text | 文本 | 无 |
| typed_memory | 同一历史池的文本+原生序列+结构 | 无 |
| typed_dream | 与typed_memory相同 | 私有、可拒绝policy候选 |

PDL1×三独立种子108/109/110×三臂；每轨迹10轮、20pair、40槽。主指标固定40槽admitted best-so-far均值；按种子报告typed_dream−typed_memory与typed_memory−strong_text，再给均值。次指标峰值、admission、序列多样性、实际策略使用和序列变化、token与时间。三种子只支持探索性比较，不能证明跨靶点普适效益或亲和力。

## 已完成的检查

F0–F3累计CPU检查通过：原生链顺序、稀有AA与固定区、精确可选policy、未知证据、纠正不可改预测/hold、共享额度以及启动前失败的40槽封账。最终独立新agent逐字复演文档命令exit0，无偏差。

新工程见证实际完成1backbone、2MPNN、2refold（全部排除科学统计）。最终selector从真实NPZ重算一致；实际tensor有6个非零值，最大概率差0.3286339343；两条样本同序列、都未admitted，因此没有收益证据。原始Dream为hold，但首次引用未知pair ID失败；工程复演的no_node及8000截断失败均保留，最后仅修正ID且保留原始hold全部科学字段，完成真实Laya/Dream。工程没有产生candidate；新候选真实采纳链仍待科学轨迹验证。

源码冻结检查395项、零变化；九注册哈希均一致，本地代码镜像与08源码逐文件一致。H9/H10原始740项源码再次核对零变化。原生provider回执确认当前三臂均调用deepseek/deepseek-v4-flash与真实compare_policy。GPU余量通过三次检查；没有驱逐其他任务。

同族审查为same-family/provisional：第一轮3个未声明选择（2个semantic）和2个失配已修正；第二轮无新增未声明选择，但发现纠正字段与跨attempt锁定2个失配。随后执行者修复并用检查及真实格式修复验证；两轮审查预算已用尽，没有第三轮独立清白结论。原始审查JSON保留。

## 运行与后续

科学根目录 /data/tyy/protea-policy-memory-h11-20261006；cohort SHA256 61d82e9efbe23bac875c3d0f7fa507b273e88f7cb0e705fa28d8c9f1f7cb31f0。主执行命令为冻结runtime的 `python -m benchmarks.agent_policy_memory.schedule`；每身份只启动一次。05三块GPU各负责一个臂，按108→109→110排队。既有每小时进度监测已改为H11并启用；只读核对原进程和槽位，禁止重启、补槽或扩样，全部终态后做360槽与真实采纳链审计再总结。

## 语义假设（全部列出）

| ID | 未由请求确定 | 选择 | 来源 |
|---|---|---|---|
| A-001 | 修改范围 | 保留原生检索/私有证据/可选候选；去除固定残基偏好、长自由反思、终轮不可测试候选 | user |
| A-002 | 比较与数据 | PDL1；种子108/109/110；strong_text、typed_memory、typed_dream；仅固定H4历史及本轨迹过去数据，无跨臂候选 | default |
| A-003 | 工具公平性 | 三组使用完全相同compare_policy工具；Agent自主选择none或plausible_alternative、温度.1/.2/.3、强度0/.5/1；可拒绝Skill | default |
| A-004 | 概率感知含义 | 以本pair未加偏好MPNN真实条件概率和实际样本为输入，在可编辑位点选概率至少.05的最大概率替代AA；当前AA权重.5，替代AA权重2；按局部估计TV排序最多3位点；不读复折叠评分选位点；无合格位点则空偏好 | default |
| A-005 | 概率估计限制 | 基于baseline条件前缀的局部重加权估计；不是新自回归序列分布预测。实际kernel与实现概率变化分别记录 | default |
| A-007 | 反思与事实 | Dream机会仅r2/5/8；Laya只判断新已观测结果是否待反思；typed_memory无Laya/Dream；所有臂共享确定性成对事实及最多480字符reflection；假设和首次预期不可被事实表覆盖 | default |
| A-008 | 预算 | 每轨迹10轮×2pair×2refold=40；三组×三种子360；失败/未调用占槽不补跑。共享100000已报告completion token上限、36次已记录provider调用上限；每次max_tokens<=8000，Dream schema至多2次；不声称实际总token相同 | default |
| A-010 | 测量 | 主指标沿用固定40槽admitted best-so-far AUC（无admitted记0）；比较三个配对种子的差值并逐种子呈现；次指标peak/admission/diversity/实际策略序列改变/费用；三种子为探索性，非通用效益证明 | default |
| A-011 | 检索参考 | 每轮使用过去已admitted最高proxy结果的真实序列/结构查询；无则原始source；仅查询reference，非生成parent；typed_memory与typed_dream采用相同选择函数 | default |
| A-012 | 工程隔离 | CPU夹具仅写engineering；一次真实工程pair至多2refold与Laya/Dream用于ready，候选不导入科学轨迹。工程种子901，不计360 | default |
| A-019 | 工程合法hold是否强制改成candidate | 不强制propose；真实Laya和完整有效Dream（含hold）证明反思链；候选可选消费结构用CPU检查，真实新候选若未产生明确标未验证，科学轨迹按自主决策继续 | sweep |
| A-022 | 单条可用候选的生命周期 | 每轨迹只提供最新active候选；propose/revise替换该候选，hold保留，suspend撤下；历史版本和原始预期永久保留但不提供选择；不成为已验证Skill | sweep |
| A-023 | 证据ID纠正可能改变科学决策 | 首个schema-valid响应后，纠正只允许修正证据等格式字段，action/policy/hypothesis/expected_result/contradiction必须保持精确相同；无法合法保持则失败，绝不hold改propose制造候选 | default |

接口假设与实现阶梯见implement-stage/ASSUMPTIONS.md及BUILD_NOTE.md；ASK=never，按用户授权自主实施。没有live stubs。旧实验原件保留；工程及H10候选均未导入科学轨迹。

最后启动核对：2026-10-06T16:23:25.324992+00:00；原scheduler存活=True；活跃worker=3；科学槽前缀={"completed": 9, "failed": 0, "not_attempted": 0}。只为运行状态，不是终态对比。

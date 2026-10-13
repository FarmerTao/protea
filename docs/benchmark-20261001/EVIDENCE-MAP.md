# Benchmark 依据与实验要求映射

| 设计要求 | 核对的来源位置 | 本项目新增的设计选择 |
|---|---|---|
| 多会话、有历史依赖的行动任务 | MemoryArena §3.1–3.2，ICML 2026 PMLR | 蛋白设计历史采集与新父本会话 |
| 技能/轨迹/结果三层 | SkillLearnBench §3.2，§5.2 | 生物证据核验、实际提供与操作、付费查询效果 |
| 同seed经历生成，留出实例验证 | SkillLearnBench §3.3、§5.2 | 未见父本/蛋白/采样执行器 |
| 有无技能配对、多次试验 | SkillsBench paired evaluation、官方release记录 | 冻结共同历史和共同决策状态；7组A–G |
| 具体经历与抽象流程对比，跨域迁移 | AWM §3.2–4 | 序列操作经验与任务级诊断方法 |
| 强长上下文基线 | EvoMemBench §5.1；MemoryArena §4 | 可容纳历史时的full-context，预算相等时的摘要/检索 |
| 实测标签、按蛋白统计 | ProteinGym §4及表A5说明 | 隐藏标签oracle的闭集搜索环境、簇级配对CI |
| 非随机泛化切分 | FLIP §3 | 按同源簇、父本及突变距离分层 |
| 查询预算独立于模型查询 | FLEXS Explorer接口 | Fold/采样、LLM、Laya、历史构建成本分账 |
| diffusion用外部结构自洽评估 | RFdiffusion原文in-silico validation | 独立结构track；不冒称实测功能 |

全部可点击来源见 BENCHMARK-DESIGN.md。原论文没有提出本项目A–G，也没有证明本项目样本数足够；这些是明确标注的方案建议。OpenReview浏览验证未绕过，会议状态由正式论文集核实。

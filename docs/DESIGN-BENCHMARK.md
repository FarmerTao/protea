# Protein Memory：任务级多模态 Agent Benchmark

状态：2026-09-17，评测协议与轨迹计分器已开始实现；尚未取得受控在线设计收益。

## 要证明的结果

同一 Agent、工具、目标和起始构建体，在同等预算下，使用记忆是否更快完成蛋白任务。序列检索限定 ESM，结构检索限定 Foldseek interface；长期经验由 EverOS 管理，不引入 ProTrek。保留五层职责和项目隔离。

主任务是 binder 优化：给定目标序列/结构与起始 binder，Agent 每轮提出候选、调用评价器、读取反馈再决定下一步。记录首次达到预注册阈值的轮数和昂贵 oracle 调用数。一次“轮”是一次决策批次，批次中所有候选及重试分别计数；不能通过一轮偷偷评估更多候选赢得比较。

ipTM ≥ 0.9 可作为用户指定的计算端点，但可达性需在 dev 上验证，然后冻结。同时报告 0.7/0.8/0.9 曲线，不能事后选择最有利阈值。ipTM 衡量界面预测置信度，不等于实测结合；见 [AF3 官方置信度解释](https://www.ebi.ac.uk/training/online/courses/alphafold/alphafold-3-and-alphafold-server/how-to-assess-the-quality-of-alphafold-3-predictions/)。

## 对照与预算

主对照是 none（保留普通任务内上下文/工具反馈，关闭长期记忆）与 dual（EverOS + ESM + interface）。消融增加 EverOS-only、EverOS+ESM、EverOS+interface；另用相同上下文预算的随机合法历史检验“只是多读了文字”。各组保持相同 Agent、提示词主体、生成器、起始状态、评价器版本、初始种子和决策预算；记忆调用差异单独记录。

先在少量 dev 任务做流程验证，再用按靶点家族、结构簇和设计谱系隔离的固定 test 任务、多种子配对运行。不能将同一骨架改名后分到训练与测试。配对种子控制初始随机条件，不声称自适应轨迹产生相同随机候选。

分别测 cold-start（开始时记忆为空，仅学习本次过去事件）和 warm-start（只用截止时间前、独立训练任务记忆）。所有组有独立 EverOS project 与附件 bank；不同种子/对照不相互写入，不能让先跑组成为后跑组的隐藏训练集。跨组共享的静态历史快照必须固定、记录哈希。

## 指标与失败

- 首次达标 round、oracle calls、wall seconds、LLM tokens。
- 固定预算成功率、best-so-far 曲线与轮数归一化面积。
- 重复无效候选比例、相同失败重试次数、检索/写入/embedding/interface 成本。
- 超预算仍未达标明确为删失，程序错误与仍运行状态分别保留，不删去失败组。不能仅对两组都成功的任务报告平均速度收益。
- 最终汇总以目标家族为聚类单位进行配对 bootstrap；首次命中时间配合成功率/删失分析。该汇总尚未实现，当前计分器只输出单运行和配对原始结果。

达标要求同一候选同时满足预注册门限（例如指定表位、无严重 clash、序列约束）；缺门限结果不算通过。优化 oracle 固定，不与记忆策略同时改变。独立 evaluator 的复折叠种子/模型与优化反馈隔离；没有独立证据时只报告计算置信度改善。评分器改进是后续单独因子实验：原/新 memory × 原/新 scorer，并保留固定外部评分器，不能移动终点造成伪收益。

## 实施顺序

1. **轨迹计分与审计（正在实现）**：严格成本和首次命中统计，受控实验配置核对。历史轨迹只能用于可达性与错误诊断，不能据此产生反事实“节省轮数”。
2. **闭环 pilot**：在独立目录运行同一 Agent 的 none/dual；每次提议前读取合法记忆，评估完成后写入序列、结构哈希、工具版本、原生分数及失败原因。完整轨迹保留。
3. **优化 dev**：依据实际错误调整检索触发、结果预算、失败经验复用和界面链角色过滤；每次只变一个因素，保留旧配置与成绩。
4. **冻结与留出测试**：固定提示、检索、阈值、模型版本、家族划分及预算，运行成对重复实验，只有这一步能支持泛化收益。

参考 [BioDesignBench 官方项目](https://github.com/RomeroLab/BioDesignBench) 的多步工具轨迹与互补评价方式。其完整任务数据并未公开，不把公开仓库视为已获得可直接运行的完整评测集。

## 当前计分器输入

`benchmarks/design_trajectory.py --input trajectory.json --out NEW_DIRECTORY`。

顶层为 `protocol` 与 `runs`。protocol 字段：schema_version=1、round_budget、metric（0–1 且越大越好）、threshold、required_gates（字符串列表）。每个 run 有 run_id、task_id、family、seed、arm、split、agent_digest、tool_digest、initial_state_digest、status、events。配对 task/seed 的实验配置哈希必须一致。

每个 event：event_id、candidate_id、round、status（ok/error）、metrics 字典、gates 布尔字典，以及本事件成本增量 oracle_calls、wall_seconds、llm_tokens。重试与失败也必须记录成本；不填估计值冒充实测。并行批次 wall_seconds 需由运行器定义为不重叠时间增量；不能累加并行任务持续时间当墙钟时间。初始候选评估也算成本，当前从第一轮记录。

输出保留所有运行、配对成功状态、只有双方都命中时才计算的条件轮数差，以及输入/计分器 SHA-256。该差不能独立作为总体提升结论。合成轨迹只用于测试公式，不属于真实设计效果。

## 可扩展任务

| 场景 | Agent 决策 | 效果指标 |
| --- | --- | --- |
| 结构评价排程 | 选择哪些候选做昂贵复折叠 | 固定成本内独立高质量候选召回 |
| 突变/稳定性优化 | 结合相似序列经验选择下一批变体 | 固定实验/计算次数的目标性能，保留活性约束 |
| 蛋白功能证据检索 | 结合序列与结构查找有来源的功能线索 | 留出注释正确率、证据完整率、合理拒答 |
| 跨天任务恢复 | 恢复约束、失败尝试和剩余预算 | 重复计算量、约束违反、恢复后任务成功率 |

这些是后续任务族，尚未以合成得分代替真实结果。

## 2026-09-17 环境检查与下一步

真实设计代码位于 `zkln-08:/data/tyy/dev/Agentic-Hallucination-Design`，包含 IL13 示例、每轮评估与原生 EverOSTaskMemory 生命周期；示例每轮 8 个候选，因此仅比较 round 会漏掉真实 oracle 成本。源码为内嵌 EverOS，独立 Protein Memory 当前是 HTTP 客户端，需显式接入同一受控设计循环。此时 outputs 下只发现日志，尚未取得可用的结构化完整历史轨迹。服务器 GPU 上已有活跃任务，未启动新的长程 GPU 实验。

下一步先做隔离的循环适配及成本事件记录，读取设计提案前的序列/结构查询，写入评估完成的结果，再跑小预算 paired pilot。不得把原内嵌 EverOS 的结果误称为本项目双模态实现的收益。

### 已新增宿主桥接

`src/protein_memory/design_bridge.py` 和 `integrations/emma/run_benchmark.py` 已实现实际父代查询上下文、逐链 ESM、界面查询、完整回合证据保存及无记忆对照的生命周期接入。真实宿主 `--check-only` 在 IL13 示例通过，尚未调用 LLM/折叠模型。运行说明和当前限制见 [EMMA 适配](../integrations/emma/README.md)。

全套测试在首次桥接后为 60 passed、3 skipped；随后新增未验证技能不注入测试，桥接针对性测试 6 passed。缺少的底层成本与真实在线结果仍是下一步，不能据此声称轮数改善。

### 成本日志与首次上下文改进

新增宿主预测批次代理与结构化 token 日志捕获；以候选提交数为可观测指标，不将它冒充实际模型执行数。完整轨迹仍需补齐底层内部重试和服务端 LLM 用量后才能声称全成本。候选完整元信息已从提示视图剥离，原始证据保留，避免每次召回重复携带整个回合。当前可用上下文的改善由针对性测试验证，生物设计性能尚未验证。

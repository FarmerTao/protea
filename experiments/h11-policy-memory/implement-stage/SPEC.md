# 实现规格
目标：依据 H10 诊断改进记忆并运行新的三组前瞻实验。
输入：固定 H4 同靶点历史；每条新轨迹自己的真实序列、概率、复折叠和结构。
输出：新 agent_policy_memory 入口、可执行 SamplingPolicy、事实对照表、预算回执、候选版本、360 个预注册槽位。
成功命令：见 BUILD_NOTE 的 F0–F4 检查命令。
Base commit: none (existing Git repository has no HEAD; all prior files untracked)。禁止为本任务初始化或提交整个仓库；新文件清单及改动前快照作为复核输入。
复用：H10 真实 BoltzGen/ProteinMPNN/复折叠、H4 检索、Ledger、Laya；新代码仅实现概率感知策略和实验编排。
范围：PDL1，三种子；不改变评分、固定框架、抗原或模型；旧 H9/H10 封存。

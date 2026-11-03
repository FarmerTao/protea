# Protein Memory 当前开发架构
核对日期：2026-11-02。本文描述开发 checkout，不代表任何运行中实验的冻结源码。
实验行为须以对应实验 manifest 与 source 快照为准。

## 存储与证据
- `storage/mv2.py`：单写服务管理 MV2，不可变记录、校验及作用域检索。
- `storage/blobs.py`：开发实现的内容寻址原始附件；细节见 [BLOB_STORAGE.md](BLOB_STORAGE.md)。
- `storage/agent_case.py`、`evidence_reference.py`、`skill_with_evidence.py`：案例格式与证据引用。
- `memory/trajectory.py`：工具尝试、父子谱系、轨迹与 checkpoint。
- 案例记录、轨迹、技能、审核回执及附件共同支持证据追溯。审核不等于科学因果证明。

## 检索与使用
`protein_memory.py` 提供案例/技能及多模态检索门面。
- 文本：`memory/text_embeddings.py` 与 MV2 语义检索。
- 序列：`retrieval/mmseqs.py`。
- 界面：`retrieval/foldseek.py`、`chain_roles.py`；显式校验链角色。
- 设计召回在同 target/protocol 范围先调用文本检索，再调用界面检索，合并去重；界面命中优先排序。
- 案例卡片进入 prompt。技能进入可用目录，全文按需通过 use_skill 加载。
- 可用、加载、实际采用和产生收益是不同的证据层次。

## 两条学习路径
### Cluster
`case_clustering.py` 使用生物/作用域条件、文本 embedding 和 complete-link 归组。
Laya 聚类已移除；不依赖旧 Laya 服务。
`cluster_worker.py` 调度批次，`cluster_evidence.py` 综合证据并执行审核流程。
确定性策略拒绝可进入一次有界修订；仍拒绝则不发布，保留理由。

### Dream
`mv2_dream.py` 管理队列、checkpoint 任务和发布。
`trajectory_dream.py` 的 NativeAgent 经 Harness 配置的模型进行 dream/wait 判断、提出策略、记录树回放及选择。
这不是独立 Laya 服务调用；旧文档中的 Laya 名称不可作为当前部署依据。
`structured_skills.py` 负责结构化策略渲染，`evidence_audit.py` 绑定文本与证据审核。
`replay_verifier.py` 核验回放；保留旧策略时追溯原版本证据。
回放只使用已记录的延续，不预测新序列结果；同分不证明策略优越性，发布产物仍可为待验证假设。

## 接入
- `server.py`：本地单写 RPC 服务；`client.py`：客户端。
- `integrations/harness.py`：设计过程的记忆接入。
- `mcp/spec.py`、`mcp/server.py`：MCP 契约与服务入口。
部署参数以 [项目 README](../README.md)、[快速开始](../QUICKSTART.md) 和实际 CLI 为准。

## 历史边界
旧 Laya、EverOS、SQLite 存储与已删除模块的说明见 [历史归档](archive/README.md)。
旧架构原文保存在 [2026-11-02 归档](archive/2026-11-02-legacy-docs/README_ARCHIVE.md)。
历史文档不作为启动、重试、迁移或实验恢复指令。

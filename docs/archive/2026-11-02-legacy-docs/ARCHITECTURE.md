# Protein Memory 架构文档

> 本文只描述**当前 checkout 中实际存在**的模块。`workflows/`、`diagnostics/` 和
> `memory/experimental/` 已被移除，相关测试也已一并删除。

## 概述

Protein Memory 是一个基于证据的蛋白质记忆系统。记忆操作通过 Agent 工具接口
（Tool-Native）暴露；Harness 走自动记忆，外部 MCP 只读/咨询。生命周期见
[../MEMORY_LIFECYCLE.md](../MEMORY_LIFECYCLE.md)，当前 case/引用存储边界见
[agent_case_discriminative.md](agent_case_discriminative.md)，MCP 见 [mcp.md](mcp.md)。
统一 case 模板与后续工具证据/科学归档设计见
[AGENT_CASE_STORAGE_PLAN.md](AGENT_CASE_STORAGE_PLAN.md)：P1 已接受 `agent_case_v2`，
归档、权威 binding/outbox 和精确科学支持链仍为草案；[STORAGE_PLAN.md](STORAGE_PLAN.md)
仅保留早期设想。

## 核心模块

### `storage/` — 存储层

| 模块 | 职责 |
|---|---|
| `evidence.py` | 不可变证据（内容寻址 SHA-256）、FTS5 文本索引、blob 结构引用 |
| `blob.py` | zstd 压缩的内容寻址 blob 存储（原子发布） |
| `everos.py` | 远程服务客户端 + 本地证据/治理数据库 |
| `agent_case.py` | 七字段 `agent_case_v2` 的统一校验、EverOS 三栏目与未评估执行模板 |
| `project.py` / `workflow.py` | 按真实 agent 隔离的统一 case/skill 存储；workflow 保留兼容入口 |
| `project_files.py` | 项目树投影（JSONL/Markdown） |
| `cards.py` | H34 证据卡：收据 SHA 绑定、L0/L1/L2 资产 |
| `compression.py` | 链式 Foldcomp 压缩（保留为可选派生格式） |
| `cli.py` | 存储维护辅助（init/stats/verify；未接线） |

### `memory/` — 记忆层

| 模块 | 职责 |
|---|---|
| `evolution.py` | observe → consolidate → consult → feedback → validate |
| `governance.py` | 生命周期状态机、派生链、技能版本、发布门禁 |
| `projection.py` | 把证据聚合成紧凑的裁决输入（保留独立单位数） |
| `case_clustering.py` | 统一 case 按显式生物适用性决定门槛；text embedding → Laya complete-link 归组，历史格式保留兼容 |
| `case_learning.py` / `worker.py` | 普通 case 的 cluster/Dream 队列、失败重试与原生 skill 发布 |
| `distillation.py` / `two_path_distillation.py` | 数值轨迹的 cluster/Dream 蒸馏与发布 |
| `trajectory_dream.py` / `dream_utils.py` | 轨迹 Dream 与协作工具 |
| `procedural.py` | Dream-only 的操作建议 |

### `retrieval/` — 检索层

| 模块 | 职责 |
|---|---|
| `mmseqs.py` | `MMseqsSearch`：基于 MMseqs2 的蛋白质序列相似性检索 |
| `foldseek.py` | `FoldseekSearch`：基于 Foldseek 的复合物界面检索与持久化索引缓存 |
| `chain_roles.py` | 生物链角色提取与 `antigen <-> antigen` / `binder <-> binder` 界面配对校验 |
| `protein.py` | 检索层统一导出门面（保持 `protein_memory.retrieval.protein` / `protein_memory.protein` 兼容） |

### `adapters/` — 适配层

| 模块 | 职责 |
|---|---|
| `agent_tools.py` | 进程内工具注册表（12 operations） |
| `harness.py` | OpenDDE `MemoryBackend` 适配：自动 recall/store，零 agent 工具 |
| `conversation.py` | 用户对话记忆客户端 |
| `remote.py` | 远程服务客户端（配置 app/project/agent 身份，不按领域切换 agent） |
| `native_runtime.py` | EverOS 1.3.1 原生事件接入与 PROTEA 双路径限制；不修改 users/ 策略 |
| `everos_extension.py` | 原生 EverOS 扩展端点 |
| `design_bridge.py` | 设计流程桥接（Trajectory/DesignMemory） |

### `mcp/` — 外部 MCP

- `spec.py`：唯一工具契约与 profile（core/standard/admin）
- `server.py`：stdio / streamable-http 服务器，身份来自环境变量

### `judging/` — 裁决层

- `judgment.py`：本地 Laya 结构化判断，建议性；不可用时降级为 rules
- `laya_server.py`：本地服务入口（`protein-memory-laya`）

## 身份与技能路径

`protea/<project>/users/` 保留原生用户记忆；所有 agent case 和 skill 位于
`protea/<project>/agents/<configured-agent>/`。`protein-design` 只在明确配置为真实
agent ID 时使用。领域由内容识别，不影响所有权；不同 agent 的数据不自动合并。

PROTEA 新 skill 只有 cluster 和 Dream 两条来源。蛋白 case 聚类先检查匹配角色的
结构/序列，再做文本 embedding 和 Laya 归组；无生物引用的设计 case 只走文本归组，
不宣称生物相似。Dream 保留有历史证据的数值回放，普通 case 按领域独立反思。
两条路径共享原生发布器；旧自动 skill 生成入口关闭。

具体目录、兼容边界和验证限制见 [agent_case_discriminative.md](agent_case_discriminative.md)。

## 依赖方向

```
adapters/ ──► memory/ ──► storage/
     │            │            │
     └──► retrieval/ ◄── judging/
```

## 测试组织

- `tests/test_evolution.py`：进化与治理
- `tests/test_mmseqs_interface.py` / `tests/test_foldseek_interface.py`：序列/界面与链角色校验
- `tests/test_mcp_contract.py` / `tests/test_interfaces.py`：工具面与 MCP
- `tests/test_store.py` / `tests/test_everos.py`：存储与客户端

测试只通过 `PYTHONPATH=src python -m pytest -q` 运行；根目录不放 `test_*.py`。

## 部署

- 开发：`pip install -e .`
- MCP：`python -m protein_memory.mcp.server`（stdio）或
  `python -m protein_memory … mcp --transport streamable-http`
- 外部二进制：MMseqs2、Foldseek（缺失即显式报错）
- 原生 EverOS 扩展需要 EverOS 运行时（Python ≥3.12）；客户端不需要

## 外部依赖

- 必需：Python 3.10+
- 运行时：`zstandard`
- 可选：`structures`（gemmi）、`laya`、`mcp`
- 未安装可选依赖时相关测试应 skip 而不是 fail

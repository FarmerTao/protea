# 文档索引

核对日期：2026-11-03。现行文档描述开发 checkout；冻结实验以其自身源码与 manifest 为准。

## 新人路径

1. [项目 README](../README.md) — **安装、冒烟、Quick Start、架构树**（唯一安装入口）
2. [快速开始](../QUICKSTART.md) — 与现行 API 对齐的短示例
3. [当前架构](ARCHITECTURE.md) — 存储、检索、Cluster、Dream 与接入边界
4. 需要时再读专题文档（下列）

## 专题

- [案例解释与生物证据](CASE_ANALYSIS.md)
- [精简召回证据卡](COMPACT_RECALL.md)
- [Dream 确定性调度](DREAM_SCHEDULING.md)
- [设计家族](DESIGN_FAMILIES.md)
- [MV2 与内容寻址附件](BLOB_STORAGE.md)
- [学习失败显式确认](LEARNING_RECOVERY.md)
- [项目结构入口](PROJECT_STRUCTURE.md)

## 接入命名（现行）

- Harness：`src/protein_memory/integrations/harness.py`，factory `protein_memory.integrations.harness:make_backend`
- 本地 RPC：`protein_memory.server` / `protein_memory.client`
- MCP：`protein_memory.mcp`（只读咨询面）

旧 `adapters.harness` / `create_harness_backend` / EverOS / Laya 名称仅见于 [历史归档](archive/README.md)，不要用于安装或启动。

SOURCE_FILES.json 与 SOURCE_PROVENANCE.json 是既有来源清单，不应自动视为当前工作树的完整哈希证明。
docs/fixes/ 内的日期性修复记录同样不代表当前实验状态。

# 文档索引

本目录包含 Protein Memory 项目的技术文档和历史记录。

## 核心文档

### [../MEMORY_LIFECYCLE.md](../MEMORY_LIFECYCLE.md)
服务 + 双客户端（Harness 自动记忆、MCP 只读/咨询）的生命周期契约。

### [ARCHITECTURE.md](ARCHITECTURE.md)
系统架构说明，包括：
- 核心模块组织（storage/memory/retrieval/judging/adapters）
- Dream 系统：trajectory_dream + dream_utils
- Laya 判断点设计

### [AGENT_CASE_STORAGE_PLAN.md](AGENT_CASE_STORAGE_PLAN.md)
通用 coding agent + protein tools 的统一 case 方案（P1 已实现，归档与精确绑定仍为草案）：
- 一种模板：goal、context、steps、result、checks、evidence_refs、evidence；不按领域或 cycle 拆分
- 同一经历关联代码、测试、工具运行及可选的候选/样本/指标；区分执行、计算、预测与实验验证
- 已实现统一校验、EverOS 三栏目、原生条件查回与 Cluster/Dream 共用输入；历史格式不重写
- 待实现 `runs/<agent_id>/<task_id>/tools/<run_id>/outputs/` 实际结果归档、权威绑定与精确支持来源
- 归档、幂等恢复、治理和分阶段验收

### [STORAGE_PLAN.md](STORAGE_PLAN.md)
早期存储设想，保留作背景；后续以统一 AgentCase 方案为准，不作为当前实现说明。

### [agent_case_discriminative.md](agent_case_discriminative.md)
当前 agent 身份与双路径学习实现：
- 保留 `users/` 与真实 `agents/<agent_id>/`，按 case 内容判领域
- 生物门槛 → text embedding → Laya 聚类，Dream 独立回放/反思
- 原生运行时兼容、失败重试、数据迁移与验证限制

### [mcp.md](mcp.md)
外部 MCP 契约：
- 工具 profile（core/standard/admin）与唯一 spec 来源
- stdio / streamable-http 传输
- 身份环境变量与禁止的工具参数

## 历史记录

### [REORGANIZATION.md](REORGANIZATION.md)
2026-10-13 代码重组记录：
- 从实验代号（h34）重构到功能化命名
- 源代码合并和验证结果
- 路径兼容性和恢复说明

### [archive/](archive/)
历史分析文档归档：
- 2024年10月优化工作（Protea validation 修复、Dream 简化、Laya 优化）
- 已完成的问题分析和实施记录
- 详见 [archive/README.md](archive/README.md)

## 数据文件

### [SOURCE_PROVENANCE.json](SOURCE_PROVENANCE.json)
源代码溯源清单，已于 2026-10-22 重建。

- `current_workflow_sources` / `current_core_sources` / `selected_test_files` 是对**当前检出中 git 跟踪文件**计算的 SHA-256；
- `historical_origins` 是重组前的来源记录，其中 4 条路径在本机不存在，已标为 unresolved，**不是**当前树的回执；
- 未跟踪的新模块（例如正在开发中的文件）在 `git add` 前不会进入回执。

### [SOURCE_FILES.json](SOURCE_FILES.json)
当前源文件列表

## 已移除模块

- `workflows/`、`diagnostics/`、`memory/experimental/` 不在当前 checkout 中。
- 相关测试、孤儿源码和旧持续控制器脚本已一并删除。

## 部署脚本

原 `scripts/deploy/` 下的安装脚本写死了本机路径，已移出仓库。
安装请使用 `pip install -e .`，并在 Harness 插件配置中引用 `protein_memory.adapters.harness:create_harness_backend`。

## 阅读顺序建议

1. **新用户**：ARCHITECTURE.md → mcp.md
2. **维护者**：ARCHITECTURE.md → agent_case_discriminative.md → AGENT_CASE_STORAGE_PLAN.md → REORGANIZATION.md
3. **MCP 集成**：mcp.md
4. **历史背景**：archive/README.md

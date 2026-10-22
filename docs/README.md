# 文档索引

本目录包含 Protein Memory 项目的技术文档和历史记录。

## 核心文档

### [ARCHITECTURE.md](ARCHITECTURE.md)
系统架构说明，包括：
- 核心模块组织（storage/memory/retrieval/workflows/adapters/judging/diagnostics）
- 工作流分类（discovery/distillation/protein）
- 依赖关系和测试策略

### [../MEMORY_LIFECYCLE.md](../MEMORY_LIFECYCLE.md) ⭐
**记忆生命周期权威文档**，包括：
- Tool-Native 设计原则
- 核心操作（observe/consolidate/consult/feedback/validate）
- 可运行示例
- Laya 裁决服务依赖说明

## 历史记录

### [REORGANIZATION.md](REORGANIZATION.md)
2026-10-13 代码重组记录：
- 从实验代号（h34）重构到功能化命名
- 源代码合并和验证结果
- 路径兼容性和恢复说明

### [CLEANUP_NOTES.md](CLEANUP_NOTES.md)
2026-10-18 清理记录：
- 删除的冗余目录和文件
- 保留的历史遗留及原因
- 后续清理建议

## 数据文件

### [SOURCE_PROVENANCE.json](SOURCE_PROVENANCE.json)
源代码溯源清单，记录每个模块的来源和版本

### [SOURCE_FILES.json](SOURCE_FILES.json)
当前源文件列表

## 阅读顺序建议

1. **新用户**：README.md → MEMORY_LIFECYCLE.md → ARCHITECTURE.md
2. **维护者**：ARCHITECTURE.md → REORGANIZATION.md → CLEANUP_NOTES.md
3. **集成者**：MEMORY_LIFECYCLE.md（足够）

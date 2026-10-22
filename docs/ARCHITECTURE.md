# Protein Memory 架构文档

## 概述

Protein Memory 是一个基于证据的蛋白质记忆系统，采用 Tool-Native 架构，支持 Agent 主动决策的记忆生命周期管理。

## 核心模块

### storage/ - 存储层
- **evidence** - 不可变证据存储
- **cards** - 证据卡片（schema: h34-evidence-card-v1）
- **compression** - 链式 FCZ 压缩（foldcomp）
- **everos** - EverOS 客户端集成

### memory/ - 记忆层
- **evolution** - 记忆进化和 Dream 构建
- **governance** - 治理规则
- **consolidation** - 课程提取和技能派生
- **falsifiable** - 可证伪的预测和技能

### retrieval/ - 检索层
- **neighborhood** - 序列/结构邻域检索
- **indexes** - 序列和结构索引
- **scaler** - 条件归一化

### workflows/ - 工作流层

#### discovery/
实验发现工作流
- `campaign.py` - 实验活动编排
- `experiment.py` - 单次实验执行
- `scheduler.py` - 调度器
- `learning.py` - 学习循环
- `report.py` - 报告生成

#### distillation/
知识蒸馏工作流
- `continuous.py` - 持续蒸馏控制器（入口：protea-continuous）
- `iterative.py` - 迭代蒸馏
- `distill.py` - 一次性蒸馏

#### protein/
蛋白质特定工作流
- `cdr.py` - CDR 区域处理
- `features.py` - 特征提取
- `structure_3di.py` - 3Di 结构编码
- `storage_pipeline.py` - 存储流水线
- `infrastructure/` - 基础设施配置

### adapters/ - 适配层
- **agent_tools** - Agent 工具接口（memory_observe, memory_consult, memory_status 等）
- **harness** - 外部系统集成

### judging/ - 裁决层
- **typed judgment** - 类型化判断
- **laya serving** - 本地 Laya 裁决服务

### diagnostics/ - 诊断层
- **telemetry** - 遥测数据
- **replay** - 录制树回放诊断

## 记忆生命周期

详见 [MEMORY_LIFECYCLE.md](../MEMORY_LIFECYCLE.md)

```
observe → consolidate → consult → feedback
  ↓          ↓            ↓          ↓
证据记录   课程提取    咨询建议   反馈登记
```

## 关键特性

1. **Tool-Native** - Agent 通过工具接口完全控制记忆操作
2. **Advisory-Only** - 所有判断都是建议性的，不自动执行
3. **Learning-Degraded** - Laya 不可用时优雅降级，只记录不学习
4. **Immutable Evidence** - 证据不可变，保证可追溯性
5. **Falsifiable Skills** - 技能需要 ≥3 次独立成功才能发布

## 依赖关系

```
workflows/ → memory/ → storage/
    ↓          ↓          ↓
adapters/ → judging/ → retrieval/
```

## 测试策略

- 单元测试：核心功能模块
- 集成测试：工作流端到端
- 回归测试：历史实验场景

测试命名：
- `test_evolution.py` - 记忆进化
- `test_continuous_*.py` - 持续控制器
- `test_discovery.py` - 发现工作流
- `test_h34_*.py` - 蛋白质工作流（历史命名，内容已更新）

## 部署

- **开发环境**：`pip install -e .`
- **生产环境**：`pip install protein-memory`
- **持续服务**：`scripts/continuous.sh status`

## 外部依赖

- **必需**：Python 3.10+
- **可选**：
  - `workflow`: numpy, scipy, gemmi
  - `laya`: 本地裁决服务
  - `mcp`: MCP 协议支持
  - `esm`: ESM 模型支持

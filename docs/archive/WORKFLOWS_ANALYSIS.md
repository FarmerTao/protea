# Workflows 目录作用分析

基于代码检查，`src/protein_memory/workflows/` 包含 3 个子模块。

---

## 📊 Workflows 总览

| 模块 | 作用 | 状态 |
|------|------|------|
| discovery | H34 campaign（实验活动流程） | ⚠️ 特定实验 |
| distillation | Dream 和文本整合的持续化流程 | ⚠️ 训练相关 |
| protein | CDR 探索和上下文层次 | ⚠️ 特定任务 |

---

## 📋 详细分析

### 1️⃣ discovery/ — H34 Campaign

**文档描述**:
```python
"""Once-only H34 campaign: acquire, learn, acquire final inputs, evaluate, report."""
```

**作用**:
- H34 特定的实验 campaign 流程
- 包含：采集 → 学习 → 最终输入 → 评估 → 报告
- 小型的只追加持久化助手，无科学默认值

**文件**:
- `campaign.py` — 一次性 H34 campaign
- `common.py` — 小型持久化助手
- 其他可能的实验、学习、重放模块

**问题**: "H34" 是什么？可能是某个特定的实验项目代号

---

### 2️⃣ distillation/ — Dream 蒸馏和整合

**文档描述**:
```python
"""Persistent, independently locked Dream and interface/text consolidation lanes.

A thread heartbeat supplies real Agent responses. No daemon, model API or native
protein computation is launched here. Each tick does bounded scheduling work.
"""

"""Training-only H34b distillation, no new native protein computation.

prepare writes discovery-only Agent requests. finalize commits both responses
before loading later-round outcomes. All result paths belong to the new run.
"""
```

**作用**:
- 持久化的 Dream 和文本整合流程
- 独立锁定的通道
- 线程心跳提供 Agent 响应
- 仅用于训练的蒸馏，不执行新的蛋白质计算

**文件**:
- `continuous.py` — 持续整合流程
- `distill.py` — 训练蒸馏
- `iterative.py` — 迭代蒸馏（可能）

**关键点**:
- 不启动 daemon、model API 或原生蛋白质计算
- 每个 tick 执行有界的调度工作

---

### 3️⃣ protein/ — CDR 探索和上下文

**文档描述**:
```python
"""Freeze historical-source-only CDR exploration distance before native acquisition."""

"""H34 positional heavy-CDR representation and outcome-blind context hierarchy."""
```

**作用**:
- CDR（互补决定区）探索距离校准
- 仅基于历史来源的 CDR 探索
- H34 位置重链 CDR 表示
- 结果盲的上下文层次结构

**文件**:
- `cdr_calibrate.py` — CDR 校准
- `cdr.py` — CDR 表示
- `infrastructure/` — 基础设施模块

**关键点**:
- 在原生采集之前冻结历史来源的探索距离
- 结果盲（outcome-blind）：不依赖结果的上下文

---

## 🔍 关键问题

### 1. **H34 是什么？**
- 出现在 discovery 和 distillation 中
- 可能是某个特定的实验项目或数据集代号
- H34b 可能是 H34 的变体

### 2. **workflows vs memory 的关系**

workflows 看起来是：
- **更高层的编排**：组合 memory 模块完成特定任务
- **特定实验流程**：针对具体项目（H34）的工作流
- **训练和蒸馏**：用于模型训练的流程

memory 是：
- **核心功能模块**：evidence, evolution, dream
- **通用能力**：可被多个 workflow 使用

### 3. **是否必需？**

从代码看：
- ⚠️ workflows 可能是为**特定实验项目**设计的
- ⚠️ 如果你不做 H34 实验或训练蒸馏，可能**不需要**
- ⚠️ 与核心 protein_memory 功能（observe, consolidate, consult, dream）**独立**

---

## 💡 建议

### 检查是否使用

让我检查 workflows 是否被其他模块使用...

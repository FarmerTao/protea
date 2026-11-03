# Protein Memory Dream 架构分析

基于代码分析，protein_memory 有 **6 个 Dream/Discovery 模块**。

---

## 📊 模块总览

| 模块 | 大小 | 状态 | 主要功能 |
|------|------|------|---------|
| trajectory_dream | 26KB | ✅ 活跃 | 主 Dream 入口，后台轨迹分析 |
| cooperative_dream | 23KB | ✅ 基础库 | 共享的假设发现和相似度计算 |
| evidence_dream | 29KB | ✅ 使用中 | 基于配对实验数据的 Dream |
| comparative_dream | 17KB | ⚠️ 使用中 | 配对动作面板的对比试验 |
| contrastive_dream | 16KB | ⚠️ 使用中 | 独立的对比记录 Dream |
| discovery | 14KB | ⚠️ 使用中 | 双路径记忆：假设 vs 验证技能 |

---

## 🏗️ 架构关系

### 依赖层次

```
trajectory_dream.py (主入口)
    ↓ 调用
┌───────────────────────────────┐
│  evidence_dream.py            │ ← 主要工作模块
│  (grounded cooperative dream) │
└───────────────────────────────┘
    ↓ 依赖
┌───────────────────────────────┐
│  cooperative_dream.py         │ ← 基础库
│  (共享工具函数)               │
└───────────────────────────────┘
    ↑ 被依赖
├─ comparative_dream.py
├─ contrastive_dream.py
└─ discovery.py
```

### 调用关系

```python
# trajectory_dream.py:373
from .trajectory_dream import NativeAgent

# evidence_dream.py:13
from .cooperative_dream import (
    interface_similarity, mean, THRESHOLD, ...
)

# comparative_dream.py:12-14
from .cooperative_dream import interface_similarity, mean, THRESHOLD
from .contrastive_dream import build_policies, choose_action
from .evidence_dream import prepare_rows, FEATURES

# contrastive_dream.py:12-14
from .cooperative_dream import THRESHOLD, group_rewards, interface_similarity
from .evidence_dream import FEATURES, prepare_rows

# discovery.py:12, 153, 203, 228
from .comparative_dream import FEATURES as OBSERVATION_FEATURES
from .cooperative_dream import interface_similarity, THRESHOLD
```

---

## 📋 详细分析

### 1️⃣ **trajectory_dream.py** — 主 Dream 入口

**位置**: `src/protein_memory/memory/trajectory_dream.py`

**作用**:
- **主入口**：后台 Dream worker 的入口点
- **队列管理**：`DreamQueue` 管理待处理的轨迹
- **触发决策**：调用 Laya 判断何时启动 Dream（`trajectory_dream_trigger` / `trajectory_cluster_trigger`）
- **执行器**：调用 `improve()` 分析轨迹并生成 skills

**关键类**:
- `DreamQueue`: 轨迹队列管理
- `DreamModel`: Laya 调用封装
- `work_once()`: 单次 worker 执行

**Laya 判断**:
- ✅ `trajectory_dream_trigger`
- ✅ `trajectory_cluster_trigger`

---

### 2️⃣ **cooperative_dream.py** — 基础工具库

**位置**: `src/protein_memory/memory/cooperative_dream.py`

**作用**:
- **基础库**：提供共享的工具函数
- **相似度计算**：`interface_similarity()` - 计算结构相似度
- **假设发现**：从配对轨迹反馈中发现规律
- **无执行器调用**：不调用 fold/MPNN/evaluator

**核心函数**:
```python
interface_similarity(a, b)  # 结构相似度
matches(record, target)     # 匹配目标
mean(values)                # 均值计算
group_rewards(...)          # 分组奖励
THRESHOLD = 0.7             # 相似度阈值
```

**被依赖**:
- evidence_dream
- comparative_dream
- contrastive_dream
- discovery

---

### 3️⃣ **evidence_dream.py** — 基于实验数据的 Dream

**位置**: `src/protein_memory/memory/evidence_dream.py`

**作用**:
- **主工作模块**：使用记录的配对治疗设计数据
- **假设生成**：从实验证据中发现规律
- **技能验证**：区分"假设"、"待验证"和"已验证技能"
- **不调用生成器**：只读取已记录的结果

**关键功能**:
```python
FEATURES = [...]                      # 观察特征定义
_conditions(record)                   # 提取条件
prepare_rows(records)                 # 准备数据行
supported_cluster_hypotheses(...)    # 支持的集群假设
compact_advice(policies)             # 紧凑建议
```

**依赖**: cooperative_dream

---

### 4️⃣ **comparative_dream.py** — 配对对比试验

**位置**: `src/protein_memory/memory/comparative_dream.py`

**作用**:
- **配对对比**：genuinely paired action panels（真实配对的动作面板）
- **假设选择**：Development selects hypotheses
- **独立验证**：Independent prospective evidence validates policy
- **不发布技能**：No trial candidate is published as confirmed Skill

**关键功能**:
```python
# 从 contrastive_dream 导入
cluster_policies()   # 集群策略
cluster_choose()     # 选择动作

# 从 evidence_dream 导入  
prepare_rows()       # 准备数据行
FEATURES             # 特征定义
```

**依赖**: cooperative_dream, contrastive_dream, evidence_dream

---

### 5️⃣ **contrastive_dream.py** — 独立对比记录

**位置**: `src/protein_memory/memory/contrastive_dream.py`

**作用**:
- **独立 Dream**：compact recorded contrasts（紧凑记录的对比）
- **规则发现**：Rule discovery, development screening
- **前瞻性评估**：Prospective efficacy（前瞻性效能）
- **三个阶段分离**：规则发现 / 开发筛选 / 前瞻性效能

**关键功能**:
```python
build_policies(...)      # 构建策略
choose_action(...)       # 选择动作
group_rewards(...)       # 分组奖励（从 cooperative_dream）
```

**依赖**: cooperative_dream, evidence_dream

---

### 6️⃣ **discovery.py** — 双路径记忆

**位置**: `src/protein_memory/memory/discovery.py`

**作用**:
- **双路径**：executable hypotheses（可执行假设） vs validated skills（验证技能）
- **JSON 程序**：Programs are JSON trees, never Python
- **无执行**：No network, native-tool execution, or model-written evidence
- **Opt-in**：需要明确选择加入

**关键功能**:
```python
# 从 comparative_dream 导入
OBSERVATION_FEATURES  # 观察特征

# 从 cooperative_dream 导入
interface_similarity()  # 接口相似度
THRESHOLD              # 阈值
```

**依赖**: comparative_dream, cooperative_dream

---

## 🔍 关键差异对比

| 维度 | trajectory_dream | evidence_dream | comparative_dream | contrastive_dream |
|------|------------------|----------------|-------------------|-------------------|
| **角色** | 主入口 + 队列 | 主工作模块 | 配对对比 | 独立对比 |
| **数据源** | 轨迹队列 | 配对实验数据 | 配对动作面板 | 紧凑记录对比 |
| **输出** | Skills | 假设 + Skills | 假设（不发布） | 规则 + 策略 |
| **执行器** | 有（replay） | 无 | 无 | 无 |
| **Laya 判断** | ✅ 触发决策 | ❌ | ❌ | ❌ |

---

## 🎯 使用场景

### trajectory_dream（主流程）
```python
# 1. 入队轨迹
evolution.dream(development=[...], protocol="antibody_crlf2")

# 2. Worker 拉取任务
queue.work_once(lane="dream")
    ↓
# 3. Laya 判断是否触发
trajectory_dream_trigger → decision: "dream" or "wait"
    ↓
# 4. 如果 "dream"，执行 improve()
improve(trajectories, ...)
    ↓
# 5. 生成 Skills
```

### evidence_dream（数据分析）
```python
# 基于已记录的实验数据
prepare_rows(records)
    ↓
supported_cluster_hypotheses(rows, target)
    ↓
compact_advice(policies)
```

### comparative_dream（对比试验）
```python
# 配对对比实验
cluster_policies(paired_panels)
    ↓
cluster_choose(state, policies)
    ↓
# 输出假设，不发布技能
```

---

## ⚠️ 潜在问题

### 1. **复杂度过高**
- 6 个模块，相互依赖
- 职责边界模糊（evidence vs comparative vs contrastive）

### 2. **命名混淆**
- "Dream" 有多种含义：
  - trajectory_dream = 轨迹分析
  - evidence_dream = 实验数据分析
  - comparative_dream = 配对对比
  - contrastive_dream = 独立对比

### 3. **未使用的模块？**
- `discovery.py` 被标记为 "Opt-in"，但没有看到明确的入口
- `comparative_dream` 和 `contrastive_dream` 的实际使用场景不明确

---

## 📌 建议

### 短期
1. **文档化**：为每个模块添加清晰的 README，说明：
   - 何时使用
   - 与其他模块的关系
   - 输入输出格式

2. **简化命名**：
   - trajectory_dream → skill_generator
   - evidence_dream → experiment_analyzer
   - comparative_dream → paired_comparator
   - contrastive_dream → independent_comparator

### 中期
3. **合并相似模块**：
   - comparative_dream + contrastive_dream → unified_comparator
   - discovery 如果未使用，考虑删除或明确其场景

### 长期
4. **重构架构**：
   - 定义清晰的接口
   - 减少模块间的循环依赖
   - 单一职责原则

---

## 总结

- **核心**: trajectory_dream（入口） + evidence_dream（主要工作）
- **基础库**: cooperative_dream（工具函数）
- **扩展**: comparative/contrastive/discovery（特定场景）
- **问题**: 复杂度高，职责边界模糊
- **建议**: 文档化 + 简化 + 重构

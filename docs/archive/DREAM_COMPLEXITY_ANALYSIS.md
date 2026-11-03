# Dream 设计复杂度分析

基于你阐述的 Dream 核心目的 vs 当前实现的对比分析。

---

## 🎯 Dream 核心目的（简洁版）

```
步骤 1: 根据轨迹提出假说
        ↓
步骤 2: 根据假说生成序列，在历史轨迹中进行回测
        ↓
步骤 3: 如果回测成功，总结成 skills 给后续使用
```

**预期复杂度**: 3 个核心步骤，1 个主模块

---

## 📊 当前实现（实际情况）

### 核心流程（trajectory_dream.py）

```python
# 1. 提出假说
def improve(development, validation, incumbent, agent, budget, candidates):
    # 调用 agent.ask('propose', ...) 生成候选 skills
    proposed = agent.ask('propose', {
        'trajectories': development,
        'current_skills': incumbent,
        'candidate_limit': candidates,
        ...
    })
    
    # 2. 回测（replay）
    for candidate in proposed['candidates']:
        validate_skills(candidate['skills'], refs)  # 验证引用
        replay_result = replay(
            tree=development,
            skills=candidate['skills'],
            choose=...,
            budget=budget
        )
        
        # 计算回测收益
        benefit = calculate_benefit(replay_result, original_result)
        
    # 3. 选择最佳 skills
    selected = max(candidates, key=lambda c: c['benefit'])
    return {'selected': selected, ...}


# 回测函数
def replay(tree, skills, choose, budget):
    """在历史轨迹中重放，使用新的 skills"""
    # 遍历轨迹树
    for node in tree['nodes']:
        # 使用 skills 选择动作
        action = choose(skills, current_view)
        # 读取历史记录的结果（不执行新的 fold/MPNN）
        recorded_outcome = node['observation']
        ...
    return replay_statistics
```

**实际复杂度**: 3 个核心函数（improve, replay, validate_skills），1 个主模块

---

## ✅ 核心流程符合预期

| 步骤 | 预期 | 实际实现 | 匹配度 |
|------|------|---------|--------|
| 1. 提出假说 | ✅ | `agent.ask('propose', ...)` | ✅ 完全匹配 |
| 2. 回测 | ✅ | `replay(tree, skills, ...)` | ✅ 完全匹配 |
| 3. 总结 skills | ✅ | `selected = max(candidates, ...)` | ✅ 完全匹配 |

**结论**: **核心流程设计合理，不复杂**

---

## ⚠️ 但是... 周边模块过于复杂

### 问题：6 个 Dream 模块，但只用了 1 个

| 模块 | 是否用于核心流程 | 作用 |
|------|-----------------|------|
| **trajectory_dream** | ✅ 是 | 主流程（propose → replay → select） |
| cooperative_dream | ❌ 否 | 工具库（相似度计算） |
| evidence_dream | ❌ 否 | 实验数据分析 |
| comparative_dream | ❌ 否 | 配对对比试验 |
| contrastive_dream | ❌ 否 | 独立对比记录 |
| discovery | ❌ 否 | 双路径记忆 |

### 核心流程只使用了 `trajectory_dream.py`

```python
# trajectory_dream.py 的核心功能
improve()           # 步骤 1 + 2 + 3
replay()            # 步骤 2 的实现
validate_skills()   # 验证 skills 引用

# 不需要其他 5 个模块！
```

---

## 🔍 详细分析：其他 5 个模块的作用

### 1. cooperative_dream.py — 工具库
```python
# 提供共享函数
interface_similarity(a, b)  # 结构相似度
matches(record, target)     # 匹配
mean(values)                # 均值
```

**问题**: 这些是通用工具函数，应该在 `utils/` 或 `similarity.py` 中，不应该叫 "dream"

### 2. evidence_dream.py — 实验数据分析
```python
# 基于配对实验数据的分析
prepare_rows(records)
supported_cluster_hypotheses(rows, target)
```

**问题**: 这是**另一种**假说生成方式，但与核心流程（trajectory → replay）是**平行的**，不是依赖关系

### 3. comparative_dream.py — 配对对比试验
```python
# 配对动作面板的对比
cluster_policies(paired_panels)
```

**问题**: 又是**另一种**假说生成方式，目的不明确

### 4. contrastive_dream.py — 独立对比记录
```python
# 独立对比记录分析
build_policies(...)
choose_action(...)
```

**问题**: 再次是**另一种**假说生成方式

### 5. discovery.py — 双路径记忆
```python
# 假设 vs 验证技能的分离
```

**问题**: 标记为 "Opt-in"，没有明确入口，可能未使用

---

## 🎯 核心问题

### **混淆了两个概念**

1. **Dream 流程**（trajectory → replay → skills）— 已经实现，不复杂
2. **假说生成方式**（多种策略）— 被拆成了 5 个模块

当前架构：
```
trajectory_dream (流程框架)
├─ evidence_dream (假说生成策略 1)
├─ comparative_dream (假说生成策略 2)
├─ contrastive_dream (假说生成策略 3)
├─ discovery (假说生成策略 4?)
└─ cooperative_dream (工具函数)
```

**应该是**:
```
dream_engine.py (流程: propose → replay → select)
    ↓ 调用
hypothesis_generator.py (多种策略)
    ├─ from_trajectories()
    ├─ from_paired_experiments()
    ├─ from_contrasts()
    └─ ...

utils/similarity.py (工具函数)
```

---

## 💡 简化建议

### 方案 A: 最小化（推荐）

**保留**:
- `trajectory_dream.py` — 主流程（propose → replay → select）

**删除**（或移到单独的 experimental/ 目录）:
- `evidence_dream.py`
- `comparative_dream.py`
- `contrastive_dream.py`
- `discovery.py`

**重命名**:
- `cooperative_dream.py` → `utils/similarity.py` 或 `dream_utils.py`

**效果**:
- 6 个模块 → 2 个模块（主流程 + 工具）
- 清晰的职责：dream_engine (流程) + utils (工具)

### 方案 B: 重构

**新架构**:
```python
# dream/
#   ├─ engine.py          # 主流程（propose → replay → select）
#   ├─ hypothesis.py      # 假说生成策略（统一接口）
#   └─ utils.py           # 工具函数

# dream/engine.py
class DreamEngine:
    def improve(self, trajectories, hypothesis_generator):
        # 1. 提出假说
        hypotheses = hypothesis_generator.propose(trajectories)
        
        # 2. 回测
        results = [self.replay(h) for h in hypotheses]
        
        # 3. 选择最佳
        return max(results, key=lambda r: r.benefit)
    
    def replay(self, hypothesis):
        # 回测实现
        ...

# dream/hypothesis.py
class HypothesisGenerator:
    def propose(self, trajectories):
        """提出假说的统一接口"""
        pass

class TrajectoryBasedGenerator(HypothesisGenerator):
    """当前的 improve() 逻辑"""
    pass

class EvidenceBasedGenerator(HypothesisGenerator):
    """evidence_dream 的逻辑"""
    pass

# 使用
engine = DreamEngine()
generator = TrajectoryBasedGenerator()  # 或其他策略
result = engine.improve(trajectories, generator)
```

---

## 📊 复杂度对比

| 指标 | 当前 | 方案 A | 方案 B |
|------|------|--------|--------|
| 模块数量 | 6 个 | 2 个 | 3 个 |
| 职责清晰度 | ⭐⭐ | ⭐⭐⭐⭐⭐ | ⭐⭐⭐⭐⭐ |
| 可维护性 | ⭐⭐ | ⭐⭐⭐⭐⭐ | ⭐⭐⭐⭐ |
| 扩展性 | ⭐⭐⭐ | ⭐⭐⭐ | ⭐⭐⭐⭐⭐ |

---

## 🎯 结论

### **核心流程不复杂，但周边过度设计**

1. ✅ **核心流程**（propose → replay → select）设计合理，符合你的 3 步目的
2. ❌ **周边模块**（5 个额外的 dream 模块）过度复杂，职责不清

### 根本问题

- **没有区分"流程"和"策略"**：6 个模块混合了流程框架和不同的假说生成策略
- **命名混乱**："Dream" 被用于描述太多不同的东西
- **未使用的代码**：部分模块可能根本没有被实际使用

### 立即行动

**短期**（推荐）:
1. 保留 `trajectory_dream.py`（主流程）
2. 将其他 5 个模块移到 `experimental/` 或直接删除
3. 重命名 `cooperative_dream.py` → `dream_utils.py`

**中期**:
4. 如果需要多种假说生成策略，统一接口（方案 B）

---

## 📝 总结

**回答你的问题：是否过于复杂？**

- **核心设计**: ✅ 不复杂，符合 3 步目的
- **整体架构**: ❌ 过于复杂，6 个模块但只用 1 个
- **建议**: 删除或隔离未使用的 5 个模块，保持简洁

# Laya 判断点必要性与冗余分析

基于 `docs/LAYA_JUDGMENT_POINTS.md` 的 6 个判断点，分析每个的必要性和可替代性。

---

## 📊 必要性评估

| # | 判断点 | 必要性 | 可替代方案 | 建议 |
|---|--------|--------|-----------|------|
| 1 | normalize | ⚠️ 低 | 规则/启发式 | **可删除** |
| 2 | lesson_sufficiency | ✅ 高 | 规则前置 + Laya | **保留（简化后）** |
| 3 | protein_applicability | ⚠️ 中 | 规则匹配 | **改为规则** |
| 4 | trajectory_dream_trigger | ⚠️ 低 | 固定策略 | **改为规则** |
| 5 | trajectory_cluster_trigger | ⚠️ 低 | 固定策略 | **改为规则** |
| 6 | laya_governance_review | ⚠️ 低 | 使用统计 | **改为规则** |

---

## 详细分析

### 1️⃣ normalize（干预类型分类）— ❌ **冗余，建议删除**

**当前任务**:
- 将用户描述文本分类为 10 个预定义类型之一
- 例如："Mutated CDR residues 25-34" → `cdr_point_mutation`

**问题**:
1. **用户已经提供了干预类型**: 在 `observe()` 调用时，用户需要传入 `intervention` 参数
2. **Laya 分类结果被忽略**: 代码中 `normalize()` 的结果只在 `confidence >= 0.8` 时使用，否则回退到 `"other"`
3. **用户描述不可靠**: 用户可能输入任意文本，Laya 很难准确分类

**可替代方案**:
```python
# 方案 A: 直接使用用户提供的 intervention（推荐）
def observe(self, *, intervention, ...):
    if intervention not in VOCABULARY:
        raise ValueError(f"intervention must be one of {VOCABULARY}")
    # 直接使用，不调用 Laya

# 方案 B: 如果必须支持自由文本，用规则匹配
def normalize_by_rules(description):
    text = description.lower()
    if "disulfide" in text:
        return "add_disulfide"
    elif "hotspot" in text or "contact" in text:
        return "change_hotspot"
    # ... 其他规则
    else:
        return "other"
```

**建议**: **删除 normalize Laya 调用**，改为：
- 要求用户在 `observe()` 时提供明确的 `intervention`
- 或用简单规则匹配自动分类

---

### 2️⃣ lesson_sufficiency（证据充分性判断）— ✅ **保留（已简化）**

**当前任务**:
- 判断一组证据是否足以生成 lesson
- 三选一：promote_prefer / promote_avoid / hold

**为什么需要 Laya**:
1. **需要人类级判断**: 
   - "5 个正面 + 2 个负面" 是否充分？
   - "3 个正面 + 0 个负面" 是否充分？
   - 纯规则难以覆盖所有情况
2. **已经简化**: 输入从 50KB-200KB → 5KB-20KB，适合小模型
3. **核心决策点**: 直接影响 lesson 生成质量

**是否可以用规则替代**:
```python
# 规则替代方案（可选）
def lesson_sufficiency_by_rules(group):
    prefer = group["prefer_count"]
    avoid = group["avoid_count"]
    net = group["net_support"]
    
    # 简单规则
    if net >= 5 and avoid == 0:
        return "promote_prefer"
    elif net <= -5 and prefer == 0:
        return "promote_avoid"
    elif abs(net) < 2:
        return "hold"
    else:
        # 边界情况仍需 Laya
        return call_laya(...)
```

**建议**: **保留 Laya**，但可以添加规则前置过滤（减少 50% Laya 调用）：
- 极端情况（net≥10 或 net≤-10 且无反例）→ 直接决策
- 边界情况 → 调用 Laya

---

### 3️⃣ protein_applicability（lesson 适用性判断）— ⚠️ **可改为规则**

**当前任务**:
- 判断历史 lesson 是否适用于当前设计任务
- 三选一：applicable / not_applicable / uncertain

**为什么可以用规则替代**:
1. **判断标准已经明确**:
   - `target_match == true`
   - `intervention_match == true`
   - `similarity_score >= 0.7`
   - `net_support >= 2`
2. **纯布尔逻辑**: 不需要语义理解
3. **Laya 调用频繁**: 每次 consult 调用 10+ 次

**规则替代方案**:
```python
def protein_applicability_by_rules(state):
    target_match = state["target_match"]
    intervention_match = state["intervention_match"]
    similarity = state["similarity_score"]
    net = state["lesson_net_support"]
    
    # 明确规则
    if target_match and intervention_match and similarity >= 0.7 and net >= 2:
        return "applicable"
    elif not target_match or not intervention_match:
        return "not_applicable"
    else:
        return "uncertain"
```

**建议**: **删除 Laya 调用，改为规则**
- 优点：快速、确定性、无需 Laya 预算
- 缺点：失去灵活性（但当前判断标准已经非常机械）

---

### 4️⃣ trajectory_dream_trigger（Dream 触发决策）— ⚠️ **可改为固定策略**

**当前任务**:
- 决定是否现在启动 Dream 分析
- 二选一：dream / wait

**为什么可以用规则替代**:
1. **固定策略更可预测**:
   - 累积 N 个新轨迹 → 触发 Dream
   - 或定时触发（每 24 小时）
2. **Laya 判断"何时足够"很主观**
3. **用户更希望控制触发时机**

**规则替代方案**:
```python
def dream_trigger_by_rules(state):
    new_count = len(state["new_events"])
    last_dream_hours = state["hours_since_last_dream"]
    
    # 固定策略
    if new_count >= 10:  # 累积 10 个新轨迹
        return "dream"
    elif last_dream_hours >= 24:  # 超过 24 小时
        return "dream"
    else:
        return "wait"
```

**建议**: **删除 Laya 调用，改为固定策略**
- 优点：可预测、用户可配置
- 缺点：无

---

### 5️⃣ trajectory_cluster_trigger（Cluster 触发决策）— ⚠️ **同 Dream trigger**

**建议**: **删除 Laya 调用，改为固定策略**

---

### 6️⃣ laya_governance_review（治理审查）— ⚠️ **可改为使用统计规则**

**当前任务**:
- 审查 lesson 是否应该继续保持 active
- 三选一：keep_active / archive / needs_review

**为什么可以用规则替代**:
1. **使用统计是客观指标**:
   - `adherence_rate < 0.3` → archive（用户不采纳）
   - `consulted_count == 0` for 30 days → archive（无人使用）
   - `age_days > 90` and `followed_count < 5` → archive（过时且无用）
2. **Laya 判断"是否过时"很困难**

**规则替代方案**:
```python
def governance_review_by_rules(record, usage):
    age_days = record["age_days"]
    consulted = usage["consulted_count"]
    followed = usage["followed_count"]
    adherence = usage["recent_adherence_rate"]
    
    # 明确规则
    if adherence < 0.3 and consulted >= 10:
        return "archive"  # 用户不采纳
    elif consulted == 0 and age_days > 30:
        return "archive"  # 无人使用
    elif age_days > 90 and followed < 5:
        return "archive"  # 过时且无用
    else:
        return "keep_active"
```

**建议**: **删除 Laya 调用，改为使用统计规则**
- 优点：客观、可解释
- 缺点：无

---

## 🎯 优化建议总结

### 立即删除（4 个）

1. **normalize** → 用户提供或规则匹配
2. **protein_applicability** → 规则匹配
3. **trajectory_dream_trigger** → 固定策略
4. **trajectory_cluster_trigger** → 固定策略
5. **laya_governance_review** → 使用统计规则

### 保留（1 个）

6. **lesson_sufficiency** → Laya 判断（已简化）
   - 可选添加规则前置过滤

---

## 📊 冗余统计

| 类型 | 数量 | 占比 |
|------|------|------|
| **可完全替代为规则** | 5 个 | 83% |
| **需要保留 Laya** | 1 个 | 17% |

---

## 💡 最终架构建议

### 当前（6 个 Laya 判断）
```
observe() → normalize [Laya]
consolidate() → lesson_sufficiency [Laya]
consult() → protein_applicability [Laya] x 10+
dream worker → trajectory_dream_trigger [Laya]
cluster worker → trajectory_cluster_trigger [Laya]
governance → laya_governance_review [Laya]
```

### 优化后（1 个 Laya 判断）
```
observe() → [用户提供 intervention]
consolidate() → [规则前置] → lesson_sufficiency [Laya]（仅边界情况）
consult() → [规则匹配]
dream worker → [固定策略]
cluster worker → [固定策略]
governance → [使用统计规则]
```

---

## 🚀 实施建议

### 阶段 1：删除明显冗余（立即）

1. **normalize** — 改为用户提供
2. **trajectory_*_trigger** — 改为固定策略（累积 N 个或定时）

### 阶段 2：规则化可确定的判断（短期）

3. **protein_applicability** — 改为规则匹配
4. **laya_governance_review** — 改为使用统计

### 阶段 3：优化保留的判断（中期）

5. **lesson_sufficiency** — 添加规则前置，减少 Laya 调用 50%

---

## 预期效果

| 指标 | 当前 | 优化后 | 改进 |
|------|------|--------|------|
| Laya 调用次数 | 每次实验 50-100 次 | 每次实验 5-10 次 | ↓ 90% |
| 422 错误风险 | 高（多个高频判断） | 低（仅 1 个判断） | ↓ 95% |
| 判断延迟 | ~1-5 秒/判断 x 50 | ~1-5 秒/判断 x 5 | ↓ 90% |
| 可预测性 | 低（依赖 Laya） | 高（规则确定） | 大幅提升 |
| 可调试性 | 难（黑盒判断） | 易（规则可审查） | 大幅提升 |

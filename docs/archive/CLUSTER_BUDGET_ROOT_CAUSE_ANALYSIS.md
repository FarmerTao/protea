# Cluster 超限根本原因分析

## 🔍 问题本质

### 实验中的情况
- **失败请求:** 251,551 字节
- **限制:** 240,000 字节
- **超出:** 11,551 字节 (4.8%)
- **包含:** 2 条已有技能 + 最多 3 个支持案例

### 根本原因：Prompt 设计问题

#### 1. **System Prompt 太长** ⚠️
看 `skill_failure.py` 的 system prompt：
- 98 行文本
- 包含大量示例和格式说明
- **估算:** ~3,500 tokens (~14,000 bytes)

#### 2. **Supporting Cases 信息过载** ⚠️
每个支持案例包含：
```python
{
    "task_intent": "...",
    "quality_score": 0.x,
    "key_insight": "...",
    "approach": "... (最多 200 tokens)",
    "protein_evidence": {
        "candidates": [...],  # 完整候选列表
        "events": [...],      # 完整事件
        "clusters": [...],    # 聚类信息
        "clustering": {...}   # 聚类详情
    }
}
```

**问题:** 
- `protein_evidence` 通过 `compact()` 但仍然很大
- 3 个案例 × 每个 ~20KB = **60KB**
- 2 个技能 × 每个 ~30KB = **60KB**
- System prompt = **14KB**
- 当前案例 = **100KB+**
- **总计:** 234KB → 加上格式化 JSON → **251KB** ✗

---

## 💡 根本解决方案（按优先级）

### 方案 1: 精简 System Prompt（立即见效）⭐⭐⭐

#### 当前问题
```markdown
## Pitfalls
- <specific dead end, failed approach, or mistake> — <what went wrong and how to avoid it>

Rules:
- **Markdown formatting**: `##` headings, numbered steps, bullet sub-items, backtick code fences. Mandatory.
- **Length limit**: MUST stay within **2000 tokens**.
- **Potential Steps**: Include ONLY steps with demonstrable forward progress...
(大量重复说明)
```

#### 精简后
```markdown
## Pitfalls
- <dead end> — <what went wrong>

Rules: Markdown format, max 2000 tokens, only include verified steps.
```

**预期减少:** 2,000+ tokens → 500 tokens = **省 6KB** ✅

---

### 方案 2: Supporting Cases 只给摘要（最大收益）⭐⭐⭐⭐⭐

#### 当前
```python
{
    "task_intent": "Design IL6 binder",
    "approach": "Used MPNN with... (200 tokens)",
    "protein_evidence": {
        "candidates": [30个候选],  # ← 这里最大
        "events": [50个事件],
        "clusters": [...],
        "clustering": {...}
    }
}
```

#### 应该是
```python
{
    "case_id": "abc123",
    "summary": "IL6 binder design: MPNN + Rosetta, 30 candidates, best loss 1.77",
    "outcome": "partial_success",
    "key_learning": "Gate-controlled sampling reduced false positives by 40%"
}
```

**为什么模型需要完整 protein_evidence？**
- ❌ 不需要！模型只需要知道"这个案例教会了什么"
- ❌ 30 个候选的详细序列对提取技能无帮助
- ✅ 只需要：目标、方法、结果、关键洞察

**预期减少:** 60KB → 5KB = **省 55KB** ✅✅✅

---

### 方案 3: 已有技能只给元数据（中等收益）⭐⭐⭐⭐

#### 当前
```python
{
    "index": 0,
    "name": "Skill name",
    "description": "...",
    "content": "完整的 Markdown（2000 tokens）",  # ← 太多
    "confidence": 0.7,
    "applicability": {
        "domain": "protein_design",
        "target": "IL6",
        "protocol": "binder_design",
        "conditions": {...},  # 完整条件
        "transfer_status": {...}  # 完整迁移状态
    },
    "supporting_cases": [3个完整案例]  # ← 也太多
}
```

#### 应该是（用于判断是否相关）
```python
{
    "index": 0,
    "name": "Skill name",
    "description": "...",  # 保留，用于匹配
    "content_summary": "Steps: 5, Pitfalls: 3",  # 浓缩
    "confidence": 0.7,
    "applicability": {
        "domain": "protein_design",
        "target": "IL6",  # 只保留关键字段
        "protocol": "binder_design"
    },
    "evidence_count": 5  # 而不是完整的 supporting_cases
}
```

**预期减少:** 60KB → 10KB = **省 50KB** ✅✅✅

---

### 方案 4: 分阶段提取（最优雅）⭐⭐⭐⭐⭐

#### 当前（一次性）
```
System Prompt (14KB)
+ 当前案例 (100KB)
+ 2 个已有技能完整内容 (60KB)
+ 3 个支持案例完整内容 (60KB)
= 234KB → 超限
```

#### 改为两阶段

**Phase 1: 判断相关性（小请求）**
```python
# 只给技能元数据
{
    "current_case_summary": "IL6 binder, 30 candidates, best loss 1.77",
    "existing_skills": [
        {"index": 0, "name": "...", "description": "...", "applies_to": "IL6"},
        {"index": 1, "name": "...", "description": "...", "applies_to": "general"}
    ]
}

# 模型返回
{
    "relevant_skill_indices": [0],  # 只有 skill[0] 相关
    "needs_new_skill": false
}
```
**请求大小:** 20KB ✅

**Phase 2: 更新相关技能（小请求）**
```python
# 只给相关的 1 个技能 + 精简支持案例
{
    "current_case": {...},  # 完整
    "skill_to_update": {
        "index": 0,
        "content": "..."  # 完整内容
    },
    "supporting_evidence": [
        {"case_id": "...", "summary": "..."}  # 精简
    ]
}
```
**请求大小:** 150KB ✅

**总请求:** 20KB + 150KB = 170KB < 240KB ✅✅✅

---

## 📊 各方案对比

| 方案 | 实施难度 | 减少字节 | Token 节省 | 立即见效 | 推荐 |
|------|---------|---------|-----------|---------|------|
| 1. 精简 System Prompt | 简单 | -6KB | -1,500 | ✅ | ⭐⭐⭐ |
| 2. Supporting Cases 摘要 | 中等 | -55KB | -13,750 | ✅ | ⭐⭐⭐⭐⭐ |
| 3. 已有技能元数据 | 简单 | -50KB | -12,500 | ✅ | ⭐⭐⭐⭐ |
| 4. 分阶段提取 | 困难 | -80KB | -20,000 | ❌ | ⭐⭐⭐⭐⭐ |
| **组合 1+2+3** | **中等** | **-111KB** | **-27,750** | **✅** | **⭐⭐⭐⭐⭐** |

---

## 🎯 推荐实施方案

### 快速修复（1-2 小时）：方案 1 + 2 + 3

#### 1. 精简 skill_failure.py prompt
```python
# 从 98 行 → 50 行
AGENT_SKILL_FAILURE_EXTRACT_SYSTEM_PROMPT = """\
Extract failure insights from failed cases.

Input:
1. New failed cases (quality_score < 0.5)
2. Existing skills (with index numbers)

Output format (Markdown):
## Potential Steps
1. <action> — <method> — <check>

## Pitfalls  
- <dead end> — <avoid by>

Rules:
- Max 2000 tokens
- Only verified steps
- Specific pitfalls only

Operations: add / update / none
Confidence: new=0.5, update=+0.05, contradict=-0.15

Reply with JSON only.
"""
```

#### 2. 创建 `compact_case_for_skill_extraction()`
```python
def compact_case_for_skill_extraction(case: AgentCase) -> dict:
    """Ultra-compact case summary for skill extraction context."""
    return {
        "case_id": case.id,
        "task_intent": case.task_intent[:100],  # 截断
        "outcome": "success" if case.quality_score >= 0.5 else "failed",
        "key_metric": case.quality_score,
        "key_insight": case.key_insight[:200] if case.key_insight else None,
        # 不包含 protein_evidence！
    }
```

#### 3. 创建 `compact_skill_for_matching()`
```python
def compact_skill_for_matching(skill: AgentSkill) -> dict:
    """Minimal skill info for relevance matching."""
    return {
        "index": skill.index,
        "name": skill.name,
        "description": skill.description[:300],  # 截断
        "confidence": skill.confidence,
        "domain": skill.applicability.get("domain"),
        "target": skill.applicability.get("target"),
        "evidence_count": len(skill.source_case_ids or []),
        # 不包含完整 content！
    }
```

#### 4. 更新 skill_ops.py
```python
# 在 _format_existing_skills() 中
for skill in existing_records:
    # 不发送完整 content，只发送摘要
    item = compact_skill_for_matching(skill)
    
    # supporting_cases 也用摘要
    if case_map:
        item["recent_cases"] = [
            compact_case_for_skill_extraction(case_map[sid])
            for sid in skill.source_case_ids[-3:]
            if str(sid) in case_map
        ]
```

---

## 📈 预期效果

### Before
```
System Prompt:     14 KB
Current Case:     100 KB
2 × Skills:        60 KB (完整 content + applicability)
3 × Support:       60 KB (完整 protein_evidence)
Formatting:        17 KB
----------------------------
Total:            251 KB ✗ (超限 11KB)
```

### After (方案 1+2+3)
```
System Prompt:      7 KB  (精简 50%)
Current Case:     100 KB  (不变)
2 × Skills:        10 KB  (只元数据)
3 × Support:        5 KB  (只摘要)
Formatting:        10 KB
----------------------------
Total:            132 KB ✅ (省 119KB, 剩余 108KB 余量)
```

---

## 🚀 实施优先级

### 立即做（今天）
1. ✅ 精简 skill_failure.py system prompt
2. ✅ 创建 compact_case_for_skill_extraction()
3. ✅ 创建 compact_skill_for_matching()

### 明天做
4. ✅ 更新 skill_ops.py 使用新压缩函数
5. ✅ 同步更新 skill_success.py（成功路径）

### 下周做（如果还不够）
6. ⏭️ 实施两阶段提取（方案 4）

---

## 🎓 关键洞察

**渐进式裁剪是好的，但不如一开始就不发送无用信息！**

- ❌ 错误思路：发送所有信息 → 超限 → 裁剪
- ✅ 正确思路：只发送模型需要的信息

**模型真正需要什么？**
- ✅ 当前案例的详细内容
- ✅ 已有技能的"主题"（名称+描述）
- ✅ 支持案例的"结论"（学到了什么）
- ❌ 不需要 30 个候选的完整序列
- ❌ 不需要 50 个事件的详细记录
- ❌ 不需要完整的聚类信息


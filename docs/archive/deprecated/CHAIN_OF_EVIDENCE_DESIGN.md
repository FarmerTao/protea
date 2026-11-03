# Chain-of-Evidence 实现方案：Skills with Evidence References

## 📋 方案总览

将 **Chain-of-Evidence** 思想引入 Protein Memory，使每个技能都附带：
1. **原始证据引用** - 可追溯的案例和编辑记录
2. **证据等级** - 决定技能可指导多强的决策
3. **适用性条件** - 明确何时可以使用
4. **验证历史** - 支持与反例的记录

---

## 🎯 核心价值

### 当前问题

```python
# 现状：技能描述是文本
skill = {
    "content": "CDR3 mutations beyond 5 residues tend to fail",
    "source_case_ids": ["ac_20261027_00000003", ...],
    # ❌ 无法追溯到具体证据
    # ❌ 不知道是单次观察还是稳健经验
    # ❌ 无法重建原始编辑
}
```

### 改进后

```python
skill = {
    "content": "CDR3 mutations beyond 5 residues tend to fail",
    "evidence_level": "conditional_experience",  # 证据等级
    "evidence_refs": [  # 可追溯的证据
        {
            "id": "ev_001",
            "case_id": "ac_20261027_00000003",
            "kind": "supporting",
            "edit": {"position": 102, "from": "D", "to": "F"},
            "parent_sequence": "EVQLV...",
            "child_sequence": "EVQLV...",
            "loss_change": -2.3,
            "structure_path": "/path/to.pdb"
        }
    ],
    "applicability": {
        "conditions": {
            "parent_cdr3_length": {"min": 10, "max": 20},
            "existing_residue_at_position": {"not": ["F"]}
        }
    }
}
```

---

## 📊 证据等级分层

| 等级 | 可形成的记忆 | 所需证据 |
|------|-------------|---------|
| **单次观察** | 在这个父代上，这组突变使预测 loss 降低 | 完整父子序列、成功评分、运行记录 |
| **稳健观察** | 这个改善在重复预测下仍存在 | 独立重评及波动范围 |
| **条件性经验** | 对满足这些条件的父代，这类编辑较有希望 | 多个父代上的支持与反例 |
| **可复用技能** | 在明确适用范围内，执行这套策略能稳定改善结果 | 独立测试和策略消融 |

---

## 🏗️ 实现设计

### 1. 数据结构

```python
from enum import Enum

class EvidenceLevel(Enum):
    SINGLE_OBSERVATION = "single_observation"
    ROBUST_OBSERVATION = "robust_observation"
    CONDITIONAL_EXPERIENCE = "conditional_experience"
    REUSABLE_SKILL = "reusable_skill"

class EvidenceReference:
    """单个证据引用"""
    id: str
    case_id: str
    kind: str  # "supporting" | "counterexample" | "neutral"
    edit: dict  # {"position": 102, "from": "D", "to": "F"}
    parent_sequence: str
    child_sequence: str
    outcome: dict
    artifacts: dict
    
    def reconstruct_edit(self) -> list[dict]:
        """从父子序列重建完整编辑"""
        
    def is_applicable_to(self, current_parent: str) -> tuple[bool, str]:
        """检查是否适用于当前父代"""
```

### 2. 适用性验证流程

```mermaid
flowchart LR
    A[检索历史案例] --> B[核验来源和实际编辑]
    B --> C[检查当前父代是否适用]
    C --> D[注入带条件的证据]
    D --> E[生成并评估候选]
    E --> F[追加支持或反例]
    F --> A
```

### 3. 三步验证

```python
class ApplicabilityValidator:
    def validate_before_use(self, skill, context):
        # Step 1: 验证证据链完整性
        chain_validation = skill.validate_evidence_chain()
        
        # Step 2: 检查适用性
        # - 位置是否存在？
        # - 原残基是否匹配？
        # - 序列相似度是否足够？
        applicability = skill.check_applicability(context)
        
        # Step 3: 生成带证据的注入内容
        injection = self._generate_injection(skill, context)
        
        return injection
```

### 4. 注入内容示例

```
# Skill: CDR3 mutation strategy

## Evidence Level: conditional_experience
Supported by 8 applicable evidence references.

## Historical Observations
- Case ac_20261027_00000003: Edit D102F
  Parent: ...EVQLVD...
  Outcome: {"loss_change": -2.3, "success": True}
  Kind: supporting

- Case ac_20261027_00000015: Edit K105R
  Outcome: {"loss_change": +0.5, "success": False}
  Kind: counterexample

## Why Relevant to Current Parent
- Sequence similarity: 0.85
- Applicable evidence: 80%
- Position compatibility: verified

## Uncertainties
- This is conditional_experience level evidence
- 2 evidence refs not applicable (different CDR length)
- Independent validation: needed
```

---

## 💾 数据库 Schema

```sql
-- 证据引用表
CREATE TABLE skill_evidence_refs (
    skill_id TEXT,
    evidence_id TEXT,
    case_id TEXT,
    kind TEXT,
    edit_json TEXT,
    parent_sequence TEXT,
    child_sequence TEXT,
    outcome_json TEXT,
    artifacts_json TEXT,
    PRIMARY KEY (skill_id, evidence_id)
);

-- 技能使用追踪
CREATE TABLE skill_usage (
    skill_id TEXT,
    timestamp TEXT,
    context_json TEXT,
    candidates_generated INTEGER,
    skill_edits_used INTEGER,
    usage_rate REAL
);

-- 技能验证历史
CREATE TABLE skill_validation (
    skill_id TEXT,
    timestamp TEXT,
    validation_type TEXT,
    result TEXT,
    details_json TEXT
);
```

---

## 🚀 实施路线图

### Phase 1: 核心基础设施 (1 周)
1. 实现 `EvidenceReference` 类
2. 实现 `SkillWithEvidence` 类
3. 扩展数据库 schema
4. 修改 Dream 自动提取证据

### Phase 2: 适用性验证 (1 周)
5. 实现 `ApplicabilityValidator`
6. 集成到技能检索流程
7. 生成带证据的注入内容

### Phase 3: 追踪与反馈 (1 周)
8. 实现 `SkillUsageTracker`
9. 追踪使用与结果
10. 自动更新证据引用

### Phase 4: 评估与优化 (ongoing)
11. A/B 测试：有证据 vs 无证据
12. 配对实验：评估收益
13. 逐步提升证据等级要求

---

## 📋 最小可行链路（优先实现）

按照你提出的优先顺序：

1. ✅ **原始证据记录**
   - 存储完整父子序列
   - 保存编辑、结构、MSA 引用
   - 记录运行版本和配置

2. ✅ **编辑重建**
   - `reconstruct_edit()` 从序列比对提取
   - 验证声明编辑与实际编辑一致
   - 处理多突变情况

3. ✅ **适用性检查**
   - `is_applicable_to()` 检查位置、残基、相似度
   - 返回详细的不适用原因
   - 支持条件性判断

4. ✅ **记忆使用核验**
   - 追踪哪些技能被使用
   - 记录实际编辑是否来自技能
   - 收集使用效果反馈

---

## 🔬 评估方案

### 多维度评估

| 评估问题 | 检查内容 |
|---------|---------|
| **记忆是否可信？** | 编辑能否重建，评分是否成功，判断是否超出证据 |
| **记忆是否适用？** | 当前父代是否满足条件，有无重复或未来信息泄漏 |
| **记忆是否被使用？** | 候选实际编辑是否对应所引用案例 |
| **使用是否有帮助？** | 关闭、开启记忆的配对试验结果 |

### 配对实验设计

```python
# 实验组：使用 evidence-backed skills
run_with_evidence_skills(parent, max_cycles=10)

# 对照组：不使用 skills 或使用无证据 skills  
run_without_evidence(parent, max_cycles=10)

# 比较：
# - 最终 loss
# - 收敛速度
# - 失败率
# - 编辑多样性
```

---

## 💡 关键优势

### 1. 可追溯性

```python
# 任何时候都能回答：
skill.evidence_refs[0].case_id  # 来自哪个案例
skill.evidence_refs[0].parent_sequence  # 原始父代
skill.evidence_refs[0].reconstruct_edit()  # 实际编辑是什么
```

### 2. 防止过度泛化

```python
# 单次偶然改善不会变成"普遍规律"
if skill.evidence_level == EvidenceLevel.SINGLE_OBSERVATION:
    # 只能用于非常相似的父代
    require_similarity > 0.9
```

### 3. 适用性明确

```python
# 明确告诉用户为什么这个技能相关
injection = f"""
Why relevant:
- Your parent at position 102 is 'D' (matches historical)
- Your CDR3 length is 12 (within historical range 10-15)
- Sequence similarity to historical parents: 0.87

Uncertainties:
- Only tested on 3 different parents
- No independent validation yet
"""
```

### 4. 持续改进

```python
# 每次使用都积累新证据
new_evidence = track_outcome(skill_id, parent, child, outcome)
skill.evidence_refs.append(new_evidence)

# 证据积累到阈值 → 自动升级
if len(skill.evidence_refs) >= 10:
    skill.evidence_level = EvidenceLevel.REUSABLE_SKILL
```

---

## 🎯 与当前架构集成

### 在 `case_learning.py` 中

```python
def extract_agent_skill(self, cases, lane):
    # 1. 原有 LLM 提炼
    skill_content = agent.ask(...)
    
    # 2. 新增：构建证据引用
    evidence_refs = []
    for case in cases:
        parent_seq = extract_parent_sequence(case)
        child_seq = extract_child_sequence(case)
        edits = reconstruct_edits(parent_seq, child_seq)
        
        for edit in edits:
            evidence_refs.append(EvidenceReference(
                case_id=case["id"],
                edit=edit,
                parent_sequence=parent_seq,
                child_sequence=child_seq,
                outcome=case["outcome"],
                artifacts=case.get("artifact_refs", [])
            ))
    
    # 3. 新增：确定证据等级
    evidence_level = determine_evidence_level(evidence_refs)
    
    # 4. 新增：验证证据链
    skill = SkillWithEvidence(
        content=skill_content,
        evidence_refs=evidence_refs,
        evidence_level=evidence_level,
    )
    
    validation = skill.validate_evidence_chain()
    
    # 5. 存储时包含证据
    self.publish(skill, lane)
```

### 在使用技能时

```python
# 检索技能
skills = retrieve_relevant_skills(current_context)

# 验证并注入
for skill in skills:
    validator = ApplicabilityValidator()
    result = validator.validate_before_use(skill, current_context)
    
    if result["should_use"]:
        inject_into_prompt(result["injection"])
        track_usage(skill.id, current_context)
```

---

## 📚 参考

- **Chain-of-Evidence 论文**：每个判断都要能追溯到证据
- **IL6 实验教训**：缺少 `from` 残基导致无法验证适用性
- **证据分层思想**：不同强度的证据支持不同强度的结论

---

## ✅ 总结

这个方案：

1. ✅ **完全兼容当前架构** - 扩展而非替换
2. ✅ **最小可行路径清晰** - 证据记录 → 重建 → 验证 → 追踪
3. ✅ **可渐进实施** - 先实现基础，逐步添加评估
4. ✅ **解决实际痛点** - IL6 实验中遇到的所有问题
5. ✅ **支持持续改进** - 每次使用都积累证据

**建议从 Phase 1 开始实施，用 1-2 周完成最小可行链路！**

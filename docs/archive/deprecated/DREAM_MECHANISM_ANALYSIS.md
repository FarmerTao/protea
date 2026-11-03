# Dream 机制对比分析：你的实现 vs Google SLEEP

## 架构对比

### Google SLEEP Framework
```
Active Phase (Wake)
  ↓ 短期记忆存储
Sleep Phase
  ├─ Memory Consolidation (参数扩展)
  │  ├─ MoE 低秩专家解锁
  │  └─ Upward distillation (知识种子)
  ├─ Self-Improvement (合成梦境)
  │  ├─ Random expert activation
  │  ├─ Synthetic data generation
  │  └─ Reward-based filtering
  └─ Parameter Integration
```

### 你的 Protein Memory Dream
```
Case Collection (Wake)
  ↓ 案例积累 (short-term)
Dream Lane
  ├─ Cluster: 生物+语义聚类
  ├─ Dream: LLM 技能提炼
  │  ├─ 回顾冲突
  │  ├─ 提出改进
  │  └─ 生成可复用技能
  └─ Skill Publication (long-term)
```

---

## 相似之处 ✅

### 1. **分离的巩固阶段**
- **SLEEP**: 明确的 sleep phase，暂停新输入
- **你的**: Dream lane 作为后台异步处理，不干扰新案例收集
- ✅ **都实现了 wake/sleep 分离**

### 2. **记忆压缩与抽象**
- **SLEEP**: Upward distillation 将短期记忆压缩成参数
- **你的**: 从多个案例中提炼通用技能（压缩 15 个案例 → 1 个技能）
- ✅ **都是压缩性学习**

### 3. **避免灾难性遗忘**
- **SLEEP**: 低秩专家 + 参数隔离
- **你的**: 主题化技能管理 + 只退役同主题技能
- ✅ **都有防遗忘机制**

### 4. **质量把关**
- **SLEEP**: Reward-based filtering
- **你的**: Laya 判别 + biological gating
- ✅ **都有质量筛选**

---

## 关键差异与改进空间

### ❌ 差异 1: **缺少合成数据生成 (Synthetic Dreaming)**

**SLEEP 的做法**:
```python
# 随机激活专家组合 → 生成新的合成样本 → 用奖励过滤
synthetic_samples = generate_with_random_experts()
filtered = [s for s in synthetic_samples if reward(s) > threshold]
train_on(filtered)  # 改进模型的泛化能力
```

**你的现状**:
- Dream 只从**已有案例**中提炼
- **没有生成新的假设性场景**
- 无法探索训练数据边界之外的知识

**改进建议 🎯**:
```python
# 在 Dream lane 中添加 "合成梦境" 阶段
def dream_synthetic_cases(existing_skills, protocol):
    """生成假设性设计案例用于探索边界"""
    
    # 1. 从现有技能中识别冲突或gap
    conflicts = identify_conflicts(existing_skills)
    gaps = identify_knowledge_gaps(existing_skills)
    
    # 2. 生成假设性案例
    synthetic_cases = []
    for conflict in conflicts:
        # 生成测试边界条件的案例
        case = generate_boundary_case(
            scenario=conflict.description,
            constraints=conflict.applicability
        )
        synthetic_cases.append(case)
    
    # 3. 用 Laya 判别 + 生物规则验证合理性
    validated = [c for c in synthetic_cases 
                 if validate_biological_plausibility(c)]
    
    # 4. 将合成案例标记为 "hypothetical" 并存储
    return store_as_hypothetical(validated)
```

**预期效果**:
- 探索 "如果 CDR3 突变超过 5 个氨基酸会怎样？"
- 生成边界条件测试案例
- 发现现有技能的盲区

---

### ❌ 差异 2: **缺少参数级别的梯度优化**

**SLEEP 的做法**:
- 通过 MoE 专家参数扩展
- 低秩适应（类似 LoRA）
- 实际改变模型权重

**你的现状**:
- 技能存储为**文本文档** (SKILL.md)
- 每次使用时作为 prompt context
- **不改变 LLM 本身的参数**

**为什么这是问题**:
- Context window 限制（无法放入太多技能）
- 每次推理都要重新处理技能文本
- 知识未真正"固化"到模型中

**改进建议 🎯**:

```python
# 方案 A: LoRA 风格的技能固化
class SkillAdapter:
    """将高频技能固化为模型适配器"""
    
    def consolidate_mature_skills(self, skills):
        """将成熟技能（revision > 5, 应用次数 > 10）固化"""
        mature = [s for s in skills 
                  if s['revision'] > 5 and s['usage_count'] > 10]
        
        # 生成 fine-tuning dataset
        training_data = []
        for skill in mature:
            # 从 source_cases 生成训练样本
            for case in skill['source_case_ids']:
                training_data.append({
                    'input': case.initial_state,
                    'output': case.outcome,
                    'skill_guidance': skill.content
                })
        
        # Fine-tune 一个小的 LoRA adapter
        adapter = train_lora_adapter(training_data)
        
        # 存储 adapter 与技能关联
        return save_adapter(adapter, skill_ids=[s.id for s in mature])

# 方案 B: 向量化技能索引
class VectorizedSkillMemory:
    """将技能向量化，RAG 式检索"""
    
    def embed_skills(self, skills):
        """将技能嵌入到向量空间"""
        embeddings = {}
        for skill in skills:
            # 生成技能的密集向量表示
            vec = encode_skill(
                description=skill.description,
                content=skill.content,
                applicability=skill.applicability
            )
            embeddings[skill.id] = vec
        
        # 存储到向量数据库
        self.vector_db.upsert(embeddings)
    
    def retrieve_relevant(self, current_context, top_k=3):
        """检索最相关的技能"""
        query_vec = encode_context(current_context)
        results = self.vector_db.search(query_vec, limit=top_k)
        return [self.skills[r.id] for r in results]
```

**推荐**: 先实现方案 B（向量化检索），因为：
- 不需要改模型权重（风险低）
- 可以扩展到无限技能（不受 context 限制）
- 只检索相关技能（高效）

---

### ❌ 差异 3: **缺少周期性触发机制**

**SLEEP 的做法**:
- 明确的 sleep 周期（例如每处理 N 个样本后 sleep）
- Adaptive sleep 频率（根据遗忘率调整）

**你的现状**:
- Dream lane **持续后台运行**
- 没有明确的"何时该 sleep"的策略
- 可能在知识还不够时就 dream，或积累太多才 dream

**改进建议 🎯**:

```python
class AdaptiveDreamScheduler:
    """自适应 Dream 调度器"""
    
    def __init__(self):
        self.novelty_threshold = 0.7  # 新奇度阈值
        self.case_buffer_min = 10     # 最少案例数
        self.case_buffer_max = 50     # 最多案例数
        self.last_dream_time = time.time()
        self.min_dream_interval = 3600  # 最短间隔 1 小时
    
    def should_dream(self, pending_cases, current_skills):
        """决定是否应该触发 Dream"""
        
        # 条件 1: 案例数量
        if len(pending_cases) < self.case_buffer_min:
            return False, "insufficient_cases"
        
        if len(pending_cases) >= self.case_buffer_max:
            return True, "buffer_full"
        
        # 条件 2: 时间间隔
        if time.time() - self.last_dream_time < self.min_dream_interval:
            return False, "too_soon"
        
        # 条件 3: 新奇度评估
        novelty_score = self.assess_novelty(pending_cases, current_skills)
        if novelty_score > self.novelty_threshold:
            return True, f"high_novelty({novelty_score:.2f})"
        
        return False, "low_novelty"
    
    def assess_novelty(self, cases, skills):
        """评估案例的新奇度"""
        novelty_scores = []
        
        for case in cases:
            # 检查案例是否与现有技能不匹配
            matching_skills = [s for s in skills 
                             if matches_applicability(case, s)]
            
            if not matching_skills:
                novelty_scores.append(1.0)  # 完全新颖
            else:
                # 检查案例是否违反现有技能的假设
                conflicts = [s for s in matching_skills 
                           if contradicts(case, s)]
                novelty_scores.append(len(conflicts) / len(matching_skills))
        
        return sum(novelty_scores) / len(novelty_scores) if novelty_scores else 0.0
```

**集成到现有代码**:
```python
# 在 case_learning.py 的 work() 方法中
def work(self, clusterer, agent):
    scheduler = AdaptiveDreamScheduler()
    
    originals = self.cases()
    should_run, reason = scheduler.should_dream(originals, self.skills())
    
    if not should_run:
        return [dict(lane=lane, status="deferred", reason=reason) 
                for lane in LANES]
    
    # 继续现有的 Dream 流程...
```

---

### ❌ 差异 4: **缺少遗忘率监控**

**SLEEP 的做法**:
- 持续监控旧知识的性能下降
- 当检测到遗忘时，触发额外的 consolidation

**你的现状**:
- 没有跟踪技能的"健康度"
- 不知道某个技能是否仍然有效
- Retired 技能无法复活

**改进建议 🎯**:

```python
class SkillHealthMonitor:
    """监控技能质量和适用性"""
    
    def monitor_skill_health(self, skill, recent_cases):
        """评估技能在新案例上的表现"""
        
        applicable_cases = [c for c in recent_cases 
                          if matches_applicability(c, skill)]
        
        if not applicable_cases:
            return dict(
                skill_id=skill.id,
                health='unknown',
                applicable_count=0
            )
        
        # 检查技能是否仍然准确
        successes = 0
        failures = 0
        
        for case in applicable_cases:
            outcome = case.outcome
            predicted = skill.expected_outcome(case.conditions)
            
            if matches(outcome, predicted):
                successes += 1
            else:
                failures += 1
        
        accuracy = successes / (successes + failures)
        
        if accuracy < 0.5:
            status = 'degraded'  # 需要更新或退役
        elif accuracy < 0.7:
            status = 'declining'  # 需要监控
        else:
            status = 'healthy'
        
        return dict(
            skill_id=skill.id,
            health=status,
            accuracy=accuracy,
            applicable_count=len(applicable_cases),
            action='reconsolidate' if status == 'degraded' else 'monitor'
        )
```

**存储健康度数据**:
```sql
-- 在 case-learning.sqlite3 中添加表
CREATE TABLE skill_health (
    skill_id TEXT,
    timestamp TEXT,
    health_status TEXT,
    accuracy REAL,
    applicable_cases INTEGER,
    recommended_action TEXT
);
```

---

### ✅ 差异 5: **你有的 SLEEP 没有的**

#### 1. **双通道设计 (Cluster + Dream)**
- **优势**: Cluster 提供结构化分组，Dream 提供创造性综合
- **SLEEP 没有**: 只有单一的 consolidation 过程
- ✅ **保持这个设计**

#### 2. **主题化技能管理**
- **优势**: 防止跨领域干扰
- **SLEEP**: 通过 MoE 隔离，但粒度更粗
- ✅ **你的方案更细粒度**

#### 3. **生物规则 gating**
- **优势**: 领域特定的质量把关
- **SLEEP**: 通用的 reward model
- ✅ **领域定制化更好**

---

## 综合改进路线图

### Phase 1: 立即改进 (1-2周)
1. ✅ **自适应 Dream 调度**
   - 实现 `AdaptiveDreamScheduler`
   - 基于新奇度和案例数量触发

2. ✅ **技能健康监控**
   - 实现 `SkillHealthMonitor`
   - 定期评估技能质量

### Phase 2: 中期增强 (1个月)
3. ✅ **向量化技能检索**
   - 实现 `VectorizedSkillMemory`
   - 替代当前的全文本 prompt context

4. ✅ **合成案例生成**
   - 实现边界条件探索
   - 生成假设性测试案例

### Phase 3: 长期优化 (3个月)
5. ✅ **LoRA 技能适配器**
   - 将成熟技能固化为模型参数
   - 减少推理时的 context 开销

6. ✅ **跨项目技能迁移**
   - 识别可迁移的通用技能
   - 建立技能库生态

---

## 优先级排序

### 🔥 最高优先级
1. **自适应 Dream 调度** - 解决"何时 dream"的问题
2. **技能健康监控** - 防止技能退化

### 🎯 高优先级
3. **向量化技能检索** - 扩展性和效率

### 💡 中优先级
4. **合成案例生成** - 知识边界探索

### 🚀 长期目标
5. **LoRA 适配器** - 模型级固化
6. **技能迁移** - 生态建设

---

## 总结

**你的 Dream 机制已经相当接近 SLEEP 的核心思想**：
- ✅ Wake/Sleep 分离
- ✅ 记忆压缩
- ✅ 防遗忘机制
- ✅ 质量把关

**但还缺少**：
- ❌ 合成数据生成（探索边界）
- ❌ 参数级固化（真正的学习）
- ❌ 自适应调度（何时 dream）
- ❌ 健康监控（防止退化）

**建议从自适应调度和健康监控开始**，因为：
1. 实现相对简单
2. 立即可见的效果
3. 为后续改进打基础

需要我帮你实现哪个改进？

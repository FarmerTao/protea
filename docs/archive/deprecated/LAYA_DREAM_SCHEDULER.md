# Laya-Based Adaptive Dream Scheduler

## 概述

使用 **Laya 判别式推理**来决定何时触发 Dream 巩固，替代基于启发式规则的调度器。

## 为什么用 Laya？

### 传统启发式调度的问题

```python
# 传统方法：简单规则
if len(cases) > 50:
    return True, "buffer_full"
elif novelty_score > 0.7:  # 如何计算？
    return True, "high_novelty"
```

**问题**：
- 📊 **Novelty 难以量化** - 什么算"新颖"？
- 🎯 **阈值难调** - 0.7 还是 0.6？依据是什么？
- 🔧 **规则脆弱** - 边界情况多，维护困难

### Laya 的优势

```python
# Laya 方法：语义理解
question = "Does this skill cover this case?"
result = laya.judge(skill_text, case_text)
# → 直接理解内容，不需要手工特征
```

**优势**：
- ✅ **语义理解** - 理解技能和案例的实际含义
- ✅ **一致性** - 与 clustering 使用相同的判别器
- ✅ **可解释** - 每个决策都有明确原因
- ✅ **自适应** - Laya 本身会随模型改进

---

## 工作原理

### 决策流程

```
待处理案例 (pending_cases)
    ↓
[Guard: 案例数量 < min_cases?] → defer
    ↓
[Guard: 距上次 Dream < min_interval?] → defer
    ↓
[Force: 案例数量 >= max_cases?] → dream!
    ↓
[Laya 评估每个案例]
    ├─ 问题1: "现有技能是否覆盖此案例？"
    │   └─ 否 → 标记为 novel
    │
    └─ 问题2: "此案例是否与技能冲突？"
        └─ 是 → 标记为 conflict
    ↓
[决策逻辑]
    ├─ novel_fraction >= 0.6? → dream!
    └─ conflict_fraction >= 0.4? → dream!
    ↓
defer (等待更多信号)
```

### Laya 判断示例

#### 判断 1: 技能覆盖度

**问题**：
```
Does the following skill adequately cover the scenario described in the case?

Skill:
"Multi-cycle VHH affinity maturation workflow utilizing CDR full redesign 
and point mutation steps for IL6 targeting..."

Case:
"Designed VHH for IL6 using 3 cycles of CDR2 redesign followed by 
CDR3 point mutations..."

Answer 'yes' if the skill covers this case, 'no' if the case represents new knowledge.
```

**Laya 回答**：`yes` (confidence: 0.85)  
→ 案例被现有技能覆盖，不算 novel

#### 判断 2: 冲突检测

**问题**：
```
Does the following case contradict or challenge the skill's assumptions?

Skill:
"...Limitations: CDR3 mutations beyond 5 residues tend to fail..."

Case:
"Successfully designed VHH with 7 CDR3 mutations achieving -12.3 loss..."

Answer 'yes' if there is a contradiction, 'no' if they are consistent.
```

**Laya 回答**：`yes`  
→ 案例挑战了技能的假设，标记为 conflict

---

## 配置参数

### 初始化

```python
scheduler = LayaDreamScheduler(
    scanner=discriminative_scanner,  # 与 clustering 共享
    
    # 案例数量限制
    min_cases=5,           # 最少 5 个案例才考虑 Dream
    max_cases=50,          # 超过 50 个强制 Dream
    
    # 时间限制
    min_interval_seconds=1800,  # 最短 30 分钟间隔
    
    # Laya 判断阈值
    novelty_threshold=0.6,      # 60% 案例新颖 → Dream
    conflict_threshold=0.4,     # 40% 案例冲突 → Dream
)
```

### 参数调优建议

| 参数 | 推荐范围 | 说明 |
|------|---------|------|
| `min_cases` | 5-10 | 太少：技能不稳定；太多：延迟学习 |
| `max_cases` | 40-60 | 防止缓冲区溢出 |
| `min_interval` | 1800-3600s | 避免过度 Dream（成本高） |
| `novelty_threshold` | 0.5-0.7 | 新知识触发阈值 |
| `conflict_threshold` | 0.3-0.5 | 冲突触发阈值（更敏感） |

---

## 使用示例

### 基本使用

```python
from protein_memory.memory.case_learning import CaseLearning
from protein_memory.memory.case_clustering import CaseClusterer

# 创建 clusterer（包含 Laya scanner）
clusterer = CaseClusterer(scanner=my_scanner, ...)

# CaseLearning.work() 自动使用 Laya 调度
learning = CaseLearning(root, identity)
reports = learning.work(clusterer, agent)

# 返回示例
# [
#   {
#     "lane": "cluster",
#     "status": "deferred",
#     "reason": "low_signal(novelty=0.25,conflict=0.10)",
#     "diagnostics": {
#       "pending_count": 15,
#       "novel_cases": 3,
#       "conflict_cases": 1,
#       ...
#     }
#   }
# ]
```

### 强制 Dream（用于测试）

```python
# 跳过调度器检查，立即运行 Dream
reports = learning.work(clusterer, agent, force_dream=True)
```

### 自定义调度器

```python
from protein_memory.memory.adaptive_scheduler import LayaDreamScheduler

# 更激进的调度策略
aggressive_scheduler = LayaDreamScheduler(
    scanner=my_scanner,
    min_cases=3,              # 更少案例就 Dream
    novelty_threshold=0.4,    # 更低的新颖度阈值
    conflict_threshold=0.2,   # 更敏感的冲突检测
)

# 在 work() 中手动使用
should_run, reason, diagnostics = aggressive_scheduler.should_dream(
    pending_cases=cases,
    current_skills=skills
)
```

---

## 决策示例

### 场景 1: 首次 Dream

```
输入:
  - pending_cases: 8 个
  - current_skills: 0 个
  - 距上次: N/A

决策:
  → dream! (first_dream_no_skills)
  
原因: 没有技能时，首次积累足够案例应立即 Dream
```

### 场景 2: 缓冲区满

```
输入:
  - pending_cases: 52 个
  - current_skills: 10 个
  - 距上次: 2 小时

决策:
  → dream! (buffer_full(52>=50))
  
原因: 超过最大限制，强制 Dream
```

### 场景 3: 高新颖度

```
输入:
  - pending_cases: 20 个
  - current_skills: 8 个
  - Laya 评估:
      novel: 13 个 (65%)
      conflict: 2 个 (10%)
      covered: 5 个 (25%)

决策:
  → dream! (high_novelty(0.65>=0.6))
  
原因: 65% 的案例是新知识，需要提炼新技能
```

### 场景 4: 高冲突

```
输入:
  - pending_cases: 15 个
  - current_skills: 12 个
  - Laya 评估:
      novel: 3 个 (20%)
      conflict: 7 个 (47%)
      covered: 5 个 (33%)

决策:
  → dream! (high_conflict(0.47>=0.4))
  
原因: 47% 的案例挑战现有技能假设，需要更新技能
```

### 场景 5: 信号不足

```
输入:
  - pending_cases: 12 个
  - current_skills: 15 个
  - Laya 评估:
      novel: 3 个 (25%)
      conflict: 1 个 (8%)
      covered: 8 个 (67%)

决策:
  → defer (low_signal(novelty=0.25,conflict=0.08))
  
原因: 大部分案例被现有技能覆盖，等待更多新信号
```

### 场景 6: 时间限制

```
输入:
  - pending_cases: 25 个
  - current_skills: 10 个
  - 距上次: 15 分钟
  - Laya 评估: 高新颖度

决策:
  → defer (min_interval_not_met(wait_1500s))
  
原因: 距上次 Dream 太近，避免过度频繁
```

---

## 监控与调试

### 查看调度决策

```python
should_run, reason, diagnostics = scheduler.should_dream(cases, skills)

print(f"Decision: {should_run}")
print(f"Reason: {reason}")
print(f"Diagnostics: {json.dumps(diagnostics, indent=2)}")

# 输出示例:
# {
#   "pending_count": 20,
#   "skill_count": 8,
#   "time_since_last": 3600.5,
#   "novel_cases": 12,
#   "conflict_cases": 3,
#   "covered_cases": 5,
#   "assessed_cases": 20,
#   "skipped_cases": 0
# }
```

### SQL 查询历史决策

```sql
-- 查看被 defer 的作业
SELECT lane, status, error
FROM jobs
WHERE status = 'deferred'
ORDER BY rowid DESC
LIMIT 10;

-- 统计 defer 原因
SELECT 
    error as reason,
    COUNT(*) as count
FROM jobs
WHERE status = 'deferred'
GROUP BY error
ORDER BY count DESC;
```

---

## 性能影响

### Laya 调用成本

每次调度决策：
- **Laya 调用次数**: `pending_cases × current_skills × 2`
  - 例如：20 个案例 × 10 个技能 × 2 = **400 次判断**
  
- **缓存优化**: Laya scanner 内置判断缓存
  - 相同问题不会重复调用模型
  
- **实际成本**: 约 5-10 秒（取决于案例/技能数量）

### 成本/收益分析

```
场景: 20 个案例，10 个技能

传统方式:
  - 启发式判断: < 1ms
  - 盲目 Dream: 浪费 LLM 调用（如果不该 Dream）
  
Laya 方式:
  - 调度判断: ~5-10s (400 次 Laya 判断)
  - 精准 Dream: 只在必要时 Dream
  
收益:
  - 避免不必要的 Dream (节省数千 tokens)
  - 及时捕获新知识和冲突
  - 决策可解释、可调试
```

### 优化建议

1. **增量评估** - 只评估新增案例（需要持久化状态）
2. **Early stopping** - 一旦确定应该 Dream 就停止评估
3. **并行判断** - 批量发送 Laya 请求

---

## 与 Google SLEEP 的对比

| 特性 | SLEEP | Laya Scheduler |
|------|-------|----------------|
| **触发机制** | 固定周期 | 自适应（基于内容） |
| **判断方式** | 启发式规则 | Laya 语义理解 |
| **新颖度** | 梯度变化 | 技能覆盖度分析 |
| **冲突检测** | 性能下降 | 语义矛盾检测 |
| **可解释性** | 低 | 高 |

---

## 未来改进

### 1. 增量评估（减少成本）

```python
# 只评估新增案例，复用之前的判断
scheduler.should_dream(
    pending_cases=new_cases,
    previous_assessment=cached_diagnostics
)
```

### 2. 主题感知调度

```python
# 不同主题独立调度
scheduler.should_dream_by_theme(
    cases_by_theme={
        "design_strategy": [...],
        "execution_failure": [...]
    }
)
```

### 3. 预测式调度

```python
# Laya 预测未来 N 个案例是否会触发 Dream
scheduler.forecast_dream_trigger(
    expected_case_rate=5/hour,
    forecast_hours=24
)
```

---

## 总结

**Laya-based 调度器的核心优势**：

1. ✅ **语义理解** - 真正理解案例和技能内容
2. ✅ **架构一致** - 与 clustering 使用相同判别器
3. ✅ **精准触发** - 基于实际知识覆盖，不是启发式规则
4. ✅ **可解释** - 每个决策都有明确原因
5. ✅ **自适应** - 随 Laya 改进而改进

**适用场景**：
- ✅ 案例和技能都有丰富文本描述
- ✅ 需要理解语义相似性和冲突
- ✅ 可以接受 5-10 秒的调度延迟
- ✅ 希望决策过程可解释、可调试

这是 **第一个使用 LLM 判别器进行元学习调度** 的实现！🎉

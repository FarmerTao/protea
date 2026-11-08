# Dream 探索深度修复 - 实施完成

**修改时间:** 2026-11-07  
**状态:** ✅ 已完成

---

## ✅ 修改的文件

### 1. `src/protea/utils/constants.py`
添加了 Dream 探索参数配置：
```python
# Dream Exploration Parameters
DREAM_DEFAULT_BUDGET = 20          # 4 → 20 (5× 探索深度)
DREAM_DEFAULT_CANDIDATES = 2       # 1 → 2 (2× 多样性)
DREAM_DEFAULT_MAX_CALLS = 200      # 60 → 200 (3.3× 调用)
DREAM_MAX_BUDGET = 100
DREAM_MAX_CANDIDATES = 4
DREAM_MAX_CALLS = 2000

SKILL_CONFIDENCE_FLOOR = 0.3
SKILL_CONFIDENCE_CEILING = 0.95
```

### 2. `src/protea/memory/mv2_dream.py`
- 导入 Dream 常量
- 修改 `submit()` 函数使用新默认值
- 修改上限检查使用常量

**变更：**
```python
# 之前
def submit(self, development, *, validation=None, 
           budget=4, candidates=1, max_calls=60):
    ...
    for value, high in [(budget, 100), (candidates, 4), (max_calls, 2000)]:

# 之后
def submit(self, development, *, validation=None, 
           budget=DREAM_DEFAULT_BUDGET, 
           candidates=DREAM_DEFAULT_CANDIDATES, 
           max_calls=DREAM_DEFAULT_MAX_CALLS):
    ...
    for value, high in [(budget, DREAM_MAX_BUDGET), 
                       (candidates, DREAM_MAX_CANDIDATES), 
                       (max_calls, DREAM_MAX_CALLS)]:
```

### 3. `src/protea/memory/trajectory_dream.py`
- 导入 `DREAM_DEFAULT_MAX_CALLS`
- 修改 `NativeAgent.__init__()` 使用新默认值

**变更：**
```python
# 之前
def __init__(self, receipt_path, *, max_calls=100, max_tokens=4000):

# 之后
def __init__(self, receipt_path, *, max_calls=DREAM_DEFAULT_MAX_CALLS, max_tokens=4000):
```

---

## 📊 参数对比

| 参数 | 修改前 | 修改后 | 提升 |
|------|--------|--------|------|
| **budget** | 4 | 20 | 5× |
| **candidates** | 1 | 2 | 2× |
| **max_calls** | 60 | 200 | 3.3× |
| **NativeAgent max_calls** | 100 | 200 | 2× |

---

## 🎯 预期效果

### 之前的实验观察
```
16 个 Dream 任务
大部分: 22 次模型调用
最少: 2 次调用（启动失败）
只生成: 1 个 Dream 技能
```

### 修改后预期
```
Dream 任务: 80-120 次模型调用 (4-5× 增加)
每个任务: 探索 20 个节点 (5× 深度)
每次生成: 2 个候选 (2× 多样性)
预期技能: 3-5 个 Dream 技能 (3-5× 增加)
```

---

## ⚠️ 成本影响

### 模型调用增加
```
之前: 22 调用/任务 × 16 任务 = ~350 调用
之后: 100 调用/任务 × 16 任务 = ~1,600 调用

增加: 4.5× 模型调用成本
```

### 时间增加
```
之前: 实验耗时 1-2 小时
之后: 预计 4-6 小时
```

### 如果成本敏感
可以在 Harness 调用时覆盖默认值：
```python
dream.submit(trees, 
             budget=10,      # 中等探索
             candidates=1,   # 保持单候选
             max_calls=100)  # 中等限制
```

---

## ✅ 验证清单

下次实验后检查：

- [ ] Dream provider.jsonl 行数 > 80
- [ ] 每个任务平均调用次数 > 80
- [ ] Dream 技能数量 > 3
- [ ] 没有只有 2 行的失败任务
- [ ] 技能多样性增加
- [ ] 候选生成数量翻倍

---

## 🧪 快速验证

运行一个小实验（10 轮）验证修改：
```bash
# 检查常量是否正确加载
cd /data/tyy/dev/protea
python3 << 'EOF'
from src.protea.utils.constants import (
    DREAM_DEFAULT_BUDGET,
    DREAM_DEFAULT_CANDIDATES,
    DREAM_DEFAULT_MAX_CALLS
)
print(f"✅ Dream 配置:")
print(f"  Budget: {DREAM_DEFAULT_BUDGET}")
print(f"  Candidates: {DREAM_DEFAULT_CANDIDATES}")
print(f"  Max calls: {DREAM_DEFAULT_MAX_CALLS}")
assert DREAM_DEFAULT_BUDGET == 20
assert DREAM_DEFAULT_CANDIDATES == 2
assert DREAM_DEFAULT_MAX_CALLS == 200
print("✅ 所有参数正确!")

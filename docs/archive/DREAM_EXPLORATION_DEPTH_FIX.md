# Dream 探索深度修复方案

## 🔍 问题诊断

### 当前配置
```python
# src/protea/memory/mv2_dream.py:112
def submit(self, development, *, validation=None, 
           budget=4,           # ← 默认只探索 4 个节点
           candidates=1,       # ← 每次只生成 1 个候选
           max_calls=60):      # ← 最多 60 次模型调用
```

### 实验观察
```
大部分 Dream 任务: 22 次模型调用
预期: 50-100 次调用
```

### 根本原因分析

**22 次调用 = ?**

让我们计算一个典型的 Dream 会话：
```
1. 初始化 + 加载技能: ~2 次调用
2. replay_action (选择下一步): budget 次 × 每次 1 调用
3. improve (生成技能): ~1-2 次调用
4. verify (验证): ~1 次调用

22 = 2 (init) + 4 (budget) × 4 (轮次?) + 2 (improve/verify)
```

**推测:** `budget=4` 太小，导致每个 replay 会话只探索 4 个节点就结束。

---

## 🎯 修复方案

### 方案 A: 提高默认值（推荐）⭐⭐⭐⭐⭐

#### 1. 修改 mv2_dream.py
```python
# 文件: src/protea/memory/mv2_dream.py
# 行: 112

# 之前
def submit(self, development, *, validation=None, budget=4, candidates=1, max_calls=60):

# 之后
def submit(self, development, *, validation=None, budget=20, candidates=2, max_calls=200):
    #                                                  ↑↑   ↑         ↑↑↑
    #                                                  提高探索深度
```

**参数说明：**
- `budget=20`: 每次 replay 探索 20 个节点（之前 4）
  - 更充分的轨迹探索
  - 可以走更深的路径
  
- `candidates=2`: 每次生成 2 个候选方案（之前 1）
  - 增加多样性
  - 避免过早收敛
  
- `max_calls=200`: 总模型调用次数上限（之前 60）
  - 允许更多轮次
  - 估算: 20 budget × 5 轮 + overhead = ~120 调用

#### 2. 更新上限检查
```python
# 文件: src/protea/memory/mv2_dream.py
# 行: 114

# 之前
for value, high in [(budget, 100), (candidates, 4), (max_calls, 2000)]:

# 之后（保持不变，100 上限已经够用）
for value, high in [(budget, 100), (candidates, 4), (max_calls, 2000)]:
```

---

### 方案 B: 让 Harness 控制（更灵活）⭐⭐⭐⭐

如果你希望在 Harness 层面控制，而不是改默认值：

#### 修改 trajectory.py 调用处
```python
# 文件: src/protea/memory/trajectory.py
# 行: 422

# 之前
result = self.dream.submit([built["tree"]], 
                          budget=budget, 
                          candidates=candidates, 
                          max_calls=max_calls)

# Harness 应该传入更大的值:
result = self.dream.submit([built["tree"]], 
                          budget=20,      # 显式指定
                          candidates=2, 
                          max_calls=200)
```

但这需要找到 Harness 调用 `trajectory_open` 的地方。

---

### 方案 C: 添加配置项（最优雅）⭐⭐⭐⭐⭐

#### 1. 在 constants.py 添加 Dream 配置
```python
# 文件: src/protea/utils/constants.py
# 添加在文件末尾

# Dream exploration parameters
DREAM_DEFAULT_BUDGET = 20          # Nodes per replay session
DREAM_DEFAULT_CANDIDATES = 2       # Candidates per generation
DREAM_DEFAULT_MAX_CALLS = 200      # Total model calls per task
DREAM_MAX_BUDGET = 100             # Upper limit for budget
DREAM_MAX_CANDIDATES = 4           # Upper limit for candidates
DREAM_MAX_CALLS = 2000             # Upper limit for max_calls
```

#### 2. 修改 mv2_dream.py 使用常量
```python
# 文件: src/protea/memory/mv2_dream.py

# 在文件顶部添加导入
from protea.utils.constants import (
    DREAM_DEFAULT_BUDGET,
    DREAM_DEFAULT_CANDIDATES,
    DREAM_DEFAULT_MAX_CALLS,
    DREAM_MAX_BUDGET,
    DREAM_MAX_CANDIDATES,
    DREAM_MAX_CALLS,
)

# 修改 submit 函数签名（行 112）
def submit(self, development, *, validation=None, 
           budget=DREAM_DEFAULT_BUDGET, 
           candidates=DREAM_DEFAULT_CANDIDATES, 
           max_calls=DREAM_DEFAULT_MAX_CALLS):
    
    validation = validation or []
    for value, high in [
        (budget, DREAM_MAX_BUDGET), 
        (candidates, DREAM_MAX_CANDIDATES), 
        (max_calls, DREAM_MAX_CALLS)
    ]:
        if type(value) is not int or not 1 <= value <= high:
            raise ValueError("Invalid Dream budget")
```

---

## 📊 预期效果对比

| 参数 | 当前 | 方案A | 方案C | 效果 |
|------|------|-------|-------|------|
| `budget` | 4 | 20 | 20 (可配置) | 探索深度 5× |
| `candidates` | 1 | 2 | 2 (可配置) | 多样性 2× |
| `max_calls` | 60 | 200 | 200 (可配置) | 总调用 3.3× |
| **预期步数** | 22 | 80-120 | 80-120 | 深度 4-5× |

---

## 🚀 实施步骤

### 推荐: 方案 C（配置化）

#### Step 1: 添加常量
```bash
# 编辑 constants.py
vim src/protea/utils/constants.py
```

#### Step 2: 修改 mv2_dream.py
```bash
# 编辑 Dream 提交函数
vim src/protea/memory/mv2_dream.py +112
```

#### Step 3: 测试验证
```python
# 单元测试
uv run pytest tests/test_dream*.py -v

# 检查默认值
uv run python -c "
from protea.memory.mv2_dream import DreamStore
from protea.utils.constants import DREAM_DEFAULT_BUDGET
print(f'Default budget: {DREAM_DEFAULT_BUDGET}')
"
```

#### Step 4: 重跑实验
```bash
# 启动新实验，观察 Dream provider.jsonl 行数
# 应该看到 80-120 行而不是 22 行
```

---

## ⚠️ 注意事项

### 1. 成本增加
```
当前: 22 调用/任务 × 16 任务 = 352 调用
修改后: 100 调用/任务 × 16 任务 = 1,600 调用

增加 4.5× 模型调用 = 4.5× 成本
```

**建议:** 如果成本敏感，可以先试 `budget=10, max_calls=100`（2× 增长）

### 2. 时间增加
```
当前: ~1-2 小时/实验
修改后: ~4-6 小时/实验
```

### 3. NativeAgent 的 max_calls
```python
# 文件: src/protea/memory/trajectory_dream.py:269
class NativeAgent:
    def __init__(self, receipt_path, *, max_calls=100, max_tokens=4000):
                                            ↑↑↑
                                     这里也需要提高！
```

**必须同步修改:**
```python
# 之前
def __init__(self, receipt_path, *, max_calls=100, max_tokens=4000):

# 之后
def __init__(self, receipt_path, *, max_calls=200, max_tokens=4000):
```

---

## 🧪 验证清单

修改完成后，检查：

- [ ] `constants.py` 新增 6 个 Dream 常量
- [ ] `mv2_dream.py` 导入并使用常量
- [ ] `trajectory_dream.py` NativeAgent max_calls 提高到 200
- [ ] 单元测试通过
- [ ] 重跑一个小实验（10 轮）
- [ ] 检查 Dream provider.jsonl 行数 > 50
- [ ] 验证生成的技能数量增加

---

## 📝 完整修改清单

### 文件 1: `src/protea/utils/constants.py`
```python
# 在文件末尾添加
# Dream exploration parameters
DREAM_DEFAULT_BUDGET = 20
DREAM_DEFAULT_CANDIDATES = 2
DREAM_DEFAULT_MAX_CALLS = 200
DREAM_MAX_BUDGET = 100
DREAM_MAX_CANDIDATES = 4
DREAM_MAX_CALLS = 2000
```

### 文件 2: `src/protea/memory/mv2_dream.py`
```python
# 行 1-20: 添加导入
from protea.utils.constants import (
    DREAM_DEFAULT_BUDGET,
    DREAM_DEFAULT_CANDIDATES,
    DREAM_DEFAULT_MAX_CALLS,
    DREAM_MAX_BUDGET,
    DREAM_MAX_CANDIDATES,
    DREAM_MAX_CALLS,
)

# 行 112: 修改函数签名
def submit(self, development, *, validation=None, 
           budget=DREAM_DEFAULT_BUDGET, 
           candidates=DREAM_DEFAULT_CANDIDATES, 
           max_calls=DREAM_DEFAULT_MAX_CALLS):

# 行 114: 使用常量上限
for value, high in [
    (budget, DREAM_MAX_BUDGET), 
    (candidates, DREAM_MAX_CANDIDATES), 
    (max_calls, DREAM_MAX_CALLS)
]:
```

### 文件 3: `src/protea/memory/trajectory_dream.py`
```python
# 行 1-20: 添加导入
from protea.utils.constants import DREAM_DEFAULT_MAX_CALLS

# 行 269: 修改 NativeAgent
def __init__(self, receipt_path, *, 
             max_calls=DREAM_DEFAULT_MAX_CALLS,  # 改为使用常量
             max_tokens=4000):
```

---

## 🎯 预期结果

修改后，下次实验应该看到：

✅ Dream provider.jsonl 平均 80-120 行（而不是 22）  
✅ 每个任务探索 20 个节点（而不是 4）  
✅ 生成 3-5 个 Dream 技能（而不是 1）  
✅ 更多样化的候选方案  
✅ 更深入的设计空间探索  

---

**实施建议:** 采用方案 C（配置化），这样以后可以轻松调整参数而不用改代码。

需要我帮你实施这些修改吗？

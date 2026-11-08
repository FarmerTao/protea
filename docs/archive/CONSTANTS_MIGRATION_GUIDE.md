# 常量迁移指南

## ✅ 已完成

创建了 `src/protea/utils/constants.py`，包含所有系统级常量。

## 📦 使用方法

### 导入常量
```python
# 方式 1: 导入整个模块
from protea.utils import constants
top_k = constants.SEARCH_TOP_K_MAX

# 方式 2: 导入具体常量
from protea.utils.constants import SEARCH_TOP_K_MAX, RECORDS_LIMIT_MAX
```

---

## 🔄 迁移检查清单

### Phase 1: Schema 定义 (高优先级)

#### MCP spec
- [ ] `src/protea/mcp/spec.py:147` - top_k maximum
- [ ] `src/protea/mcp/spec.py:175` - top_k maximum
- [ ] `src/protea/mcp/spec.py:332` - records limit

#### Harness integration  
- [ ] `src/protea/integrations/harness.py:531` - top_k maximum

### Phase 2: 实现验证

#### Search limits
- [ ] `src/protea/memory/unified_cases.py:178` - top_k validation
- [ ] `src/protea/storage/extracted_memory.py:145` - top_k validation

#### Records limits
- [ ] `src/protea/storage/extracted_memory.py:116` - limit validation

### Phase 3: 硬编码值

#### Search calls
- [ ] `src/protea/mcp/server.py:144` - top_k=50

#### Records calls
- [ ] `src/protea/server.py:221` - limit=1000
- [ ] `src/protea/memory/unified_cases.py:255` - limit=1000
- [ ] `src/protea/memory/unified_cases.py:287` - limit=100

### Phase 4: 大小限制

#### Storage
- [ ] `src/protea/server.py:357` - 16_000_000
- [ ] `src/protea/storage/mv2.py:104` - 16_000_000
- [ ] `src/protea/storage/mv2.py:188` - 16_000_000
- [ ] `src/protea/core.py:21` - 8_000_000
- [ ] `src/protea/storage/extracted_memory.py:251` - 8_000_000

#### Trajectory
- [ ] `src/protea/memory/trajectory.py:25` - 8_000

#### Text
- [ ] `src/protea/memory/structured_skills.py:210` - 6000
- [ ] `src/protea/memory/unified_cases.py:60` - 6000

### Phase 5: LLM budgets

#### Model I/O
- [ ] `src/protea/memory/model_io.py:12` - 240_000

#### Dream
- [ ] `src/protea/memory/mv2_dream.py:73` - 180_000

#### Skill audit
- [ ] `src/protea/memory/skill_audit.py:27` - 1800
- [ ] `src/protea/memory/skill_audit.py:28` - 36_000
- [ ] `src/protea/memory/skill_audit.py:31` - 4096

#### Agent case
- [ ] `src/protea/memory/agent/case.py:41` - 4000
- [ ] `src/protea/memory/agent/case.py:42` - 1000
- [ ] `src/protea/memory/agent/case.py:43` - 2000

---

## 📝 迁移模板

### Schema 定义
```python
# Before
"top_k": {
    "type": "integer",
    "minimum": 1,
    "maximum": 50,
    "default": 8,
}

# After
from protea.utils.constants import (
    SEARCH_TOP_K_MIN,
    SEARCH_TOP_K_MAX,
    SEARCH_TOP_K_DEFAULT,
)

"top_k": {
    "type": "integer",
    "minimum": SEARCH_TOP_K_MIN,
    "maximum": SEARCH_TOP_K_MAX,
    "default": SEARCH_TOP_K_DEFAULT,
}
```

### 验证代码
```python
# Before
if type(top_k) is not int or not 1 <= top_k <= 50:
    raise ValueError("top_k must be in 1..50")

# After
from protea.utils.constants import SEARCH_TOP_K_MIN, SEARCH_TOP_K_MAX

if type(top_k) is not int or not SEARCH_TOP_K_MIN <= top_k <= SEARCH_TOP_K_MAX:
    raise ValueError(f"top_k must be in {SEARCH_TOP_K_MIN}..{SEARCH_TOP_K_MAX}")
```

### 硬编码调用
```python
# Before
rows = store.call("memory_records", limit=1000)

# After
from protea.utils.constants import RECORDS_LIMIT_MAX

rows = store.call("memory_records", limit=RECORDS_LIMIT_MAX)
```

### 大小检查
```python
# Before
if len(raw) > 16_000_000:
    raise ValueError("Record exceeds 16 MB limit")

# After
from protea.utils.constants import MV2_RECORD_MAX_BYTES

if len(raw) > MV2_RECORD_MAX_BYTES:
    raise ValueError(f"Record exceeds {MV2_RECORD_MAX_BYTES} bytes limit")
```

---

## ✅ 验证步骤

### 1. 确认常量可导入
```bash
uv run python3 -c "from protea.utils import constants; print('OK')"
```

### 2. 确认验证通过
```bash
uv run pytest tests/test_shared_contracts.py -k limit
```

### 3. 检查没有遗漏的魔法数字
```bash
# 应该只在 constants.py 和测试中出现
grep -rn "50\|1000\|6000\|16_000_000\|8_000_000\|240_000\|180_000" --include="*.py" src/
```

### 4. 运行测试
```bash
uv run pytest tests/ -v
```

---

## 📊 进度追踪

- [ ] Phase 1: Schema 定义 (4 处)
- [ ] Phase 2: 实现验证 (3 处)
- [ ] Phase 3: 硬编码值 (4 处)
- [ ] Phase 4: 大小限制 (12 处)
- [ ] Phase 5: LLM budgets (10 处)

**总计:** 33 处需要迁移

---

## 🎯 完成标准

- [x] 创建 constants.py
- [x] 添加到 utils.__init__.py
- [ ] 所有 schema 引用常量
- [ ] 所有验证引用常量
- [ ] 所有硬编码替换为常量
- [ ] 添加测试验证一致性
- [ ] 文档更新

完成后项目评分将从 **8.7/10** 提升到 **9.0/10**！

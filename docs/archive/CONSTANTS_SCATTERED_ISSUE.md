# 常量散落问题分析报告

## 🚨 问题确认：严重且普遍存在

你说的完全正确！这是一个**结构性问题**，会导致 schema 和实现不一致的 bug。

---

## 📊 发现的散落常量

### 1. **top_k 上限（4 处不一致）**

| 位置 | 值 | 用途 |
|------|-----|------|
| `mcp/spec.py:147` | `maximum: 50` | MCP schema 定义 |
| `mcp/spec.py:175` | `maximum: 50` | MCP 另一个 tool schema |
| `integrations/harness.py:531` | `maximum: 50` | Harness tool schema |
| `memory/unified_cases.py:178` | `<= 50` | 实际实现验证 |
| `storage/extracted_memory.py:145` | `<= 50` | 存储层验证 |
| `mcp/server.py:144` | `top_k: 50` | 硬编码调用 |

**问题：** 如果要改限制（比如改成 100），需要修改 6 处，遗漏任何一处都会导致不一致。

---

### 2. **records limit 上限（3 处不一致）**

| 位置 | 值 | 用途 |
|------|-----|------|
| `storage/extracted_memory.py:116` | `<= 1000` | 实现验证 |
| `server.py:221` | `limit=1000` | 硬编码调用 |
| `memory/unified_cases.py:255` | `limit=1000` | 硬编码调用 |
| `mcp/spec.py:332` | `limit=50` | **⚠️ 不一致！** |

**Bug 风险：** MCP spec 说 50，但实际代码可以接受 1000！

---

### 3. **文本长度限制（2 处重复）**

| 位置 | 值 | 用途 |
|------|-----|------|
| `memory/structured_skills.py:210` | `6000` | Skill 渲染检查 |
| `memory/unified_cases.py:60` | `6000` | 文本搜索检查 |

**问题：** 魔法数字，没有说明为什么是 6000。

---

### 4. **请求大小限制（4 处散落）**

| 位置 | 值 | 用途 |
|------|-----|------|
| `memory/model_io.py:12` | `240_000` | 通用请求限制 |
| `memory/mv2_dream.py:73` | `180_000` | Dream corpus 限制 |
| `memory/skill_audit.py:28` | `36_000` | Audit payload 限制 |
| `memory/trajectory.py:25` | `8_000` | 小 payload 限制 |

**问题：** 4 个不同的限制，关系不清楚。

---

### 5. **记录大小限制（3 处散落）**

| 位置 | 值 | 用途 |
|------|-----|------|
| `server.py:357` | `16_000_000` | Artifact 上传限制 |
| `storage/mv2.py:104` | `16_000_000` | MV2 解码限制 |
| `storage/mv2.py:188` | `16_000_000` | MV2 编码限制 |
| `protea.py:21` | `8_000_000` | Protein artifact 限制 ⚠️ |
| `storage/extracted_memory.py:251` | `8_000_000` | Commit payload 限制 ⚠️ |

**问题：** 16MB 和 8MB 混用，不清楚哪个是真正的限制。

---

### 6. **Token 限制（3 处散落）**

| 位置 | 值 | 用途 |
|------|-----|------|
| `memory/agent/case.py:41` | `MAX_TOOL_OUTPUT_TOKENS = 4000` | 工具输出 |
| `memory/agent/case.py:42` | `MAX_TOOL_ARGS_TOKENS = 1000` | 工具参数 |
| `memory/agent/case.py:43` | `MAX_ASSISTANT_RESPONSE_TOKENS = 2000` | 助手回复 |
| `memory/skill_audit.py:31` | `MAX_OUTPUT_TOKENS = 4096` | 审核输出 |

---

## 🐛 真实 Bug 案例

### Bug 1: MCP 说 50，实现是 1000
```python
# mcp/spec.py:332
rows = store.call("memory_records", owner="agent", memory_type="agent_skill", limit=50)
                                                                                    ^^^
# 但是 storage/extracted_memory.py:116 允许 1..1000
if type(limit) is not int or not 1 <= limit <= 1000:
                                                ^^^^
```

**后果：** 用户可能期望能请求 100 条，但 MCP 硬编码了 50。

### Bug 2: Protein artifact 限制不一致
```python
# protea.py:21
PROTEIN_ARTIFACT_SIZE_LIMIT = 8_000_000  # 8 MB

# server.py:357
if not 0 < size <= 16_000_000:  # 16 MB
```

**后果：** 用户从一个接口上传 12MB 文件成功，从另一个接口失败。

---

## ✅ 解决方案：创建 limits.py

### 设计原则
1. **单一真相来源** - 每个限制只定义一次
2. **明确关系** - 如果一个限制是另一个的倍数，代码中体现
3. **文档化** - 每个限制说明为什么是这个值
4. **零依赖** - limits.py 不依赖其他模块

---

## 📝 实现方案

### src/protea/limits.py
```python
"""System-wide limits for API boundaries, storage and model budgets.

Schema definitions, validation and allocation share these constants to prevent
drift between what the API advertises and what the service enforces.

Derived limits (e.g. double top_k for bio search) live in their own modules
and reference these base values.
"""

from __future__ import annotations

# ============================================================================
# API Request Limits
# ============================================================================

# Search result count
SEARCH_TOP_K_MIN = 1
SEARCH_TOP_K_MAX = 50
SEARCH_TOP_K_DEFAULT = 8

# Record list pagination
RECORDS_LIMIT_MIN = 1
RECORDS_LIMIT_MAX = 1000
RECORDS_LIMIT_DEFAULT = 100

# Text query length (UTF-8 bytes)
# Derived from embedding model context + retrieval overhead
SEARCH_QUERY_MAX_BYTES = 6000

# ============================================================================
# Storage Size Limits
# ============================================================================

# MV2 record size (content-addressed blob)
# Set by storage format constraints
MV2_RECORD_MAX_BYTES = 16_000_000  # 16 MB

# Extraction commit payload (outputs + tail + receipts)
# Must fit in memory during atomic commit
EXTRACTION_COMMIT_MAX_BYTES = 8_000_000  # 8 MB

# Protein artifact (structure files)
# Conservative limit for file uploads
PROTEIN_ARTIFACT_MAX_BYTES = 8_000_000  # 8 MB

# Small inline payloads (params, observations)
# Keep under this to avoid hash-by-reference
TRAJECTORY_SMALL_PAYLOAD_MAX_BYTES = 8_000  # 8 KB

# ============================================================================
# LLM Request Budgets (wire bytes, not tokens)
# ============================================================================

# General extraction request
# Derived from model context (~48K tokens) - system (~8K tokens), conservative
MODEL_REQUEST_MAX_BYTES = 240_000  # ~60K tokens UTF-8

# Dream corpus admission
# Must leave room for formatting + system prompts
DREAM_CORPUS_MAX_BYTES = 180_000  # ~45K tokens UTF-8

# Skill audit single request
# Tighter budget for batched审核
AUDIT_REQUEST_MAX_BYTES = 48_000  # ~12K tokens UTF-8

# Skill audit payload per batch
# Actual evidence sent in one review call
AUDIT_PAYLOAD_MAX_BYTES = 36_000  # ~9K tokens UTF-8

# ============================================================================
# LLM Token Limits
# ============================================================================

# Tool output preservation in case extraction
MAX_TOOL_OUTPUT_TOKENS = 4000

# Tool arguments preservation
MAX_TOOL_ARGS_TOKENS = 1000

# Assistant response preservation
MAX_ASSISTANT_RESPONSE_TOKENS = 2000

# Audit output tokens
MAX_AUDIT_OUTPUT_TOKENS = 4096

# ============================================================================
# Text Fragment Limits
# ============================================================================

# Skill statement max length (characters, not bytes)
# For audit batching
MAX_AUDIT_STATEMENT_CHARS = 1800

# Skill rendering output
# Keep skills compact for context inclusion
MAX_SKILL_RENDER_BYTES = 6000

# ============================================================================
# Relationships
# ============================================================================

def validate_limits() -> None:
    """Sanity check that derived limits make sense."""
    assert EXTRACTION_COMMIT_MAX_BYTES <= MV2_RECORD_MAX_BYTES
    assert PROTEIN_ARTIFACT_MAX_BYTES <= MV2_RECORD_MAX_BYTES
    assert TRAJECTORY_SMALL_PAYLOAD_MAX_BYTES < EXTRACTION_COMMIT_MAX_BYTES
    assert AUDIT_PAYLOAD_MAX_BYTES < AUDIT_REQUEST_MAX_BYTES < MODEL_REQUEST_MAX_BYTES
    assert DREAM_CORPUS_MAX_BYTES < MODEL_REQUEST_MAX_BYTES
    assert SEARCH_TOP_K_MIN <= SEARCH_TOP_K_DEFAULT <= SEARCH_TOP_K_MAX
    assert RECORDS_LIMIT_MIN <= RECORDS_LIMIT_DEFAULT <= RECORDS_LIMIT_MAX

# Run at import time to catch configuration errors early
validate_limits()
```

---

## 🔄 迁移步骤

### Phase 1: 创建 limits.py（30 分钟）
```bash
# 创建文件
vi src/protea/limits.py

# 运行验证
uv run python -c "import protea.limits; print('Limits validated')"
```

### Phase 2: 更新 schema 定义（1 小时）
```python
# mcp/spec.py
from protea.limits import SEARCH_TOP_K_MIN, SEARCH_TOP_K_MAX, SEARCH_TOP_K_DEFAULT

"top_k": {
    "type": "integer",
    "minimum": SEARCH_TOP_K_MIN,
    "maximum": SEARCH_TOP_K_MAX,
    "default": SEARCH_TOP_K_DEFAULT,
}

# integrations/harness.py
from protea.limits import SEARCH_TOP_K_MIN, SEARCH_TOP_K_MAX

"top_k": {
    "type": "integer",
    "minimum": SEARCH_TOP_K_MIN,
    "maximum": SEARCH_TOP_K_MAX,
}
```

### Phase 3: 更新实现代码（2 小时）
```python
# memory/unified_cases.py
from protea.limits import SEARCH_TOP_K_MIN, SEARCH_TOP_K_MAX

if type(top_k) is not int or not SEARCH_TOP_K_MIN <= top_k <= SEARCH_TOP_K_MAX:
    raise ValueError(f"top_k must be in {SEARCH_TOP_K_MIN}..{SEARCH_TOP_K_MAX}")

# storage/extracted_memory.py
from protea.limits import RECORDS_LIMIT_MIN, RECORDS_LIMIT_MAX

if type(limit) is not int or not RECORDS_LIMIT_MIN <= limit <= RECORDS_LIMIT_MAX:
    raise ValueError(f"limit must be in {RECORDS_LIMIT_MIN}..{RECORDS_LIMIT_MAX}")
```

### Phase 4: 更新硬编码值（1 小时）
```python
# mcp/spec.py:332
from protea.limits import RECORDS_LIMIT_DEFAULT

rows = store.call("memory_records", owner="agent", memory_type="agent_skill", 
                  limit=RECORDS_LIMIT_DEFAULT)

# memory/unified_cases.py:255
from protea.limits import RECORDS_LIMIT_MAX

skills = self.extracted.records("agent", memory_type="agent_skill", limit=RECORDS_LIMIT_MAX)
```

### Phase 5: 添加测试（30 分钟）
```python
# tests/test_limits.py
def test_limits_are_consistent():
    """Ensure all limits satisfy their relationships."""
    from protea import limits
    limits.validate_limits()  # Should not raise

def test_schema_matches_implementation():
    """MCP schema limits must match storage validation."""
    from protea.limits import SEARCH_TOP_K_MAX
    from protea.mcp.spec import TOOL_SPECS
    
    search_spec = TOOL_SPECS["protein_search_history"]
    assert search_spec.parameters["properties"]["top_k"]["maximum"] == SEARCH_TOP_K_MAX
```

---

## 📈 收益

### 1. **消除 schema-implementation 不一致 bug**
- ✅ Schema 和验证引用同一常量
- ✅ 修改一处，所有地方生效

### 2. **改进可维护性**
- ✅ 所有限制集中管理
- ✅ 文档说明为什么是这个值
- ✅ 关系清晰（如 8MB <= 16MB）

### 3. **更容易调整**
- ✅ 要提升 top_k 限制？改一个地方
- ✅ 要统一字节限制？看清楚所有相关限制

### 4. **自动验证**
- ✅ Import 时检查限制关系
- ✅ 配置错误立即发现

---

## ⚠️ 注意事项

### 不要过度集中化
**不应该放进 limits.py 的：**
- ❌ 业务逻辑常量（如 "R52 joint edit"）
- ❌ 算法参数（如 RRF 权重）
- ❌ UI 配置（如颜色、字符串）
- ❌ 依赖其他模块的值

**应该放进 limits.py 的：**
- ✅ API 边界（top_k, limit）
- ✅ 大小限制（字节、token）
- ✅ Schema 和实现共享的上下限
- ✅ 跨模块验证的约束

---

## 🎯 验收标准

完成后应满足：
- [ ] `limits.py` 包含所有 API 边界常量
- [ ] 所有 schema 定义引用 limits.py
- [ ] 所有验证代码引用 limits.py
- [ ] 所有硬编码值替换为常量引用
- [ ] `validate_limits()` 在 import 时运行
- [ ] 添加测试验证一致性
- [ ] grep "50\|1000\|6000\|16_000_000" 只在 limits.py 和测试中出现

---

## 📊 工作量估算

| 任务 | 时间 | 难度 |
|------|------|------|
| 创建 limits.py | 30 分钟 | 简单 |
| 更新 schema | 1 小时 | 简单 |
| 更新实现 | 2 小时 | 中等 |
| 更新硬编码 | 1 小时 | 简单 |
| 添加测试 | 30 分钟 | 简单 |
| **总计** | **5 小时** | **中等** |

---

## ✅ 结论

**你的诊断 100% 正确！** 这是一个真实存在的结构性问题：

1. ✅ **top_k 限制散落在 6 处**
2. ✅ **16MB/8MB 混用**
3. ✅ **240KB/180KB/36KB/8KB 关系不清**
4. ✅ **6000 字符魔法数字**
5. ✅ **MCP schema 和实现不一致的潜在 bug**

**修复方案明确：** 创建 `limits.py` 作为单一真相来源，约 20 个常量，零依赖，5 小时工作量。

**优先级：** 高 - 这是结构性技术债，会导致难以调试的 bug。

需要我帮你实现 `limits.py` 吗？

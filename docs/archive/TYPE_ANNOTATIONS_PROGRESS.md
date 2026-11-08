# 类型注解改进进度

## ✅ 已完成的改进

### 基础设施 (100%)
- [x] 添加 `src/protea/py.typed` 标记（PEP 561 支持）
- [x] 添加 `[tool.mypy]` 配置到 `pyproject.toml`
- [x] 配置排除 `native/` 目录（vendor 代码）
- [x] 测试文件使用宽松模式
- [x] 启用关键的 mypy 检查项

### 完全类型化的模块 (3/238 文件 = 1.3%)

#### 1. client.py ✅ (100% 覆盖)
**21/21 函数完成类型注解**

公共 API:
- [x] `ProteaClient.__init__` - 完整参数类型 + None 返回值
- [x] `ProteaClient.from_env` - classmethod 返回类型
- [x] `ProteaClient.call(operation: str, **kwargs) -> dict`
- [x] `ProteaClient.memory_call(operation: str, *, owner: str, **kwargs) -> dict`
- [x] `ProteaClient.status() -> dict`
- [x] `ProteaClient.recall(**kwargs) -> list`
- [x] `ProteaClient.get(memory_id: str) -> dict`
- [x] `ProteaClient.consult(**kwargs) -> dict`
- [x] `ProteaClient.export_skill(memory_id: str) -> dict | None`
- [x] `ProteaClient.search_memory(*, owner: str, **kwargs) -> dict`
- [x] `ProteaClient.memory_profile(*, owner: str) -> dict`
- [x] `ProteaClient.get_memory(*, owner: str, memory_id: str) -> dict`

工具函数:
- [x] `native_writer_path(token_file: str | Path) -> Path`
- [x] `main() -> None`
- [x] `loopback_url(url: str) -> str`
- [x] `call(...) -> dict` - 11 个参数完整类型化
- [x] `retry_call(call, *, policy: RetryPolicy, ...) -> Any`
- [x] `retry_call_async(call, *, policy: RetryPolicy, ...) -> Any`

错误类:
- [x] `RPCError.__init__(operation: str, status: int, detail: str, *, code: str | None)`
- [x] `RetryPolicy` - dataclass 字段已有类型
- [x] `RetryPolicy.is_retryable(error) -> bool`

#### 2. errors.py ✅ (100% 覆盖)
**2/2 类完成类型注解**

- [x] `StaleObservations` - 添加 `code: str` 类型注解
- [x] `InvalidInputError` - 完整文档字符串
- [x] 添加 `from __future__ import annotations`

#### 3. observations.py ✅ (100% 覆盖)
**7/7 函数完成类型注解**

- [x] `finite(value: float | int | None) -> bool`
- [x] `sequence_changes(parent: str, child: str) -> list[tuple[int, str, str]] | None`
- [x] `sequence_edits(parent: str, child: str) -> list[str] | None`
- [x] `observed_change(delta: dict, direction: str) -> str`
- [x] `objective_protocol_id(objective: dict) -> str`
- [x] `validate_case_evaluation(record: dict) -> None`
- [x] `capture_candidate_evidence(raw: dict) -> dict`
- [x] 添加 `from __future__ import annotations`

---

## 📊 覆盖率统计

| 类别 | 已完成 | 总数 | 百分比 |
|------|--------|------|--------|
| **基础设施** | ✅ 完成 | - | 100% |
| **核心模块** | 3 | 238 | 1.3% |
| **核心函数** | 30 | ~500+ | ~6% |

---

## 🎯 下一步建议

### 优先级 1：公共 API（用户直接调用）
- [ ] `server.py` - HTTP 服务入口点
- [ ] `protea.py` - ProteaMemory 主类
- [ ] `integrations/harness.py` - 外部集成

### 优先级 2：核心业务逻辑
- [ ] `memory/extraction.py` - MemoryWriter 类
- [ ] `memory/protein_case.py` - 蛋白质案例处理
- [ ] `memory/unified_cases.py` - 统一检索接口
- [ ] `storage/mv2.py` - 存储后端
- [ ] `storage/extracted_memory.py` - 提取记忆存储

### 优先级 3：LLM 接口
- [ ] `llm/__init__.py` - LLM 客户端协议
- [ ] `llm/output.py` - 输出解析
- [ ] `llm/schema.py` - 模式转换

### 优先级 4：检索系统
- [ ] `retrieval/foldseek.py` - 结构搜索
- [ ] `retrieval/mmseqs.py` - 序列搜索
- [ ] `retrieval/interactions.py` - 交互搜索

---

## 🛠️ 使用方法

### 运行类型检查
```bash
# 检查所有文件
uv run mypy src/protea

# 检查特定模块
uv run mypy src/protea/client.py src/protea/errors.py

# 严格模式（针对完全类型化的模块）
uv run mypy --strict src/protea/client.py
```

### 添加更多类型注解
1. 选择一个文件
2. 添加 `from __future__ import annotations`（如果还没有）
3. 为所有函数添加参数和返回值类型
4. 运行 `mypy` 检查
5. 修复错误
6. 更新此文档

---

## 📝 类型注解规范

### 基本规则
```python
from __future__ import annotations  # 必须在文件顶部

# 函数签名
def function_name(
    param1: str,
    param2: int | None = None,
    *args: Any,
    **kwargs: Any,
) -> ReturnType:
    ...

# 类方法
class MyClass:
    def __init__(self, param: str) -> None:
        self.param = param
    
    @classmethod
    def from_dict(cls, data: dict) -> MyClass:
        return cls(data["param"])
    
    def method(self) -> str:
        return self.param
```

### 常用类型
- 基础: `str`, `int`, `float`, `bool`
- 容器: `list[str]`, `dict[str, int]`, `tuple[int, str]`
- 可选: `str | None` (Python 3.10+)
- 联合: `str | int | float`
- Any: `Any` (尽量避免)
- Callable: `Callable[[int, str], bool]`

---

## ✅ 验收标准

模块达到"完全类型化"的标准：
1. ✅ 所有公共函数有参数类型
2. ✅ 所有公共函数有返回值类型
3. ✅ 所有类方法有类型注解
4. ✅ `mypy` 无错误或警告
5. ✅ 有 `from __future__ import annotations`

---

## 📈 进度追踪

**起始日期:** 2025-11-06  
**当前进度:** 3/238 模块 (1.3%)  
**目标:** 至少 50% 的核心模块（~119 个）

**估算工时:**
- 每个小模块: 15-30 分钟
- 每个大模块: 1-2 小时
- 总计: ~80-120 小时

**建议策略:** 按优先级逐步推进，每周完成 5-10 个模块

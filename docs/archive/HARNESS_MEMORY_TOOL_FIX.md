# Harness 端修复：MCP 记忆工具强制调用失效

## 问题描述

实验 `protea-validation-20261019` 中，7 个 `protein_*` MCP 工具已注册，但 Agent 完全未调用：
- 配置显示工具已提供给模型
- `memory.log` 显示**零次** `protein_check_status` 或 `protein_search_history` 调用
- Agent 直接完成设计，跳过记忆检索

## 根本原因

1. **强制调用检查失效**：
   - Harness 的强制调用检查仍针对旧工具名：
     - `memory_status`
     - `memory_recall`
   - MCP 模式下新工具名是：
     - `protein_check_status`
     - `protein_search_history`
     - `protein_consult`
     - `protein_get`
     - `protein_export_skill`
   - 必需调用集合变成空集 → 模型可以跳过

2. **自动检索注入关闭**：
   - 切换 MCP 后，原来的宿主自动检索被关闭
   - 没有机制强制模型至少调用一次 `protein_check_status`

## 修复方案

### 方案 A：更新强制调用列表（推荐）

**位置**：Harness 配置或工具验证代码

```python
# 扩展必需工具列表，兼容 legacy 和 MCP 模式
REQUIRED_MEMORY_TOOLS = {
    # Legacy 模式（直接集成）
    "memory_status",
    "memory_recall",
    
    # MCP 模式（protein_memory MCP server）
    "protein_check_status",
    "protein_search_history",
}

def validate_tool_calls(tool_calls, available_tools):
    """验证至少调用了一个记忆工具"""
    memory_tools_available = REQUIRED_MEMORY_TOOLS & set(available_tools)
    memory_tools_called = {call["function"]["name"] for call in tool_calls} & memory_tools_available
    
    if memory_tools_available and not memory_tools_called:
        return {
            "valid": False,
            "error": f"Must call at least one memory tool: {', '.join(sorted(memory_tools_available))}"
        }
    
    return {"valid": True}
```

### 方案 B：Design Loop 首次强制注入

**位置**：`opendde_harness` 的 protein design plugin

在设计循环的第一次迭代强制插入 `protein_check_status`：

```python
# antibody_design.py 或类似文件
async def design_cycle(agent, target, cycle_num, ...):
    # 第一次循环强制检查记忆状态
    if cycle_num == 0:
        memory_tools = [t for t in agent.available_tools if t.startswith("protein_")]
        if memory_tools:
            status = await agent.call_tool("protein_check_status", {})
            agent.inject_system_message(
                f"Memory system ready: {status.get('observations', 0)} observations, "
                f"{status.get('lessons', 0)} lessons, {status.get('skills', 0)} skills available."
            )
```

### 方案 C：恢复自动检索注入（配合方案 A）

**位置**：protein design plugin 的 prompt 构建

```python
# 在 DESIGN_SYSTEM_PROMPT 或 design_cycle 开始时
if mcp_enabled and has_protein_tools:
    # 自动调用 consult 获取相关 lessons
    advice = await agent.call_tool("protein_consult", {
        "target": target,
        "conditions": conditions,
        "intervention": "mutate_cdr",  # 或当前阶段的干预类型
        "evaluation": evaluation_protocol,
    })
    
    if advice.get("items"):
        prompt += f"\n\n## Historical Lessons\n"
        for item in advice["items"][:3]:  # 前 3 条
            prompt += f"- {item['content']} (net: {item['net']}, {len(item['source_ids'])} observations)\n"
```

## 推荐实施顺序

1. **立即实施方案 A**（5-10 分钟）：
   - 更新 `REQUIRED_MEMORY_TOOLS` 包含 `protein_*` 工具名
   - 确保工具调用验证逻辑生效

2. **短期实施方案 B**（30 分钟）：
   - 在 design loop 首次迭代强制调用 `protein_check_status`
   - 给用户和模型可见的反馈

3. **中期优化方案 C**（1-2 小时）：
   - 恢复自动检索注入，但使用 MCP 工具
   - 测试与 legacy 模式的兼容性

## 验证步骤

1. **单元测试**：
   ```python
   def test_mcp_tool_validation():
       available = ["protein_check_status", "protein_search_history", "other_tool"]
       tool_calls = [{"function": {"name": "other_tool"}}]
       
       result = validate_tool_calls(tool_calls, available)
       assert not result["valid"]
       assert "protein_check_status" in result["error"]
   ```

2. **集成测试**：
   - 配置 MCP 模式，运行一次 design cycle
   - 检查 `messages.jsonl` 确认有 `protein_check_status` 调用
   - 检查 prompt 中是否注入了 lesson 内容

3. **回归验证**：
   - 用本次实验的配置重新运行
   - 确认至少有一次 `protein_*` 工具调用
   - 确认 lesson/skill 被 Agent 考虑（在 reasoning 或决策中提及）

## 相关文件

- Harness 端：
  - `opendde_harness/plugins/protein_design/*.py`
  - `opendde_harness/core/tool_validation.py`（可能）
  
- Protein Memory 端（已完成）：
  - `src/protein_memory/server.py` — MCP 工具定义
  - `src/protein_memory/adapters/agent_tools.py` — 工具 schema

## 预期效果

修复后，每次 design cycle 应该：
1. 至少调用一次 `protein_check_status`（方案 A 强制）
2. 首次循环自动注入记忆状态（方案 B）
3. 每次设计决策前自动检索相关 lessons（方案 C）

验证指标：
- `protein_*` 工具调用次数 > 0
- Agent 输出中提及 "lesson" 或 "historical"
- Decision reasoning 引用了记忆内容

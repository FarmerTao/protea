# Protea Validation 20261019 — 问题修复方案

基于 `/home/zkln/.opendde_harness/protea-validation-20261019` 实验结果分析。

---

## 问题 1：Laya 上下文预算超限导致 lesson 生成失败

### 现象
- 14 次判定完成，25 次失败
- `laya.log:6` — `HTTP 422 Unprocessable Entity`
- `memory.log` — 多处 `checkpoint HTTP/1.1" 422 Unprocessable Entity`

### 根本原因
`evolution.py:373-390` 构建证据列表时，把所有 `source_ids` 的证据一次性打包传给 `lesson_sufficiency` 判定：

```python
evidence = []
for ident in group["source_ids"]:
    record = records[ident]
    detail = record["metadata"]["evolution"]
    evidence.append({...})  # 可能有几十个证据

judgment = self.audit(
    "lesson_sufficiency",
    {"summary": group, "evidence": evidence},  # 整个列表一起发送
    {...}
)
```

当 `evidence` 列表很长时，编码后的 payload 超出 Laya 的上下文预算，被 `context_budget_exceeded` 检查拒绝。

### 修复方案

**方案 A：分批判定（推荐）**

1. 预估算 `evidence` 编码大小
2. 如果超过阈值（180 KB，留 buffer），分批处理
3. 每批独立调用 `lesson_sufficiency`
4. 合并判定结果：
   - 所有批次都是 `promote_prefer` → 最终 `promote_prefer`
   - 所有批次都是 `promote_avoid` → 最终 `promote_avoid`
   - 有分歧或任何批次 `hold` → 最终 `hold`

**方案 B：智能采样**

保留关键证据（最大/最小 score、最新、parent_id 覆盖），其余随机采样。

**实现位置**：`src/protein_memory/memory/evolution.py:373-409`

---

## 问题 2：cluster 蒸馏容量限制不一致

### 现象
- 输入文件约 303 KB
- `memory.log` 多处 `/api/v2/memory/protein/evolve failed (422); no local text fallback`
- 成功入队 → 触发蒸馏 → 拼接历史 → 超限失败

### 根本原因
- **入口**：允许单条轨迹 2 MB
- **执行器**：`trajectory_dream.py:122` 硬限制 240,000 字节

```python
# trajectory_dream.py:122
if len(encoded(request).encode()) > 240000:
    raise ValueError('Dream input exceeds explicit budget; not truncated')
```

后台合并历史轨迹时，`当前轨迹 + 历史累计` 达到 303 KB，超过执行器限制。

### 修复方案

**方案 1：统一入口和执行器限制（立即修复）**

1. 入口增加预检查：`当前轨迹 + 历史累计 <= 240 KB`
2. 超限时拒绝入队，返回明确错误：`"Dream queue would exceed 240KB budget after merging history"`
3. 建议用户：分割轨迹或清理历史

**方案 2：支持分段蒸馏（未来优化）**

允许更大输入，但执行器自动分段处理。

**实现位置**：
- 入口：`src/protein_memory/memory/evolution.py` 的 `dream` 操作
- 执行器：`src/protein_memory/memory/trajectory_dream.py:122`

---

## 问题 3：MCP 工具可用但 Agent 未调用

### 现象
- 配置显示 7 个 `protein_*` 工具已注册
- `memory.log` 显示**零次**工具调用
- Agent 直接完成设计，跳过记忆检索

### 根本原因（用户分析正确）

1. **强制调用检查失效**：
   - Harness 的强制调用检查仍针对旧工具名 `memory_status` / `memory_recall`
   - MCP 模式下新工具名是 `protein_check_status` / `protein_search_history`
   - 必需调用集合变成空集 → 模型可以跳过

2. **自动检索注入关闭**：
   - 切换 MCP 后，原来的宿主自动检索被关闭
   - 没有任何机制强制模型至少调用一次 `protein_check_status`

### 修复方案

**方案 A：更新强制调用列表（Harness 端）**

```python
# harness 端配置或代码
REQUIRED_MEMORY_TOOLS = {
    "memory_status",     # 旧名称（legacy）
    "memory_recall",
    "protein_check_status",   # MCP 新名称
    "protein_search_history",
}
```

**方案 B：Design Loop 首次强制注入（protein_memory 端）**

在 `antibody_design.py` 或 `phases.py` 的设计循环开始时，强制插入一次 `protein_check_status`：

```python
# 第一次 design_cycle 时
if cycle == 0:
    status = call_tool("protein_check_status", {})
    inject_into_prompt(f"Memory status: {status['observations']} observations, {status['lessons']} lessons")
```

**方案 C：恢复自动检索注入（推荐组合）**

在 MCP 模式下，仍然在 design prompt 中注入检索结果（来自 `consult()` 或 `recall()`）。

**实现位置**：
- 方案 A：Harness 端（不在 protein_memory repo）
- 方案 B/C：`src/protein_memory/adapters/harness.py` 或 workflow 文件

---

## 优先级建议

1. **立即修复**：问题 2（入口容量检查）— 5 分钟，防止继续失败
2. **高优先级**：问题 1（分批判定）— 30-60 分钟，解锁 lesson 生成
3. **高优先级**：问题 3（强制调用）— 需要 Harness 端协调

---

## 验证计划

**不要再跑一轮 GPU 实验碰运气**。应：

1. 用本次已保存的真实证据验证闭环：
   - 读取 `/home/zkln/.opendde_harness/protea-validation-20261019/memory/protea/host01-crlf2-tool-agent-gated-20261019/design/evidence/`
   - 手动触发 `consolidate(retry_pending=true)`
   - 确认 lesson/skill 生成成功

2. 单元测试覆盖：
   - 问题 1：构造 50 个证据的 mock group，验证分批逻辑
   - 问题 2：构造 300 KB 轨迹，验证入口拒绝
   - 问题 3：模拟 MCP 工具列表，验证强制调用检查

3. 闭环验证后，再启动 GPU 实验。

---

## 实现状态

- [ ] 问题 1：分批判定逻辑
- [ ] 问题 2：入口容量预检查
- [ ] 问题 3：强制调用修复（需 Harness 端）
- [ ] 验证脚本
- [ ] 单元测试

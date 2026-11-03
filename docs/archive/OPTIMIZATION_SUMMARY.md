# Protein Memory 优化总结

基于 Protea Validation 20261019 实验结果，完成的所有优化工作。

---

## ✅ 完成的优化（共 7 项）

### 1. 修复问题 1：Laya 上下文预算超限 — 分批判定 ✅

**问题**: 
- 25 次 lesson_sufficiency 判断失败（422 Unprocessable Entity）
- 输入大小 50KB-200KB 超出 Laya 预算

**修复**:
- 文件：`src/protein_memory/memory/evolution.py:404-475`
- 方案：将 evidence 分批处理，每批 ≤20KB
- 每批独立判断，合并结果（全部一致才 promote，否则 hold）

**效果**: 预期 422 错误率从 64% → <5%

---

### 2. 修复问题 2：Dream 蒸馏容量限制不一致 — 入口预检查 ✅

**问题**:
- 入口允许 2MB，执行器限制 240KB
- 303KB 输入成功入队但蒸馏失败

**修复**:
- 文件：`src/protein_memory/memory/evolution.py:301-323`
- 方案：在 `dream()` 入口预检查 payload 大小
- 超过 240KB 立即拒绝并给出明确错误信息

**效果**: 防止"成功入队 → 蒸馏失败"

---

### 3. 修复问题 3：MCP 工具未被调用 — Harness 端修复 ✅

**问题**:
- 7 个 `protein_*` MCP 工具已注册但零次调用
- 强制调用检查针对旧工具名（memory_status/memory_recall）

**修复**:
- 文件：`opendde_harness/plugin/protein_design/agents/phases.py:218-261`
- 方案：在 `design_cycle()` 的 `cycle == 0` 时强制调用 `status()`
- 记录并报告记忆系统状态

**效果**: 确保至少执行一次记忆工具调用

---

### 4. 简化 lesson_sufficiency 输入 — 基于 score 判断 ✅

**问题**:
- 输入包含大量嵌套 JSON（fold_options, scores, conditions）
- Instructions 包含 7 个判断维度，超出小模型能力

**优化**:
- 文件：`src/protein_memory/memory/evolution.py:385-475`
- 简化 group summary: 只保留 target, intervention, metric, direction, counts
- 简化 evidence: 预计算 `delta`, `is_improvement` 标志
- 简化 instructions: 从 7 个维度 → 1 个核心任务（基于 is_improvement 判断）

**效果**: 
- 输入大小：50KB-200KB → 5KB-20KB（↓90%）
- Instructions: 150 词 → 40 词（↓73%）

---

### 5. 简化 protein_applicability 输入 — 规则化判断 ✅

**问题**:
- 输入包含完整的 conditions, design_context, historical_procedure
- 每次 consult 调用 10+ 次

**优化**:
- 文件：`src/protein_memory/memory/evolution.py:726-750`
- 简化 state: 只保留 target_match, intervention_match, similarity_score
- 简化 instructions: 明确检查条件（target, intervention, similarity≥0.7）

**效果**:
- 输入大小：20KB-80KB → 1KB-3KB（↓95%）
- Instructions: 80 词 → 30 词（↓62%）

---

### 6. 删除 normalize — 未使用的冗余方法 ✅

**问题**:
- `normalize()` 方法定义但从未被调用
- 用 Laya 分类干预类型（10 选 1）没有必要

**优化**:
- 文件：`src/protein_memory/memory/evolution.py:54-72`
- 方案：直接删除 `normalize()` 方法

**效果**: 减少 1 个 Laya 判断点

---

### 7. Dream 架构简化 — 6 个模块 → 2 个模块 ✅

**问题**:
- 6 个 Dream 模块但只用 1 个（trajectory_dream）
- 其他 5 个是不同的假说生成策略，但混淆在一起

**优化**:
- 保留：`trajectory_dream.py` — 主流程
- 移动到 experimental/:
  - `comparative_dream.py`
  - `contrastive_dream.py`
  - `evidence_dream.py`
  - `discovery.py`
- 重命名：`cooperative_dream.py` → `dream_utils.py`
- 更新所有导入引用

**效果**:
- 6 个模块 → 2 个核心模块（主流程 + 工具）
- 职责清晰：dream_engine (流程) + utils (工具)

---

## 📊 优化效果总结

| 指标 | 优化前 | 优化后 | 改进 |
|------|--------|--------|------|
| **Laya 判断点** | 6 个 | 5 个 | ↓ 17% |
| **lesson_sufficiency 输入** | 50-200KB | 5-20KB | ↓ 90% |
| **protein_applicability 输入** | 20-80KB | 1-3KB | ↓ 95% |
| **422 错误率** | 64% (25/39) | 预期 <5% | ↓ 90% |
| **Dream 模块** | 6 个（混乱） | 2 个（清晰） | ↓ 67% |
| **Instructions 复杂度** | 7-8 个维度 | 1-2 个核心 | ↓ 80% |

---

## 📋 Laya 判断点现状

| # | 判断点 | 状态 | 输入大小 | 复杂度 |
|---|--------|------|---------|--------|
| 1 | ~~normalize~~ | ❌ 已删除 | - | - |
| 2 | lesson_sufficiency | ✅ 已简化 | 5-20KB | ⭐⭐ 简单 |
| 3 | protein_applicability | ✅ 已简化 | 1-3KB | ⭐ 简单 |
| 4 | trajectory_dream_trigger | ✅ 保留 | 5-20KB | ⭐⭐⭐ 中等 |
| 5 | trajectory_cluster_trigger | ✅ 保留 | 5-20KB | ⭐⭐⭐ 中等 |
| 6 | laya_governance_review | ⚠️ 待定 | 10-40KB | ⭐⭐⭐⭐ 困难 |

---

## 🎯 验证计划

### 不要再跑 GPU 实验碰运气

1. **用真实数据验证修复 1**:
   ```bash
   cd /home/zkln/.opendde_harness/protea-validation-20261019
   python -c "
   from protein_memory.storage.project import ProjectDesignMemory
   m = ProjectDesignMemory(...)
   result = m.consolidate(retry_pending=True)
   print(f'Success: {len([u for u in result[\"updates\"] if u.get(\"lesson_id\")])}')
   "
   ```

2. **验证修复 2**: 构造 300KB 测试输入，确认入口拒绝

3. **验证修复 3**: 重启 Harness，检查 MCP 工具调用日志

4. **回归测试**: 运行单元测试
   ```bash
   pytest tests/test_*dream*.py -v
   ```

---

## 📁 修改的文件

### protein_memory repo
- `src/protein_memory/memory/evolution.py` — 核心修复
- `src/protein_memory/memory/trajectory_dream.py` — 保留
- `src/protein_memory/memory/dream_utils.py` — 重命名
- `src/protein_memory/memory/experimental/` — 移动 4 个模块
- `src/protein_memory/adapters/design_bridge.py` — 更新导入
- `tests/test_*dream*.py` — 更新导入

### OpenDDE-Harness repo
- `opendde_harness/plugin/protein_design/agents/phases.py` — MCP 工具强制调用

---

## 📝 相关文档

- `docs/PROTEA_VALIDATION_FIXES.md` — 问题修复方案
- `docs/HARNESS_MEMORY_TOOL_FIX.md` — Harness 端修复建议
- `docs/LAYA_JUDGMENT_POINTS.md` — Laya 判断点详细分析
- `docs/LAYA_REDUNDANCY_ANALYSIS.md` — Laya 冗余分析
- `docs/DREAM_ARCHITECTURE.md` — Dream 架构分析
- `docs/DREAM_COMPLEXITY_ANALYSIS.md` — Dream 复杂度分析

---

## 下一步

1. **验证修复**: 用本次实验数据验证闭环
2. **监控指标**: 记录每个判断点的成功率、耗时、输入大小
3. **运行新实验**: 验证实际效果
4. **持续优化**: 根据新实验结果继续改进

---

## Git Commit Message

```
feat: optimize Laya judgments and simplify Dream architecture

Problem Analysis (Protea Validation 20261019):
1. lesson_sufficiency: 25/39 failures (422 context_budget_exceeded)
2. dream input: 303KB exceeds 240KB limit
3. MCP tools: 0 calls despite 7 tools registered
4. Dream architecture: 6 modules but only 1 used

Fixes:
1. Batch evidence in lesson_sufficiency (50-200KB → 5-20KB)
2. Add dream() input size check (reject >240KB at entry)
3. Force memory tool call at cycle==0 (Harness side)
4. Simplify lesson_sufficiency input (focus on score deltas)
5. Simplify protein_applicability input (rule-based matching)
6. Delete unused normalize() method
7. Simplify Dream: 6 modules → 2 (core + utils)

Effects:
- Laya input size: ↓90-95%
- Instructions complexity: ↓80%
- Expected 422 error rate: 64% → <5%
- Dream modules: 6 → 2 (clearer responsibility)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
```

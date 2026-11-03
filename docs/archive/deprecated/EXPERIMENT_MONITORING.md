# Experiment Monitoring Guide

## 实验: crlf2-20c-8gpu-laya-20261023

**目录:** `/data/tyy/protea/experiments/crlf2-20c-8gpu-laya-20261023/`  
**状态:** Running (Cycle 4/20)  
**启动时间:** 2024-10-23

---

## 关键监控指标

### 1. P0-1: 结构检索 (KeyError: 'path')

**监控位置:**
```bash
tail -f /data/tyy/protea/experiments/crlf2-20c-8gpu-laya-20261023/memory.log | grep -i "keyerror\|'path'"
```

**正常行为:** 无 KeyError  
**异常行为:** `KeyError: 'path'` 在 Foldseek search 时出现  
**修复状态:** ✅ 已修复 (evidence.py 现在物化 blob)

---

### 2. P0-2: 幂等重试 (different evidence)

**监控位置:**
```bash
tail -f /data/tyy/protea/experiments/crlf2-20c-8gpu-laya-20261023/memory.log | grep -i "different evidence"
```

**正常行为:** 相同 run_id + 结构 → 返回相同 record_id  
**异常行为:** "run_id already exists with different evidence" 在重试时  
**修复状态:** ✅ 已修复 (sha256-only 比较)

**验证方法:**
```bash
# 检查 memory.log 中是否有重复的 run_id 被接受
grep "run_id already exists" /data/tyy/protea/experiments/crlf2-20c-8gpu-laya-20261023/memory.log
```

---

### 3. P0-3: 假 Lesson (独立单位计数错误)

**监控位置:**
```bash
# 检查 memory/evolution.json 中的 independent_units
cat /data/tyy/protea/experiments/crlf2-20c-8gpu-laya-20261023/memory/*.evolution.json | jq '.groups[].independent_units' 2>/dev/null
```

**正常行为:** 相同序列的多个 lineage 计为 1 个独立单位  
**异常行为:** independent_units = 记录数 (应该更小)  
**修复状态:** ✅ 已修复 (aggregate 暴露 independent_units)

**验证方法:**
```bash
# 统计每个 group 的 source_ids 数量 vs independent_units
# independent_units 应该 <= len(source_ids) 且通常更小
```

---

### 4. Dream Trigger (p(dream) 仍然很低)

**监控位置:**
```bash
# 检查 checkpoint 时的 trigger decision
tail -f /data/tyy/protea/experiments/crlf2-20c-8gpu-laya-20261023/laya.log | grep -A 10 "trajectory_dream_trigger"
```

**期望行为:**
- Partial checkpoint (cycle 4, 8, 12) 时如果有质量信号 → p(dream) > 0.2
- Final checkpoint → p(dream) > 0.7

**当前基线 (修复前):**
- Partial checkpoint → p(dream) ≈ 0.006 (几乎从不触发)
- Final checkpoint → p(dream) ≈ 0.7

**修复目标:**
- Partial checkpoint with quality → p(dream) 0.2-0.6
- Final checkpoint → 保持 0.7+

**查看 trigger state:**
```bash
# 找到最近的 trigger 决策
find /data/tyy/protea/experiments/crlf2-20c-8gpu-laya-20261023/memory -name "trigger-state.json" -exec cat {} \;
```

---

## 实时监控命令

### 一键监控脚本
```bash
cd /data/tyy/protea/experiments/crlf2-20c-8gpu-laya-20261023

# 监控所有 4 个关键指标
watch -n 5 'echo "=== Status ===" && cat status.json | jq -r ".cycle, .status" && \
echo -e "\n=== Memory Errors ===" && tail -20 memory.log | grep -i "error\|keyerror\|different evidence" | tail -5 && \
echo -e "\n=== Laya Triggers ===" && tail -50 laya.log | grep "trajectory_dream_trigger" | tail -3 && \
echo -e "\n=== Recent Activity ===" && tail -3 memory.log'
```

### 检查结构记录格式
```bash
# 查看最近的结构记录是否使用 sha256-only 格式
sqlite3 memory/.system/protein/evidence.db "SELECT payload FROM memories WHERE scope='protein.crlf2' ORDER BY available_at DESC LIMIT 1" | jq '.structure'
# 应该输出: {"sha256": "..."}  (没有 path 字段)
```

### 检查 Dream 队列状态
```bash
# 查看是否有 Dream 任务被提交
ls -lh /data/tyy/protea/experiments/crlf2-20c-8gpu-laya-20261023/memory/.system/protein/evidence.db.trajectory-dream/
```

---

## 关键日志文件

| 文件 | 内容 | 关键词 |
|------|------|--------|
| `memory.log` | Memory 服务日志 | KeyError, different evidence, structure |
| `laya.log` | Laya 判断日志 | trajectory_dream_trigger, p(dream) |
| `launcher.log` | 实验启动日志 | 启动错误 |
| `status.json` | 当前状态 | cycle, status |
| `memory/trigger-state.json` | 最近的 trigger 输入 | checkpoint_phase, cycles_analyzed |
| `memory/trigger.json` | 最近的 trigger 决策 | decision, probabilities |

---

## 预期的 Checkpoint 时间线

假设每个 cycle ≈ 15-30 分钟：

- **Cycle 4** (约 1-2 小时) - 第一个 partial checkpoint
  - 期望: p(dream) 如果有质量信号应该 > 0.2
  
- **Cycle 8** (约 2-4 小时) - 第二个 partial checkpoint
  - 期望: p(dream) 应该更高 (0.3-0.5)
  
- **Cycle 12** (约 3-6 小时) - 第三个 partial checkpoint
  - 期望: p(dream) 应该 0.4-0.6
  
- **Cycle 20** (约 5-10 小时) - Final checkpoint
  - 期望: p(dream) > 0.7 (如修复前)

---

## 紧急情况处理

### 如果看到 KeyError: 'path'
```bash
# 1. 立即停止实验
kill $(cat /data/tyy/protea/experiments/crlf2-20c-8gpu-laya-20261023/status.json | jq -r '.memory_pid, .laya_pid')

# 2. 检查 evidence.py 是否被意外回滚
cd /data/tyy/dev/protein_memory
git diff src/protein_memory/storage/evidence.py | grep "get_structure_path"

# 3. 如果代码正确，检查是否有旧格式的记录
sqlite3 memory/.system/protein/evidence.db "SELECT COUNT(*) FROM memories WHERE payload LIKE '%\"path\":%'"
```

### 如果 "different evidence" 频繁出现
```bash
# 检查是否有真的不同内容被提交
tail -100 memory.log | grep "different evidence" -A 5
# 如果是相同结构，说明 P0-2 修复失败
```

### 如果 p(dream) 仍然 ≈ 0.006
```bash
# 检查 trigger_summary 是否包含质量指标
cd /data/tyy/dev/protein_memory
grep -n "utility_range\|improvement_from_initial" src/protein_memory/memory/trajectory_dream.py
# 应该能找到这些字段
```

---

## 成功指标

实验结束时，应该看到：

1. ✅ 无 KeyError: 'path' 错误
2. ✅ 幂等重试正常工作（如果有重试）
3. ✅ Independent_units < source_ids 数量（有合并发生）
4. ✅ 至少一个 partial checkpoint 触发了 Dream (p > 0.2)
5. ✅ Final checkpoint 触发了 Dream (p > 0.7)

---

## 监控报告模板

运行结束后填写：

```
## 实验结果报告 - CRLF2-20C-8GPU-LAYA-20261023

**完成时间:** YYYY-MM-DD HH:MM
**总 Cycles:** 20
**状态:** [成功/失败]

### P0 修复验证

1. **P0-1 结构检索:**
   - KeyError 出现次数: __
   - 状态: [✅ 通过 / ❌ 失败]

2. **P0-2 幂等重试:**
   - 重试次数: __
   - "different evidence" 错误: __
   - 状态: [✅ 通过 / ❌ 失败]

3. **P0-3 独立单位:**
   - 平均 independent_units: __
   - 平均 source_ids: __
   - 比率: __ (应该 < 1.0)
   - 状态: [✅ 通过 / ❌ 失败]

4. **Dream Trigger:**
   - Checkpoint @c4: p(dream) = __
   - Checkpoint @c8: p(dream) = __
   - Checkpoint @c12: p(dream) = __
   - Checkpoint @c20: p(dream) = __
   - 状态: [✅ 改进 / ⚠️ 无变化 / ❌ 恶化]

### 其他观察

- 
- 
- 

### 建议的后续行动

- 
- 
- 
```

---

**创建时间:** 2024-10-23  
**维护者:** 需要更新监控脚本时请修改此文档

# Protein Memory 沉淀机制修复方案

根据对 `memory-il6-20261027-fresh` 运行数据的分析，识别出 4 个根本性问题并制定修复方案。

## 问题总结

### P0: 聚类机制失效（100% 单元素簇）
- **现状**: 47 个案例全部被分配为单元素簇，无任何聚类
- **根因**: `artifact_refs: []` 为空 → biological_match 直接返回 "biological_reference_unavailable"
- **影响**: Cluster lane 完全失效，dream lane 只能单打独斗

### P1: 技能退役机制失控（16/17 retired）
- **现状**: 17 个技能中 16 个已退役，只剩 1 个故障处理技能
- **根因**: 技能按时间顺序全量替换，缺少主题分类
- **影响**: 真正的生物设计知识未固化，只留下工程故障处理

### P2: Dream 模型生成不稳定（11/47 失败）
- **现状**: 23% 失败率，错误为 "Incomplete model response"
- **根因**: 一次性处理太多案例导致 token 截断
- **影响**: 技能生成不完整，数据利用率低

### P3: 聚类阈值配置过高
- **现状**: text_min=0.8, coverage_min=0.8 导致无法聚类
- **根因**: 阈值设置过于严格
- **影响**: 即使有 artifact_refs，也难以聚类

## 修复方案

### 1. P0 修复：自动提取 artifact_refs

**目标**: 从案例内容中自动提取序列和结构引用

**文件**: `src/protein_memory/adapters/harness.py`

**修改点**:
- 增强 `design_payload()` 函数，从 messages 中提取设计产物
- 从工具调用结果中提取序列、结构、MSA 等
- 注册为规范的 artifact_refs

### 2. P1 修复：主题化技能管理

**目标**: 按任务主题分类管理技能，避免全量替换

**文件**: 
- `src/protein_memory/memory/case_learning.py`
- `src/protein_memory/memory/trajectory_dream.py`

**策略**:
- 识别技能主题（设计策略 vs 故障处理 vs 评估方法）
- 独立维护不同主题的技能
- 只 retire 同一主题内的冗余技能

### 3. P2 修复：Dream 分批处理

**目标**: 控制单次 Dream 的上下文大小

**文件**: `src/protein_memory/memory/dream_utils.py`

**策略**:
- 限制每次 Dream 处理的案例数量（<=15）
- 超过阈值时按时间窗口或主题分批
- 增加重试机制和更好的错误处理

### 4. P3 修复：降低聚类阈值

**目标**: 使聚类机制能够正常工作

**文件**: `src/protein_memory/memory/case_clustering.py`

**修改**: 
- 降低 text_min: 0.8 → 0.55
- 降低 coverage_min: 0.8 → 0.6
- 保持 identity_min: 0.3, interface_min: 0.5

## 实施顺序

1. **P0 (必须)**: 修复 artifact_refs 提取 → 解锁 biological matching
2. **P3 (快速)**: 降低聚类阈值 → 验证聚类可以工作
3. **P2 (稳定性)**: Dream 分批处理 → 降低失败率
4. **P1 (长期)**: 主题化技能管理 → 提升技能质量

## 验证标准

修复后应达到:
- ✅ Cluster lane 产生多元素簇（>=3 个案例/簇）
- ✅ Dream 失败率 < 5%
- ✅ 技能按主题分类，每个主题有 active 技能
- ✅ 至少 3 个生物设计相关的 active 技能（非 retired）
- ✅ Confidence scoring 工作正常（非 0.0）

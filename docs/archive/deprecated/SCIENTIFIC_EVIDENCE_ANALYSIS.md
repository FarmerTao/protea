# Protein Memory 科学 Evidence 保存机制分析

## 作为科学发现系统的 Evidence 要求

### 科学 Evidence 的核心要求
1. **可追溯性** - 能追溯到原始实验条件和数据
2. **可重现性** - 保存足够信息以重现实验
3. **完整性** - 不丢失关键科学数据
4. **可验证性** - 支持后续验证和审查
5. **长期保存** - 数据不会因格式变化而丢失
6. **结构完整** - 保存蛋白质3D结构信息

---

## 当前 Evidence 保存机制评估

### ✅ 优势

#### 1. **内容寻址存储 (Content-Addressed Storage)**
```python
# 每条 evidence 有唯一 SHA256 ID
record_id = hashlib.sha256(
    canonical([scope, payload]).encode()
).hexdigest()

# 优点：
# - 相同内容永远得到相同 ID
# - 防止重复存储
# - 数据完整性验证
# - 去中心化引用
```

**科学意义**：
- ✅ Evidence 可以通过哈希值精确引用
- ✅ 跨系统引用不会产生歧义
- ✅ 自动去重（相同实验不会重复记录）

#### 2. **结构化 Payload**
```python
payload = {
    "content": "实验描述文本",
    "kind": "case",                    # observation/case/lesson
    "target": "CRLF2",                 # 目标蛋白
    "conditions": {                    # 实验条件
        "assay": "AlphaFold3",
        "temperature": 298,
        "binder_type": "VHH",
        "protocol_version": "v2.1"
    },
    "outcome": {                       # 实验结果
        "affinity": 0.85,
        "ipTM": 0.78,
        "pLDDT": 92.3
    },
    "sources": [                       # 数据来源
        "harness:session:abc123",
        "structure:sha256:def456"
    ],
    "sequence": "MKTII...",            # 序列（标准化）
    "structure": {                     # 结构（内容寻址）
        "sha256": "abc123..."
    },
    "metadata": {                      # 额外元数据
        "timestamp": "2024-10-21T00:00:00Z",
        "researcher": "lab_001"
    }
}
```

**科学意义**：
- ✅ **conditions** 完整记录实验条件（可重现）
- ✅ **outcome** 保存所有测量结果（可验证）
- ✅ **sources** 建立数据溯源链
- ✅ **sequence** 标准化存储（去空格/大写）
- ✅ **structure** 通过 blob 保存原始文件

#### 3. **Blob 存储结构文件**
```python
# Structure 保存
structure_bytes = path.read_bytes()
structure_hash = self.blob_store.put(structure_bytes)
structure = {"sha256": structure_hash}

# Blob 特性
- zstd-19 压缩（~4-5x）
- 内容寻址（相同结构只存一次）
- 完整性验证（读取时验证 SHA256）
- 分片存储（前2字符作为目录）
```

**科学意义**：
- ✅ **原始结构文件完整保存**（PDB/CIF/mmCIF）
- ✅ 高压缩比节省存储（12K 结构 ~0.9GB）
- ✅ 自动去重（相同结构共享存储）
- ✅ 完整性保证（损坏会被检测到）

#### 4. **多模态检索**
```python
# 文本检索（FTS5）
CREATE VIRTUAL TABLE memory_fts USING fts5(id UNINDEXED, body)

# 序列检索（MMseqs2）
sequence_search.search(query_sequence, top_k=10)

# 结构检索（Foldseek）
foldseek.search(query_structure, top_k=10)
```

**科学意义**：
- ✅ 支持文本关键词搜索
- ✅ 支持序列相似性搜索（找同源设计）
- ✅ 支持结构相似性搜索（找结构类似物）
- ✅ 多模态联合检索

#### 5. **Governance 治理**
```python
governance = {
    "status": "approved",           # draft/review/approved/deprecated
    "quality": 0.85,                # 质量评分
    "citations": 3,                 # 被引用次数
    "last_reviewed": "2024-10-21"
}
```

**科学意义**：
- ✅ Evidence 质量控制
- ✅ 支持同行评审流程
- ✅ 追踪 evidence 使用情况

#### 6. **Immutable 不可变**
```python
# Evidence 一旦记录不可修改
# 修正 = 创建新记录 + 标记来源
INSERT OR IGNORE INTO memories(id, scope, available_at, payload)

# 修正示例
new_record = {
    "content": "更正的结果",
    "sources": ["correction_of:old_record_id"],
    ...
}
```

**科学意义**：
- ✅ 保留完整历史（包括错误）
- ✅ 透明的修正链
- ✅ 符合科学诚信原则

---

## ⚠️ 当前不足

### 1. **缺少实验协议详细记录**
```python
# 当前
conditions = {
    "assay": "AlphaFold3",
    "protocol_version": "v2.1"
}

# 科学需要
conditions = {
    "assay": "AlphaFold3",
    "protocol_version": "v2.1",
    "protocol_detail": {
        "model_params": {...},
        "sampling_steps": 200,
        "random_seed": 42,
        "compute_resources": "8xA100"
    },
    "reagents": {
        "buffer": "PBS pH 7.4",
        "temperature": 298
    }
}
```

**影响**：协议细节不足可能影响实验重现

### 2. **缺少负面结果的系统化存储**
```python
# 当前主要存储成功的设计
# 失败的尝试信息可能丢失

# 应该
outcome = {
    "success": False,
    "failure_mode": "aggregation",
    "affinity": None,
    "error_message": "Protein aggregated during folding"
}
```

**影响**：负面结果对科学发现同样重要，避免重复错误

### 3. **缺少实验不确定性量化**
```python
# 当前
outcome = {"affinity": 0.85}

# 科学需要
outcome = {
    "affinity": {
        "value": 0.85,
        "std": 0.03,           # 标准差
        "n_replicates": 3,     # 重复次数
        "confidence": 0.95      # 置信区间
    }
}
```

**影响**：无法评估结果的可靠性

### 4. **缺少原始数据链接**
```python
# 当前
sources = ["harness:session:abc123"]

# 科学需要
sources = [
    "raw_data:s3://bucket/experiment_20241021/",
    "notebook:jupyter://lab.server/notebook.ipynb",
    "instrument:AF3_server_001",
    "parent_experiment:sha256:xyz789"
]
```

**影响**：难以追溯到原始数据

### 5. **缺少版本控制和数据血统**
```python
# 当前：单一版本快照
# 无法追踪 evidence 的演化过程

# 应该
lineage = {
    "parent_experiments": ["exp_001", "exp_002"],
    "derived_from": "protocol_v1",
    "supersedes": ["old_exp_003"],
    "version": "2.1",
    "change_reason": "improved protocol"
}
```

**影响**：难以理解 evidence 的演化历史

### 6. **缺少标准化的计量单位**
```python
# 当前：单位隐含在字段名中
outcome = {"affinity": 0.85}  # 什么单位？

# 应该
outcome = {
    "affinity": {
        "value": 0.85,
        "unit": "kcal/mol",
        "method": "rosetta_score"
    }
}
```

**影响**：跨实验比较困难

---

## 🎯 改进建议

### Priority 1: 增强实验条件记录

```python
class ExperimentalConditions:
    """标准化实验条件"""
    protocol: str                    # 协议名称
    protocol_version: str            # 版本
    protocol_detail: dict            # 详细参数
    environment: dict                # 环境条件
    reagents: dict                   # 试剂信息
    equipment: dict                  # 设备信息
    quality_controls: list[dict]     # 质控检查
```

### Priority 2: 系统化负面结果

```python
outcome = {
    "success": bool,
    "primary_metric": {...},
    "secondary_metrics": {...},
    "failure_mode": str | None,      # 失败模式分类
    "issues": list[str],             # 遇到的问题
    "lessons_learned": str           # 经验教训
}
```

### Priority 3: 不确定性量化

```python
class Measurement:
    value: float
    uncertainty: float               # 不确定度
    unit: str                        # 单位
    method: str                      # 测量方法
    n_replicates: int                # 重复数
    confidence_level: float          # 置信水平
```

### Priority 4: 增强溯源链

```python
sources = {
    "raw_data": ["s3://..."],
    "parent_experiments": ["sha256:..."],
    "protocols": ["protocol:v2.1"],
    "instruments": ["AF3_001"],
    "analysis_code": ["github:repo/commit_hash"]
}
```

### Priority 5: 标准化元数据

```python
metadata = {
    "timestamp": "ISO8601",
    "researcher": {"id": "...", "orcid": "..."},
    "lab": {"id": "...", "ror": "..."},
    "funding": ["grant_001", "grant_002"],
    "ethics_approval": "IRB_2024_001",
    "data_availability": "public/restricted/private"
}
```

---

## 📊 当前 vs 理想状态对比

| 方面 | 当前状态 | 理想状态 | 差距 |
|------|---------|---------|------|
| **内容寻址** | ✅ 完整 | ✅ 完整 | 无 |
| **结构保存** | ✅ 完整 | ✅ 完整 | 无 |
| **序列标准化** | ✅ 完整 | ✅ 完整 | 无 |
| **多模态检索** | ✅ 完整 | ✅ 完整 | 无 |
| **数据完整性** | ✅ 完整 | ✅ 完整 | 无 |
| **实验条件** | ⚠️ 基础 | ✅ 详细 | 中等 |
| **负面结果** | ⚠️ 隐含 | ✅ 系统化 | 中等 |
| **不确定性** | ❌ 缺失 | ✅ 完整 | 大 |
| **原始数据链接** | ⚠️ 部分 | ✅ 完整 | 中等 |
| **版本血统** | ❌ 缺失 | ✅ 完整 | 大 |
| **标准单位** | ❌ 隐含 | ✅ 明确 | 中等 |

---

## 💡 总结

### 当前系统的优势
1. ✅ **核心数据保存完整**：序列、结构、条件、结果
2. ✅ **技术架构先进**：内容寻址、blob 存储、多模态检索
3. ✅ **数据完整性保证**：SHA256 验证、不可变记录
4. ✅ **可扩展性好**：metadata 字段支持扩展

### 主要改进空间
1. ⚠️ **实验协议详细度**：需要更详细的协议参数
2. ⚠️ **不确定性量化**：缺少测量误差和置信区间
3. ⚠️ **负面结果**：需要系统化存储失败案例
4. ⚠️ **数据溯源**：需要更完整的溯源链

### 建议优先级
1. **短期**：在 metadata 中增加协议详细信息和不确定性
2. **中期**：系统化负面结果存储
3. **长期**：建立完整的数据血统和溯源系统

**结论**：当前系统的核心机制（内容寻址、结构保存、多模态检索）非常适合科学发现，主要改进方向是增强实验元数据的完整性和标准化。

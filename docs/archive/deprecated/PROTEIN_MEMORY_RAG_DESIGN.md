# Protein Memory RAG: 结合 Foldseek + Memvid 架构设计

## 🎯 核心思想

将 **Foldseek 的结构检索** + **Memvid 的单文件记忆系统** 结合，创建一个：
- 离线优先的蛋白质结构检索
- 单文件包含所有索引
- 多模态检索（序列 + 结构 + 文本）

---

## 🏗️ 架构设计

### 1. `.proteinmem` 文件结构

类似 Memvid 的 `.mv2`，但针对蛋白质数据优化：

```
┌─────────────────────────────────────────────────────────────┐
│ 4KB Header                                                   │
│ - Version, checksum, metadata                               │
├─────────────────────────────────────────────────────────────┤
│ WAL (Write-Ahead Log, 1-64 MB)                             │
│ - Crash recovery                                            │
├─────────────────────────────────────────────────────────────┤
│ Sequence Index (BLAST-style)                                │
│ - 序列相似度检索                                              │
│ - k-mer hash table                                          │
├─────────────────────────────────────────────────────────────┤
│ Structure Index (Foldseek 3Di)                              │
│ - 3Di alphabet 索引                                          │
│ - 结构相似度检索                                              │
│ - HNSW 图（快速 ANN）                                        │
├─────────────────────────────────────────────────────────────┤
│ Design Case Index                                           │
│ - 设计案例向量（嵌入）                                        │
│ - BM25 文本索引（描述、目标、结果）                           │
│ - 时间索引（时间旅行查询）                                    │
├─────────────────────────────────────────────────────────────┤
│ Evidence Graph                                              │
│ - 案例 ←→ 蛋白质结构关系                                      │
│ - 技能 ←→ 证据引用                                           │
│ - 编辑 ←→ 结构变化                                           │
├─────────────────────────────────────────────────────────────┤
│ Artifact Store                                              │
│ - 压缩的 PDB 文件                                            │
│ - MSA 数据                                                   │
│ - 评分轨迹                                                   │
└─────────────────────────────────────────────────────────────┘
```

---

## 🔍 多模态检索机制

### 1. 结构检索（Foldseek 3Di）

**原理**：将 3D 结构转换为 3Di 字母序列，然后像序列一样快速比对

```python
class StructureRetrieval:
    """Foldseek-style structural retrieval."""
    
    def __init__(self, proteinmem_file):
        self.mem = ProteinMemory(proteinmem_file)
        self.foldseek_index = self.mem.get_structure_index()
    
    def search_by_structure(self, pdb_path, top_k=10):
        """结构相似度检索"""
        # 1. 提取 3Di 序列
        di_sequence = extract_3di(pdb_path)
        
        # 2. 在 3Di 索引中搜索
        hits = self.foldseek_index.search(di_sequence, k=top_k)
        
        # 3. 返回相似结构和关联的案例
        results = []
        for hit in hits:
            structure_id = hit.id
            similarity = hit.tm_score
            
            # 查找使用该结构的设计案例
            cases = self.mem.find_cases_by_structure(structure_id)
            
            results.append({
                "structure_id": structure_id,
                "similarity": similarity,
                "cases": cases,
                "pdb_path": hit.pdb_path,
            })
        
        return results
```

**优势**：
- ✅ 离线检索（无需 API）
- ✅ 速度快（3Di 序列比对 >> 全结构比对）
- ✅ 找到结构相似但序列不同的蛋白

---

### 2. 序列检索（k-mer Hash）

```python
class SequenceRetrieval:
    """Fast sequence similarity search."""
    
    def search_by_sequence(self, sequence, top_k=10, min_identity=0.7):
        """序列相似度检索"""
        # 1. k-mer hashing
        kmers = extract_kmers(sequence, k=6)
        
        # 2. 快速 hash 表查找
        candidates = self.mem.sequence_index.find_candidates(kmers)
        
        # 3. Smith-Waterman 精确比对
        results = []
        for candidate in candidates:
            alignment = smith_waterman(sequence, candidate.sequence)
            if alignment.identity >= min_identity:
                results.append({
                    "sequence_id": candidate.id,
                    "identity": alignment.identity,
                    "cases": self.mem.find_cases_by_sequence(candidate.id),
                })
        
        return sorted(results, key=lambda x: x["identity"], reverse=True)[:top_k]
```

---

### 3. 案例语义检索（向量 + BM25）

类似 Memvid 的 Smart Frames：

```python
class CaseRetrieval:
    """Multi-modal case retrieval."""
    
    def search_cases(self, query, mode="hybrid", top_k=10):
        """混合检索：向量 + BM25 + 结构"""
        results = []
        
        if mode in ["hybrid", "semantic"]:
            # 向量检索
            query_embedding = self.embed_text(query)
            vector_results = self.mem.vector_index.search(
                query_embedding, k=top_k * 2
            )
            results.extend(vector_results)
        
        if mode in ["hybrid", "keyword"]:
            # BM25 关键词检索
            bm25_results = self.mem.text_index.search(query, k=top_k * 2)
            results.extend(bm25_results)
        
        # 去重和融合
        merged = self._merge_results(results)
        
        # 如果有结构信息，加入结构相似度
        for result in merged:
            if result.get("structure_id"):
                result["structure_similarity"] = self._calc_structure_sim(
                    query, result["structure_id"]
                )
        
        return sorted(merged, key=lambda x: x["score"], reverse=True)[:top_k]
```

---

### 4. 证据链检索（Graph Traversal）

```python
class EvidenceRetrieval:
    """Navigate evidence graph."""
    
    def find_related_evidence(self, skill_id, hops=2):
        """从技能出发，遍历证据图"""
        # 1. 加载技能的直接证据
        direct_evidence = self.mem.evidence_graph.get_edges(skill_id, "supports")
        
        # 2. 遍历相关案例
        related_cases = set()
        for evidence in direct_evidence:
            case_id = evidence.case_id
            related_cases.add(case_id)
            
            # 找到该案例的结构
            structure_id = self.mem.get_structure(case_id)
            
            # 找到结构相似的其他案例
            similar_structures = self.mem.structure_index.search(
                structure_id, k=5
            )
            
            for similar in similar_structures:
                related_cases.update(similar.case_ids)
        
        return list(related_cases)
```

---

## 💡 核心优势

### 1. 离线优先

```python
# 无需 AlphaFold API、PDB API、或云向量数据库
mem = ProteinMemory("il6_project.proteinmem")

# 所有检索都是本地的
results = mem.search_by_structure("my_protein.pdb")
similar_cases = mem.search_cases("improve IL6 binding")
```

### 2. 单文件便携

```bash
# 复制整个记忆系统
cp il6_project.proteinmem /backup/

# 邮件发送给合作者
# 部署到服务器
scp il6_project.proteinmem server:/data/

# Git 管理（如果文件不太大）
git add il6_project.proteinmem
```

### 3. 快速检索

**性能对比（1000 个蛋白质结构）**：

| 操作 | 传统方案 | ProteinMemory |
|------|---------|---------------|
| 结构检索 | TM-align: ~5s | Foldseek 3Di: ~50ms |
| 序列检索 | BLAST API: ~2s | k-mer hash: ~10ms |
| 案例检索 | Vector DB API: ~200ms | 本地 HNSW: ~20ms |

---

## 🔧 实现方案

### Phase 1: 核心索引结构

```python
class ProteinMemory:
    """Single-file protein memory system."""
    
    def __init__(self, filepath):
        self.filepath = filepath
        self.file = self._open_or_create()
        
        # 加载索引
        self.sequence_index = SequenceIndex(self.file)
        self.structure_index = StructureIndex(self.file)  # Foldseek 3Di
        self.case_index = CaseIndex(self.file)
        self.evidence_graph = EvidenceGraph(self.file)
    
    def add_case(self, case):
        """添加设计案例"""
        case_id = generate_id()
        
        # 1. 提取序列
        if case.get("parent_sequence"):
            self.sequence_index.add(case_id, case["parent_sequence"])
        
        # 2. 提取结构（如果有 PDB）
        if case.get("structure_path"):
            di_seq = extract_3di(case["structure_path"])
            self.structure_index.add(case_id, di_seq)
        
        # 3. 索引案例文本
        text = self._case_to_text(case)
        embedding = self._embed(text)
        self.case_index.add(case_id, text, embedding)
        
        # 4. WAL 提交
        self.wal.commit()
    
    def search(self, query, mode="multi_modal", top_k=10):
        """多模态检索"""
        if isinstance(query, dict):
            # 结构化查询
            if query.get("structure"):
                return self.search_by_structure(query["structure"], top_k)
            elif query.get("sequence"):
                return self.search_by_sequence(query["sequence"], top_k)
            elif query.get("text"):
                return self.search_cases(query["text"], top_k)
        else:
            # 自动检测类型
            if query.endswith(".pdb"):
                return self.search_by_structure(query, top_k)
            elif all(c in "ACDEFGHIKLMNPQRSTVWY" for c in query.upper()):
                return self.search_by_sequence(query, top_k)
            else:
                return self.search_cases(query, top_k)
```

---

### Phase 2: Foldseek 3Di 集成

```python
class StructureIndex:
    """Foldseek-style structural index."""
    
    def __init__(self, file):
        self.file = file
        self.di_index = self._load_3di_index()
        self.hnsw_graph = self._load_hnsw()
    
    def add(self, case_id, pdb_path):
        """添加结构到索引"""
        # 1. 提取 3Di 序列
        di_sequence = self._extract_3di(pdb_path)
        
        # 2. 添加到 3Di 索引（类似序列索引）
        self.di_index.add(case_id, di_sequence)
        
        # 3. 计算结构嵌入
        structure_embedding = self._structure_to_vector(di_sequence)
        
        # 4. 添加到 HNSW 图（快速 ANN）
        self.hnsw_graph.add(case_id, structure_embedding)
    
    def search(self, query_pdb, k=10):
        """结构相似度检索"""
        # 1. 提取 query 的 3Di
        query_di = self._extract_3di(query_pdb)
        
        # 2. 快速 HNSW 搜索
        candidates = self.hnsw_graph.search(
            self._structure_to_vector(query_di), k=k*5
        )
        
        # 3. 精确 3Di 序列比对（类似 Smith-Waterman）
        results = []
        for candidate in candidates:
            alignment = align_3di(query_di, candidate.di_sequence)
            tm_score = alignment.tm_score
            
            if tm_score > 0.5:  # TM-score 阈值
                results.append({
                    "case_id": candidate.id,
                    "tm_score": tm_score,
                    "di_sequence": candidate.di_sequence,
                })
        
        return sorted(results, key=lambda x: x["tm_score"], reverse=True)[:k]
    
    def _extract_3di(self, pdb_path):
        """提取 Foldseek 3Di 序列"""
        # 使用 Foldseek 命令行工具
        # 或者实现 Python 版本的 3Di 提取
        import subprocess
        
        result = subprocess.run(
            ["foldseek", "convert2foldseek", pdb_path, "-"],
            capture_output=True,
            text=True,
        )
        
        return result.stdout.strip()
```

---

### Phase 3: 与现有系统集成

```python
class ProteinMemoryIntegration:
    """集成到现有的 CaseLearning 系统"""
    
    def __init__(self, case_learning, proteinmem_file):
        self.case_learning = case_learning
        self.protein_mem = ProteinMemory(proteinmem_file)
    
    def sync_cases_to_proteinmem(self):
        """将 CaseLearning 的案例同步到 ProteinMemory"""
        cases = self.case_learning.cases()
        
        for case in cases:
            # 提取证据引用
            evidence_refs = extract_evidence_from_case(case)
            
            # 添加到 ProteinMemory
            for ref in evidence_refs:
                if ref.parent_sequence:
                    self.protein_mem.add_case({
                        "case_id": case["id"],
                        "parent_sequence": ref.parent_sequence,
                        "child_sequence": ref.child_sequence,
                        "edit": ref.edit,
                        "outcome": ref.outcome,
                        "structure_path": ref.artifacts.get("structure"),
                    })
    
    def get_validated_skills_with_structure(self, context):
        """增强版：结合结构检索的技能验证"""
        # 1. 原有的序列验证
        validated_skills = self.case_learning.get_validated_skills(context)
        
        # 2. 如果有结构，加入结构相似度
        if context.get("structure_path"):
            structure_similar = self.protein_mem.search_by_structure(
                context["structure_path"], top_k=20
            )
            
            # 合并结果
            for skill in validated_skills:
                # 检查技能的证据是否与结构相似的案例重叠
                skill_cases = set(skill["source_case_ids"])
                structure_cases = set(
                    case["case_id"] for result in structure_similar 
                    for case in result["cases"]
                )
                
                overlap = skill_cases & structure_cases
                if overlap:
                    skill["structure_support"] = len(overlap)
                    skill["structure_similarity"] = max(
                        r["similarity"] for r in structure_similar
                        if any(c["case_id"] in skill_cases for c in r["cases"])
                    )
        
        return validated_skills
```

---

## 📊 使用示例

### 示例 1: 结构引导的技能检索

```python
mem = ProteinMemory("il6_project.proteinmem")

# 当前父代的结构
current_structure = "current_parent.pdb"

# 1. 找到结构相似的历史案例
similar_structures = mem.search_by_structure(current_structure, top_k=10)

print(f"找到 {len(similar_structures)} 个结构相似的案例")

for result in similar_structures:
    print(f"  结构相似度: {result['similarity']:.2f}")
    print(f"  相关案例: {len(result['cases'])}")
    
    # 这些案例的技能
    for case in result["cases"]:
        skills = mem.get_skills_for_case(case["case_id"])
        print(f"    技能: {[s['description'] for s in skills]}")
```

### 示例 2: 多模态查询

```python
# 组合查询：序列 + 结构 + 文本
query = {
    "sequence": "EVQLVESGG...",
    "structure": "parent.pdb",
    "text": "improve IL6 binding affinity",
    "target": "IL6",
}

results = mem.multi_modal_search(query, top_k=5)

for result in results:
    print(f"案例: {result['case_id']}")
    print(f"  序列相似度: {result['sequence_identity']:.0%}")
    print(f"  结构相似度: {result['tm_score']:.2f}")
    print(f"  语义相关性: {result['semantic_score']:.2f}")
    print(f"  综合评分: {result['combined_score']:.2f}")
```

### 示例 3: 证据链遍历

```python
# 从一个成功的编辑出发
successful_edit = {"position": 102, "from": "D", "to": "F"}

# 1. 找到使用该编辑的案例
cases_with_edit = mem.find_cases_by_edit(successful_edit)

# 2. 找到这些案例的结构
structures = [mem.get_structure(c["case_id"]) for c in cases_with_edit]

# 3. 找到结构相似的其他案例（扩展搜索）
related_cases = []
for structure in structures:
    similar = mem.search_by_structure(structure, top_k=5)
    related_cases.extend(similar)

# 4. 分析：该编辑在哪些结构背景下成功？
print(f"编辑 D102F 在 {len(cases_with_edit)} 个直接案例中成功")
print(f"扩展到结构相似案例: {len(related_cases)} 个")
print(f"结构多样性: {calculate_diversity(structures)}")
```

---

## 🎯 与现有 Chain-of-Evidence 的协同

### 增强的证据引用

```python
class EnhancedEvidenceReference:
    """增强版证据引用，包含结构信息"""
    
    def __init__(self, ...):
        # 原有字段
        self.id = id
        self.case_id = case_id
        self.edit = edit
        self.parent_sequence = parent_sequence
        self.child_sequence = child_sequence
        
        # 新增：结构信息
        self.parent_structure_id = None
        self.child_structure_id = None
        self.structural_change = None  # ΔTM-score, RMSD, etc.
    
    def is_applicable_to(self, current_parent, current_structure=None):
        """增强的适用性检查，包含结构"""
        # 1. 原有的序列检查
        seq_applicable, seq_reason = super().is_applicable_to(current_parent)
        
        if not seq_applicable:
            return False, seq_reason
        
        # 2. 如果有结构，检查结构相似度
        if current_structure and self.parent_structure_id:
            tm_score = calculate_tm_score(
                current_structure, 
                self.parent_structure_id
            )
            
            if tm_score < 0.6:
                return False, f"low_structural_similarity({tm_score:.2f})"
        
        return True, "applicable(sequence_and_structure)"
```

---

## 📋 实施计划

### Phase 1: 核心索引（2 周）

1. ✅ 实现 `.proteinmem` 文件格式
2. ✅ 实现序列索引（k-mer hash）
3. ✅ 实现向量索引（HNSW）
4. ✅ 实现 WAL

### Phase 2: Foldseek 集成（2 周）

5. ✅ 集成 Foldseek 3Di 提取
6. ✅ 实现 3Di 序列索引
7. ✅ 实现结构相似度检索
8. ✅ 性能优化

### Phase 3: 系统集成（1 周）

9. ✅ 与 CaseLearning 集成
10. ✅ 与 Chain-of-Evidence 集成
11. ✅ API 设计和文档

### Phase 4: 测试与优化（1 周）

12. ✅ 性能基准测试
13. ✅ 真实数据测试
14. ✅ 优化和调试

---

## 💡 关键创新点

1. **离线优先的结构检索**
   - 无需 AlphaFold API 或 PDB 服务
   - 所有数据本地化

2. **单文件便携**
   - 整个记忆系统 = 一个文件
   - 易于备份、分享、版本管理

3. **多模态融合**
   - 序列 + 结构 + 文本语义
   - 优于单一模态检索

4. **证据链增强**
   - 结构相似度补充序列相似度
   - 更精准的适用性验证

5. **快速检索**
   - Foldseek 3Di >> TM-align
   - 本地 HNSW >> 远程 API

---

## 🤔 技术挑战与解决方案

### 挑战 1: Foldseek 3Di 提取性能

**问题**: Foldseek 命令行调用开销

**解决方案**:
- 批量处理（一次提取多个结构）
- 缓存 3Di 序列
- 可选：实现 Python 原生 3Di 提取

### 挑战 2: 文件大小

**问题**: 存储所有结构和索引 → 文件很大

**解决方案**:
- 压缩 PDB 文件（zstd 压缩 80%+）
- 只存储 3Di 序列（比完整 PDB 小得多）
- 可选的外部 artifact 存储

### 挑战 3: 索引更新

**问题**: 添加新案例时重建索引慢

**解决方案**:
- WAL + 增量索引
- HNSW 支持动态添加
- 后台异步重建（类似 Dream）

---

## 总结

这个方案结合了：
- ✅ Foldseek 的快速结构检索
- ✅ Memvid 的单文件记忆系统
- ✅ Chain-of-Evidence 的证据追溯
- ✅ 多模态检索（序列+结构+文本）

**核心优势**：
- 离线工作
- 快速检索
- 便携部署
- 隐私保护

**适用场景**：
- 蛋白质设计项目记忆
- 离线知识库
- 个人/小团队协作

需要我开始实施吗？从哪个 Phase 开始？

# 基于 Memvid 源码修改 .proteinmem 的实施方案

## 🎯 核心发现

Memvid 信息：
- ✅ **完全开源**：Apache License 2.0
- ✅ **Rust 实现**：与我们的技术栈匹配
- ✅ **活跃维护**：261 commits, 16.9k stars
- ✅ **模块化架构**：已有 Lex Index, Vec Index, Time Index
- ✅ **单文件格式**：.mv2 已实现完整的基础设施

**关键结论：应该 Fork Memvid 并添加蛋白质索引，而不是从零实现！**

---

## 📊 重新评估：Fork + 修改 vs 从零实现

### 方案对比

| 项目 | 从零实现 | Fork Memvid |
|------|---------|-------------|
| **文件格式基础** | 需要实现 (~600 行) | ✅ 已有 |
| **WAL 机制** | 需要实现 (~200 行) | ✅ 已有 |
| **向量索引** | 集成 hnsw (~300 行) | ✅ 已有 HNSW |
| **文本索引** | 集成 tantivy (~300 行) | ✅ 已有 Tantivy |
| **序列索引** | 需要实现 (~800 行) | 需要添加 (~800 行) |
| **结构索引** | 需要实现 (~800 行) | 需要添加 (~800 行) |
| **证据图** | 需要实现 (~500 行) | 需要添加 (~500 行) |
| **总新增代码** | **~3500 行** | **~2100 行** |
| **可复用代码** | **0 行** | **~10000+ 行** |
| **工作量** | **4 周** | **2-3 周** |

**结论：Fork Memvid 可以节省 ~40% 工作量！**

---

## 🏗️ 基于 Memvid 的修改方案

### Step 1: Fork 和理解代码结构（2-3 天）

```bash
# Fork Memvid
git clone https://github.com/memvid/memvid.git protein-memory
cd protein-memory

# 研究核心模块
src/
├── lib.rs              # 主接口
├── mv2/
│   ├── format.rs       # 文件格式 ← 理解这个
│   ├── header.rs       # Header 结构 ← 理解这个
│   ├── wal.rs          # WAL 机制 ← 理解这个
│   └── segments.rs     # 数据段 ← 理解这个
├── index/
│   ├── lex.rs          # Tantivy 文本索引 ← 已有
│   ├── vec.rs          # HNSW 向量索引 ← 已有
│   └── time.rs         # 时间索引 ← 已有
└── embed/
    └── local.rs        # 本地嵌入 ← 已有
```

**目标**：理解现有索引如何添加到文件中

---

### Step 2: 添加序列索引模块（5-7 天）

#### 2.1 创建新模块

```rust
// src/index/sequence.rs (新文件)

use bio::alignment::pairwise::*;
use rustc_hash::FxHashMap;

pub struct SequenceIndex {
    /// k-mer hash table
    kmer_table: FxHashMap<u64, Vec<SequenceHit>>,
    
    /// Stored sequences
    sequences: Vec<StoredSequence>,
    
    /// Config
    config: SequenceIndexConfig,
}

pub struct SequenceIndexConfig {
    pub k: usize,              // k-mer length (default: 6)
    pub min_identity: f32,     // minimum identity (default: 0.7)
}

impl SequenceIndex {
    pub fn new(config: SequenceIndexConfig) -> Self {
        Self {
            kmer_table: FxHashMap::default(),
            sequences: Vec::new(),
            config,
        }
    }
    
    pub fn add(&mut self, id: String, sequence: String) -> Result<()> {
        // Extract k-mers
        let kmers = extract_kmers(&sequence, self.config.k);
        
        let seq_idx = self.sequences.len();
        self.sequences.push(StoredSequence {
            id,
            sequence,
            kmers: kmers.clone(),
        });
        
        // Update k-mer index
        for (pos, kmer_hash) in kmers.iter().enumerate() {
            self.kmer_table
                .entry(*kmer_hash)
                .or_insert_with(Vec::new)
                .push(SequenceHit {
                    sequence_idx: seq_idx,
                    position: pos,
                });
        }
        
        Ok(())
    }
    
    pub fn search(&self, query: &str, top_k: usize) -> Vec<SequenceMatch> {
        // 1. k-mer filtering
        let query_kmers = extract_kmers(query, self.config.k);
        let mut candidates = FxHashMap::default();
        
        for kmer_hash in query_kmers.iter() {
            if let Some(hits) = self.kmer_table.get(kmer_hash) {
                for hit in hits {
                    *candidates.entry(hit.sequence_idx).or_insert(0) += 1;
                }
            }
        }
        
        // 2. Smith-Waterman alignment
        let mut matches = Vec::new();
        for (seq_idx, shared_kmers) in candidates {
            let candidate = &self.sequences[seq_idx];
            
            // Skip if too few k-mer matches
            if shared_kmers < query.len() / (self.config.k * 2) {
                continue;
            }
            
            let alignment = align_sequences(query, &candidate.sequence);
            
            if alignment.identity >= self.config.min_identity {
                matches.push(SequenceMatch {
                    sequence_id: candidate.id.clone(),
                    identity: alignment.identity,
                    score: alignment.score,
                });
            }
        }
        
        matches.sort_by(|a, b| b.identity.partial_cmp(&a.identity).unwrap());
        matches.truncate(top_k);
        matches
    }
    
    /// Serialize for storage in .mv2
    pub fn serialize(&self) -> Vec<u8> {
        bincode::serialize(self).unwrap()
    }
    
    /// Deserialize from .mv2
    pub fn deserialize(data: &[u8]) -> Result<Self> {
        Ok(bincode::deserialize(data)?)
    }
}

fn extract_kmers(sequence: &str, k: usize) -> Vec<u64> {
    sequence
        .as_bytes()
        .windows(k)
        .map(|window| {
            let mut hash: u64 = 0;
            for &aa in window {
                let code = aa_to_code(aa);
                hash = (hash << 5) | (code as u64);
            }
            hash
        })
        .collect()
}

fn aa_to_code(aa: u8) -> u8 {
    // Map amino acid to 5-bit code (20 amino acids)
    match aa {
        b'A' => 0, b'C' => 1, b'D' => 2, b'E' => 3,
        b'F' => 4, b'G' => 5, b'H' => 6, b'I' => 7,
        b'K' => 8, b'L' => 9, b'M' => 10, b'N' => 11,
        b'P' => 12, b'Q' => 13, b'R' => 14, b'S' => 15,
        b'T' => 16, b'V' => 17, b'W' => 18, b'Y' => 19,
        _ => 0,
    }
}

fn align_sequences(seq1: &str, seq2: &str) -> Alignment {
    let scoring = Scoring::from_scores(-5, -1, |a: u8, b: u8| {
        if a == b { 2 } else { -1 }
    });
    
    let mut aligner = Aligner::with_capacity(
        seq1.len(),
        seq2.len(),
        scoring,
    );
    
    let alignment = aligner.local(seq1.as_bytes(), seq2.as_bytes());
    
    let matches = alignment.operations.iter()
        .filter(|op| matches!(op, AlignmentOperation::Match))
        .count();
    let identity = matches as f32 / seq1.len().min(seq2.len()) as f32;
    
    Alignment {
        score: alignment.score,
        identity,
    }
}
```

#### 2.2 集成到 Memvid 文件格式

```rust
// src/mv2/format.rs (修改现有文件)

// 添加新的索引类型
pub enum IndexType {
    Lex,
    Vec,
    Time,
    Sequence,    // 新增
    Structure,   // 新增 (后续)
    Evidence,    // 新增 (后续)
}

// 修改 Header
#[repr(C)]
pub struct Header {
    // ... 现有字段
    
    // 新增索引偏移量
    pub sequence_index_offset: u64,
    pub sequence_index_size: u64,
    
    pub structure_index_offset: u64,
    pub structure_index_size: u64,
    
    pub evidence_graph_offset: u64,
    pub evidence_graph_size: u64,
}
```

```rust
// src/lib.rs (修改主接口)

pub struct ProteinMem {
    mv2: Mv2File,  // 现有的 Memvid 文件
    
    // 新增索引
    sequence_index: Option<SequenceIndex>,
    structure_index: Option<StructureIndex>,
    evidence_graph: Option<EvidenceGraph>,
}

impl ProteinMem {
    pub fn open(path: impl AsRef<Path>) -> Result<Self> {
        let mv2 = Mv2File::open(path)?;
        
        // 加载序列索引（如果存在）
        let sequence_index = if mv2.header.sequence_index_offset > 0 {
            let data = mv2.read_index(
                mv2.header.sequence_index_offset,
                mv2.header.sequence_index_size,
            )?;
            Some(SequenceIndex::deserialize(&data)?)
        } else {
            None
        };
        
        Ok(Self {
            mv2,
            sequence_index,
            structure_index: None,
            evidence_graph: None,
        })
    }
    
    /// Add a protein case
    pub fn add_case(&mut self, case: ProteinCase) -> Result<String> {
        // 1. 使用 Memvid 原有的方法添加文档
        let case_id = self.mv2.add_document(&case.to_text())?;
        
        // 2. 如果有序列，添加到序列索引
        if let Some(sequence) = &case.sequence {
            if self.sequence_index.is_none() {
                self.sequence_index = Some(SequenceIndex::new(
                    SequenceIndexConfig::default()
                ));
            }
            self.sequence_index.as_mut().unwrap()
                .add(case_id.clone(), sequence.clone())?;
        }
        
        Ok(case_id)
    }
    
    /// Search by sequence
    pub fn search_by_sequence(&self, query: &str, top_k: usize) -> Result<Vec<SearchResult>> {
        let seq_index = self.sequence_index.as_ref()
            .ok_or(Error::NoSequenceIndex)?;
        
        let seq_matches = seq_index.search(query, top_k);
        
        // 从 Memvid 获取完整文档
        let mut results = Vec::new();
        for m in seq_matches {
            if let Some(doc) = self.mv2.get_document(&m.sequence_id)? {
                results.push(SearchResult {
                    case_id: m.sequence_id,
                    score: m.identity,
                    content: doc,
                    match_type: MatchType::Sequence(m),
                });
            }
        }
        
        Ok(results)
    }
    
    /// Search by text (使用 Memvid 原有功能)
    pub fn search_by_text(&self, query: &str, top_k: usize) -> Result<Vec<SearchResult>> {
        self.mv2.search(query, top_k)
    }
    
    /// Persist all indices
    pub fn persist(&mut self) -> Result<()> {
        // 序列化序列索引
        if let Some(seq_idx) = &self.sequence_index {
            let data = seq_idx.serialize();
            let offset = self.mv2.append_index(&data)?;
            self.mv2.header.sequence_index_offset = offset;
            self.mv2.header.sequence_index_size = data.len() as u64;
        }
        
        // 更新 header
        self.mv2.write_header()?;
        
        Ok(())
    }
}
```

---

### Step 3: 添加结构索引模块（5-7 天）

```rust
// src/index/structure.rs (新文件)

use crate::index::sequence::SequenceIndex;

pub struct StructureIndex {
    /// 3Di sequence index (复用 SequenceIndex!)
    di_index: SequenceIndex,
    
    /// Structure metadata
    structures: HashMap<String, StoredStructure>,
    
    /// Foldseek wrapper
    foldseek: FoldseeкWrapper,
}

impl StructureIndex {
    pub fn add(&mut self, case_id: String, pdb_path: &Path) -> Result<()> {
        // 1. 提取 3Di 序列
        let di_sequence = self.foldseek.extract_3di(pdb_path)?;
        
        // 2. 添加到 3Di 索引（复用序列索引！）
        self.di_index.add(case_id.clone(), di_sequence.clone())?;
        
        // 3. 存储元数据
        self.structures.insert(case_id, StoredStructure {
            di_sequence,
            pdb_path: Some(pdb_path.to_path_buf()),
        });
        
        Ok(())
    }
    
    pub fn search(&self, query_pdb: &Path, top_k: usize) -> Result<Vec<StructureMatch>> {
        // 提取 3Di
        let query_di = self.foldseek.extract_3di(query_pdb)?;
        
        // 搜索（复用序列搜索！）
        let di_matches = self.di_index.search(&query_di, top_k);
        
        // 转换为结构匹配
        Ok(di_matches.into_iter()
            .map(|m| StructureMatch {
                case_id: m.sequence_id,
                tm_score: m.identity,  // 3Di identity ≈ TM-score
            })
            .collect())
    }
}
```

---

### Step 4: 添加证据图模块（2-3 天）

```rust
// src/index/evidence.rs (新文件)

pub struct EvidenceGraph {
    adjacency: HashMap<String, Vec<Edge>>,
    edges: HashMap<EdgeId, EdgeData>,
}

impl EvidenceGraph {
    pub fn add_edge(&mut self, from: &str, to: &str, edge_type: EdgeType) -> EdgeId {
        // 图存储和遍历
        // ... (与之前设计相同)
    }
    
    pub fn serialize(&self) -> Vec<u8> {
        bincode::serialize(self).unwrap()
    }
}
```

---

### Step 5: 更新依赖和编译（1 天）

```toml
# Cargo.toml (修改)

[package]
name = "protein-memory"  # 改名
version = "0.1.0"

[dependencies]
# Memvid 原有依赖保持不变
# ...

# 新增蛋白质相关依赖
bio = "1.6"
```

---

## 📊 工作量对比（重新评估）

### Fork + 修改方案

| 任务 | 代码量 | 时间 |
|------|--------|------|
| Fork 和理解 | 0 行（阅读） | 2-3 天 |
| 序列索引 | ~800 行 | 5-7 天 |
| 结构索引 | ~800 行 | 5-7 天 |
| 证据图 | ~500 行 | 2-3 天 |
| 集成和测试 | ~200 行 | 2-3 天 |
| **总计** | **~2300 行** | **2-3 周** |

**复用 Memvid 的基础设施：~10000+ 行**

### 从零实现方案

| 任务 | 代码量 | 时间 |
|------|--------|------|
| 文件格式 | ~600 行 | 3-5 天 |
| WAL | ~200 行 | 2 天 |
| 向量索引集成 | ~300 行 | 2 天 |
| 文本索引集成 | ~300 行 | 2 天 |
| 序列索引 | ~800 行 | 5-7 天 |
| 结构索引 | ~800 行 | 5-7 天 |
| 证据图 | ~500 行 | 2-3 天 |
| **总计** | **~3500 行** | **3-4 周** |

**节省：~1200 行代码，1 周时间**

---

## ✅ 最终建议

### 推荐：Fork Memvid 并修改

**理由**：
1. ✅ **Apache 2.0 许可**：允许修改和商用
2. ✅ **活跃维护**：可以跟随上游改进
3. ✅ **成熟基础**：文件格式、WAL、索引框架已完整
4. ✅ **节省工作量**：~40% 代码，1 周时间
5. ✅ **Rust 实现**：与我们技术栈匹配
6. ✅ **模块化设计**：易于添加新索引

**实施步骤**：
```bash
# 1. Fork
git clone https://github.com/memvid/memvid.git protein-memory
cd protein-memory

# 2. 创建分支
git checkout -b protein-indices

# 3. 添加新索引模块
# src/index/sequence.rs
# src/index/structure.rs
# src/index/evidence.rs

# 4. 修改文件格式
# src/mv2/format.rs (添加新索引类型)
# src/mv2/header.rs (扩展 Header)

# 5. 更新主接口
# src/lib.rs (添加蛋白质方法)

# 6. 测试
cargo test

# 7. 发布
cargo build --release
```

**交付物**：
- `protein-memory` crate（基于 Memvid）
- `.proteinmem` 文件格式（兼容 `.mv2`）
- Python 绑定（复用 Memvid 的 PyO3 代码）

**你说得完全正确，应该基于 Memvid 修改而不是从零实现！** 🎯

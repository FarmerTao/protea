# 方案 B：基于 Memvid 深度集成 .proteinmem - 详细实施方案

## 📋 总览

**目标**：扩展 Memvid .mv2 格式，添加蛋白质特定索引，实现真正的单文件蛋白质记忆系统

**工作量**：2-3 周（约 80-120 小时）

**复用率**：90% Memvid 基础设施

---

## 🏗️ 架构设计

### .proteinmem 文件结构（扩展 .mv2）

```
┌─────────────────────────────────────────────────────────────────┐
│ 4KB Header (扩展 Memvid 格式)                                    │
│ - Magic number: 0x50524F54 ("PROT")                            │
│ - Version: 1.0                                                  │
│ - Checksum                                                      │
│ - Index offsets (增加新索引的偏移量)                             │
├─────────────────────────────────────────────────────────────────┤
│ WAL (Memvid 原生，无需修改) 1-64 MB                             │
├─────────────────────────────────────────────────────────────────┤
│ Frame 段 (Memvid 原生，扩展字段)                                 │
│ - Document frames (案例文本)                                     │
│ - Metadata frames (扩展字段: sequence, structure_id, edits)    │
├─────────────────────────────────────────────────────────────────┤
│ 向量索引 (Memvid 原生 HNSW，无需修改)                           │
├─────────────────────────────────────────────────────────────────┤
│ 文本索引 (Memvid 原生 Tantivy，无需修改)                        │
├─────────────────────────────────────────────────────────────────┤
│ ⭐ 序列索引 (新增模块 1)                                         │
│ - k-mer hash table                                              │
│ - Sequence data store                                           │
│ - Alignment cache                                               │
├─────────────────────────────────────────────────────────────────┤
│ ⭐ 结构索引 (新增模块 2)                                         │
│ - 3Di sequence store                                            │
│ - 3Di k-mer index                                               │
│ - TM-score cache                                                │
│ - Structure embedding HNSW (复用 Memvid HNSW 代码)             │
├─────────────────────────────────────────────────────────────────┤
│ ⭐ 证据图 (新增模块 3)                                           │
│ - Adjacency list                                                │
│ - Edge metadata                                                 │
│ - Graph index                                                   │
├─────────────────────────────────────────────────────────────────┤
│ Artifact Store (压缩存储)                                        │
│ - Compressed PDB files (zstd)                                   │
│ - MSA data (optional)                                           │
└─────────────────────────────────────────────────────────────────┘
```

---

## 📅 详细实施计划

### Week 1: 序列索引模块

#### Day 1-2: k-mer Hash Table

**目标**：实现快速序列相似度检索

**文件结构**：
```rust
// src/sequence_index.rs

struct SequenceIndex {
    kmer_table: HashMap<u64, Vec<SequenceHit>>,  // k-mer → 序列列表
    sequences: Vec<StoredSequence>,               // 序列数据存储
    config: SequenceIndexConfig,
}

struct SequenceIndexConfig {
    k: usize,              // k-mer 长度，默认 6
    min_identity: f32,     // 最小序列一致性，默认 0.7
    alphabet: String,      // 氨基酸字母表
}

struct StoredSequence {
    id: String,
    sequence: String,
    length: usize,
    kmers: Vec<u64>,       // 预计算的 k-mer hashes
}

struct SequenceHit {
    sequence_idx: usize,
    positions: Vec<usize>,  // k-mer 在序列中的位置
}
```

**核心算法**：

```rust
impl SequenceIndex {
    /// 添加序列到索引
    pub fn add_sequence(&mut self, id: &str, sequence: &str) -> Result<()> {
        // 1. 提取 k-mers
        let kmers = self.extract_kmers(sequence);
        
        // 2. 存储序列
        let seq_idx = self.sequences.len();
        self.sequences.push(StoredSequence {
            id: id.to_string(),
            sequence: sequence.to_string(),
            length: sequence.len(),
            kmers: kmers.clone(),
        });
        
        // 3. 更新 k-mer 索引
        for (pos, kmer_hash) in kmers.iter().enumerate() {
            self.kmer_table
                .entry(*kmer_hash)
                .or_insert_with(Vec::new)
                .push(SequenceHit {
                    sequence_idx: seq_idx,
                    positions: vec![pos],
                });
        }
        
        Ok(())
    }
    
    /// k-mer 提取
    fn extract_kmers(&self, sequence: &str) -> Vec<u64> {
        let k = self.config.k;
        let mut kmers = Vec::new();
        
        for window in sequence.as_bytes().windows(k) {
            // 将 k-mer 编码为 64-bit hash
            let hash = self.encode_kmer(window);
            kmers.push(hash);
        }
        
        kmers
    }
    
    /// k-mer 编码 (Rolling hash)
    fn encode_kmer(&self, kmer: &[u8]) -> u64 {
        let mut hash: u64 = 0;
        for &aa in kmer {
            // 20 个氨基酸 → 5 bits 每个
            let code = self.aa_to_code(aa);
            hash = (hash << 5) | (code as u64);
        }
        hash
    }
    
    /// 序列搜索
    pub fn search(&self, query: &str, top_k: usize) -> Vec<SequenceMatch> {
        // 1. 提取 query k-mers
        let query_kmers = self.extract_kmers(query);
        
        // 2. 快速候选过滤
        let mut candidates = HashMap::new();
        for kmer_hash in query_kmers.iter() {
            if let Some(hits) = self.kmer_table.get(kmer_hash) {
                for hit in hits {
                    *candidates.entry(hit.sequence_idx).or_insert(0) += 1;
                }
            }
        }
        
        // 3. 精确比对（Smith-Waterman）
        let mut matches = Vec::new();
        for (seq_idx, shared_kmers) in candidates {
            let candidate = &self.sequences[seq_idx];
            
            // 只对有足够 k-mer 匹配的候选进行精确比对
            let min_shared = (query.len() / self.config.k) / 2;
            if shared_kmers < min_shared {
                continue;
            }
            
            let alignment = self.align(query, &candidate.sequence);
            
            if alignment.identity >= self.config.min_identity {
                matches.push(SequenceMatch {
                    sequence_id: candidate.id.clone(),
                    identity: alignment.identity,
                    score: alignment.score,
                    alignment: alignment,
                });
            }
        }
        
        // 4. 排序并返回 top-k
        matches.sort_by(|a, b| b.identity.partial_cmp(&a.identity).unwrap());
        matches.truncate(top_k);
        matches
    }
    
    /// Smith-Waterman 比对
    fn align(&self, seq1: &str, seq2: &str) -> Alignment {
        // 使用 bio crate 的 Smith-Waterman 实现
        use bio::alignment::pairwise::*;
        
        let scoring = Scoring::from_scores(-5, -1, |a: u8, b: u8| {
            if a == b { 2 } else { -1 }
        });
        
        let mut aligner = Aligner::with_capacity(
            seq1.len(),
            seq2.len(),
            scoring,
        );
        
        let alignment = aligner.local(seq1.as_bytes(), seq2.as_bytes());
        
        // 计算一致性
        let matches = alignment.operations.iter()
            .filter(|op| matches!(op, AlignmentOperation::Match))
            .count();
        let identity = matches as f32 / seq1.len().min(seq2.len()) as f32;
        
        Alignment {
            score: alignment.score,
            identity,
            operations: alignment.operations,
        }
    }
}
```

**依赖**：
- `bio` crate for Smith-Waterman alignment
- `rustc-hash` for fast hashing

**测试**：
```rust
#[test]
fn test_sequence_index() {
    let mut index = SequenceIndex::new(SequenceIndexConfig::default());
    
    // 添加序列
    index.add_sequence("seq1", "ACDEFGHIKLMNPQRSTVWY").unwrap();
    index.add_sequence("seq2", "ACDEFGHIKLMNPQRST").unwrap();
    index.add_sequence("seq3", "MQIFVKTLTGKTIT").unwrap();
    
    // 搜索
    let matches = index.search("ACDEFGHIKLMNPQRST", 10);
    
    assert_eq!(matches[0].sequence_id, "seq2");
    assert!(matches[0].identity > 0.95);
}
```

**交付物**：
- `sequence_index.rs` (~600 行)
- 单元测试 (~200 行)
- 性能基准测试

---

#### Day 3-5: 文件格式集成

**目标**：将序列索引嵌入到 .proteinmem 文件

**修改文件**：
```rust
// src/file_format.rs (扩展 Memvid)

pub struct ProteinMemFile {
    // Memvid 原有字段
    header: Header,
    wal: WAL,
    frames: FrameStore,
    vector_index: VectorIndex,
    text_index: TextIndex,
    
    // 新增字段
    sequence_index: SequenceIndex,
}

impl ProteinMemFile {
    /// 打开或创建文件
    pub fn open(path: &Path) -> Result<Self> {
        let file = OpenOptions::new()
            .read(true)
            .write(true)
            .create(true)
            .open(path)?;
        
        // 读取 header
        let header = Self::read_header(&file)?;
        
        // 根据 header 中的偏移量加载各个索引
        let sequence_index = if header.has_sequence_index() {
            Self::load_sequence_index(&file, header.sequence_index_offset)?
        } else {
            SequenceIndex::new(SequenceIndexConfig::default())
        };
        
        Ok(Self {
            header,
            wal: WAL::load(&file, header.wal_offset)?,
            frames: FrameStore::load(&file, header.frames_offset)?,
            vector_index: VectorIndex::load(&file, header.vector_index_offset)?,
            text_index: TextIndex::load(&file, header.text_index_offset)?,
            sequence_index,
        })
    }
    
    /// 添加案例（扩展 Memvid 的 add_document）
    pub fn add_case(&mut self, case: &Case) -> Result<String> {
        let case_id = generate_id();
        
        // 1. Memvid 原生处理：文本 + 向量
        let text = case.to_text();
        let embedding = self.embed_text(&text);
        self.frames.add(case_id.clone(), text.clone())?;
        self.vector_index.add(case_id.clone(), embedding)?;
        self.text_index.add(case_id.clone(), &text)?;
        
        // 2. 新增：序列索引
        if let Some(sequence) = &case.sequence {
            self.sequence_index.add_sequence(&case_id, sequence)?;
        }
        
        // 3. WAL 提交
        self.wal.commit()?;
        
        Ok(case_id)
    }
    
    /// 序列搜索
    pub fn search_by_sequence(&self, query: &str, top_k: usize) -> Vec<SearchResult> {
        let seq_matches = self.sequence_index.search(query, top_k);
        
        // 加载完整的案例数据
        seq_matches
            .into_iter()
            .map(|m| {
                let case = self.frames.get(&m.sequence_id).unwrap();
                SearchResult {
                    case_id: m.sequence_id,
                    score: m.identity,
                    case,
                    match_type: MatchType::Sequence(m),
                }
            })
            .collect()
    }
    
    /// 持久化序列索引
    fn persist_sequence_index(&mut self) -> Result<()> {
        let offset = self.file.seek(SeekFrom::End(0))?;
        
        // 序列化索引
        let serialized = bincode::serialize(&self.sequence_index)?;
        
        // 写入文件
        self.file.write_all(&serialized)?;
        
        // 更新 header
        self.header.sequence_index_offset = offset;
        self.header.sequence_index_size = serialized.len() as u64;
        self.write_header()?;
        
        Ok(())
    }
}
```

**Header 格式扩展**：
```rust
struct Header {
    // Memvid 原有字段 (256 bytes)
    magic: [u8; 4],           // "PROT"
    version: u32,
    checksum: [u8; 32],
    wal_offset: u64,
    wal_size: u64,
    frames_offset: u64,
    frames_size: u64,
    vector_index_offset: u64,
    vector_index_size: u64,
    text_index_offset: u64,
    text_index_size: u64,
    
    // 新增字段 (扩展到 512 bytes)
    sequence_index_offset: u64,
    sequence_index_size: u64,
    structure_index_offset: u64,
    structure_index_size: u64,
    evidence_graph_offset: u64,
    evidence_graph_size: u64,
    
    reserved: [u8; 200],      // 预留空间
}
```

**交付物**：
- 扩展的文件格式 (~400 行)
- 读写测试 (~150 行)
- 崩溃恢复测试

---

### Week 2: 结构索引模块（Foldseek 3Di）

#### Day 6-8: 3Di 序列提取

**目标**：集成 Foldseek 的 3Di 结构字母表

**选项 1：调用 Foldseek 命令行**（快速）
```rust
// src/structure_index/foldseek_wrapper.rs

pub struct FoldseeekWrapper {
    foldseek_path: PathBuf,
}

impl FoldseeekWrapper {
    pub fn extract_3di(&self, pdb_path: &Path) -> Result<String> {
        let output = Command::new(&self.foldseek_path)
            .args(&[
                "convert2foldseek",
                pdb_path.to_str().unwrap(),
                "-",
            ])
            .output()?;
        
        if !output.status.success() {
            return Err(anyhow!("Foldseek failed"));
        }
        
        let di_sequence = String::from_utf8(output.stdout)?;
        Ok(di_sequence.trim().to_string())
    }
}
```

**选项 2：原生 Rust 实现**（更集成，但工作量大）
```rust
// src/structure_index/di_encoder.rs

pub struct DiEncoder {
    // 3Di 编码器配置
    config: DiEncoderConfig,
}

impl DiEncoder {
    /// 从 PDB 提取 3Di 序列
    pub fn encode_pdb(&self, pdb_path: &Path) -> Result<String> {
        // 1. 解析 PDB
        let structure = self.parse_pdb(pdb_path)?;
        
        // 2. 计算每个残基的局部几何特征
        let mut di_sequence = String::new();
        
        for (i, residue) in structure.residues.iter().enumerate() {
            // 获取局部环境（前后各 1 个残基）
            let context = self.get_local_context(&structure, i);
            
            // 计算几何特征：
            // - 二面角 (phi, psi)
            // - Ca-Ca 距离
            // - 侧链方向
            let geometry = self.calculate_geometry(&context);
            
            // 映射到 3Di 字母（20 个字母）
            let di_char = self.geometry_to_3di(&geometry);
            di_sequence.push(di_char);
        }
        
        Ok(di_sequence)
    }
    
    fn calculate_geometry(&self, context: &LocalContext) -> Geometry {
        // 计算 phi/psi 角
        let phi = calculate_dihedral(
            &context.prev_c,
            &context.current_n,
            &context.current_ca,
            &context.current_c,
        );
        
        let psi = calculate_dihedral(
            &context.current_n,
            &context.current_ca,
            &context.current_c,
            &context.next_n,
        );
        
        // Ca-Ca 距离
        let ca_distance = if let Some(next_ca) = &context.next_ca {
            distance(&context.current_ca, next_ca)
        } else {
            0.0
        };
        
        Geometry { phi, psi, ca_distance }
    }
    
    fn geometry_to_3di(&self, geometry: &Geometry) -> char {
        // 3Di 字母表的 20 个状态（类似蛋白质二级结构）
        // 基于 (phi, psi, distance) 的聚类
        
        // Ramachandran 区域映射
        let region = match (geometry.phi, geometry.psi) {
            // Alpha helix
            (phi, psi) if phi > -90.0 && phi < -30.0 && psi > -60.0 && psi < 0.0 => 'A',
            // Beta sheet
            (phi, psi) if phi > -180.0 && phi < -90.0 && psi > 90.0 && psi < 180.0 => 'B',
            // ... 其他 18 个状态
            _ => 'X',
        };
        
        region
    }
}
```

**推荐**：先用选项 1（调用 Foldseek），后续可选实现选项 2

**交付物**：
- Foldseek 包装器 (~200 行)
- 或原生编码器 (~800 行)
- 单元测试

---

#### Day 9-10: 3Di 序列索引

**目标**：像序列索引一样索引 3Di 序列

```rust
// src/structure_index/di_index.rs

pub struct StructureIndex {
    di_index: SequenceIndex,  // 复用序列索引代码！
    structures: HashMap<String, StoredStructure>,
    foldseek: FoldseeekWrapper,
}

struct StoredStructure {
    case_id: String,
    pdb_path: Option<PathBuf>,
    di_sequence: String,
    structure_embedding: Option<Vec<f32>>,  // 可选的结构嵌入
}

impl StructureIndex {
    pub fn add_structure(&mut self, case_id: &str, pdb_path: &Path) -> Result<()> {
        // 1. 提取 3Di 序列
        let di_sequence = self.foldseek.extract_3di(pdb_path)?;
        
        // 2. 添加到 3Di 索引（复用序列索引！）
        self.di_index.add_sequence(case_id, &di_sequence)?;
        
        // 3. 可选：计算结构嵌入
        let structure_embedding = self.encode_structure(&di_sequence);
        
        // 4. 存储
        self.structures.insert(
            case_id.to_string(),
            StoredStructure {
                case_id: case_id.to_string(),
                pdb_path: Some(pdb_path.to_path_buf()),
                di_sequence,
                structure_embedding,
            },
        );
        
        Ok(())
    }
    
    pub fn search_by_structure(&self, query_pdb: &Path, top_k: usize) -> Vec<StructureMatch> {
        // 1. 提取 query 的 3Di
        let query_di = self.foldseek.extract_3di(query_pdb)
            .expect("Failed to extract 3Di");
        
        // 2. 使用 3Di 序列索引搜索
        let di_matches = self.di_index.search(&query_di, top_k * 2);
        
        // 3. 如果有结构嵌入，用 HNSW 重排
        if self.has_structure_embeddings() {
            let query_embedding = self.encode_structure(&query_di);
            // 重排结果
            let reranked = self.rerank_by_embedding(&di_matches, &query_embedding);
            return reranked;
        }
        
        // 4. 映射到结构匹配
        di_matches
            .into_iter()
            .map(|m| StructureMatch {
                case_id: m.sequence_id,
                tm_score: m.identity,  // 3Di 一致性近似 TM-score
                di_sequence: self.structures[&m.sequence_id].di_sequence.clone(),
            })
            .take(top_k)
            .collect()
    }
    
    fn encode_structure(&self, di_sequence: &str) -> Vec<f32> {
        // 简单方案：k-mer 频率向量
        let mut freq_vector = vec![0.0; 20 * 20 * 20];  // 3-mer of 20 letters
        
        for window in di_sequence.as_bytes().windows(3) {
            let idx = self.kmer_to_index(window);
            freq_vector[idx] += 1.0;
        }
        
        // 归一化
        let sum: f32 = freq_vector.iter().sum();
        for v in &mut freq_vector {
            *v /= sum;
        }
        
        freq_vector
    }
}
```

**关键优化**：复用序列索引代码处理 3Di 序列！
- 3Di 序列就是特殊的"氨基酸序列"
- k-mer hashing 完全相同
- 只需调整字母表（20 个 3Di 字母）

**交付物**：
- 结构索引 (~400 行)
- 集成测试
- 性能基准

---

#### Day 11-12: TM-score 精确计算（可选）

**目标**：对 top 候选进行精确 TM-score 计算

```rust
// src/structure_index/tm_align.rs

pub struct TMAligner {
    tm_align_path: PathBuf,
}

impl TMAligner {
    pub fn calculate_tm_score(&self, pdb1: &Path, pdb2: &Path) -> Result<f32> {
        // 调用 TM-align 或 US-align
        let output = Command::new(&self.tm_align_path)
            .args(&[
                pdb1.to_str().unwrap(),
                pdb2.to_str().unwrap(),
                "-outfmt", "2",  // 简化输出
            ])
            .output()?;
        
        // 解析 TM-score
        let stdout = String::from_utf8(output.stdout)?;
        let tm_score = self.parse_tm_score(&stdout)?;
        
        Ok(tm_score)
    }
    
    fn parse_tm_score(&self, output: &str) -> Result<f32> {
        // 解析 TM-align 输出
        for line in output.lines() {
            if line.starts_with("TM-score=") {
                let score_str = line.split('=').nth(1)
                    .and_then(|s| s.split_whitespace().next())
                    .ok_or(anyhow!("Failed to parse TM-score"))?;
                return Ok(score_str.parse()?);
            }
        }
        Err(anyhow!("TM-score not found"))
    }
}

impl StructureIndex {
    pub fn search_with_tm_score(&self, query_pdb: &Path, top_k: usize) -> Vec<StructureMatch> {
        // 1. 快速 3Di 过滤（获取 top_k * 5 候选）
        let candidates = self.search_by_structure(query_pdb, top_k * 5);
        
        // 2. 精确 TM-score 计算
        let mut refined_matches = Vec::new();
        for candidate in candidates {
            if let Some(pdb_path) = self.structures[&candidate.case_id].pdb_path.as_ref() {
                let tm_score = self.tm_aligner
                    .calculate_tm_score(query_pdb, pdb_path)
                    .unwrap_or(0.0);
                
                refined_matches.push(StructureMatch {
                    case_id: candidate.case_id,
                    tm_score,
                    di_sequence: candidate.di_sequence,
                });
            }
        }
        
        // 3. 按 TM-score 排序
        refined_matches.sort_by(|a, b| b.tm_score.partial_cmp(&a.tm_score).unwrap());
        refined_matches.truncate(top_k);
        refined_matches
    }
}
```

**交付物**：
- TM-align 包装器 (~150 行)
- 可选：缓存 TM-score 结果

---

### Week 3: 证据图模块 + 集成测试

#### Day 13-14: 证据图存储

**目标**：高效存储案例-技能-编辑的关系图

```rust
// src/evidence_graph.rs

pub struct EvidenceGraph {
    /// 邻接表表示
    adjacency: HashMap<String, Vec<Edge>>,
    
    /// 反向索引（快速查找入边）
    reverse_index: HashMap<String, Vec<Edge>>,
    
    /// 边元数据
    edges: HashMap<EdgeId, EdgeData>,
}

#[derive(Clone, Debug)]
pub struct Edge {
    edge_id: EdgeId,
    from: String,
    to: String,
    edge_type: EdgeType,
}

#[derive(Clone, Debug)]
pub enum EdgeType {
    Supports,          // 技能 → 证据
    AppliesTo,         // 编辑 → 案例
    Similar,           // 案例 → 案例（结构相似）
    Derives,           // 技能 → 技能（继承关系）
}

#[derive(Clone, Debug)]
pub struct EdgeData {
    weight: f32,
    metadata: HashMap<String, String>,
    created_at: u64,
}

impl EvidenceGraph {
    pub fn add_edge(&mut self, from: &str, to: &str, edge_type: EdgeType, weight: f32) -> EdgeId {
        let edge_id = EdgeId::new();
        
        let edge = Edge {
            edge_id: edge_id.clone(),
            from: from.to_string(),
            to: to.to_string(),
            edge_type: edge_type.clone(),
        };
        
        // 添加到邻接表
        self.adjacency
            .entry(from.to_string())
            .or_insert_with(Vec::new)
            .push(edge.clone());
        
        // 添加到反向索引
        self.reverse_index
            .entry(to.to_string())
            .or_insert_with(Vec::new)
            .push(edge);
        
        // 存储边数据
        self.edges.insert(edge_id.clone(), EdgeData {
            weight,
            metadata: HashMap::new(),
            created_at: current_timestamp(),
        });
        
        edge_id
    }
    
    pub fn get_neighbors(&self, node_id: &str, edge_type: Option<EdgeType>) -> Vec<String> {
        self.adjacency
            .get(node_id)
            .map(|edges| {
                edges
                    .iter()
                    .filter(|e| {
                        edge_type.is_none() || e.edge_type == edge_type.as_ref().unwrap()
                    })
                    .map(|e| e.to.clone())
                    .collect()
            })
            .unwrap_or_default()
    }
    
    pub fn traverse(&self, start: &str, max_hops: usize, edge_types: &[EdgeType]) -> Vec<String> {
        let mut visited = HashSet::new();
        let mut queue = VecDeque::new();
        let mut result = Vec::new();
        
        queue.push_back((start.to_string(), 0));
        visited.insert(start.to_string());
        
        while let Some((node, hops)) = queue.pop_front() {
            if hops >= max_hops {
                continue;
            }
            
            result.push(node.clone());
            
            if let Some(edges) = self.adjacency.get(&node) {
                for edge in edges {
                    if edge_types.contains(&edge.edge_type) && !visited.contains(&edge.to) {
                        visited.insert(edge.to.clone());
                        queue.push_back((edge.to.clone(), hops + 1));
                    }
                }
            }
        }
        
        result
    }
    
    /// 序列化到文件
    pub fn serialize(&self) -> Vec<u8> {
        bincode::serialize(self).unwrap()
    }
    
    /// 从文件反序列化
    pub fn deserialize(data: &[u8]) -> Result<Self> {
        Ok(bincode::deserialize(data)?)
    }
}
```

**使用示例**：
```rust
// 添加证据关系
graph.add_edge("skill_001", "evidence_ref_001", EdgeType::Supports, 1.0);
graph.add_edge("evidence_ref_001", "case_001", EdgeType::AppliesTo, 1.0);

// 遍历证据链
let related_cases = graph.traverse(
    "skill_001",
    2,  // 最多 2 跳
    &[EdgeType::Supports, EdgeType::AppliesTo]
);
```

**交付物**：
- 证据图实现 (~500 行)
- 遍历算法
- 序列化/反序列化

---

#### Day 15-17: 系统集成与优化

**目标**：整合所有模块，优化性能

**完整的 API**：
```rust
// src/lib.rs

pub struct ProteinMemory {
    file: ProteinMemFile,
}

impl ProteinMemory {
    /// 打开或创建
    pub fn open(path: &Path) -> Result<Self> {
        let file = ProteinMemFile::open(path)?;
        Ok(Self { file })
    }
    
    /// 添加案例（统一入口）
    pub fn add_case(&mut self, case: Case) -> Result<String> {
        let case_id = self.file.add_case(&case)?;
        
        // 如果有证据引用，添加到图
        if let Some(evidence_refs) = case.evidence_refs {
            for evidence_ref in evidence_refs {
                self.file.evidence_graph.add_edge(
                    &case_id,
                    &evidence_ref.id,
                    EdgeType::HasEvidence,
                    1.0,
                );
            }
        }
        
        Ok(case_id)
    }
    
    /// 多模态搜索
    pub fn search(&self, query: &SearchQuery) -> Vec<SearchResult> {
        let mut results = Vec::new();
        
        // 1. 文本搜索
        if let Some(text) = &query.text {
            let text_results = self.file.search_by_text(text, query.top_k);
            results.extend(text_results);
        }
        
        // 2. 序列搜索
        if let Some(sequence) = &query.sequence {
            let seq_results = self.file.search_by_sequence(sequence, query.top_k);
            results.extend(seq_results);
        }
        
        // 3. 结构搜索
        if let Some(structure_path) = &query.structure_path {
            let struct_results = self.file.search_by_structure(structure_path, query.top_k);
            results.extend(struct_results);
        }
        
        // 4. 融合和去重
        let merged = self.merge_results(results, query.fusion_mode);
        
        merged
    }
    
    /// 结果融合
    fn merge_results(&self, results: Vec<SearchResult>, mode: FusionMode) -> Vec<SearchResult> {
        match mode {
            FusionMode::RRF => self.reciprocal_rank_fusion(results),
            FusionMode::WeightedSum => self.weighted_sum_fusion(results),
            FusionMode::Cascade => results,  // 已排序
        }
    }
    
    /// Reciprocal Rank Fusion
    fn reciprocal_rank_fusion(&self, results: Vec<SearchResult>) -> Vec<SearchResult> {
        let mut score_map: HashMap<String, f32> = HashMap::new();
        let k = 60.0;
        
        for (rank, result) in results.iter().enumerate() {
            let rrf_score = 1.0 / (k + rank as f32 + 1.0);
            *score_map.entry(result.case_id.clone()).or_insert(0.0) += rrf_score;
        }
        
        let mut merged: Vec<_> = results.into_iter()
            .map(|mut r| {
                r.score = *score_map.get(&r.case_id).unwrap();
                r
            })
            .collect();
        
        merged.sort_by(|a, b| b.score.partial_cmp(&a.score).unwrap());
        merged.dedup_by(|a, b| a.case_id == b.case_id);
        merged
    }
}

pub struct SearchQuery {
    pub text: Option<String>,
    pub sequence: Option<String>,
    pub structure_path: Option<PathBuf>,
    pub top_k: usize,
    pub fusion_mode: FusionMode,
}

pub enum FusionMode {
    RRF,           // Reciprocal Rank Fusion
    WeightedSum,   // 加权求和
    Cascade,       // 级联（不融合）
}
```

**性能优化**：
```rust
// 批量添加（减少 I/O）
impl ProteinMemory {
    pub fn add_cases_batch(&mut self, cases: Vec<Case>) -> Result<Vec<String>> {
        let mut case_ids = Vec::new();
        
        // 开始事务
        self.file.begin_transaction()?;
        
        for case in cases {
            let case_id = self.add_case(case)?;
            case_ids.push(case_id);
        }
        
        // 提交事务
        self.file.commit_transaction()?;
        
        Ok(case_ids)
    }
}

// 并行搜索
impl ProteinMemory {
    pub fn search_parallel(&self, queries: Vec<SearchQuery>) -> Vec<Vec<SearchResult>> {
        use rayon::prelude::*;
        
        queries
            .par_iter()
            .map(|query| self.search(query))
            .collect()
    }
}
```

**交付物**：
- 完整 API (~300 行)
- 性能优化
- 端到端测试

---

#### Day 18-19: 与 Chain-of-Evidence 集成

**目标**：与现有的 CaseLearning 系统无缝集成

```rust
// src/integration/case_learning.rs

pub struct CaseLearningIntegration {
    protein_mem: ProteinMemory,
    case_learning_db: PathBuf,
}

impl CaseLearningIntegration {
    /// 同步 CaseLearning 的案例到 ProteinMemory
    pub fn sync_from_case_learning(&mut self) -> Result<usize> {
        // 1. 连接 SQLite
        let conn = sqlite::open(&self.case_learning_db)?;
        
        // 2. 读取案例
        let mut stmt = conn.prepare("SELECT id, payload FROM cases")?;
        let cases = stmt.query_map([], |row| {
            let id: String = row.get(0)?;
            let payload: String = row.get(1)?;
            Ok((id, payload))
        })?;
        
        // 3. 转换并添加到 ProteinMemory
        let mut count = 0;
        for case_result in cases {
            let (id, payload) = case_result?;
            let case: Case = serde_json::from_str(&payload)?;
            
            // 提取证据引用
            if let Some(evidence_refs) = extract_evidence_from_case(&case) {
                self.protein_mem.add_case(Case {
                    id,
                    sequence: evidence_refs.first().map(|r| r.parent_sequence.clone()),
                    structure_path: evidence_refs.first()
                        .and_then(|r| r.artifacts.get("structure").cloned())
                        .map(PathBuf::from),
                    evidence_refs: Some(evidence_refs),
                    ..case
                })?;
                count += 1;
            }
        }
        
        Ok(count)
    }
    
    /// 增强 get_validated_skills 使用结构信息
    pub fn get_validated_skills_with_structure(
        &self,
        context: &ValidationContext,
    ) -> Vec<Skill> {
        // 1. 原有的序列验证（从 CaseLearning）
        let mut validated_skills = self.get_validated_skills_from_db(context);
        
        // 2. 如果有结构，使用 ProteinMemory 增强
        if let Some(structure_path) = &context.structure_path {
            let structure_similar = self.protein_mem.search(&SearchQuery {
                structure_path: Some(structure_path.clone()),
                top_k: 20,
                ..Default::default()
            });
            
            // 合并结果
            for skill in &mut validated_skills {
                // 检查技能的证据是否与结构相似的案例重叠
                let skill_case_ids: HashSet<_> = skill.source_case_ids.iter().cloned().collect();
                let structure_case_ids: HashSet<_> = structure_similar
                    .iter()
                    .map(|r| r.case_id.clone())
                    .collect();
                
                let overlap = skill_case_ids.intersection(&structure_case_ids).count();
                
                if overlap > 0 {
                    skill.metadata.insert("structure_support", overlap.to_string());
                    skill.metadata.insert(
                        "max_tm_score",
                        structure_similar
                            .iter()
                            .filter(|r| skill_case_ids.contains(&r.case_id))
                            .map(|r| r.score)
                            .max_by(|a, b| a.partial_cmp(b).unwrap())
                            .unwrap_or(0.0)
                            .to_string(),
                    );
                }
            }
        }
        
        validated_skills
    }
}
```

**Python 绑定**（使用 PyO3）：
```rust
// src/python.rs

use pyo3::prelude::*;

#[pyclass]
struct PyProteinMemory {
    inner: ProteinMemory,
}

#[pymethods]
impl PyProteinMemory {
    #[new]
    fn new(path: String) -> PyResult<Self> {
        let mem = ProteinMemory::open(Path::new(&path))
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyIOError, _>(e.to_string()))?;
        Ok(Self { inner: mem })
    }
    
    fn add_case(&mut self, case_dict: &PyDict) -> PyResult<String> {
        let case = self.dict_to_case(case_dict)?;
        let case_id = self.inner.add_case(case)
            .map_err(|e| PyErr::new::<pyo3::exceptions::PyRuntimeError, _>(e.to_string()))?;
        Ok(case_id)
    }
    
    fn search(&self, query_dict: &PyDict) -> PyResult<Vec<PyObject>> {
        let query = self.dict_to_query(query_dict)?;
        let results = self.inner.search(&query);
        
        Python::with_gil(|py| {
            results
                .into_iter()
                .map(|r| self.result_to_dict(py, r))
                .collect()
        })
    }
}

#[pymodule]
fn protein_memory(_py: Python, m: &PyModule) -> PyResult<()> {
    m.add_class::<PyProteinMemory>()?;
    Ok(())
}
```

**Python 使用**：
```python
from protein_memory import PyProteinMemory

# 打开
mem = PyProteinMemory("il6_project.proteinmem")

# 添加案例
case_id = mem.add_case({
    "sequence": "EVQLV...",
    "structure_path": "protein.pdb",
    "text": "Improved IL6 binding",
})

# 搜索
results = mem.search({
    "structure_path": "query.pdb",
    "top_k": 10,
})
```

**交付物**：
- CaseLearning 集成 (~400 行)
- Python 绑定 (~300 行)
- 集成测试

---

#### Day 20-21: 测试、文档、性能调优

**性能基准测试**：
```rust
// benches/benchmarks.rs

use criterion::{black_box, criterion_group, criterion_main, Criterion};

fn bench_sequence_search(c: &mut Criterion) {
    let mut mem = ProteinMemory::open("test.proteinmem").unwrap();
    
    // 添加 1000 个案例
    for i in 0..1000 {
        mem.add_case(generate_test_case(i)).unwrap();
    }
    
    c.bench_function("sequence_search_1k", |b| {
        b.iter(|| {
            mem.search(&SearchQuery {
                sequence: Some(black_box("EVQLVESGG...".to_string())),
                top_k: 10,
                ..Default::default()
            })
        })
    });
}

fn bench_structure_search(c: &mut Criterion) {
    let mut mem = ProteinMemory::open("test.proteinmem").unwrap();
    
    for i in 0..1000 {
        mem.add_case(generate_test_case_with_structure(i)).unwrap();
    }
    
    c.bench_function("structure_search_1k", |b| {
        b.iter(|| {
            mem.search(&SearchQuery {
                structure_path: Some(black_box(PathBuf::from("query.pdb"))),
                top_k: 10,
                ..Default::default()
            })
        })
    });
}

criterion_group!(benches, bench_sequence_search, bench_structure_search);
criterion_main!(benches);
```

**性能目标**：
- 序列搜索（1000 案例）：<20ms
- 结构搜索（1000 案例）：<100ms
- 多模态搜索：<150ms
- 添加案例：<5ms

**文档**：
```markdown
# ProteinMemory API Documentation

## Quick Start

```rust
use protein_memory::ProteinMemory;

let mut mem = ProteinMemory::open("project.proteinmem")?;

// Add case
mem.add_case(Case {
    sequence: Some("EVQLV...".to_string()),
    structure_path: Some("protein.pdb".into()),
    text: "Improved IL6 binding",
    ..Default::default()
})?;

// Search by structure
let results = mem.search(&SearchQuery {
    structure_path: Some("query.pdb".into()),
    top_k: 10,
    ..Default::default()
});
```

## API Reference

...
```

**交付物**：
- 性能基准报告
- API 文档
- 使用示例
- 故障排除指南

---

## 📦 最终交付物

### 代码（总计 ~5000 行）
```
src/
├─ lib.rs                          (100 行)
├─ file_format.rs                  (800 行)
├─ sequence_index.rs               (600 行)
├─ structure_index/
│  ├─ mod.rs                       (50 行)
│  ├─ foldseek_wrapper.rs          (200 行)
│  ├─ di_index.rs                  (400 行)
│  └─ tm_align.rs                  (150 行)
├─ evidence_graph.rs               (500 行)
├─ integration/
│  └─ case_learning.rs             (400 行)
├─ python.rs                       (300 行)
└─ tests/
   ├─ sequence_tests.rs            (200 行)
   ├─ structure_tests.rs           (200 行)
   ├─ integration_tests.rs         (300 行)
   └─ benchmarks.rs                (200 行)
```

### 文档
- API 文档（rustdoc）
- 用户指南
- 架构文档
- 性能报告

### 测试
- 单元测试覆盖率：>80%
- 集成测试
- 性能基准测试

---

## 🎯 成功标准

### 功能性
- ✅ 序列检索工作正常
- ✅ 结构检索（3Di）工作正常
- ✅ 多模态融合检索
- ✅ 证据图遍历
- ✅ 单文件存储

### 性能
- ✅ 序列搜索 <20ms（1000 案例）
- ✅ 结构搜索 <100ms（1000 案例）
- ✅ 文件大小合理（<10MB for 1000 cases）

### 集成
- ✅ Python 绑定可用
- ✅ 与 CaseLearning 集成
- ✅ 数据迁移工具

---

## 🚧 已知限制与未来工作

### 当前限制
1. Foldseek 需要外部安装
2. TM-score 计算较慢（可缓存）
3. 大文件（>1GB）性能未优化

### 未来改进
1. 原生 3Di 提取（去除 Foldseek 依赖）
2. 增量索引更新
3. 分布式搜索支持
4. GPU 加速结构比对

---

## 💰 成本估算

### 开发成本
- Week 1: 序列索引（40 小时）
- Week 2: 结构索引（40 小时）
- Week 3: 集成优化（40 小时）
- **总计：120 小时**

### 运行成本
- 开发机器：1 台（16GB RAM，8 核）
- 外部依赖：Foldseek（免费）
- 云服务：$0（完全本地）

---

## ✅ 总结

方案 B 是一个：
- **可行的**：基于 Memvid 成熟基础
- **高效的**：复用 90% 代码
- **完整的**：序列+结构+文本+图
- **实用的**：2-3 周可交付

**关键优势**：
- 不重复造轮子
- 风险可控
- 性能优秀
- 易于维护

准备开始实施了吗？🚀

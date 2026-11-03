# 扩展 Memvid Search Modes 支持蛋白质搜索

## 🎯 核心思想

在 Memvid 现有的 `lex/sem/auto` 基础上，添加蛋白质特定的搜索模式

---

## 📋 扩展后的 Search Modes

### 原有模式（保持不变）

| Mode | Engine | Best For |
|------|--------|----------|
| `lex` | BM25 | Exact keywords, technical terms, names |
| `sem` | Vector search | Natural language, concepts, similarity |
| `auto` | Hybrid | General queries, best overall results |

### 新增蛋白质模式

| Mode | Engine | Best For |
|------|--------|----------|
| `seq` | k-mer + Smith-Waterman | Amino acid sequence similarity |
| `struct` | Foldseek 3Di | Protein structure similarity |
| `bio` | seq + struct + sem | Multi-modal protein search |

---

## 💻 实现方案

### 1. 扩展 SearchMode 枚举

```rust
// src/search/mod.rs (修改现有文件)

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SearchMode {
    /// Keyword search (BM25)
    Lex,
    
    /// Semantic vector search
    Sem,
    
    /// Automatic hybrid
    Auto,
    
    // 新增：蛋白质搜索模式
    /// Sequence similarity search
    Seq,
    
    /// Structure similarity search
    Struct,
    
    /// Biological multi-modal search (seq + struct + sem)
    Bio,
}

impl SearchMode {
    pub fn from_str(s: &str) -> Option<Self> {
        match s.to_lowercase().as_str() {
            "lex" => Some(Self::Lex),
            "sem" => Some(Self::Sem),
            "auto" => Some(Self::Auto),
            "seq" | "sequence" => Some(Self::Seq),         // 新增
            "struct" | "structure" => Some(Self::Struct),  // 新增
            "bio" | "protein" => Some(Self::Bio),          // 新增
            _ => None,
        }
    }
}
```

---

### 2. 扩展搜索接口

```rust
// src/lib.rs (修改主接口)

impl ProteinMem {
    /// Unified search interface
    pub fn search(
        &self,
        query: &SearchQuery,
        mode: SearchMode,
    ) -> Result<Vec<SearchResult>> {
        match mode {
            // 原有模式（使用 Memvid 实现）
            SearchMode::Lex => self.search_lex(&query.text),
            SearchMode::Sem => self.search_sem(&query.text),
            SearchMode::Auto => self.search_auto(&query.text),
            
            // 新增：蛋白质模式
            SearchMode::Seq => self.search_sequence(query),
            SearchMode::Struct => self.search_structure(query),
            SearchMode::Bio => self.search_bio(query),
        }
    }
    
    /// Sequence similarity search
    fn search_sequence(&self, query: &SearchQuery) -> Result<Vec<SearchResult>> {
        let sequence = query.sequence.as_ref()
            .ok_or(Error::MissingSequence)?;
        
        let seq_index = self.sequence_index.as_ref()
            .ok_or(Error::NoSequenceIndex)?;
        
        let matches = seq_index.search(sequence, query.top_k);
        
        // 从 Memvid 加载完整文档
        let mut results = Vec::new();
        for m in matches {
            if let Some(doc) = self.mv2.get_document(&m.sequence_id)? {
                results.push(SearchResult {
                    id: m.sequence_id,
                    score: m.identity,
                    content: doc,
                    metadata: SearchMetadata {
                        mode: SearchMode::Seq,
                        identity: Some(m.identity),
                        tm_score: None,
                        semantic_score: None,
                    },
                });
            }
        }
        
        Ok(results)
    }
    
    /// Structure similarity search
    fn search_structure(&self, query: &SearchQuery) -> Result<Vec<SearchResult>> {
        let structure_path = query.structure_path.as_ref()
            .ok_or(Error::MissingStructure)?;
        
        let struct_index = self.structure_index.as_ref()
            .ok_or(Error::NoStructureIndex)?;
        
        let matches = struct_index.search(structure_path, query.top_k)?;
        
        let mut results = Vec::new();
        for m in matches {
            if let Some(doc) = self.mv2.get_document(&m.case_id)? {
                results.push(SearchResult {
                    id: m.case_id,
                    score: m.tm_score,
                    content: doc,
                    metadata: SearchMetadata {
                        mode: SearchMode::Struct,
                        identity: None,
                        tm_score: Some(m.tm_score),
                        semantic_score: None,
                    },
                });
            }
        }
        
        Ok(results)
    }
    
    /// Multi-modal biological search
    fn search_bio(&self, query: &SearchQuery) -> Result<Vec<SearchResult>> {
        let mut all_results = Vec::new();
        
        // 1. Sequence search (if provided)
        if query.sequence.is_some() {
            let seq_results = self.search_sequence(query)?;
            all_results.extend(seq_results);
        }
        
        // 2. Structure search (if provided)
        if query.structure_path.is_some() {
            let struct_results = self.search_structure(query)?;
            all_results.extend(struct_results);
        }
        
        // 3. Semantic search (if text provided)
        if let Some(text) = &query.text {
            let sem_results = self.search_sem(text)?;
            all_results.extend(sem_results);
        }
        
        // 4. Fusion (Reciprocal Rank Fusion)
        let merged = reciprocal_rank_fusion(all_results, query.top_k);
        
        Ok(merged)
    }
}
```

---

### 3. 统一查询接口

```rust
// src/search/query.rs (新文件)

/// Unified query for all search modes
#[derive(Debug, Clone)]
pub struct SearchQuery {
    /// Text query (for lex/sem/auto)
    pub text: Option<String>,
    
    /// Amino acid sequence (for seq mode)
    pub sequence: Option<String>,
    
    /// Structure file path (for struct mode)
    pub structure_path: Option<PathBuf>,
    
    /// Number of results
    pub top_k: usize,
    
    /// Search mode (auto-detected if None)
    pub mode: Option<SearchMode>,
}

impl SearchQuery {
    /// Auto-detect search mode from query content
    pub fn detect_mode(&self) -> SearchMode {
        if self.mode.is_some() {
            return self.mode.unwrap();
        }
        
        // Auto-detection logic
        let has_sequence = self.sequence.is_some();
        let has_structure = self.structure_path.is_some();
        let has_text = self.text.is_some();
        
        match (has_sequence, has_structure, has_text) {
            (true, false, false) => SearchMode::Seq,
            (false, true, false) => SearchMode::Struct,
            (false, false, true) => SearchMode::Auto,  // Use Memvid's hybrid
            _ => SearchMode::Bio,  // Multi-modal
        }
    }
    
    /// Builder pattern
    pub fn new() -> Self {
        Self {
            text: None,
            sequence: None,
            structure_path: None,
            top_k: 10,
            mode: None,
        }
    }
    
    pub fn text(mut self, text: impl Into<String>) -> Self {
        self.text = Some(text.into());
        self
    }
    
    pub fn sequence(mut self, seq: impl Into<String>) -> Self {
        self.sequence = Some(seq.into());
        self
    }
    
    pub fn structure(mut self, path: impl Into<PathBuf>) -> Self {
        self.structure_path = Some(path.into());
        self
    }
    
    pub fn top_k(mut self, k: usize) -> Self {
        self.top_k = k;
        self
    }
    
    pub fn mode(mut self, mode: SearchMode) -> Self {
        self.mode = Some(mode);
        self
    }
}
```

---

## 📖 使用示例

### 1. 序列搜索（seq mode）

```rust
use protein_memory::{ProteinMem, SearchQuery, SearchMode};

let mem = ProteinMem::open("project.proteinmem")?;

// 方式 1: 显式指定模式
let results = mem.search(
    &SearchQuery::new()
        .sequence("EVQLVESGGGLVQPGGSLRLSCAASGFTFS")
        .top_k(10)
        .mode(SearchMode::Seq),
    SearchMode::Seq,
)?;

// 方式 2: 自动检测（推荐）
let query = SearchQuery::new()
    .sequence("EVQLVESGGGLVQPGGSLRLSCAASGFTFS")
    .top_k(10);

let results = mem.search(&query, query.detect_mode())?;

for result in results {
    println!("Found: {} (identity: {:.0}%)", 
        result.id, 
        result.metadata.identity.unwrap() * 100.0
    );
}
```

### 2. 结构搜索（struct mode）

```rust
let results = mem.search(
    &SearchQuery::new()
        .structure("query.pdb")
        .top_k(10),
    SearchMode::Struct,
)?;

for result in results {
    println!("Found: {} (TM-score: {:.2})", 
        result.id,
        result.metadata.tm_score.unwrap()
    );
}
```

### 3. 多模态搜索（bio mode）

```rust
let results = mem.search(
    &SearchQuery::new()
        .sequence("EVQLVESGG...")
        .structure("query.pdb")
        .text("improve IL6 binding affinity")
        .top_k(10),
    SearchMode::Bio,
)?;

// 结果融合了序列、结构、语义三种相似度
for result in results {
    println!("Found: {} (combined score: {:.2})", 
        result.id,
        result.score
    );
}
```

### 4. 传统文本搜索（保持兼容）

```rust
// 原有的 Memvid 搜索仍然可用
let results = mem.search(
    &SearchQuery::new()
        .text("antibody design")
        .top_k(10),
    SearchMode::Auto,  // 使用 Memvid 的混合搜索
)?;
```

---

## 🔧 CLI 接口扩展

### 扩展 Memvid CLI

```bash
# 原有命令（保持不变）
proteinmem search "antibody design" --mode lex
proteinmem search "antibody design" --mode sem
proteinmem search "antibody design" --mode auto

# 新增：序列搜索
proteinmem search --sequence "EVQLVESGG..." --mode seq

# 新增：结构搜索
proteinmem search --structure query.pdb --mode struct

# 新增：多模态搜索
proteinmem search \
  --sequence "EVQLVESGG..." \
  --structure query.pdb \
  --text "improve IL6 binding" \
  --mode bio

# 自动模式检测
proteinmem search --sequence "EVQLV..."  # 自动使用 seq mode
proteinmem search --structure query.pdb   # 自动使用 struct mode
```

---

## 🐍 Python API 扩展

### 扩展 Memvid Python 绑定

```python
from protein_memory import ProteinMem

mem = ProteinMem.open("project.proteinmem")

# 序列搜索
results = mem.search(
    sequence="EVQLVESGG...",
    mode="seq",
    top_k=10
)

# 结构搜索
results = mem.search(
    structure="query.pdb",
    mode="struct",
    top_k=10
)

# 多模态搜索
results = mem.search(
    sequence="EVQLVESGG...",
    structure="query.pdb",
    text="improve IL6 binding",
    mode="bio",
    top_k=10
)

# 自动模式检测（推荐）
results = mem.search(
    sequence="EVQLVESGG...",
    # mode 自动检测为 "seq"
)

for r in results:
    print(f"{r.id}: score={r.score:.2f}")
    if r.metadata.identity:
        print(f"  Sequence identity: {r.metadata.identity:.0%}")
    if r.metadata.tm_score:
        print(f"  TM-score: {r.metadata.tm_score:.2f}")
```

---

## 📊 融合策略（bio mode）

### Reciprocal Rank Fusion (RRF)

```rust
fn reciprocal_rank_fusion(
    results: Vec<SearchResult>,
    top_k: usize,
) -> Vec<SearchResult> {
    let k = 60.0;
    let mut score_map: HashMap<String, f32> = HashMap::new();
    
    for (rank, result) in results.iter().enumerate() {
        let rrf_score = 1.0 / (k + rank as f32 + 1.0);
        *score_map.entry(result.id.clone()).or_insert(0.0) += rrf_score;
    }
    
    let mut merged: Vec<_> = results.into_iter()
        .map(|mut r| {
            r.score = *score_map.get(&r.id).unwrap();
            r
        })
        .collect();
    
    merged.sort_by(|a, b| b.score.partial_cmp(&a.score).unwrap());
    merged.dedup_by(|a, b| a.id == b.id);
    merged.truncate(top_k);
    merged
}
```

---

## 🎯 集成到 Memvid 的优势

### 1. **统一接口**
```rust
// 所有搜索都通过同一个接口
mem.search(query, mode)

// 用户只需学习一个 API
```

### 2. **模式一致性**
```
lex  → 关键词
sem  → 语义
auto → 混合

seq    → 序列    (新增)
struct → 结构    (新增)
bio    → 生物多模态 (新增)
```

### 3. **向后兼容**
```rust
// 原有代码不需要修改
let results = mem.search(
    &SearchQuery::new().text("antibody"),
    SearchMode::Auto
);  // 仍然使用 Memvid 的混合搜索
```

### 4. **自动检测**
```rust
// 用户不需要显式指定模式
let query = SearchQuery::new()
    .sequence("EVQLV...");

let mode = query.detect_mode();  // 自动检测为 Seq
```

---

## 📋 实施清单

### Week 1-2: 核心索引（同之前）
- ✅ 序列索引
- ✅ 结构索引
- ✅ 证据图

### Week 3: 搜索接口扩展
- ✅ 扩展 `SearchMode` 枚举
- ✅ 实现 `SearchQuery` 统一接口
- ✅ 实现 `search_sequence()`
- ✅ 实现 `search_structure()`
- ✅ 实现 `search_bio()` 多模态融合
- ✅ CLI 命令扩展
- ✅ Python API 扩展

### 交付物
- ✅ 统一搜索接口
- ✅ 6 种搜索模式（3 原有 + 3 新增）
- ✅ 自动模式检测
- ✅ 向后兼容

---

## ✅ 总结

这个方案：

1. **完美集成 Memvid**
   - 扩展而非替换
   - 保持一致的设计风格
   - 向后兼容

2. **统一用户体验**
   - 单一搜索接口
   - 自动模式检测
   - 一致的 API 设计

3. **灵活且强大**
   - 支持单模态（seq/struct）
   - 支持多模态（bio）
   - 支持原有模态（lex/sem/auto）

**这是一个优雅的扩展方案！** 🎯

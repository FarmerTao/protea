# Protein Memory - 项目结构

## 📁 完整目录结构

```
protein_memory/
├── src/
│   └── protein_memory/
│       ├── __init__.py                      # 包初始化
│       ├── protein_memory.py                # 主类（600+ 行）
│       ├── mmseqs2_wrapper.py               # MMseqs2 包装（400+ 行）
│       ├── foldseek_wrapper.py              # Foldseek 包装（400+ 行）
│       ├── evidence_graph.py                # 证据图（500+ 行）
│       │
│       ├── storage/                         # Chain-of-Evidence 模块
│       │   ├── __init__.py
│       │   ├── evidence_reference.py        # 证据引用（300+ 行）
│       │   ├── skill_with_evidence.py       # 技能+证据（250+ 行）
│       │   └── migrate_evidence_schema.py   # 数据库迁移（200+ 行）
│       │
│       └── validation/                      # 验证模块
│           ├── __init__.py
│           └── applicability_validator.py   # 适用性验证（350+ 行）
│
├── tests/
│   └── test_protein_memory.py               # 单元测试（300+ 行）
│
├── examples/
│   └── basic_usage.py                       # 使用示例（150+ 行）
│
├── docs/                                    # 设计文档
│   ├── CHAIN_OF_EVIDENCE_DESIGN.md
│   ├── FORK_MEMVID_PLAN.md
│   ├── IMPLEMENTATION_DECISION.md
│   ├── PROTEIN_MEMORY_RAG_DESIGN.md
│   ├── PROTEIN_MEMORY_DETAILED_PLAN.md
│   ├── PROTEIN_MEMORY_UNIVERSAL_DESIGN.md
│   ├── PROTEIN_MEMORY_FINAL_PLAN.md
│   ├── SEARCH_MODE_EXTENSION.md
│   ├── PHASE2_USAGE_GUIDE.md
│   ├── LAYA_DREAM_SCHEDULER.md
│   └── DREAM_MECHANISM_ANALYSIS.md
│
├── README.md                                # 主文档
├── FINAL_REPORT.md                          # 完整实施报告
├── IMPLEMENTATION_STATUS.md                 # 实施状态
├── PROJECT_STRUCTURE.md                     # 本文件
├── setup.py                                 # 安装脚本
├── requirements.txt                         # 依赖列表
└── .gitignore                               # Git 忽略规则
```

## 📊 代码统计

### 核心代码
- **protein_memory.py**: ~600 行（主类）
- **mmseqs2_wrapper.py**: ~400 行（序列搜索）
- **foldseek_wrapper.py**: ~400 行（结构搜索）
- **evidence_graph.py**: ~500 行（证据图）

### Chain-of-Evidence（已有）
- **evidence_reference.py**: ~300 行
- **skill_with_evidence.py**: ~250 行
- **applicability_validator.py**: ~350 行
- **migrate_evidence_schema.py**: ~200 行

### 测试和示例
- **test_protein_memory.py**: ~300 行
- **basic_usage.py**: ~150 行

### 总计
- **核心新增代码**: ~1,900 行
- **Chain-of-Evidence**: ~1,100 行（已有）
- **测试/示例**: ~450 行
- **文档**: ~15 个文件

## 🎯 模块职责

### protein_memory.py
统一接口，协调所有组件：
- 初始化各个子系统
- 添加案例
- 搜索（文本、序列、结构、多模态）
- Chain-of-Evidence 验证
- 证据图查询

### mmseqs2_wrapper.py
序列搜索：
- 管理 MMseqs2 数据库
- k-mer 索引
- 快速序列比对
- 聚类功能

### foldseek_wrapper.py
结构搜索：
- 管理 Foldseek 数据库
- 3Di 结构字母表
- 快速结构比对
- 聚类功能

### evidence_graph.py
证据关系图：
- 节点和边管理
- 图遍历（BFS/DFS）
- 路径查找
- 子图提取
- GraphML 导出

### Chain-of-Evidence 模块
证据链验证：
- 证据引用存储
- 适用性检查
- 证据等级判定
- 注入内容生成

## 🔗 依赖关系

```
ProteinMemory
    ├─── Memvid (外部)
    ├─── MMseqs2Wrapper
    │       └─── MMseqs2 (外部工具)
    ├─── FoldseeكWrapper
    │       └─── Foldseek (外部工具)
    ├─── EvidenceGraph
    │       └─── SQLite (内置)
    └─── ApplicabilityValidator (Chain-of-Evidence)
            ├─── EvidenceReference
            └─── SkillWithEvidence
```

## 📦 数据存储

### 运行时文件结构
```
my_memory/
├── memory.mv2                    # Memvid 文件
│   ├─ 文本内容
│   ├─ 向量嵌入
│   └─ BM25 索引
│
├── sequences/                    # MMseqs2 数据库
│   ├── sequences.fasta          # 原始序列
│   ├── sequences.txt            # 注册表
│   ├── seqDB                    # MMseqs2 数据库
│   └── tmp/                     # 临时文件
│
├── foldseek/                    # Foldseek 数据库
│   ├── structures/              # PDB 文件
│   │   ├── case1.pdb
│   │   └── case2.pdb
│   ├── structures.txt           # 注册表
│   ├── structDB                 # Foldseek 数据库
│   └── tmp/                     # 临时文件
│
└── evidence.db                  # SQLite 证据图
    ├─ nodes 表
    └─ edges 表
```

## 🧩 接口设计

### 主接口（ProteinMemory）
```python
# 初始化
mem = ProteinMemory(root_path)

# 添加
mem.add_case(case_dict) -> str

# 搜索
mem.search_by_text(query, top_k) -> List[Dict]
mem.search_by_sequence(sequence, top_k) -> List[Dict]
mem.search_by_structure(pdb_path, top_k) -> List[Dict]
mem.search_multi_modal(...) -> List[Dict]

# Chain-of-Evidence
mem.get_validated_skills(context) -> List[Dict]

# 证据图
mem.get_evidence_chain(skill_id, max_hops) -> List[str]
mem.find_related_cases(case_id) -> List[Dict]

# 工具
mem.stats() -> Dict
mem.close()
```

### 子组件接口
```python
# MMseqs2
mmseqs2.add(case_id, sequence)
mmseqs2.search(query, top_k, min_identity) -> List[Dict]
mmseqs2.cluster(min_identity) -> Dict[str, List[str]]

# Foldseek
foldseek.add(case_id, pdb_path)
foldseek.search(query_pdb, top_k, min_tm_score) -> List[Dict]
foldseek.cluster(min_tm_score) -> Dict[str, List[str]]

# Evidence Graph
graph.add_node(node_id, node_type, metadata)
graph.add_edge(from_id, to_id, edge_type, weight)
graph.traverse(start_id, max_hops, edge_types) -> List[str]
graph.find_paths(start_id, end_id) -> List[List[str]]
```

## 🎨 设计模式

### 1. Wrapper Pattern
包装外部工具（MMseqs2, Foldseek），提供统一接口。

### 2. Facade Pattern
ProteinMemory 作为外观，隐藏子系统复杂性。

### 3. Strategy Pattern
不同的搜索策略（文本、序列、结构、多模态）。

### 4. Repository Pattern
EvidenceGraph 作为数据访问层。

## 🔧 扩展点

### 1. 新增搜索引擎
实现相同接口：
```python
class NewSearchEngine:
    def add(self, case_id, data)
    def search(self, query, top_k) -> List[Dict]
    def build_database()
```

### 2. 新增证据类型
扩展 EvidenceReference：
```python
class NewEvidenceType(EvidenceReference):
    def is_applicable_to(self, context)
```

### 3. 新增验证器
实现验证接口：
```python
class NewValidator:
    def validate_before_use(self, skill, context) -> Dict
```

## ✅ 完成检查清单

- [x] 主类实现
- [x] MMseqs2 集成
- [x] Foldseek 集成
- [x] Evidence Graph 实现
- [x] Chain-of-Evidence 集成
- [x] 多模态搜索
- [x] 单元测试
- [x] 使用示例
- [x] 完整文档
- [x] 安装脚本

**所有模块已完成！** ✅

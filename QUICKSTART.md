# Protein Memory — 快速开始

核对日期：2026-11-03。本页与当前源码布局对齐；更完整的说明见 [README.md](README.md) 与 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。旧版 EverOS / Laya / 证据图导出说明见 [docs/archive/](docs/archive/)。

## 安装

```bash
# 在仓库根目录
uv sync
# 或：pip install -e ".[structures,mcp]"

# 冒烟
protein-memory --help
python -c "from protein_memory import ProteinMemory; from protein_memory.integrations.harness import make_backend"
```

可选系统工具（仅序列 / 结构检索需要）：

```bash
# conda 或发行版包管理器安装 mmseqs2、foldseek
# 也可通过环境变量指定二进制：
#   export PROTEIN_MEMORY_MMSEQS=/path/to/mmseqs
#   export PROTEIN_MEMORY_FOLDSEEK=/path/to/foldseek
```

依赖来自 `pyproject.toml`：`protea-mv2`（`./vendor/protea-mv2`）与 `fastembed`。以锁定文件 / editable 安装为准，不要再按旧文档零散加包。

## 5 分钟用法

```python
from pathlib import Path
from protein_memory import ProteinMemory

with ProteinMemory(Path("./my_first_memory"), owner_type="agent", owner_id="designer") as mem:
    case_id = mem.add_case({
        "description": "IL6 antibody with improved affinity",
        "target": "IL6",
        "protocol": "af2-v1",
        "sequence": "EVQLVESGGGLVQPGGSLRLSCAASGFTFSSYAMSWVRQAPGKGLEWVS",
        "parent_sequence": "EVQLVESGGGLVQPGGSLRLSCAASGFTFSSYAMSWVRQAPGKGLEWVS",
        "child_sequence": "EVQLVESGGGLVQPGGSLRLSCAASGFTFSSYAMSWVRQAPGKGLEWVS",
        "outcome": {"affinity_improvement": 2.5, "success": True},
    })
    print("case:", case_id)

    for hit in mem.search_by_text("improve IL6 binding", top_k=5, target="IL6"):
        print(hit["case_id"], hit["score"])

    # 需要本机 mmseqs：
    # for hit in mem.search_by_sequence("EVQLVESGGGLVQPGGSLRLSCAASG", top_k=5, min_identity=0.7):
    #     print(hit["case_id"], hit["identity"])
```

完整可运行示例：`python examples/basic_usage.py`。

## 常见场景（现行 API）

### 文本 / 多模态检索

```python
hits = mem.search_by_text("improve binding affinity", top_k=10, mode="sem", target="IL6")
hits = mem.search_multi_modal(
    text="improve IL6 binding",
    sequence="EVQLVESGGGLVQPGGSLRLSCAASG",
    top_k=10,
    target="IL6",
    protocol="af2-v1",
)
```

### 结构检索（需要 Foldseek；必须显式 chain_roles）

```python
hits = mem.search_by_structure(
    Path("query.pdb"),
    top_k=10,
    min_interface_score=0.5,
    chain_roles={"A": "antigen", "B": "binder"},
    target="IL6",
    protocol="af2-v1",
)
```

### Chain-of-Evidence / 技能适用性

```python
skills = mem.get_validated_skills({
    "parent_sequence": "EVQLVESGGGLVQPGGSLRLSCAASGFTFSSYAMSWVRQAP",
    "target": "IL6",
})
for skill in skills:
    print(skill["name"], skill["evidence_level"], skill["applicability_rate"])
```

技能证据链（已发布 skill）：

```python
mem.get_evidence_chain("skill_id_here")  # → source_case_ids
```

### 本地 RPC

见 README「Local RPC Service」：`python -m protein_memory.server ...`，客户端 `protein_memory.client.ProteaClient`。

Harness 插件 factory：`protein_memory.integrations.harness:make_backend`（见仓库根目录 `opendde-harness-plugin.toml`）。

## 下一步

- [README.md](README.md) — 安装、冒烟、架构树
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — 存储 / Cluster / Dream / 接入
- [docs/README.md](docs/README.md) — 文档索引
- [examples/basic_usage.py](examples/basic_usage.py) — 可运行示例

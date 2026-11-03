# Storage Plan — 统一结构 / 序列 / 证据存储

> **历史设计草案，非当前实现说明。** 后续修订见
> [统一 AgentCase 与工具证据管理方案](AGENT_CASE_STORAGE_PLAN.md)。
> 下文保留早期设想；旧目录、单库 ingest、固定压缩收益，以及将整个 `protea/`
> 视为可删除投影等假设，不作为新实现要求。

> 目标：所有 Agent 工具产出的结构、序列、证据统一落到 `PROTEA_MEMORY_ROOT` 下；
> 权威层无损、可校验，检索层可重建；interface 检索以**复合物**为单位。

## 1. 总体原则

1. **一个根目录**：所有写入都在 `PROTEA_MEMORY_ROOT` 内，禁止引用外部绝对路径作为权威数据。
2. **权威与派生分离**：
   - 权威层：原始字节 + SQLite 记录。必须备份。
   - 派生层：Foldseek / MMseqs2 索引、`protea/` 投影。可删除重建。
3. **内容寻址**：结构、序列、收据都以 `sha256` 为身份；同一内容只存一份。
4. **记录身份稳定**：`record_id = sha256(scope + payload)`；payload 中**不放临时路径**，避免同一结构因路径不同产生多条记录。
5. **写入受信**：MCP 不提供写入工具；ingest 只由 Harness / CLI / 受信服务调用。
6. **可校验**：任何 blob 读取都重算哈希；任何索引都记录构建时输入清单与工具版本。

## 2. 目录结构

```text
<PROTEA_MEMORY_ROOT>/
├── meta.json                         # schema 版本、工具版本、创建时间
├── .system/                          # 机器管理，不手工编辑
│   ├── protein/
│   │   ├── evidence.sqlite3          # design 域权威库（记录/治理/工件/序列）
│   │   ├── evidence.sqlite3-wal
│   │   └── evidence.sqlite3.lock     # consolidate 串行锁
│   ├── workflow/
│   │   └── evidence.sqlite3          # 执行记忆（可选域）
│   ├── indexes/
│   │   ├── structures/
│   │   │   ├── master/               # Foldseek 复合物 DB（concatenated）
│   │   │   ├── batches/0001/         # 增量批次
│   │   │   └── build.json            # 输入清单 sha、foldseek version、构建时间
│   │   └── sequences/
│   │       ├── master/               # MMseqs2 seqDB
│   │       └── build.json
│   └── locks/
│       ├── ingest.lock
│       ├── index.lock
│       └── project-locks/<project_id>.lock
├── .system/protein/blobs/            # 权威字节，内容寻址（与 evidence.sqlite3 同级）
│   └── <sha[:2]>/<sha>.zst
├── .system/protein/staging/          # 工具输出/解压临时文件，可清理
│   └── <run_id>/
└── protea/<project_dir_name>/        # 人可读投影，可重建
    ├── design/
    │   ├── evidence/<task_id>/{observations.jsonl,run.json,trajectory.json,sources.json,learning-status.json}
    │   ├── lessons/lesson_<id>.md
    │   └── skills/skill_<id>/SKILL.md
    └── agents/<agent_id>/.cases/agent_case-<date>.md
```

### 路径约束

- 所有对外返回的路径都是**相对 root** 的 locator。
- `blobs/` 只增不改；同一内容重复写入是幂等的。
- `staging/` 在 run 结束后可删除；只有成功 ingest 的内容才会进入 `blobs/`。
- `.system/indexes/` 与 `protea/` 删除后可由 DB + blobs 重建。

## 3. 数据分类与存储方式

| 数据 | 权威位置 | 格式 | 压缩 | 说明 |
|---|---|---|---|---|
| 证据记录 | `evidence.sqlite3` | SQLite row + JSON payload | 无 | `memories` 表 |
| 序列 | `evidence.sqlite3` | `sequences` 表（去重） | 无 | 每序列一份 |
| 结构原件 | `blobs/` | 原始 PDB/mmCIF 字节 | **zstd -19**（实测 4.7×） | 无损、含头/HETATM |
| 额外工件 | `blobs/` | 原始字节 | zstd | trajectory、receipt、report |
| 结构检索索引 | `.system/indexes/structures/` | Foldseek 复合物 DB（CA + 3Di） | 自带 | ~5–7 KB/复合物，约 80× |
| 序列检索索引 | `.system/indexes/sequences/` | MMseqs2 DB | 自带 | 可由 `sequences` 重建 |
| 人可读投影 | `protea/<project>/` | Markdown / JSONL | 无 | 可重建 |

### 为什么结构不用 Foldcomp

Foldcomp 按链压缩，丢复合物上下文，`easy-interfacesearch` 无法直接使用；
且坐标有损、会补原子、非标准残基可能崩溃。本方案中 Foldcomp 不参与权威层与界面索引。

## 4. SQLite schema

### 4.1 现有表（保留）

`memories`、`memory_fts`、`pm_designs`、`pm_evolution`、`pm_consults`、`pm_adherence`、
`pm_policy`、`pm_links`、`pm_skill_versions`、`pm_trials`、`pm_checkpoints`、`pm_audit`、
`pm_governance_reviews`、`design_provenance`、`project_runs`、`project_learning`。

### 4.2 新增：工件

```sql
CREATE TABLE artifacts (
  original_sha256 TEXT PRIMARY KEY,   -- 原始字节摘要（逻辑身份）
  media_type      TEXT NOT NULL,      -- chemical/x-mmcif / chemical/x-pdb / application/json
  original_size   INTEGER NOT NULL,
  stored_sha256   TEXT NOT NULL UNIQUE, -- 压缩后字节摘要（blob 文件名）
  stored_size     INTEGER NOT NULL,
  codec           TEXT NOT NULL,      -- zstd-19 / zstd-3 / none
  created_at      TEXT NOT NULL
);

CREATE TABLE artifact_refs (
  scope           TEXT NOT NULL,
  record_id       TEXT NOT NULL,      -- memories.id
  role            TEXT NOT NULL,      -- structure / parent_structure / trajectory / receipt / report
  original_sha256 TEXT NOT NULL,
  PRIMARY KEY (scope, record_id, role, original_sha256)
);
CREATE INDEX artifact_refs_sha ON artifact_refs(scope, original_sha256);
```

- `original_sha256` 是逻辑身份，重压缩不会改变引用。
- `stored_sha256` 是 `blobs/` 的文件名；换 codec 时新增一行，旧 blob 由 GC 回收。
- 读取：`blobs/<stored_sha>` → 解压 → 校验 `original_sha256`。

### 4.3 新增：序列去重

```sql
CREATE TABLE sequences (
  sequence_sha256 TEXT PRIMARY KEY,
  sequence        TEXT NOT NULL,
  length          INTEGER NOT NULL
);

CREATE TABLE sequence_refs (
  scope           TEXT NOT NULL,
  record_id       TEXT NOT NULL,
  sequence_sha256 TEXT NOT NULL,
  PRIMARY KEY (scope, record_id, sequence_sha256)
);
CREATE INDEX sequence_refs_sha ON sequence_refs(scope, sequence_sha256);
```

**payload 中的 `sequence` 保留**（它参与 `record_id`），`sequences` 只用于去重与快速取用。

> 实现状态：`BlobStore`、`structure={sha256,size,media_type}`、
> `get_structure_path()` 已实现；`artifacts` / `artifact_refs` / `sequences`
> 仍是本方案的目标 schema，尚未落库。

### 4.4 新记录的 structure 字段

```json
{"sha256": "<original_sha256>", "size": 554803, "media_type": "chemical/x-mmcif"}
```

旧记录保留 `{"path": "...", "sha256": "..."}`，读取时两种都支持；
backfill 后旧记录也会获得 `artifact_refs`。

## 5. 写入流程

### 5.1 工具产物落 staging

设计工具（RFdiffusion / ProteinMPNN / AlphaFold / Rosetta）的输出目录统一指向：

```text
<root>/staging/<run_id>/
```

这样即使忘记登记，文件也在 memory 根目录内，可被扫描补录。

### 5.2 `EvidenceStore.remember` 是唯一 ingest 边界

```python
def remember(..., structure_path=None, structure_role="structure", ...):
    blob = None
    if structure_path:
        data = Path(structure_path).read_bytes()
        sha = self.blob_store.put(data)          # zstd-19, content-addressed
        # -> {"sha256": sha, "size": len(data), "media_type": ...}
    structure = (
        {"sha256": blob["original_sha256"],
         "size": blob["original_size"],
         "media_type": blob["media_type"]}
        if blob else None
    )
    payload = {... "structure": structure ...}
    record_id = sha256(canonical([scope, payload]))
    # 一个事务内：memories + memory_fts + artifacts + artifact_refs + sequence_refs
```

- blob 写在前、DB 写在后；DB 失败产生的孤儿 blob 由 GC 清理。
- `remember` 幂等：相同 payload → 相同 `record_id`；相同字节 → 相同 blob。
- `Evolution.observe(structure_path=...)` 自动走同一边界。

### 5.3 额外工件

```python
store.attach_artifact(record_id, path, role="trajectory")
```

用于 trajectory、receipt、评估报告等非结构文件。

### 5.4 写入事务

```text
read bytes (size cap, suffix allowlist)
  → sha256(original)
  → zstd-19 → sha256(stored)
  → temp + fsync + os.link(blobs/<stored>)
  → BEGIN IMMEDIATE
       INSERT artifacts (if new)
       INSERT memories + memory_fts
       INSERT artifact_refs / sequence_refs
       INSERT design_provenance
     COMMIT
  → enqueue index job (structure sha / sequence sha)
```

## 6. 读取流程

### 6.1 按 ID 展开

```python
record = store.get(record_id)
# structure = {sha256, size, media_type, available: bool, locator?: str}
```

- 读取时按 `artifact_refs` 找 blob，解压并校验 `original_sha256`。
- 文件缺失 → `available=false` + `artifact_missing`，**不静默返回旧内容**。

### 6.2 结构（interface）检索

```text
查询复合物 → Foldseek complex DB → easy-interfacesearch
→ target 形如 <record_id>_<chainA>_<chainB>
→ 过滤：governance=active、target、conditions、cutoff
→ top_k
```

- DB 由**复合物**级结构构建，不是 per-chain fcz。
- 建库前把 blob 解压到 `staging/index-<batch>/<record_id>.cif`：
  - 文件名必须唯一（`<record_id>.cif`），否则 lookup 冲突。
- 增量：`foldseek concatdbs master batch new` + `createindex`。
- 记录 `build.json`：foldseek version、`--coord-store-mode 2`、输入 manifest sha。

### 6.3 序列检索

```text
query sequence → MMseqs2 seqDB search
→ target = sequence_sha256
→ sequence_refs 映射回 record_ids
→ 过滤 → top_k
```

- seqDB 由 `sequences` 表导出 FASTA 构建。
- 新序列增量：`mmseqs createdb` 批次 + `concatdbs`，或按批搜索后合并。

## 7. 压缩策略

| 数据 | 默认 | 说明 |
|---|---|---|
| 结构原件 | `zstd -19` | 实测 4.7×；解码快；通用无损 |
| 大 JSON/轨迹 | `zstd -19` | 同上 |
| 序列 | 不压缩 | 体积小，去重即可 |
| 索引 | 工具自带 | Foldseek CA uint16 / MMseqs2 |
| SQLite | 不压缩 | 保持可查询；WAL |

可选：`codec` 字段允许将来切换（zstd-3 更快、BCIF+zstd 更小），不影响引用。

## 8. 容量估算（12,527 个复合物）

| 项 | 估算 |
|---|---:|
| 原始结构 | ~3.0 GB |
| **L0 权威（zstd）** | **~640 MB** |
| **Foldseek 复合物 DB** | **~85 MB** |
| SQLite + 序列 | ~50–100 MB |
| 合计 | **~0.8–0.9 GB** |
| 可删除（staging / indexes / projections） | 索引可重建 |

## 9. GC / 校验 / 备份

### 9.1 校验

```bash
protea-memory storage verify [--project P]
```

- 遍历 `artifact_refs`：blob 存在、解压成功、`original_sha256` 匹配。
- 检查 `structure.sha256` 与 ref 一致。
- 报告缺失/损坏，不自动修改。

### 9.2 GC

```bash
protea-memory storage gc --dry-run
protea-memory storage gc
```

- 只删除 `artifact_refs` 无引用的 blob。
- 保留最近 N 天 staging / 临时解压目录。

### 9.3 备份

必须备份：

```text
meta.json
.system/protein/evidence.sqlite3
blobs/
```

可选（可重建）：

```text
.system/indexes/
protea/
staging/            # 不备份
```

## 10. 迁移步骤

1. 建 `artifacts` / `artifact_refs` / `sequences` / `sequence_refs`。
2. 序列 backfill：`payload.sequence` → `sequences` + `sequence_refs`。
3. 结构 backfill：对 `payload.structure.path`：
   - 文件存在 → `put_file` → `artifacts` + `artifact_refs`；
   - 文件缺失 → 标记 `unavailable`，保留原 payload 不改。
4. 校验：每条记录的结构 sha 与 blob 一致。
5. 建索引：结构复合物 DB + 序列 MMseqs DB。
6. 旧记录 payload 不改，`record_id` 不变；新记录使用 hash-only `structure`。

## 11. 安全与一致性约束

- **路径**：`resolve()` 后必须 `is_relative_to(root)`；拒绝 symlink；限制大小与后缀。
- **不改 blob**：内容寻址，写入即不可变；重压缩生成新 `stored_sha`。
- **不信任模型**：MCP 无写入工具；ingest 只走 host/CLI。
- **不静默降级**：缺 blob、解压失败、索引缺失都显式报错或标记，不返回近似替代。
- **版本固定**：`build.json` 记录 foldseek/mmseqs 版本与参数；升级后重建索引。
- **并发**：blob 用 `os.link` 原子发布；DB 写用 `BEGIN IMMEDIATE`；索引构建持 `index.lock`。

## 12. 与现有代码的对应改动

| 模块 | 改动 |
|---|---|
| `storage/blob.py`（已实现） | `BlobStore.put/put_file/get/verify`；temp + fsync + `os.link` 原子发布 |
| `storage/evidence.py`（已实现） | `remember` 接入 BlobStore；`structure={sha256,size,media_type}`；`get_structure_path` 物化 |
| `storage/artifacts.py`（可选） | `artifacts`/`artifact_refs`/`sequences` 的读写封装 |
| `adapters/harness.py` | `design_payload` 返回 `artifacts`；`store`/`observe` 传递；工具输出指向 staging |
| `retrieval/foldseek_db.py`（新增） | 复合物 DB 构建/增量/查询；文件名 `<record_id>.cif` |
| `retrieval/protein.py`（部分） | `FoldseekSearch` 已支持 blob 解析；持久复合物 DB 与 `MMseqsSearch` seqDB 仍待实现 |
| `storage/project_files.py` | 投影中的 `sources.json` 改用 artifact locator（相对路径） |
| CLI | `storage init/verify/gc/export`、`index build/status` |

## 13. 验收标准

- [ ] 任意工具产出的结构，写入后 `blobs/` 中存在且哈希匹配。
- [ ] `payload.structure` 不含外部绝对路径（新记录）。
- [ ] 同一结构从不同 staging 路径写入 → 同一 `record_id`、同一 blob。
- [ ] interface 检索走复合物 Foldseek DB，target 可映射回 `record_id`。
- [ ] 删除 `.system/indexes/` 与 `protea/` 后，可由 DB + blobs 重建。
- [ ] 删除 `staging/` 不影响已写入记录。
- [ ] `storage verify` 能发现缺失/损坏 blob。
- [ ] 备份 `meta.json + evidence.sqlite3 + blobs/` 可在新机器恢复。

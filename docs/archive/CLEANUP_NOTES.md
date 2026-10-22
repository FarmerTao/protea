# 清理记录

> 本文记录**已实际发生**的改动。计划中的事项单独列在"待决事项"，不要当成已完成。

## 已删除

- `.aris/` — 历史实验笔记（H11/H18/H19），与当前开发无关
- `src/protein_memory/workflows/h34/` — 已重构为 `discovery/` / `distillation/` / `protein/`
- `src/protein_memory/README.md` — 与根 README 重复
- 冗余的记忆生命周期适配器（保留 Tool-Native 一套）：
  `harness.py.bak`、`enhanced_backend.py`、`lifecycle.py`、`harness_integration.py`、
  `harness_lifecycle_patch.py`、`lifecycle_guidance.py`
- 重复/互相矛盾的报告：`TOOL_NATIVE_LIFECYCLE.md`、`IMPLEMENTATION_SUMMARY.md`、
  `QUICKSTART.md`、`INTEGRATION_GUIDE.md`，以及后续重复的
  `CLEANUP_SUMMARY.md`、`FINAL_SUMMARY.md`、`RENAMING_REPORT.md`、
  `FINAL_TEST_REPORT.md`、`HARNESS_TESTING.md`、`PHASE1_2_*.md`、`TESTING_GUIDE.md`、
  `TOOL_EXPOSURE_ANALYSIS.md`、`TOOL_REDUCTION_SUMMARY.md`
- 根目录放错位置的脚本：`test_harness_integration.py`、`test_harness_real.py`、
  `test_renaming.py`、`verify_phase1_2.py`
  （pytest 的 `testpaths=["tests"]` 不会收集它们，却会让人误以为已被测试覆盖）

安装脚本保留但移动：`install_to_harness.sh`、`quick_install.sh` → `scripts/deploy/`。

## 已实际发生的重命名

### 测试文件（19 个）

`tests/test_h34_*.py` 已重命名为功能化命名：

- `test_h34_experiment|learning|registration|replay|report|scheduler` → `test_discovery_*`
- 其余 → `test_protein_*`（如 `test_h34_cards.py` → `test_protein_evidence_cards.py`）

重命名时曾遗留 4 处旧模块导入（`test_discovery_experiment.py` 引用
`test_h34_learning` / `test_h34_replay`），导致 pytest 在收集阶段整体中断；已修复。

### 工作流包名

`protein_memory.workflows.h34` → `discovery` / `distillation` / `protein`，
包内相对导入同步调整。

## 已解决

### 1. Schema 标识：已回退到 `h34-*-v1`

此前一批改动把 schema 改成了 `protein-memory-*-v2`，但只改了一半（部分写入方升级、部分仍是
v1，读取方加了容错元组，`LEGACY_SCHEMAS` 声明后从未被引用），现已全部回退。

**为什么回退而不是继续升级**：

- schema 参与 `card_id` 哈希，同一收据改名后重新 `ingest_receipt` 会生成 id 不同的重复卡片；
- `append_card` 要求 `body["schema"] == SCHEMA`，旧 v1 卡片无法重新追加；
- 已冻结的实验回执与已注册的 native runtime（`h34-native-registration-v1` 等）都用 v1；
- `docs/REORGANIZATION.md` 明确承诺不重写历史哈希与清单。

回退范围：`storage/cards.py`、`storage/compression.py`、`retrieval/neighborhood.py`、
`memory/falsifiable.py` 及 13 个工作流模块；`LEGACY_SCHEMAS` 与容错元组一并删除，
Schema 行与重命名前逐字节一致。

Schema 标识属于数据格式版本号，不应为了命名整齐而改动。查看当前标识：

```sh
python scripts/schema_inventory.py --root src
```

### 2. `docs/SOURCE_PROVENANCE.json`：已重建

新结构 `protein-memory-source-provenance-v2`，区分两类内容：

- `current_workflow_sources` / `current_core_sources` / `selected_test_files`：
  对 git 跟踪的当前文件计算 SHA-256，是**当前检出可校验的回执**；
- `historical_origins`：重组前的来源记录，逐条标注 `available_on_host`；
  其中 4 条 `h34b_*` 路径在本机不存在，已标为 `unresolved`。该段**不是**当前树的回执。

`docs/SOURCE_FILES.json` 同步重建为当前源码的校验和清单。

### 3. `scripts/migrate_schemas.py`：已替换

原脚本只 `print` 一张 v1→v2 映射表，名字却暗示会迁移，且该迁移方向已被否决。
已删除，替换为名副其实的 `scripts/schema_inventory.py`：扫描并列出源码中实际使用的
schema 标识（只读，不修改任何内容）。

## 待决事项（尚未完成，勿当作已完成）

### `orchestrator_api.py` 与 `mcp/server.py`

两者对 `EverOSMemory` 的调用与真实签名不匹配（构造参数缺 `scope`/`base_url`、
`recall(filters=)`、`status(target=)`、`get(evidence_id=)`、`checkpoint("write", namespace=...)`、
`consult(intervention=list)`、把返回的 dict 当对象取 `.text` 等），当前不可运行。
要么按真实 API 重写，要么从仓库移除。

> 说明：这两个文件当前未被 git 跟踪，因此不进入 `SOURCE_PROVENANCE.json` 的当前回执。

## 运行时依赖

保留 `.runtime/`：

- `.runtime/laya/` — Laya 模型运行时
- `.runtime/tools/foldseek/` — Foldseek

这些是实际运行时依赖，不是历史遗留。

## 验证方式

```sh
PYTHONPATH=src python -m pytest -q
```

以命令的实际输出为准，不要在本文件中预先写下"预期通过数"。
未安装可选依赖（如 `scipy`、`gemmi`）时，相关测试应 skip 而非 fail；若 fail，
应视为环境或依赖声明问题，而不是改成 skip 了事。

# Benchmark：EverOS 与历史基线

这里评估**证据检索**，不是完整 agent 回答、binder 设计或湿实验成功率。
所有默认数据都明确标注为合成数据，数值不对应真实实验。

## 0.2：真实 EverOS 路径

```bash
python benchmarks/everos_live.py --url http://127.0.0.1:18791 --out benchmark-results/everos-live-001
```

实际调用 add → flush → get（等待 agent case 索引）→ search。每次创建隔离的 synthetic app/project。
输出 corpus.json、queries.json、evidence.db 和 report.json；4 条记录、4 道题，对比同一引擎的有/无条件过滤。
不预置搜索行、不模拟抽取、不把未 ready 的结果当作成功。失败报告非零退出，可检查 delivery 状态。
服务的 LLM、embedding 能力决定可运行的路径；默认 keyword。混合检索需要显式 --method hybrid。
这是小规模联调，不是统计意义上的性能排名。后台成本和 LLM token 暂无统一计量，报告中的时间不等于完整成本。

## 0.1：保留的 SQLite/BM25 基线

以下命令不使用 EverOS，所有历史成绩都保留为基线，不能归因于 0.2。

## 一条命令开始

服务器项目现位于 `zkln-08:/data/tyy/dev/protein_memory`。此前已运行的文本与 ESM 结果
完整保存在该项目的 `benchmark-results/2026-09-15-text/` 和 `benchmark-results/2026-09-15-esm/`。

在 protein-memory 项目根目录运行，Python ≥3.10，文本评测无需额外依赖：

```bash
python3 benchmarks/run.py --out /tmp/protein-memory-bench-001
```

默认使用 test split、text track，比较三组：

- `none`：不提供长期记忆，主要检查评测下限。
- `unfiltered`：文本检索，去掉请求中的 target/conditions 过滤。
- `text`：0.1 SQLite/BM25 历史基线的文本检索与精确过滤。

每组评估相同 160 道 test 文本题。完整数据为 **192 条记录、264 道题**：
240 道文本题（dev 80 / test 160）与 24 道序列题（dev 8 / test 16）。
按 12 个合成靶点分组，前 4 个为 dev、后 8 个为 test。
题型包括条件/数值证据、失败与未测、多证据、历史前缀、修订、谱系、中文子串、无证据请求。

**这些题的条件过滤是输入直接给定的**，没有测试 agent 能否从自然语言推断过滤条件。
dev/test 共用生成模板，也没有真实家族/结构独立性，因此高分仅说明回归测试通过。

## 结果在哪里

输出目录必须不存在；脚本拒绝覆盖旧结果。

| 文件 | 内容 |
|---|---|
| `results.jsonl` | 每道题、每个 backend 的证据、gold IDs、指标、耗时、错误 |
| `summary.json` | 整体与分类结果、配置、数据哈希、代码哈希、建库成本、配对区间 |
| `summary.csv` | 可直接打开比较的汇总表 |

默认指标：证据 Recall@5、Precision@5（分母是实际返回条数）、MRR、全部证据覆盖率，
以及无证据题返回空结果的比例。后者是**检索空返回正确率**，不是 LLM 的拒答能力。
主指标先在每个 target_group 内平均，再在组之间平均，防止大组主导结果。
脚本输出相对第一组的 target-group 配对 bootstrap 差值区间；若主要比较过滤的增益，把 `unfiltered` 放第一组。

```bash
python3 benchmarks/run.py --split dev --backends unfiltered text \
  --top-k 5 --context-bytes 12000 --out /tmp/protein-memory-dev-001
```

证据预算按**序列化后的 UTF-8 字节**计算，默认 12000，不冒充 LLM token 预算。
保持排名顺序，若下一条完整证据放不下则停止，不切断证据；因此很长的首条结果可能使返回为空。
`query_ms` 包括召回及结果预算/评分处理；建库时间单独记录。模型首次加载计入建库。
失败题仍纳入指标，错误不会被当成正确的空返回；存在错误或可见性违规时进程返回非零状态。

## 防止历史泄漏

每个 backend、scope、时间截点均使用临时测试 bank；只写入 `available_at <= as_of` 的记录。
不改写生产 MemoryStore 的时间戳，也不把未来数据先写入再依赖提示隐藏。
每次运行都重新建库，结果之间不共享记忆，不连接你的实际 memory 数据库。
测试库退出后删除，证据与结果保存在输出 JSON 中。

scope 与时间可见性由评测加载器预先限制，因此该 benchmark 的相应空题主要测试数据协议，
不是对生产后端隔离机制的独立证明；后端自身隔离由 `tests/test_store.py` 验证。

## ESM：数据已备好，模型就绪后运行

序列题是确定性生成的随机序列**自身召回**，用于验证嵌入/索引流程，不测同源、功能或结合迁移。
使用有 torch/transformers 的环境，以及已有本地 checkpoint：

```bash
export PROTEIN_MEMORY_ESM_MODEL=/path/to/local/checkpoint
export PROTEIN_MEMORY_ESM_REVISION=immutable-checkpoint-revision
export PROTEIN_MEMORY_DEVICE=cpu
python benchmarks/run.py --track sequence --backends sequence \
  --out /tmp/protein-memory-esm-001
```

服务器已有可用的示例 checkpoint：
`/data/tyy/cache/models--facebook--esm2_t12_35M_UR50D/snapshots/6fbf070e65b0b7291e7bbcd451118c216cff79d8`。
该目录名中的 hash 可作为 revision。运行时不下载模型；多个临时 bank 复用同一模型对象。

Foldseek 使用相同运行器的 `--track structure --backends structure`，但**本次没有准备带真实结构相关性标签的数据集**。
需自行提供查询结构、候选结构及经过审核的 relevant_ids；缺二进制/文件会明确报错。

## 数据格式与真实记录导入

数据目录包含 `manifest.json`、`corpus.jsonl`、`queries.jsonl`，可参考附带的合成数据。

语料每行：

```json
{"id":"event-1","scope":"project-A","available_at":"2025-01-01T10:00:00Z","record":{"content":"Measured result with conditions","target":"T1","conditions":{"assay":"BLI"},"outcome":{"status":"measured","kd":12,"unit":"nM"},"sources":["run-1/results.json"]}}
```

查询每行：

```json
{"id":"q-1","scope":"project-A","target_group":"family-A","split":"test","track":"text","category":"condition_numeric","as_of":"2025-01-02T00:00:00Z","request":{"query":"binding KD","target":"T1","conditions":{"assay":"BLI"}},"relevant_ids":["event-1"]}
```

`relevant_ids: []` 表示根据可见数据无法找到所需证据。
相关性标签只供评分器读取，后端的 add/search 不接收 gold。这里的临时库隔离不是恶意 backend 的安全沙箱。
同一 target_group 不允许跨 dev/test；真实数据中该字段应按适当的目标家族/谱系分组，不能仅靠改名制造独立样本。
结构路径可为相对于数据目录的路径；发布真实数据前另做文件权限、来源和标签审核。

已有 OpenDDE design_case_v2 可先导出带元信息的 JSONL：

```json
{"id":"case-1","scope":"project-A","target":"T1","available_at":"2025-01-01T10:00:00Z","source":"run-1/case.json","conditions":{"assay":"BLI"},"case":{"identity":{"target":"T1"},"outcome":{"status":"failed"},"lesson":{"summary":"Failure under recorded conditions"}}}
```

```bash
python benchmarks/import_harness.py --input /path/to/export.jsonl --out /path/to/new-dataset
```

导入器保留原始 case，要求显式提供可见时间，不使用文件 mtime；不会编造相关性标签。
导入后 `queries.jsonl` 为空，必须补充审核过的题目，空集不能开始评测。
修改数据后更新 manifest 中两文件的 SHA-256，再运行验证：

```bash
python benchmarks/run.py --data /path/to/new-dataset --validate-only
python benchmarks/run.py --data /path/to/new-dataset --out /tmp/real-evidence-run-001
```

## 其他记忆系统的对照接口

`--backends your_module:make_backend` 可加载外部适配器。工厂签名 `make_backend(path, scope)`；
返回对象实现两个同步方法：

```python
def add(source_id: str, record: dict) -> None: ...
def search(request: dict, top_k: int) -> list[dict]: ...


# search 返回 [{"source_id": "corpus中的id", "evidence": 可序列化的真实检索证据}, ...]
```

适配器必须同步等待写入可检索、使用独立临时 bank，并返回真实证据而不是只返回 ID 或 gold 内容。
若服务需要显式销毁远程 bank，请在适配器内管理生命周期；当前 runner 的自动清理只覆盖本地临时目录。
代码提供这个扩展接口，**未提供 EverOS/Hindsight 的现成 benchmark 适配器**。
计时包含同步等待；远端 token/费用需要适配器另存实际日志，当前汇总不估算它们。

## 复现数据和检查脚本

```bash
python3 benchmarks/prepare.py --out /tmp/recreated-synthetic-data
python3 benchmarks/run.py --data /tmp/recreated-synthetic-data --validate-only
uv run pytest tests/test_benchmark.py -q
uv run ruff check src tests benchmarks
```

本套件是先可测、可扩展的证据层基线。固定候选池决策、在线设计、湿实验等评测尚未实现；
不能用这里的 recall 提升声称 binder 命中率提升。

## 五层行为验收（0.3）

`uv run python benchmarks/five_layers.py --output benchmark-results/five-layers` 运行固定合成场景，保存逐例结果、JUnit XML 和原始日志。HTTP 使用明确的测试替身，验证检查点/预算、条件化冲突、来源失效、技能验证/回滚、TTL/pin、隔离与状态转换。

真实服务另运行 `tests/test_live_everos.py`，设置 PROTEIN_MEMORY_LIVE_URL 与 PROTEIN_MEMORY_LIVE_OUTPUT；新增检查点恢复、预算与撤回远端 episode 后的默认召回排除。测试使用独立合成项目，不修改旧用户记录。

测试分数只表示工程行为，不表示自动事实抽取质量、技能科学有效性或蛋白成功率。

## Foldseek interface 真实接口检查

`interface_smoke.py` 对一个公开复合物执行真实界面自匹配，保存命令对应的二进制版本/哈希、结构哈希、界面链映射及耗时；失败退出非零并保留报告。运行命令与数据来源见 [双模态说明](../docs/TWO-MODALITIES.md)。它不是生物检索精度 benchmark，不替代同源簇隔离的多候选评测。

## 任务级设计轨迹（新增）

`python benchmarks/design_trajectory.py --input benchmarks/data/design-smoke.json --out benchmark-results/design-smoke-001` 检查首次达标轮数、oracle 调用数、成本和配对配置。附带数据明确为 synthetic_contract_fixture，仅验证公式，不代表真实 memory 增益。协议、对照及后续在线实验见 [任务级 benchmark](../docs/DESIGN-BENCHMARK.md)。

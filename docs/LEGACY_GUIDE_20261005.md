# Protein Memory — EverOS 蛋白模态扩展

基于 EverOS，增加两个蛋白模态：**ESM 序列检索、Foldseek interface 结构检索**。不引入 ProTrek，保留 app/project/agent 数据隔离及五层原则。

## 当前架构

```text
Agent / MCP / Pi / EMMA → RemoteMemoryStore（薄客户端）
                          ↓ 同一 EverOS API 服务
                 蛋白模态扩展 + 五层领域治理
                   ├─ 经验文本 → everos.service 原生抽取/检索
                   ├─ 序列 → ESM → EverOS 原生 LanceDB
                   └─ 结构 → LanceDB 候选 → Foldseek interface
                          ↓
                统一证据 ID / 条件 / 来源 / 有效状态
```

扩展安装在 EverOS FastAPI app 内，沿用原有生命周期和中间件，直接调用 `everos.service`，不通过内部 HTTP 请求另一套引擎。原始证据和五层治理日志位于 EverOS root/protein 下；ESM 向量通过原生 `lancedb_manager.get_table` 写入 EverOS 自己的 `.index/lancedb`，复用同一连接和生命周期；Agent 端不再创建数据库或加载模型。

这是**服务端扩展**，不是声称上游 EverOS 已原生接受 FASTA/PDB，也没有将其通用图像/文档 parser 替换成 ESM。蛋白文件走专用入口，原生通用多模态入口继续保留。现有 ESM/Foldseek 实现和领域证据表被复用，不重写另一套通用记忆系统。

## 共享存储与分级检索

- 原生模式不再把新 ESM 向量写入 SQLite。LanceDB 的 `protein_artifacts` 保存证据 ID/隔离范围；按模型版本和维度分表保存 ESM 向量，不与文本向量混算。
- 序列查询：ESM → LanceDB cosine → 证据 ID → 完整记录。
- 结构查询：先按身份、条件、时间及治理状态限定候选，再查询 LanceDB，最后把候选结构交给 Foldseek interface 重排。
- 同时提供序列或 embedding 时，LanceDB 取 `candidate_k` 个序列近邻（默认 100，范围 top_k..10000）。仅有结构时，用 LanceDB 取全部符合条件的已登记候选，不进行任意截断；这种情况不保证加速。
- 序列预筛可能漏掉“序列远但结构近”的蛋白；结果附带 `retrieval_stages` 说明候选数和预筛方式。最终分数保留 interface lDDT，不与 cosine 相加。
- PDB/mmCIF 仍是原始文件，SQLite 保留其引用、哈希、证据与治理日志。Foldseek 使用临时候选索引，不再承担第二份长期记忆库。此改动统一的是向量存储，而非把所有文件塞入向量数据库。

### 已有扩展数据的迁移

先备份并停止写入，使用实际 EverOS Python 环境及相同 `EVEROS_ROOT`：

```bash
python scripts/migrate_native_vectors.py /path/to/everos-root/protein/evidence.sqlite3
# 读回验证每条记录成功后，清除旧 SQLite 向量：
python scripts/migrate_native_vectors.py /path/to/everos-root/protein/evidence.sqlite3 --clear-sqlite-vectors
```

脚本可重复运行，保留 ID 和身份范围；不能用它将旧外置客户端的命名空间自动转换为新服务端身份。投影失败会抛出错误，原始证据保留；重复 remember 可修复单条投影。部署现有扩展时必须先投影旧记录，否则未投影的记录不进入新检索。未操作生产数据。

## 同靶点蛋白检索与经验适用性

`consult(..., retrieval={"mode": "sequence", "sequence": "..."}, design_context="拟执行操作")` 将 ESM/Foldseek 命中的来源关联到经验，再由 Laya 三分类，只返回明确适用的建议。不开放跨靶点迁移，不增加连续分数重排。接口、结构检索与返回说明见 [使用指南](docs/PROTEIN-CONSULT.md)。

## 本地 Laya 与自进化技能（2026-09-22）

新增结构化设计血缘、同协议分数比较、独立证据计数、可撤回 lesson 和自动候选技能。
Laya 负责操作归一化及适用性判断，规则控制证据和发布；技能步骤初版来自已执行操作模板。
三次新的独立验证通过后发布，失败或来源失效后停止推荐，支持导出带实时状态检查的 SKILL.md。

四处判断统一调用本机 Laya，默认 `http://127.0.0.1:8092/v1/systemone`，不再读取 TypeSafe 云端密钥或模型变量。安装与启动见 [本地 Laya](docs/LAYA.md)。服务不可用、响应非法或证据超出模型上下文时，经验保持 pending，治理维持原状态。
用法和限制见 [闭环接口](docs/EVOLUTION.md)，合成回放数据与脚本在 `benchmarks/evolution/`。

### Laya 治理复核

显式调用 `maintain()` 会先处理 TTL 和经验刷新，再让 Laya 复核最多 10 条到期的有效 lesson / 已发布 skill。Laya 可决定保留并在 7 或 30 天后复核、可撤销归档、或保留并标记待人工复核。复核计划保存在 `pm_governance_reviews`，模型响应和动作写入 `pm_audit`。置信度低于 0.8、模型不可用或状态变化时维持原状态。普通 `recall` / `context` 只执行确定性的到期检查，不等待 Laya。可传 `maintain(review=false)` 仅执行原有维护。

原始实验、失败证据、固定保留的记忆和候选技能不自动归档；TTL、明确撤回、来源失效和技能验证仍由规则执行。归档只改变默认检索资格，不删除原文。Laya 的“保留 7/30 天”是下一次复核时间，不是生物学结论有效期。

合成治理回放：`python benchmarks/governance/run.py --output benchmark-results/governance/replay.json`。它使用脚本化判断验证状态转移，不衡量真实 Laya 的判断质量。

## 五条设计原则

| 层 | 保留的行为 |
| --- | --- |
| 工作 | checkpoint 修订/恢复，context 预算 |
| 情景 | 原生 episode/case，完整结果、失败、来源与原文 |
| 语义 | 有来源和条件的事实、冲突、更正及依赖传播 |
| 程序 | 候选方法、验证、发布门槛、版本与回滚 |
| 遗忘与治理 | TTL、pin、归档、撤回、替代及审计；全部检索受状态约束 |

详细要求和原有限制见 [五层契约](docs/FIVE-LAYER-CONTRACT.md)。这些领域保证在服务端统一执行；原始科学证据保持可审计。

## 部署与使用

使用已有可运行的 EverOS Python 环境，确保它能导入本项目。沿用其 LLM 与存储配置，新增服务端环境变量：

```bash
export EVEROS_ROOT=/path/to/everos-root
export PROTEIN_MEMORY_ARTIFACT_ROOTS=/path/to/protein-artifacts
export PROTEIN_MEMORY_ESM_MODEL=/path/to/local-esm-checkpoint
export PROTEIN_MEMORY_ESM_REVISION=immutable-revision
export PROTEIN_MEMORY_FOLDSEEK=/path/to/foldseek
python -m uvicorn protein_memory.everos_extension:create_app --factory --host 127.0.0.1 --port 18792
```

也可在已有 app 初始化处调用 `install(app, root=..., artifact_roots=[...], embedder=..., foldseek=...)`。不修改上游源码。

客户端只需服务器地址与原来的身份：

```bash
export PROTEIN_MEMORY_EVEROS_URL=http://127.0.0.1:18792
python -m protein_memory --scope my-project remember <<'JSON'
{"content":"本轮候选评估", "target":"T", "sequence":"ACDEFGHIK", "outcome":{"status":"predicted"}}
JSON
```

原有九个操作保留：remember/recall/get/sync/status/manage/checkpoint/context/maintain；新增 evolve/consult/export_skill。服务端路径 `/api/v2/memory/protein/{operation}`。CLI/MCP 默认使用 native 客户端；ESM、Foldseek 和文件路径配置在服务端。结构路径必须位于允许的 artifact roots，当前不实现跨机器文件上传。

Python 新接入使用 `RemoteMemoryStore`；`MemoryStore`/`EverOSMemory` 仍作为旧实现兼容别名和服务端领域实现，避免旧代码被悄然重新解释。旧客户端模式需显式 `PROTEIN_MEMORY_BACKEND=legacy`，不会自动降级。

## 数据与部署状态

旧服务和旧数据库未删除、未自动迁移。新的服务端领域命名空间与旧客户端附件命名空间不同：不能直接复制旧 SQLite 后声称迁移完成。旧原生 EverOS 数据继续由其 root 和身份管理；旧领域附件的迁移及来源关系映射仍需单独验证。

本次隔离真实实例在 EverOS LLM 初始化时因缺配置退出，**未替换正在运行的服务**。代码与行为测试不等于上线成功，也不证明 binder 设计轮数减少。结果见 [验证记录](VALIDATION.md)。

## 接入其他 Agent

- Codex / Claude：stdio MCP，12 个工具及 `protein-memory://contract` schema 资源。
- Python 框架：`AgentTools(RemoteMemoryStore(...))`，提供 function-tool 定义和同步/异步调用。
- HTTP：`GET /api/v2/memory/protein/capabilities` 返回版本及工具 schema。
- Pi / Harness：已补齐自进化操作和显式反馈回传。

完整配置见 [Agent 接入指南](integrations/README.md)。当前动画页面支持总流程、分级检索、自进化和接入四张图。

## 其他资料

- [当前可视化](docs/memory-explainer.html)
- [任务级 benchmark](docs/DESIGN-BENCHMARK.md)
- [EMMA 接入](integrations/emma/README.md)
- [五层 API](docs/FIVE-LAYER-USAGE.md)
- [历史外置适配方案](docs/LEGACY-ADAPTER-README.md)

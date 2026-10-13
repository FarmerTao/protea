# Protein Memory · EverOS adapter

蛋白质记忆以 **EverOS 为长期记忆引擎**。本项目负责科学证据、适用条件和 Agent 接入，
不再以独立 SQLite/BM25 代替 EverOS。版本 0.3.0。

设计约束：**工作、情景、语义、程序、遗忘五层全部保留**。0.3 已补齐五层的基础操作与治理验收；自动宿主压缩钩子、自动科学判断和大规模性能仍不作完成声明。逐项状态、蛋白领域解释及验收要求见 [五层设计约束](docs/FIVE-LAYER-CONTRACT.md)。

```text
Codex / Claude / Pi / OpenDDE
             │ remember / recall / get
     Protein Memory 适配层
       ├─ EverOS HTTP v2：切分、episode / 案例抽取、文本召回、可用时的技能
       └─ SQLite 附件库：完整证据、精确条件、交付状态、可选 ESM/结构索引
```

附件库不会自动生成知识。EverOS 的总结不覆盖原始工具结果。不要把质量分、置信度或相似度当作实验成功概率。

## 使用

客户端 Python ≥3.10，基础 HTTP 客户端使用标准库。EverOS 单独运行；已对接部署中的 1.3.1 API。

```bash
uv sync --extra mcp
export PROTEIN_MEMORY_DB=/absolute/path/protein-evidence.sqlite3
export PROTEIN_MEMORY_EVEROS_URL=http://127.0.0.1:18791
export PROTEIN_MEMORY_AGENT_ID=your-existing-agent
export PROTEIN_MEMORY_APP_ID=protein-design
export PROTEIN_MEMORY_SCOPE=your-existing-project
export PROTEIN_MEMORY_SEARCH_METHOD=keyword
printf '{}\n' | uv run protein-memory status
```

URL 使用实际 EverOS 地址。已有记忆的 `agent_id/app_id/project_id` 必须与原部署完全一致。
服务鉴权可通过 `PROTEIN_MEMORY_EVEROS_API_KEY` 提供，勿写进源码。网络超时可用 `PROTEIN_MEMORY_TIMEOUT` 设置。
`vector/hybrid/agentic` 必须由服务器提供相应能力；缺失时明确报错，不静默降级。

```python
from protein_memory import MemoryStore

memory = MemoryStore(
    "protein-evidence.sqlite3", scope="target-project",
    base_url="http://127.0.0.1:18791",
    agent_id="your-existing-agent", app_id="protein-design",
)
record = memory.remember(
    "Expression failed; binding was not tested.", target="T-A",
    conditions={"construct": "domain-v1", "assay": "BLI"},
    outcome={"status": "expression_failed", "binding": None},
    sources=["run-01/result.json"],
)
# Submitted is not indexed: poll readiness before evaluating retrieval.
status = memory.status(record["id"])
hits = memory.recall("expression failure", target="T-A", conditions={"assay": "BLI"})
full = memory.get(record["id"])
```

CLI 的操作参数都是 stdin JSON；支持 `remember/recall/get/sync/status/manage/checkpoint/context/maintain/mcp`。
`get` 可在 EverOS 暂时不可用时展开本地附件。原生 EverOS hit 用 `everos:episode:...` / `everos:case:...` / `everos:skill:...` 标识，
`get` 返回本适配层上一次召回的完整快照，**不是实时远程刷新**。

## 五层基础闭环（0.3）

- 工作：`checkpoint` 持久保存任务状态，修订号防止并发覆盖；`context` 打包任务与有效证据，并硬性限制 UTF-8 字节数。
- 情景：继续使用 EverOS 抽取与检索，保留真实结果、来源和工具轨迹。
- 语义：`manage("fact", ...)` 创建带条件、单位、证据类型与来源的事实；同一事实键出现不同值时显式标记 conflict。
- 程序：候选方法经不同 run 的验证后显式发布；支持版本替换与回滚，失败记录和失效来源阻止复用。
- 遗忘：TTL/pin/archive/retract/supersede；在文本和蛋白检索中执行，派生事实/方法随来源失效，原文不删除。

[可运行 API 示例与限制](docs/FIVE-LAYER-USAGE.md)。原生旧 skill 仍可通过原始 recall/get 审计，但未受管的 skill 标记 unverified，不进入 `context` 或 Harness 的可执行技能返回；需用来源和验证记录建立受管版本。

## 修复的适配问题

- 不再只返回 task_intent + key_insight：保留 approach、quality_score、原生 ID、session、skill 内容、confidence、maturity、source_case_ids。
- 新写入采用每条证据一个稳定 session；用真实 `session_id` 关联附件，不依赖 LLM 记住或复述 ID。
- Harness 识别 tool result 中的 `design_case_v2`，显式 conditions / identity 条件映射到顶层；完整 case、messages、evidence 仍保留。
- 原 EverOS 记录无需迁移，身份相同即可召回。未关联附件的旧案例或技能明确标注 `legacy_unlinked`；不编造来源和条件。
- `pending → added → submitted` 记录发送阶段。普通 flush 失败重试不重复 add。HTTP 响应不确定时仍是至少一次交付，远端可能产生重复 case；召回按证据 ID 去重。
- `status(memory_id)` 用 EverOS `/get` 检查 episode / case 索引，而非把 add/flush 成功当作检索就绪。
- 服务失败会报错或让 Harness store 返回 False；本地文本检索不作为生产回退。

## 短观察与完整设计轨迹

真实联调发现 EverOS 默认跳过不足三轮工具调用的 agent case。我们不伪造工具轮数：
完整 Harness 轨迹按原顺序保留，继续走 agent case/skill；短观察同时经 EverOS 的 episode 路径提炼。
专用 evidence owner 是 `pm-evidence-<agent_id哈希>`，使用 user-track 的 episode 表示观察，
它不是人类用户账户，不查询其 profile，也不改变既有真实 user_id。
服务可能为该专用 owner 自动生成 profile；适配层不将其作为科学证据召回。

文本查询分别访问原 agent 的 cases/skills 和专用 owner 的 episodes；以 `1/(60+rank)` 融合排名，
按证据 ID 合并，不直接比较不同类型的原生分数。`everos_matches` 保留全部命中的原生字段、分数及排名。
短观察产生 episode 不等于学习了技能；提炼仍可能被模型过滤，实际 readiness 必须检查。

## 条件过滤的实际边界

部署中的 EverOS 1.3.1，agent `/search` 携带 session 过滤实测返回 HTTP 500；无过滤搜索正常。
本版本因此使用 EverOS 扩大候选池（默认 100），在附件上精确校验 target/conditions 后返回最终 top-k。
返回值携带 `retrieval.filter_stage` 与 `complete_filtered_recall=false`。

这能保证返回的已关联证据条件符合请求，**不能保证全库符合条件的记录都进入候选池**。
不相符或没有对应条件证据的旧记录在显式过滤请求中排除；无过滤请求仍返回旧案例和技能。
科学条件过滤不能靠增加几个自然语言关键词来保证。

`before` 不适用于 EverOS 文本派生记忆：即使原始记录较早，新技能也可能融合后来的信息。
历史评测必须用独立、只摄入可见前缀的 EverOS bank。当前 API 对文本 before 明确报错。

## 接入

- **MCP / Codex / Claude**：客户端配置命令 `python -m protein_memory mcp`，传入以上环境变量。
  九个工具为 `memory_remember/recall/get/sync/status/manage/checkpoint/context/maintain`。stdio 本身不监听端口，适配层连接 EverOS。
- **Pi**：加载 `integrations/pi/protein-memory.ts`，同样传入环境变量；可用 `PROTEIN_MEMORY_PYTHON` 指定解释器。
- **OpenDDE**：加载 `integrations/harness/opendde-harness-plugin.toml` 的 `protein-memory` backend。
  支持插件配置 `db/everos_url/method/app_id/project_id`；agent_id 从宿主服务继承。
  保持原有 app/project/agent 身份才能看到原记忆。本插件对宿主只暴露 agent-owned 设计记忆，不读取真实用户画像。
- **Skill**：`skills/protein-memory/SKILL.md` 说明检索、来源核对和重试流程。

本项目不改写 EverOS 内部数据库，不自动启动/升级/重启原服务，也不自动切换用户客户端默认配置。

## 可选蛋白质检索

蛋白检索限定为两个模态，**不接入 ProTrek，保留 app/project/agent 数据隔离**。

| 模态 | 检索入口 | 原生分数 |
| --- | --- | --- |
| 序列 | `mode=sequence`，ESM embedding | 同版本向量的 cosine |
| 结构 | `mode=structure`，Foldseek `easy-interfacesearch` | `interfacelddt` |

两个通道返回 `backend=protein_index`；EverOS 继续管理经验文本与五层记忆，不增加第三种蛋白编码器。
结构查询需要含相互作用界面的复合物 PDB/mmCIF。每条命中保留链映射、assignment、双向 TM-score 和覆盖率；多个界面取最高 interface lDDT 排序，同时保留所有命中。链字母不代表 binder/target 生物角色，返回 `chain_roles_verified=false`，由调用者核对。旧版单链 `alntmscore` 与新指标不可直接比较。
不支持 interface 命令的 Foldseek 显式报错，不降级到单链检索。相似度不代表结合成功概率。
ESM 配置：`PROTEIN_MEMORY_ESM_MODEL`、`PROTEIN_MEMORY_ESM_REVISION`、可选 `PROTEIN_MEMORY_DEVICE`。
Foldseek 配置：`PROTEIN_MEMORY_FOLDSEEK`。依赖及权重按需安装，不自动下载。
这些索引是 EverOS 的领域补充，不承担对话整理；尚未实现融合排序或评分器自改进。条件化事实冲突与生命周期治理已在 0.3 提供。

## 升级与验证

0.1 的 SQLite 原文件不删除。`EvidenceStore` 仅作为附件实现和明确标注的历史 baseline 导出。
旧记录可用 `benchmarks/migrate_legacy.py` 预览/迁移，输出旧 ID→新 ID 映射；原数据库只读。
EverOS 原生已有数据无需重新导入。

```bash
uv run pytest -q
# 必须连接真实 EverOS；创建独立 synthetic app/project，不写原项目。
uv run python benchmarks/everos_live.py --url http://127.0.0.1:18791 --out benchmark-results/everos-live-001
# 旧 SQLite/BM25 基线，不能称为当前 EverOS 成绩：
uv run python benchmarks/run.py --out benchmark-results/legacy-local-001
```

真实 benchmark 包含 4 条合成证据、4 个查询，比对同一 EverOS 的无条件/有条件适配。
报告写入成本、索引就绪、召回、精确率和证据关联；失败写 report.json 并退出非零。
它不代表与原 EverOS 完整系统的性能排名，不测试生物学效果。
详见 `VALIDATION.md`、`benchmarks/README.md` 与 `docs/memory-explainer.html`。

## 多模态改进调研

[多模态调研](docs/MULTIMODAL-RESEARCH.md)保留候选方法的调研记录；最终采用 ESM 序列检索 + Foldseek 界面检索，排除 ProTrek。详见[双模态实现与复现](docs/TWO-MODALITIES.md)。

## 任务级 Agent 评测（开发中）

已增加[设计任务评测协议](docs/DESIGN-BENCHMARK.md)与轨迹计分器，衡量首次达标轮数、昂贵调用次数和预算内成功；真实 none/dual 设计对照尚未完成，不能用合成轨迹声称收益。

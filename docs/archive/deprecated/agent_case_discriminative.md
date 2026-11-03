# AgentCase 双路径学习与判别扫描

实验实现：当前 Laya 在小规模真实 smoke 测试中仍存在误判，尚未通过替换现有检索的上线验收。仅支持本轮 OpenDDE 集成。

## 实现内容

- 保留 `users/` 与 `agents/<agent_id>/`。默认 `default`，也接受安全的自定义 ID；设计任务不会再自动切换成 `protein-design`。
- OpenDDE 的工具调用、会话中 agent 经验、任务结束记录使用同一配置身份。用户消息仍交给原生用户记忆。
- 新 AgentCase 使用同一 `agent_case_v2` 七字段模板：goal/context/steps/result/checks/evidence_refs/evidence。校验、EverOS 三栏目、召回和 Cluster/Dream 共用内容；历史格式保持兼容，不重写旧 case。
- AgentCase 支持 CIF / FASTA 的路径和稳定 ID 引用，保存内容哈希、角色、链映射、FASTA record ID；不要求复制大文件。
- 普通工具调用产生的设计观察也进入学习队列。已封存的数值轨迹继续使用有真实历史结果的回放队列。
- cluster：统一 case 依 `evidence.applicability.requires_biological_match` 决定生物门槛：`false` 可走文本归组，`true` 先要求角色匹配的 Foldseek-interface / MMseqs2，缺失声明不默认满足适用性。随后用 EverOS text embedding 与 Laya complete-link 归组。显式生物检索始终要求实际匹配，历史格式保留原有门槛。
- dream：有数值轨迹时复用历史树回放；统一 case 共用完整七字段输入，不按领域拆模板。历史普通 case 保留原有分组；只发布待验证建议，不虚构回放分数。
- 两条路径使用同一个原生 AgentSkillWriter 发布器；内容与适用条件相同的 skill 合并来源，保存 revision/history。只有所有发布来源都移除后才停用。
- 禁用 PROTEA 原生的第三条 skill 提炼路径，以及旧即时观察自动生成 skill 的逻辑；用户记忆和其他 app 的原生策略不变。
- PROTEA HTTP agent search 和 extension recall 枚举原生文件后进行判别扫描，不使用文本 embedding / ANN 预筛。目标、协议、权限身份等确定性条件先过滤，top-k 在判别后取。
- 支持通过技能的 source case 找回结构 / 序列关联；来源被撤回后，不再返回依赖该来源的技能。
- 扫描错误返回显式 503 和扫描报告；未知判别不当作负例缓存。学习失败可查看原因并显式重试。

## 文件与状态

以下是相对 EverOS memory root 的布局：

```text
protea/<project>/
  users/...
  agents/<configured-agent>/
    .cases/agent_case-<date>.md
    skills/skill_protea_case_<id>/SKILL.md
  runs/<configured-agent>/<task>/...
.system/
  artifacts.sqlite3          # 按项目、agent 隔离的引用注册表
  case-learning.sqlite3      # case、两条队列、归组证据、skill 历史与发布归属
  judgments.sqlite3          # 可选、按模型版本与内容指纹缓存判别
  protein/evidence.sqlite3    # 保留原始证据与治理状态
  protein/evidence.sqlite3.distillation/...  # 数值轨迹的两条学习队列
```

原始 CIF / FASTA 留在任务工作目录或既有存储。case 保存引用；路径失效、哈希变化、缺少链角色会报告不可比较，不会被当成“不相似”。通过索引 ID 解析的文件也遵守允许的 artifact roots。

### 引用示例

```json
{
  "case_kind": "protein_design",
  "artifact_refs": [{
    "kind": "structure",
    "role": "designed_complex",
    "locator": "/approved/artifacts/run-1/complex.cif",
    "chain_roles": {"A": "antigen", "B": "binder"}
  }, {
    "kind": "sequence",
    "role": "designed_binder",
    "locator": "/approved/artifacts/run-1/sequences.fasta",
    "sequence_id": "candidate_1"
  }]
}
```

这是既有 `artifact_refs` 兼容写法：普通 `remember` 放在 `metadata` 中，轨迹放在轨迹对象顶层。统一 `agent_case_v2` 在 `evidence_refs` 中记录来源；带 `kind` 的结构/序列项交给同一注册表。注册后会补充 artifact ID 和哈希。重新引用时可以只提供已注册 ID；外部尚不能解析的引用必须提供稳定 ID、哈希、kind 和 role。

统一模板的普通 `asset_ref/tool_run_ref/evaluation_ref` 目前只保留提交声明，不校验登记对象或实验真值。P1 尚未实现自动归档实际工具文件、权威 binding/outbox 和精确科学支持链，详见 [AGENT_CASE_STORAGE_PLAN.md](AGENT_CASE_STORAGE_PLAN.md)。

角色必须匹配：查询侧可通过 `sequence_role` / `structure_role` 指定；不会把靶标序列和设计 binder 序列混在一起。结构比较还需要明确 antigen/binder 链映射。

## 判别器的实际边界

使用已有本地 Laya 服务，没有接入托管 Jev API。查询放进分类问题，候选段落独立输入；多个候选共享一个状态的初稿在实测中出现混判，已取消。

- 全量扫描是对**身份与确定性条件筛选后的集合**全量扫描；不会先取 embedding top-N。
- 文本按 UTF-8 边界无损拆段；相关性允许任一段匹配，归组与适用性要求所有段支持。
- 概率低于 0.65 暂记 uncertain。该值是工程默认值，尚未在真实领域数据上校准；模型概率不是可靠度保证。
- 分类服务拒绝会被截断的请求。特别长的参考 case / question head 可能报超限；当前不会偷偷缩短它。
- `PROTEIN_MEMORY_LAYA_REVISION` 未设置时禁用持久判别缓存。启用时应使用真实的权重/部署版本标识；模型或策略变化须更新标识。
- 当前扫描逐段请求。大集合仍有线性时延；归组最坏二次比较。没有宣称实现大规模低延迟，也没有把 BM25 预筛偷偷加入全量模式。
- 通用 Dream 超出生成请求预算会失败并保留可重试状态；尚未实现无限规模的分层 Dream。
- 统一 case 超过 8000 UTF-8 字节时不裁切 checks/反例，暂缓该 case 的学习并报告 skipped/deferred；原始 case 仍可检索。

## 验证

本轮统一模板及 14 项审计修复在隔离的 Python 3.12 / EverOS 1.3.1 环境，以及
仓库原有的 Python 3.10 环境中回归；未修改宿主已安装的 EverOS 或生产数据。

| 验证 | 结果 |
|---|---|
| 全仓测试，Python 3.12 / EverOS 1.3.1 | 382 passed，4 skipped |
| 全仓测试，Python 3.10 / 无 EverOS | 327 passed，40 skipped |
| 审计修复回归 | 覆盖项目名隔离、并发任务/引用冲突、完整恢复、metadata-only case、checkpoint/lineage、发布证据撤回、原生 DTO/ID、symlink 防护、链与序列解析 |
| P1 与原生运行时相关测试 | 54 passed；覆盖七字段校验、身份冲突、工具失败 provenance、原生条件查回、事件去重、统一学习输入 |
| 原生 case 事件接入 | 实际 AgentCaseWriter / AgentCaseExtracted 验证统一、历史通用/设计 case 和显式生物引用 |
| MCP / Harness / CLI | 验证真实 agent 身份、精确条件查回、生物角色参数、兼容入口与旧发布路径拒绝 |
| 生物门槛、embedding、Dream | 可控依赖验证顺序、complete-link、embedding 失败重试及 Dream 独立执行；真实 Foldseek 适配器验证 SHA256 候选暂存和链角色匹配（仅替代外部进程） |
| 实际 Laya、embedding 服务和 LLM 完整 skill 提炼 | 本轮未运行端到端质量验证；不把可控依赖测试当成质量证明 |

两套全仓回归均有一条 Starlette/httpx 弃用警告；跳过项由可选运行时或外部二进制
缺失引起。此前 `tests/test_interactions.py::test_cif_atom_site_headers_control_column_order`
的 Gemmi 失败已修复：先校验选定链，CIF 回退按 atom-site 列名解析，测试补齐原子信息。
MMseqs2 查询与注册使用一致的序列规范化。没有新增真实 Foldseek / MMseqs2 数据集评估，
也没有重新校准生物阈值。

此前 Laya smoke set 含中英文召回、归组和适用性：12 个判别中 8 个符合预期、
2 个误接收、1 个误拒绝、1 个 uncertain。这是极小的诊断集合，**不是准确率 benchmark**，
本轮未重跑。误接收包括无关文本被归入同组，不能保证实际技能归组质量。
此前交付包的 `validation/laya-smoke.json` / `validation/replay_laya_smoke.py` 保留原始
输入和复测脚本，不是本轮新增验证产物。

## 运行与兼容

- 原生 hook 仅接受验证过的 **EverOS 1.3.1**，并且必须在离线引擎初始化前安装。升级 EverOS 时需要重新验证内部 API。
- `default_project` 是 EverOS 的保留项目名，现明确拒绝，避免与 `default` 映射到同一目录；若旧配置用了它，需改为其他项目名。agent ID `default` 不受影响。
- 原生 search 使用 EverOS 的 case/skill 数组与 owner-qualified ID；PROTEA `top_k` 接受 `-1` 或 `1..50`，超限显式返回 422。
- 任务与 artifact 注册在同一数据库写事务内检查冲突。结构重试按内容哈希比较，inline sequence 的提交哈希不一致会被拒绝。
- checkpoint 只为同一精确 run 保留最新版本；独立 lineage 保留被压缩的旧版本来源。旧库能从已有快照恢复，但冲突或无法恢复的来源会阻止发布，不猜测补全。
- 同一次 lane 发布中相同 skill 合并来源；撤回后重算仍活跃的来源并更新原生 revision，不保留已撤回的证据。
- 仍使用现有 PROTEA server / OpenDDE 启动入口；不增加第二个 HTTP 服务。
- `status.case_learning` 可查看普通案例的 jobs、revision 和 error。普通案例失败重试调用 `distillation_retry(protocol=null, lane="cluster"或"dream", job_id=<revision>)`；数值轨迹继续传原 protocol/job ID。
- 普通 `distillation_skills(protocol)` 是精确协议的发布集合读取，不是语义检索；它仍标为 advisory。一般记忆检索使用 recall。
- `method="keyword"` 保留为旧客户端传输兼容参数，PROTEA agent 实际采用判别扫描；status 返回实际 method。
- 旧 `agents/protein-design` 的数据不会自动混入 `default`。部署前需明确旧数据归属并做迁移；本轮没有移动或删除它们。原始证据与旧文本索引也没有删除。
- `sync(limit=...)` 的 limit 是页大小，恢复会遍历截至本次高水位的全部记录，而非只取第一页。投影导出和返回的 receipt 列表仍随历史规模增长，尚未承诺整个 sync 的固定内存上限。
- 全部同一 lane 的多文件发布尚非跨文件原子事务。单文件原生写入和数据库历史受锁保护；中途写失败会显示失败状态，可显式重试。手工修改的受管理 skill 不会被静默覆盖。

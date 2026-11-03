# 统一 AgentCase 与工具证据管理方案

状态：**P1 统一模板与投影已实现；P2–P4 仍为设计草案**。面向通用 coding agent + protein design tools，使用一种 case 模板，不增加 coding/protein 两套 case。当前代码接受 `agent_case_v2`，不改写历史 case、不迁移生产数据；下文的工具原件归档、权威 binding/outbox 与精确科学支持链尚未实现。

## 1. Case 的单位与核心链路

**一条 case 是一次有明确目标、行动和可核验结果的问题解决经历。** 同一目标下的编写代码、排查错误、调用蛋白工具、评估候选与验证结果放在同一条 case 中，不按领域或工具名称拆分。

- 不是一次工具调用一个 case，也不强制一个 cycle 一个 case；`cycle` 如有需要只是上下文。
- 一次尝试可包含多个候选、样本和失败结果；只保存最优结果会丢掉反例。
- 所有 case 使用同一模板；候选评估、样本和指标是可选证据，不是纯 coding case 必须经过的层级。

```text
Task
 └─ Case（统一结构化内容 → 原生每日 .cases/ 条目）
     ├─ goal / context / steps / result / checks / evidence_refs / evidence
     └─ 稳定证据引用
         ├─ ToolRun → inputs/outputs（代码、配置、补丁、测试、日志等）
         └─ CandidateEvaluation → ToolRun → SampleBundle（需要时关联）
             ├─ Assets（序列、CIF、评分 JSON 等原件）
             └─ Measurements（指标定义、单位、链对与来源）
                     ↓
              Cluster / Dream → 带精确支持来源的 Skill
```

- **`.cases/` 是经历与导航入口，不是科学数据提交入口**：工具产物由 Harness/服务在执行回调中归档、校验并登记，再绑定 case。手工改 Markdown 不改变科学指标真值。
- **一份 case 内容**：结构化 case 与绑定关系登记在 `artifacts.sqlite3`；EverOS Markdown、检索文本和学习摘要从这份内容生成，不分别维护设计/通用摘要事实。
- **权属固定**：数据按 `(app_id, project_id, agent_id)` 隔离；保留 `users/` 与真实 `agents/<agent_id>/`，不按领域切换 agent。

## 2. 一种固定模板

身份头包含 `schema`、`case_ref`、`task_id`、`binding_ref`；正文固定以下七项。允许空列表或空内容，缺失事实明确为未知，不要求每条 case 都有结构、补丁或科学指标。

| 字段 | 记录内容与边界 |
|---|---|
| `goal` | 本次问题与完成标准；标准必须区分执行完成、计算验证、预测目标或实验目标 |
| `context` | 起点、已知问题、约束和适用条件；工具/依赖版本、靶点、cycle 等按需记录 |
| `steps` | 关键行动、理由、观察摘要和运行/证据引用；不复制完整聊天或全部工具日志 |
| `result` | 相比起点的变化与目标状态 `achieved/not_achieved/unknown`；只针对 `goal` 中声明的标准 |
| `checks` | 各项验证的对象、层次、状态和证据；一个列表，不另建 coding/protein 结果模型 |
| `evidence_refs` | 经服务登记的 scoped 引用；关联实际代码、测试、运行、结构、样本和指标 |
| `evidence` | 基于检查与原始引用的证据总结，包含适用条件、反例、限制及可复用建议；未验证建议必须注明待验证 |

`evidence` 是证据总结与有边界的解释，`evidence_refs` 是原始证据的稳定引用；字段改名不会提高验证等级，建议不能当作已验证事实。

### 示例：写脚本并尝试蛋白修改，仍然只有一条 case

以下 ID 均为示意，保存时必须解析到同一授权 scope 的实际登记对象。`ref-criteria` 必须指向不可变的验收规则原件，明确目标指标与定义、改善方向/比较规则、数值阈值、界面链对 selector、结构门槛和缺失值处理；仅有 `score-v1` 协议名不够。未解析或未满足该规则时不得写 `achieved/passed`。示例不指定通用生物阈值，实际规则须由任务方提供。

```json
{
  "schema": "agent_case_v2",
  "case_ref": {
    "app_id": "protea",
    "project_id": "il6-vhh",
    "agent_id": "lab-agent",
    "native_id": "ac_20261027_00000001"
  },
  "task_id": "task-001",
  "binding_ref": "binding-001",
  "goal": {
    "problem": "尝试 CDR3 修改以改善父代 P 的预测界面，同时保持结构门槛",
    "completion_criteria": ["位置映射校验通过", "按同一评分定义比较父代与子代", "至少一个子代满足验收规则中的预测目标及结构门槛"],
    "acceptance_criteria_ref": "ref-criteria"
  },
  "context": {
    "starting_point": "父代 P 的指定界面尚未达到目标",
    "conditions": {"target": "IL6", "binder_type": "VHH", "protocol_version": "score-v1"}
  },
  "steps": [
    {
      "id": "step-1",
      "action": "编写候选生成脚本并测试位置映射",
      "rationale": "避免修改位置与结构编号错配",
      "observed": "位置映射测试通过",
      "tool_run_refs": ["run-code-001"],
      "evidence_ref_ids": ["ref-patch", "ref-tests"]
    },
    {
      "id": "step-2",
      "action": "生成并预测 A/B，按同一定义重新评分父代与子代",
      "rationale": "比较改善与结构代价",
      "observed": "A 满足本次预测目标；B 未通过结构门槛",
      "tool_run_refs": ["run-predict-001"],
      "evidence_ref_ids": ["ref-criteria", "ref-parent", "ref-A", "ref-B", "ref-comparison"]
    }
  ],
  "result": {
    "goal_state": "achieved",
    "change": "A 达到本次预测目标，B 淘汰；未进行实验验证"
  },
  "checks": [
    {"id": "check-mapping", "claim": "修改位置映射正确", "basis": "computational", "status": "passed", "evidence_ref_ids": ["ref-tests"]},
    {"id": "check-comparison", "claim": "父代与子代使用验收规则指定的相同评分定义", "basis": "computational", "status": "passed", "evidence_ref_ids": ["ref-criteria", "ref-comparison"]},
    {"id": "check-A", "claim": "A 的指定界面满足验收规则的预测目标及门槛", "basis": "prediction", "status": "passed", "evidence_ref_ids": ["ref-criteria", "ref-A", "ref-comparison"]},
    {"id": "check-B", "claim": "B 满足验收规则的结构门槛", "basis": "prediction", "status": "failed", "evidence_ref_ids": ["ref-criteria", "ref-B", "ref-comparison"]},
    {"id": "check-experiment", "claim": "真实结合改善", "basis": "experiment", "status": "not_checked", "evidence_ref_ids": []}
  ],
  "evidence_refs": [
    {"id": "ref-criteria", "asset_ref": "asset-acceptance-policy", "relation": "constraint"},
    {"id": "ref-patch", "asset_ref": "asset-patch", "tool_run_ref": "run-code-001", "relation": "implementation"},
    {"id": "ref-tests", "asset_ref": "asset-tests", "tool_run_ref": "run-code-001", "relation": "validation"},
    {"id": "ref-parent", "asset_ref": "asset-P-cif", "evaluation_ref": "eval-P", "candidate_id": "P", "tool_run_ref": "run-predict-001", "bundle_ref": "bundle-P-0", "relation": "parent", "chain_roles": {"A": "antigen", "B": "binder"}},
    {"id": "ref-A", "asset_ref": "asset-A-cif", "evaluation_ref": "eval-A", "candidate_id": "A", "tool_run_ref": "run-predict-001", "bundle_ref": "bundle-A-0", "relation": "result", "chain_roles": {"A": "antigen", "B": "binder"}},
    {"id": "ref-B", "asset_ref": "asset-B-cif", "evaluation_ref": "eval-B", "candidate_id": "B", "tool_run_ref": "run-predict-001", "bundle_ref": "bundle-B-0", "relation": "counterexample", "chain_roles": {"A": "antigen", "B": "binder"}},
    {"id": "ref-comparison", "derivation_ref": "derivation-P-A-B", "relation": "validation"}
  ],
  "evidence": {
    "recommendation": "此修改在当前条件下值得进一步验证，不能只看目标分数",
    "applicability": "使用相同评分定义，且满足结构门槛",
    "counterexamples": ["B 未通过结构门槛"],
    "limits": ["只有当前预测证据，不能宣称真实结合改善"],
    "check_ids": ["check-mapping", "check-comparison", "check-A", "check-B"],
    "evidence_ref_ids": ["ref-criteria", "ref-tests", "ref-parent", "ref-A", "ref-B", "ref-comparison"]
  }
}
```

### 验证与 EverOS 投影规则

- `checks.basis` 区分 `execution/computational/prediction/experiment`；`status` 为 `passed/failed/unavailable/not_checked`。通过必须有可核验证据；不可用或未验证不写成失败或成功。
- 工具退出成功不等于解析正确；预测达标不等于实验验证。评分定义或链选择变化后，不能直接用新旧分数宣称设计改善，须以相同有效方法重新比较。
- Agent 记录目标、行动理由和经验；执行器/解析器登记产物与核验事实。数值、代码版本、参数、错误和测试结果必须能追溯到授权记录，不能仅从 prose 猜造。
- EverOS 使用原有栏目：`TaskIntent ← goal + context`，`Approach ← 完整统一 case JSON`，`KeyInsight ← evidence`。保留完整 case 供原生事件读取，不截掉 checks、反例或引用，不塞实际文件原件。

### P1 当前实现与边界

- 新提交的结构化内容使用 `agent_case_v2`，正文必须包含七项字段。写入、原生事件、召回摘要和学习队列共用 `storage/agent_case.py` 的读取与校验入口；身份来自配置，显式 `case_ref` 不得跨 app/project/agent。正文与 metadata 中的显式 case 冲突会被拒绝。
- `task_id`、`case_ref`、`binding_ref` 当前可选；未来登记对象不能由 P1 校验冒充。检查类型、状态、唯一 ID 及内部引用必须有效，`passed` 必须引用有明确来源的证据项。但 P1 **不核实资产登记、文件存在、实验真值或指标定义**，提交的检查仍是声明，不是独立验证的事实。
- Harness 的纯执行消息也包成同一模板，目标状态为 `unknown`、checks 为空，不从工具返回自动推断成功。显式 case 旁的 assistant/tool 消息保留为同一记录的未评估 provenance，不另造第二条 case。
- 已有历史格式保留读取与学习兼容，不批量重写。原生三栏目中的统一内容可以恢复成同一 case，并保留 target/conditions/result；同步与原生事件提交按原生 case ID 去重。
- Cluster 和 Dream 消费同一七字段内容，不按 coding/protein 模板分流。`evidence.applicability.requires_biological_match` 为 `false` 时允许文本归组，为 `true` 时先要求生物门槛；未声明时不假定生物匹配需求已满足。显式结构检索仍必须比较实际生物引用，不能被 `false` 绕过。
- 统一 case 超过 8000 UTF-8 字节时学习暂缓，原件仍可检索；不通过截断 checks/反例凑摘要。更大的语料仍受合成预算限制。

第 3–7 节的 `runs/.../outputs/` 自动归档、scoped binding/outbox、同样本指标查询及精确 `supports` 是后续目标，不是 P1 已交付能力。

## 3. 目录结构与权威边界

```text
memory-root/
  protea/<project>/
    users/...
    agents/<agent_id>/
      .cases/agent_case-<date>.md          # 统一 case 的可读投影 + binding_ref
      skills/<skill>/SKILL.md             # 仅由 Cluster / Dream 发布
    runs/<agent_id>/<task_id>/
      run.json                             # 任务概览
      tools/<run_id>/
        run.json                           # 工具执行 manifest
        inputs/                            # 许可归档的实际输入、配置与代码版本证据
        .staging/                          # 执行中临时目录（未提交）
        outputs/                           # 原子提交的实际结果（CIF、JSON、FASTA、补丁、测试、日志）
        samples/<subject_key>/<sample_key>/bundle.json  # 候选/样本分别命名，避免同 run 内覆盖
  .system/
    artifacts.sqlite3                      # case 内容、资产、run/bundle、指标、binding、outbox
    protein/evidence.sqlite3               # 证据、精确支持链与治理状态
    case-learning.sqlite3                  # Cluster / Dream 队列与发布记录
    materialized/<storage_namespace>/...  # 带租约的受控临时物化目录（LRU 清理）
```

- **原件权威**：`runs/.../inputs/` 与 `outputs/` 保存许可归档的实际文件，可配可选 zstd 无损副本，共用 `raw_sha256` 身份。必须纳入备份，禁止下游原地改写；不自动归档凭据或无关工作区文件。
- **元数据权威**：case 内容、身份和资产绑定在 `artifacts.sqlite3`；证据治理在 `evidence.sqlite3`。`run.json`、`bundle.json`、Markdown 和学习摘要为派生视图，不反向覆盖事实。

## 4. 证据对象与结构引用

| 对象 | 唯一身份与规则 |
|---|---|
| `Case` | `(app_id, project_id, agent_id, native_id)`；统一模板，可引用多次执行和多个结果 |
| `ToolRun` | `(scope, run_id)`；每次真实执行独占 ID 与 `outputs/`，重跑不覆盖；保存工具版本、参数、输入、执行状态与输出引用 |
| `CandidateEvaluation` | `(case_ref, evaluation_id)`；仅需要候选评估时关联；重评分配新 ID，不与 `candidate_id` 混用 |
| `SampleBundle` | `(scope, run_id, subject_key, sample_key)`；固定同一候选、同次运行、同一 seed/sample 的配对 |
| `Asset` / `AssetRef` | `raw_sha256` 标识字节；引用绑定授权 scope、文件角色、相对路径和来源运行；相同字节不合并执行身份 |
| `Measurement` | `(bundle_id, metric_name, definition_version, selector)`；记录值、单位、`present/missing/invalid` 及 `source_asset_ref + json_pointer` 或 `derivation_id` |

- **多个结构不等于可互换证据**：每项结构引用保留候选、evaluation、run、bundle、父代/结果/对照关系，以及已核验的链角色与界面 selector。
- 完整保留许可归档的样本；展示与结构检索按目的选择少量锚点，父代、结果、失败对照都可成为锚点，不只选最高分子代。
- 界面相似的结构簇不是 case：一个簇关联多个 case，一条 case 可跨多个簇。簇变更不重写经历。

## 5. 工具适配与指标校验

1. **通用执行记录**：受信执行器收集许可范围内的输入/输出、工具与依赖版本、命令/参数、错误与测试结果。case 引用它们，不要求通用 agent 遵循固定蛋白 cycle。
2. **安全读取边界**：只从服务许可的受控目录读取普通文件；拒绝越界路径、符号链接、`..` 及超限文件/解压炸弹；流式计算 `raw_sha256` 并原子提交，随后只解析已提交文件。
3. **蛋白工具 schema**：OpenDDE（`summary_confidence/full_data`）与 AF3（`summary_confidences/confidences`）分别解析。保留原始尺度和单位，缺失或无效指标不填 `0`。
4. **实体与链对映射**：保存 label/auth 链 ID、残基编号、插入码及独立 `atom_index/token_index`；链角色来自可靠输入。全局、单链、链对方向分开保存；无法核验仅降级对应能力，保留原件。
5. **AF3 root 结果**：root 与最高排名 sample CIF 若字节不同，分别保存 Asset，再通过 ranking 信息关联同一样本，不额外造新 sample。

## 6. 归档、绑定与崩溃恢复

跨多个 SQLite 与 Markdown 使用 **outbox + 业务幂等键 + 租约过期重试**：

```text
分配 run_id → 受控收集并原子提交 inputs/outputs
→ 登记通用资产；按需解析 bundle/measurements
→ 同事务登记 case 内容、binding 与 outbox
→ 幂等登记 evidence 并发布原生 .cases/ 投影
→ 校验 binding、证据可用性和治理状态后提交 Cluster / Dream
```

- 每步固定幂等键与 `owner/lease/expiry`；崩溃或 `running` 超时转 `interrupted` 重放，不重复发布 case，不覆盖已提交文件。
- `sync()` 和原生事件钩子共用 binding 校验入口；纯 coding case 校验其执行/测试证据，不强制创建 SampleBundle。

## 7. 检索与统一学习输入

### 检索：不同入口，同一 case

- **文本入口**：目标、错误、工具契约、行动和经验 → case → 支持的 skill。解析器排错不需要先满足界面相似。
- **结构入口**：查询复合物与链角色 → Foldseek-interface 命中具体样本/链对 → 查明命中的是父代、结果或失败对照 → 检查目标、行动、验证与适用条件 → 返回同一 case 及支持的 skill。引用了 CIF 不代表支持突变建议。
- **科学条件查询**：指标谓词须命中同一 evaluation、同一样本、同一适用链对，再聚合回 case；禁止跨样本、跨链对拼出命中。
- Foldseek/MMseqs2 只用已核验角色的原件。请求生物匹配时缺工具或模态明确 `unavailable`，不以文本匹配冒充生物匹配；独立文本入口仍可用于工具/工程问题。
- `before` 按指标/绑定确认时间过滤并叠加当前治理状态；不宣称完整历史治理重放，不以早期执行时间带入后来的指标。

### Cluster / Dream：一种经历输入，两条沉淀路径

- 都消费统一的目标、起点、行动、结果、checks、evidence 与可解析证据引用，不再走设计/通用两套摘要；候选对比和数值轨迹作为可选证据视图，不另建 case 模板。
- 按可复用机制与适用条件归组，不因都引用蛋白工具就合组。只有依赖生物背景的经验才要求角色匹配的生物候选门槛；是否依赖结构不能仅由“存在 CIF 引用”推断。
- Cluster 使用文本 embedding 与 Laya 验证经验相容性；需要生物匹配时先走 Foldseek/MMseqs2。结构簇只给出候选范围，不直接变成 case 或 skill。
- Dream 比较行动、起点、验证及反例；只有可核验数值轨迹才做历史回放。普通案例可以反思，但不得虚构改善分数、实验成功或因果。
- 保留有效失败样本与退步；同一候选的多 seed 说明预测稳定性，不当作多次独立设计成功。

### 精确支持与撤回

- `contains` 记录 case 所引用的全部执行、资产和样本；`supports` 只绑定该 skill 版本实际依赖的检查及执行/测试/指标/derivation 证据，不以整条 case 的全部引用代替支持集。
- 发布和召回重新检查支持来源有效性；某项映射或指标失效，只暂停依赖它的结论，不抹掉同 case 中有效的测试或结构证据。
- 相同文本但不同支持集合作为不同结论版本，不盲目合并支持集。工程测试通过不能为科学结论背书。

## 8. 实施分期与验收底线

1. **P1 统一模板与投影（已实现）**：Harness 和原生事件使用同一 schema 与校验入口；纯 coding、蛋白设计、混合执行共用七项字段，生成 EverOS 三栏目并给 Cluster/Dream 同一完整内容。回归覆盖身份冲突、非法检查/引用、原生条件查回、事件去重、工具失败 provenance 及超限暂缓。
2. **P2 归档与证据绑定**：打通 `runs/.../outputs/`、登记库、outbox 和 binding；删除外部临时目录后仍能读实际 CIF/JSON/补丁/测试。重跑、中断、并发不覆盖原件或重复发布。
3. **P3 检索、学习与治理**：验证结构命中角色、同样本/链对条件、精确 supports 撤回；不将工具运行或预测成功写成实验验证，不将无结构案例送入强制生物门槛。
4. **P4 可选派生优化**：按实测需要增加界面 PAE 切片、量化或 Foldcomp 缓存（L1），不替代 `outputs/` 原件（L2）。

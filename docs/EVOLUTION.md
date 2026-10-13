# Laya 与证据到技能闭环

## 分工与边界

EverOS 继续负责原生记忆服务，ESM 向量复用其 LanceDB；Foldseek 分级检索不变。
新模块是领域闭环，不替换原生多模态解析器。原始设计证据仍在服务端证据日志中。

- 规则：身份、协议、血缘、计数、技能验证及撤回。
- Laya：操作归一化、候选适用性排序、证据充分性决定，以及派生建议的治理复核（不等于判定科学真实性）。
- Agent：计划、实际执行、确认操作类型和上报工具结果。
- 初版自动 skill 使用已记录操作步骤或避用检查模板，不调用生成模型凭空补步骤。

这不是 AF confidence 校准器，也不自动训练新评分模型。`predicted` 证据只能支持该预测协议下的结论。

## 服务端配置

```bash
# 在 memory 服务所在机器上启动独立本地推理进程
python -m pip install '.[laya]'
LAYA_DEVICE=cpu protein-memory-laya
# memory 进程默认使用以下地址；空字符串可显式禁用判断
export PROTEIN_MEMORY_LAYA_URL=http://127.0.0.1:8092
export PROTEIN_MEMORY_LAYA_MODEL=multilingual
export PROTEIN_MEMORY_LAYA_TIMEOUT=10
```

使用本地 Laya 的 `/v1/systemone` 兼容协议，不调用 TypeSafe 云端。默认不需要 API key；可用 `LAYA_API_KEY` 为本地服务配置可选鉴权。默认超时 10 秒，不重试；不会通过系统代理或跟随重定向。
每次最多 20 个问题、24 KB state，本地服务还按实际 tokenizer 检查完整指令和证据是否容纳得下，超限返回 422 而非静默截断。模型较短的上下文会使大证据组保持 pending，不能将缺失证据当作支持；后续分组/压缩须另行验证。详情见 [LAYA.md](LAYA.md)。
模型实际返回的版本、输入哈希、耗时、回答与 token usage 保留在治理审计中。
归一化与精排的 Choice/Score confidence <0.8 时不采用其结论；经验沉淀直接执行 Laya 的 promote/hold 选择，不另设概率门槛。该阈值是工程默认值，尚未做蛋白领域校准。
治理复核也要求 confidence ≥0.8 才会执行可撤销归档或安排下次复核；低置信度保持现状。

## 4. 治理复核：何时再看，何时归档

显式 `memory.maintain()`（或 MCP `memory_maintain(review=true)`）在到期处理和经验刷新后，最多选 10 条到期、有效且未固定的派生 lesson / 已发布 skill，交给 Laya 一次批量判断。Laya 返回 `retain_7d`、`retain_30d`、`archive` 或 `needs_review`。前两项决定下一次复核时间；`archive` 使建议退出默认检索，但不删除记录；`needs_review` 保持有效并留下待人工复核审计。连续显式维护会跳过尚未到下次时间且输入未变化的记录。

`pm_governance_reviews` 保存输入指纹、选择和下次复核时间；`pm_audit` 保存模型、哈希、置信度和状态变化。原始观察、失败证据、固定保留记录和候选技能不走自动归档。Laya 不可用、判断低置信度或复核期间状态变化时不改变状态。`recall` / `context` 只做快速确定性到期检查，避免检索因模型延迟受阻。`maintain(review=false)` 仅执行原有维护。当前未安装后台定时器，调度需要宿主调用。

## 新增三个 API

CLI、MCP、RemoteMemoryStore 和服务端入口均支持：

- `evolve(action, **data)`：observe / normalize / consolidate / feedback / validate。
- `consult(target, conditions, intervention, evaluation, top_k=5)`：建议式咨询。
- `export_skill(memory_id)`：返回有效技能的 SKILL.md 文本及 SHA-256；不会写入任意服务器路径。

### 1. 记录设计

```python
evaluation = {
    "provenance": "your-evaluator:immutable-version",
    "metric": "interface_score", "direction": "higher",
    "min_delta": 0.1, "pose_max": 2.0,
    "basis": "predicted", "settings": {"seed": 42, "aggregation": "mean"},
}
root = memory.evolve("observe", run_id="run-001", target="T",
    conditions={"binding_mode": "A"}, evaluation=evaluation,
    scores={"interface_score": 0.5}, experiment_group="independent-001",
    sequence="ACDEFGHIK")
child = memory.evolve("observe", run_id="run-002", target="T",
    conditions={"binding_mode": "A"}, evaluation=evaluation,
    scores={"interface_score": 0.7}, parent_id=root["record"]["id"],
    intervention="adjust_loop", single_change=True, irmsd_to_parent=1.2,
    procedure=["执行明确的 loop 调整参数", "按相同协议重新评估"])
```

数值必须来自工具，`irmsd_to_parent` 目前是工具提供的输入，本模块不自动运行 DockQ。
示例阈值不是跨 target 通用科学标准。协议包含 provenance、配置、metric、方向和阈值；不匹配则不计票。
复杂多变量改变、未知操作、姿势漂移和失效来源都记为未知。保留全部原始结果。
原始突变明细可放 intervention_detail；不会只保留语义操作而丢掉原始说明。

同一 run_id 不可重写。子代继承 experiment_group；同组或相同根序列的设计合并计票。
同一组结果互相矛盾或包含无显著变化时不计正负票。近似序列和实验独立性仍需上游准确标注，不能仅凭不同 ID 证明独立。

每次 observe 自动 consolidate。按 target、精确条件、评价协议、操作及步骤分组，由 Laya Choice 决定 promote_prefer / promote_avoid / hold；不再设证据条数或净支持门槛。
有明确步骤时同时生成候选 skill；候选不会作为已验证技能出现在 consult 中。
新增证据改变快照后旧建议归档，新版本重新验证。显式撤回不可被刷新复活。
跨进程刷新用文件锁串行，更新失败可重跑 consolidate；原始记录不删除。

### 2. Laya 归一化与设计前咨询

```python
proposal = memory.evolve("normalize", description="缩短末端柔性区")
# Agent 对照实际操作确认，不自动改写事实；低置信度返回 other。
receipt = memory.consult(target="T", conditions={"binding_mode": "A"},
    intervention="adjust_loop", evaluation=evaluation)
```

consult 先刷新治理状态并按精确上下文过滤，再对最多十个候选批量调用 Laya Score 排序。
返回 lesson、已发布技能、consult_id 和 evidence_status。
`unknown` 表示没有足够适用证据，不表示安全；`supported_pattern` 也不表示科学因果已确立。

### 3. 执行反馈与 skill 验证

```python
memory.evolve("feedback", consult_id=receipt["consult_id"], run_id="new-run-after-consult",
    decisions={item["id"]: "follow" for item in receipt["items"]})
```

先注册真实执行结果，再报告每项 follow/override/unused。反馈不可改写，也不会产生支持票。

对于 evolve 返回的候选 skill_id，在后续独立运行的 observe 中传入：

```python
skill_trial={"skill_id": "candidate-id", "success": True}
# True/False 必须是按声明标准得出的实际验证结果，不由 Laya 填写。
memory.evolve("validate", skill_id="candidate-id", evidence_id="new-run-evidence-id")
```

validate 复用原有技能治理：三次不同运行全通过才自动发布，任一失败撤下可用技能。
增加的检查：证据在技能生成后采集、协议相同、独立组不同、根序列不同，不能复用发现组。
当前系统校验调用方提交的验证结果，不自动执行或证明实验成功标准；上游评估器必须可靠。
规则不知道的同源依赖仍可能存在，必须用真实分组 benchmark 检查。

export_skill 仅导出当前有效版本。导出的文件要求使用前重新 memory_get 检查状态，离线副本无法被远程自动撤销。
原有 propose_skill 可继续接收 Agent 手写技能；本闭环不会自动改写底层工具代码。

## 五层保留

工作层 checkpoint/context 不变；情景层保留完整实验；语义层新增可撤回 lesson；
程序层复用候选/验证/发布/回滚；治理层覆盖所有来源、TTL、隔离、撤回和审计。

## 验证

```bash
pytest tests/test_evolution.py tests/test_everos_extension.py -q
python benchmarks/evolution/run.py --output benchmark-results/evolution/replay.json
```

`cases.json` 为合成数据，replay 使用明确的 EverOS delivery 替身且禁用真实 Laya。
它测试流程正确性，不测试结合成功率或 GPU 节省。
真实效果评估应按独立战役及时间切分，比较原系统、规则闭环、规则+Laya；
报告错误 lesson、错误技能晋升、反例撤回、漏掉好候选、真实计算成本及 Laya 校准误差。

参考：[TypeSafe API](https://docs.typesafe.ai/introduction/quickstart)、用户提供的 OpenDDE-Harness 多模态设计文档。

## Laya 充分性判定（当前行为）

证据数量、正负效果和净支持仅是描述性输入，不再作为准入门槛。
Laya 接收评价协议、独立性信息、parent/child 分数、修改说明及反例。
一组证据可以被批准，多组也可以被拒绝。未通过可比性及来源检查的记录不成为支撑证据。
模型与输入哈希、结构化决定保留在 lesson 和审计中。

未配置/出错/超预算保持 pending，证据不丢失；新证据或模型/配置变化会重新判断。
原输入的重试：`memory.evolve("consolidate", retry_pending=True)`。
未变输入的已完成判断会缓存，避免每次 consult 重复调用。
技能发布的三个独立成功验证规则保持不变，它不控制 lesson 的生成。
历史旧门槛生成的 lesson 在下一次刷新时重新交给 Laya，未获批准则不再推荐。

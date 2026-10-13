# 同靶点蛋白检索 → 经验适用性

`consult` 新增可选 `retrieval` 与 `design_context`。不启用跨靶点泛化；target、完整 conditions、evaluation 和 intervention 必须匹配。项目/app/agent 隔离沿用现有服务端机制。

## 流程

1. 刷新已有经验，选择有效的同靶点、同条件、同协议 lesson / 已发布 skill。
2. 收集其有效原始来源 ID，作为 ESM/Foldseek 检索的资格集；在 top-k 前限定来源与靶点。
3. ESM 序列检索，或原有 LanceDB → Foldseek interface 结构检索；通过来源 ID 关联经验。
4. 按首次命中来源的检索顺序，最多逐条判断 10 个经验。Laya 收到操作上下文、历史步骤、正/负/未知证据汇总和匹配指标，不直接读取原始长序列或 PDB。
5. Laya 三选一：`applicable` / `not_applicable` / `uncertain`。只将 applicable 放入 `items`，保持检索顺序，没有额外连续评分或重排。错误、超时、超长输入均记作 uncertain。

这里判断的是经验是否可作为建议，不是蛋白功能是否成功。不会创建新事实、自动发布技能或放宽科学验证要求。

## 调用例子

沿用当前 SDK、HTTP、MCP 的 `consult` / `memory_consult`，无需增加新服务：

```python
result = memory.consult(
    target="target-A",                        # 同一精确靶点标识
    conditions={"assay": "binding-v1"},      # 与历史条件完整一致
    intervention="adjust_loop",
    evaluation=evaluation,                    # 与历史相同的完整评估协议
    design_context="调整 binder 的界面 loop，保持已有接触位点。",
    retrieval={
        "mode": "sequence",
        "sequence": binder_sequence,
        "limit": 20,
    },
    top_k=5,
)
```

结构检索将 `retrieval` 换成：

```json
{
  "mode": "structure",
  "structure_path": "/server/allowed-artifacts/query.pdb",
  "limit": 20,
  "candidate_k": 100
}
```

路径必须位于服务端配置的 artifact roots；不是客户端电脑路径。结构路径的嵌套参数也执行相同路径检查。可同时提供 sequence，使用已有 ESM 候选预筛；仅结构时保留原来的 metadata 候选方式。

已有 ESM embedding 可以用 `embedding` 和明确版本的 `embedding_model` 传入。不会把文本 embedding 用于蛋白检索。

## 返回内容

- `items`：明确适用的经验，含 `matched_sources`、来源检索指标及 `applicability="applicable"`。
- `assessments`：本次全部已判断候选的三分类和审计信息，包括拒绝、未知、服务错误；不是可直接执行的建议。
- `retrieval`：来源命中、候选数、实际判断数、未判断候选数及限额状态。
- `judgment`：逐候选判断记录；该路径与旧的单批 Score 返回结构不同。
- 空 `items` 时 `evidence_status="unknown"`，不能解释为方案安全。

接入 Agent 时将 `items` 作为建议，按需读取 assessments 排查原因。保留 source IDs，执行前可再次检查实时治理状态。

## 边界与兼容

- 不提供 retrieval 时维持旧 consult 行为（包括旧适用性 Score 排序）；需要新流程的宿主必须传 retrieval。
- 只检索已关联到经验/技能的证据；普通检索命中但尚未沉淀经验的记录，不会被直接伪装成经验。可用 recall 单独查看原始记录。
- `limit` 为来源命中上限 1..50，默认 20；逐次最多判断 10 个关联经验。结果不宣称全库穷尽召回。
- 新路径的 Choice 不额外设置置信度门槛；模型可靠性仍待领域评测。独立验证和原有治理规则不变。
- 暂不将新结果自动注入通用 context；宿主在设计前显式调用 consult，使用 items。
- 单元/接口测试使用明确的 ESM、Foldseek、Laya 替身。验证了检索-来源关联-三分类的工程行为，不代表生物学有效性或真实 Foldseek 准确率。

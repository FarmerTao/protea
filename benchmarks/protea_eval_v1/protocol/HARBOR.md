# Harbor部署与可信边界

本文件是下一版执行契约，不表示当前30轮试运行已满足它。当前适配器的宿主机控制器与只读结果验证不足以独立证明科学评分可信。

## 一题一trial

一个task定义对应一个靶点和一种设计约束；实验臂与种子由冻结manifest实例化。trial只有一个Agent控制器，工具通过固定API/MCP contract提供。多轮搜索位于同一trial内。用原生Harbor JobConfig控制n_attempts=1、retry.max_retries=0及并发；禁止将216个任务默认一次并发启动。

```text
campaign manifest → validated task bundle → Harbor trial
   ├─ Agent container: prompt, public inputs, tools, private arm memory namespace
   ├─ Tool service: candidate slot reservation, execution, artifact hash, cost receipt
   ├─ Memory service: separate arm/seed owner; no access to hidden test evaluation
   └─ Verifier: trusted evidence volume → structured scores → reward.json
```

现有OpenDDE采用host controller时必须通过单独用户/受限工具代理隔离隐藏评价数据；仅把文件放到名为trusted的目录不构成访问控制。Pi使用独立循环并调用同一工具接口。tool-free识别题仅作诊断，不作为记忆主对照。

## 数据挂载

- `/task`：Agent只读，题目、允许编辑位点、公开评分目标与初始输入。
- `/workspace`：Agent可写，候选与说明；不能把该目录里的自报分数直接当GT。
- 可信评估目录：不挂载到Agent；只有独立工具进程可写，verifier只读。结果包含任务、协议、输入、权重、候选、输出工件哈希及种子。
- case/skill库：按trial隔离。迁移任务只允许读预注册support快照，query写入另一个库。
- 密钥：运行时私有注入；不能放入task、Git、镜像layer或报告。

## 候选与调用预算

工具网关先原子预留slot，再执行。失败/unknown也消耗slot；批量请求拆分为候选槽，超出剩余额度先拒绝。LLM预算覆盖workflow、摘要、提取、skill、Dream，按同一tokenizer计量；不得只在prompt写限制。网络未知结果以request_id进入账本，不自动重发。

每个request_id生命周期可有多条原始事件，但给评分器之前由可信collector聚合为一条规范收据。完成优先于pending的归并须依据同一次请求的可验证结果，不能用相似内容猜测。缺费用为null。实际已知账单、模型估算、未知费用必须分别输出；当前evaluate.py接收规范实际/已知费用，不自动推算费率。

## 实际产物

- `trial_manifest.json`：代码/镜像/权重/模型/提示词、任务、初始工件、种子、预算、时间。
- `events.jsonl`：带因果顺序的工具请求、结果、记忆生成/检索/注入、候选评估事件。
- `trusted_receipts.json`：供离线评分器使用，来源于受控工具服务而非Agent。
- `verifier/reward.json`：success（二元）；不可评分时保守success=0，并另记scorable=false。
- `verifier/metrics.json`：分项合法性、候选曲线、唯一序列、成本、失败类型。
- `memory_exposure.jsonl`：每次注入的case/skill ID、版本、创建时间、token数、prompt哈希。
- `cleanup.json`：仅核实归属的容器/worker/队列收尾；未知付费调用留下待调查记录。

runtime/evaluate.py是离线计分器，不是签名验证器、独立折叠服务或预算代理。只有接好上述可信边界，才能作为正式评测入口。迁移框架的LAUNCH_DISABLED及本协议release gate不得为方便跑通而删除。

## 工具栈与Docker

沿用benchmarks/harbor/environments中的Docker recipes作为候选环境，冻结实际image digest而非浮动tag。Pi镜像能启动只证明运行时就绪；仍需测试真实工具、结构文件读写、记忆身份与副作用。BoltzGen可作为单独工具栈，结果单独分层；不得用Pi+BoltzGen对OpenDDE+原工具的差异证明记忆收益。

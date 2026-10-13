# Dream：轨迹回放 → Skills → 下一轮行动

当前实现替换旧 `task_id/child_ids/as_of` Dream 入口。Laya 只判断是否启动；Dream agent 自主提出、回放和选择 Skills；不再进行 Laya 发布或采纳判断。写入完成后，下一轮自动读取最新版本。

## 运行链路

`TrajectoryDesignLoop.run_round` 自动执行三步：读取一次当前 Skill 版本并组装 prompt → 调用在线宿主 → 将宿主返回的完整轨迹提交到持久队列。在线宿主自行完成真实行动及评分，必须返回明确的历史树；本模块不会从平铺得分猜测父子关系。旧 EMMA 和冻结 H17 不会自动迁移。

独立 worker 向 Laya 提交新增轨迹的明确元数据摘要（完成/失败数、初始/最佳效用、动作种类数、成本）及当前 Skills、预算；完整 prompts 和 observations 留给 Dream。调用 Laya（`trajectory_dream_trigger`）。`dream` 启动后台分析，`wait` 保留证据等待新事件；服务不可用记为失败。没有固定轮次、最少正例数或停滞阈值。模型可返回不修改。

后台以已有 Skills 为基线，生成候选完整集合，使用同一 action 决策接口回放，最终由 Dream 选择集合。最终加载的文本与回放使用的文本完全一致。程序检查来源、格式、大小、作用域；不判断 Skill 价值。

## 历史树格式

```json
{
  "id": "completed-rollout-001",
  "scope": "project-id",
  "protocol": "explicit-evaluator-and-task-version",
  "complete": true,
  "direction": "higher",
  "initial_utility": 0,
  "initial_observation": {"task": "实际任务", "context": "当时已知的信息"},
  "nodes": [{
    "id": "attempt-001", "parent_id": "root",
    "status": "completed", "utility": 0.5, "cost": 1,
    "action": {"parameters": "实际参数与种子"},
    "observation": {"result": "保存的结果、结构路径和评分回执"}
  }]
}
```

这是字段示例，不是实验结果。父节点必须先于子节点。服务失败 `status=failed, utility=null`，不能填零；准入 utility 的定义由协议明确指定。`cost` 使用该协议一致的单位。`observation` 保存当时检索、prompt/Skill版本、动作过程和完整反馈，不仅是最终分数。

通过 `store.evolve` 提交时 scope 可为当前 project_id；内部会绑定到包含服务/app/project/agent 的命名空间。直接 DreamQueue 使用其配置的精确 scope。

## API 与宿主接入

```python
from protein_memory.memory.trajectory_dream import DreamQueue
from protein_memory.adapters.design_bridge import TrajectoryDesignLoop

queue = DreamQueue('/data/your-project/trajectory-dream', 'project-id', 'protocol-v1')
# online_agent(prompt) 执行一段真实探索，返回上面的完整树；不得返回伪造结果。
loop = TrajectoryDesignLoop(queue, online_agent, replay_budget=8, candidates=2, max_calls=100)
receipt = loop.run_round(task_prompt)
# 后台运行时可继续下一轮；每轮只读取一次最新已提交 Skills。
```

EverOS 工具入口：`memory_dream`（development 必需，validation 可选）、`memory_dream_skills`、`memory_dream_status`。旧 bridge 可通过 `dream_protocol` 启用：`set_parent` 在轮开始捕获版本，`search` 自动携带该版本；`begin_round` 复用捕获版本。完整轨迹提交使用 `complete_trajectory`。仅记录 flat feedback 不会自动产生回放树。

## 启动后台 worker

在具有原生模型依赖的服务器 Python 环境运行，所有路径使用服务器 `/data`：

```sh
python -m protein_memory.memory.trajectory_dream work \
  --root /data/your-project/trajectory-dream \
  --scope project-id --protocol protocol-v1
```

`--once` 处理一个事件后退出；`status` 查看任务，`skills` 读取当前集合。通过 Evolution API 创建的队列根为 `str(store.evidence.path)+'.trajectory-dream'`，scope 为 `store.evidence.scope`；worker 必须使用相同根与 scope。

Laya 使用现有 `PROTEIN_MEMORY_LAYA_URL` 本地服务。Dream 默认使用已配置 EverOS 原生模型客户端；也可显式设置 `PROTEIN_MEMORY_DREAM_RUNTIME` 为现有 OpenDDE 配置文件，通过 Pi provider 调用（reasoning off，无工具）。不安装新运行时，不输出凭据，不自动切换模型。记录所有请求、响应、usage 和失败，无 JSON 修复。

## 回放边界与账本

- 仅向决策模型展示已揭示节点；选择已见父节点后，读取它下一条已记录子节点。支持停止。
- 不执行 AlphaFold、MPNN 或新动作，不预测未记录序列的分数。未知选择标为 unsupported，该候选不进入可选择的新集合；保留旧集合始终可选。
- 报告固定步数下的 best-so-far 均值（停止后延续 incumbent）、最终最佳、历史动作数/成本、失败与覆盖范围。模型调用成本另记，不能把历史成本当新账单。
- 每候选/每树目前只采样一次，未匹配模型种子；差异包含采样噪声，不代表期望因果收益。
- 新事件使用同作用域与协议下的累计历史。开发/验证分组首次提交即固定；生成器只看开发集。验证指标用于选择，属于选择验证，不能声称独立最终测试；无验证集标 retrospective_only。
- Skill 集合最多12条，总计6000 UTF-8 bytes。Bridge 默认12000 bytes预算同时容纳事实与Skills；更小自定义预算可能显式报错，绝不静默截断。
- 当前集合按事务原子提交。中断任务在下一次 worker 持锁启动时记 interrupted，不自动重试或重置调用预算。

## 验证与实验

`tests/test_trajectory_dream.py` 覆盖隐藏未来、父子依赖、失败缺失、未知动作、作用域、原生工具 schema、队列中断和下一轮加载。模型替身测试不等于原生模型见证，原生工程回执另存在 `/data/tyy/protea-trajectory-dream-20261008`，不进入科学实验。

H17 保留其冻结机制与原始回执；该实验不能验证本次新 Dream。新机制的前瞻收益尚未测量。

触发请求上限24000 UTF-8 bytes，Dream模型请求上限240000 bytes，超限显式失败而不截断。开发集生成器已看完整树，候选Skill可能包含开发结果；因此开发回放不具备全信息隔离，不能仅凭 action 输入隐藏原始未来节点声称无信息泄漏。

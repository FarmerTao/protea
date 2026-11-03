# Trajectory 存储与检索机制

## 1. Trajectory 的数据结构

### Trajectory 树结构
```python
trajectory = {
    "id": "unique_trajectory_id",              # 轨迹唯一标识
    "scope": "protein_design",                 # 范围/项目
    "protocol": "VHH_affinity_optimization",   # 协议/任务类型
    "direction": "higher",                     # 优化方向（higher/lower）
    "initial_utility": 0.65,                   # 初始效用值
    "initial_observation": {...},              # 初始观察
    "complete": True,                          # 是否完成
    "nodes": [                                 # 节点序列
        {
            "id": "node_1",
            "parent_id": "root",
            "status": "completed",             # completed/failed
            "utility": 0.72,                   # 效用值（如果完成）
            "cost": 1.5,                       # 成本
            "observation": {...},              # 观察结果
            "action": {                        # 执行的动作
                "type": "design",
                "parameters": {...}
            }
        },
        # ... 更多节点
    ]
}
```

## 2. 存储层次

### 2.1 DreamQueue 数据库 (`dream.sqlite3`)

**位置**：`~/.opendde_harness/memory/dream.sqlite3`（或配置的路径）

**表结构**：
```sql
-- Trajectory 存储表
CREATE TABLE trajectories(
    scope TEXT,           -- 范围
    protocol TEXT,        -- 协议
    id TEXT,              -- trajectory ID
    split TEXT,           -- 'development' 或 'validation'
    payload TEXT,         -- JSON 编码的完整 trajectory
    PRIMARY KEY(scope, protocol, id)
);

-- Dream 任务队列
CREATE TABLE jobs(
    id TEXT PRIMARY KEY,
    scope TEXT,
    protocol TEXT,
    status TEXT,          -- 'pending', 'running', 'completed'
    payload TEXT,         -- 任务参数
    result TEXT,          -- 结果
    created REAL
);

-- 生成的 Skills
CREATE TABLE skills(
    scope TEXT,
    protocol TEXT,
    revision INTEGER,     -- 版本号
    payload TEXT,         -- JSON 编码的 skills 列表
    PRIMARY KEY(scope, protocol)
);
```

### 2.2 Evidence 数据库 (`protein-evidence.sqlite3`)

Trajectory 最终沉淀的 skills 会存储到 evidence 数据库：

```python
# Skills 作为 lesson 类型存储
store.remember(
    content=skill_text,
    kind="lesson",        # 表明是学到的经验
    target=target_protein,
    conditions={"protocol": protocol},
    metadata={
        "skill_id": skill_id,
        "source_trajectories": [traj_id_1, traj_id_2],
        "revision": revision
    }
)
```

## 3. 存储流程

### 3.1 Trajectory 提交
```python
# 通过 DesignMemoryBridge
bridge.complete_trajectory(trajectory, budget=8, candidates=2)

# 内部调用
queue = DreamQueue(root, scope, protocol)
result = queue.submit(
    development=[trajectory],    # 开发集
    validation=[],               # 验证集（可选）
    budget=8,                    # Replay 预算
    candidates=2                 # 候选 skill 数量
)

# 存储到 trajectories 表
INSERT INTO trajectories VALUES(
    scope, protocol, trajectory_id, 'development', json_payload
)

# 创建 Dream 任务
INSERT INTO jobs VALUES(
    job_id, scope, protocol, 'pending', job_payload, NULL, timestamp
)
```

### 3.2 Laya 触发判断
```python
# trajectory_dream_trigger 判断是否需要 Dream
state = {
    "new_trajectories_count": 5,
    "total_trajectories": 23,
    "last_dream_timestamp": ...,
}

decision = laya.judge('trajectory_dream_trigger', state, {
    'instruction': 'Decide whether new evidence warrants background trajectory analysis now.'
})

if decision == "trigger":
    # 提交 Dream 任务
    queue.submit(development=trajectories, ...)
```

### 3.3 Dream 处理（后台）
```python
# 1. Replay 验证
for trajectory in development:
    result = replay(
        tree=trajectory,
        skills=current_skills,
        choose=agent_choose_function,
        budget=8
    )
    # 检查是否改进了性能

# 2. 生成候选 Skills
candidates = improve(
    development=development,
    validation=validation,
    incumbent=current_skills,
    agent=agent,
    budget=budget,
    candidates=2
)

# 3. 存储到 skills 表
UPDATE skills 
SET revision=revision+1, payload=json_skills
WHERE scope=? AND protocol=?
```

## 4. Agent 阅读流程

### 4.1 设计轮次开始时
```python
# DesignMemoryBridge.begin_round()
bridge.begin_round(original_prompt)

# 1. 从 skills 表加载最新 skills
skills = store.evolve("dream_skills", protocol=protocol)
# 返回: {"revision": 5, "skills": [...]}

# 2. 注入到 prompt
enhanced_prompt = original_prompt + """

Trajectory-derived Skills (advisory; retrospective evidence):
{
  "revision": 5,
  "skills": [
    {
      "id": "skill_1",
      "pattern": "当目标是 membrane protein 时",
      "advice": "增加疏水残基比例到 40-50%",
      "evidence": ["trajectory_id:node_3", "trajectory_id:node_7"],
      "confidence": 0.85
    },
    // ... 更多 skills
  ]
}
"""

# 3. Agent 阅读并应用
```

### 4.2 Skills 的格式
```python
skill = {
    "id": "skill_identifier",
    "pattern": "触发条件（何时适用）",
    "advice": "具体建议（如何操作）",
    "evidence": [
        "trajectory_1:node_5",    # 支持证据的引用
        "trajectory_2:node_3"
    ],
    "confidence": 0.85,           # 置信度
    "validation_rate": 0.75       # 验证集通过率（如果有）
}
```

### 4.3 Agent 使用示例
```
Agent 看到的 context:

Current task: Design VHH against CRLF2
Target: CRLF2 (membrane protein)

Trajectory-derived Skills:
- skill_1: When target is membrane protein → increase hydrophobic residues to 40-50%
  (evidence: 3 successful trajectories, confidence: 0.85)
- skill_2: For affinity > 0.8 → CDR3 length should be 12-15 residues
  (evidence: 5 trajectories, confidence: 0.90)

Agent decision:
"Based on skill_1, I'll design with 45% hydrophobic residues since CRLF2 is a membrane protein..."
```

## 5. 关键特点

### 5.1 不依赖实时计算
- ✅ Trajectory 存储为 **完整的历史记录**（JSON）
- ✅ Replay 只读取已记录的 observations 和 utilities
- ✅ **无需重新运行** folding/MPNN/评估

### 5.2 Laya 控制触发
- ✅ `trajectory_dream_trigger` 判断何时 Dream
- ✅ `trajectory_cluster_trigger` 判断何时聚类
- ❌ Agent 不参与触发决策

### 5.3 Skills 是增量的
- ✅ 每次 Dream 产生新的 skill candidates
- ✅ 通过 replay 验证后才加入
- ✅ Skills 有版本号（revision）
- ✅ Agent 每轮开始时读取最新版本

## 6. 数据流图

```
设计实验
  ↓
记录 trajectory
  ↓
[DreamQueue] trajectories 表
  ↓
Laya 判断: trajectory_dream_trigger
  ↓ (trigger)
创建 Dream job
  ↓
后台 Dream worker
  ├─ Replay 验证
  ├─ 生成 skill candidates
  └─ 存储到 skills 表
  ↓
下一轮设计
  ├─ begin_round() 读取 skills
  ├─ 注入到 prompt
  └─ Agent 应用 skills
```

## 7. 存储位置总结

| 数据类型 | 存储位置 | 表 | 格式 |
|---------|---------|-----|------|
| Trajectory 原始记录 | dream.sqlite3 | trajectories | JSON blob |
| Dream 任务队列 | dream.sqlite3 | jobs | JSON |
| 生成的 Skills | dream.sqlite3 | skills | JSON |
| Skills 作为 lesson | protein-evidence.sqlite3 | evidence | 结构化 |
| 设计案例 | protein-evidence.sqlite3 | evidence | 结构化 |
| 文本对话 | protein-evidence.sqlite3 | evidence | JSON (kind=conversation) |

## 8. Agent 从未直接操作 Trajectory

**重要**：Agent 只通过以下方式与 trajectory 系统交互：

1. **被动记录**：执行设计时，orchestrator 记录 trajectory
2. **读取 Skills**：每轮开始时读取已沉淀的 skills（作为 advisory）
3. **Replay 决策**：在 Dream 过程中作为 choose 函数，但这是后台的，不在主设计循环中

**Agent 不需要**：
- ❌ 查询 trajectory 数据库
- ❌ 判断何时触发 Dream（由 Laya 负责）
- ❌ 解析 trajectory JSON（由 Dream worker 处理）
- ❌ 验证 skills（由 replay 机制处理）

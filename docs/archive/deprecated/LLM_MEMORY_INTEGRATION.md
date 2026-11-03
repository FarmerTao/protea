# LLM 管理记忆系统的集成方式分析

## 主流记忆系统架构模式

### 模式 1：LLM 全权管理（如 MemGPT, Letta）
```
User Query → LLM
              ↓
         [判断] 需要记忆操作？
              ↓ Yes
         LLM 生成工具调用
              ↓
         memory_store(content, tags)
         memory_recall(query)
         memory_update(id, new_content)
         memory_delete(id)
              ↓
         执行并返回结果
              ↓
         LLM 继续对话
```

**特点**：
- ✅ 灵活：LLM 决定何时存储、存储什么
- ✅ 上下文感知：LLM 理解对话语义
- ❌ 不可靠：LLM 可能忘记存储重要信息
- ❌ Token 消耗大：每次都要推理
- ❌ 不适合科学数据：LLM 可能改写/丢失精确数值

### 模式 2：混合管理（如 EverOS）
```
User/System → 本地存储（必存）
                ↓
            Evidence Store
                ↓
            异步同步到 EverOS
                ↓
            EverOS 处理
            - 向量化
            - 索引
            - LLM 提取关键信息
                ↓
Query → EverOS Recall
            ↓
        返回相关记忆
            ↓
        本地验证 + 治理
            ↓
        返回给 Agent
```

**特点**：
- ✅ 可靠：所有数据先本地存储
- ✅ 精确：原始数据不被 LLM 改写
- ✅ 高效：LLM 只参与检索和理解
- ✅ 适合科学：保留原始 evidence
- ⚠️ 复杂：需要同步机制

### 模式 3：规则驱动 + LLM 辅助（Protein Memory）
```
Design Experiment
    ↓
自动记录到 Evidence Store
    ↓
Laya 判断是否需要 consolidate
    ↓
LLM 参与 consolidation
    ↓
生成 lessons/skills
    ↓
Agent 使用时读取
```

**特点**：
- ✅ 确定性：记录过程不依赖 LLM
- ✅ 轻量级：Laya 使用小模型判断
- ✅ 科学完整性：原始数据完整保留
- ✅ 低延迟：记录即时完成

---

## EverOS 集成详解

### 1. 双层存储架构

```python
class EverOSMemory:
    def __init__(self, path, scope, base_url, ...):
        # 本地 SQLite - 权威数据源
        self.evidence = EvidenceStore(path, scope=scope)
        
        # EverOS 客户端 - 远程 LLM 服务
        self.client = EverOSClient(base_url, api_key=api_key)
        
        # 治理层 - 本地数据管理
        self.governance = Governance(self.evidence)
        
        # 进化层 - 本地数据演化
        self.evolution = Evolution(self.evidence)
```

**职责分离**：
- **本地 SQLite**：权威数据、原始 evidence、不可变记录
- **EverOS 服务**：向量检索、LLM 提取、语义理解
- **Governance**：数据质量、权限、生命周期
- **Evolution**：lesson 合并、skill 生成

### 2. 写入流程（Write Path）

```python
def remember(self, content: str, **fields) -> dict:
    # Step 1: 立即写入本地 SQLite（权威）
    record = self.evidence.remember(content, **fields)
    
    # Step 2: 加入交付队列（异步）
    with self.evidence._db() as db:
        db.execute(
            "INSERT OR IGNORE INTO everos_delivery VALUES(?,?,?,?,?)",
            (record["id"], scope, "pm-" + record["id"], "pending", timestamp())
        )
    
    # Step 3: 立即尝试同步（非阻塞）
    self.sync(record["id"])
    
    # Step 4: 返回本地记录（不等待 EverOS）
    return self.get(record["id"])
```

**关键设计**：
- ✅ **本地优先**：立即写入 SQLite，不等待 EverOS
- ✅ **at-least-once**：队列保证最终送达
- ✅ **幂等性**：重复投递不会创建重复记录
- ✅ **降级能力**：EverOS 不可用时仍可本地存储

### 3. 同步机制（Sync）

```python
def sync(self, memory_id: str | None = None, limit: int = 100):
    # 从队列取待同步记录
    rows = db.execute(
        "SELECT * FROM everos_delivery WHERE state!='submitted'"
    ).fetchall()
    
    for row in rows:
        record = self.evidence.get(row["id"])
        
        # 构建 EverOS payload
        payload = {
            "app_id": self.app_id,
            "project_id": self.scope,
            "agent_id": self.agent_id,
            "content": record["content"],
            "metadata": {
                "target": record["target"],
                "conditions": record["conditions"],
                "outcome": record["outcome"],
                "pm_id": record["id"],  # 本地 ID 引用
                "pm_kind": record["kind"],
                "pm_sequence": record.get("sequence"),
                # 结构文件作为附件
                "pm_structure_sha256": record.get("structure", {}).get("sha256")
            }
        }
        
        # 调用 EverOS API
        result = self.client.memory("remember", payload)
        
        # 更新交付状态
        db.execute(
            "UPDATE everos_delivery SET state='submitted', everos_id=?, updated_at=? WHERE id=?",
            (result["memory_id"], timestamp(), row["id"])
        )
```

**EverOS 端处理**：
1. 接收 payload
2. LLM 提取关键信息（实体、关系、摘要）
3. 向量化（embedding）
4. 存入 LanceDB（向量数据库）
5. 建立索引

### 4. 检索流程（Read Path）

```python
def recall(self, query: str, top_k: int = 5, method: str = "keyword"):
    # Step 1: 调用 EverOS 语义检索
    everos_results = self.client.memory("recall", {
        "query": query,
        "app_id": self.app_id,
        "project_id": self.scope,
        "top_k": top_k * 3,  # 过采样
        "method": method     # keyword/semantic/hybrid
    })
    
    # Step 2: 提取本地 ID 引用
    pm_ids = [r["metadata"]["pm_id"] for r in everos_results["memories"]]
    
    # Step 3: 从本地 SQLite 加载完整记录（权威）
    records = [self.evidence.get(pm_id) for pm_id in pm_ids]
    
    # Step 4: 本地过滤（治理层）
    filtered = [r for r in records if self.governance.is_accessible(r)]
    
    # Step 5: 返回 top_k
    return filtered[:top_k]
```

**关键设计**：
- ✅ **EverOS 语义理解**：利用 LLM 理解查询意图
- ✅ **本地权威**：最终数据来自本地 SQLite
- ✅ **治理过滤**：本地检查权限和质量
- ✅ **降级**：EverOS 失败时可回退到本地 FTS5

### 5. LLM 参与的环节

#### 5.1 Recall 时的语义理解
```python
# EverOS 内部（用户不可见）
def recall_semantic(query, memories):
    # 1. LLM 改写查询（扩展同义词）
    expanded_query = llm.expand_query(query)
    
    # 2. 向量检索
    candidates = vector_db.search(expanded_query, top_k=100)
    
    # 3. LLM 重排序（考虑上下文相关性）
    reranked = llm.rerank(query, candidates, top_k=10)
    
    return reranked
```

#### 5.2 Consolidation 时的合并
```python
# evolution.py
def consolidate(self):
    # 1. 获取待合并的 lessons
    pending = self.get_pending_lessons()
    
    # 2. LLM 识别相似 lessons
    clusters = llm.cluster_lessons(pending)
    
    # 3. LLM 合并为单一 lesson
    for cluster in clusters:
        merged = llm.merge_lessons(cluster)
        self.store_consolidated_lesson(merged)
```

#### 5.3 Consult 时的建议生成
```python
def consult(self, target, conditions, intervention, evaluation):
    # 1. 检索相关 evidence
    evidence = self.recall(f"target:{target} intervention:{intervention}")
    
    # 2. LLM 分析并生成建议
    advice = llm.generate_advice(
        target=target,
        conditions=conditions,
        intervention=intervention,
        evaluation=evaluation,
        evidence=evidence  # 提供给 LLM 作为上下文
    )
    
    return advice
```

---

## 对比：不同记忆系统的 LLM 参与程度

| 系统 | 存储决策 | 检索决策 | 内容理解 | 内容生成 |
|------|---------|---------|---------|---------|
| **MemGPT** | LLM 100% | LLM 100% | LLM 100% | LLM 100% |
| **Mem0** | LLM 90% | LLM 80% | LLM 100% | LLM 50% |
| **EverOS** | 规则 100% | LLM 80% | LLM 90% | LLM 30% |
| **Protein Memory** | 规则 100% | 规则 70%<br>LLM 30% | LLM 20% | LLM 10% |

### Protein Memory 的设计选择

```
LLM 参与最少的环节：
├─ 存储：规则驱动（100%确定性）
├─ 检索：主要规则（sequence/structure/text）
├─ 判断：Laya 小模型（非 LLM）
└─ 生成：仅 Dream consolidation

LLM 不参与的关键决策：
❌ 何时存储 evidence（自动触发）
❌ 存储什么内容（固定 schema）
❌ 何时触发 Dream（Laya 判断）
❌ 数据治理决策（规则 + 评分）
```

**原因**：
1. **科学完整性**：不能让 LLM"总结"精确数值
2. **可重现性**：相同输入必须产生相同结果
3. **可审计性**：每条 evidence 可追溯
4. **成本效率**：小模型足够处理大部分判断

---

## EverOS 集成的优势

### 1. 分离关注点（Separation of Concerns）
```
本地 SQLite：
- 权威数据源
- 精确存储
- 不可变记录
- 科学完整性

EverOS 服务：
- 语义理解
- 向量检索
- LLM 提取
- 跨项目搜索
```

### 2. 渐进式增强（Progressive Enhancement）
```
Level 0: 无 EverOS
  ↓
本地 FTS5 + sequence/structure search
  ↓
基础功能可用

Level 1: 有 EverOS
  ↓
+ 语义检索
+ LLM 理解
+ 自动合并
  ↓
增强功能
```

### 3. 数据主权（Data Sovereignty）
```
所有原始数据 → 本地 SQLite（用户控制）
                    ↓
            可选同步到 EverOS（增强功能）
                    ↓
            EverOS 只存引用和向量（不存原始结构）
```

---

## 其他 LLM 记忆系统对比

### MemGPT / Letta（LLM 全权管理）
```python
class MemGPT:
    def chat(self, user_message):
        # LLM 决定一切
        while True:
            response = llm.generate(context + user_message)
            
            # LLM 可能生成工具调用
            if "core_memory_append" in response:
                self.memory.append(response.content)
            elif "archival_memory_insert" in response:
                self.memory.insert(response.content)
            elif "recall" in response:
                results = self.memory.search(response.query)
                context += results
            else:
                return response  # 返回给用户
```

**问题**：
- ❌ LLM 可能忘记存储
- ❌ LLM 可能改写数据
- ❌ 不适合精确科学数据

### Mem0（混合管理，偏 LLM）
```python
class Mem0:
    def add(self, message):
        # LLM 提取"事实"
        facts = llm.extract_facts(message)
        
        # LLM 决定是更新还是新增
        for fact in facts:
            existing = self.search_similar(fact)
            if existing:
                merged = llm.merge(existing, fact)
                self.update(existing.id, merged)
            else:
                self.insert(fact)
```

**优势**：
- ✅ 自动提取结构化信息
- ✅ 去重和合并

**问题**：
- ❌ LLM 提取可能有误
- ❌ "合并"可能丢失细节

---

## 总结：Protein Memory 的设计哲学

### 核心原则
1. **本地优先**：所有原始数据本地存储
2. **规则驱动**：关键决策不依赖 LLM
3. **LLM 辅助**：仅在理解和生成环节使用 LLM
4. **降级能力**：EverOS 不可用时仍可工作

### 与 EverOS 的集成方式
```
Protein Memory (本地)          EverOS (远程)
      ↓                            ↓
Evidence Store (权威)     →   向量化 + 索引
      ↓                            ↓
Governance (治理)         ←   语义检索
      ↓                            ↓
Evolution (进化)          ←   LLM 理解
      ↓
Dream (后台)
      ↓
Skills (应用)
```

### 适用场景
- ✅ 科学研究（需要精确数据）
- ✅ 长期存档（需要数据主权）
- ✅ 离线工作（不依赖云服务）
- ✅ 审计追踪（完整历史记录）

### 不适合场景
- ❌ 纯对话记忆（MemGPT 更合适）
- ❌ 个人知识库（Mem0 更灵活）
- ❌ 实时流式记忆（需要更轻量级方案）

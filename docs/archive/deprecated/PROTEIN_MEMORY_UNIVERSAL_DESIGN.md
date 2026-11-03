# Protein Memory RAG：通用 Coding Agent 适用性分析

## 🎯 场景对比

### 场景 1: OpenDDE Harness（专用系统）
```
特点:
  - 高度集成的设计环境
  - 本地运行，完全控制
  - 可以修改底层代码
  - 长期运行，状态持久

工作流:
  Agent → 直接访问 .proteinmem 文件
       → 读写索引
       → 返回结果
```

### 场景 2: 通用 Coding Agent（Claude、GPT-4、Cursor 等）
```
特点:
  - 无状态调用
  - 通过工具/API 交互
  - 不能直接访问文件系统
  - 每次调用是独立的

工作流:
  Agent → 调用工具 API
       → 工具封装 .proteinmem
       → 返回 JSON 结果
```

---

## 🔍 核心问题

### 问题 1: 通用 Agent 能否使用 .proteinmem？

**答案：可以，但需要工具层包装**

```
┌─────────────────────────────────────────────────────────────┐
│ Coding Agent (Claude/GPT-4/Cursor)                          │
├─────────────────────────────────────────────────────────────┤
│ - 调用工具                                                   │
│ - 获取 JSON 响应                                            │
│ - 无直接文件访问                                            │
└─────────────────────────────────────────────────────────────┘
                           ↓ 工具调用
┌─────────────────────────────────────────────────────────────┐
│ Protein Memory API Server (工具层)                          │
├─────────────────────────────────────────────────────────────┤
│ - REST API / MCP Server                                     │
│ - 处理请求                                                   │
│ - 封装 .proteinmem 操作                                     │
└─────────────────────────────────────────────────────────────┘
                           ↓
┌─────────────────────────────────────────────────────────────┐
│ .proteinmem 文件                                             │
├─────────────────────────────────────────────────────────────┤
│ - 单文件存储                                                 │
│ - 所有索引                                                   │
└─────────────────────────────────────────────────────────────┘
```

---

## 💡 方案调整：分层架构

### Layer 1: 核心存储（.proteinmem）
**保持不变** - 单文件格式的所有优势

```rust
// 仍然是单文件，所有索引
struct ProteinMemFile {
    header: Header,
    sequence_index: SequenceIndex,
    structure_index: StructureIndex,
    vector_index: VectorIndex,
    evidence_graph: EvidenceGraph,
}
```

### Layer 2: 本地库（适用于 OpenDDE Harness）
**保持不变** - 直接文件访问

```python
from protein_memory import ProteinMemory

mem = ProteinMemory("project.proteinmem")
results = mem.search_by_structure("query.pdb")
```

### ⭐ Layer 3: API Server（新增 - 适用于通用 Agent）
**这是关键！**

```python
# protein_memory_server.py

from fastapi import FastAPI, UploadFile, File
from protein_memory import ProteinMemory
import tempfile

app = FastAPI()

# 全局实例（或连接池）
mem = ProteinMemory("project.proteinmem")

@app.post("/search/structure")
async def search_by_structure(
    pdb_file: UploadFile = File(...),
    top_k: int = 10,
):
    """结构相似度搜索"""
    # 1. 保存临时文件
    with tempfile.NamedTemporaryFile(suffix=".pdb") as tmp:
        content = await pdb_file.read()
        tmp.write(content)
        tmp.flush()
        
        # 2. 搜索
        results = mem.search_by_structure(tmp.name, top_k)
    
    # 3. 返回 JSON
    return {
        "results": [
            {
                "case_id": r.case_id,
                "tm_score": r.tm_score,
                "sequence": r.sequence,
                "description": r.description,
            }
            for r in results
        ]
    }

@app.post("/search/sequence")
async def search_by_sequence(
    sequence: str,
    top_k: int = 10,
):
    """序列相似度搜索"""
    results = mem.search_by_sequence(sequence, top_k)
    
    return {
        "results": [
            {
                "case_id": r.case_id,
                "identity": r.identity,
                "alignment": r.alignment,
            }
            for r in results
        ]
    }

@app.post("/search/text")
async def search_by_text(
    query: str,
    top_k: int = 10,
):
    """语义搜索"""
    results = mem.search_by_text(query, top_k)
    
    return {
        "results": [
            {
                "case_id": r.case_id,
                "score": r.score,
                "content": r.content,
            }
            for r in results
        ]
    }

@app.post("/search/multi_modal")
async def multi_modal_search(
    text: str = None,
    sequence: str = None,
    pdb_file: UploadFile = None,
    top_k: int = 10,
):
    """多模态融合搜索"""
    query = {}
    
    if text:
        query["text"] = text
    if sequence:
        query["sequence"] = sequence
    if pdb_file:
        # 处理 PDB 文件
        with tempfile.NamedTemporaryFile(suffix=".pdb") as tmp:
            content = await pdb_file.read()
            tmp.write(content)
            tmp.flush()
            query["structure_path"] = tmp.name
    
    results = mem.search(query, top_k)
    
    return {"results": results}

@app.get("/evidence/{skill_id}")
async def get_evidence(skill_id: str):
    """获取技能的证据链"""
    evidence = mem.get_evidence_for_skill(skill_id)
    
    return {
        "skill_id": skill_id,
        "evidence_level": evidence.level,
        "evidence_refs": [
            {
                "case_id": ref.case_id,
                "edit": ref.edit,
                "outcome": ref.outcome,
                "parent_sequence": ref.parent_sequence,
            }
            for ref in evidence.refs
        ]
    }
```

### ⭐ Layer 4: MCP Server（更标准的工具协议）

```python
# mcp_server.py

from mcp.server import Server
from mcp.types import Tool, TextContent
from protein_memory import ProteinMemory

server = Server("protein-memory")
mem = ProteinMemory("project.proteinmem")

@server.list_tools()
async def list_tools():
    return [
        Tool(
            name="search_protein_structure",
            description="Search for similar protein structures using Foldseek",
            inputSchema={
                "type": "object",
                "properties": {
                    "pdb_content": {
                        "type": "string",
                        "description": "PDB file content"
                    },
                    "top_k": {
                        "type": "integer",
                        "default": 10
                    }
                }
            }
        ),
        Tool(
            name="search_protein_sequence",
            description="Search for similar protein sequences",
            inputSchema={
                "type": "object",
                "properties": {
                    "sequence": {
                        "type": "string",
                        "description": "Amino acid sequence"
                    },
                    "top_k": {
                        "type": "integer",
                        "default": 10
                    }
                }
            }
        ),
        Tool(
            name="search_design_cases",
            description="Search historical design cases by description",
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Search query (e.g., 'improve IL6 binding')"
                    },
                    "top_k": {
                        "type": "integer",
                        "default": 10
                    }
                }
            }
        ),
        Tool(
            name="get_skill_evidence",
            description="Get evidence chain for a specific skill",
            inputSchema={
                "type": "object",
                "properties": {
                    "skill_id": {
                        "type": "string",
                        "description": "Skill identifier"
                    }
                }
            }
        ),
    ]

@server.call_tool()
async def call_tool(name: str, arguments: dict):
    if name == "search_protein_structure":
        # 保存 PDB 到临时文件
        pdb_content = arguments["pdb_content"]
        with tempfile.NamedTemporaryFile(mode='w', suffix=".pdb") as tmp:
            tmp.write(pdb_content)
            tmp.flush()
            
            results = mem.search_by_structure(tmp.name, arguments.get("top_k", 10))
        
        return [
            TextContent(
                type="text",
                text=f"Found {len(results)} similar structures:\n\n" +
                     "\n".join([
                         f"- {r.case_id}: TM-score={r.tm_score:.2f}, {r.description}"
                         for r in results
                     ])
            )
        ]
    
    elif name == "search_protein_sequence":
        results = mem.search_by_sequence(
            arguments["sequence"],
            arguments.get("top_k", 10)
        )
        
        return [
            TextContent(
                type="text",
                text=f"Found {len(results)} similar sequences:\n\n" +
                     "\n".join([
                         f"- {r.case_id}: Identity={r.identity:.0%}, {r.description}"
                         for r in results
                     ])
            )
        ]
    
    elif name == "search_design_cases":
        results = mem.search_by_text(
            arguments["query"],
            arguments.get("top_k", 10)
        )
        
        return [
            TextContent(
                type="text",
                text=f"Found {len(results)} relevant cases:\n\n" +
                     "\n".join([
                         f"- {r.case_id}: {r.description}\n"
                         f"  Edit: {r.edit}, Outcome: {r.outcome}"
                         for r in results
                     ])
            )
        ]
    
    elif name == "get_skill_evidence":
        evidence = mem.get_evidence_for_skill(arguments["skill_id"])
        
        return [
            TextContent(
                type="text",
                text=f"Skill: {arguments['skill_id']}\n"
                     f"Evidence Level: {evidence.level}\n\n"
                     f"Evidence:\n" +
                     "\n".join([
                         f"- Case {ref.case_id}: {ref.edit}\n"
                         f"  Outcome: {ref.outcome}\n"
                         f"  Parent: {ref.parent_sequence[:50]}..."
                         for ref in evidence.refs
                     ])
            )
        ]
```

---

## 🎯 通用 Agent 使用示例

### Claude Desktop（通过 MCP）

```json
// claude_desktop_config.json
{
  "mcpServers": {
    "protein-memory": {
      "command": "python",
      "args": ["path/to/mcp_server.py"],
      "env": {
        "PROTEIN_MEM_PATH": "/path/to/project.proteinmem"
      }
    }
  }
}
```

**Agent 使用**：
```
User: "Find similar structures to this antibody"

Claude: [调用 search_protein_structure 工具]
        Input: { pdb_content: "ATOM  1  N  ...", top_k: 10 }

        Output: Found 10 similar structures:
                - case_003: TM-score=0.89, IL6 binder with D102F mutation
                - case_007: TM-score=0.87, TNFα binder with similar CDR3
                ...

Claude: "I found 10 structurally similar cases. The most similar 
         (TM-score=0.89) is case_003, which used a D102F mutation
         to improve IL6 binding. Would you like me to analyze the
         mutations used in these cases?"
```

### Cursor（通过 REST API）

```typescript
// cursor 配置
{
  "tools": [
    {
      "name": "protein_memory_search",
      "baseUrl": "http://localhost:8000",
      "endpoints": {
        "searchStructure": "/search/structure",
        "searchSequence": "/search/sequence",
        "searchText": "/search/text"
      }
    }
  ]
}
```

### GPT-4 + Function Calling

```python
tools = [
    {
        "type": "function",
        "function": {
            "name": "search_protein_structure",
            "description": "Search for similar protein structures",
            "parameters": {
                "type": "object",
                "properties": {
                    "pdb_content": {"type": "string"},
                    "top_k": {"type": "integer"}
                },
                "required": ["pdb_content"]
            }
        }
    }
]

response = client.chat.completions.create(
    model="gpt-4",
    messages=[{"role": "user", "content": "Find similar antibodies"}],
    tools=tools
)

if response.choices[0].message.tool_calls:
    # 调用 Protein Memory API
    result = call_protein_memory_api(...)
```

---

## 📊 架构对比

### 原始设计（只考虑 OpenDDE）
```
┌────────────────┐
│ OpenDDE Agent  │
└────────┬───────┘
         │ 直接文件访问
         ↓
┌────────────────┐
│ .proteinmem    │
└────────────────┘
```

**问题**：
- ❌ 通用 Agent 无法使用
- ❌ 需要本地文件访问权限
- ❌ 无法远程调用

### 调整后设计（通用架构）
```
┌─────────────┐  ┌─────────────┐  ┌─────────────┐
│ OpenDDE     │  │ Claude      │  │ GPT-4       │
│ Agent       │  │ Desktop     │  │ + Tools     │
└──────┬──────┘  └──────┬──────┘  └──────┬──────┘
       │                │                │
       │ 本地           │ MCP            │ REST API
       ↓                ↓                ↓
┌──────────────────────────────────────────────┐
│ 统一接口层                                    │
│ - 本地库 (Python/Rust)                       │
│ - MCP Server                                 │
│ - REST API Server                            │
└──────────────────┬───────────────────────────┘
                   │
                   ↓
         ┌─────────────────┐
         │ .proteinmem     │
         │ (核心存储)       │
         └─────────────────┘
```

**优势**：
- ✅ OpenDDE：直接文件访问（最快）
- ✅ Claude Desktop：MCP 工具
- ✅ 通用 Agent：REST API
- ✅ 单一数据源（.proteinmem）

---

## 🔧 实施方案调整

### 原 Phase 1-3 保持不变
- Week 1-3：实现 .proteinmem 核心

### 新增 Phase 4：工具层（Week 4）

#### Day 22-23: REST API Server
```python
# 使用 FastAPI
# 10-15 个端点
# 支持文件上传、JSON 查询
# ~500 行代码
```

#### Day 24-25: MCP Server
```python
# 使用 MCP SDK
# 4-6 个工具
# 与 Claude Desktop 集成
# ~300 行代码
```

#### Day 26-27: 文档和示例
```markdown
# 为每种 Agent 提供示例
- OpenDDE Harness
- Claude Desktop
- Cursor
- Custom GPT
```

#### Day 28: 部署和测试
```bash
# Docker 镜像
# 一键启动脚本
# 健康检查
```

**总工作量**：3 周 → 4 周

---

## 💡 关键设计决策

### 决策 1: 单文件 vs 数据库？

**保持单文件！**

理由：
- ✅ 即使通过 API，单文件更易部署
- ✅ 备份简单（复制一个文件）
- ✅ 版本控制友好
- ✅ 无需数据库运维

API Server 只是"代理"，真正的数据仍在 .proteinmem

### 决策 2: 同步 vs 异步 API？

**异步 API（FastAPI）**

理由：
- ✅ 结构搜索可能耗时（Foldseek）
- ✅ 支持并发请求
- ✅ 更好的性能

```python
@app.post("/search/structure")
async def search_by_structure(...):
    # 异步处理
    results = await asyncio.to_thread(
        mem.search_by_structure,
        pdb_path,
        top_k
    )
    return results
```

### 决策 3: 状态管理？

**无状态 API**

每个请求独立：
- ✅ 易于扩展（多实例）
- ✅ 无需 session 管理
- ✅ 符合 RESTful 原则

但保留选项：
- 可选的缓存层（Redis）
- 可选的结果缓存

---

## 🎯 适用性评估

### OpenDDE Harness ✅✅✅
- 直接文件访问
- 最高性能
- 完全控制

### Claude Desktop ✅✅✅
- MCP 工具集成
- 原生体验
- 上下文管理

### Cursor ✅✅
- REST API 调用
- 异步处理
- 需要网络

### GPT-4 + Function Calling ✅✅
- 标准 Function 接口
- JSON 响应
- 需要网络

### Custom Coding Agents ✅✅
- 标准 HTTP API
- 易于集成
- 语言无关

---

## 📋 更新后的交付清单

### Week 1-3: 核心实现（同之前）
- .proteinmem 文件格式
- 序列索引
- 结构索引
- 证据图

### Week 4: 工具层（新增）
- REST API Server (~500 行)
- MCP Server (~300 行)
- 客户端示例 (~200 行)
- 部署文档

### 总计
- 代码：~6000 行（+1000 行工具层）
- 时间：4 周（+1 周工具层）
- 适用性：通用 ✅

---

## 🚀 部署示例

### 本地开发
```bash
# 启动 API Server
python protein_memory_server.py

# 启动 MCP Server
python mcp_server.py
```

### Docker 部署
```dockerfile
FROM python:3.11

COPY . /app
WORKDIR /app

RUN pip install protein-memory fastapi uvicorn

CMD ["uvicorn", "protein_memory_server:app", "--host", "0.0.0.0"]
```

### 一键启动
```bash
docker run -p 8000:8000 -v ./data:/data protein-memory
```

---

## ✅ 最终结论

### 原设计的问题
- ❌ 只适用于本地文件访问场景
- ❌ 通用 Agent 无法使用

### 调整后的优势
- ✅ 保留单文件的所有优势
- ✅ 添加工具层，支持远程调用
- ✅ 适用于任何 Coding Agent
- ✅ 部署灵活（本地/远程）

### 工作量增加
- 原计划：3 周
- 调整后：4 周（+1 周工具层）
- 增加：~20%

### 价值增加
- 原价值：OpenDDE 专用
- 调整后：**通用蛋白质设计记忆系统**
- 增加：**10x 适用场景**

---

## 💬 总结

**调整后的方案**：
1. ✅ 核心仍是单文件 .proteinmem
2. ✅ 添加 API/MCP 工具层
3. ✅ 适用于所有 Coding Agent
4. ✅ 部署灵活
5. ✅ 只增加 1 周工作量

**这是一个更通用、更有价值的方案！** 🎉

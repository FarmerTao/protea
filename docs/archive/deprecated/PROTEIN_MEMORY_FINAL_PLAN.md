# Protein Memory 实施方案：核心 + 插件架构

## 🎯 设计理念

**核心原则**：先做核心，插件后续按需适配

```
┌─────────────────────────────────────────────────────────────┐
│ 核心实现（Phase 1-3，3 周）                                  │
├─────────────────────────────────────────────────────────────┤
│ .proteinmem 文件格式                                         │
│ - 序列索引 (k-mer)                                          │
│ - 结构索引 (Foldseek 3Di)                                   │
│ - 向量索引 (HNSW)                                           │
│ - 证据图                                                     │
│                                                              │
│ Python/Rust 本地库                                           │
│ - 直接文件访问                                               │
│ - 高性能 API                                                │
└─────────────────────────────────────────────────────────────┘
                          ↑
                          │ 原生接入
                          │
              ┌───────────────────────┐
              │ OpenDDE Harness       │
              │ - 直接调用本地库       │
              │ - 最高性能             │
              └───────────────────────┘

┌─────────────────────────────────────────────────────────────┐
│ 插件层（后续按需实现）                                        │
├─────────────────────────────────────────────────────────────┤
│ Claude Code Plugin                                           │
│ - MCP Server                                                 │
│ - 工具定义                                                   │
│                                                              │
│ Cursor Plugin                                                │
│ - REST API Wrapper                                           │
│                                                              │
│ GPT-4 Plugin                                                 │
│ - Function Calling Adapter                                   │
└─────────────────────────────────────────────────────────────┘
```

---

## 📋 实施计划

### Phase 1-3: 核心实现（3 周）

**目标**：完成 .proteinmem 核心功能，OpenDDE Harness 可直接使用

#### Week 1: 序列索引
- Day 1-2: k-mer Hash Table
- Day 3-5: 文件格式集成

#### Week 2: 结构索引
- Day 6-8: Foldseek 3Di 提取
- Day 9-10: 3Di 序列索引
- Day 11-12: TM-score 计算（可选）

#### Week 3: 证据图 + 集成
- Day 13-14: 证据图存储
- Day 15-17: 系统集成与优化
- Day 18-19: OpenDDE 集成
- Day 20-21: 测试、文档

**交付物**：
- ✅ `.proteinmem` 核心库
- ✅ Python API
- ✅ OpenDDE Harness 集成
- ✅ 文档和测试

---

### Phase 4+: 插件生态（按需实现）

每个插件都是**独立项目**，不阻塞核心开发

#### Plugin 1: Claude Code (MCP)

**工作量**：1-2 天

**文件结构**：
```
plugins/claude-code/
├─ mcp_server.py          # MCP Server 实现
├─ tools.json             # 工具定义
├─ README.md              # 使用说明
└─ tests/
```

**实现**：
```python
# plugins/claude-code/mcp_server.py

from mcp.server import Server
from protein_memory import ProteinMemory

server = Server("protein-memory")
mem = ProteinMemory.open("project.proteinmem")

@server.list_tools()
async def list_tools():
    return [
        {
            "name": "search_protein_structure",
            "description": "Search for similar protein structures using structural alignment",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "pdb_content": {
                        "type": "string",
                        "description": "PDB file content as string"
                    },
                    "top_k": {
                        "type": "integer",
                        "description": "Number of results to return",
                        "default": 10
                    }
                },
                "required": ["pdb_content"]
            }
        },
        {
            "name": "search_protein_sequence",
            "description": "Search for similar protein sequences",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "sequence": {
                        "type": "string",
                        "description": "Amino acid sequence (e.g., EVQLVESGG...)"
                    },
                    "top_k": {"type": "integer", "default": 10}
                },
                "required": ["sequence"]
            }
        },
        {
            "name": "search_design_cases",
            "description": "Search historical protein design cases by description",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Natural language query (e.g., 'improve IL6 binding affinity')"
                    },
                    "top_k": {"type": "integer", "default": 10}
                },
                "required": ["query"]
            }
        },
        {
            "name": "get_skill_with_evidence",
            "description": "Get a skill with its complete evidence chain for validation",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "skill_id": {
                        "type": "string",
                        "description": "Skill identifier"
                    }
                },
                "required": ["skill_id"]
            }
        }
    ]

@server.call_tool()
async def call_tool(name: str, arguments: dict):
    if name == "search_protein_structure":
        # 将 PDB 内容写入临时文件
        import tempfile
        with tempfile.NamedTemporaryFile(mode='w', suffix='.pdb', delete=False) as f:
            f.write(arguments["pdb_content"])
            pdb_path = f.name
        
        try:
            results = mem.search_by_structure(pdb_path, arguments.get("top_k", 10))
            
            # 格式化输出
            output = f"Found {len(results)} structurally similar cases:\n\n"
            for r in results:
                output += f"**{r.case_id}** (TM-score: {r.tm_score:.2f})\n"
                output += f"- Description: {r.description}\n"
                output += f"- Sequence: {r.sequence[:50]}...\n"
                output += f"- Mutations: {r.mutations}\n\n"
            
            return [{"type": "text", "text": output}]
        finally:
            import os
            os.unlink(pdb_path)
    
    elif name == "search_protein_sequence":
        results = mem.search_by_sequence(
            arguments["sequence"],
            arguments.get("top_k", 10)
        )
        
        output = f"Found {len(results)} similar sequences:\n\n"
        for r in results:
            output += f"**{r.case_id}** (Identity: {r.identity:.0%})\n"
            output += f"- Sequence: {r.sequence}\n"
            output += f"- Alignment score: {r.alignment_score}\n\n"
        
        return [{"type": "text", "text": output}]
    
    elif name == "search_design_cases":
        results = mem.search_by_text(
            arguments["query"],
            arguments.get("top_k", 10)
        )
        
        output = f"Found {len(results)} relevant design cases:\n\n"
        for r in results:
            output += f"**{r.case_id}**\n"
            output += f"- Goal: {r.goal}\n"
            output += f"- Approach: {r.approach}\n"
            output += f"- Outcome: {r.outcome}\n"
            output += f"- Key mutations: {r.mutations}\n\n"
        
        return [{"type": "text", "text": output}]
    
    elif name == "get_skill_with_evidence":
        skill = mem.get_skill(arguments["skill_id"])
        
        output = f"# Skill: {skill.name}\n\n"
        output += f"**Description**: {skill.description}\n\n"
        output += f"**Evidence Level**: {skill.evidence_level}\n\n"
        output += f"## Evidence Chain\n\n"
        
        for i, evidence in enumerate(skill.evidence_refs, 1):
            output += f"{i}. **Case {evidence.case_id}**\n"
            output += f"   - Kind: {evidence.kind}\n"
            output += f"   - Edit: {evidence.edit}\n"
            output += f"   - Parent: {evidence.parent_sequence[:50]}...\n"
            output += f"   - Outcome: {evidence.outcome}\n\n"
        
        return [{"type": "text", "text": output}]

if __name__ == "__main__":
    import asyncio
    from mcp.server.stdio import stdio_server
    
    async def main():
        async with stdio_server() as (read_stream, write_stream):
            await server.run(
                read_stream,
                write_stream,
                server.create_initialization_options()
            )
    
    asyncio.run(main())
```

**配置**（用户侧）：
```json
// ~/.config/claude/config.json
{
  "mcpServers": {
    "protein-memory": {
      "command": "python",
      "args": ["/path/to/plugins/claude-code/mcp_server.py"],
      "env": {
        "PROTEIN_MEM_PATH": "/path/to/project.proteinmem"
      }
    }
  }
}
```

**交付物**：
- `mcp_server.py` (~200 行)
- `README.md` (安装和使用说明)
- 测试脚本

---

#### Plugin 2: Cursor

**工作量**：1-2 天

**文件结构**：
```
plugins/cursor/
├─ api_server.py          # 轻量级 REST API
├─ cursor_config.json     # Cursor 配置模板
├─ README.md
└─ tests/
```

**实现**：
```python
# plugins/cursor/api_server.py

from fastapi import FastAPI, UploadFile, File
from protein_memory import ProteinMemory
import tempfile
import os

app = FastAPI(title="Protein Memory API for Cursor")

# 从环境变量读取
mem = ProteinMemory.open(os.getenv("PROTEIN_MEM_PATH", "project.proteinmem"))

@app.post("/search/structure")
async def search_structure(
    pdb_file: UploadFile = File(...),
    top_k: int = 10
):
    """Search by protein structure"""
    with tempfile.NamedTemporaryFile(suffix='.pdb', delete=False) as tmp:
        content = await pdb_file.read()
        tmp.write(content)
        tmp.flush()
        
        try:
            results = mem.search_by_structure(tmp.name, top_k)
            return {
                "success": True,
                "count": len(results),
                "results": [
                    {
                        "case_id": r.case_id,
                        "tm_score": r.tm_score,
                        "description": r.description,
                        "sequence": r.sequence,
                        "mutations": r.mutations,
                    }
                    for r in results
                ]
            }
        finally:
            os.unlink(tmp.name)

@app.get("/search/sequence/{sequence}")
async def search_sequence(sequence: str, top_k: int = 10):
    """Search by amino acid sequence"""
    results = mem.search_by_sequence(sequence, top_k)
    return {
        "success": True,
        "count": len(results),
        "results": [
            {
                "case_id": r.case_id,
                "identity": r.identity,
                "alignment_score": r.alignment_score,
            }
            for r in results
        ]
    }

@app.get("/search/text")
async def search_text(q: str, top_k: int = 10):
    """Search by natural language query"""
    results = mem.search_by_text(q, top_k)
    return {
        "success": True,
        "count": len(results),
        "results": [r.to_dict() for r in results]
    }

@app.get("/health")
async def health():
    return {"status": "ok", "protein_mem": mem.path}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8765)
```

**Cursor 配置**：
```json
// plugins/cursor/cursor_config.json
{
  "apiEndpoints": {
    "proteinMemory": {
      "baseUrl": "http://127.0.0.1:8765",
      "methods": {
        "searchStructure": {
          "method": "POST",
          "path": "/search/structure",
          "description": "Search for similar protein structures"
        },
        "searchSequence": {
          "method": "GET",
          "path": "/search/sequence/{sequence}",
          "description": "Search for similar sequences"
        },
        "searchText": {
          "method": "GET",
          "path": "/search/text",
          "description": "Search design cases by description"
        }
      }
    }
  }
}
```

**交付物**：
- `api_server.py` (~150 行)
- 配置模板
- README

---

#### Plugin 3: GPT-4 Function Calling

**工作量**：半天

**文件结构**：
```
plugins/gpt4/
├─ function_definitions.json    # Function 定义
├─ adapter.py                   # Python 适配器
└─ README.md
```

**实现**：
```python
# plugins/gpt4/adapter.py

from protein_memory import ProteinMemory
import json

class GPT4ProteinMemoryAdapter:
    """Adapter for GPT-4 Function Calling"""
    
    def __init__(self, mem_path):
        self.mem = ProteinMemory.open(mem_path)
    
    @staticmethod
    def get_function_definitions():
        """Return OpenAI function definitions"""
        return [
            {
                "name": "search_protein_structure",
                "description": "Search for structurally similar proteins",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "pdb_content": {"type": "string"},
                        "top_k": {"type": "integer", "default": 10}
                    },
                    "required": ["pdb_content"]
                }
            },
            # ... 其他 functions
        ]
    
    def call_function(self, function_name, arguments):
        """Execute function and return JSON result"""
        if function_name == "search_protein_structure":
            # 处理并返回
            results = self.mem.search_by_structure(...)
            return json.dumps({
                "results": [r.to_dict() for r in results]
            })
        # ... 其他处理

# 使用示例
adapter = GPT4ProteinMemoryAdapter("project.proteinmem")

response = openai.ChatCompletion.create(
    model="gpt-4",
    messages=[...],
    functions=adapter.get_function_definitions(),
)

if response.choices[0].message.function_call:
    result = adapter.call_function(
        response.choices[0].message.function_call.name,
        json.loads(response.choices[0].message.function_call.arguments)
    )
```

---

## 📊 优先级和时间表

### 立即开始（必需）
- **Phase 1-3**：核心实现（3 周）
  - 交付：.proteinmem + Python 库
  - OpenDDE Harness 可直接使用

### 按需实现（可选）

| 插件 | 工作量 | 优先级 | 何时做 |
|------|--------|--------|--------|
| Claude Code | 1-2 天 | 高 | 有需求时 |
| Cursor | 1-2 天 | 中 | 有需求时 |
| GPT-4 | 0.5 天 | 低 | 有需求时 |

**决策原则**：
- 有用户需要某个插件 → 花 1-2 天做
- 没人用 → 不做
- 避免过度工程

---

## 🎯 核心 API 设计（为插件准备）

### Python 库 API（核心）

```python
from protein_memory import ProteinMemory

# 打开
mem = ProteinMemory.open("project.proteinmem")

# 基本搜索
results = mem.search_by_structure("query.pdb", top_k=10)
results = mem.search_by_sequence("EVQLV...", top_k=10)
results = mem.search_by_text("improve IL6 binding", top_k=10)

# 多模态搜索
results = mem.search({
    "structure": "query.pdb",
    "sequence": "EVQLV...",
    "text": "improve binding",
}, top_k=10, fusion="rrf")

# 证据链
skill = mem.get_skill("skill_001")
evidence = skill.evidence_refs
for ref in evidence:
    print(f"{ref.case_id}: {ref.edit} → {ref.outcome}")

# 添加案例
mem.add_case({
    "sequence": "EVQLV...",
    "structure_path": "protein.pdb",
    "description": "IL6 binder with improved affinity",
    "mutations": [{"position": 102, "from": "D", "to": "F"}],
})

# 批量操作
mem.add_cases_batch([case1, case2, case3])
```

**设计原则**：
- ✅ 简单直观
- ✅ 易于包装成工具
- ✅ 返回 Python 对象（插件可转 JSON）

---

## 📋 核心交付清单

### Week 1-3: 必需交付
1. ✅ `.proteinmem` 文件格式
2. ✅ 序列索引（k-mer）
3. ✅ 结构索引（Foldseek 3Di）
4. ✅ 向量索引（复用 Memvid）
5. ✅ 证据图
6. ✅ Python 库 API
7. ✅ OpenDDE Harness 集成
8. ✅ 单元测试
9. ✅ 性能基准测试
10. ✅ 核心文档

### 后续按需交付（每个 1-2 天）
- 🔲 Claude Code 插件
- 🔲 Cursor 插件
- 🔲 GPT-4 适配器
- 🔲 自定义 Agent 模板

---

## 💡 为什么这样设计？

### 优势 1: 聚焦核心
- ✅ 3 周完成核心功能
- ✅ OpenDDE 立即可用
- ✅ 不被插件开发拖延

### 优势 2: 灵活扩展
- ✅ 插件独立维护
- ✅ 按需实现
- ✅ 社区可贡献

### 优势 3: 避免过度工程
- ✅ 不提前做没人用的功能
- ✅ 实际需求驱动开发
- ✅ 快速迭代

### 优势 4: 清晰边界
```
核心库职责:
  - 数据存储
  - 索引和检索
  - 核心算法

插件职责:
  - 协议适配
  - 工具包装
  - 特定 Agent 集成
```

---

## 🚀 实施路线图

### 阶段 1: 核心（立即开始）
```
Week 1-3: 实现 .proteinmem 核心
  ↓
交付: Python 库 + OpenDDE 集成
  ↓
状态: OpenDDE 可用 ✅
```

### 阶段 2: 插件生态（按需）
```
有人需要 Claude Code?
  ↓ Yes
花 1-2 天做 MCP 插件
  ↓
交付: Claude Code 可用 ✅

有人需要 Cursor?
  ↓ Yes
花 1-2 天做 REST 插件
  ↓
交付: Cursor 可用 ✅
```

---

## ✅ 最终方案总结

### 核心（3 周）
- ✅ .proteinmem 单文件格式
- ✅ 序列 + 结构 + 向量 + 图
- ✅ Python 库
- ✅ OpenDDE Harness 原生集成

### 插件（按需，每个 1-2 天）
- 🔲 Claude Code（MCP）
- 🔲 Cursor（REST API）
- 🔲 GPT-4（Function Calling）
- 🔲 其他...

### 优势
- ✅ 核心聚焦，快速交付
- ✅ 插件独立，按需实现
- ✅ 避免过度工程
- ✅ 社区友好

**这是一个更合理、更可持续的方案！** 🎯

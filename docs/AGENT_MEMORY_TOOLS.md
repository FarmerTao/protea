# Agent-directed memory access

External MCP now uses the [EverOS-shaped interface](MCP_INTERFACE.md): user memory
and agent experience have separate operations, with a session write/forget lifecycle.
Use `recall_agent_experience(task, context={"protein": ...})` and then
`get_memory(owner="agent", memory_id=..., version=...)` for protein evidence.

## OpenDDE design integration

The development Harness retains `protein_search_history` and `protein_get_evidence`
in its native agent tool loop. These are distinct from the redesigned external MCP API. This is a direct backend adapter, not an MCP transport connection.
It automatically shows a short capability description, not retrieved cases. The
model decides whether to search, writes the question, and reads relevant results.
The runner binds parent sequence/interface and experiment scope. No-memory runs
receive neither tools nor evidence.

The native adapter returns 500-character previews, and details in pages of up to
6,000 characters (`offset` / `next_offset`). It only reads IDs retrieved during the
current cycle. Its search query budget is 2,000 characters; at most two searches
and four detail reads per cycle, including proposal repair sessions. This is an
agent-context budget; it does not change the server's 16,000-character limit.
Only actually read advisory skills can be reported as applied; Router and parent
selection constraints remain in force. Failed reads/searches are not evidence of
absence. No extra query-planning model call is added.

Running frozen experiments are unaffected. New experiments must freeze this
Harness and Protea version explicitly; improvements in retrieval quality remain
to be measured.

Design references:
- https://github.com/EverMind-AI/EverOS/blob/main/docs/api.md (search/get separation)
- https://marketplace.visualstudio.com/items?itemName=MemlinAI.memlin-vscode (thin bootstrap and MCP tools)

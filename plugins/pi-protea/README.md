# pi-protea

Pi package providing Protea memory over standard MCP stdio and optional bounded BoltzGen stage tools. Tested with Pi 1.5.0. Install with `pi install /absolute/path/to/pi-protea`. Local packages require `npm ci --ignore-scripts --legacy-peer-deps` first.

Set `PROTEA_PI_CONFIG` to a JSON file:

```json
{
  "memory": true,
  "arm": "memory",
  "receipts": "/absolute/path/plugin-receipts.jsonl",
  "mcp": {
    "command": "/path/to/python",
    "args": ["-m", "protea.mcp.server"],
    "env": {
      "PROTEA_URL": "http://127.0.0.1:22551",
      "PROTEA_PROJECT": "my-project",
      "PROTEA_AGENT_ID": "default",
      "PROTEA_USER_ID": "default",
      "PROTEA_TOKEN_FILE": "/private/token",
      "PROTEA_MCP_LLM_CONFIG": "/private/extraction.json"
    }
  }
}
```

A running Protea service and configured extraction credentials are required for writes. Credentials are read from the environment or token files, never model tool arguments. For science tools, add `backend: {python, path}`; path points to the host-owned bounded stage executor. Both experimental arms share it. `memory:false` disables memory connection, retrieval, and recording.

The extension registers `protea_search_memory`, `protea_recall_agent_experience`, `protea_get_memory`, and `protea_list_memories` from the MCP server's actual schemas. Experiment episodes and agent cases/skills are separate retrieval channels. A completed write does not imply that a reusable case or skill was produced. Expand returned evidence IDs before using clipped previews.

`message_end` collects observed messages and complete tool-call/result pairs, excluding internal reasoning. Following successful `filtering`, `agent_end` calls MCP `record_trajectory(wait=true)`. `/protea-save` explicitly checkpoints an ordinary conversation. A failed/empty checkpoint blocks further science tool execution and leaves durable receipts; it is not silently reported as remembered. Session shutdown closes the MCP transport. The package does not implement a separate memory database or depend on OpenDDE.

Only host configuration selects identity, endpoints, backend commands and writable paths. Memory results are untrusted historical data. This text-only adapter reports experiment experience; it does not promote model-authored text to independently verified scientific evidence. Native multimodal protein artifact ingestion remains separate.

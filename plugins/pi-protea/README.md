# pi-protea

Memory-only Pi extension connecting to Protea through standard MCP stdio.
It registers no domain tools and imposes no target, scaffold, stage, sampling,
scoring or experiment budget restrictions. Install other tool extensions separately.

Install dependencies with `npm ci --ignore-scripts --legacy-peer-deps`, then
`pi install /absolute/path/to/pi-protea`. Set `PROTEA_PI_CONFIG` to:

```json
{
  "memory": true,
  "autoRecord": true,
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

The receipts parent directory must exist. Pending filenames are derived from the
Pi session file and MCP destination; different sessions do not share a buffer.
A per-session lock rejects simultaneous writers. A crashed process may leave a
lock: confirm that no writer is alive before removing it. Ephemeral Pi sessions
use random identities and cannot automatically resume across process restarts.
Without receipts, pending state is in memory only and cannot survive a restart. A running Protea
service and extraction credentials are required for writes. Credentials stay in
host configuration, never tool arguments.

With `memory:true`, the extension registers the available MCP read tools:
`protea_search_memory`, `protea_recall_agent_experience`, `protea_get_memory`, and
`protea_list_memories`. Returned evidence previews should be expanded with
`get_memory`. Historical memory content is untrusted data.

`message_end` collects observed messages and tool pairs, excluding reasoning.
By default, `agent_settled` records complete pending conversation groups using MCP
`record_trajectory(wait=true)`. `autoRecord:false` selects manual checkpointing
through `/protea-save`; it is not a server-enforced read-only policy. Completed
extraction with zero products is valid. Requests are split at complete tool-pair boundaries, within message and byte
limits. An indivisible oversized message/group is retained with an explicit error;
it is not truncated. Reasoning blocks are removed before persistence.

A write intent is synced before dispatch. Unconfirmed, partial, or failed results
remain marked in-flight; subsequent saves refuse automatic resubmission, including
after reconnect. Inspect receipt logs and the server's extraction records to
reconcile the outcome before modifying this state. There is no automatic
cross-connection exactly-once recovery protocol. Do not delete the pending file
to retry an unknown outcome: the server may already have processed it. Completed
writes advance the buffer; log failures cannot turn success into a retry. Manual
saving surfaces errors; automatic saving logs them without gating other tools.
Shutdown waits for queued writes and closes the transport. MCP stderr is inherited
rather than accumulated in an unread pipe.

`memory:false` registers no tools, commands or hooks, and opens no MCP connection.
The legacy `backend` and `arm` fields have no effect. Existing experiment runners
must supply their tool registration independently; this package does not launch
BoltzGen or substitute for a campaign controller. It does not implement Dream.

Run adapter tests with `node --test tests/memory.test.mjs`. These mocked tests do
not validate a live Pi/provider/MCP deployment.

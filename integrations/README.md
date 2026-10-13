# 接入现有 Agent

所有客户端使用相同 app_id/project_id/agent_id 才能共享同一份记忆。
身份由宿主配置，不交给模型选择。不同 project 保持隔离；这些字段不是授权凭证，
对外服务沿用 EverOS 的认证/权限策略，不要把未鉴权的端点直接暴露公网。

## Codex / 支持 MCP 的客户端

在**客户端机器**安装本项目的 MCP extra，服务端负责 ESM、Foldseek、Jev 和数据库：

```bash
python -m pip install '/path/to/protein_memory[mcp]'
codex mcp add protein_memory \
  --env PROTEIN_MEMORY_BACKEND=native \
  --env PROTEIN_MEMORY_EVEROS_URL=http://127.0.0.1:18792 \
  -- /absolute/path/to/client-venv/bin/python -m protein_memory \
     --scope my-project --app-id protein-design --agent-id design-agent mcp
```

也可合并 `codex/config.toml.example`；command 必须是客户端可执行的绝对路径。
CLI 参数根据本机 `codex mcp add --help` 核对。示例端口不代表当前已有部署。
远程服务器可通过已有安全连接/SSH 隧道访问。MCP 的 stdio 只输出协议消息，
无需客户端访问服务器 SQLite。接入后先调用 memory_status 检查可用性。

## 任意开源 Agent：Python / function tools

```python
from protein_memory import AgentTools, RemoteMemoryStore
memory = RemoteMemoryStore(base_url="http://127.0.0.1:18792",
    scope="my-project", app_id="protein-design", agent_id="design-agent")
tools = AgentTools(memory)
# 交给宿主的工具注册表：
definitions = tools.definitions()
# 模型返回 tool_name + 已解析的 arguments：
result = await tools.acall("memory_consult", {
    "target": "T", "conditions": {"binding_mode": "A"},
    "intervention": "adjust_loop", "evaluation": evaluation,
})
```

evaluation 的完整 schema 见 `../docs/EVOLUTION.md`。
`AgentTools` 的 manage/evolve 使用 `{action, data}`，与 MCP 一致；
直接 Python/CLI/HTTP 调用则使用展开字段，例如 `evolve(action="observe", run_id=...)`。
异步框架使用 acall，避免同步网络请求阻塞事件循环。完整示例在 `generic/agent_loop.py`。

## HTTP / 其他语言

```http
GET /api/v2/memory/protein/capabilities
POST /api/v2/memory/protein/consult
Content-Type: application/json
Authorization: Bearer <EverOS token when configured>

{
  "app_id": "protein-design", "project_id": "my-project", "agent_id": "design-agent",
  "payload": {"target": "T", "conditions": {}, "intervention": "adjust_loop", "evaluation": {}}
}
```

示例空 evaluation 仅用于表示没有匹配协议的咨询，不可用于 observe。
capabilities 返回 api_version=1.0、12 个操作及 function-tool schemas；HTTP payload 使用展开字段。
MCP 客户端也可读取 `protein-memory://contract`，获取 evolve 各 action 的完整输入 schema。
成功包为 `{"data": ...}`，错误用非 2xx 状态；客户端不得把错误当空记忆。
不要无条件重试变更操作。observe 的相同 run_id 可幂等重放；不确定时先查记录及审计。

## Pi / OpenDDE Harness

- Pi：加载 `pi/protein-memory.ts`，设置 PROTEIN_MEMORY_PYTHON、PROTEIN_MEMORY_SCOPE、
  PROTEIN_MEMORY_EVEROS_URL、PROTEIN_MEMORY_APP_ID、PROTEIN_MEMORY_AGENT_ID。12 个操作齐全，通过 JSON stdin 调用 CLI，不拼接 shell。
- Harness：使用 `harness/opendde-harness-plugin.toml` 注册已有 Backend。
  新增显式 observe/consult 方法；feedback 只接受
  `schema=protein_memory_feedback_v1` 与 consult_id/run_id/decisions。
  普通 tool-selection 信号不会变成科学验证。

## 宿主应调用的四个时机

| 时机 | 接口 |
|---|---|
| 设计前 | memory_consult；需要相似案例时 memory_recall |
| 工具评估完成 | memory_evolve(observe)，保存真实结果 |
| 执行建议后 | memory_evolve(feedback)；独立技能试验再 validate |
| 压缩/恢复上下文 | memory_checkpoint / memory_context |

结构路径是**服务器文件路径**，当前没有上传 API；先把文件放入允许的 artifact roots。
导出 skill 时不直接改写宿主文件。宿主保存 SKILL.md 后，每次使用前检查 memory_get 的有效状态。
JeV 没配置时返回明确 fallback，不能宣传成已进行模型判断。

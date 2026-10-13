"""Framework-neutral recipe: your agent owns the model and tool execution loop."""
import os
from protein_memory import AgentTools, RemoteMemoryStore


def build_tools():
    store = RemoteMemoryStore(
        base_url=os.environ["PROTEIN_MEMORY_EVEROS_URL"],
        scope=os.environ["PROTEIN_MEMORY_SCOPE"],
        app_id=os.getenv("PROTEIN_MEMORY_APP_ID", "protein-design"),
        agent_id=os.getenv("PROTEIN_MEMORY_AGENT_ID", "design-agent"),
        api_key=os.getenv("PROTEIN_MEMORY_EVEROS_API_KEY"),
    )
    return AgentTools(store)


# registry = build_tools()
# Pass registry.definitions() to an OpenAI-style tool registry.
# Decode the model's JSON arguments, then:
# result = await registry.acall(tool_name, arguments)
# Return the result to the model using your framework's tool-result message format.
# Never let model-generated arguments choose app_id/project_id/agent_id.

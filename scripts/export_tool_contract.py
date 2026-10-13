"""Print the versioned framework-neutral tool contract without a running server."""
import json

from protein_memory.agent_tools import API_VERSION, tool_definitions

print(json.dumps({"api_version": API_VERSION, "tools": tool_definitions()}, ensure_ascii=False, indent=2))

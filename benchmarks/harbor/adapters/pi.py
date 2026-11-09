"""Harbor's native Pi agent with a pinned, preinstalled runtime."""
import json
from pathlib import Path
from harbor.agents.installed.pi import Pi

ROOT = Path(__file__).resolve().parents[1]

class PreinstalledPi(Pi):
    async def install(self, environment):
        result = await self.exec_as_agent(environment, command='pi --version')
        if result.return_code != 0 or result.stdout.strip() != '0.85.1':
            raise RuntimeError('Expected preinstalled Pi 0.85.1')
        if self.mcp_servers:
            result = await self.exec_as_agent(environment, command='test -f /tmp/harbor-pi-mcp-adapter/node_modules/pi-mcp-adapter/index.ts')
            if result.return_code != 0:
                raise RuntimeError('Pinned Pi MCP adapter not provisioned')

    def get_version_command(self):
        return 'pi --version'

    async def run(self, instruction, environment, context):
        if (ROOT / 'LAUNCH_DISABLED').exists():
            raise RuntimeError('Scientific launch blocked: preparation is incomplete')
        readiness = json.loads((ROOT / 'readiness.json').read_text())
        if readiness.get('status') != 'passed':
            raise RuntimeError('Scientific readiness checks have not passed')
        return await super().run(instruction, environment, context)

"""Exercise the real NativeAgent boundary in timeout-bounded subprocesses."""

import subprocess
import sys
import textwrap


def test_first_call_concurrent_replays_and_error_receipts(tmp_path):
    script = """
import asyncio, json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from protein_memory.memory.trajectory_dream import NativeAgent

class Provider:
    def __init__(self):
        self.fail = False
        self.active = 0
        self.max_active = 0
    async def chat(self, **kwargs):
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            await asyncio.sleep(0.02)
            if self.fail:
                raise TimeoutError('fixture timeout')
            return SimpleNamespace(content='{"decision":"dream","reason":"recorded evidence"}',
                tool_calls=[], finish_reason='stop', usage=None, truncated=False)
        finally:
            self.active -= 1

provider = Provider()
agent = NativeAgent(Path(sys.argv[1]) / 'provider.jsonl')
agent.runtime_config = 'fixture-config'
config = SimpleNamespace(agents=SimpleNamespace(defaults=SimpleNamespace(model='fixture')))
try:
    import opendde_harness.cli._helpers
except ModuleNotFoundError:
    import types
    root_mod = types.ModuleType('opendde_harness')
    cli_mod = types.ModuleType('opendde_harness.cli')
    helpers = types.ModuleType('opendde_harness.cli._helpers')
    helpers.load_runtime_config = None
    helpers.make_provider = None
    root_mod.cli = cli_mod
    cli_mod._helpers = helpers
    sys.modules['opendde_harness'] = root_mod
    sys.modules['opendde_harness.cli'] = cli_mod
    sys.modules['opendde_harness.cli._helpers'] = helpers
with patch('opendde_harness.cli._helpers.load_runtime_config', return_value=config), \
     patch('opendde_harness.cli._helpers.make_provider', return_value=provider) as factory:
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: agent.ask('dream_trigger', {}, {}), range(4)))
    assert all(r['decision'] == 'dream' for r in results)
    assert factory.call_count == 1
    assert provider.max_active == 1
    provider.fail = True
    try:
        agent.ask('dream_trigger', {}, {})
    except TimeoutError:
        pass
    else:
        raise AssertionError('timeout not propagated')
    provider.fail = False
    assert agent.ask('dream_trigger', {}, {})['decision'] == 'dream'
rows = [json.loads(x) for x in agent.receipt_path.read_text().splitlines()]
assert len([r for r in rows if r['event'] == 'request']) == 6
assert len([r for r in rows if r['event'] == 'response']) == 5
assert len([r for r in rows if r['event'] == 'error']) == 1
agent.loop.close()
print('native-provider-boundary-ok')
"""
    result = subprocess.run(
        [sys.executable, "-c", "import sys\n" + textwrap.dedent(script), str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "native-provider-boundary-ok" in result.stdout

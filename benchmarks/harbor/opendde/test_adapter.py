import asyncio,json,tempfile,unittest
from pathlib import Path
from unittest.mock import AsyncMock,patch
import harbor_agent
from harbor.models.agent.context import AgentContext
class AdapterTest(unittest.IsolatedAsyncioTestCase):
 async def test_success_uploads_host_result(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);d=root/'seed-46/control';d.mkdir(parents=True)
   (d/'result.json').write_text(json.dumps(dict(status='completed',cycles=30)))
   proc=AsyncMock();proc.wait.return_value=0
   env=AsyncMock();context=AgentContext()
   agent=harbor_agent.OpenDDEAgent(logs_dir=root/'logs')
   with patch.object(harbor_agent,'ROOT',root),patch('asyncio.create_subprocess_exec',return_value=proc) as launch:
    await agent.run('control',env,context)
   launch.assert_called_once();env.upload_file.assert_awaited_once_with(d/'result.json','/tmp/scientific-result.json')
   self.assertEqual(context.metadata['result']['cycles'],30)
 async def test_failure_never_relaunches(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp);(root/'seed-46/control').mkdir(parents=True)
   proc=AsyncMock();proc.wait.return_value=1;proc.returncode=1
   env=AsyncMock()
   with patch.object(harbor_agent,'ROOT',root),patch('asyncio.create_subprocess_exec',return_value=proc) as launch:
    with self.assertRaises(RuntimeError):
     await harbor_agent.OpenDDEAgent(logs_dir=root/'logs').run('control',env,AgentContext())
   launch.assert_called_once();env.upload_file.assert_not_called()
if __name__=='__main__':unittest.main()

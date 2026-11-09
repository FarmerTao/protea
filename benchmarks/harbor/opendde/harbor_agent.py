"""Harbor external-agent adapter: host Harness controller, owned Docker compute."""
import asyncio,json,os,signal
from pathlib import Path
from harbor.agents.base import BaseAgent
ROOT=Path(os.environ["PROTEA_BENCHMARK_RUN_ROOT"]).resolve()
class OpenDDEAgent(BaseAgent):
 @staticmethod
 def name():return 'protea-opendde'
 def version(self):return 'f555226-harbor30'
 async def setup(self,environment):
  assert json.loads((ROOT/'preflight.json').read_text())['status']=='passed'
  assert (ROOT/'witness.json').exists()
 async def run(self,instruction,environment,context):
  arm=instruction.strip()
  assert arm in ('control','memory')
  d=ROOT/'seed-46'/arm
  log=(d/'driver.log').open('ab')
  process=await asyncio.create_subprocess_exec('/data/tyy/dev/opendde_harness/.venv/bin/python',str(ROOT/'driver.py'),arm,cwd=ROOT,env={**os.environ,'PYTHONPATH':str(ROOT)+':'+str(ROOT/'source/harness')+':'+str(ROOT/'source/protea/src')},stdout=log,stderr=log)
  try:
   code=await process.wait()
   if code:raise RuntimeError(f'OpenDDE driver exited {code}; see {d}/driver-error.txt')
   result=json.loads((d/'result.json').read_text())
   context.metadata=dict(result=result,evidence_dir=str(d),compute_mode='host controller / isolated Docker scientific workers')
   await environment.upload_file(d/'result.json','/tmp/scientific-result.json')
  except BaseException:
   if process.returncode is None:process.send_signal(signal.SIGTERM)
   # The driver requests a safe stop and preserves in-flight calls, without retries.
   raise
  finally:log.close()

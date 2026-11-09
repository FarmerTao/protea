#!/bin/bash
set -euo pipefail
mkdir -p /logs/verifier
/root/miniconda3/bin/python - <<'VERIFY'
import json,math
from pathlib import Path
r=json.loads(Path('/tmp/scientific-result.json').read_text())
assert r['target_cycles']==30 and r['seed']==46
best=r['best_objective']
assert best is None or (isinstance(best,(int,float)) and math.isfinite(best))
reward={'completed_30':float(r['status']=='completed' and r['cycles']==30)}
if best is not None: reward['best_objective']=best
Path('/logs/verifier/reward.json').write_text(json.dumps(reward))
Path('/logs/verifier/scientific-result.json').write_text(json.dumps(r,indent=2))
VERIFY

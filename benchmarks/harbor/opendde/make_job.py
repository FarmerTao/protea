"""Render a Harbor job without launching anything."""
import argparse,json
from pathlib import Path
p=argparse.ArgumentParser()
p.add_argument("--run-root",required=True,type=Path)
p.add_argument("--output",required=True,type=Path)
a=p.parse_args();r=a.run_root.resolve()
job=dict(job_name=r.name,jobs_dir=str(r/"jobs"),n_attempts=1,n_concurrent_trials=2,
 retry=dict(max_retries=0),environment=dict(type="docker",delete=True),
 agents=[dict(import_path="harbor_agent:OpenDDEAgent")],
 tasks=[dict(path=str(r/"tasks"/arm)) for arm in ["control","memory"]])
a.output.write_text(json.dumps(job,indent=2)+"\n")

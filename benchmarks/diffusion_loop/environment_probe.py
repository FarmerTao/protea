"""Read-only imports/provider construction; never sends model requests."""
import argparse
import inspect
import json
import sys
from opendde_harness.cli._helpers import load_runtime_config,make_provider
from opendde_harness.plugin.protein_design.agents.session import OpenDDEHarnessStructuredSession
from opendde_harness.plugin.protein_design.servers.backends.fold import FoldConfig,StructurePredictor
from protein_memory.remote import RemoteMemoryStore
from refold_backend import sequence_request
p=argparse.ArgumentParser();p.add_argument('--config',required=True);a=p.parse_args()
r=load_runtime_config(a.config,None);provider=make_provider(r)
config=FoldConfig(execution_mode='docker',device='cuda',use_msa=False,enable_msa_search=False,use_templates=False,seeds=[61002])
predictor=object.__new__(StructurePredictor);predictor.config=config
actual=predictor._prepare_opendde_batch_item({'A':'A'*100},0)
assert actual==sequence_request('A'*100,61002)
print(json.dumps({'status':'passed_cpu_only','python':sys.version,'executable':sys.executable,'provider':type(provider).__name__,'model':r.agents.defaults.model,'fold_source':inspect.getfile(FoldConfig),'memory_client':RemoteMemoryStore.__name__,'agent_session':OpenDDEHarnessStructuredSession.__name__,'native_builder':'passed','gpu_kernel':'not_run','provider_model_call':'not_run'},indent=2))

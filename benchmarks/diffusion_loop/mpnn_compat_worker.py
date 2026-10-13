"""Bind public ProteinMPNN CLI to the matching standard20-field utility ABI.

The adjacent AureZoo utility is an antibody-specific fork adding HCDR3_M;
this standalone monomer CLI expects the standard20-field API. Public sources
remain untouched. Both original CLI and selected utility are source-frozen.
"""
import runpy
import sys
from pathlib import Path
UTILS=Path('/data/public_repo/AureZoo/vendor/bindinggym_infer/baselines/protein_mpnn')
CLI=Path('/data/public_repo/AureZoo/vendor/proteinmpnn/protein_mpnn_run.py')
sys.path.insert(0,str(UTILS))
import protein_mpnn_utils as utils
if Path(utils.__file__).resolve()!=UTILS/'protein_mpnn_utils.py':raise RuntimeError('Wrong MPNN utility resolved')
if len(sys.argv)>1 and sys.argv[1]=='--check-featurize':
    entries=utils.parse_PDB(sys.argv[2],input_chain_list=['A'])
    output=utils.tied_featurize([entries[0]],'cpu',None)
    if len(output)!=20:raise RuntimeError('Expected original20-field featurizer')
    print('MPNN_ABI20_CPU_PASS',len(entries[0]['seq']))
else:
    sys.argv[0]=str(CLI)
    runpy.run_path(str(CLI),run_name='__main__')

"""Post-evaluation L1 recall and descriptive report; no scientific inference."""
from __future__ import annotations

# Support receipt-bound subprocess execution by filename as well as python -m.
if not __package__:
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))
    __package__ = "protein_memory.workflows.h34"


import argparse
from pathlib import Path

from . import h34_native as native
from .h34_experiment import PanelBank, configuration
from .h34_compression_recall import audit_compression_recall
from .h34_report import report
from protein_memory.storage.compression import ChainwiseFoldcomp, FoldcompCodec


def run(config_path):
    config,reg=configuration(config_path)
    root=Path(config['root'])
    evaluation=root/'reports/EVALUATION.json'
    native.verify(native.ref(evaluation))
    native.exclusive(root/'reports/postprocess.claim.json',dict(evaluation=native.ref(evaluation)))
    bank=PanelBank(config,reg)
    bank.load_phase('training'); bank.load_phase('heldout')
    compression={}
    for spec in reg['inputs']:
        path=root/'sealed-native'/spec['id']/'panel.json'
        receipt=native.ref(path)
        raw=native.read(path)
        prepared=bank.panels[spec['id']]
        ingestion=bank.storage.ingest_panel(raw,path,prepared,expected_panel_sha256=receipt['sha256'])
        for key,value in ingestion['compression'].items():
            if key in compression and compression[key]!=value:
                raise ValueError('Conflicting immutable compression derivations')
            compression[key]=value
    settings=native.read(config['storage']['path'])['foldcomp']
    codec=FoldcompCodec(settings['path'],expected_sha256=settings['sha256'],license_id='MIT')
    audit_compression_recall([p['retrieval_record'] for p in bank.panels.values()],compression,
        store=bank.storage.store,reconstructor=ChainwiseFoldcomp(codec=codec),foldseek=bank.index.foldseek,
        output_dir=root/'reports/compression-recall',foldseek_version=bank.index.foldseek_version,
        chain_namespace=bank.index.chain_namespace)
    value=report(root)
    native.exclusive(root/'reports/POSTPROCESS_COMPLETE.json',dict(
        report=native.ref(root/'reports/DESCRIPTIVE_REPORT.json'),
        compression_recall=native.ref(root/'reports/compression-recall/audit.json')))
    return value


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',required=True)
    args=parser.parse_args()
    print(native.canonical(dict(schema=run(args.config)['schema'],status='complete')))

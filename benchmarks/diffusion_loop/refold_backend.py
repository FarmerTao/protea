"""Existing Harness monomer predictor binding; parent coordinates never enter input."""
import asyncio
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path


def sequence_request(sequence, seed):
    if len(sequence)!=100 or set(sequence)-set('ACDEFGHIKLMNPQRSTVWY'):
        raise ValueError('Expected canonical 100aa monomer')
    return {'name':'input_0000','modelSeeds':[seed], 'sequences':[{'proteinChain':{'id':['A'],'sequence':sequence,'count':1}}], 'covalent_bonds':[]}


class HarnessRefold:
    def __init__(self, registered, gpu_uuid, predictor_class=None, config_class=None):
        if not gpu_uuid.startswith('GPU-'):raise ValueError('Physical GPU UUID required')
        if predictor_class is None:
            from opendde_harness.plugin.protein_design.servers.backends.fold import StructurePredictor, FoldConfig
            predictor_class, config_class=StructurePredictor,FoldConfig
        self.predictor_class,self.config_class=predictor_class,config_class
        self.registered,self.gpu_uuid=registered,gpu_uuid
        for key in ('STRUCTPRED_OPENDDE_ROOT_DIR','STRUCTPRED_OPENDDE_CODE_DIR','STRUCTPRED_OPENDDE_COMMON_DIR','STRUCTPRED_OPENDDE_MODEL_NAME'):
            if registered.get('environment',{}).get(key):os.environ[key]=registered['environment'][key]

    async def predict(self, sequence, seed, output):
        output=Path(output);output.mkdir(parents=True,exist_ok=True)
        expected=sequence_request(sequence,seed)
        config=self.config_class(backend='opendde',use_msa=False,enable_msa_search=False,use_templates=False,need_atom_confidence=True,seeds=[seed],diffusion_samples=1,diffusion_steps=self.registered['diffusion_steps'],recycling_cycles=self.registered['recycling_cycles'],gpus=self.gpu_uuid,cp_degree=1,execution_mode='docker',device='cuda',image=self.registered['image'],checkpoint_path=self.registered['checkpoint_path'],output_dir=str(output),persistent_worker=False,subprocess_timeout_seconds=900)
        # Dedicated preparation must never clean another user's orphan containers.
        class IsolatedPredictor(self.predictor_class):
            @classmethod
            def _cleanup_orphan_workers(cls):return 0
        predictor=IsolatedPredictor(config)
        actual=predictor._prepare_opendde_batch_item({'A':sequence},0)
        if actual!=expected:
            predictor.close();raise ValueError('Actual native refold input violates sequence-only contract')
        request_path=output/'sequence-only.json';request_path.write_text(json.dumps(actual,sort_keys=True))
        (output/'fold-config.json').write_text(json.dumps(asdict(config),sort_keys=True))
        options_path=output/'sequence-only-options.json'
        options_path.write_text(json.dumps({'use_templates':config.use_templates,'enable_msa_search':config.enable_msa_search,'use_msa':config.use_msa},sort_keys=True))
        try:
            results=await asyncio.to_thread(predictor.predict_batch,[{'A':sequence}],output_dir=str(output))
            if len(results)!=1 or not results[0].success:raise RuntimeError('Independent refold failed')
            result=results[0]
            if len(result.structure_path)!=1:raise ValueError('Ambiguous refold artifact')
            path=Path(result.structure_path[0])
            if not path.is_file():raise ValueError('Missing refold file')
            metric_path=output/'predictor-result.json'
            metric_path.write_text(json.dumps({'plddt_0_1':result.plddt,'metric_source':'Harness FoldResult.plddt normalized 0_1','source_sha256':self.registered['fold_source_sha256'],'confidence_paths':[str(p) for p in result.confidence_path]}))
            return {'raw_confidence_paths':[str(p) for p in result.confidence_path],'confidence_metric_path':str(metric_path),'confidence_metric_sha256':hashlib.sha256(metric_path.read_bytes()).hexdigest(),'status':'completed','structure_path':str(path),'structure_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'sequence':sequence,'sequence_sha256':hashlib.sha256(sequence.encode()).hexdigest(),'native_plddt':result.plddt,'request_path':str(request_path),'request_sha256':hashlib.sha256(request_path.read_bytes()).hexdigest(),'request_format':'opendde_sequence_json','options_path':str(options_path),'options_sha256':hashlib.sha256(options_path.read_bytes()).hexdigest(),'fold_config_path':str(output/'fold-config.json'),'atom_confidence_path':str(result.all_atom_confidence_path) if result.all_atom_confidence_path else None,'backend':'opendde'}
        finally:
            predictor.close()

"""Independent multi-chain sequence-only evaluation for antibody tool preflights."""
import asyncio
from dataclasses import asdict
import hashlib,json
from pathlib import Path
from benchmarks.diffusion_loop.refold_backend import HarnessRefold

class ComplexRefold(HarnessRefold):
    async def predict(self,sequences,seed,output):
        if not sequences or any(not isinstance(k,str) or not k or not s or set(s)-set('ACDEFGHIKLMNPQRSTVWY') for k,s in sequences.items()):
            raise ValueError('Canonical explicit chain sequences required')
        output=Path(output);output.mkdir(parents=True,exist_ok=False)
        config=self.config_class(backend='opendde',use_msa=False,enable_msa_search=False,use_templates=False,need_atom_confidence=True,seeds=[seed],diffusion_samples=1,diffusion_steps=self.registered['diffusion_steps'],recycling_cycles=self.registered['recycling_cycles'],gpus=self.gpu_uuid,cp_degree=1,execution_mode='docker',device='cuda',image=self.registered['image'],checkpoint_path=self.registered['checkpoint_path'],output_dir=str(output),persistent_worker=False,subprocess_timeout_seconds=1200)
        class IsolatedPredictor(self.predictor_class):
            @classmethod
            def _cleanup_orphan_workers(cls):return 0
        predictor=IsolatedPredictor(config)
        try:
            native=predictor._prepare_opendde_batch_item(sequences,0)
            actual={}
            for item in native['sequences']:
                protein=item['proteinChain']
                for ident in protein['id']:
                    if ident in actual:raise ValueError('Duplicate native chain')
                    actual[ident]=protein['sequence']
                if any('template' in key.lower() for key in protein):raise ValueError('Template leakage')
            if actual!=sequences or native['modelSeeds']!=[seed] or native.get('covalent_bonds') or any('template' in key.lower() for key in native):
                raise ValueError('Native chain/seed/template contract differs')
            (output/'sequence-only.json').write_text(json.dumps(native,sort_keys=True))
            (output/'fold-config.json').write_text(json.dumps(asdict(config),sort_keys=True))
            results=await asyncio.to_thread(predictor.predict_batch,[sequences],output_dir=str(output))
            if len(results)!=1 or not results[0].success:raise RuntimeError('Independent complex refold failed')
            r=results[0]
            if len(r.structure_path)!=1:raise ValueError('Ambiguous complex prediction')
            path=Path(r.structure_path[0])
            result={'status':'completed','structure_path':str(path),'structure_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'sequences':sequences,'native_plddt':r.plddt,'confidence_paths':[str(x) for x in r.confidence_path],'atom_confidence_path':str(r.all_atom_confidence_path) if r.all_atom_confidence_path else None,'template_used':False,'metric_status':'interface metrics require separate extraction'}
            (output/'result.json').write_text(json.dumps(result,indent=2))
            return result
        finally:predictor.close()

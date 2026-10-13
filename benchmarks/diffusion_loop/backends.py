"""Concrete CLI backend. Missing executable/checkpoint is a hard preflight failure.

BoltzGen redesign consumes the selected parent file; independent Harness OpenDDE refold
consumes sequence-only JSON with no templates or MSA. These are not RFdiffusion results.
"""
import asyncio
import hashlib
import json
import os
import time
from pathlib import Path


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class CLIBackend:
    allowed_strategies=('redesign_A_21_40','redesign_A_41_60','redesign_A_61_80')

    def __init__(self, config, root, gpu_uuid):
        self.config,self.root,self.gpu_uuid=config,Path(root),gpu_uuid
        self.artifacts={};self.experiences=[]
        self.refolder = None
        self.root.mkdir(parents=True,exist_ok=True)

    def preflight(self):
        required=('python','boltzgen_cli','mpnn_script','mpnn_weights','generator_checkpoint','inverse_checkpoint','refold_checkpoint','affinity_checkpoint','moldir','validator')
        missing=[k for k in required if not self.config.get(k) or not Path(self.config[k]).exists()]
        if missing: raise RuntimeError('Missing registered backend dependencies: '+','.join(missing))
        if not self.gpu_uuid.startswith('GPU-'): raise ValueError('Physical GPU UUID required')
        if not self.config.get('opendde_refold'): raise RuntimeError('Registered OpenDDE refold configuration required')
        return {'status':'files_present_not_gpu_smoke','paths':{k:self.config[k] for k in required}}

    async def command(self, args, folder, label, timeout=900):
        folder.mkdir(parents=True,exist_ok=True)
        env=dict(os.environ,CUDA_VISIBLE_DEVICES=self.gpu_uuid,HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',WANDB_MODE='disabled')
        # Exact argv only; no shell or agent-controlled executable arguments.
        started=time.time();code=None;status='failed';proc=None
        try:
            with (folder/(label+'.log')).open('wb') as log:
                proc=await asyncio.create_subprocess_exec(*map(str,args),stdout=log,stderr=asyncio.subprocess.STDOUT,env=env)
                code=await asyncio.wait_for(proc.wait(),timeout)
                status='completed' if code==0 else 'failed'
                if code: raise RuntimeError(label+' exited '+str(code))
        except BaseException as exc:
            status='timeout' if isinstance(exc,(TimeoutError,asyncio.TimeoutError)) else 'cancelled' if isinstance(exc,asyncio.CancelledError) else 'failed'
            if proc is not None and proc.returncode is None:
                try: proc.terminate()
                except ProcessLookupError: pass
                try: await asyncio.wait_for(proc.wait(),10)
                except (TimeoutError,asyncio.TimeoutError):
                    try: proc.kill()
                    except ProcessLookupError: pass
                    await proc.wait()
            raise
        finally:
            (folder/(label+'-execution.json')).write_text(json.dumps({'argv':list(map(str,args)),'exit_code':proc.returncode if proc else code,'status':status,'started_at':started,'finished_at':time.time(),'gpu_uuid':self.gpu_uuid}))

    def folder(self, ident):
        return self.root/hashlib.sha256(ident.encode()).hexdigest()[:20]

    async def generate_backbone(self, ident, request):
        if request['strategy'] not in self.allowed_strategies: raise ValueError('Unregistered strategy')
        if sha(request['parent_structure'])!=request['parent_sha256']: raise ValueError('Parent mutated')
        folder=self.folder(ident);folder.mkdir(parents=True,exist_ok=True)
        lo,hi=request['strategy'].split('_')[-2:]
        spec={'entities':[{'file':{'path':str(Path(request['parent_structure']).resolve()),'include':[{'chain':{'id':'A'}}],'design':[{'chain':{'id':'A','res_index':lo+'..'+hi}}]}}]}
        # JSON is valid YAML; full selected parent coordinates feed the generator.
        request_path=folder/'parent-redesign.yaml';request_path.write_text(json.dumps(spec))
        args=[self.config['boltzgen_cli'],'configure',request_path,'--output',folder/'configured','--protocol','protein-redesign','--steps','design','--num_designs','1','--diffusion_batch_size','1','--devices','1','--num_workers','0','--design_checkpoints',self.config['generator_checkpoint'],'--inverse_fold_checkpoint',self.config['inverse_checkpoint'],'--folding_checkpoint',self.config['refold_checkpoint'],'--affinity_checkpoint',self.config['affinity_checkpoint'],'--moldir',self.config['moldir'],'--cache',self.config['cache'],'--config','design','sampling_steps=50']
        await self.command(args,folder,'configure',90)
        config=folder/'configured/config/design.yaml'
        worker=Path(__file__).with_name('model_worker.py')
        await self.command([self.config['python'],worker,'generate',config,str(request['seed'])],folder,'generate')
        candidates=list((folder/'configured/intermediate_designs').glob('*.cif'))
        if len(candidates)!=1: raise ValueError('Expected exactly one generated backbone')
        out={'status':'completed','structure_path':str(candidates[0]),'structure_sha256':sha(candidates[0]),'parent_sha256':request['parent_sha256'],'operation':'parent_conditioned_redesign','parameters':request,'request_path':str(request_path),'request_sha256':sha(request_path)}
        await self.command([self.config['python'],self.config['validator'],'structure',out['structure_path'],out['structure_sha256']],folder,'validate-backbone',60)
        self.artifacts[ident]=out;return out

    async def generate_calibration_backbone(self, ident, seed):
        """Unconditional preparation only; never registered as parent-conditioned evidence."""
        folder=self.folder(ident);folder.mkdir(parents=True,exist_ok=True)
        request_path=folder/'unconditional.yaml'
        request_path.write_text(json.dumps({'entities':[{'protein':{'id':'A','sequence':'100'}}]}))
        args=[self.config['boltzgen_cli'],'configure',request_path,'--output',folder/'configured','--protocol','protein-anything','--steps','design','--num_designs','1','--diffusion_batch_size','1','--devices','1','--num_workers','0','--design_checkpoints',self.config['generator_checkpoint'],'--inverse_fold_checkpoint',self.config['inverse_checkpoint'],'--folding_checkpoint',self.config['refold_checkpoint'],'--affinity_checkpoint',self.config['affinity_checkpoint'],'--moldir',self.config['moldir'],'--cache',self.config['cache'],'--config','design','sampling_steps=50']
        await self.command(args,folder,'configure',90)
        await self.command([self.config['python'],Path(__file__).with_name('model_worker.py'),'generate',folder/'configured/config/design.yaml',str(seed)],folder,'generate')
        candidates=list((folder/'configured/intermediate_designs').glob('*.cif'))
        if len(candidates)!=1:raise ValueError('Expected one calibration backbone')
        out={'status':'completed','structure_path':str(candidates[0]),'structure_sha256':sha(candidates[0]),'parent_sha256':None,'operation':'unconditional_calibration','parameters':{'seed':seed},'request_path':str(request_path),'request_sha256':sha(request_path)}
        await self.command([self.config['python'],self.config['validator'],'structure',out['structure_path'],out['structure_sha256']],folder,'validate-backbone',60)
        self.artifacts[ident]=out
        return out

    async def design_sequence(self, ident, request):
        parent=self.artifacts[request['parent']];folder=self.folder(ident);folder.mkdir(parents=True,exist_ok=True)
        pdb=folder/'backbone.pdb'
        await self.command([self.config['python'],Path(__file__).with_name('model_worker.py'),'to_pdb',parent['structure_path'],pdb],folder,'convert',30)
        weights=Path(self.config['mpnn_weights'])
        await self.command([self.config['python'],self.config['mpnn_script'],'--pdb_path',pdb,'--pdb_path_chains','A','--out_folder',folder/'mpnn','--num_seq_per_target','1','--batch_size','1','--sampling_temp',str(request['temperature']),'--seed',str(request['seed']),'--path_to_model_weights',str(weights.parent)+'/', '--model_name',weights.stem],folder,'mpnn')
        files=list((folder/'mpnn/seqs').glob('*.fa'))
        if len(files)!=1: raise ValueError('Missing MPNN sequence output')
        records=[x.split('\n',1)[1].replace('\n','').strip() for x in files[0].read_text().split('>') if x.strip()]
        if len(records)!=2: raise ValueError('Expected native plus exactly one designed sequence')
        sequence=records[1]
        if len(sequence)!=100 or set(sequence)-set('ACDEFGHIKLMNPQRSTVWY'): raise ValueError('Invalid sequence')
        out={'status':'completed','sequence':sequence,'sequence_path':str(files[0]),'sequence_file_sha256':sha(files[0]),'sequence_sha256':hashlib.sha256(sequence.encode()).hexdigest(),'record_index':1,'backbone':parent,'temperature':request['temperature']}
        self.artifacts[ident]=out;return out

    async def refold_sequence(self, ident, request):
        # Require validator/source binding before any GPU evaluation.
        if not self.config.get('validated_refold_manifest'):
            raise RuntimeError('Refold manifest not registered; no GPU call permitted')
        if self.refolder is None:
            from refold_backend import HarnessRefold
            self.refolder=HarnessRefold(self.config['opendde_refold'],self.gpu_uuid)
        parent=self.artifacts[request['parent']]
        result=await self.refolder.predict(parent['sequence'],request['seed'],self.folder(ident))
        paths=result['raw_confidence_paths']
        if len(paths)!=1:raise ValueError('Exactly one native confidence artifact required')
        contract=self.config['validated_refold_manifest']['confidence']
        seq={'path':parent['sequence_path'],'sha256':parent['sequence_file_sha256'],'record_index':parent['record_index']}
        manifest={'backbone':{'path':parent['backbone']['structure_path'],'sha256':parent['backbone']['structure_sha256']},'refold':{'path':result['structure_path'],'sha256':result['structure_sha256']},'sequence':seq,'input_artifacts':[dict(seq,role='sequence')],'request':{'path':result['request_path'],'sha256':result['request_sha256'],'format':'opendde_sequence_json','options':{'path':result['options_path'],'sha256':result['options_sha256']}},'confidence':dict(contract,artifact={'path':paths[0],'sha256':sha(paths[0])})}
        folder=self.folder(ident);manifest_path=folder/'refold-manifest.json';manifest_path.write_text(json.dumps(manifest))
        await self.command([self.config['python'],self.config['validator'],'refold',manifest_path,'--sequence',parent['sequence']],folder,'validate-refold',60)
        metrics=json.loads((folder/'validate-refold.log').read_text())
        result.update(plddt_0_100=metrics['plddt_mean_0_100'],ca_rmsd=metrics['ca_rmsd_angstrom'],quality_pass=metrics['plddt_mean_0_100']>=80 and metrics['ca_rmsd_angstrom']<=2,validation_manifest=str(manifest_path))
        memory_request=folder/'memory-refold-input.json'
        memory_request.write_text(json.dumps({'sequence':parent['sequence'],'template_used':False,'templates':[],'native_request':{'path':result['request_path'],'sha256':result['request_sha256']},'options':{'path':result['options_path'],'sha256':result['options_sha256']}}))
        memory_refold=dict(result,request_path=str(memory_request),request_sha256=sha(memory_request))
        self.artifacts[ident]=result
        if parent['backbone']['operation']=='unconditional_calibration':
            return result
        self.experiences.append({'attempt_id':ident,'parent_sha256':parent['backbone']['parent_sha256'],'operation':'parent_conditioned_diffusion_mpnn_refold','parameters':{'design_mask':parent['backbone']['parameters']['strategy'],'steps':50,'mpnn_temperature':parent['temperature']},'generation_provenance':parent['backbone']['parameters'],'backbone':manifest['backbone'],'sequence':parent['sequence'],'sequence_sha256':parent['sequence_sha256'],'refold':memory_refold,'quality_pass':result['quality_pass'],'status':'completed'})
        return result

    def record_failure(self, ident, stage, request, error_type):
        parent=self.artifacts.get(request.get('parent'),{})
        backbone=parent.get('backbone',parent)
        strategy=request.get('strategy') or backbone.get('parameters',{}).get('strategy')
        temperature=request.get('temperature',parent.get('temperature'))
        parameters={'steps':50}
        if strategy is not None:parameters['design_mask']=strategy
        if temperature is not None:parameters['mpnn_temperature']=temperature
        self.experiences.append({'attempt_id':ident,'status':'failed','failed_stage':stage,'error_type':error_type,'operation':'parent_conditioned_diffusion_mpnn_refold','parent_sha256':request.get('parent_sha256') or backbone.get('parent_sha256'),'parameters':parameters,'generation_provenance':request,'quality_pass':False})

    def completed_experiences(self):
        return list(self.experiences)


def create_backend(config_path, root, gpu_uuid):
    config=json.loads(Path(config_path).read_text());backend=CLIBackend(config,root,gpu_uuid)
    backend.preflight();return backend

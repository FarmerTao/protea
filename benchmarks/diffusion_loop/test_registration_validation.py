import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from registration_validation import REQUIRED_SOURCES,digest,validate_static

class RegistrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        def ref(name,obj):
            p=self.root/name;p.write_text(json.dumps(obj));return {'path':str(p),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()}
        self.ref=ref
        sources={}
        for n in REQUIRED_SOURCES:
            p=self.root/n;p.write_text('# fixture');sources[str(p)]=hashlib.sha256(p.read_bytes()).hexdigest()
        ev=ref('evaluation.json',{'fixture':True})
        structure=self.root/'fixture.cif';structure.write_text('CPU fixture only')
        row={'attempt_id':'cal0','status':'completed','evaluation_manifest':ev,'structure_path':str(structure),'structure_sha256':hashlib.sha256(structure.read_bytes()).hexdigest(),'sequence':'A'*100,'plddt_0_100':80,'ca_rmsd':1,'quality_pass':True}
        history=ref('history.json',[row]);pop=ref('population.json',{'cal0':row})
        cal=ref('cal.json',{'status':'completed','kind':'real_gpu_calibration','budget':{'generate':4,'mpnn':8,'refold':8},'sequence_slots':[row]+[{'attempt_id':f'cal{i}','status':'failed'} for i in range(1,8)]})
        expected_path=self.root/'expected.json';backend_obj={'smoke_expected_manifest':str(expected_path),'checkpoint':'fixture'}
        backend=ref('backend.json',backend_obj)
        expected=ref('expected.json',{'runtime_backend_sha256':digest(backend_obj),'runtime_sources':sources})
        protocol={'fixture':True};identity='protea-diffusion-loop-20261003-full';scope='fixture-scope'
        response=ref('http.json',{'scope':scope,'protocol_hash':digest(protocol),'task_id':identity})
        pre=ref('pre.json',{'status':'passed','algorithm':'procedure-v6','transport':'real_http','memory_url':'http://fixture','service_sources_digest':'frozen','scientific_identities':{identity:{'scope':scope,'protocol_hash':digest(protocol),'response':response}}})
        seeds={k:list(range(n)) for k,n in [('generate_backbone',8),('design_sequence',16),('refold_sequence',16)]}
        self.plan={'resource_policy':{'shared':True,'min_free_mib':24000},'sources':sources,'agent_steps':14,'rounds':4,'identity':identity,'arm':'full','history':history,'population':pop,'backend':backend,'protocol':protocol,'agent_model':'fixture','tool_seeds':seeds,'smoke_expected_manifest':expected,'production_memory_preflight':pre,'expected_memory_scope':scope,'memory_url':'http://fixture','service_sources_digest':'frozen','history_store':{'fixture':True}}
        shared={k:self.plan[k] for k in ('history','population','backend','protocol','agent_model','tool_seeds','history_store')}
        shared.update(identities=[f'protea-diffusion-loop-20261003-{a}' for a in ('none','text','full')],calibration_budget={'generate':4,'mpnn':8,'refold':8},calibration_receipt=cal)
        self.plan['shared_manifest']=ref('shared.json',shared)
    def tearDown(self):self.tmp.cleanup()
    def test_cpu_binding_fixture(self):validate_static(self.plan)
    def test_empty_sources(self):
        self.plan['sources']={}
        with self.assertRaisesRegex(ValueError,'source'):validate_static(self.plan)
    def test_seed_short(self):
        self.plan['tool_seeds']['refold_sequence']=[]
        with self.assertRaisesRegex(ValueError,'seed'):validate_static(self.plan)
    def test_seed_bool(self):
        self.plan['tool_seeds']['refold_sequence'][0]=True
        with self.assertRaisesRegex(ValueError,'seed'):validate_static(self.plan)
    def test_wrong_scope(self):
        self.plan['expected_memory_scope']='other'
        with self.assertRaisesRegex(ValueError,'scope'):validate_static(self.plan)
    def test_wrong_endpoint(self):
        self.plan['memory_url']='http://other'
        with self.assertRaisesRegex(ValueError,'endpoint'):validate_static(self.plan)
    def test_wrong_service(self):
        self.plan['service_sources_digest']='other'
        with self.assertRaisesRegex(ValueError,'service'):validate_static(self.plan)
    def test_extra_budget(self):
        self.plan['agent_steps']=15
        with self.assertRaisesRegex(ValueError,'budget'):validate_static(self.plan)
    def test_shared_protocol(self):
        self.plan['protocol']={'changed':True}
        with self.assertRaisesRegex(ValueError,'Shared'):validate_static(self.plan)
    def test_http_payload_mismatch(self):
        pre=json.loads(Path(self.plan['production_memory_preflight']['path']).read_text())
        pre['scientific_identities'][self.plan['identity']]['response']=self.ref('http.json',{'scope':'wrong'})
        self.plan['production_memory_preflight']=self.ref('pre.json',pre)
        with self.assertRaisesRegex(ValueError,'HTTP response'):validate_static(self.plan)
    def test_shared_store_mismatch(self):
        self.plan['history_store']={'changed':True}
        with self.assertRaisesRegex(ValueError,'Shared'):validate_static(self.plan)
    def test_stale_smoke(self):
        expected=json.loads(Path(self.plan['smoke_expected_manifest']['path']).read_text());expected['runtime_backend_sha256']='other'
        self.plan['smoke_expected_manifest']=self.ref('expected.json',expected)
        with self.assertRaisesRegex(ValueError,'Smoke backend'):validate_static(self.plan)

if __name__=='__main__':unittest.main()

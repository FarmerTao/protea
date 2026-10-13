import json
from pathlib import Path
import unittest
from test_artifact_validation import ArtifactFixtures
from artifact_validation import verify_smoke_receipt,ArtifactValidationError

class ApiReceiptTests(ArtifactFixtures):
    def api_fixture(self,inputs=None,templates=False):
        receipt,expected,stages=self.smoke()
        def alter(stage):
            request=self.write('native.json',json.dumps({'name':'input_0000','modelSeeds':[1],'sequences':[{'proteinChain':{'id':['A'],'count':1,'sequence':self.sequence}}],'covalent_bonds':[]}))
            options=self.write('options.json',json.dumps({'use_templates':False,'use_msa':False,'enable_msa_search':False}))
            stage['request']=dict(self.ref(request),format='opendde_sequence_json',options=self.ref(options))
            cfg=self.write('fold.json',json.dumps({'use_templates':templates,'use_msa':False,'enable_msa_search':False,'gpus':None,'checkpoint_path':stage['model']['checkpoint']['path']}))
            execution=json.loads(Path(stage['execution']['path']).read_text());execution.update(argv=[],request_sha256=stage['request']['sha256'],options_sha256=stage['request']['options']['sha256'],invocation={'kind':'python_api','callable':'StructurePredictor.predict_batch','inputs':inputs if inputs is not None else [{'A':self.sequence}],'request_sha256':stage['request']['sha256'],'fold_config':self.ref(cfg)})
            Path(stage['execution']['path']).write_text(json.dumps(execution));stage['execution']=self.ref(Path(stage['execution']['path']))
        self.change_stage(receipt,stages,'refold_sequence',alter)
        return receipt,expected
    def test_api_correct(self):
        r,e=self.api_fixture();verify_smoke_receipt(r,e,require_real_gpu=False)
    def test_api_extra_chain(self):
        r,e=self.api_fixture([{'A':self.sequence,'B':self.sequence}])
        with self.assertRaisesRegex(ArtifactValidationError,'API inputs'):verify_smoke_receipt(r,e,require_real_gpu=False)
    def test_api_sequence_mismatch(self):
        r,e=self.api_fixture([{'A':'G'*100}])
        with self.assertRaisesRegex(ArtifactValidationError,'API inputs'):verify_smoke_receipt(r,e,require_real_gpu=False)
    def test_api_template(self):
        r,e=self.api_fixture(templates=True)
        with self.assertRaisesRegex(ArtifactValidationError,'sequence-only'):verify_smoke_receipt(r,e,require_real_gpu=False)
if __name__=='__main__':unittest.main()

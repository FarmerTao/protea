"""Explicit H6 client; no changes to frozen H5 globals or service."""
from benchmarks.antibody_panel_h5.memory_h5 import PanelMemoryH5
from benchmarks.antibody_panel.panel_memory import append
from protein_memory.remote import RemoteMemoryStore
ENDPOINT='http://127.0.0.1:18830'
class H6Store(RemoteMemoryStore):
    def evolve(self, action, **kwargs):
        if action=='context_procedural_advice':
            original=kwargs['parameters']
            operation=original['operation']
            fields=('chain','position','amino_acid') if operation=='llm_cdr_edit' else ('sampling_steps','mpnn_temperature')
            kwargs['parameters']={'operation':operation,'parameters_present':False,**{k:None for k in fields}}
        return super().__getattr__('evolve')(action, **kwargs)
class PanelMemoryH6(PanelMemoryH5):
    def __init__(self, *, study_arm, **kwargs):
        if study_arm not in {'strong_text','full_protein'}:raise ValueError('Unknown H6 arm')
        super().__init__(study_arm='strong_text' if study_arm=='strong_text' else 'new_full',**kwargs)
        # H4 history service cannot read the new H6 run root. Preserve query bytes
        # under its registered artifact root rather than widening its permissions.
        if self.interface_store is not None:
            from protein_memory.adapters.structure_staging import StagedStructureStore
            self.interface_store = StagedStructureStore(self.interface_store,
                '/home/zkln/.opendde_harness/protea/antibody-panel-20261004/query-staging/'+self.identity,
                self.output/'structure-staging.jsonl')
        self.store=H6Store(base_url=ENDPOINT,scope='antibody-panel-H6-'+self.identity,
            app_id='protein-design',agent_id=self.identity,timeout=360)
        append(self.output/'h6-binding.jsonl',{'identity':self.identity,'arm':study_arm,'endpoint':ENDPOINT,
            'scope':'antibody-panel-H6-'+self.identity,'pre_action_parameters':'explicitly_unknown'})

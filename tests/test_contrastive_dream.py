"""Synthetic engineering checks, never protein efficacy evidence."""
import copy
import unittest

from protein_memory.memory.contrastive_dream import (
    compact_panel, ground_rule, choose_action, statistical_screen,
)
from protein_memory.memory.decision_statistics import paired_summary, required_groups, holm


def rows(n=16, effect=.1, prefix='d'):
    return [dict(id=f'{prefix}{i}',context_id=f'{prefix}c{i}',group=f'{prefix}g{i}',scope='synthetic',
                 protocol='synthetic',action_id='a1',reward=effect,original_utility=.5,
                 condition=dict(contact_fraction=.2,coverage=.5,mean_alternative_probability=.1,
                                epitope=[['B',1]],contact_positions=[['A',2]]),round=i,cohort=1)
            for i in range(n)]


class ContrastiveTests(unittest.TestCase):
    def test_compaction_keeps_all_measured_repeats_and_missing(self):
        rs=rows(3);duplicate=copy.deepcopy(rs[0]);duplicate['id']='duplicate';duplicate['reward']=None
        panel,anchors,_=compact_panel(rs+[duplicate])
        self.assertEqual(len(panel['interface_sketches']),1)
        self.assertEqual(len(panel['action_contrasts']),3)
        self.assertEqual(panel['action_contrasts'][0][panel['contrast_columns'].index('missing_replicates')],1)
        self.assertEqual(panel['grouped_summaries'][0][panel['summary_columns'].index('independent_generated_groups')],3)

    def test_references_and_sign_roles_are_derived_not_model_claimed(self):
        rs=rows(4);rs[-1]['reward']=-.1
        _,anchors,prepared=compact_panel(rs)
        proposal=dict(id='p',statement='synthetic',interface_id='i001',action_id='a1',direction='positive',conditions={})
        h,anchor=ground_rule(proposal,prepared,anchors,{'a1':{}},'test')
        self.assertEqual(len(h['support_ids']),3);self.assertEqual(h['counterexample_ids'],['d3'])
        proposal['action_id']='invented'
        with self.assertRaises(ValueError):ground_rule(proposal,prepared,anchors,{'a1':{}},'test')

    def test_repeated_rows_do_not_make_independent_validation_groups(self):
        _,region,rs=compact_panel(rows(4))
        h,anchor=ground_rule(dict(id='p',statement='x',interface_id='i001',action_id='a1',direction='positive',conditions={}),rs,region,{'a1':{}},'test')
        repeated=rows(1,prefix='v')*20
        check=statistical_screen([h],repeated,{anchor['id']:anchor},family_size=1)[0]
        self.assertEqual(check['group_n'],1);self.assertEqual(check['status'],'not_deployable')

    def test_noisy_validation_does_not_activate_rule(self):
        _,region,rs=compact_panel(rows())
        h,anchor=ground_rule(dict(id='p',statement='x',interface_id='i001',action_id='a1',direction='positive',conditions={}),rs,region,{'a1':{}},'test')
        val=rows(16,prefix='v')
        for i,r in enumerate(val):r['reward']=.3 if i%2 else -.3
        check=statistical_screen([h],val,{anchor['id']:anchor},family_size=8)[0]
        self.assertEqual(check['status'],'not_deployable')

    def test_positive_rule_changes_action_selection_without_outcomes(self):
        _,region,rs=compact_panel(rows())
        h,anchor=ground_rule(dict(id='p',statement='x',interface_id='i001',action_id='a1',direction='positive',conditions={}),rs,region,{'a1':{},'a2':{}},'test')
        check=statistical_screen([h],rows(16,prefix='v'),{anchor['id']:anchor},family_size=1)[0]
        self.assertEqual(check['status'],'accepted_trial_rule')
        bundle=dict(scope='synthetic',protocol='synthetic',global_scores={'a1':0.,'a2':.05},
                    policies={'global_action':[],'cooperative':[check]},anchors={anchor['id']:anchor})
        query={k:rs[0][k] for k in ('id','context_id','group','scope','protocol','condition')}
        self.assertEqual(choose_action(bundle,'global_action',query)['action_id'],'a2')
        self.assertEqual(choose_action(bundle,'cooperative',query)['action_id'],'a1')
        with self.assertRaises(ValueError):choose_action(bundle,'cooperative',dict(query,reward=.8))
        query=copy.deepcopy(query);query['condition']['epitope']=[['B',99]]
        self.assertEqual(choose_action(bundle,'cooperative',query)['action_id'],'a2')

    def test_primary_null_and_power_cap_are_explicit(self):
        s=paired_summary([0.]*64);self.assertEqual(s['p_two_sided'],1.);self.assertEqual(s['ci'],[0.,0.])
        self.assertEqual(required_groups(.12)['status'],'powered_under_planning_assumptions')
        self.assertEqual(required_groups(1.)['status'],'required_sample_exceeds_cap')
        self.assertEqual([x['reject'] for x in holm([.01,.04])],[True,True])


if __name__=='__main__':unittest.main()

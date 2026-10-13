"""Synthetic contract checks. These establish no protein design efficacy."""
import copy
import unittest
from protein_memory.memory.comparative_dream import (
    ACTIONS, original_features, panels, regions, ground_rule, comparison,
    freeze_policies, choose_action, query, policy_value, compact_panel,
)


def rows(prefix='d', n=16):
    out=[]
    for i in range(n):
        low=i%2==0
        condition=dict(contact_fraction=.2,coverage=.5,mean_alternative_probability=.1,
            epitope=[['B',1]],contact_positions=[['A',2]],pre_epitope_recall=.2 if low else .9)
        for action,value in zip(ACTIONS[1:],(.9 if low else .3,.4,.5 if low else .8)):
            out.append(dict(id=f'{prefix}{i}:{action}',context_id=f'{prefix}c{i}',group=f'{prefix}g{i}',
                scope='synthetic',protocol='synthetic',condition=copy.deepcopy(condition),
                action_id=action,original_utility=.5,changed_utility=value,reward=value-.5,cohort=1,round=i))
    return out


def candidate():
    return dict(id='low',statement='Synthetic paired crossover',interface_id='i001',
                prefer_action='a1',comparator_action='a5',conditions={'pre_epitope_recall':[0.,.4]})


class ComparativeTests(unittest.TestCase):
    def test_original_features_and_missing(self):
        f=original_features(dict(binder_plddt_0_100=80,original_antigen_proxy={
            'source_epitope_contact_recall':.7,'ca_clash_against_original_antigen':False,'antigen_ca_rmsd_angstrom':20}))
        self.assertEqual(f['pre_binder_plddt'],.8);self.assertEqual(f['pre_target_rmsd'],1.)
        self.assertEqual(f['pre_ca_clash'],0);self.assertIsNone(f['pre_pair_iptm'])
        self.assertIsNone(original_features({})['pre_ca_clash'])

    def test_actual_paired_contrast_and_missing_not_zero(self):
        rs=rows(n=8);rs[0]['changed_utility']=None;rs[0]['reward']=None
        p=panels(rs);a=regions(p);h=ground_rule(candidate(),p,a,'synthetic')
        c=comparison(h,p,a)
        self.assertEqual(c['group_n'],3);self.assertEqual(len(c['missing_groups']),1)
        self.assertAlmostEqual(c['mean'],.4)
        self.assertIsNone(p[0]['outcomes']['a1']);self.assertEqual(p[0]['outcomes']['reference'],.5)

    def test_replicates_do_not_inflate_group_support(self):
        rs=rows(n=1);dup=[]
        for i in range(10):
            for row in rs:
                r=copy.deepcopy(row);r['id']+=str(i);dup.append(r)
        p=panels(dup)
        with self.assertRaises(ValueError):ground_rule(candidate(),p,regions(p),'test')

    def test_inconsistent_context_and_original_rejected(self):
        rs=rows();rs[1]['context_id']='different'
        with self.assertRaises(ValueError):panels(rs)
        rs=rows();rs[1]['original_utility']=.4
        with self.assertRaises(ValueError):panels(rs)
        rs=rows()+[copy.deepcopy(rows()[0])]
        with self.assertRaises(ValueError):panels(rs)

    def test_trial_rule_and_equal_feature_baseline(self):
        d,c=rows(),rows('c');p=panels(d);anchors=regions(p)
        h=ground_rule(candidate(),p,anchors,'comparative_independent_dream')
        b=freeze_policies(d,c,{a:{} for a in ACTIONS[1:]},[{'candidates':[h]}])
        self.assertFalse(b['confirmation_passed']);self.assertFalse(b['skill_publication_allowed'])
        self.assertEqual(len(b['policies']['cooperative']),1)
        low=next(s for s in panels(c) if s['condition']['pre_epitope_recall']<.4)
        high=next(s for s in panels(c) if s['condition']['pre_epitope_recall']>.4)
        self.assertEqual(choose_action(b,'cooperative',query(low))['action_id'],'a1')
        self.assertEqual(choose_action(b,'cooperative',query(high))['action_id'],'a5')
        self.assertGreater(policy_value(b,'ridge',panels(c))['mean'],policy_value(b,'global_action',panels(c))['mean'])
        self.assertEqual(b['ridge_calibration']['common_group_n'],16)
        missing=copy.deepcopy(c)
        for row in missing:row.update(changed_utility=None,reward=None)
        empty=freeze_policies(d,missing,{a:{} for a in ACTIONS[1:]},[])
        self.assertEqual(empty['ridge_calibration']['common_group_n'],0)
        self.assertEqual(empty['ridge']['penalty'],.1)
        with self.assertRaises(ValueError):choose_action(b,'cooperative',dict(query(low),outcomes=low['outcomes']))
        off=query(low);off['condition']['epitope']=[['X',999]]
        self.assertEqual(choose_action(b,'cooperative',off)['action_id'],'a5')

    def test_refinement_duplicate_preserves_independent_source(self):
        d,c=rows(),rows('c');p=panels(d);a=regions(p)
        h=ground_rule(candidate(),p,a,'comparative_independent_dream');r=copy.deepcopy(h)
        r.update(id='refinement:low',source='comparative_discovery_refinement')
        b=freeze_policies(d,c,{a:{} for a in ACTIONS[1:]},[{'candidates':[h,r]}])
        self.assertEqual(len(b['policies']['dream']),1);self.assertEqual(len(b['candidate_checks']),1)

    def test_split_overlap_and_bad_interval_rejected(self):
        with self.assertRaises(ValueError):freeze_policies(rows(),rows(),{'a1':{}},[])
        p=panels(rows());bad=candidate();bad['conditions']={'pre_epitope_recall':[0,float('nan')]}
        with self.assertRaises(ValueError):ground_rule(bad,p,regions(p),'bad')

    def test_compact_panel_has_no_paths_or_sequence(self):
        p=panels(rows(n=2));t=compact_panel(p,regions(p))
        self.assertEqual(len(t['measured_paired_outcomes']),2)
        self.assertEqual(t['outcome_columns'],['group',*ACTIONS])


if __name__=='__main__':unittest.main()

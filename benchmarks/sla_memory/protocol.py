"""Registered stage matrix; no score-dependent configuration."""
STAGES={
 's1':{'seeds':[141,142,143],'arms':{'text':('text','none',0),'unconditioned':('unconditioned','none',0),'conditioned':('conditioned','none',0)},'slots':720,'backbones':120,'refolds':456,'design_calls':336,'background_calls':0},
 's2':{'seeds':[144,145,146],'arms':{'review':('conditioned','review',0),'plans':('conditioned','plans',0)},'slots':480,'backbones':120,'refolds':348,'design_calls':228,'background_calls':18},
 's3':{'seeds':[147,148,149],'arms':{'lineage1':('conditioned','plans',1),'lineage3':('conditioned','plans',3)},'slots':480,'backbones':12,'refolds':456,'design_calls':228,'background_calls':18},
}

def check_matrix():
    seen=[]
    for stage,c in STAGES.items():
        n=len(c['arms']);seen+=c['seeds']
        assert c['slots']==3*n*80
        assert c['design_calls']==12+3*n*36
        assert c['background_calls']==(0 if stage=='s1' else 3*n*3)
        assert c['refolds']==(24+3*n*72 if stage=='s3' else 120+c['design_calls'])
    assert len(set(seen))==9 and min(seen)>140
    return ['new_seed_disjointness','stage_physical_logical_count_arithmetic','equal_within_stage_opportunities']

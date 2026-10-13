import pytest
from benchmarks.antibody_panel.complex_metrics import interface_metrics

def test_excludes_heavy_light_interface():
    seq={'A':'AA','H':'CCC','L':'DDD'}
    c={'chain_pair_iptm':[[0,.2,.4],[.2,0,.99],[.4,.99,0]],'chain_plddt':[.8,.9,.9],'has_clash':False}
    r=interface_metrics(seq,['H','L'],c,{'token_asym_id':[0,0,1,1,1,2,2,2]})
    assert r['antigen_binder_pair_iptm_mean']==pytest.approx(.3)
    assert len(r['pairs'])==2
    assert r['binder_plddt_0_100']==pytest.approx(90)
    with pytest.raises(ValueError):interface_metrics(seq,['H','L'],c,{'token_asym_id':[0]*8})
    with pytest.raises(ValueError):interface_metrics(seq,['A','H','L'],c,{'token_asym_id':[0,0,1,1,1,2,2,2]})

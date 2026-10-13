"""Fixture checks of live integration boundaries, never scientific samples."""
import asyncio,copy,json,tempfile
from pathlib import Path

def checks(root):
    from .bank import SharedBank
    from .durable import PersistenceError
    from .run import model_view,episode
    from .core import Controller
    from .background import submit,snapshot
    from .protocol import STAGES
    folder=Path(tempfile.mkdtemp(prefix='PLACEHOLDER-contract-',dir=root))
    async def bank_check():
        bank=SharedBank(folder/'bank',None);calls=[]
        async def fail():calls.append(1);raise ValueError('fixture native failure')
        first,_=await bank.obtain('failure',fail);second,reused=await bank.obtain('failure',fail)
        assert first['status']==second['status']=='failed' and reused and len(calls)==1
        async def persist():raise PersistenceError(5,'fixture persistence failure')
        try:await bank.obtain('persistence',persist)
        except PersistenceError:pass
        else:raise AssertionError('Parent persistence failure swallowed')
    asyncio.run(bank_check())
    controller=Controller(1)
    controller.history=[]
    reg={'identity':'fixture-private-arm','arm':'plans'}
    before=copy.deepcopy(controller.checkpoint())
    submit(reg,folder,controller,4,{})
    assert controller.checkpoint()==before
    events=list((folder/'background').glob('event-[0-9][0-9].json'));assert len(events)==1
    try:submit(reg,folder,controller,4,{})
    except FileExistsError:pass
    else:raise AssertionError('Event identity repeated')
    try:submit(reg,folder,controller,5,{})
    except ValueError:pass
    else:raise AssertionError('Unregistered background cadence')
    v=snapshot(folder,5);assert v['revision']==0 and not v['plans']
    assert len(list((folder/'background').glob('event-[0-9][0-9].json')))==1
    return ['native_failure_cached_without_recompute','parent_persistence_propagated','background_once_only_cadence','round_snapshot_no_implicit_plan','controller_not_mutated_by_submission']

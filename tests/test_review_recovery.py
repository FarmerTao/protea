import asyncio
import json
import threading
from concurrent.futures import ThreadPoolExecutor
import pytest
from tests.test_mv2_dream import rpc, service
from tests.test_dream_scheduling import open_session, add, schedule
from tests.test_cluster_worker import Backend
from protein_memory.memory.cluster_worker import run_once, abandon_batch


def test_dream_abandon_unblocks_only_new_evidence(service):
    open_session(service)
    add(service); add(service, 2)
    job = schedule(service)['job_id']
    rpc(service, 'dream_claim', {'request_id':'failed'})
    rpc(service, 'dream_finish', dict(job_id=job,outcome={'status':'failed','error':'timeout'}))
    assert schedule(service)['status']=='blocked'
    with pytest.raises(ValueError):
        rpc(service,'dream_abandon',dict(job_id=job,reason=''))
    ack=rpc(service,'dream_abandon',dict(job_id=job,reason='Reviewed ambiguous call; do not retry'))
    assert rpc(service,'dream_abandon',dict(job_id=job,reason=ack['reason']))==ack
    assert service.dream.get('result',job)['status']=='failed'
    assert schedule(service)['reason']=='no_new_evidence'
    add(service,3);add(service,4)
    new=schedule(service)
    assert new['status']=='queued' and new['job_id']!=job


def test_cluster_abandon_preserves_receipt_and_consumes_old_cases(tmp_path):
    b=Backend();b.fail=True
    with pytest.raises(RuntimeError):asyncio.run(run_once(b,tmp_path))
    path=next(tmp_path.glob('batch-*.json'));raw=path.read_bytes();old=json.loads(raw)
    abandon_batch(tmp_path,old['id'],reason='Reviewed; abandon without retry')
    assert path.read_bytes()==raw
    b.fail=False
    new=asyncio.run(run_once(b,tmp_path))
    assert not set(new['case_ids']) & set(old['case_ids'])
    assert len(b.calls)==2


@pytest.mark.parametrize('operation',['cluster_design_cases','refresh_interface_cases','rebuild_structure_view','create_design_family'])
def test_slow_operation_does_not_block_status(service,monkeypatch,operation):
    started=threading.Event();release=threading.Event()
    def slow(**args):
        started.set()
        assert release.wait(3)
        return {'id':'x'}
    monkeypatch.setattr(service.memories['agent'],operation,slow)
    with ThreadPoolExecutor(max_workers=2) as pool:
        future=pool.submit(rpc,service,operation,{})
        assert started.wait(1)
        try:
            assert pool.submit(rpc,service,'status').result(timeout=1)['write_blocked'] is False
        finally:release.set()
        future.result()


def test_unqualified_hits_cannot_starve_text_retrieval(service):
    m=service.memories['agent']
    for i in range(60):
        m._put('case',dict(id=f'bad-{i}',case_kind='protein_design_family',target='T',protocol='p',membership={}))
    for i in range(3):
        m.add_case(dict(id=f'good-{i}',target='T',protocol='p',content='interface'))
    hits=m.search_by_text('interface',top_k=3,target='T',protocol='p')
    assert len(hits)==3 and all(h['case_id'].startswith('good-') for h in hits)


def test_cluster_build_releases_state_lock_and_persists_afterwards(service,monkeypatch):
    from protein_memory.storage import design_family
    started=threading.Event();release=threading.Event()
    def build(*args,**kwargs):
        started.set();assert release.wait(3)
        return {'cases':[{'id':'native-case','content':'evidence'}],'clustering':{}}
    monkeypatch.setattr(design_family,'build_cluster_cases',build)
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending=pool.submit(rpc,service,'cluster_design_cases',dict(member_ids=['a'],title='x',definition='x'))
        assert started.wait(1)
        try:
            pool.submit(rpc,service,'remember',{'case':{'id':'concurrent','content':'ok'}}).result(timeout=1)
            pool.submit(open_session,service).result(timeout=1)
        finally:release.set()
        assert pending.result()['cases'][0]['id']=='native-case'
    assert rpc(service,'get',{'id':'native-case'})['content']=='evidence'


def test_abandon_rejects_active_dream_and_final_empty_stays_idle(service):
    open_session(service)
    rpc(service,'trajectory_close',{'session_id':'s1'})
    assert schedule(service)['reason']=='no_new_evidence'
    with pytest.raises(ValueError):rpc(service,'dream_abandon',dict(job_id='missing',reason='test'))


def test_long_rpc_budget_without_automatic_retry(monkeypatch):
    from protein_memory.integrations.harness import HarnessBackend
    import protein_memory.integrations.harness as module
    from io import StringIO
    b=object.__new__(HarnessBackend)
    b.project_id='p';b.agent_id='a';b.user_id='u';b.url='http://localhost';b.token='token';b.settings={}
    calls=[]
    def open_url(request,timeout):
        calls.append(timeout);return StringIO('{"result": {}}')
    monkeypatch.setattr(module,'urlopen',open_url)
    b._rpc('status');b._rpc('cluster_design_cases')
    assert calls==[180,600]

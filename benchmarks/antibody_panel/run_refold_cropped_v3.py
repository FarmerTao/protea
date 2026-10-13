"""One complex evaluation per completed CDR-only MPNN witness, never resample."""
import ast,asyncio,concurrent.futures,fcntl,hashlib,json,os,re,subprocess,time
from pathlib import Path
from benchmarks.antibody_panel.complex_refold import ComplexRefold
SOURCE=Path('/data/tyy/protea-antibody-panel-20261003')
ROOT=Path.home()/'.opendde_harness/protea/antibody-panel-20261004'
OLD=Path('/data/tyy/protea-diffusion-loop-20261003')

def run(pair):
 target,index=pair;out=ROOT/'refold-cropped-v3'/target;out.mkdir(parents=True,exist_ok=False)
 result=dict(target=target,scientific=False,pid=os.getpid(),status='waiting_for_original_mpnn',started_at=time.time());status=out/'status.json';status.write_text(json.dumps(result,indent=2));lock=None
 try:
  mp=ROOT/'mpnn-cropped-v1'/target
  deadline=time.monotonic()+900
  while True:
   info=json.loads((mp/'mpnn-status.json').read_text())
   if info['status']=='completed_validation_pending':break
   if info['status']=='failed' or time.monotonic()>deadline:raise RuntimeError('Original MPNN not available; no resampling')
   time.sleep(5)
  prep=json.loads((mp/'input.json').read_text());fa=mp/'output/seqs/complex.fa';lines=fa.read_text().splitlines()
  if len(lines)!=4 or not lines[0].startswith('>') or not lines[2].startswith('>'):raise ValueError('Ambiguous MPNN sample count')
  order=ast.literal_eval(re.search(r'designed_chains=(\[[^]]*\])',lines[0])[1]);parts=lines[3].split('/')
  if sorted(order)!=prep['designed_chains'] or len(order)!=len(parts):raise ValueError('MPNN chain labels differ')
  seqs=dict(prep['sequences']);changed=[]
  for ch,seq in zip(order,parts):
   if len(seq)!=len(seqs[ch]) or set(seq)-set('ACDEFGHIKLMNPQRSTVWY'):raise ValueError('Invalid MPNN sequence length or residue')
   for item in prep['mapping'][ch]:
    i=item['index']-1
    if seq[i]!=seqs[ch][i]:
     if not item['redesign']:raise ValueError('MPNN modified fixed framework')
     changed.append([ch,item['index']])
   seqs[ch]=seq
  proof={'sequences':seqs,'cdr_only_changes':changed,'mpnn_fasta_sha256':hashlib.sha256(fa.read_bytes()).hexdigest(),'mapping_source':str(mp/'input.json')}
  (out/'sequence-validation.json').write_text(json.dumps(proof,indent=2))
  gpu=subprocess.check_output(['nvidia-smi','-i',str(index),'--query-gpu=uuid','--format=csv,noheader'],text=True).strip()
  lock=(OLD/'leases'/(gpu+'.lock')).open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
  free=int(subprocess.check_output(['nvidia-smi','-i',gpu,'--query-gpu=memory.free','--format=csv,noheader,nounits'],text=True).strip())
  if free<60000:raise RuntimeError('Insufficient spare memory for complex refold')
  backend=json.loads((OLD/'frozen-v6/backend.json').read_text())['opendde_refold']
  result.update(status='running',gpu_uuid=gpu,free_mib=free,chains={k:len(v) for k,v in seqs.items()},model_calls=1);status.write_text(json.dumps(result,indent=2))
  r=asyncio.run(ComplexRefold(backend,gpu).predict(seqs,88500+index,out/'evaluation'))
  result.update(status='completed_audit_pending',result=r)
 except Exception as e:result.update(status='failed',error_type=type(e).__name__,error=str(e)[:600])
 finally:
  result['finished_at']=time.time();status.write_text(json.dumps(result,indent=2))
  if lock:lock.close()
 return result
if __name__=='__main__':
 (ROOT/'refold-cropped-v3').mkdir(exist_ok=False)
 with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:results=list(pool.map(run,[('PDL1',3),('IL7RA',4),('TNF',5)]))
 (ROOT/'refold-cropped-v3/report.json').write_text(json.dumps(results,indent=2))

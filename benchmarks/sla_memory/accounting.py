"""Reserve before call, charge before logging, canonical response+budget event."""
import dataclasses,time
from pathlib import Path
from .durable import append,PersistenceError

def attach(provider,budget,folder,identity):
 from benchmarks.agent_bias_trigger.run import loggable
 raw_call=provider.chat  # Deliberately bypass chat_with_retry.
 folder=Path(folder)
 async def recorded(*args,**kwargs):
  cap=budget.reserve(kwargs['max_tokens']);kwargs['max_tokens']=cap;kwargs['reasoning_effort']='off'
  call=budget.calls
  request={'at':time.time(),'identity':identity,'args':loggable(args),'kwargs':loggable(kwargs),'budget':budget.snapshot(),'call':call}
  try:
   append(folder/'model-transactions.jsonl',{'event':'reserved','call':call,'cap':cap,'request':request})
   append(folder/'provider-inputs.jsonl',request)
  except Exception as exc:
   budget.blocked=True;raise PersistenceError(5,"Model transaction persistence failed: "+str(exc)) from exc
  response=None;error=None
  try:
   response=await raw_call(*args,**kwargs)
   raw=loggable(response) if dataclasses.is_dataclass(response) or hasattr(response,'model_dump') else loggable(vars(response))
   usage=raw.get('usage')
   budget.consume_error(usage,cap) # Native usage once; unknown usage debits full cap.
   if type((usage or {}).get('completion_tokens')) is not int:budget.blocked=True
  except Exception as exc:
   budget.consume_error(None,cap);budget.blocked=True
   raw={'finish_reason':'error','content':str(exc),'usage':None};error=exc
  event={'event':'settled','call':call,'at':time.time(),'identity':identity,'response':raw,'budget':budget.snapshot(),'cap':cap}
  # Canonical event survives failures in projections. Never invoke provider again.
  try:
   append(folder/'model-transactions.jsonl',event)
   append(folder/'provider-outputs.jsonl',{'at':event['at'],'identity':identity,'response':raw,'call':call})
   append(folder/'model-budget.jsonl',{'at':event['at'],**budget.snapshot(),'call':call})
  except Exception as exc:
   budget.blocked=True;raise PersistenceError(5,"Model transaction persistence failed: "+str(exc)) from exc
  if error:raise error
  if budget.blocked or raw.get('finish_reason')!='stop' or raw.get('truncated'):raise RuntimeError('Provider failure/truncation/usage unavailable; no retry')
  return response
 provider.chat_with_retry=recorded
 return recorded

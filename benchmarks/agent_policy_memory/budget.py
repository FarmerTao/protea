"""Shared reported output budget; retries and repairs use the same account."""
class BudgetExceeded(RuntimeError):pass
class ProviderUsageError(RuntimeError):pass
class ProviderOutputTruncated(RuntimeError):pass

class ModelBudget:
    def __init__(self, output_limit=100000, call_limit=36, per_call=8000):
        self.output_limit,self.call_limit,self.per_call=output_limit,call_limit,per_call
        self.calls=self.completion_tokens=self.conservative_error_tokens=0
        self.blocked=False
    def available(self):
        return not self.blocked and self.calls<self.call_limit and self.completion_tokens+self.conservative_error_tokens<self.output_limit
    def reserve(self, requested):
        if not self.available():
            raise BudgetExceeded('Shared model budget exhausted or usage unavailable')
        cap=min(requested,self.per_call,self.output_limit-self.completion_tokens-self.conservative_error_tokens)
        if type(cap) is not int or cap<=0:raise BudgetExceeded('Invalid remaining token cap')
        self.calls+=1
        return cap
    def consume(self, usage, cap):
        n=(usage or {}).get('completion_tokens')
        if type(n) is not int or not 0<=n<=cap:
            self.blocked=True
            raise ProviderUsageError('Missing/invalid completion usage; further model calls blocked')
        self.completion_tokens+=n
    def consume_error(self,usage,cap):
        n=(usage or {}).get('completion_tokens')
        if type(n) is int and 0<=n<=cap:self.completion_tokens+=n
        else:self.conservative_error_tokens+=cap
    def snapshot(self):
        return {'recorded_calls':self.calls,'completion_tokens':self.completion_tokens,
                'conservative_error_tokens':self.conservative_error_tokens,'budget_debit_tokens':self.completion_tokens+self.conservative_error_tokens,
                'output_limit':self.output_limit,'call_limit':self.call_limit,'per_call':self.per_call,'blocked':self.blocked}

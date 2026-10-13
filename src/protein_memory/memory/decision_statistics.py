"""Grouped paired inference. SciPy is an explicit optional science dependency."""
from __future__ import annotations

import math


def paired_summary(values, *, alpha=.05):
    from scipy import stats
    xs = list(values)
    if any(type(x) not in (int, float) or not math.isfinite(x) for x in xs):
        raise ValueError('Only observed finite group effects are permitted')
    n = len(xs)
    mu = sum(xs)/n if n else None
    if n < 2:
        return dict(n=n, mean=mu, sd=None, ci=None, lower_one_sided=None, p_two_sided=None)
    sd = 0. if min(xs)==max(xs) else math.sqrt(sum((x-mu)**2 for x in xs)/(n-1))
    se = sd/math.sqrt(n)
    half = float(stats.t.ppf(1-alpha/2, n-1))*se
    lower = mu-float(stats.t.ppf(1-alpha, n-1))*se
    p = float(stats.ttest_1samp(xs, 0).pvalue) if sd else (1. if mu == 0 else 0.)
    return dict(n=n, mean=mu, sd=sd, ci=[mu-half, mu+half], lower_one_sided=lower,
                p_two_sided=p, positive_n=sum(x>0 for x in xs), negative_n=sum(x<0 for x in xs),
                zero_n=sum(x==0 for x in xs), alpha=alpha,
                assumption='conditionally independent generated inputs; approximate paired-mean Student t inference')


def required_groups(sd, *, delta=.03, alpha=.05, power=.8, maximum=384, minimum=64):
    """Fixed-N noncentral-t planning. A cap failure is not a powered experiment."""
    from scipy import stats
    if not math.isfinite(sd) or sd < 0 or delta <= 0:
        raise ValueError('Invalid planning effect/standard deviation')
    for n in range(2, maximum+1):
        cutoff = stats.t.ppf(1-alpha/2, n-1)
        achieved = 1. if sd == 0 else float(stats.nct.sf(cutoff,n-1,math.sqrt(n)*delta/sd)
                                            +stats.nct.cdf(-cutoff,n-1,math.sqrt(n)*delta/sd))
        if achieved >= power and n >= minimum:
            return dict(status='powered_under_planning_assumptions',n=n,sd=sd,delta=delta,alpha=alpha,
                        target_power=power,planning_power=achieved,minimum=minimum,maximum=maximum)
    return dict(status='required_sample_exceeds_cap',n=None,sd=sd,delta=delta,alpha=alpha,
                target_power=power,maximum=maximum)


def holm(pvalues, alpha=.05):
    ordered = sorted(enumerate(pvalues), key=lambda pair: pair[1])
    adjusted = [None]*len(pvalues)
    previous = 0.
    for j,(i,p) in enumerate(ordered):
        previous = max(previous,min(1.,p*(len(pvalues)-j)))
        adjusted[i] = previous
    return [dict(raw=p,adjusted=q,reject=q<alpha) for p,q in zip(pvalues,adjusted)]

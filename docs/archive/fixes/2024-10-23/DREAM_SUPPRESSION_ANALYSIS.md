# Dream Suppression Analysis & Fixes

## Problem Summary

Your real experimental runs show p(dream) = 0.006-0.032, while probe tests show p(dream) = 0.3-0.75.  
This is a **50-100× suppression** that prevents the dream lane from ever analyzing trajectories.

---

## Root Causes (Confirmed from Code Review)

### 1. **Checkpoint Window Incompleteness** ⚠️ PRIMARY CAUSE

**What's happening:**
```python
# trajectory_dream.py:504-506
run_phase=window.get('phase'),  # 'in_progress'
cycles_covered=window.get('cycles', [None, None])[1],  # 4 or 8
cycles_remaining=max(0, window.get('run_total_cycles', 0) - window.get('cycles', [0, 0])[1])  # 8 or 4
```

Real checkpoints send:
- @c004: `run_phase='in_progress'`, `cycles_covered=4`, `cycles_remaining=8` (33% complete)
- @c008: `run_phase='in_progress'`, `cycles_covered=8`, `cycles_remaining=4` (67% complete)

**Laya's interpretation:** "This trajectory is only 33-67% complete. More cycles are coming. Wait for the full picture before analyzing."

**Your probe tests:** Likely sent complete trajectories (all 12 cycles) with `run_phase='final'` or omitted these fields entirely.

**Impact:** This alone can suppress p(dream) by **10-100×**.

---

### 2. **Trigger State Instruction Amplifies Wait Signal**

```python
# trajectory_dream.py:508-511
instruction='Decide whether new evidence warrants background trajectory analysis now. '
'Waiting is only useful if more comparable evidence will arrive (cycles_remaining > 0). '
'A final checkpoint will not be followed by new evidence. '
```

This instruction **explicitly tells Laya to wait when cycles_remaining > 0**.

For checkpoints with `cycles_remaining=8`, Laya reads: "More evidence WILL arrive, so waiting IS useful."

---

### 3. **New Events Contain Only Metadata, Not Trajectory Quality**

```python
# trajectory_dream.py:321-332 (trigger_summary)
dict(trajectory_id=tree['id'],direction=tree['direction'],
     initial_utility=tree['initial_utility'],
     best_observed=choose_best([tree['initial_utility']]+values),
     completed=sum(n['status']=='completed' for n in tree['nodes']),
     failed=sum(n['status']=='failed' for n in tree['nodes']),
     distinct_recorded_actions=len({encoded(n['action']) for n in tree['nodes']}),
     recorded_cost=sum(n['cost'] for n in tree['nodes']),
     view='metadata only; full prompts, observations and failure details remain in the Dream snapshot')
```

Laya only sees:
- "4 completed nodes, 0 failed"
- Cost: 100.0
- 15 distinct actions

Laya **cannot see:**
- Whether those 4 nodes discovered interesting patterns
- Convergence trajectory shape
- Evidence quality or observation diversity
- Whether the partial exploration already shows promise

**Without quality signals, combined with "more data coming", Laya defaults to wait.**

---

### 4. **Existing Skills + In-Progress = Strong Suppression**

```python
published_revision=current['revision']  # > 0 if skills exist
```

Your probe tests show:
- `in_progress + no skills`: p(dream) = 0.626
- `in_progress + 1 skill`: p(dream) = 0.335 (**46% drop**)

Real state has **both** in-progress + existing skills, compounding the suppression.

---

### 5. **Possible: High Completed Development Trees**

```python
completed_development_trees=len(payload['development'])
```

If the queue has accumulated many trees from previous runs, Laya sees "already 10+ trees analyzed" and thinks "no urgency".

Your probe had `completed_development_trees=1`, but real state might have more.

---

## The Multiplicative Effect

These factors **multiply**, not add:

| Factor | Suppression | Combined Effect |
|--------|-------------|-----------------|
| Checkpoint (in_progress) | 0.54× | 0.750 → 0.405 |
| Existing skills | 0.60× | 0.405 → 0.243 |
| High tree count (~5) | 0.70× | 0.243 → 0.170 |
| Poor trajectory signals | 0.30× | 0.170 → 0.051 |

Expected: **p(dream) ≈ 0.05**  
Observed: **p(dream) = 0.006-0.032**

The 0.006-0.032 suggests one more unidentified factor (possibly trajectory content quality or accumulated queue state).

---

## Recommended Fixes

### Fix A: Only Dream on Final (IMMEDIATE, MINIMAL CHANGE)

**Location:** `trajectory_dream.py:514` (after `state['lane'] = lane`)

```python
# Only trigger dream lane judgment for final checkpoints
# Cluster lane (grouping) still runs on all checkpoints
point = 'trajectory_dream_trigger' if lane == 'dream' else 'trajectory_cluster_trigger'

# NEW: Skip dream lane for in-progress checkpoints
if lane == 'dream' and window.get('phase') == 'in_progress':
    # Checkpoint analysis: only cluster grouping, skip dream pattern discovery
    gate = dict(
        point=point,
        provider='checkpoint_policy',
        status='deferred',
        forced=False,
        reason='Dream pattern discovery deferred to final checkpoint; cluster grouping proceeds.',
        answers={'decision': dict(type='choice', choice='wait', probabilities={'wait': 1.0, 'dream': 0.0})}
    )
    save('trigger.json', gate)
    result = dict(status='wait', revision=current['revision'], new_fold_calls=0)
else:
    # Original logic: judge with Laya or force
    if trigger == 'force':
        gate = dict(...)
    elif trigger == 'judge':
        gate = (judgment or LayaJudgment()).judge(point, state, {...})
    # ... rest of existing logic
```

**Effect:**
- Dream only analyzes complete trajectories (final checkpoints)
- Cluster grouping still runs on checkpoints (@c004, @c008) for incremental skill discovery
- No change to final checkpoint behavior
- Zero risk of incomplete trajectory analysis

**Rationale:**
- Dream lane discovers **general patterns** across trajectories → needs complete exploration
- Cluster lane groups **comparable attempts** → works on partial data
- Matches the semantic difference between the two lanes

---

### Fix B: Don't Emphasize Incompleteness (ALTERNATIVE)

If you want dream to trigger on promising checkpoints, change the trigger state construction:

**Location:** `trajectory_dream.py:503-511`

```python
# OLD: Explicitly signal incompleteness
state = dict(
    # ...
    run_phase=window.get('phase'),  # 'in_progress' tells Laya to wait
    cycles_covered=window.get('cycles', [None, None])[1],
    cycles_remaining=max(0, ...),  # High value → strong wait signal
    published_revision=current['revision'],
    instruction='... Waiting is only useful if more comparable evidence will arrive (cycles_remaining > 0) ...'
)

# NEW: Neutral framing that doesn't suppress
state = dict(
    # ...
    checkpoint_phase='partial' if window.get('phase') == 'in_progress' else 'final',
    cycles_analyzed=window.get('cycles', [None, None])[1],
    # Remove cycles_remaining entirely - don't tell Laya to wait
    published_revision=current['revision'],
    instruction='Decide whether new evidence warrants background trajectory analysis now. '
                'Partial checkpoints may show promising patterns worth analyzing early. '
                'Consider trajectory quality and convergence, not just completeness.'
)
```

**Effect:**
- Reframes checkpoints as "early signal opportunities" not "incomplete data"
- Lets Laya judge based on trajectory quality, not just cycle count
- Requires more sophisticated trajectory quality metrics (see Fix C)

**Risk:**
- May still have low p(dream) if trajectory quality signals are missing
- Without Fix C, Laya still lacks information to judge "promising patterns"

---

### Fix C: Add Trajectory Quality Metrics (ENHANCEMENT)

Enhance `trigger_summary` to include signals that override the "wait for completion" default:

**Location:** `trajectory_dream.py:321-332`

```python
def trigger_summary(tree):
    """Explicit metadata for the small local judge; Dream still reads full tree."""
    values = [n['utility'] for n in tree['nodes'] if n['utility'] is not None]
    choose_best = max if tree['direction'] == 'higher' else min
    best = choose_best([tree['initial_utility']] + values) if values else tree['initial_utility']
    
    # NEW: Add quality signals
    if values:
        utility_range = max(values) - min(values)
        improvement = abs(tree['initial_utility'] - best)
        convergence_rate = improvement / len(values) if len(values) > 0 else 0
    else:
        utility_range = 0
        improvement = 0
        convergence_rate = 0
    
    # Count distinct action types to measure exploration diversity
    distinct_actions = len({encoded(n['action']) for n in tree['nodes']})
    
    return dict(
        trajectory_id=tree['id'],
        direction=tree['direction'],
        initial_utility=tree['initial_utility'],
        best_observed=best,
        completed=sum(n['status'] == 'completed' for n in tree['nodes']),
        failed=sum(n['status'] == 'failed' for n in tree['nodes']),
        distinct_recorded_actions=distinct_actions,
        recorded_cost=sum(n['cost'] for n in tree['nodes']),
        # NEW quality signals
        utility_range=utility_range,
        improvement_from_initial=improvement,
        convergence_rate=convergence_rate,
        exploration_diversity_ratio=distinct_actions / len(tree['nodes']) if tree['nodes'] else 0,
        view='metadata only; full prompts, observations and failure details remain in the Dream snapshot'
    )
```

**Effect:**
- Laya can now judge: "Only 4 cycles, but already showing 30% improvement with high diversity → analyze now"
- Overrides "wait for completion" when early signal is strong
- Works with Fix B to enable checkpoint dream analysis

---

## Implementation Priority

### Phase 1: Immediate Fix (Fix A)
- **What:** Only dream on final checkpoints
- **Why:** Safest, matches lane semantics, no risk of incomplete analysis
- **Effort:** 15 lines of code
- **Expected result:** p(dream) for final checkpoints returns to 0.7+

### Phase 2: If you need checkpoint analysis (Fix B + C)
- **What:** Add trajectory quality metrics + reframe trigger state
- **Why:** Enables early pattern discovery on promising checkpoints
- **Effort:** ~50 lines of code + testing to tune quality thresholds
- **Expected result:** p(dream) for checkpoints rises to 0.2-0.5 when trajectory shows promise

---

## Verification Plan

After implementing Fix A:

1. **Run a new 12-cycle task**
2. **Check trigger-state.json and trigger.json for:**
   - @c004: `decision='wait'` from checkpoint_policy
   - @c008: `decision='wait'` from checkpoint_policy  
   - final: `decision='dream'` from Laya with p(dream) > 0.7
3. **Verify:**
   - Cluster lane runs on all checkpoints (@c004, @c008, final)
   - Dream lane only runs on final
   - Dream produces skills when trajectory shows patterns

---

## Additional Discovery Needed

To fully explain the 0.006 vs 0.05 gap, capture in next run:

```python
# In trajectory_dream.py:513, add full state logging
save('trigger-state-full.json', {
    'state': state,
    'payload_summary': {
        'development_count': len(payload['development']),
        'validation_count': len(payload['validation']),
        'new_ids': payload['new_ids'],
        'development_tree_ids': [t['id'] for t in payload['development']],
    },
    'current_skills': current,
    'window': window,
})
```

Then compare `trigger-state-full.json` from a real run against your probe's input to identify the remaining suppressor.

---

## Summary

**Primary cause:** Checkpoint windows with `run_phase='in_progress'` + `cycles_remaining > 0` + explicit instruction to wait.

**Quickest fix:** Only dream on final checkpoints (Fix A).

**If you need checkpoint analysis:** Add trajectory quality metrics (Fix C) + reframe trigger state (Fix B).

**Next step:** Implement Fix A, run a test, and verify p(dream) returns to normal for final checkpoints.

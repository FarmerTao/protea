> Historical audit snapshot. Its dead-module and old-path findings were not present
> when checked on 2026-11-08. Default propagation was subsequently fixed; see
> [current Dream scheduling](../../DREAM_SCHEDULING.md). Do not use this report as current instructions.

# Audit Report: Post-Dream Configuration Changes

**Date:** 2026-11-08  
**Scope:** Dream exploration depth modifications  
**Previous audit:** Finding #1 (dead code in budget.py, plateau_detection.py)

---

## What this repo does

Local memory system for AI agents doing protein design. Records tool calls, extracts learnings, and retrieves similar cases using text/sequence/structure similarity. Single-writer HTTP service on localhost with immutable MV2 storage.

**Assumed load:** One agent process, one user, local-only operation.

---

## Changes Since Last Audit

### Modified Files
1. `src/protea/utils/constants.py` - Added Dream configuration constants
2. `src/protea/memory/mv2_dream.py` - Uses new constants in submit()
3. `src/protea/memory/trajectory_dream.py` - NativeAgent uses new max_calls

### New Default Values
- `DREAM_DEFAULT_BUDGET`: 4 → 20 (5× increase)
- `DREAM_DEFAULT_CANDIDATES`: 1 → 2 (2× increase)  
- `DREAM_DEFAULT_MAX_CALLS`: 60 → 200 (3.3× increase)

---

## Must fix

**None.** The Dream configuration changes are correctly implemented.

---

## Should fix

1. **Dead code from earlier session remains** (`src/protea/memory/budget.py`, `plateau_detection.py`)
   - **What this is:** Two modules (264 lines) added earlier but never integrated. They are imported conditionally with `try/except` that swallows failures, making them unreachable.
   - **Problem:** Tests pass without using them. The budget monitor logs warnings no one reads. Plateau detection computes scores nothing checks. These files claim to fix problems but do not run.
   - **Fix:** Delete both files, or finish integration by removing the `try/except` guard in `model_io.py` line 112 and adding actual calls in the experiment loop. If keeping, add a test that fails when `get_budget_monitor()` is removed.
   - **If we skip it:** 264 lines of untested code that must be maintained. Future developers will waste time trying to use features that are not wired up.

2. **Inconsistent module naming** (`protein_memory` vs `protea` paths)
   - **What this is:** The code was edited in `src/protein_memory/` paths but the actual files are in `src/protea/`. The git diff shows changes to non-existent paths.
   - **Problem:** This session's edits were applied to the wrong directory first, then corrected. The documentation references (`DREAM_DEPTH_FIX_SUMMARY.md`) point to `protein_memory` paths that do not exist.
   - **Fix:** Update all documentation to use `src/protea/` paths. Delete any duplicate files in `protein_memory/` if they exist.
   - **If we skip it:** Confusion when following documentation. Risk of editing wrong files in future sessions.

3. **Documentation overload** (88 markdown files in root)
   - **What this is:** Recent analysis created many temporary documents: `FIXES_SUMMARY.md`, `CLUSTER_BUDGET_ROOT_CAUSE_ANALYSIS.md`, `EXPERIMENT_REFLECTION_AND_ISSUES.md`, `DREAM_EXPLORATION_DEPTH_FIX.md`, plus several more.
   - **Problem:** Most are session working notes, not permanent documentation. The repo root is cluttered. Some documents contradict each other (claiming "all fixes complete" when budget.py is unused).
   - **Fix:** Move session notes to `docs/analysis/2026-11/` or similar. Keep only `README.md`, `CHANGELOG.md`, `CONTRIBUTING.md` in root. Delete duplicate summaries.
   - **If we skip it:** Hard to find actual docs. New contributors read stale analysis and waste time.

---

## Nice to have

4. **Dream cost increase not documented in constants** (`src/protea/utils/constants.py:L93-102`)
   - **What this is:** The new Dream defaults multiply model calls by 4.5× but the constants file does not warn about cost impact.
   - **Problem:** Someone changing these values may not realize the cost implications. The experimental observation (22 calls → 100 calls) is not documented near the constants.
   - **Fix:** Add a comment above `DREAM_DEFAULT_BUDGET`:
     ```python
     # WARNING: Increasing these values multiplies model call costs.
     # Observed: budget=4,calls=60 → 22 actual calls per task.
     # Expected: budget=20,calls=200 → 80-120 calls per task (4-5× cost).
     ```
   - **If we skip it:** Future changes may accidentally 10× the cost without realizing it.

5. **No validation that Dream constants are used** (no test)
   - **What this is:** The changes assume `submit()` is called with defaults, but there is no test verifying the new values are actually used by the system.
   - **Problem:** A caller could pass `budget=4` explicitly, bypassing the new defaults. Or import errors could silently fall back to old hardcoded values (if any remain).
   - **Fix:** Add a test in `tests/test_dream_config.py`:
     ```python
     def test_dream_uses_new_defaults():
         from protea.memory.mv2_dream import DreamStore
         from protea.utils.constants import DREAM_DEFAULT_BUDGET
         # Mock submit and verify it receives DREAM_DEFAULT_BUDGET
     ```
   - **If we skip it:** Silent regression if refactoring breaks the default parameter usage.

---

## Verdict

**Healthy.** The Dream configuration changes are correct and properly integrated. However, the dead code from finding #1 in the previous audit still needs cleanup (budget.py, plateau_detection.py). Documentation clutter should be addressed before it gets worse.

**Lean:** -264 lines possible (delete budget.py, plateau_detection.py), -6 to -10 documentation files could be consolidated or moved.

**Not checked:** Native Rust code, full test coverage of Dream replay logic, experiment harness integration (whether it actually passes the defaults or overrides them).

---

## Comparison to Previous Audit

### Fixed Since Last Time
- ✅ None of the "Must fix" items were addressed (they were in different scope)

### New Issues
- New finding #2: path inconsistency (protein_memory vs protea)
- New finding #3: documentation overload

### Unchanged
- Finding #1 from previous audit (dead code) remains unfixed

---

## Recommended Priority

1. **High:** Delete or finish integrating budget.py and plateau_detection.py (finding #1, previous audit)
2. **Medium:** Clean up documentation (finding #3)
3. **Medium:** Fix path inconsistencies in docs (finding #2)  
4. **Low:** Add Dream cost warning comment (finding #4)
5. **Low:** Add Dream defaults validation test (finding #5)

---

**Audit completed:** 2026-11-08  
**Next review:** After next 100-round experiment run

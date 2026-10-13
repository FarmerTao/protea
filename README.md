# PROTEA — protein design memory

Current code: `/data/tyy/dev/protein_memory`. New work uses the entry below.
The five responsibilities remain: working state, immutable experiences,
conditional knowledge, reusable procedures, and governance across them.

## One current entry

```bash
PYTHONPATH=src python -m protein_memory.current tools
PYTHONPATH=src python -m protein_memory.current --scope PROJECT --everos-url URL recall < request.json
```

New package installs map `protein-memory` to this CLI. Existing installed console
scripts and running services are not rewritten by a source edit. For immediate
use, run the module command above. JSON tool payloads use the advertised schema;
`manage` receives `{ "action": "...", "data": { ... } }`.

Python integrations use `protein_memory.adapters.current_tools.AgentTools(store)`.
The current surface is **remember, recall, get, checkpoint, context, sync, status,
manage, export_skill**. The supplied store retains its identity, project and native
EverOS connection; this adapter does not create a parallel memory bank.
Native conversation interfaces and sequence/structure retrieval remain available.
The current API does not expose automatic `maintain` → old consolidation, generic
`consult` suggestions, or a menu of historical `evolve` algorithms.

## Design loop

1. Construct conditioning context (target, fixed/redesigned regions, actual input
   artifacts, evaluator); a parent is optional and must be actually consumed.
2. Retrieve prior design cases with sources, outcomes and counterexamples.
3. Let the design Agent choose an operation or an optional bias.
4. Evaluate with the registered tools and retain every attempted slot and failure.
5. Update conditional hypotheses only from completed evidence.

### Current experimental bias path

`src/protein_memory/memory/design_bias.py` owns the shared H7 bias schema,
Agent prompts, editable-position checks, evidence-ID checks, sampler conversion
and isolated ledger. `benchmarks/agent_bias_v1` owns the registered experiment,
tool execution, Laya/Dream scheduling and budget. Its `bias.py` is an import shim,
not a second implementation. Existing frozen experiment copies remain unchanged.

Agent-authored preferences use `b = temperature * strength * log(weight)` for
MPNN. The Agent may decline them. Relative weights are **sampling preferences**,
not measured success probabilities. Candidate versions are not automatically
validated or published. Laya/Dream remain in the explicit full-system runner;
ordinary conversations do not trigger them. The current simplified CLI does not
claim to expose that experimental lifecycle as a production API.

## What the evidence supports

- Historical text access improved A20 in three same-target warm-start repeats
  (mean 13.62% lower); this does not prove unseen-target generalization.
- Native sequence/structure retrieval is retained as a core research capability;
  a stable advantage over strong text memory has not been established here.
- Old broad residue-class tips and replay preferences have not shown reliable
  improvement and are excluded from the new default Agent interface.
- The latest Agent-learned amino-acid bias is **experimental**, not proven useful.
- Provenance, identity isolation and budget checks have engineering evidence;
  passing these checks is not biological efficacy.

## Compatibility and reproduction

Historical algorithms, old import aliases and benchmark launchers are not current
API choices. They remain in place because registered H5 work still hashes main
source files. H6/H7 run isolated snapshots. Do not delete or migrate those bytes
while their registrations are active. Never rerun a historical launcher as part
of upgrading the API.

`protein-memory-legacy` (after install), or `python -m protein_memory`, explicitly
accesses the old interface. Native backend setup and historical API documentation
are preserved in [the legacy guide](docs/LEGACY_GUIDE_20261005.md); its former
candidate-promotion and gate descriptions do not define current defaults.

See [the simplification record](docs/SIMPLIFICATION_20261005.md) for the exact
boundary and remaining cleanup. No experiment, raw evidence or negative result
is deleted by this change.

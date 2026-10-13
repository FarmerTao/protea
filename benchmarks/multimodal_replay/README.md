# Native multimodal retrieval and Dream development

This module uses real MMseqs2 `easy-search` and Foldseek `easy-interfacesearch`.
It keeps the fixed five-case PDL1 library, whole selected texts, local contact
cards, complete private feedback and strict action catalog.

The result root is `/data/tyy/protea-multimodal-replay-h16-20261008` on zkln-04.
Authoritative editable source is
`/data/tyy/dev/protein_memory/benchmarks/multimodal_replay` on zkln-08.
H15 execution code and results stay sealed. This module does not launch a GPU
campaign, call a native LLM, or refold a protein as a side effect of import.

## Entry points

- `python -m benchmarks.multimodal_replay.retrieval prepare --source H15_ROOT --work NEW_DATA_ROOT`
- `python -m benchmarks.multimodal_replay.retrieval retrieve --work NEW_DATA_ROOT --mmseqs MMSEQS_BIN --foldseek FOLDSEEK_BIN`
- `python -m benchmarks.multimodal_replay.retrieval render --work NEW_DATA_ROOT` re-renders existing native evidence, with no tool rerun.
- `python -m benchmarks.multimodal_replay.development --source H15_ROOT --work NEW_DATA_ROOT` writes historical support/negative-rule diagnostics on the server.
- `python -m benchmarks.multimodal_replay.checks --work NEW_DATA_ROOT` performs CPU behavior checks and an explicitly labeled fake-session capture through the real Design entry point.

Use the inherited H15 Python dependencies; put this runtime first in PYTHONPATH.
All outputs must be under `/data`. Native output directories and the captured
input witness refuse accidental overwrite. Preserve a failed/older engineering
attempt under a distinct name before a corrected check.

## Interfaces

`integration.load_history(work)` returns native-ranked whole cases/cards and
the selected MMseqs2 CDR/Foldseek interface evidence.
`integration.new_controller(seed, query_sha256)` creates an isolated controller;
`design_with_native_history(...)` routes this history into the existing Design
function. The caller must retain its own controller, budget, prefix and RNG.
The new controller deduplicates action/fixed-query recommendations without
resetting their two-test allowance. Ordinary Design choices can still select
those actions, with separate attribution.

`dream.exact_replay` permits only a unique observed context/action outcome.
Missing or multiple outcomes stop the replay as UNSUPPORTED. The registered
prototype policies are fixed executable choices, not LLM-generated code.
`select_policy` requires complete common support and disjoint world IDs, keeps
the incumbent on insufficient support, and never deploys a policy. It does not
certify lineage independence or live benefit. Its paired-reward objective differs
from Dream-RSI's historical normalized quality/cost objective.

The original single-observation stop candidate is preserved only for development
diagnostics and is not used to schedule tests. One negative/nonadmitted result
does not cancel the bounded second replication. Two observations do not certify
a reusable Skill. Full failures, zero/negative rewards and mixed signs persist.

## References

- Dream-RSI v2: https://arxiv.org/html/2609.14858v2
- Official Dream-RSI repository, code marked pending release at implementation: https://github.com/zhengkid/Dream-RSI
- MMseqs2 official guide: https://github.com/soedinglab/MMseqs2/wiki
- Foldseek interface documentation: https://github.com/steineggerlab/foldseek#interface

The native implementations and role parser reuse conventions from this project's
`protein_memory.retrieval.protein` and `agent_structure_factorial.features`.
The reveal-only replay contract follows the existing `tree_replay/replay.py`.

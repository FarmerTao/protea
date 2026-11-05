# EverAlgo source fork

Upstream: https://github.com/EverMind-AI/EverAlgo
Commit: `7398133c673333abe6043360fd385cedcc04b57d`
License: Apache-2.0; full license is in `../../licenses/everalgo/LICENSE`.
`everalgo.json` records the original path and SHA-256 of each copied source file.

This directory is included in the protein-memory distribution. There is no
`everalgo-*` package dependency or runtime download. Python algorithms are integrated directly into the project modules listed in
`everalgo.json`. The complete upstream checkout used for this
import is retained in the task workspace under
`implementations/everalgo-adoption-20261104/upstream`.

Modifications, 2026-11-04:

- Rebased absolute imports into the private namespace; no sys.path injection.
- Added `AgentCaseExtractor.aextract_evidence` and
  `AgentSkillExtractor.aextract_evidence` to the upstream extractor classes.
  These follow the upstream single-call, structured-output, no-internal-retry
  path and use its LLMMessage, paragraph assembly, StrictOutputModel and
  parse_reply implementations.
- Added citation-bearing protein output types in `evidence_replies.py`.
- Added `prompts/protein_evidence.py`, adapted from upstream case compression,
  skill success and failure principles. The skill quality guidance retains an
  upstream excerpt; the domain constraints deliberately replace the upstream
  output skeleton and success-based promotion rule.

The evidence entry points consume aggregated observations, not MemCell chat trajectories.
They do not pass through the upstream chat complexity gate, tool-output trimming,
quality-score filtering, confidence maintenance or add/update/retire application.
Those original APIs remain source-available; do not claim those algorithms are
used by the evidence entry points. Domain skill proposals remain unvalidated and
must pass the host's evidence checks before persistence. Skill revision/selection
and storage stay in the host; this fork does not own business state.

Native conversation flows additionally call the original boundary, user-memory
and agent-memory APIs. Generic semantic grouping calls cluster_by_geometry;
biological gates remain in the host. User-memory imports are also rebased into
the private namespace.
No EverAlgo rank/retrieval package was imported. MV2 owns retrieval; Foldseek and
MMseqs2 own protein structure and sequence operations.

Dream extension (2026-11-04): evidence_replies adds strict Dream candidate/policy
identity wrappers. Dream calls the existing aextract_evidence skill entry point;
its replay and scientific evidence checks remain host responsibilities.

Unified AgentCase extension (2026-11-05): the same aextract/aextract_with_reason
methods accept optional verified protein evidence and emit the same AgentCase
with protein products and a citation-bearing narrative. General trajectory gates
are unchanged. Protein extraction requires host evidence validation/review instead
of artificial chat rounds. Skill prompting and maintenance retain deterministic
source applicability and require protein evidence review. These are local domain
adaptations, not upstream biological validation algorithms.

Native integration, 2026-11-05: algorithms moved into memory/agent, memory/user,
memory/boundary, retrieval/clustering, llm, schemas, utils and testing. There is
no private vendor namespace or compatibility wrapper. Original copyright and
source hashes are retained; local hashes track the integrated files.

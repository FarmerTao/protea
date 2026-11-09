# Scientific adapter contract (integration pending)

The Harbor custom agent must invoke the frozen OpenDDE workflow, not a generic terminal solver. Before execution it must verify LAUNCH_DISABLED is absent, approved launch receipt exists, all source/image hashes match, and per-trial isolation exists.

Inputs: task case.json, fixed model settings, read-only shared-parent receipt with seed/sequence/protocol/structure hashes and score, credential file provided at runtime. No credential in task directory.

Feature switches: none disables all Protea retrieval/ingestion/Dream; cases enables case ingestion/retrieval but suppresses learned skills and Dream; cases_skills enables native skills without Dream jobs; full enables all. Existing built-in design skills stay identical in all arms. A boolean configuration alone is insufficient: acceptance requires traces proving each intervention.

Outputs: trace/progress, complete tool/LLM receipts, observation sequence IDs, round membership, gate verdict, actual compute scores, request and exposure audit. An independent collector writes trusted/results.json (read-only to agent) matching tests/verify.py. The collector recomputes cumulative best from evaluator scores, includes shared parent, rejects fabricated/missing scores, and retains failed/censored attempts. The verifier does not trust agent summary scores.

No automatic unknown-result paid retries. A supervisor owns exact task IDs/PIDs/container labels. At105min request cooperative stop; at120min record censored state and unknown outcomes before terminating owned processes. Never kill unrelated jobs. Paired arms allocated simultaneously or balanced across GPU/time blocks; record contention.

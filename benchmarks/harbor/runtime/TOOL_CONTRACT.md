# Shared protein-tool contract

Both harnesses must call the same frozen backend and evaluator. No harness-specific score transform or silent backend fallback. Each request carries trial_id, seed, round, candidate_id, sequence and protocol hash; every response carries service receipt ID, status, duration, artifact hashes, raw metrics and gate verdict. Sequence duplicates are permitted and counted; candidate IDs must be unique.

- sequence_design: identical available generation algorithms and mutation constraints; record algorithm/parameters, parent ID and output sequences.
- structure_predict: same weights/digest, fold seed, target chains/hotspots, MSA policy and numerical settings; return structure hash and receipt.
- structure_score: independently compute fixed objective/gates; no agent-authored score accepted.
- case_recall / skill_recall: identical Protea RPC semantics, top_k bounds, identity/project and query bindings. Disable calls and injection in none; implement component exclusions in the other arms. Record calls even when zero matches, filtering reasons and errors.
- skill use: distinguish catalog visibility, prompt injection, explicit loading and actual tool actions; keep builtin protein skills identical across harnesses.

Use independent service-side append-only evaluator receipts. Agent cannot write /trusted or verifier code. Harbor-mounted host collector exports trusted/results.json after checking task identity, receipts, source and parent hashes. Physical binding affinity is not measured by this benchmark.

Pi adapter must expose the tools through a pinned Pi extension/agent-core integration and own its loop. It must not invoke OpenDDE's entire design agent behind one tool. OpenDDE remains a separate orchestration condition. Differences in system prompts, reflection, planning and context management are recorded as harness factors, not hidden as memory effects.

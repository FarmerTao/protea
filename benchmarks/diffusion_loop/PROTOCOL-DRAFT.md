# Agentic protein design loop: diffusion memory pilot

Status: prospective protocol; NOT frozen and NOT scientifically launched. This document replaces the prior layered draft. Registration must bind exact artifacts before execution.

## Question and comparison
Does full protein memory (Laya and Dream enabled) improve computational designability over strong text memory in an otherwise identical agentic design loop? Primary comparison: text versus full. A current-session-only none arm is auxiliary. This is one development pilot, not proof of stable benefit, independent generalization, or biological stability.

## Task and actual tools
Design a 100-residue, single-chain, generic nonfunctional monomer. No antibody/binder/pathogen objective. The concrete generation backend is BoltzGen 0.3.1, followed by official ProteinMPNN and an independent Harness sequence-only monomer refold. Do not label BoltzGen as RFdiffusion. Actual tool, checkpoint, source, model and configuration identities must be frozen and shared across arms. Refold receives no generated structure template or MSA; compare generated and refolded structures only after evaluation.

## Four logical roles per round
1. Parent selection: one structured Agent call chooses a valid member of the evaluated population. The selected artifact and SHA must be consumed by the generator.
2. Design search: query memory for this selected parent, route/load optional methods, then invoke tools. Two backbone proposals use that parent. Allowed redesign regions are A21–40, A41–60 or A61–80; length100 and50denoising steps are fixed. MPNN temperature may be0.1,0.2 or0.3. Every arm has identical tools and parameter choices.
3. Evaluation: actual ProteinMPNN sequences are independently refolded, matched to actual structure atoms and scored with native confidence and Kabsch CA RMSD. Record failed stages explicitly.
4. Optional reflection: the Agent records a next-round plan. That plan enters the following parent-selection and design inputs. All arms have the same reflection opportunities and host-model budgets.

These are logical roles, not a claim that four separately trained models are required. Advice is optional; Agent decisions are not overwritten. The common Agent step cap includes memory tool interactions, whose overhead is logged; full gets no hidden extra host-model budget. Advice already in a prompt is offered evidence. An explicit load request is recorded separately and does not prove causal adoption or first exposure.

## Initial population and historical memory
A separate fixed calibration session has at most4backbone attempts,8MPNN sequence attempts and8refolds, including failures. Freeze every calibration outcome before arm assignment; do not select only successes or replenish failed slots. P0 is the declared evaluated current population shared by all arms. H is the frozen history pool given to text/full. Enumerate any P0/H overlap: none sees P0 current state but not cross-session trajectories. If calibration cannot produce any valid evaluated P0, record task-construction failure and do not resample.

Text/full use the same native historical retrieval query, frozen top-k rule, candidate pool and factual budget; save actual returned IDs and input text. Full additionally receives typed protein relationships, Laya judgments and eligible committed Dream methods. This compares complete systems and does not isolate a single component. None retains necessary current-session state. Scopes are independent and may not read another arm's evolving history.

## Fixed prospective budget
Each arm:4rounds ×2backbone slots ×2sequence slots =8backbones,16MPNN sequences and16refolds maximum. Three-arm total24/48/48; with calibration28/56/56. Preparation smoke is separately recorded and excluded from efficacy evidence. Use fixed registered seeds, no redraws, replacement runs, outcome-based stopping or budget expansion. Missing and failed slots remain in the16-slot denominator. Shared GPU queue time is recorded separately and is not algorithmic speedup.

Full may run event review/Dream after rounds2and3 and one final offline consolidation. Only completed past episodes may be read; no look-ahead. A final offline method cannot affect finished decisions. The formal procedure-v6 lifecycle handles generation, Laya review, family/version update and publication. Valid hold is allowed; transport/schema failures are errors, never hold. Proposed, committed, offered, mentioned, selected and action-compatible events are distinct. Do not require publication as a favorable-outcome launch filter.

## Outcomes
Primary: proportion of all16allocated sequence slots whose independently refolded native atom-mean pLDDT is at least80/100 and generated-versus-refolded CA RMSD at most2Å. Native confidence field, scale and producer version must be verified before freezing. These thresholds operationalize computational self-consistency, not measured foldability.

Secondary: every confidence/RMSD point, quality-qualified best-so-far trajectory, sequence and backbone diversity, exact current/history repeats, selected parents/operators, failures, generated/offered methods, real GPU time, wall time, queue time, Agent/memory/model calls and token cost where available. Keep all arms and failed outcomes. No significance or stable-benefit claim from one trajectory per arm.

## Environment and launch gates
- Readable public checkpoints and dependency versions; declarative environment spec and canonical hash ledger.
- Seeded GPU kernel witness and real parent-conditioned generation → MPNN → independent refold with file SHA, sequence identity, native metric contract and strict artifact validation.
- Actual Agent tool dispatch and production HTTP memory scope/read/write/Laya/generation preflight. Synthetic engineering fixtures are labeled and cannot substitute for real GPU evidence.
- Independent reviewer follows the documented invocation; no hidden fixes in the review.
- Freeze P0/H, seeds, source/config/checkpoint manifests, budget, endpoints and independent identities.
- Fresh resource check and lease before starting; shared GPU use is authorized: >=24000MiB free in3fresh samples, UUID-bound own lease, occupancy recorded, no preemption or machine10. One launcher owns scientific dispatch; output existence forbids restart.

CPU tests alone do not satisfy these gates. No task/PID or performance claim until actual launch is verified.

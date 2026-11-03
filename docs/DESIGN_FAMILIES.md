# Interface-cluster cases — supersedes manual family membership

A design observation records a generated sequence/complex and its outcome. A
protein_design_family case is valid ONLY when membership comes from Foldseek's
native `easy-interfacecluster` output. A generation batch, common strategy,
sequence match, text similarity or a hand-selected list is not a case criterion.

Full archived complexes are copied byte-for-byte into the native tool input.
Foldseek itself creates and clusters interfaces. There is no custom interface
crop, no custom complete-link step and no text/sequence fallback. Native set-cover
membership is representative-based, NOT an all-pairs similarity guarantee.

## API

```python
result = memory.cluster_design_cases(
    member_ids=["observation-a", "observation-b", "observation-c"],
    title="IL6 interface class",
    definition="Complete input cohort; actual membership is native interface clustering",
    interface_min=0.5,
    residue_mapping_confirmed=False,
)
# result["cases"]: one persisted case per native output cluster
# result["clustering"]: native receipt, groups, exclusions and raw cluster TSV
```

The same operation is exposed as RPC `cluster_design_cases` through the existing
ProteaClient. `create_design_family` remains for compatibility, but now runs native
clustering and REJECTS a proposed member list unless it is exactly one native
cluster with no excluded members. Generic `remember` cannot insert a family with
caller-supplied membership. Historical manually grouped families remain readable
as historical data but are excluded from text/sequence/structure recall and their
cards explicitly say they are unqualified cohorts.

Members must be original design observations in one target/protocol/conditions
scope. Missing structure or no native interface assignment is an exclusion, never
an invented singleton. An actual native singleton is a valid single-observation
case, not evidence for a repeated pattern. Native errors fail closed with receipts.

The current adapter supports explicit two-chain binder/target complexes. It checks
actual protein-chain inventory and rejects ambiguous multi-chain input; it does
not guess which interface of a larger assembly defines a case. Native chain names
must not contain underscores. Extending assembly-to-interface mapping requires
explicit support rather than silently treating a whole assembly as one interface.

## Reproducibility

Current parameters: interface lDDT threshold0.5 (existing project threshold),
multimer TM threshold0.4, chain TM threshold0, coverage0/cov-mode0, native
cluster-mode0(set-cover), C-alpha interface distance10A, min4interface residues per
chain, CPU threads2. These are engineering settings, not calibrated biological
class boundaries. A different threshold can change the number of cases.

The receipt stores binary version/hash, full command, input structure hashes and
ownership mapping, source-record hashes, parameter values, raw native TSV and its
hash, native representative/member interface IDs, exclusions and logs. Family
membership stores the relevant immutable proof. Generated IDs depend on proof and
evidence, not temporary run paths. Exact duplicate structures with identical roles
are deduplicated for native input and expanded back to their original observations.

## Explanation after clustering

Each accepted native cluster is analyzed with the existing coordinate geometry
tool: interface residues, donor/acceptor, charge, aromatic and nonpolar proximity
candidates. Member records, ranges, failures, and verified target-contact occupancy
are retained. A deterministic natural-language recall card summarizes this one
cluster. Geometry analysis explains a cluster; it NEVER decides its membership.
Distance candidates are not proven bonds or affinity. No CDR RMSD, buried area or
dynamics is currently computed. Shared residue numbering is checked before any
cross-member residue frequency comparison. Skills are not automatically inferred
from membership alone.

## Validation 2026-11-02

48 tests passed, 1 skipped across native membership, family summaries, archived
blobs, multimodal retrieval, compact cards, design recall and interaction geometry.
Tests cover native output parsing, split rejection, unavailable membership,
manual-insert rejection, full archived input, duplicate evidence handling and
legacy cohort exclusion.

Real R14 cycle-three input:8observations/8complexes ->6native clusters, sizes
[1,1,3,1,1,1], no exclusions. Actual API persisted6cases in a separate archive and
semantic retrieval read them back. The old manual API rejected combining all8.
The3-member cluster has1gate pass and2failures, which remain in its summary.

Frozen R14 experiment source and its archive were not edited or resumed. R14 had
already stopped for generation timeout. Native-case verification used only local
CPU analysis and existing structures, with no new model/fold calls.

Official reference: https://github.com/steineggerlab/foldseek#interface

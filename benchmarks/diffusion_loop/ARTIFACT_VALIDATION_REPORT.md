# Diffusion-loop artifact validation

Date: 2026-10-03. Status: **25 CPU fixture tests passed; no real GPU artifact or scientific run validated.**

Authoritative files added to `zkln-08:/data/tyy/dev/protein_memory/benchmarks/diffusion_loop/`:

- `artifact_validation.py`
- `test_artifact_validation.py`
- This report.

No edits were made to backend, agent loop, budgets, state, previous experiments or their results. The controller owner integrates the independent validator separately.

## Checks implemented

- Read and hash real disk bytes (including checkpoint/source/config files); no acceptance based on `ready`, `completed`, or path presence alone.
- PDB/mmCIF: one coordinate model, one non-water chain, exactly 100 canonical amino acids, unique residue IDs, exactly one occupied finite CA per residue. Additional non-water chains/ligands, missing or duplicate CAs, and sequence mismatches are rejected.
- Selected ProteinMPNN FASTA: canonical 100-residue sequence; multi-record files require explicit `record_index`. The actual refold coordinate sequence must equal this selected sequence.
- CA RMSD: centered, proper-rotation Kabsch fit in row-vector convention, reflection correction, per-residue squared-distance denominator. Reject nonfinite and degenerate coordinate sets. Tests include known rigid transforms, a tetrahedron scaled by two (RMSD `sqrt(3)`), and a mirror tetrahedron (RMSD `2`, not zero).
- Refold model input is checked from its actual hashed request file. The generated backbone is used only for post hoc comparison. Input artifacts must contain only the selected sequence.
- Native pLDDT source and scale are explicit. No heuristic such as “if value is small, multiply by 100” is applied. A declared 0–100 B-factor of 0.8 remains 0.8. `confidence_score` is not accepted as pLDDT.
- Smoke requires one unique generation, sequence-design and refold manifest, distinct primary files, upstream path/SHA/call-ID dependencies, matching run identity, distinct execution receipts, and an independently supplied frozen model/source/config manifest. Old receipts listing the same file three times are rejected.
- CPU fixture receipts cannot pass the default real-GPU gate. The validator runs no model and makes no biological efficacy claim.

## Runtime and test result

```sh
cd /data/tyy/dev/protein_memory/benchmarks/diffusion_loop
PYTHONDONTWRITEBYTECODE=1 /home/zhangjx/anaconda3/envs/boltzgen/bin/python -m unittest -v test_artifact_validation
/data/tyy/dev/protein_memory/.venv/bin/ruff check artifact_validation.py test_artifact_validation.py
```

Both temporary-directory and formal-repository fixture runs passed all 25 tests. The formal run took 0.646 seconds. One test import-format warning was repaired; final Ruff checks pass. Dependencies are NumPy, Gemmi and PyYAML in the existing BoltzGen environment; no package installation was performed. The controller environment lacks Gemmi and should invoke the CLI with the scientific Python above.

## API and CLI

```python
validate_stage_artifact(path, expected_sha, sequence=None, length=100)
validate_sequence_artifact(path, expected_sha, sequence=None, length=100, record_index=None)
kabsch_rmsd(mobile_coordinates, reference_coordinates)
validate_refold_request(request_ref, sequence, length=100)
validate_refold(sequence, backbone_path, refold_path, manifest, *, length=100)
verify_smoke_receipt(receipt_path, independently_frozen_manifest, *, require_real_gpu=True)
```

```sh
<scientific-python> artifact_validation.py structure <path> <sha256> [--sequence <SEQ>]
<scientific-python> artifact_validation.py refold <manifest.json> --sequence <SEQ>
<scientific-python> artifact_validation.py smoke <receipt.json> <frozen-manifest.json>
```

Success emits JSON to stdout. Invalid evidence raises an error and exits nonzero. `smoke --cpu-fixture` only validates explicitly labelled `cpu_fixture_tool_chain` receipts and must never be used by the real-run factory.

## Low-level refold manifest

Every file reference is `{ "path": "/absolute/path", "sha256": "<actual lowercase 64-hex SHA>" }`.

```json
{
  "backbone": {"path": "...", "sha256": "..."},
  "sequence": {"path": "...", "sha256": "...", "record_index": 1},
  "refold": {"path": "...", "sha256": "..."},
  "input_artifacts": [{"role": "sequence", "path": "...", "sha256": "..."}],
  "request": {"path": "...", "sha256": "...", "format": "boltz2_sequence_yaml"},
  "confidence": {
    "quantity": "plddt", "source": "native_json", "key": "mean_plddt",
    "aggregation": "scalar", "native_scale": "0_100",
    "artifact": {"path": "<actual native confidence output>", "sha256": "..."}
  }
}
```

The example native field and scale are illustrative, **not a registered producer contract**. Freeze the actual native output field and scale after inspecting the actual producer source/output. The low-level result reports checked hashes, actual sequence, CA RMSD in Angstrom, native confidence declaration/mean and normalized 0–100 mean.

### Supported sequence-only request formats

1. `boltz2_sequence_yaml`: exactly top-level `version: 1` and one `sequences` entry; that entry has only `protein`, with only `id`, `sequence`, `msa: empty`. Templates, constraints, extra entities and unknown input fields fail validation.
2. `opendde_sequence_json`: exactly `name`, one integer `modelSeeds` entry, `sequences` containing one `proteinChain` with `id: ["A"]`, the actual `sequence`, `count: 1`, and `covalent_bonds: []`. `request.options` is a separate hashed JSON file containing exactly `use_templates: false`, `enable_msa_search: false`, `use_msa: false`. This file must record the options actually supplied by the backend, not a reconstructed projection used only to satisfy the validator. The execution receipt also binds `options_sha256`.

### Confidence contracts

- `ca_b_iso`: CA B_iso values in the actual refold structure; requires an explicitly frozen producer/source scale (`0_1` or `0_100`). This is not enabled by guessing what B-factors usually mean.
- `npz`: actual confidence output plus its exact `key`, with one value per residue. Native scale is explicit.
- `boltz_confidence_json`: exact `key: complex_plddt`, native scale `0_1`, from the original confidence JSON. This is a single-chain complex scalar, not falsely presented as 100 per-residue observations.
- `native_json`: exact producer field, explicit native scale, `aggregation: scalar` or `residue_mean` (the latter requires 100 values). Missing fields, NaN, infinities, out-of-range values and wrong shapes fail. Composite `confidence_score` is rejected.

The existing Harness `_normalize_plddt` uses value-based normalization. Its normalized adapter scalar alone is **not** accepted as native evidence. The actual original confidence file and a independently frozen field/scale/source contract are still required for a scientific smoke. No such actual refold evidence was present in this task.

## Strict smoke schema

The caller supplies the frozen manifest independently; it must not load its expected values from the receipt it is checking.

```json
{
  "schema_version": 1,
  "run_id": "<registered-smoke-id>",
  "length": 100,
  "stages": {
    "generate_backbone": {"model": "<model-object>", "config": "<file-ref>"},
    "design_sequence": {"model": "<model-object>", "config": "<file-ref>"},
    "refold_sequence": {"model": "<model-object>", "config": "<file-ref>"}
  },
  "confidence": "<confidence contract without its run-specific artifact>"
}
```

Each model object contains nonempty `backend` and `name`, a checkpoint file reference, and a nonempty `source_files` list of file references. These files are rehashed; model objects and resolved config references must exactly match the frozen contract.

Receipt: `schema_version: 1`, `kind: real_gpu_tool_chain`, `status: passed`, matching `run_id`, `frozen_manifest_sha256` (the module's canonical `manifest_digest`), and exactly three `stage_manifests` file references.

Each stage manifest contains `schema_version: 1`, `stage`, `run_id`, unique `call_id`, `status: completed`, `model`, `config`, `request`, `input_artifacts`, `output_artifacts`, and a file reference `execution`. Refold also contains the full `confidence` declaration. Artifact references include their semantic `role`; downstream inputs also bind `producer_call_id`.

Output/input roles are:

- Generation output: `backbone`.
- Sequence design input: the exact preceding `backbone`; output: selected `sequence`.
- Refold input: the exact preceding `sequence`; output: `refold` and, for separate native confidence files, `confidence`.

Each execution JSON contains matching `stage`, `run_id`, `call_id`, `status: completed`, `exit_code: 0`, `request_sha256`, `config_sha256`, `model_digest`, exact `input_artifacts` and `output_artifacts`, recorded `argv` containing the actual request path, and a `device` with `type: cuda` and `uuid: GPU-...`. OpenDDE additionally binds `options_sha256`. CPU fixtures instead require `type: cpu` and the explicitly non-scientific receipt kind.

## Limits and next handoff

The validator checks consistency of disk evidence with a frozen contract; it cannot authenticate a GPU event from JSON authored by the caller. A real witness still requires the concrete backend to write faithful invocation, request, model/source/config and output receipts. Likewise, generation parent conditioning must be proved by the backend's real consumed-input path; this validator does not infer conditioning from a parent ID alone.

No real refold was available, no scientific job was launched, and no claim of an end-to-end ready diffusion loop is made. The next integration step is for the backend owner to emit this schema, freeze the actual confidence producer contract, and validate a registered real chain when separately authorized.

Initial formal-path transfer was rejected by automatic approval review as a possible in-flight shared-code edit. Following its suggested safer path, the files were first validated under remote `/tmp`. A second request supplied the latest explicit main-repository authorization, completed status of the prior experiment, and proof these were absent new `benchmarks/` files; it was approved. No permission bypass was used.

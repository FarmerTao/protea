"""H6 evidence protocol; the evaluator remains explicitly supplied by a study."""
from .typed_parameters import allowed_parameters


def evidence_protocol(backend, paradigm, artifact_roots):
    if paradigm == "diffusion_cdr_generation":
        grid = {"sampling_steps": [350, 500], "mpnn_temperature": [.1, .2, .3]}
    elif paradigm == "llm_cdr_edit":
        grid = {"chain": sorted(backend.cdr_positions),
                "position": sorted({x for values in backend.cdr_positions.values() for x in values}),
                "amino_acid": list("ACDEFGHIKLMNPQRSTVWY")}
    else:
        raise ValueError("Unsupported paradigm")
    return {"schema_version": 2, "operation": "context_conditioned_design_batch",
            "evaluation_protocol": "antibody-original-antigen-best40-H5-v1",
            "allowed_parameters": allowed_parameters(paradigm, grid),
            "samples_per_batch": 1, "artifact_roots": list(artifact_roots),
            "purpose": "H6 complete parameter evidence; same H5 proxy, not biological validation"}

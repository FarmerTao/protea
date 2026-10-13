"""H6 parameter binder, isolated from the frozen H5 experiment.

This binds a terminal slot ledger to a prospective typed batch. It does not
replace the trusted tool receipt or prove that a requested parameter executed.
"""

from __future__ import annotations


FIELDS = {
    "llm_cdr_edit": {"chain": "chain", "position": "position", "amino_acid": "amino_acid"},
    "diffusion_cdr_generation": {
        "sampling_steps": "sampling_steps",
        "mpnn_temperature": "temperature",
    },
}


def allowed_parameters(paradigm: str, grid: dict[str, list]) -> dict[str, list]:
    """Build exact protocol fields from a preregistered action grid."""
    if paradigm not in FIELDS or set(grid) != set(FIELDS[paradigm]):
        raise ValueError("Missing or foreign registered parameter fields")
    if any(not isinstance(values, list) or not values or any(v is None for v in values) for values in grid.values()):
        raise ValueError("Parameter choices must be explicit non-null lists")
    return {
        "operation": [paradigm],
        "parameters_present": [True, False],
        **{key: values + [None] for key, values in grid.items()},
    }


def bind_slot_parameters(paradigm: str, slot: dict, grid: dict[str, list]) -> dict:
    """Keep actual ledger parameters or mark them missing without invention."""
    allowed = allowed_parameters(paradigm, grid)
    if slot.get("operation") != paradigm:
        raise ValueError("Operation differs from registered paradigm")
    status = slot.get("status")
    if status not in {"completed", "failed", "not_attempted"}:
        raise ValueError("Unknown terminal slot status")
    actual = slot.get("parameters")
    if status == "not_attempted" and actual not in (None, {}):
        raise ValueError("Unattempted slot cannot assert action parameters")
    invalid_failed = status == "failed" and (
        not isinstance(actual, dict) or set(actual) != set(FIELDS[paradigm].values())
        or any(actual.get(ledger_name) not in allowed[key]
               or actual.get(ledger_name) is None
               for key, ledger_name in FIELDS[paradigm].items()))
    if actual is None or actual == {} or invalid_failed:
        if status == "completed":
            raise ValueError("Completed slot requires recorded parameters")
        return {"operation": paradigm, "parameters_present": False,
                **{key: None for key in grid}}
    if not isinstance(actual, dict) or set(actual) != set(FIELDS[paradigm].values()):
        raise ValueError("Ledger parameters are incomplete or contain foreign fields")
    bound = {"operation": paradigm, "parameters_present": True}
    for canonical_name, ledger_name in FIELDS[paradigm].items():
        value = actual[ledger_name]
        if value not in allowed[canonical_name] or value is None:
            raise ValueError(f"Unregistered {canonical_name}")
        bound[canonical_name] = value
    return bound

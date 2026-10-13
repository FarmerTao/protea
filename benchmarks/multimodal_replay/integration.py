"""Adapter for the existing paired Design function; no implicit campaign launch."""
import copy
import json
from pathlib import Path
from .dream import FeedbackScreenController


def load_history(work):
    result = json.loads((Path(work) / 'native-retrieval/retrieval.json').read_text())
    if result['status'] != 'completed_native':
        raise ValueError('Both native retrieval tools must complete first')
    if set(result['mmseqs']) != set(result['foldseek']):
        raise ValueError('Native retrieval candidate pools differ')
    return copy.deepcopy(result['history'])


def new_controller(seed, query_sha256):
    return FeedbackScreenController(seed, 'PDL1:fixed-query:' + query_sha256)


async def design_with_native_history(run, folder, controller, binding, backend,
                                     session, profile, budget, work):
    from benchmarks.positive_combo.run import design
    # All feedback and failed proposals still come from this controller only.
    return await design(run, folder, controller, binding, backend, load_history(work),
                        session, profile, budget)

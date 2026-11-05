"""Test doubles shared by the suite."""

import sys
import types

import pytest


class FakeSequenceSearch:
    """Deterministic MMseqs2 stand-in for tests: identity-derived bits, no vectors."""

    def search_details(self, query_sequence, sequences):
        query = "".join(str(query_sequence).split()).upper()
        hits = []
        for key, value in sequences.items():
            target = "".join(str(value).split()).upper()
            span = max(len(query), len(target))
            overlap = sum(1 for a, b in zip(query, target) if a == b)
            fident = overlap / span if span else 0.0
            hits.append(
                {
                    "id": key,
                    "score": round(fident * 100, 6),
                    "metric": "sequence_bits",
                    "fident": fident,
                    "qcov": 1.0,
                    "tcov": 1.0,
                    "alnlen": min(len(query), len(target)),
                    "evalue": 1e-3,
                    "bits": round(fident * 100, 6),
                }
            )
        hits.sort(key=lambda hit: (-hit["score"], hit["id"]))
        return hits


@pytest.fixture
def host_stub(monkeypatch):
    """Install a minimal ``opendde_harness`` stand-in when the real host is absent.

    ``monkeypatch`` removes it afterwards, so a fake host cannot leak into another
    test. The stub is a real package (``__path__`` set) so a missing submodule fails
    with "No module named ..." instead of the misleading "is not a package".
    """
    try:
        import opendde_harness  # noqa: F401
    except ModuleNotFoundError:
        pass
    else:
        import opendde_harness.cli._helpers  # noqa: F401

        return None
    root = types.ModuleType("opendde_harness")
    root.__path__ = []
    cli = types.ModuleType("opendde_harness.cli")
    cli.__path__ = []
    helpers = types.ModuleType("opendde_harness.cli._helpers")
    helpers.load_runtime_config = None
    helpers.make_provider = None
    root.cli = cli
    cli._helpers = helpers
    for name, module in (
        ("opendde_harness", root),
        ("opendde_harness.cli", cli),
        ("opendde_harness.cli._helpers", helpers),
    ):
        monkeypatch.setitem(sys.modules, name, module)
    return root

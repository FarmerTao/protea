import pytest

from protea.server import LocalService
from tests.backend_fixtures import Fixture


def tree(name="run@c4", run="run"):
    return dict(
        id=name,
        scope="project",
        protocol="p",
        target="IL6",
        run_id=run,
        window=dict(phase="in_progress", cycles=[0, 4]),
        direction="lower",
        complete=True,
        initial_utility=3.0,
        initial_observation=dict(sequence="AAAA"),
        nodes=[
            dict(
                id="a",
                parent_id="root",
                status="completed",
                utility=2.0,
                cost=1.0,
                observation=dict(sequence="AAAC"),
                action={},
            ),
            dict(
                id="b",
                parent_id="root",
                status="completed",
                utility=1.0,
                cost=1.0,
                observation=dict(sequence="AAAD"),
                action={},
            ),
            dict(
                id="c",
                parent_id="a",
                status="failed",
                utility=None,
                cost=1.0,
                observation={},
                action={},
            ),
        ],
    )


@pytest.fixture
def service(tmp_path):
    s = LocalService(tmp_path, project="project", user_id="u", agent_id="a", embedder=Fixture())
    yield s
    s.close()


def rpc(s, operation, args=None, owner="agent"):
    return s.call(
        dict(
            project="project",
            owner_type=owner,
            owner_id="a" if owner == "agent" else "u",
            operation=operation,
            arguments=args or {},
        )
    )

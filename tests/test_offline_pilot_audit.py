"""Provider delivery is evidence only inside the corresponding call window."""

import importlib.util
import json
import os
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "offline_pilot_audit", Path(__file__).parents[1] / "integrations/opendde/audit_offline_pilot.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_actual_provider_prompt_requires_correct_time_and_system_and_user(tmp_path):
    arm = tmp_path / "B"
    arm.mkdir()
    visible = {"prompt": "user with frozen card", "system_prompt": "system", "model": "model1"}
    for name, stamp in [("input.json", 100), ("proposal.json", 200)]:
        p = arm / name
        p.write_text("{}")
        os.utime(p, (stamp, stamp))
    paths = []
    for name, stamp, system, prompt in [
        ("correct", 150, "system", "user with frozen card"),
        ("other_call", 90, "system", "user with frozen card"),
        ("wrong_system", 150, "different", "user with frozen card"),
        ("no_card", 150, "system", "user"),
    ]:
        p = tmp_path / (name + ".json")
        p.write_text(
            json.dumps({"model": "model1", "messages": [{"content": system}, {"content": [{"text": prompt}]}]})
        )
        os.utime(p, (stamp, stamp))
        paths.append(p)
    result = module.provider_coverage(arm, visible, paths)
    assert result["status"] == "matched"
    assert result["models"] == ["model1"]
    assert [Path(x["path"]).stem for x in result["matches"]] == ["correct"]


def test_absent_or_unfinished_trace_is_not_claimed_as_delivery(tmp_path):
    visible = {"prompt": "user", "system_prompt": "system"}
    assert module.provider_coverage(tmp_path, visible, [])["status"] == "pending"
    for name in ["input.json", "proposal.json"]:
        (tmp_path / name).write_text("{}")
    assert module.provider_coverage(tmp_path, visible, [])["status"] == "unverified"

"""Synthetic source/inventory tests; no Torch, GPU, or scientific execution."""
import hashlib
import json
from pathlib import Path
import sys
import types

import pytest

from protein_memory.workflows.protein.infrastructure import cpu_config as bridge


SYNTHETIC_CLI = '''from __future__ import annotations
import argparse
from dataclasses import dataclass
import sys
import types

def forbidden_cuda(*args, **kwargs):
    raise AssertionError("Synthetic GPU query must never run")
torch = types.SimpleNamespace(cuda=types.SimpleNamespace(
    get_device_capability=forbidden_cuda, device_count=forbidden_cuda))

@dataclass
class Facts:
    architecture: tuple

class BinderDesignPipeline:
    def __init__(self, args, moldir):
        device_capability = torch.cuda.get_device_capability()
        self.facts = Facts(device_capability)
        self.devices = args.devices if args.devices is not None else torch.cuda.device_count()
        self.kernels = args.use_kernels

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["configure"])
    parser.add_argument("spec")
    parser.add_argument("--devices", type=int)
    parser.add_argument("--use_kernels")
    args = parser.parse_args()
    pipeline = BinderDesignPipeline(args, None)
    return dict(architecture=pipeline.facts.architecture, devices=pipeline.devices,
                kernels=pipeline.kernels, command=args.command, spec=args.spec,
                filename=__file__, package=__package__, name=__name__, argv=list(sys.argv))

if __name__ == "__main__":
    raise AssertionError("Original CLI main guard must not run")
'''


def receipt(path):
    return {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def write_json(path, value):
    path.write_text(json.dumps(value))
    return receipt(path)


@pytest.fixture
def config(tmp_path, monkeypatch):
    cli = tmp_path / "synthetic_cli.py"
    cli.write_text(SYNTHETIC_CLI)
    inventory = tmp_path / "inventory.csv"
    inventory.write_text("GPU-other, Synthetic Older Device, 7.5\nGPU-chosen, Synthetic A100, 8.0\n")
    value = dict(cli_source=receipt(cli), hardware_inventory=receipt(inventory), gpu_uuid="GPU-chosen")
    sealed = write_json(tmp_path / "cpu-config.json", value)
    # Production has a fixed, reviewed hash. This fixture admits only its own
    # synthetic Python source so the test cannot import the real GPU runtime.
    monkeypatch.setattr(bridge, "PINNED_CLI_SHA256", value["cli_source"]["sha256"])
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "")
    monkeypatch.setenv("H34_CPU_CONFIG_RECEIPT", sealed["path"])
    monkeypatch.setenv("H34_CPU_CONFIG_SHA256", sealed["sha256"])
    return value, sealed


def reseal(value, sealed, monkeypatch):
    updated = write_json(Path(sealed["path"]), value)
    monkeypatch.setenv("H34_CPU_CONFIG_SHA256", updated["sha256"])
    return updated


def test_validate_receipt_is_pure_and_selects_exact_inventory_gpu(config):
    value, sealed = config
    before = {key: Path(value[key]["path"]).read_bytes() for key in ("cli_source", "hardware_inventory")}
    result = bridge.validate_receipt(sealed["path"], sealed["sha256"])
    assert result == dict(value, receipt=sealed, architecture=[8, 0], gpu_name="Synthetic A100")
    assert MODULE_ABSENT not in sys.modules
    assert before == {key: Path(value[key]["path"]).read_bytes() for key in before}


MODULE_ABSENT = bridge.MODULE_NAME


@pytest.mark.parametrize("argument,expected", [
    (["configure", "spec.yaml"], ["configure", "spec.yaml", "--use_kernels", "true", "--devices", "1"]),
    (["configure", "spec.yaml", "--devices=1", "--use_kernels=true"],
     ["configure", "spec.yaml", "--devices=1", "--use_kernels=true"]),
])
def test_arguments_preserve_original_and_enforce_explicit_values(argument, expected):
    original = list(argument)
    assert bridge.configure_arguments(argument) == expected
    assert argument == original


@pytest.mark.parametrize("argv", [
    [], ["run", "spec.yaml"], ["execute", "spec.yaml"], ["download"],
    ["configure", "spec.yaml", "--devices", "0"],
    ["configure", "spec.yaml", "--devices=2"],
    ["configure", "spec.yaml", "--use_kernels", "auto"],
    ["configure", "spec.yaml", "--use_kernels=false"],
    ["configure", "spec.yaml", "--devices"],
    ["configure", "spec.yaml", "--devices", "1", "--devices=1"],
    ["configure", "spec.yaml", "--devices", "1", "--dev", "2"],
    ["configure", "spec.yaml", "--use_kernels=true", "--use", "false"],
    ["configure", "spec.yaml", "--", "--devices", "1"],
])
def test_conflicting_or_nonconfiguration_arguments_are_rejected(argv):
    with pytest.raises(ValueError):
        bridge.configure_arguments(argv)


def test_main_replaces_only_eager_query_and_restores_interpreter_state(config, capsys):
    value, sealed = config
    prior_argv = sys.argv
    prior_module = types.ModuleType("previous_bridge_module")
    existing = sys.modules.get(bridge.MODULE_NAME)
    sys.modules[bridge.MODULE_NAME] = prior_module
    try:
        result = bridge.main(["configure", "spec.yaml"])
        assert sys.argv is prior_argv
        assert sys.modules[bridge.MODULE_NAME] is prior_module
    finally:
        if existing is None:
            sys.modules.pop(bridge.MODULE_NAME, None)
        else:
            sys.modules[bridge.MODULE_NAME] = existing
    assert result["architecture"] == (8, 0)
    assert result["devices"] == 1 and result["kernels"] == "true"
    assert result["command"] == "configure" and result["spec"] == "spec.yaml"
    assert result["filename"] == value["cli_source"]["path"]
    assert result["package"] == "boltzgen.cli" and result["name"] == bridge.MODULE_NAME
    assert result["argv"][0] == value["cli_source"]["path"]
    assert receipt(Path(value["cli_source"]["path"])) == value["cli_source"]
    audit = json.loads(capsys.readouterr().err)
    assert audit["receipt"] == sealed and audit["hardware_inventory"] == value["hardware_inventory"]
    assert audit["native_inference_readiness_established"] is False
    assert audit["cuda_visible_devices"] == ""


@pytest.mark.parametrize("mask", [None, "GPU-chosen", "0"])
def test_gpus_must_be_explicitly_hidden_before_validation(config, monkeypatch, mask):
    if mask is None:
        monkeypatch.delenv("CUDA_VISIBLE_DEVICES")
    else:
        monkeypatch.setenv("CUDA_VISIBLE_DEVICES", mask)
    monkeypatch.setattr(bridge, "validate_receipt", lambda *_: pytest.fail("Validation should not be reached"))
    with pytest.raises(ValueError, match="explicitly empty"):
        bridge.main(["configure", "spec.yaml"])


@pytest.mark.parametrize("changed", ["receipt", "cli_source", "hardware_inventory"])
def test_changed_receipt_or_source_fails_before_execution(config, changed):
    value, sealed = config
    path = Path(sealed["path"] if changed == "receipt" else value[changed]["path"])
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="hash differs"):
        bridge.validate_receipt(sealed["path"], sealed["sha256"])


def test_self_consistent_unreviewed_cli_hash_is_rejected(config, monkeypatch):
    value, sealed = config
    cli = Path(value["cli_source"]["path"])
    cli.write_text(SYNTHETIC_CLI + "\n# Unreviewed change\n")
    value["cli_source"] = receipt(cli)
    sealed = reseal(value, sealed, monkeypatch)
    with pytest.raises(ValueError, match="reviewed BoltzGen CLI hash"):
        bridge.validate_receipt(sealed["path"], sealed["sha256"])


@pytest.mark.parametrize("inventory", [
    "GPU-missing, Synthetic A100, 8.0\n",
    "GPU-chosen, Synthetic A100, 8.0\nGPU-chosen, Synthetic A100, 8.0\n",
    "GPU-chosen, Synthetic Old Device, 7.5\n",
    "GPU-chosen, Synthetic A100, N/A\n",
    "GPU-chosen, Synthetic A100\n",
    "uuid, name, compute_cap\nGPU-chosen, Synthetic A100, 8.0\n",
])
def test_unbound_or_invalid_architecture_inventory_is_rejected(config, monkeypatch, inventory):
    value, sealed = config
    path = Path(value["hardware_inventory"]["path"])
    path.write_text(inventory)
    value["hardware_inventory"] = receipt(path)
    sealed = reseal(value, sealed, monkeypatch)
    with pytest.raises(ValueError):
        bridge.validate_receipt(sealed["path"], sealed["sha256"])


@pytest.mark.parametrize("source", [
    SYNTHETIC_CLI.replace("torch.cuda.get_device_capability()", "(8, 0)"),
    SYNTHETIC_CLI.replace("torch.cuda.get_device_capability()", "torch.cuda.get_device_capability(0)"),
    SYNTHETIC_CLI + "\nother = torch.cuda.get_device_capability()\n",
    SYNTHETIC_CLI.replace("class BinderDesignPipeline:", "class OtherPipeline:"),
    SYNTHETIC_CLI.replace("device_capability = torch.cuda.get_device_capability()", "other = torch.cuda.get_device_capability()"),
])
def test_ast_replacement_requires_exact_single_constructor_assignment(source):
    with pytest.raises(ValueError):
        bridge.compile_configuration(source, "synthetic.py", [8, 0])


def test_source_rechecked_between_validation_and_execution(config, monkeypatch):
    value, _ = config
    validate = bridge.validate_receipt
    def change_after_validation(*args):
        result = validate(*args)
        path = Path(value["cli_source"]["path"])
        path.write_text(path.read_text() + "\n# post-validation drift\n")
        return result
    monkeypatch.setattr(bridge, "validate_receipt", change_after_validation)
    with pytest.raises(ValueError, match="hash differs"):
        bridge.main(["configure", "spec.yaml"])


def test_original_main_failure_restores_interpreter_state(config):
    previous = sys.argv
    with pytest.raises(SystemExit):
        bridge.main(["configure", "spec.yaml", "--unknown"])
    assert sys.argv is previous
    assert bridge.MODULE_NAME not in sys.modules


def test_duplicate_json_keys_rejected(config):
    _, sealed = config
    path = Path(sealed["path"])
    path.write_text('{"gpu_uuid":"GPU-chosen","gpu_uuid":"GPU-other"}')
    changed = receipt(path)
    with pytest.raises(ValueError, match="Duplicate"):
        bridge.validate_receipt(changed["path"], changed["sha256"])


def test_receipt_paths_must_be_absolute(config):
    _, sealed = config
    with pytest.raises(ValueError, match="Absolute"):
        bridge.validate_receipt("cpu-config.json", sealed["sha256"])

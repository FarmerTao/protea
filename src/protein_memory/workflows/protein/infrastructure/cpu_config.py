"""Configure the pinned BoltzGen CLI with GPUs hidden; never run inference.

Contract recorded before implementation: H34_CPU_CONFIG_RECEIPT is an absolute
JSON path bound by H34_CPU_CONFIG_SHA256. Its exact fields are cli_source and
hardware_inventory ({path, sha256} receipts), and gpu_uuid. The inventory is raw
``nvidia-smi --query-gpu=uuid,name,compute_cap --format=csv,noheader,nounits``
output collected separately. This module never invokes nvidia-smi or torch.

Only the pinned CLI's single, argument-free capability query in
BinderDesignPipeline.__init__ is replaced, in memory, by the recorded capability.
The command must be configure, with --use_kernels true and --devices 1; GPUs
must already be hidden. No installed source file is edited. This prepares files;
it does not establish runtime GPU compatibility. Native execution must verify
the actual leased GPU separately. Parent owns receipts and native integration.
"""
from __future__ import annotations

# Native workers keep their registered legacy imports in a separate process.
if not __package__:
    import sys as _sys
    from pathlib import Path as _Path
    import types as _types
    __package__ = "_protea_native_workflow"
    _namespace = _types.ModuleType(__package__)
    _namespace.__path__ = [str(_Path(__file__).resolve().parent)]
    _sys.modules.setdefault(__package__, _namespace)


import ast
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sys
import types


PINNED_CLI_SHA256 = "56b1f311b8499cbee43ae79a6b5a1435cebe907923e8a7418c9e74e7e487c01b"
MODULE_NAME = "protein_memory_configuration_cli"
SHA256 = re.compile(r"[0-9a-f]{64}")
GPU_UUID = re.compile(r"GPU-[A-Za-z0-9-]+")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate CPU configuration receipt key: " + key)
        result[key] = value
    return result


def _bound_bytes(receipt):
    if (not isinstance(receipt, dict) or set(receipt) != {"path", "sha256"}
            or not isinstance(receipt["path"], str)
            or not Path(receipt["path"]).is_absolute()
            or not isinstance(receipt["sha256"], str)
            or not SHA256.fullmatch(receipt["sha256"])):
        raise ValueError("Absolute path and lowercase SHA256 receipt required")
    value = Path(receipt["path"]).read_bytes()
    if hashlib.sha256(value).hexdigest() != receipt["sha256"]:
        raise ValueError("CPU configuration source receipt hash differs: " + receipt["path"])
    return value


def validate_receipt(path, expected_sha256):
    """Return hash-verified receipt facts and the selected architecture list.

    This is standard-library validation only. The parent may call it during
    preparation without importing BoltzGen or creating a GPU context.
    """
    receipt = {"path": str(path), "sha256": expected_sha256}
    config = json.loads(_bound_bytes(receipt), object_pairs_hook=_unique_object)
    if not isinstance(config, dict) or set(config) != {"cli_source", "hardware_inventory", "gpu_uuid"}:
        raise ValueError("CPU configuration receipt requires exactly CLI, inventory, and GPU UUID")
    gpu = config["gpu_uuid"]
    if not isinstance(gpu, str) or not GPU_UUID.fullmatch(gpu):
        raise ValueError("Explicit inventory GPU UUID required")
    source = _bound_bytes(config["cli_source"])
    if config["cli_source"]["sha256"] != PINNED_CLI_SHA256:
        raise ValueError("CPU configuration bridge supports only the reviewed BoltzGen CLI hash")
    inventory = _bound_bytes(config["hardware_inventory"]).decode("utf-8")
    devices = {}
    for row in csv.reader(io.StringIO(inventory), strict=True):
        if not row or all(not field.strip() for field in row):
            continue
        if len(row) != 3:
            raise ValueError("GPU inventory must contain UUID, name, and compute capability")
        identity, name, capability = (field.strip() for field in row)
        match = re.fullmatch(r"([1-9][0-9]*)\.([0-9]+)", capability)
        if not GPU_UUID.fullmatch(identity) or not name or not match or identity in devices:
            raise ValueError("GPU inventory contains invalid or duplicate device facts")
        devices[identity] = {"gpu_name": name, "architecture": [int(x) for x in match.groups()]}
    if gpu not in devices or devices[gpu]["architecture"][0] < 8:
        raise ValueError("Selected inventory GPU must have compute capability at least 8.0")
    result = dict(config, **devices[gpu], receipt=receipt)
    # Check the precise source shape before the parent accepts this receipt.
    compile_configuration(source, config["cli_source"]["path"], result["architecture"])
    return result


def configure_arguments(argv):
    """Keep original configure arguments, enforcing the two explicit settings."""
    values = list(argv)
    if (not values or values[0] != "configure"
            or any(not isinstance(value, str) or "\x00" in value for value in values)
            or "--" in values):
        raise ValueError("CPU configuration bridge accepts only configure arguments")
    for flag, required in (("--use_kernels", "true"), ("--devices", "1")):
        found = []
        for index, value in enumerate(values):
            if value == flag:
                if index + 1 == len(values):
                    raise ValueError("Missing CPU configuration value for " + flag)
                found.append(values[index + 1])
            elif value.startswith(flag + "="):
                found.append(value[len(flag) + 1:])
            # argparse accepts abbreviated long options. Reject aliases for
            # these guarded flags instead of permitting a later override.
            elif value.startswith("--") and flag.startswith(value.split("=", 1)[0]) and value != "--":
                raise ValueError("Use the complete CPU configuration flag: " + flag)
        if len(found) > 1 or (found and found[0] != required):
            raise ValueError("CPU configuration requires one " + flag + " " + required)
        if not found:
            values.extend((flag, required))
    return values


def _capability_call(node):
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get_device_capability"
            and isinstance(node.func.value, ast.Attribute) and node.func.value.attr == "cuda"
            and isinstance(node.func.value.value, ast.Name) and node.func.value.value.id == "torch")


def compile_configuration(source, filename, architecture):
    """Compile exactly one scoped expression replacement, preserving metadata."""
    if (not isinstance(architecture, (list, tuple)) or len(architecture) != 2
            or any(type(value) is not int for value in architecture)
            or architecture[0] < 8 or architecture[1] < 0):
        raise ValueError("Recorded compute capability >= 8.0 required")
    tree = ast.parse(source, filename=str(filename))
    calls = [node for node in ast.walk(tree) if _capability_call(node)]
    classes = [node for node in tree.body if isinstance(node, ast.ClassDef)
               and node.name == "BinderDesignPipeline"]
    constructors = [node for cls in classes for node in cls.body
                    if isinstance(node, ast.FunctionDef) and node.name == "__init__"]
    if len(calls) != 1 or len(classes) != 1 or len(constructors) != 1:
        raise ValueError("Reviewed CLI capability-query source shape changed")
    call = calls[0]
    assignments = [node for node in constructors[0].body if isinstance(node, ast.Assign)
                   and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                   and node.targets[0].id == "device_capability" and node.value is call]
    if call.args or call.keywords or len(assignments) != 1:
        raise ValueError("Capability query must be the reviewed constructor assignment")
    assignments[0].value = ast.copy_location(
        ast.Tuple(elts=[ast.Constant(value=value) for value in architecture], ctx=ast.Load()), call)
    ast.fix_missing_locations(tree)
    return compile(tree, str(filename), "exec")


def main(argv=None):
    arguments = configure_arguments(sys.argv[1:] if argv is None else argv)
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise ValueError("CPU configuration requires CUDA_VISIBLE_DEVICES to be explicitly empty")
    result = validate_receipt(os.environ.get("H34_CPU_CONFIG_RECEIPT", ""),
                              os.environ.get("H34_CPU_CONFIG_SHA256", ""))
    # Re-read and hash the exact bytes compiled, preventing validation/read drift.
    code = compile_configuration(_bound_bytes(result["cli_source"]),
                                 result["cli_source"]["path"], result["architecture"])
    print(json.dumps(dict(schema="protein-memory-cpu-configuration-bridge-v2", **result,
                          argv=arguments, cuda_visible_devices="", devices=1, use_kernels=True,
                          replaced_expression="torch.cuda.get_device_capability()",
                          native_inference_readiness_established=False), sort_keys=True),
          file=sys.stderr, flush=True)
    module = types.ModuleType(MODULE_NAME)
    module.__file__ = result["cli_source"]["path"]
    module.__package__ = "boltzgen.cli"
    old_argv, old_module = sys.argv, sys.modules.get(MODULE_NAME)
    sys.argv = [module.__file__, *arguments]
    # Dataclass processing consults sys.modules even for an executed namespace.
    sys.modules[MODULE_NAME] = module
    try:
        exec(code, module.__dict__)
        return module.main()
    finally:
        sys.argv = old_argv
        if old_module is None:
            sys.modules.pop(MODULE_NAME, None)
        else:
            sys.modules[MODULE_NAME] = old_module


if __name__ == "__main__":
    if __package__ != "_protea_native_workflow":
        import sys
        os.execv(sys.executable, [sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]])
    main()

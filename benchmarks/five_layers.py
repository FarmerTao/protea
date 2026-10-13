"""Reproducible behavioral acceptance benchmark; not an LLM/biological performance claim."""

import argparse
import json
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    root = Path(__file__).resolve().parents[1]
    xml = output / "junit.xml"
    command = [sys.executable, "-m", "pytest", "tests/test_five_layers.py", "-q", f"--junitxml={xml}"]
    run = subprocess.run(command, cwd=root, text=True, capture_output=True)
    (output / "pytest.txt").write_text(run.stdout + run.stderr)
    cases = []
    if xml.exists():
        for case in ET.parse(xml).getroot().iter("testcase"):
            cases.append(
                {
                    "name": case.attrib["name"],
                    "seconds": float(case.attrib.get("time", 0)),
                    "passed": not any(case.find(t) is not None for t in ("failure", "error", "skipped")),
                }
            )
    report = {
        "synthetic": True,
        "backend": "explicit HTTP test double",
        "purpose": "five-layer behavioral acceptance, not biological or real EverOS quality",
        "status": "passed" if run.returncode == 0 and cases else "failed",
        "cases": cases,
        "command": command,
        "returncode": run.returncode,
    }
    (output / "report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))
    return run.returncode if run.returncode else int(not cases)


if __name__ == "__main__":
    raise SystemExit(main())

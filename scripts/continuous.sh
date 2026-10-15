#!/bin/sh
set -eu
repo=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
export PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH="$repo/src"
exec /data/tyy/protea/experiments/protea-diffusion-loop-20261003/local-memory-runtime/laya-venv/bin/python -m protein_memory.workflows.distillation.continuous "$@" --service /data/tyy/protea/experiments/protea-h34b-skill-distillation-20261013/continuous-v1

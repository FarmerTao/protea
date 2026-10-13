# H19 warm environment
Same existing04 Python, native BoltzGen/OpenDDE weights, dependencies and Laya CPU service as H18. No installations or rebuild. Canonical08 /data/tyy/dev/protein_memory/benchmarks/grounded_replay. Allresults04/data/tyy/protea-grounded-replay-h19-20261009.
## Exact CPU doc command (no native model/fold)
```sh
ssh zkln-04 'cd /data/tyy/protea-grounded-replay-h19-20261009/runtime-science && H19_ROOT=/data/tyy/protea-grounded-replay-h19-20261009 H19_DURABLE_ROOT=/data/tyy/protea-grounded-replay-h19-20261009 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/data/tyy/protea-grounded-replay-h19-20261009/runtime-science:/data/tyy/protea-multimodal-trial-h17-20261008/runtime-science-05:/data/tyy/protea-dream-action-feedback-h14-20261008/runtime-science:/data/tyy/protea-structure-factorial-h12b-20261007/runtime-science-v1:/data/tyy/protea-multimodal-trial-h17-20261008/science-deps /data/tyy/protea-diffusion-loop-20261003/local-memory-runtime/laya-venv/bin/python -m benchmarks.grounded_replay.checks --stage F2'
```
Expectedexit0; fixturesonly. Realengineering is separate native_witness.py, not invoked bydoccommand.

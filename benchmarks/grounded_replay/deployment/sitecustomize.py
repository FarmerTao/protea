import os
if os.environ.get('H19_DURABLE_ROOT'):
 from benchmarks.grounded_replay.durable import install
 install(os.environ['H19_DURABLE_ROOT'])

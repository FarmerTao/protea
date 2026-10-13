"""Canonical group with legacy-module identity compatibility."""
import sys
from importlib import import_module

for _name in ['governance', 'evolution', 'dream', 'loss_trials', 'procedural']:
    _module = import_module("protein_memory." + _name)
    sys.modules[__name__ + "." + _name] = _module
    globals()[_name] = _module

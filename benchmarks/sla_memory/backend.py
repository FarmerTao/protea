"""Explicit relocation of only NEW H20 backend assets; no scientific settings changed."""
from pathlib import Path
ROOT=Path('/data/tyy/protea-sla-memory-h20-20261009')
def configure():
    import benchmarks.antibody_panel.panel_backend as native
    import benchmarks.antibody_panel.prepare_mpnn_cropped as prep
    native.ROOT=ROOT/'assets/legacy-layout'
    prep.ROOT=native.ROOT

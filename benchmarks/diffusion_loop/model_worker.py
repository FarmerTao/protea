"""Isolated installed-model environment entrypoint; no downloads or global edits."""
import sys
from pathlib import Path

if sys.argv[1]=='generate':
    from pytorch_lightning import seed_everything
    from boltzgen.resources.main import main
    seed_everything(int(sys.argv[3]),workers=True)
    main(Path(sys.argv[2]),[])
elif sys.argv[1]=='to_pdb':
    import gemmi
    structure=gemmi.read_structure(sys.argv[2]);structure.write_pdb(sys.argv[3])
else:
    raise ValueError('Unknown worker operation')

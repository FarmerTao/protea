# Structure input contract

Biotite 2.0.0 is a required dependency. `protein_memory.structure_io.read_protein_structure()`
returns an `AtomArray`; there is no Gemmi path, hand-written parser, or old loader alias.
The obsolete `structures` installation extra is removed. Use `uv sync --extra mcp`.

The reader accepts PDB/ENT and mmCIF/CIF, selects the first model and the highest-occupancy
alternative conformation, and retains canonical protein residues and their input hydrogens.
It does not add hydrogens, assign protonation, infer chain roles, or rewrite the input file.
mmCIF requires author chain and residue identifiers. Residue numbers and insertion codes
are preserved. Missing author identity, duplicate atom identity after altloc selection,
non-finite coordinates, and empty protein selections fail explicitly.

Consumers use the AtomArray directly. Interface geometry selects heavy atoms and retains
its existing distance-candidate definitions; this migration does not introduce a hydrogen-angle
classifier. Interface clustering reads chain IDs from the same reader, and design-family
residue signatures use the same author identities. Structure reader version and selection
policy are recorded in geometry outputs and design-family derived structure keys.

Original archives remain immutable. Regenerating a family under the new reader creates a
new derived record; old geometry is not relabelled as Biotite output.

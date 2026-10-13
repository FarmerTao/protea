"""The source engineering witness retains unavailable geometry without inventing atoms."""
import pytest
from protein_memory.workflows.h34 import h34_storage_witness as witness


def test_source_interface_ambiguity_is_explicit_unavailable(monkeypatch):
    monkeypatch.setattr(witness,'verify',lambda source:'/existing/source.cif')
    def ambiguous(*args): raise ValueError('Missing or ambiguous exact interface CA')
    monkeypatch.setattr(witness,'exact_interface',ambiguous)
    result=witness.source_interface({'path':'/existing/source.cif','sha256':'a'*64},{'H'},{'H','T'})
    assert result=={'status':'unavailable','reason':'ValueError: Missing or ambiguous exact interface CA','residues':[],'token_positions':[]}


def test_source_interface_hash_failure_remains_fatal(monkeypatch):
    def changed(source): raise ValueError('Source hash changed')
    monkeypatch.setattr(witness,'verify',changed)
    with pytest.raises(ValueError,match='hash changed'): witness.source_interface({}, {'H'}, {'H','T'})

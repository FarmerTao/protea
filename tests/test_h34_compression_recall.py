"""Synthetic ranking and codec fixtures; optional existing-Gemmi round trip."""
import copy
import hashlib
import json
from pathlib import Path
import shlex

import pytest

from protein_memory.workflows.h34 import h34_compression_recall as audit
from protein_memory.workflows.h34.h34_features import digest, ref
from protein_memory.storage.cards import EvidenceCardStore
from protein_memory.storage.compression import ChainwiseFoldcomp, gemmi_chains


HEADER = """data_synthetic
#
loop_
_atom_site.group_PDB
_atom_site.id
_atom_site.type_symbol
_atom_site.label_atom_id
_atom_site.label_alt_id
_atom_site.label_comp_id
_atom_site.label_asym_id
_atom_site.label_entity_id
_atom_site.label_seq_id
_atom_site.pdbx_PDB_ins_code
_atom_site.Cartn_x
_atom_site.Cartn_y
_atom_site.Cartn_z
_atom_site.occupancy
_atom_site.B_iso_or_equiv
_atom_site.auth_seq_id
_atom_site.auth_comp_id
_atom_site.auth_asym_id
_atom_site.auth_atom_id
_atom_site.pdbx_PDB_model_num
"""


def source_text(offset=0, extra_binder=False):
    lines, serial = [HEADER.rstrip()], 0
    chains = [("T", "A", "1", 0), ("H", "B", "2", 3)]
    if extra_binder:
        chains.append(("L", "C", "3", 6))
    for auth, label, entity, y in chains:
        for residue_index, name in enumerate(("ALA", "GLY")):
            for atom, shift, element in (("N", 0, "N"), ("CA", 1, "C"), ("C", 2, "C"), ("O", 2.2, "O")):
                serial += 1
                x = offset + 3 * residue_index + shift
                label_seq = 100 * int(entity) + residue_index + 1
                insertion = "A" if residue_index == 0 else "?"
                lines.append(f"ATOM {serial} {element} {atom} . {name} {label} {entity} {label_seq} "
                             f"{insertion} {x:.3f} {y:.3f} 0.000 1.0 0.0 {10+residue_index} {name} {auth} {atom} 1")
    return "\n".join([*lines, "#", ""])


def fixture_reader(path):
    """Independent parser for the simple atom-site loop used by these fixtures."""
    columns, rows = [], []
    for line in Path(path).read_text().splitlines():
        if line.startswith("_atom_site."):
            columns.append(line.split(".", 1)[1])
        elif line.startswith("ATOM "):
            tokens = shlex.split(line)
            assert len(tokens) == len(columns)
            rows.append(dict(zip(columns, tokens)))
    chains = {}
    for row in rows:
        key = row["auth_asym_id"], row["label_asym_id"], row["label_entity_id"]
        chain = chains.setdefault(key, dict(auth_asym_id=key[0], label_asym_id=key[1], entity_id=key[2],
                                           residues=[], omitted=[], issues=[]))
        number, insertion = int(row["auth_seq_id"]), row["pdbx_PDB_ins_code"]
        insertion = "" if insertion in {"?", "."} else insertion
        identity = number, insertion
        if not chain["residues"] or identity != (chain["residues"][-1]["auth_seq_id"], chain["residues"][-1]["insertion_code"]):
            chain["residues"].append(dict(auth_seq_id=number, label_seq_id=int(row["label_seq_id"]),
                insertion_code=insertion, name=row["label_comp_id"], atoms=[]))
        chain["residues"][-1]["atoms"].append(dict(name=row["label_atom_id"],
            xyz=[float(row["Cartn_"+axis]) for axis in "xyz"], element=row["type_symbol"],
            altloc="", occupancy=float(row["occupancy"]), b_iso=float(row["B_iso_or_equiv"])))
    return list(chains.values())


class SyntheticCodec:
    metadata = dict(name="synthetic_identity", version="1", synthetic=True)

    def compress(self, text):
        return text.encode()

    def decompress(self, raw):
        return raw.decode()


class SyntheticFoldseek:
    def __init__(self, records, *, reverse_l1=False, bad_roles=False, no_hits=False, fail_l1=False):
        self.by_path = {row["structure"]["path"]: row["structure"]["sha256"] for row in records}
        self.ids = sorted(self.by_path.values())
        self.reverse_l1, self.bad_roles, self.no_hits, self.fail_l1 = reverse_l1, bad_roles, no_hits, fail_l1
        self.calls = []

    def search_details(self, query, targets):
        l1 = Path(query).name == "reconstructed.cif"
        identity = Path(query).parent.name if l1 else self.by_path[query]
        assert identity not in targets
        self.calls.append(dict(query=identity, l1=l1, targets=copy.deepcopy(targets)))
        if l1 and self.fail_l1:
            raise RuntimeError("Synthetic Foldseek infrastructure failure")
        if self.no_hits:
            return []
        rows = []
        for target in reversed(sorted(targets)):
            score = .4 + self.ids.index(target) / 10 if l1 and self.reverse_l1 else .9
            assignment = dict(assignment_id="synthetic-" + target[:8], interfacelddt=score,
                              query_chains="T,H", target_chains="H,T" if self.bad_roles else "T,H",
                              query_coverage=1., target_coverage=1.)
            rows.append(dict(id=target, score=score, metric="interfacelddt",
                             method="foldseek:easy-interfacesearch", matches=[assignment]))
        return rows


@pytest.fixture
def corpus(tmp_path):
    store = EvidenceCardStore(tmp_path / "cards.sqlite", scope="synthetic-compression-recall")
    codec = SyntheticCodec()
    reconstructor = ChainwiseFoldcomp(codec=codec, parser=fixture_reader)
    records, compression = [], {}
    for index in range(4):
        path = tmp_path / f"source-{index}.cif"
        path.write_text(source_text(index * 10))
        structure = ref(path)
        annotation = tmp_path / f"annotation-{index}.json"
        annotation.write_text(json.dumps(dict(synthetic=True, source_sha256=structure["sha256"])))
        sources = [ref(annotation)]
        # Deliberately distinguish source entity identifiers in role provenance
        # from current coordinate entity identifiers 1/2.
        manifest = dict(namespace="auth_asym_id", structure_sha256=structure["sha256"],
            annotation_sha256=digest([sources[0]["sha256"]]), sequence_chain="H",
            source_annotation_hashes=[sources[0]["sha256"]],
            derived_structure=True, sequence_binding_verified=True,
            chains={auth: dict(auth_asym_id=auth, label_asym_id=label, entity_id="source-"+auth,
                               role="binder" if auth == "H" else "antigen")
                    for auth, label in (("T", "A"), ("H", "B"))})
        record = dict(evidence_id=f"synthetic-{index}", structure=structure, role_manifest=manifest,
                      sequence="AG", source_receipts=sources)
        records.append(record)
        compression[structure["sha256"]] = reconstructor.compress_structure(
            store, path, expected_sha256=structure["sha256"])
    return dict(records=records, compression_by_sha=compression, store=store, reconstructor=reconstructor)


def run(corpus, path, **provider_options):
    provider = SyntheticFoldseek(corpus["records"], **provider_options)
    result = audit.audit_compression_recall(**corpus, foldseek=provider, output_dir=path,
        foldseek_version="synthetic-foldseek-1", chain_namespace="auth_asym_id",
        allow_synthetic=True, chain_reader=fixture_reader)
    return result, provider


def test_roundtrip_preserves_namespaces_numbering_global_coordinates_and_new_hash(corpus, tmp_path):
    record = corpus["records"][0]
    source = record["structure"]["sha256"]
    before = copy.deepcopy(record)
    result = audit.reconstruct_record(record, corpus["compression_by_sha"][source], store=corpus["store"],
        reconstructor=corpus["reconstructor"], output_dir=tmp_path / "reconstructed", chain_reader=fixture_reader)
    reconstructed = result["record"]
    assert record == before
    assert reconstructed["structure"]["sha256"] != source
    assert reconstructed["role_manifest"]["structure_sha256"] == reconstructed["structure"]["sha256"]
    assert reconstructed["role_manifest"]["chains"]["H"]["entity_id"] == "source-H"
    actual = fixture_reader(reconstructed["structure"]["path"])
    expected = fixture_reader(record["structure"]["path"])
    for chain in [*actual, *expected]:
        for residue in chain["residues"]:
            residue["atoms"].sort(key=lambda atom: atom["name"])
    assert sorted(actual, key=audit._key) == sorted(expected, key=audit._key)
    assert all(row["backbone_rmsd"] == 0 for row in result["fidelity"])
    provenance = json.loads(Path(result["provenance"]["path"]).read_text())
    assert provenance["source_structure"] == record["structure"]
    assert provenance["exact_coordinates_used_for_reconstruction"] is False


def test_actual_gemmi_mmcif_roundtrip_when_existing_dependency_available(corpus, tmp_path):
    pytest.importorskip("gemmi")
    record = corpus["records"][0]
    source = record["structure"]["sha256"]
    result = audit.reconstruct_record(record, corpus["compression_by_sha"][source], store=corpus["store"],
        reconstructor=corpus["reconstructor"], output_dir=tmp_path / "gemmi-roundtrip", chain_reader=gemmi_chains)
    first = gemmi_chains(record["structure"]["path"])
    second = gemmi_chains(result["record"]["structure"]["path"])
    assert {_key: audit._mapping(row) for row in first for _key in [audit._key(row)]} == {
        audit._key(row): audit._mapping(row) for row in second}


def test_fixed_corpus_self_exclusion_stable_ties_and_full_recall(corpus, tmp_path):
    result, provider = run(corpus, tmp_path / "audit")
    assert result["exact_structure_count"] == result["l1_structure_count"] == 4
    assert len(provider.calls) == 8
    for query in result["queries"]:
        expected = sorted(set(provider.ids) - {query["source_sha256"]})
        assert [row["source_sha256"] for row in query["exact"]["ranking"]] == expected
        assert [row["source_sha256"] for row in query["l1"]["ranking"]] == expected
        assert query["eligible_target_count"] == query["available_l1_target_count"] == 3
    for k, denominator in (("1", 4), ("3", 12), ("5", 12)):
        assert result["recall_at"][k]["macro_recall"] == 1
        assert result["recall_at"][k]["denominator"] == denominator
    for call in provider.calls:
        for source, receipt in call["targets"].items():
            if call["l1"]:
                assert receipt["sha256"] != source
            else:
                assert receipt["sha256"] == source
    with pytest.raises(FileExistsError):
        run(corpus, tmp_path / "audit")


def test_compression_rank_change_is_detected_with_true_topk_denominators(corpus, tmp_path):
    result, _ = run(corpus, tmp_path / "rank-change", reverse_l1=True)
    assert result["recall_at"]["1"]["macro_recall"] == 0
    assert result["recall_at"]["3"]["macro_recall"] == 1
    assert result["recall_at"]["5"]["denominator"] == 12


def test_missing_required_chain_stays_in_recall_denominator_without_l2_fallback(corpus, tmp_path):
    missing = corpus["records"][0]["structure"]["sha256"]
    corpus["compression_by_sha"][missing]["chains"][0]["status"] = "unavailable"
    result, provider = run(corpus, tmp_path / "partial")
    assert result["l1_structure_count"] == 3 and result["l1_unavailable_queries"] == 1
    query = next(row for row in result["queries"] if row["source_sha256"] == missing)
    assert query["recall_at"]["3"] == dict(numerator=0, denominator=3, recall=0,
        reference_ids=sorted(set(provider.ids) - {missing}), retrieved_ids=[])
    assert result["recall_at"]["3"]["denominator"] == 12
    assert result["recall_at"]["3"]["numerator"] == 6
    assert result["recall_at"]["3"]["macro_recall"] == .5
    assert all(missing not in row["targets"] for row in provider.calls if row["l1"])


def test_no_exact_hits_are_undefined_not_perfect_recall(corpus, tmp_path):
    result, _ = run(corpus, tmp_path / "no-hit", no_hits=True)
    assert result["exact_no_hit_queries"] == result["l1_no_hit_queries"] == 4
    assert result["recall_at"]["1"]["query_count"] == 0
    assert result["recall_at"]["1"]["macro_recall"] is None


def test_role_swapped_assignments_are_rejected_before_ranking(corpus, tmp_path):
    result, _ = run(corpus, tmp_path / "bad-roles", bad_roles=True)
    assert result["exact_no_hit_queries"] == 4
    assert all(len(query["exact"]["rejected"]) == 3 for query in result["queries"])
    assert {row["reason"] for query in result["queries"] for row in query["exact"]["rejected"]} == {"role_mismatch"}


def test_l1_search_failure_is_explicit_and_penalized(corpus, tmp_path):
    result, _ = run(corpus, tmp_path / "search-failure", fail_l1=True)
    assert result["l1_failed_queries"] == 4
    assert result["recall_at"]["1"]["macro_recall"] == 0
    assert result["recall_at"]["1"]["successful_l1_query_count"] == 0
    assert result["recall_at"]["1"]["successful_l1_macro_recall"] is None


def test_duplicate_source_is_one_object_and_never_self_target(corpus, tmp_path):
    alias = copy.deepcopy(corpus["records"][0]); alias["evidence_id"] = "synthetic-alias"
    corpus["records"].append(alias)
    result, _ = run(corpus, tmp_path / "duplicate")
    assert result["requested_record_count"] == 5 and result["exact_structure_count"] == 4
    assert len(result["aliases"][alias["structure"]["sha256"]]) == 2


def test_conflicting_duplicate_role_binding_fails_closed(corpus, tmp_path):
    alias = copy.deepcopy(corpus["records"][0]); alias["role_manifest"]["chains"]["H"]["role"] = "antigen"
    corpus["records"].append(alias)
    with pytest.raises(ValueError, match="Conflicting"):
        run(corpus, tmp_path / "conflicting")


@pytest.mark.parametrize("change", ["source", "map", "entity", "fidelity", "frame"])
def test_changed_compression_provenance_cannot_be_reconstructed(corpus, tmp_path, change):
    record = corpus["records"][0]; token = record["structure"]["sha256"]
    compression = corpus["compression_by_sha"][token]
    if change == "source": compression["source_sha256"] = "0" * 64
    elif change == "map": compression["chains"][0]["residue_map"][0]["label_seq_id"] = 999
    elif change == "entity": compression["chains"][0]["entity_id"] = "wrong"
    elif change == "fidelity": compression["chains"][0]["fidelity"]["backbone_rmsd"] = 3.
    elif change == "frame": compression["frame"] = "centered"
    with pytest.raises(ValueError):
        audit.reconstruct_record(record, compression, store=corpus["store"], reconstructor=corpus["reconstructor"],
                                 output_dir=tmp_path / "bad-reconstruction", chain_reader=fixture_reader)


def test_changed_exact_coordinates_are_not_admitted(corpus, tmp_path):
    record = corpus["records"][0]
    Path(record["structure"]["path"]).write_text(source_text(999))
    result, _ = run(corpus, tmp_path / "changed-l2")
    assert result["exact_structure_count"] == 3
    assert any(row["stage"] == "exact" and "Hash-bound" in row["reason"] for row in result["unavailable"])


def test_extra_role_chain_must_also_be_compressed(corpus, tmp_path):
    record = corpus["records"][0]
    path = tmp_path / "three-chain.cif"; path.write_text(source_text(extra_binder=True))
    record["structure"] = ref(path)
    record["role_manifest"]["structure_sha256"] = record["structure"]["sha256"]
    record["role_manifest"]["chains"]["L"] = dict(auth_asym_id="L", label_asym_id="C", entity_id="source-L", role="binder")
    compression = corpus["reconstructor"].compress_structure(corpus["store"], path,
                                                             expected_sha256=record["structure"]["sha256"])
    compression["chains"][-1]["status"] = "unavailable"
    with pytest.raises(ValueError, match="no compressed L1"):
        audit.reconstruct_record(record, compression, store=corpus["store"], reconstructor=corpus["reconstructor"],
                                 output_dir=tmp_path / "missing-light", chain_reader=fixture_reader)


def test_synthetic_provider_cannot_silently_enter_production(corpus, tmp_path):
    with pytest.raises(ValueError, match="Production audit"):
        audit.audit_compression_recall(**corpus, foldseek=SyntheticFoldseek(corpus["records"]),
            output_dir=tmp_path / "production", foldseek_version="synthetic", chain_namespace="auth_asym_id")


def test_native_metrics_receipt_is_verified_but_outside_role_annotation_closure(corpus, tmp_path):
    metrics = tmp_path / "current-metrics.json"
    metrics.write_text('{"synthetic_metric":0.7}')
    record = corpus["records"][0]
    record["source_receipts"].append(ref(metrics))
    result, _ = run(corpus, tmp_path / "metrics-closure")
    assert result["exact_structure_count"] == result["l1_structure_count"] == 4


def test_missing_declared_role_annotation_is_not_replaced_by_other_receipts(corpus, tmp_path):
    corpus["records"][0]["role_manifest"]["source_annotation_hashes"] = ["a" * 64]
    result, _ = run(corpus, tmp_path / "missing-annotation")
    assert result["exact_structure_count"] == 3
    assert any("annotation receipt closure" in row["reason"] for row in result["unavailable"])

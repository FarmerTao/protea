"""Source-only, CPU engineering witness for real FCZ and 3Di tools."""
from __future__ import annotations

# Support receipt-bound subprocess execution by filename as well as python -m.
if not __package__:
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))
    __package__ = "protein_memory.workflows.protein"

import argparse
from pathlib import Path

from ..discovery.common import exclusive, read, digest, utcnow
from .infrastructure.native import ref, verify
from .structure_3di import ThreeDiExtractor
from .storage_pipeline import exact_interface
from protein_memory.storage.cards import EvidenceCardStore
from protein_memory.storage.compression import ChainwiseFoldcomp, FoldcompCodec


def source_interface(source, binders, chains):
    # Integrity failure is fatal. Ambiguous source geometry is an observed
    # representation limitation, and must not prevent independent FCZ/3Di checks.
    path=str(verify(source))
    try:
        return exact_interface(path,binders,chains)
    except (ValueError,RuntimeError) as exc:
        return dict(status='unavailable',reason=type(exc).__name__+': '+str(exc),residues=[],token_positions=[])


def run(config):
    root = Path(config["root"])
    if not str(root).startswith("/data/"):
        raise ValueError("Scientific representation data must remain on server /data")
    exclusive(root / "claim.json", dict(config=config, config_sha256=digest(config), started_at=utcnow()))
    sources = read(verify(config["sources"]))
    store = EvidenceCardStore(root / "cards.sqlite", scope="protein-memory-source-engineering", trusted_producers={})
    fc = config["foldcomp"]
    codec = FoldcompCodec(fc["path"], expected_sha256=fc["sha256"], license_id="MIT")
    compressor = ChainwiseFoldcomp(codec=codec)
    states = ThreeDiExtractor(root / "3di", foldseek=config["foldseek"])
    rows = []
    for target in sources["targets"]:
        source = target["source"]
        annotation = read(verify(target["annotation"]))
        binders = set(annotation["antibody_mapping"])
        chains = {c["auth_id"] for c in annotation["chains"]}
        interface = source_interface(source, binders, chains)
        try:
            comp = compressor.compress_structure(store, source["path"], expected_sha256=source["sha256"],
                                                interface_residues=interface["residues"])
        except (ValueError,RuntimeError,OSError) as exc:
            comp=dict(status='unavailable',reason=type(exc).__name__+': '+str(exc),chains=[],source_sha256=source['sha256'])
        reconstruction_error=None
        try:
            reconstruction = compressor.reconstruct_chains(store, comp) if comp.get('schema') else []
        except (ValueError,RuntimeError,OSError) as exc:
            reconstruction=[];reconstruction_error=type(exc).__name__+': '+str(exc)
        for i, chain in enumerate(reconstruction):
            path = root / "decoded" / target["target"] / (str(i) + ".pdb")
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("x") as stream:
                stream.write(chain["pdb"])
            chain["decoded_receipt"] = ref(path)
            del chain["pdb"]
        three_di = states.extract(source)
        rows.append(dict(target=target["target"], source=source, interface=interface, compression=comp,
                         reconstructed_chains=reconstruction, reconstruction_error=reconstruction_error,three_di=three_di))
    compressed = [c for row in rows for c in row["compression"]["chains"] if c["status"] == "compressed"]
    all_chains = [c for row in rows for c in row["compression"]["chains"]]
    report = dict(schema="protein-memory-real-source-storage-witness-v2", rows=rows, source_count=len(rows),
        chain_count=len(all_chains), compressed_chains=len(compressed),
        unavailable_chains=len(all_chains) - len(compressed),
        fcz_bytes=sum(c["bytes"]["fcz"] for c in compressed),
        residue_count=sum(c["residue_count"] for c in compressed),
        raw_bytes=sum(Path(row["source"]["path"]).stat().st_size for row in rows),
        three_di_available=sum(row["three_di"]["status"] == "available" for row in rows),
        interface_available=sum(row['interface']['status']=='available' for row in rows),
        compression_source_unavailable=sum(row['compression'].get('status')=='unavailable' for row in rows),
        maximum_rmsd={key: max((c["fidelity"][key] for c in compressed if c["fidelity"][key] is not None), default=None)
                      for key in ("backbone_rmsd", "common_atom_rmsd", "all_atom_rmsd", "interface_rmsd")},
        full_chain_reconstruction_count=sum(bool(r['compression']['chains']) and
            len(r["reconstructed_chains"]) == len(r["compression"]["chains"]) for r in rows),
        native_inference_calls=0, scientific_generalization_claim=False, finished_at=utcnow())
    exclusive(root / "witness.json", report)
    return dict(report=ref(root / "witness.json"), **{k: v for k, v in report.items() if k != "rows"})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    args = parser.parse_args()
    from .infrastructure.native import canonical
    print(canonical(run(read(args.config))))

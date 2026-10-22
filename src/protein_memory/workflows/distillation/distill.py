"""Training-only H34b distillation, no new native protein computation.

prepare writes discovery-only Agent requests. finalize commits both responses
before loading later-round outcomes. All result paths belong to the new run.
"""
from __future__ import annotations

# Support receipt-bound subprocess execution by filename as well as python -m.
if not __package__:
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))
    __package__ = "protein_memory.workflows.distillation"


import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path


from protein_memory.memory.two_path_distillation import (
    ACTIONS, SCHEMA, action_input_receipt, cluster_interfaces, make_requests, read, replay_skill,
    validate_responses, write_new,
)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def checked(receipt):
    if sha(receipt["path"]) != receipt["sha256"]:
        raise ValueError("Source receipt differs: " + receipt["path"])
    return read(receipt["path"])


def training_sources(root):
    # Registration only; original heldout panels are never opened.
    reg = read(root / "native-registration.json")
    inputs = {r["id"]: r for r in reg["inputs"] if r["split"] == "training"}
    phase = read(root / "scheduler-shared07-v1/training/phase-result.json")
    if phase["status"] != "complete":
        raise ValueError("Training phase incomplete")
    rows = {r["input_id"]: r["panel"] for r in phase["completed_inputs"]}
    if set(rows) != set(inputs) or len(inputs) != 30:
        raise ValueError("Training inventory differs")
    return inputs, rows


def interface_geometry(panel):
    import gemmi
    from ..protein.features import _native_manifest, structure_chains
    inp = panel["original"]["retrieval_input"]
    manifest, _, hierarchy = _native_manifest(inp, panel["input"]["target"], structure_chains)
    mapping = checked(inp["prepared_chain_mapping"])
    coordinate_receipt = action_input_receipt(panel, mapping)
    if sha(coordinate_receipt["path"]) != coordinate_receipt["sha256"]:
        raise ValueError("Action input coordinates changed")
    primary = inp["binder_chain_id"]
    roles = {r["current_auth_asym_id"]: r["role"] for r in inp["chains"]}
    residues = {}
    for chain in gemmi.read_structure(coordinate_receipt["path"])[0]:
        # Prepared PDB uses sequential per-chain indices, not CIF label_seq.
        aa = [r for r in chain if gemmi.find_tabulated_residue(r.name).is_amino_acid()]
        if chain.name not in mapping["mapping"]:
            if aa:
                raise ValueError("Unmapped protein chain")
            continue
        rows = mapping["mapping"][chain.name]
        if (len(rows) != len(aa) or [r["index"] for r in rows] != list(range(1, len(rows)+1))
                or [r.seqid.num for r in aa] != [r["index"] for r in rows]):
            raise ValueError("Coordinate/source residue mapping differs")
        current_sequence = ''.join(gemmi.find_tabulated_residue(r.name).one_letter_code for r in aa)
        if current_sequence != mapping["sequences"][chain.name]:
            raise ValueError("Action input sequence-coordinate binding differs")
        for residue, source in zip(aa, rows):
            if chain.name == primary and source["redesign"]:
                role = "cdr"
            elif roles[chain.name] == "antigen":
                role = "antigen"
            else:
                continue
            atoms = [a for a in residue if a.name == "CA"]
            if len(atoms) != 1:
                continue  # coverage remains explicit in pair comparison
            key = f'{mapping["source_chain_map"][chain.name]}:{source["source_label_position"]}'
            if (role, key) in residues:
                raise ValueError("Ambiguous source correspondence")
            residues[role, key] = atoms[0].pos
    distances = {f"{a}|{b}": ca.dist(cb) for (ra, a), ca in residues.items() if ra == "cdr"
                 for (rb, b), cb in residues.items() if rb == "antigen"}
    return dict(source_id=hierarchy["parent_id"], distances=distances,
                coordinate_receipt=coordinate_receipt, source_mapping=inp["prepared_chain_mapping"],
                role_verified=True, metric_scope="shared action-input backbone heavy-CDR/antigen CA pairs",
                coordinate_basis="verified_shared_action_input")


def normalize(panel, source):
    spec = panel["input"]
    if spec["split"] != "training" or panel["status"] != "complete":
        raise ValueError("Only completed training panels may be normalized")
    if set(panel["actions"]) != {"reference", *ACTIONS}:
        raise ValueError("Incomplete action inventory")
    reference = panel["actions"]["reference"]
    metrics = panel["original"]["metrics"]
    proxy = metrics["original_antigen_proxy"]
    pre = dict(reference_utility=reference["utility"], reference_iptm=reference["raw_iptm"],
               reference_recall=proxy["source_epitope_contact_recall"],
               reference_plddt=metrics["binder_plddt_0_100"],
               contact_fraction=panel["original"]["condition"]["contact_fraction"])
    actions = []
    for name, action in sorted(panel["actions"].items(), key=lambda x: x[1]["available_at"]):
        design = action.get("design", {})
        parent_sequence = panel["original"]["design"]["sequences"]
        sequence = design.get("sequences", {})
        relative_changes = {}
        for chain in panel["original"]["retrieval_input"]["binder_sequences"]:
            a, b = parent_sequence.get(chain, ""), sequence.get(chain, "")
            relative_changes[chain] = ([dict(position=i, before=x, after=y) for i, (x, y) in enumerate(zip(a, b), 1) if x != y]
                                       if len(a) == len(b) else None)
        obs = {k: action.get(k) for k in ("status", "policy", "raw_iptm", "utility", "admission", "raw_metrics", "selection")}
        obs.update(action_id=name, evidence_id=f'{spec["id"]}:{name}', available_at=action["available_at"],
                   changes_vs_reference=relative_changes,
                   binder_sequences={c: sequence.get(c) for c in panel["original"]["retrieval_input"]["binder_sequences"]},
                   native_changes_from_backbone=design.get("cdr_changes"),
                   source_receipts=action.get("receipts", []),
                   rationale="not_recorded", relationship="sibling alternative from same backbone",
                   gain_vs_reference=(action["utility"]-reference["utility"] if action["utility"] is not None and reference["utility"] is not None else None))
        if action["status"] != "completed":
            obs["failure"] = {k: v for k, v in action.items() if "error" in k or "failure" in k or "reason" in k}
        actions.append(obs)
    text = [f'Trajectory {spec["id"]}; target {spec["target"]}; lineage {spec["lineage"]}; round {spec["round"]}.',
            'Pre-action observations: ' + json.dumps(pre, sort_keys=True),
            'The following attempts are sibling alternatives, not sequential optimization. Agent reasoning was not recorded.']
    for a in actions:
        text.append(f'{a["evidence_id"]}: policy={json.dumps(a["policy"],sort_keys=True)}; status={a["status"]}; '
                    f'raw_ipTM={a["raw_iptm"]}; utility={a["utility"]}; delta_vs_reference={a["gain_vs_reference"]}; '
                    f'admission={json.dumps(a["admission"],sort_keys=True)}; changes_vs_reference={json.dumps(a["changes_vs_reference"],sort_keys=True)}.')
    return dict(id=spec["id"], target=spec["target"], split="training", lineage=spec["lineage"], round=spec["round"],
                group_id=panel["group_id"], context_id=panel["context_id"], source_path=source["path"], source_receipt=source,
                interface=interface_geometry(panel), pre_action=pre, original_metrics=metrics,
                original_geometry=panel["original"]["geometry"], actions=actions, trajectory_text='\n'.join(text),
                historical_scope="complete recorded action sweep; no historical Agent thought trace")


def prepare(source_root, output):
    if output.exists():
        raise ValueError("Output must be a fresh run directory")
    inputs, sources = training_sources(source_root)
    discovery_ids = sorted(i for i, v in inputs.items() if v["round"] <= 3)
    backtest_ids = sorted(i for i, v in inputs.items() if v["round"] > 3)
    rows = []
    for i in discovery_ids:
        raw = checked(sources[i])
        if raw["input"] != inputs[i]:
            raise ValueError("Registered input changed")
        rows.append(normalize(raw, sources[i]))
    clustering = cluster_interfaces(rows)
    from .infrastructure.native import ACTIONS as catalog
    requests = make_requests(rows, clustering, catalog)
    write_new(output / "DISCOVERY.json", rows)
    write_new(output / "INTERFACE_CLUSTERS.json", clustering)
    for name, request in requests.items():
        write_new(output / f"{name}-request.json", request)
    partition = dict(schema=SCHEMA, source_root=str(source_root), discovery_ids=discovery_ids, backtest_ids=backtest_ids,
                     training_sources={i: sources[i] for i in sorted(inputs)},
                     discovery_file_sha256=sha(output / "DISCOVERY.json"),
                     clusters_sha256=sha(output / "INTERFACE_CLUSTERS.json"),
                     request_hashes={n: sha(output / f"{n}-request.json") for n in requests},
                     backtest_outcomes_read=False, original_heldout_used=False, new_native_calls=0)
    write_new(output / "PREPARED.json", partition)
    print(json.dumps(dict(status="prepared", discovery=len(rows), backtest=len(backtest_ids),
                         interface_cluster_sizes=[len(c["trajectory_ids"]) for c in clustering["clusters"]],
                         request_bytes={n: (output/f"{n}-request.json").stat().st_size for n in requests}, new_native_calls=0)))


def finalize(output):
    frozen = read(output / "PREPARED.json")
    if sha(output/"DISCOVERY.json") != frozen["discovery_file_sha256"] or sha(output/"INTERFACE_CLUSTERS.json") != frozen["clusters_sha256"]:
        raise ValueError("Discovery partition or geometry changed")
    for n, value in frozen["request_hashes"].items():
        if sha(output/f"{n}-request.json") != value:
            raise ValueError("Agent request changed")
    discovery, clusters = read(output/"DISCOVERY.json"), read(output/"INTERFACE_CLUSTERS.json")
    responses = {n: read(output/f"{n}-response.json") for n in ("consolidation", "dream")}
    skills = validate_responses(responses["consolidation"], responses["dream"], discovery, clusters)
    # Exclusive durable boundary BEFORE opening any later-round panel.
    write_new(output/"CANDIDATES_FROZEN.json", dict(schema=SCHEMA, skills=skills,
        response_hashes={n: sha(output/f"{n}-response.json") for n in responses},
        backtest_outcomes_read=False, no_automatic_revision=True))
    rows = []
    for identity in frozen["backtest_ids"]:
        source = frozen["training_sources"][identity]
        raw = checked(source)
        if raw["input"]["id"] != identity or raw["input"]["split"] != "training" or raw["input"]["round"] not in (4, 5):
            raise ValueError("Unexpected backtest source")
        rows.append(normalize(raw, source))
    write_new(output/"BACKTEST_INPUTS.json", rows)
    results = [replay_skill(s, rows, discovery, clusters) for s in skills]
    write_new(output/"BACKTEST.json", dict(schema=SCHEMA, results=results, new_native_calls=0,
        candidate_frozen_sha256=sha(output/"CANDIDATES_FROZEN.json"), original_heldout_used=False))
    report = ["# H34b 训练数据：两条 skill 沉淀路径的离线测试", "",
              "仅用已有训练数据：前 3 轮 18 个输入生成候选，后 2 轮 12 个输入回测。无新设计、折叠或实验；未使用原最终测试集。",
              "", "界面先按来源对应的跨链接触距离分组，再由 Agent 在组内做文本经验聚类。Dream 由另一实际 Agent 阅读完整发现轨迹并提出可证伪假设。",
              "", "## 沉淀结果", "",
              f"- interface 簇：{len(clusters['clusters'])}；大小：{[len(c['trajectory_ids']) for c in clusters['clusters']]}",
              f"- 文本经验簇：{len(responses['consolidation']['text_clusters'])}",
              f"- 聚类路径候选：{sum(s['path']=='interface_then_text' for s in skills)}；Dream 候选：{sum(s['path']=='agent_trajectory_dream' for s in skills)}", "",
              "## 每个候选及回测", "",
              "所有候选先冻结再回测；没有按回测结果改写候选。以下正向结果也只是描述性候选证据，不是确认的可迁移 skill。", ""]
    by_id = {r["skill_id"]: r for r in results}
    for s in skills:
        r = by_id[s["id"]]
        report.extend([f"### {s['id']} · {s['title']}", "", f"- 路径：{s['path']}",
                       f"- 适用：{s['when_to_use']}", f"- 假设：{s['hypothesis']}",
                       f"- 动作优先级：{', '.join(s['action_order'])}", f"- 步骤：{'；'.join(s['steps'])}",
                       f"- 可证伪条件：{s['falsification']}", f"- 结果：{r['status']}；适用 / 完整输入 {r['applicable_inputs']} / {r['complete_inputs']}",
                       f"- 前两动作相对固定 a1,a9 的平均效用差：{r['mean_budget2_gain_vs_fixed']}",
                       f"- 正 / 负 / 零输入：{r['positive_inputs']} / {r['negative_inputs']} / {r['zero_inputs']}",
                       f"- 局限：{s['limitations']}", ""])
    report.extend(["## 解释边界", "", "- 30 个输入仅覆盖 3 个靶点来源；相似性分组不是独立性认证。",
                   "- 原轨迹是参考与九个兄弟动作的执行记录，不存在可恢复的历史 Agent 思考过程。",
                   "- interface 使用自定义来源映射 CA 局部距离一致性，不冒称 Foldseek lDDT。缺失比较不构成相似边。",
                   "- 保守固定基线可能已达最优；生成候选成功与回测增益必须分开解释。",
                   "- 项目此前已检查训练集汇总，因此本次不是预注册确认；不提供显著性或生物效果结论。"])
    (output/"REPORT_ZH.md").write_text('\n'.join(report)+'\n')
    counts = Counter(r["status"] for r in results)
    write_new(output/"COMPLETE.json", dict(status="complete", candidates=len(skills), statuses=dict(counts),
        new_native_calls=0, original_heldout_used=False, report_sha256=sha(output/"REPORT_ZH.md")))
    print(json.dumps(dict(status="complete", candidates=len(skills), statuses=dict(counts), new_native_calls=0)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=["prepare", "finalize"])
    parser.add_argument("--source-root", type=Path, default=Path("/data/tyy/protea-h34b-20261012"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.phase == "prepare":
        prepare(args.source_root, args.output)
    else:
        finalize(args.output)

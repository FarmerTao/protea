"""Corrected input-interface consolidation plus resumable actual-Agent Dream.

Run prepare once, supply actual Agent response(s), call step after each response,
then finish once ready_audit. Scientific artifacts stay in the server run.
"""
from __future__ import annotations

# Support receipt-bound subprocess execution by filename as well as python -m.
if not __package__:
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))
    __package__ = "protein_memory.workflows.distillation"


import argparse
import json
from pathlib import Path

from .distill import checked, normalize, sha, training_sources
from protein_memory.memory.two_path_distillation import (
    cluster_interfaces, make_requests, read, replay_skill, validate_responses, write_new,
)
from protein_memory.memory.iterative_distillation import (
    advance_loop, final_skills, loop_request, start_loop, validate_proposal,
)


def durable(path, value):
    """Resume a partially written phase only when an existing artifact agrees."""
    if path.exists():
        if read(path) != json.loads(json.dumps(value)):
            raise ValueError("Existing phase artifact differs: " + str(path))
    else:
        write_new(path, value)


def prepared(output):
    meta = read(output / "PREPARED.json")
    if sha(output/"DISCOVERY.json") != meta["discovery_sha256"] or sha(output/"INTERFACE_CLUSTERS.json") != meta["clusters_sha256"]:
        raise ValueError("Prepared discovery or interface groups changed")
    return meta, read(output/"DISCOVERY.json"), read(output/"INTERFACE_CLUSTERS.json")


def load_rows(meta, ids, allowed_rounds):
    rows = []
    for identity in ids:
        receipt = meta["training_sources"][identity]
        panel = checked(receipt)
        if (panel["input"]["id"] != identity or panel["input"]["split"] != "training"
                or panel["input"]["round"] not in allowed_rounds):
            raise ValueError("Unexpected panel in split")
        rows.append(normalize(panel, receipt))
    return rows


def latest_state(output):
    paths = sorted(output.glob("state-*.json"))
    state = read(paths[-1])
    if paths[-1].name != f'state-{state["round"]:02d}.json':
        raise ValueError("State round differs")
    return state


def prepare(source_root, output, max_rounds):
    if output.exists():
        raise ValueError("Use a new output directory")
    inputs, sources = training_sources(source_root)
    ids = {name: sorted(i for i, x in inputs.items() if x["round"] in rounds)
           for name, rounds in (("discovery", (1,2,3)), ("validation", (4,)), ("audit", (5,)))}
    meta = dict(schema="protein-memory-iterative-distill-v2", source_root=str(source_root), training_sources=sources,
                partitions=ids, original_heldout_used=False, new_native_calls=0,
                audit_previously_exposed=True, max_rounds=max_rounds)
    discovery = load_rows(meta, ids["discovery"], (1,2,3))
    clusters = cluster_interfaces(discovery)
    from .infrastructure.native import ACTIONS as catalog
    write_new(output/"DISCOVERY.json", discovery)
    write_new(output/"INTERFACE_CLUSTERS.json", clusters)
    meta.update(discovery_sha256=sha(output/"DISCOVERY.json"), clusters_sha256=sha(output/"INTERFACE_CLUSTERS.json"), catalog=catalog)
    write_new(output/"PREPARED.json", meta)
    request = make_requests(discovery, clusters, catalog)["consolidation"]
    request["contract"]["backtest"] = "round4 development validation followed by frozen round5 reused-data audit"
    request["contract"]["id_guidance"] = "Use itext-prefixed unique IDs, distinct from Dream proposals"
    request["task"] += (" Geometry now describes the actual shared action-input backbone. It is not refold prediction geometry. "
                        "Use multiple experiences where a shared pattern exists. Text groups organize discovery only; future "
                        "application uses the containing interface group and explicit pre-action predicates. Do not add "
                        "implicit text-pattern conditions. Failure/abstention insights may be described in pattern text, "
                        "but this recorded-action skill contract evaluates top-two action utility, not saved compute.")
    write_new(output/"consolidation-request.json", request)
    state = start_loop(max_rounds=max_rounds)
    write_new(output/"state-00.json", state)
    write_new(output/"iteration-01/request.json", loop_request(state, discovery, [], clusters, catalog))
    print(json.dumps(dict(status="awaiting_agents", interface_sizes=[len(c["trajectory_ids"]) for c in clusters["clusters"]],
                          partitions={k:len(v) for k,v in ids.items()}, max_rounds=max_rounds)))


def step(output):
    meta, discovery, clusters = prepared(output)
    state = latest_state(output)
    if state["status"] != "awaiting_agent":
        raise ValueError("Dream ready for finish; no further adaptive step")
    iteration = state["round"]+1
    folder = output/f"iteration-{iteration:02d}"
    response_raw = (folder/"response.json").read_text()
    consolidation_raw = ((output/"consolidation-response.json").read_text() if iteration == 1 else None)
    try:
        response = json.loads(response_raw)
        if iteration == 1:
            candidates = validate_responses(json.loads(consolidation_raw), {"skills": []}, discovery, clusters)
        else:
            candidates = read(output/"CONSOLIDATION_FROZEN.json")["skills"]
        # Round4 data is accessible here only when earlier feedback revealed it.
        revealed = read(output/"VALIDATION_INPUTS.json") if state["round"] else []
        proposed = validate_proposal(state, response, discovery, revealed)
        if {s["id"] for s in proposed} & {s["id"] for s in candidates}:
            raise ValueError("Duplicate skill IDs between paths")
    except (ValueError, TypeError, KeyError) as error:
        rejection_dir = folder/"rejections"
        index = len(list(rejection_dir.glob("*.json"))) + 1
        write_new(rejection_dir/f"{index:03d}.json", dict(response_raw=response_raw,
            consolidation_raw=consolidation_raw, error=str(error), unrevealed_outcomes_read=False))
        raise
    # Bind the actual submitted response before reading development outcomes.
    durable(folder/"SUBMITTED.json", dict(response=response, response_sha256=sha(folder/"response.json"),
                                          request_sha256=sha(folder/"request.json")))
    if iteration == 1:
        durable(output/"CONSOLIDATION_FROZEN.json", dict(skills=candidates,
            response_sha256=sha(output/"consolidation-response.json")))
    validation = load_rows(meta, meta["partitions"]["validation"], (4,))
    durable(output/"VALIDATION_INPUTS.json", validation)
    next_state, feedback = advance_loop(state, response, discovery, validation, clusters)
    durable(folder/"feedback.json", feedback)
    if iteration == 1:
        cluster_skills = read(output/"CONSOLIDATION_FROZEN.json")["skills"]
        durable(output/"CONSOLIDATION_DEVELOPMENT.json", dict(results=[replay_skill(s,validation,discovery,clusters) for s in cluster_skills]))
    # Write the next request before checkpoint, so retries can complete safely.
    if next_state["status"] == "awaiting_agent":
        request = loop_request(next_state, discovery, validation, clusters, meta["catalog"])
        request["reserved_skill_ids"] = [s["id"] for s in candidates]
        durable(output/f"iteration-{iteration+1:02d}/request.json", request)
    durable(output/f"state-{iteration:02d}.json", next_state)
    print(json.dumps(dict(status=next_state["status"], iteration=iteration, proposed=len(response["skills"]),
                          results=[dict(id=r["skill_id"],status=r["status"],n=r["applicable_inputs"],
                                        gain=r["mean_budget2_gain_vs_fixed"]) for r in feedback["results"]])))


def finish(output):
    meta, discovery, clusters = prepared(output)
    state = latest_state(output)
    dream_selected = final_skills(state)
    consolidation = read(output/"CONSOLIDATION_FROZEN.json")["skills"]
    consolidation_results = read(output/"CONSOLIDATION_DEVELOPMENT.json")["results"]
    supported_cluster_ids = {r["skill_id"] for r in consolidation_results if r["status"] == "backtest_positive_descriptive"}
    cluster_selected = [dict(s,status="provisional_development_supported") for s in consolidation if s["id"] in supported_cluster_ids]
    all_skills = [*consolidation, *(p["skill"] for p in state["proposals"])]
    if len({s["id"] for s in all_skills}) != len(all_skills):
        raise ValueError("Duplicate skill IDs between paths")
    # Freeze selection before opening any audit panel in this invocation.
    selected = [*cluster_selected, *dream_selected]
    durable(output/"FINAL_SKILLS_FROZEN.json", dict(skills=selected, dream_rounds=state["round"],
        selection_basis="complete positive development comparison with >=2 applicable inputs; non-retired",
        audit_previously_exposed=True, independent_confirmation=False))
    audit = load_rows(meta, meta["partitions"]["audit"], (5,))
    durable(output/"AUDIT_INPUTS.json", audit)
    selected_ids = {s["id"] for s in selected}
    audit_results = [dict(replay_skill(s,audit,discovery,clusters), selected_before_audit=s["id"] in selected_ids) for s in all_skills]
    durable(output/"AUDIT.json", dict(results=audit_results, data_scope="previously exposed training round5",
        candidates_frozen_before_audit=True, independent_confirmation=False, new_native_calls=0))
    development = {r["skill_id"]:r for r in [*consolidation_results, *(p["development"] for p in state["proposals"])]}
    results = {r["skill_id"]:r for r in audit_results}
    report = ["# 修复接口聚类与迭代 Dream：已有训练数据回放", "",
        "## 实现与解释范围", "",
        "接口使用所有兄弟动作共同消费的输入骨架；原实现错误使用参考序列的重折叠预测。距离公式、覆盖要求和0.5阈值未变。",
        "前3轮18条用于发现，第4轮6条用于迭代开发验证，第5轮6条用于候选冻结后的单次审计。第5轮此前已被项目看过，不能称作独立新测试。原最终留出集未使用；没有新设计或折叠。",
        f"接口簇大小：{[len(c['trajectory_ids']) for c in clusters['clusters']]}。聚类路径候选{len(consolidation)}个；Dream实际完成{state['round']}轮、提出{len(state['proposals'])}个新候选。",
        f"冻结的开发集正向候选：{len(selected)}。开发集反复复用，正向收益不构成泛化证明。", "",
        "## Dream 每轮反馈与修订", ""]
    for h in state["history"]:
        report.extend([f"### 第{h['iteration']}轮", "", h["reflection"], "", f"放弃旧候选：{h['retired_ids']}", ""])
        for r in h["results"]:
            report.append(f"- {r['skill_id']}：适用{r['applicable_inputs']}，相对固定基线平均差{r['mean_budget2_gain_vs_fixed']}，{r['status']}")
        report.append("")
    report.extend(["## 全部候选及单次审计", ""])
    for s in all_skills:
        d,a=development[s["id"]],results[s["id"]]
        report.extend([f"### {s['id']} · {s['title']}", "", f"- 路径：{s['path']}；Dream轮次：{s.get('iteration','不适用')}",
            f"- 适用：{s['when_to_use']}", f"- 假设：{s['hypothesis']}", f"- 动作顺序：{s['action_order']}",
            f"- 开发集：适用{d['applicable_inputs']}；平均差{d['mean_budget2_gain_vs_fixed']}；{d['status']}",
            f"- 审计前入选：{s['id'] in selected_ids}；审计：适用{a['applicable_inputs']}；平均差{a['mean_budget2_gain_vs_fixed']}；{a['status']}",
            f"- 局限：{s['limitations']}", ""])
    report.extend(["## 结论边界", "", "- 修复聚类输入来源和真实多轮反馈是实现层结论；不保证候选有效。",
                   "- 所有负例、不适用和样本不足结果保留。未按审计结果重写、重选或重新提出假设。",
                   "- 通过开发阈值的条目只称临时候选。各规则单独回放，不把重叠规则合成或宣称统一策略收益。",
                   "- 门控utility是已有工程代理；不等于亲和力、实验效果或统计显著性。"])
    report_text='\n'.join(report)+'\n'
    report_path=output/"REPORT_ZH.md"
    if report_path.exists() and report_path.read_text()!=report_text:
        raise ValueError("Existing report differs")
    if not report_path.exists():
        report_path.write_text(report_text)
    complete=dict(status="complete", dream_rounds=state["round"], consolidation_candidates=len(consolidation),
        dream_candidates=len(state["proposals"]), development_supported=len(selected),
        audit_positive_selected=sum(r["selected_before_audit"] and r["status"]=="backtest_positive_descriptive" for r in audit_results),
        new_native_calls=0, original_heldout_used=False, audit_previously_exposed=True)
    durable(output/"COMPLETE.json", complete)
    print(json.dumps(complete))


if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("phase", choices=["prepare","step","finish"])
    p.add_argument("--source-root",type=Path,default=Path("/data/tyy/protea-h34b-20261012"))
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--max-rounds",type=int,default=3)
    a=p.parse_args()
    if a.phase=="prepare":
        prepare(a.source_root,a.output,a.max_rounds)
    elif a.phase=="step":
        step(a.output)
    else:
        finish(a.output)

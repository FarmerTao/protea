"""Descriptive H34 report and fixed step/round figures from completed receipts."""
from __future__ import annotations

# Support receipt-bound subprocess execution by filename as well as python -m.
if not __package__:
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))
    __package__ = "protein_memory.workflows.discovery"


import argparse
from collections import Counter, defaultdict
import csv
import math
from pathlib import Path

from .common import exclusive, read
from .replay import mean
from ..protein.infrastructure import native

ARMS = ('base', 'p', 'd', 'pd', 'retrieval_only', 'card_store_exact_fact_control')
LABELS = dict(base='Base', p='P', d='D', pd='P+D', retrieval_only='Retrieval only',
              card_store_exact_fact_control='Exact-fact storage control', fixed='Fixed a1,a9,...',
              random='Exact random subsets', oracle='Oracle')
COHORTS = ('seen_target', 'homologous_new_target', 'distant_new_target')
METRICS = ('regret', 'retained_incumbent_regret', 'retained_utility', 'squared_prediction_error')


def aggregate_baselines(baselines):
    cohorts = {'PDL1':'seen_target','HER2':'seen_target','IL7RA':'seen_target',
               'EGFR':'homologous_new_target','TNF':'distant_new_target'}
    grouped = defaultdict(dict)
    for identity, row in baselines.items():
        grouped[cohorts[row['input']['target']]][identity] = row['values']
    result=[]
    for cohort, values in grouped.items():
        for step in range(1,9):
            for arm in ('fixed','random','oracle'):
                metrics={}
                for metric in METRICS:
                    numbers={}
                    for identity,value in values.items():
                        if arm=='fixed': number=value['fixed_curve'][step-1].get(metric)
                        elif arm=='random': number=value['random_without_replacement_curve'][step-1].get('expected_'+metric)
                        else:
                            number=(0. if value['oracle_utility'] is not None else None) if metric in ('regret','retained_incumbent_regret') else value.get('retained_incumbent_oracle_utility') if metric=='retained_utility' else None
                        if number is not None: numbers[identity]=number
                    metrics[metric]=dict(mean=mean(list(numbers.values())),available_inputs=len(numbers),
                        total_inputs=len(values),input_means=numbers,lineage_means={},available_lineage_input_pairs=0)
                for scope in ('within_parent','strict_family'):
                    for round_id in range(1,6):
                        result.append(dict(scope=scope,cohort=cohort,round=round_id,arm=arm,step=step,
                            input_count=len(values),lineage_count=0,metrics=metrics,
                            repeated_reference_curve=True))
    return result


def aggregate(rows):
    lineages = {row['lineage'] for row in rows}
    if len(lineages) != 2:
        raise ValueError('Descriptive curves require both frozen learning lineages')
    groups = defaultdict(list)
    for row in rows:
        for step in row['scores']['curve']:
            groups[(row['scope'], row['cohort'], row['round'], row['arm'], step['step'])].append((row, step))
    result = []
    for (scope, cohort, round_id, arm, step), pairs in sorted(groups.items()):
        record = dict(scope=scope, cohort=cohort, round=round_id, arm=arm, step=step,
                      input_count=len({r['input_id'] for r, _ in pairs}),
                      lineage_count=2, metrics={})
        for name in METRICS:
            by_input = defaultdict(dict)
            by_lineage = defaultdict(list)
            for row, value in pairs:
                number = value.get(name)
                if number is not None:
                    if row['lineage'] in by_input[row['input_id']]:
                        raise ValueError('Duplicate lineage/input checkpoint metric')
                    by_input[row['input_id']][row['lineage']] = number
                    by_lineage[row['lineage']].append(number)
            # Only matched two-lineage input means enter the pooled curve.
            complete = {i: mean(list(v.values())) for i, v in by_input.items() if set(v) == lineages}
            record['metrics'][name] = dict(mean=mean(list(complete.values())),
                available_inputs=len(complete), total_inputs=record['input_count'],
                input_means=complete, lineage_means={k: mean(v) for k, v in by_lineage.items()},
                available_lineage_input_pairs=sum(map(len, by_input.values())))
        result.append(record)
    return result


def diagnostics(rows, retrievals):
    groups = defaultdict(list)
    for row in rows:
        groups[(row['scope'], row['cohort'], row['round'], row['arm'])].append(row)
    output = []
    for key, records in sorted(groups.items()):
        bins = defaultdict(list)
        disagreements = []
        for row in records:
            episode = row['episode']
            for decision, feedback in zip(episode['decisions'], episode['feedback']):
                if feedback['status'] != 'measured':
                    continue
                prediction, actual = decision['predicted_utility'], feedback['utility']
                index = min(4, int(prediction * 5))
                bins[index].append((prediction, actual, row['input_id']))
                action = decision['action_id']
                d = episode['advice']['d']
                uncertainty = d.get('uncertainty', {}).get(action, {})
                discrepancy = uncertainty.get('hypothesis_disagreement')
                if discrepancy is not None and action in d.get('predictions', {}):
                    error = abs(d['predictions'][action] - (actual - episode['reference_utility']))
                    disagreements.append(dict(input_id=row['input_id'], action=action,
                        predicted_disagreement=discrepancy, absolute_error=error))
        output.append(dict(scope=key[0], cohort=key[1], round=key[2], arm=key[3],
            episodes=len(records), unique_inputs=len({r['input_id'] for r in records}),
            exposed_episodes=sum(r['episode']['exposure_count'] > 0 for r in records),
            exposed_slots=sum(r['episode']['exposure_count'] for r in records),
            total_slots=sum(r['episode']['logical_calls'] for r in records),
            recommendation_count=sum(r['episode']['agreement_n'] for r in records),
            recommendation_followed=sum(r['episode']['agreement_count'] for r in records),
            prediction_calibration=[dict(bin=i, low=i/5, high=(i+1)/5,
                pairs=len(bins[i]), unique_inputs=len({p[2] for p in bins[i]}),
                predicted_mean=mean([p[0] for p in bins[i]]), measured_mean=mean([p[1] for p in bins[i]]),
                mean_squared_error=mean([(p[0]-p[1])**2 for p in bins[i]])) for i in range(5)],
            surprise_disagreement_diagnostic=disagreements,
            prior_prediction_errors={lane: dict(
                available_episodes=sum(r['scores']['prior_prediction_errors'][lane]['n'] > 0 for r in records),
                mean_error_advantage=mean([r['scores']['prior_prediction_errors'][lane]['error_advantage']
                    for r in records if r['scores']['prior_prediction_errors'][lane]['error_advantage'] is not None]))
                for lane in ('p', 'd')}))
    retrieval_groups = defaultdict(list)
    for row in retrievals:
        for mode in ('exploit', 'explore'):
            retrieval_groups[(row['scope'], row['cohort'], row['round'], mode)].append(row[mode])
    retrieval_summary = []
    for key, values in sorted(retrieval_groups.items()):
        uses = sum(v['decision'] == 'use' for v in values)
        retrieval_summary.append(dict(scope=key[0], cohort=key[1], round=key[2], mode=key[3],
            queries=len(values), use_count=uses, abstain_count=len(values)-uses,
            use_rate=uses/len(values),
            reasons=dict(Counter(reason for v in values for reason in v.get('reasons', [])))))
    return dict(policy=output, retrieval=retrieval_summary,
                calibration_interpretation='descriptive on adaptively selected disclosed actions; repeated inputs are dependent')


def acquisition(root):
    reg = read(root/'native-registration.json')
    targets = defaultdict(Counter)
    for spec in reg['inputs']:
        panel = read(root/'sealed-native'/spec['id']/'panel.json')
        native.verify_saved(panel)
        for name, row in panel['actions'].items():
            key = (spec['split'], spec['target'], 'reference' if name == 'reference' else 'action')
            targets[key]['slots'] += 1
            if row['utility'] is None:
                targets[key]['missing'] += 1
            else:
                targets[key]['measured'] += 1
                targets[key]['admitted'] += int(row['admission']['admitted'])
                targets[key]['rejected'] += int(not row['admission']['admitted'])
    ledger = root/'native-reservations.jsonl'
    import json
    counts = Counter(json.loads(line)['kind'] for line in ledger.read_text().splitlines())
    return dict(**charged_costs(reg, counts),
                measurements=[dict(split=k[0], target=k[1], kind=k[2], **v) for k,v in sorted(targets.items())],
                all_phase_resources_released=all(read(root/'scheduler'/phase/'phase-result.json')['all_resources_released']
                    for phase in ('training', 'heldout')))


def charged_costs(registration, counts):
    kinds = ('backbone', 'mpnn', 'fold')
    current = {k: counts.get(k, 0) for k in kinds}
    prior = registration.get('prior_charged_counts', dict.fromkeys(kinds, 0))
    cumulative = {k: current[k] + prior[k] for k in kinds}
    caps = registration.get('cumulative_caps', registration['limits'])
    if any(current[k] > registration['limits'][k] or cumulative[k] > caps[k] for k in kinds):
        raise ValueError('Reported charged reservations exceed registered caps')
    return dict(native_counts=current, caps=registration['limits'],
                prior_charged_counts=prior, cumulative_charged_counts=cumulative,
                cumulative_caps=caps, predecessor=registration.get('predecessor'))


def learning_summary(learning):
    rows = []
    for name, lineage in sorted(learning['lineages'].items()):
        for s in lineage['snapshots']:
            probes = s['probe_results']
            rows.append(dict(lineage=name, round=s['round_id'], training_count=s['training_count'],
                p_admitted=s['p_gate']['admitted'], p_gate=s['p_gate'],
                d_lifecycle_counts=dict(Counter(s['method_statuses'].values())),
                planned_probes=len(s['probe_plans']), measured_probes=len(probes)))
    return rows


def draw(curves, folder):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    plt.rcParams.update({'font.family':'DejaVu Sans', 'font.size':9, 'axes.titlesize':10,
        'axes.spines.top':False, 'axes.spines.right':False, 'axes.grid':True,
        'grid.alpha':.15, 'legend.frameon':False, 'savefig.bbox':'tight', 'pdf.fonttype':42})
    colors = dict(zip(ARMS, ('#000000','#0072B2','#E69F00','#009E73','#CC79A7','#777777')))
    colors.update(fixed='#56B4E9',random='#D55E00',oracle='#999900')
    plot_arms=(*ARMS[:5],'fixed','random','oracle')
    lookup = {(r['scope'],r['cohort'],r['round'],r['arm'],r['step']):r for r in curves}
    def points(scope, cohort, arm, mode, metric):
        x = list(range(1,9)) if mode == 'step' else list(range(1,6))
        values = []
        for i in x:
            key = (scope,cohort,5,arm,i) if mode == 'step' else (scope,cohort,i,arm,2 if metric=='regret' else 8)
            row = lookup.get(key)
            value = row['metrics'][metric]['mean'] if row else None
            values.append(float('nan') if value is None else value)
        return x, values
    paths=[]
    for scope in ('within_parent','strict_family'):
        for mode in ('step','round'):
            fig, axes=plt.subplots(3,2,figsize=(11,9),squeeze=False)
            for i,cohort in enumerate(COHORTS):
                for j,metric in enumerate(('regret','retained_utility')):
                    axis=axes[i,j]
                    for arm in plot_arms:
                        x,y=points(scope,cohort,arm,mode,metric)
                        axis.plot(x,y,label=LABELS[arm],color=colors[arm],marker='o',markersize=3,
                                  linestyle='--' if arm in ('fixed','random','oracle') else '-',alpha=.85)
                    axis.set_title(cohort.replace('_',' '))
                    axis.set_xlabel('Selected action step (round 5)' if mode=='step' else 'Frozen learning round')
                    axis.set_ylabel(('Action regret' if mode=='step' else 'Two-action regret') if metric=='regret'
                                    else ('Retained utility' if mode=='step' else 'Eight-step retained utility'))
                    axis.set_xticks(range(1,9) if mode=='step' else range(1,6))
            handles,labels=axes[0,0].get_legend_handles_labels()
            fig.legend(handles,labels,loc='upper center',ncol=3,bbox_to_anchor=(.5,1.01))
            fig.suptitle(scope.replace('_',' ')+' — descriptive computational proxy',y=1.045)
            fig.text(.5,-.02,'Same 6 seen-target + 2 homologous + 2 distant final inputs reused across two lineages and five snapshots.\n'
                     'Input means require both lineages; missing values are not imputed; no checkpoint selection.',ha='center',fontsize=8)
            fig.tight_layout()
            for suffix in ('pdf','png'):
                path=folder/(mode+'_curves_'+scope+'.'+suffix)
                if path.exists(): raise FileExistsError(path)
                fig.savefig(path,dpi=300)
                paths.append(native.ref(path))
            plt.close(fig)
    return paths


def fmt(value):
    return 'NA' if value is None else f'{value:.4f}'


def report(root):
    root=Path(root).resolve()
    if not str(root).startswith('/data/'):
        raise ValueError('Scientific reports remain under server /data')
    folder=root/'reports'
    exclusive(folder/'descriptive-report.claim.json',dict(evaluation=native.ref(folder/'EVALUATION.json')))
    evaluation=read(folder/'EVALUATION.json')
    curves=aggregate(evaluation['rows'])+aggregate_baselines(evaluation['baselines'])
    value=dict(schema='protein-memory-descriptive-report-v2', root=str(root), evaluation=native.ref(folder/'EVALUATION.json'),
        curves=curves, diagnostics=diagnostics(evaluation['rows'],evaluation['retrievals']),
        acquisition=acquisition(root), learning=learning_summary(read(root/'FROZEN_LEARNING.json')),
        inference='descriptive only; no hypothesis test, confidence interval, or selected best checkpoint',
        external_benchmarks=evaluation['external_benchmarks'])
    value['figures']=draw(curves,folder)
    exclusive(folder/'DESCRIPTIVE_REPORT.json',value)
    with (folder/'CURVES.csv').open('x',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=['scope','cohort','round','arm','step','metric','mean','available_inputs','total_inputs'])
        writer.writeheader()
        for row in curves:
            for metric,stat in row['metrics'].items():
                writer.writerow({**{k:row[k] for k in ('scope','cohort','round','arm','step')},'metric':metric,
                    **{k:stat[k] for k in ('mean','available_inputs','total_inputs')}})
    selected=[r for r in curves if r['scope']=='within_parent' and r['cohort']=='seen_target' and r['step']==2]
    lines=['# H34 系列描述性实验报告','',
        '固定 5 轮、2 条记忆学习线；30 个训练输入，10 个最终输入，每次最多 8 个不同动作。',
        '本实验使用确定性可执行策略；效用为计算性结构代理，不能解释为实验结合能力。',
        '相同最终输入用于所有冻结快照，未选择最佳轮次；两个学习线先在输入内平均。', '',
        '## 主分析：熟悉靶点的新语境，前两动作遗憾','',
        '| 轮次 | 策略 | 动作遗憾 | 可用输入 / 总输入 |','|---|---|---:|---:|']
    for row in selected:
        stat=row['metrics']['regret']
        lines.append(f"| {row['round']} | {LABELS.get(row['arm'],row['arm'])} | {fmt(stat['mean'])} | {stat['available_inputs']} / {stat['total_inputs']} |")
    lines.extend(['','动作遗憾排除原始方案；保留原始方案后的效用和遗憾另列。缺失结果不填补。',
        '', '## 成本与资源','',
        '失败调用保留在预算账本中；下表同时列出已封存前序实验的费用。','',
        '| 调用类型 | 本次计费 | 前序失败计费 | 累计计费 | 累计上限 |',
        '|---|---:|---:|---:|---:|'])
    for kind in ('backbone','mpnn','fold'):
        costs=value['acquisition']
        lines.append(f"| {kind} | {costs['native_counts'][kind]} | {costs['prior_charged_counts'][kind]} | {costs['cumulative_charged_counts'][kind]} | {costs['cumulative_caps'][kind]} |")
    lines.extend(['',f"本次所有阶段资源已释放：{value['acquisition']['all_phase_resources_released']}。",'',
        '## 范围限制','',
        '- 新靶点 EGFR 与 TNF 分别报告，不能与熟悉靶点混作一个泛化结论。',
        '- 存储控制检验相同事实的读写一致性；有损几何检索召回见单独审计。',
        '- BioDesignBench、EvoAgentBench 和旧自由文本策略未执行，原因见既定基准可用性审计。',
        '- 这是方法开发样本，不提供统计确认、湿实验效果或通用 agent 自进化结论。',
        '', '全部逐输入、逐动作、门控与暴露分层数据保存在 EVALUATION.json、DESCRIPTIVE_REPORT.json 和 CURVES.csv。'])
    with (folder/'REPORT_ZH.md').open('x') as stream: stream.write('\n'.join(lines)+'\n')
    return value


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',required=True)
    args=parser.parse_args()
    value=report(args.root)
    print(native.canonical(dict(schema=value['schema'], figures=len(value['figures']))))

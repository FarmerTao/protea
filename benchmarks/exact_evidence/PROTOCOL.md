# 精确动作证据对照（探索性，2026-09-29）
用户授权修改并再实验。固定两臂legacy/exact，各10次候选评估+初始最多11Fold；重复也计成本，不补跑。Agent并行、Fold max1。同CRLF2/初始/模型/seed42/Fold973520。没有额外Dream建议、无新在线Skills，不变更约束和Agent输出。

唯一集成变化是LONG-TERM DESIGN MEMORY块：legacy保留当前检索+前缀截断；exact替换为当前任务已完成历史边的精确短表（父本、from/to、loss差、gate、同父本、重复）。2000字符上限，完整行，当前父本失败/重复优先，再最近其他边。历史数据只读，无额外Fold。这是“检索/呈现整条路径”的修复对照，精确组覆盖事实与legacy不完全相同，不能声称严格等信息排版消融。两臂均保留常规原生记忆写入和其它上下文。

主指标A10（全部已评估loss含初始incumbent），另报合格gate incumbent、最低loss、阈值、重复、精确成功类型匹配与实际输入。单对不能确认稳定收益。预期减少重复或已知同父本失败再尝试，降低A10；没有改善则保留负结果，不重抽/扩样。源树中的gate失败loss改善只标注为loss改善，绝不当作合格成功。输入中真实变异由序列差确定，delta=child-parent，负值好；未知gate明确unknown。

本轮不更新旧实验，不切换用户级dual backend，不修改Harness计算服务。所有新正式文件进入/data/tyy/dev/protein_memory。完成全部预算后独立核Fold/CIF/scope/provider/source/输入单变量；旧alpha不变。

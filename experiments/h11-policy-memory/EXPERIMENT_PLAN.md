# H11 前瞻实验
采用ASSUMPTIONS A-001–A-014。目标是分别测量共享新采样工具下，结构检索与Dream策略的额外作用。

三组：strong_text（文本历史）/typed_memory（文本+原生序列+结构检索，无Dream）/typed_dream（同typed_memory，加可选Dream策略）。每组种子108/109/110，40槽，360科学槽。工程最多2次复折叠，排除统计。

主指标固定40槽的admitted best-so-far均值；失败/未尝试不补位。先按种子比较typed_dream减typed_memory、typed_memory减strong_text，再汇报配对均值及三个原始差值，不将3种子包装为确证。报告峰值、admitted数、序列多样性、策略消耗和实际变化、模型token及时间。

采样算法、阈值、Dream日程、100000completion token/36已记录调用上限均在本文件建立时预定；模型deepseek/deepseek-v4-flash。错误区分provider、Laya、工具、预算；不将错误伪装成hold。

旧H10仅方法开发诊断；不得导入其成果到任何新科学臂。历史只用固定H4。每轮查询历史只取本轨迹此前最优admitted实际结构，保持原始生成条件。09以上服务器禁用，05独立GPU lease。

流程：逐层实现→CPU检查→新真实工程见证→同族独立假设复核/文档复演→冻结源码及9注册→启动并验证。冻结以后源码变动必须另起cohort，原始槽不得重跑。

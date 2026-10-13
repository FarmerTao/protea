# 定向资料核查
2026-09-29。没有本地papers/literature可用；检索作者/官方来源。以下用于界定贡献，不代表穷尽新颖性检索。

- ALDE：https://github.com/jsunn-y/ALDE；Nature Communications论文https://www.nature.com/articles/s41467-025-55987-8 。官方代码公开GB1/TrpB组合完整景观模拟，具有模型/采集基线。生产模式未见标签填0是占位，不能拿这些0做真实标签或regret。论文网页本次打开受重定向限制；数据与接口细节以官方README核查。可支持低成本已测标签benchmark，但不证明binder结构作用。
- Knowledge-Design：https://arxiv.org/abs/2305.15151 。逆折叠知识精炼已有memory-retrieval机制，不能称本项目第一个蛋白记忆。这里只核查摘要与任务边界，不对完整方法作优越性判断。
- Dream-RSI：https://github.com/zhengkid/Dream-RSI 。官方README的核心是已记录搜索树作为回放模拟器，低成本比较探索策略，不只是LLM总结。当前项目Dream经验压缩是借鉴，不能声称复现Dream-RSI；对未测蛋白编辑回放不能生成真实Fold或适应度。官方页面本次标注完整代码仍在准备。

本文所有方法收益是待测假设。局部结构相近不保证编辑有效，不能忽略远程上位性。现有具体编辑技能零提供的历史例子只能定位适用性瓶颈。

- CoVES（2024）：https://www.nature.com/articles/s41467-024-45621-4 ，作者论文报告基于局部结构上下文的残基偏好用于组合变体设计。说明“局部结构有用”或“迁移残基偏好”不能作为本项目独占新意。本项目若有贡献，应在少量已观测父子边的程序记忆与自主Agent接口、证据与反例控制上实证建立；当前尚无此证明。

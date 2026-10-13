# 原生用户记忆与蛋白记忆统一入口

正式源码：/data/tyy/dev/protein_memory/src/protein_memory/adapters/dual_memory.py
插件目录：/data/tyy/dev/protein_memory/integrations/harness-dual
backend 名称：protein-memory-dual
factory：protein_memory.adapters.dual_memory:make_backend

新会话可通过 Harness 的插件加载机制载入上述目录，并选择 memory.backend=protein-memory-dual。插件配置 everos_url 必须指向同时提供原生 API 与 protein 扩展的 EverOS 服务；app_id/project_id 默认 protein-design/general，可显式设置。用户与 Agent ID 来自 Harness services 的唯一身份配置，不能由正文或插件配置替换。传输凭据沿用各已有 backend 的配置能力，不在此文档记录密钥。

行为：
- user_id 查询调用原生 LongTermMemoryBackend，保留原生 episodes/profiles 转换。
- agent_id 查询调用蛋白 HarnessBackend；它本身读取原生 agent_cases/agent_skills/episodes，并保留治理过滤，避免原生第二次查询绕过技能撤回。
- 普通聊天仅走原生写入。显式 design_case_v2/protein_design_case_v2、metadata.target 或 memory_domain=protein-design 时，同时写原生会话与蛋白证据；不从自由文本猜测科学条件。
- consult/observe/蛋白反馈走蛋白接口，其他反馈沿用原生处理。
- 任一写入失败均返回False，不把部分成功写成全部成功；底层重试仍为各原有接口语义，未实现跨后端原子事务或恰好一次交付。

2026-09-29：主目录新增实现、插件注册和tests/test_dual_memory.py；13项新增及原适配器回归测试通过，Ruff通过。真实LongTermMemoryBackend搭配模拟传输验证了用户episode、消息user ID；不是线上LLM记忆质量评测。一次测试错误把原生消息dict当成对象，修正断言后通过。未更改现有实验源码或私密运行配置，未重启服务；此入口尚未切换到当前实验。普通对话与EverOS效果持平仍待同预算评测。

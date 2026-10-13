## 同靶点蛋白检索 → 经验适用性（2026-09-24）

- 新增 `consult(retrieval=..., design_context=...)`；同靶点、完整条件、评估协议、操作类型硬匹配，源证据资格在检索 top-k 前约束。ESM/Foldseek 命中通过 source IDs 关联到有效经验/已发布技能。
- Laya 逐候选 Choice：适用、不适用、不确定。仅适用进入 items；未知/服务失败不作为建议；按检索顺序返回，不增加连续分数重排。不传 retrieval 保持旧行为。
- Codex MCP、通用工具 schema、HTTP、RemoteMemoryStore、Harness 参数接通；Pi 通用 JSON 入口说明更新。嵌套结构文件路径执行 artifact roots 检查。
- 服务器完整回归 **123 passed, 5 skipped**，Ruff 通过；经验/治理合成回放 **8/8、7/7**。日志 `benchmark-results/protein-consult/`。
- 新测试覆盖来源关联、三分类、不同靶点/条件/协议排除、服务失败、异常索引 ID 丢弃、撤回来源排除、顺序/预算与 MCP/HTTP/Harness 参数传递。
- ESM、Foldseek、Laya 在新增测试中为明确替身；未宣称本次新流程已完成真实模型联合运行或蛋白质量验证。未重启现有宿主；需加载新代码并传入 retrieval 使用新流程。五层存储和独立技能验证要求不变。

## 2026-09-24：所有 Jev 云端调用替换为本地 Laya

- 四处运行时判断（操作归一化、经验充分性、适用性、治理遗忘）统一使用 `LayaJudgment`；旧 `JevJudgment` 仅为本地客户端的兼容别名。生产代码不再读取 TypeSafe 云端密钥，也不回退云 API。
- 服务部署在 `zkln-08:127.0.0.1:8092`，独立 `.venv-laya`，CPU 推理。源码锁定 `84ca7240348e6fb3b8145d2d9f6266d5125747d8`，权重 revision `e4e9ddf21a7b1903b7acffd8814ad4307bf63a67`；镜像下载的大文件与官方 SHA-256 一致。路径与启动命令见 `docs/LAYA.md`。
- 完整基础回归 **110 passed, 5 skipped**；Ruff 检查通过。合成经验回放 **8/8**、治理回放 **7/7**。这些回放使用显式替身，不衡量模型准确率。
- 真实本地 HTTP / CPU 推理：choice、score、noul 三种响应类型通过；短请求分别约 **199 / 76 / 68 ms**（仅三次 smoke 样本，不是延迟 benchmark）。超长证据返回 **422**，禁止静默截断后晋升/治理。
- 结果位于 `benchmark-results/laya/`：`live-smoke.json`、`regression.txt`、`evolution.json`、`governance.json`。`adapter-contract-failure.json` 保留最初适配函数命名错误导致的 500，随后修复并重跑；这不是 PyPI 版本缺失功能。
- 未评估真实蛋白任务的判断质量或置信度校准；大组证据可能超过本地模型上下文而保持待判断。没有修改原始证据、身份隔离或独立技能验证要求。已有宿主进程需要重新加载代码才能切换客户端；未重启无关服务，未添加开机启动任务。

以下为各历史版本的验证记录，其中 Jev 云端描述不再代表当前后端。

## Jev 决定经验沉淀（替代旧固定门槛）

- 移除生产代码中的净支持≥3经验晋升门槛。Jev Choice 直接决定 promote_prefer / promote_avoid / hold，未另加数量或概率门槛。
- 保留可比性、去重、有效来源检查；技能发布的独立验证规则不变。
- 基础回归 **92 passed, 5 skipped**；合成回放 **8/8**。新增验证一组可批准、多组可拒绝，以及缺配置/超时不得自动晋升、显式重试恢复。
- 所有模型决定在工程测试中为显式脚本替身；没有真实 Jev 质量提升的证据。回放数据明确存储 jev_decision。
- 浏览器检查通过，移除“净支持 / 3”控件，改为模拟 Jev 足够/不足/不可用。
- 旧固定门槛创建的推荐在下一次刷新重新评估。Jev 未配置时保持待判断，不回退固定门槛。
- 结果：`benchmark-results/jev-sufficiency/`。

## 2026-09-22：流程图与跨 Agent 接入

- 完整回归：**90 passed, 5 skipped**。随后补齐嵌套 schema 与 MCP contract resource，相关接口测试 **5 passed, 1 skipped**。
- 新增 native MCP 子进程测试：stdio MCP → RemoteMemoryStore → HTTP → EverOS 扩展，覆盖 evolve/consult/export_skill 错误返回与 schema resource。底层原生文本服务与蛋白索引是显式测试替身。
- 通用 AgentTools 与 HTTP capabilities 使用统一操作注册表；验证固定身份、未知参数拒绝、异步工具调用；Harness 的普通工具反馈不会成为科学证据。
- Chromium 浏览器检查通过：四个场景、播放/暂停、步进/节点选择、技能阈值及反例撤下、接入代码切换、390px 移动布局、减少动画偏好；无页面脚本错误。
- Codex 命令以本机 `codex mcp add --help` 核对；未修改用户实际 Codex 配置。Pi 插件更新了操作列表，未在真实 Pi 会话运行。未宣称所有宿主均已部署。
- 页面是说明性模拟，不执行真实模型。脚本：`scripts/check_visualization.cjs`；截图和检查结果：`benchmark-results/visualization/`。

## 2026-09-22：Jev 与自进化技能闭环

- 全套基础环境回归：**86 passed, 5 skipped**。随后补充并发验证事务检查，最终相关 evolution/five-layer 测试 **28 passed**（包含新增并发用例）。
- 原生 EverOS 环境存储/接口测试：**4 passed**，包含真实原生 LanceDB 上运行新闭环；LLM delivery 使用明确替身，不代表生产部署。
- 可复跑合成 benchmark：`benchmarks/evolution/run.py`，**8/8 检查通过**；数据为 `benchmarks/evolution/cases.json`。
- 覆盖：三组独立证据门槛、重复根序列与同组去重、协议/姿势不匹配、反例及来源撤回、follow/override 不计支持、发现与验证隔离、发布与失效、MCP/服务端入口、Jev typed-response 契约和低置信度/错误回退。
- 运行环境未配置 `TYPESAFE_API_KEY`。未调用真实 Jev，未评估其领域校准、延迟收益或真实蛋白成功率。Jev 接入使用官方 API；测试使用显式 transport 替身。
- 技能自动沉淀为已执行步骤/避用模板的候选，验证结果由上游评价器明确提交；系统不自动执行这些验证，也不训练 AF 分数校正模型。发现数据不能充当验证数据。
- 新流程默认同步刷新，适用于几十至几百条记录；`evolve(consolidate)` 可交给外部后台调度。未新增异步任务队列。
- 未迁移生产数据或切换运行中的 EverOS。所有改动同步至 `/data/tyy/dev/protein_memory`。
- 日志：`benchmark-results/evolution-20260922/{regression.txt,final-targeted.txt,native.txt,replay.json}`。

## 2026-09-19：共享 LanceDB 与结构分级检索

- 基础环境回归：**73 passed, 5 skipped**；原生依赖测试另用 EverOS 环境执行。
- 原生 EverOS 环境：`tests/test_native_index.py` 与 `tests/test_native_services_contract.py` 合计 **3 passed**。真实 `.index/lancedb` 读写，使用临时隔离 root，不启动 LLM。
- 覆盖：复用原生 manager 表实例、幂等写入、SQLite 新向量为空、cosine 排序、身份/模型隔离、治理资格在第一阶段限额之前过滤、纯结构候选不截断，以及旧向量迁移读回后清除。
- 分级检索测试的 Foldseek 是记录候选集的替身，用于验证传参和顺序；本轮不宣称重新完成真实 Foldseek 生物学 benchmark。既有 Foldseek 工具测试继续保留。
- 生产数据未迁移，旧服务未替换；真实服务启动仍需要既有 LLM 配置。此结果是存储与流程正确性验证，不是 binder 成功率或检索加速的证据。
- 远程测试日志：`benchmark-results/lancedb-20260919/`。

# 验证记录

## EverOS 同进程蛋白扩展（2026-09-19）

- 默认 CLI/MCP/配置工厂改为 RemoteMemoryStore；Agent 不加载 ESM/Foldseek 或创建证据数据库。EverOS app 安装扩展，直接调用其原生 service；原有九个操作和五层治理代码继续复用。
- 全套 **73 passed、4 skipped**（22.76 秒）。新增服务端边界五项验收覆盖检查点与预算、情景/事实冲突与撤回、技能验证与来源失效、序列状态过滤与 project/agent 隔离、结构文件根目录与操作白名单。抽取服务为明确测试替身。
- 真实 EverOS Python 环境的 DTO/service 兼容检查 **1 passed**（11.15 秒），使用原生 Add/Flush/Search/Get DTO，抽取/检索函数为替身；验证同进程调用契约，不声称真实模型抽取成功。
- 隔离实例使用原生 create_app 与所有原生 lifespan，扩展加载成功，但在 LLM startup 因缺 api_key/base_url 退出；没有关闭、覆盖或迁移已有 18791 服务和数据。
- 原有五层验收保持；新架构不自动补齐原先声明的自动压缩、科学裁决、定时守护或评分器训练缺口。生产切换与旧客户端附件迁移尚未完成。
- 原生通用多模态 parser 保留；本次新增蛋白专用服务端入口，不伪称已替换上游 parser 或将 ESM/Foldseek 融为同一个向量空间。

## 双模态检索收敛（2026-09-17）

- 按用户决定排除 ProTrek，保留 app/project/agent 数据隔离、EverOS 与五层职责。序列仍为 ESM；结构改为 Foldseek `easy-interfacesearch`。
- **48 passed、3 skipped**（25.54 秒）；Ruff lint/format 通过。新增 interface 能力检查、不降级、真实 report 链映射格式、assignment 去重/保留、NaN/无穷/越界分数拒绝测试。三个跳过项仍为可选外部依赖/服务测试；本轮未重跑真实 EverOS 与 ESM。
- 真实 Foldseek 官方 Linux AVX2 构建 `463739e0014a1549a527de589102cde98f802f37`，公开 1tim 复合物自匹配 **通过**，interface lDDT=1.0，A,B → A,B，约 0.57 秒（单次微型输入，非规模性能测试）。报告保存结构/二进制 SHA-256，路径 `benchmark-results/2026-09-17-interface/report.json`。
- 真实构建逐链输出的 qchains/tchains 为空；适配层已从 companion complex report 严格匹配并补全，不猜测生物角色。
- 本轮证明接口接通及原有行为回归通过；未证明远缘界面召回、binder 成功率或 AF3 评分器改善。旧单链 alntmscore 不与新 interfacelddt 混比。
- 复现与已知限制见 `docs/TWO-MODALITIES.md`。

## 0.3 五层基础闭环（2026-09-16）

基于 EverOS 保留五层职责，新增事实/技能的来源与状态治理、检查点、预算内上下文、生命周期审计；没有增加第三方运行依赖。

- **42 passed、3 skipped**（26.54 秒）：跳过可选外部 Harness、ESM 与显式启用的真实服务测试。CLI/MCP 使用真实子进程与 HTTP 替身，MCP 九个工具的注册已检查，新增 checkpoint/context/manage/maintain 已实际调用。
- 实际 Harness 环境单独验证：**1 passed**（4.07 秒）；EverOS HTTP 使用测试替身。
- 真实 EverOS 1.3.1 联调：**1 passed**（116.66 秒），隔离合成项目。验证短观察实际抽取和召回、检查点恢复、4000 字节上下文预算、撤回后远端旧 episode 不再进入默认召回、原始结果仍可读取。报告：`benchmark-results/2026-09-16-five-layer-live/report.json`。
- 固定五层行为验收：**15/15 场景通过**。报告与原始日志：`benchmark-results/2026-09-16-five-layers/`。这是明确 HTTP 替身下的工程验收，不是 EverOS 抽取准确率或蛋白效果 benchmark。
- 验收覆盖：条件化事实冲突/更正、预测来源不能升格为实测、禁止丢弃事实条件、撤回向派生事实与技能传播、已知原生 skill 来源失效、TTL/pin/幂等审计、蛋白索引在 top-k 前排除失效记录、检查点重启恢复与修订冲突、完整任务预算、技能候选/不同 run 验证/发布/失败阻止复用/回滚、跨项目隔离、中断的派生写入默认不可用、防止归档绕过撤回或替代状态、长技能不截断后注入。
- Ruff lint/format、Pi esbuild、0.3.0 wheel/sdist 构建通过。HTML JavaScript 语法通过，浏览器核验新版五层状态与更正/保留动画，无 JavaScript 错误。

复现：`uv run python benchmarks/five_layers.py --output benchmark-results/five-layers`。真实服务测试命令见 `docs/FIVE-LAYER-USAGE.md`。

**仍未宣称完成：**宿主自动压缩钩子、自动科学事实/技能提案、空闲时定时守护、原生无来源历史的完整治理、10K 条目负载、AF3 评分器自训练、真实蛋白效果提升。工作检查点需宿主调用，维护在访问时执行或由部署方调度；科研原文默认保留。当前来源校验检查显式字段与状态，不自动证明一段证据蕴含某条科学结论。

## 0.2 EverOS 重构（2026-09-16）

独立项目：`zkln-08:/data/tyy/dev/protein_memory`。EverOS 1.3.1 为真实长期记忆服务；SQLite 只承担证据附件、发送队列与可选蛋白索引。以下结果与后文 0.1 历史基线分开报告。

### 最终代码验证

- 独立 Python 3.10 环境：**27 passed、3 skipped**；跳过外部 Harness、ESM checkpoint 和需显式启用的在线测试。单元及 CLI/MCP 测试使用明确的 HTTP 测试替身，不算真实 EverOS 性能测试。
- 在实际 Harness 环境补跑插件发现与 DesignMemory 协议测试：**1 passed**；该测试的 EverOS HTTP 端仍为测试替身。
- 最终无虚构工具调用的短观察，连接真实 EverOS 完成写入、抽取、索引检查、召回与错误 assay 排除：**1 passed（96.12 秒）**。写入耗时 92.49 秒，形成 episode；原文中的“表达失败、结合未测”及 `binding=null` 完整保留。
- Ruff lint/format、Pi 扩展 esbuild 构建、0.2.0 wheel 与源码包构建通过。未运行真实 Pi LLM 会话。
- 更新后的 HTML 已检查 JavaScript 语法，并在浏览器核验写入/召回动画交互，无 JavaScript 错误。

### 真实服务的小型工程 benchmark

`benchmark-results/2026-09-16-everos-live-02/`：4 条合成记录、4 个查询，每个查询比较无条件过滤与蛋白条件过滤，共 8 次检索。

| 指标 | EverOS 无条件过滤 | EverOS + 适配层条件过滤 |
| --- | ---: | ---: |
| 平均 recall | 1.00 | 1.00 |
| 平均 precision | 0.25 | 1.00 |
| 应为空的查询正确率 | 0.00 | 1.00 |
| 原始证据关联率 | 1.00 | 1.00 |

四条记录均由真实服务抽取为 episode；没有生成 agent case。单条摄入约 61–142 秒，单次查询约 0.56–1.68 秒。以上只验证条件隔离与证据关联，不代表真实蛋白设计效果或大规模检索质量。

该四记录运行使用中间版本的一次显式合成 evidence-read 工具包装；最终实现已移除该包装，没有用虚构工具轮次绕过 case 抽取门槛。最终格式另由 `benchmark-results/2026-09-16-everos-short-observation/report.json` 的真实短观察测试验证；四记录整组尚未用最终格式重跑。

`benchmark-results/2026-09-16-everos-live-01/` 保留早期 flush 超时的失败报告，不计入成功结果。发送队列保存阶段，可显式重试；网络响应丢失时仍可能产生重复远端记录。

### 部署状态与边界

- 当前服务缺少 embedding/rerank，vector/hybrid/agentic、技能抽取等能力未启用；本次真实验证使用 keyword。没有宣称已验证技能自动学习。
- 实测 agent search 携带 session 过滤返回 HTTP 500，适配层因此在有限候选池内检查条件；不保证全库所有符合条件的记录都能召回。
- 为恢复现有 EverOS 模型调用，按原 Harness 锁文件安装并构建其缺失的 UI/model-service 产物；原仓库 Git 工作树保持干净，未重启或改写 EverOS 配置。
- 未自动切换用户客户端配置，未迁移或删除已有用户记忆。使用原 agent/app/project 身份可继续访问原生记忆。
- 本轮未重跑真实 ESM；Foldseek 仍只有替身验证。科学冲突治理、评分器改进循环与湿实验效果尚未实现或验证。

复现方法见 `README.md` 与 `benchmarks/README.md`。真实服务测试必须显式配置地址，并使用隔离的合成项目。

## 独立项目迁移（2026-09-16）

已迁至 `zkln-08:/data/tyy/dev/protein_memory`，逐文件哈希校验 57 个原文件一致，包含两组历史 benchmark 的全部结果。
原 Harness 中的项目副本已移除，原仓库工作树干净。新项目已初始化独立 Git，并创建自己的 `.venv`（基础、MCP、开发依赖）。
新环境测试：18 passed、2 skipped；跳过的是需要外部 Harness 和可选 ESM checkpoint 的测试。
新路径的数据校验及三组各两题的迁移 smoke test 通过，结果位于 `benchmark-results/2026-09-16-migration-smoke/`。

2026-09-15。这里只报告软件行为，不报告科研性能提升。

- 最终目录运行：13 项通过（12 项核心/接口测试 + 1 项真实 ESM 测试）。MCP 使用真实 stdio 子进程与官方 Python client。
- Harness：针对 OpenDDE `5a9d299f8e6c73425a0605aa5718ee4f292b00b5`，验证插件发现、MemoryBackend 协议以及 DesignMemory 写入/检索；原始 tool result 可从 metadata 中恢复。
- ESM：本地 `esm2_t12_35M_UR50D` checkpoint `6fbf070e65b0b7291e7bbcd451118c216cff79d8`，CPU，480 维，自身序列召回 cosine=1.0。使用已有缓存，无权重下载。运行环境 torch 2.7.1、transformers 5.15.1。
- Pi：扩展经 esbuild 构建；用 registerTool host shim 驱动真实 Python CLI，验证 remember/recall/get、原文保留与错误传播。没有运行真实 Pi LLM 会话。
- 打包：wheel 构建通过，已安装到干净 Python 3.10 虚拟环境，基础包没有第三方运行依赖。
- Python Ruff lint/format、Pi Prettier、skill frontmatter 验证通过。
- Foldseek：命令构造、输出映射和结构哈希检查通过替身测试；没有调用真实 Foldseek 二进制。

复现核心测试：在本项目执行 `uv run pytest -q`。MCP/Harness 不可导入时，相关测试显式跳过。
真实 ESM 检查可设置 `PROTEIN_MEMORY_TEST_ESM=/path/to/local/checkpoint`，使用已有 torch/transformers 环境运行
`python -m pytest tests/test_optional_esm.py -q`；没有设置时显式跳过。

尚未验证：真实客户端长期会话、完整 binder 设计运行、大规模数据库负载、Foldseek 生物学检索质量和湿实验效果。

## Benchmark 配套验证

- 数据：192 条合成记录；240 道文本题与 24 道序列题，含独立 dev/test target_group。
- 文本 test：unfiltered/text/none 各 160 题，均 0 错误。证据 recall 分别为 0.90625/1.0/0.0；条件来自输入，合成模板重复，这不是科研性能排名。
- ESM test：16 道随机序列自身召回，CPU 实际执行，0 错误，recall=1.0、MRR=1.0、precision=0.5（每次返回两个候选）。不代表功能或结构泛化。
- 完整结果位于服务器项目内 `benchmark-results/2026-09-15-text/` 与 `benchmark-results/2026-09-15-esm/`；结果已通过 `.gitignore` 排除。
- 真实历史、结构检索相关性和在线设计 benchmark 尚未运行；真实 case 导入器提供数据入口，gold 标签需审核。

## 2026-09-23：Jev 治理与遗忘复核

- 显式 `maintain` 复核有效、未固定的派生 lesson / 已发布 skill；原始实验、失败证据和候选技能不自动归档。普通检索只做确定性到期检查。
- Jev 选择保留 7/30 天、可撤销归档或待人工复核；低置信度、不可用时保持状态。相同输入未到复核时间不重复调用。审计及计划保存在 `pm_audit`、`pm_governance_reviews`。
- 基础测试 **94 passed, 5 skipped**；相关 evolution/five-layer **32 passed**；原生 EverOS 契约与 LanceDB **4 passed**；Ruff 通过。浏览器四场景与五层明细、四处 Jev 调用图在桌面和移动布局通过。
- 合成治理回放 **7/7**：`benchmarks/governance/cases.json`、`benchmarks/governance/run.py`，结果 `benchmark-results/governance/replay.json`。决策由脚本注入，不证明真实 Jev 判断正确性或蛋白设计效果。
- 当前未安装定时任务；宿主需主动调用 `maintain`。真实 Jev API 尚未运行，生产服务尚未切换。

# 0.2 重构决策（历史）

0.3 已新增五层治理与检查点，当前实现以 [五层使用说明](FIVE-LAYER-USAGE.md) 和 [设计约束](FIVE-LAYER-CONTRACT.md) 为准。以下保留 0.2 的决策及当时边界。

后续实现必须遵守 [五层设计约束与审计](FIVE-LAYER-CONTRACT.md)：五层职责不可删减；本文“范围以外”表示当前缺口，不表示从最终架构移除。

## 保留什么

EverOS 是唯一生产文本记忆引擎：通过 HTTP v2 使用其交互切分、抽取、索引和召回。
不修改其数据库、安装包源码或运行中服务的配置。旧的 agent/app/project 身份可继续读取原生案例和技能。

SQLite 留作不可变证据附件、交付状态和可选蛋白索引；本地 BM25 只在历史 benchmark 中显式使用。
项目独立保留在 `/data/tyy/dev/protein_memory`，客户端依旧不绑定 Harness runtime。

## 实测驱动的兼容处理

1. 服务 1.3.1 无 embedding / rerank；keyword 可用，hybrid、reflection、skill_extraction 等被禁用。
2. agent search 携带 session filter 实测 HTTP 500，无 filter 搜索正常。
   当前扩大 EverOS 候选池，逐条核对附件条件，再取最终 top-k；明确标注不是全库预过滤。
3. agent case 的默认最少工具轮数为 3。一条蛋白结果经常达不到门槛。
   短观察使用 agent 专用 evidence owner 的 EverOS episode；真实宿主轨迹保留原工具调用。
   不复制工具调用来凑轮数，不把观察伪装成已验证技能。
4. add / flush / indexing 是不同状态。附件库记录 pending、added、submitted，status 另外检查索引。
   普通 flush 失败只重试 flush；请求响应不确定仍可能出现远端重复，按证据 ID 去重展示。
5. 引擎不同记忆类型的原生分数不直接比较。适配层按 rank 融合，保留每一条原生分数与来源。

## 原生历史与原始证据

旧 case / skill 没有新附件时标注 legacy_unlinked，不编造条件和 sources。
显式条件请求只返回能够验证条件的已关联记录；无条件请求继续保留原生历史记忆。
旧记录的 source_case_ids、approach、quality、技能全文全部保留。
`get(everos:...)` 返回上次召回快照；`get(证据ID)` 返回完整原文，可离线使用。

宿主 `protein_design_case_v2`（及旧别名 `design_case_v2`）从 tool result 中解析，保留完整 case。
construct、assay 等仅取显式字段；身份条件冲突报错。真实用户画像不进入该领域适配器。

## 本次范围以外

科学冲突裁决、失效关系执行、评分器自改进、前瞻湿实验及全库条件索引仍未实现。
HTML 的更正与评分循环继续标注拟议机制。EverOS skill extraction 的存在不等于当前部署已启用。
自动切换用户全部客户端配置不在此次重构中；README 给出环境变量和插件接入方式。

## 环境修复

真实联调初期，已有 EverOS 的宿主模型服务缺少 `ui-tui/dist/model-service.js`，写入报 no_bundle。
在原 Harness 的锁文件约束下补装前端依赖并执行已有 build 脚本，构建恢复，原仓库 git 工作树保持干净。
没有重启 EverOS、改变模型配置或显示/复制凭据。

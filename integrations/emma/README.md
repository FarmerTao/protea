# Agentic Hallucination Design / EMMA 适配

保留宿主设计逻辑，通过子类覆盖四个记忆生命周期入口，不改写宿主源文件。父代多链序列逐链进入 ESM，不拼接；结构进入 Foldseek interface。普通任务上下文、群体与反馈在 none 组也保留。检索结果按通道轮流取，保留原生分数，不相加；未验证的原生技能不注入提示。

已在服务器真实 Python 3.12 宿主环境运行 `--check-only`，IL13 示例接口检查通过；它只导入真实类、解析配置、核对入口，不执行 LLM 或折叠模型。主项目测试另验证结构附件不丢失、缺模态标注、预算不截断证据、宿主吞掉检索错误时实验仍失败。

```bash
cd /data/tyy/dev/protein_memory
PYTHONPATH="$PWD/src" /data/tyy/dev/Agentic-Hallucination-Design/.venv/bin/python \
  integrations/emma/run_benchmark.py \
  --host-root /data/tyy/dev/Agentic-Hallucination-Design \
  --config /data/tyy/dev/Agentic-Hallucination-Design/examples/anti_il13_antibody_design.yaml \
  --output "$PWD/benchmark-results/NEW-UNIQUE-RUN" \
  --arm dual --run-id pm-unique-dual-42 --seed 42 --cycles 3 --family IL13 --split dev --check-only
```

实际执行需要移除 `--check-only`，配置 `PROTEIN_MEMORY_EVEROS_URL`、ESM checkpoint/revision、Foldseek 二进制以及宿主模型凭据和 folding 环境。每个 arm 使用不同的新输出目录及 run-id（同时作为 EverOS project）。启动器关闭 speculative design，便于先验证严格顺序可见性；none 组使用同样设置。输出目录已存在时拒绝执行。

`memory-benchmark.jsonl` 保存实际宿主回合、候选原始字段、每通道召回、被跳过的模态与耗时；检索失败即使被宿主捕获也会让该实验明确失败。候选结构多 seed 全量元信息保留，目前仅第一个结构建界面索引。没有结构的初始父代明确标注缺模态，不伪造结构或调用次数。

**尚待实现/验证：**完整在线 pilot、底层 fold 重试/批次/初始评估成本、真实 LLM token 账本、自动导出 design_trajectory 输入、测试集隔离检查、统计汇总、原生检索就绪屏障。当前 `flush` 是传输状态检查，不承诺抽取完成。宿主可能截断拼入提示的上下文，后续需记录最终实际注入内容后才能严格比较上下文成本。不要将当前接口检查称为有效性 benchmark。

## 成本与上下文更新

新增 `cost-ledger.jsonl` 和 `.summary.json`：记录 host_predict_batch 边界的批次/候选提交，包含宿主重试及失败；同一单调时钟记录全程墙钟时间，不将并行持续时间相加。`executed_model_calls` 仍为 null，因为底层多 seed、ensemble、内部重试及缓存尚未逐次观测。

从宿主结构化 `LLM[...] in=... out=...` 消息记录 reported token，cache token 不重复累加。`llm_usage_complete=false`：未报告的失败请求及 EverOS 服务端 token 未覆盖，缺报告保持 null。`host_returned` 只表示宿主函数正常返回，不等于设计达标。日志记录不采集无关内容或凭据。

候选摘要现在包含宿主平铺 ipTM 等指标及失败门限，完整回合留在 metadata 和审计文件；提示不重复携带整个 metadata。支持通过记录 ID 读取完整证据。此优化有预算行为测试，尚无真实设计收益结论。

`runtime.env.example` 提供已知的 EverOS/ESM/Foldseek 路径。2026-09-17 当前 SSH 会话未配置 LLM 凭据和 OpenDDE 路径，两个相关项目均未找到 `.env`；已请求用户提供常用运行入口，尚未启动真实 GPU 对照。

## 实验配置指纹

启动器新增 `--family`（必填）和 `--split`，生成 experiment-manifest.json，记录 Agent/工具/初始状态及代码 SHA-256。输出目录、项目身份和 memory 开关不参与配对控制指纹，检索预算仍参与；更换模型、折叠设置或轮数会改变指纹。清单只写摘要，不导出 API key 等配置凭据。运行状态区分 prepared/running/host_returned/error；host_returned 不代表科学目标达标。当前仍缺模型权重与远端服务版本指纹，声明 family 也不能替代序列/结构聚类检查。

后续检查已从现有 compute 容器的只读挂载定位到 OpenDDE code、checkpoint 和 common 数据。使用 `emma:last`、上述代码与数据挂载、正确 PYTHONPATH 运行 `runner/inference.py --help` 已通过（禁用网络、未分配 GPU）。初次未设置 PYTHONPATH 的检查失败，修正后成功；两次原始日志在 `benchmark-results/runtime-preflight-20260917/`。路径已写入 runtime.env.example。此结果证明 Python 入口可加载，不证明 GPU 推理和全部输入数据就绪；LLM 配置入口仍待用户提供。

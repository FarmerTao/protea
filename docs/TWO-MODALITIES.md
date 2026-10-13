# 两个蛋白模态（2026-09-17）

## 已确定的边界

- 序列：现有 ESM embedding 索引，固定 checkpoint 身份，不混用不同版本向量。
- 结构：Foldseek `easy-interfacesearch`，输入包含界面的复合物 PDB/mmCIF。
- 不引入 ProTrek。EverOS 保留；工作、情景、语义、程序与遗忘五层不改变。
- app/project/agent 与 EverOS 服务地址共同隔离原始证据及蛋白索引。治理状态和条件仍在蛋白 top-k 前过滤。
- 选择所需通道再读取原始证据；未实现跨通道自动融合、模型对齐或 AF3 评分器自训练。

## 结构结果如何读

`metric=interfacelddt`，`method=foldseek:easy-interfacesearch`。每条记录按其命中界面中的最高分排序，所有 assignment 保留在 `interface.matches`，含 query/target 链映射、双向 TM-score 和覆盖率。它们衡量相似性，不是亲和力或成功率。

当前 Foldseek 构建的逐链 TSV 中 qchains/tchains 为空，适配层从伴随的 complex report 按复合物标识、链和 assignment 关联并去重。缺失或歧义映射、非法分数、结构哈希变更均显式失败。生物链角色不自动推断，`chain_roles_verified=false`。多界面复合物仍需要调用者选择符合目标的界面；本轮未增加生物角色模型。

要求二进制支持 `easy-interfacesearch`，旧版不静默回退。当前每次查询构建临时结构库，适合小规模验证，尚未优化为持久索引。

## 真实接口复现

服务器独立项目 `/data/tyy/dev/protein_memory` 中安装了私有二进制 `.tools/foldseek/bin/foldseek`，未修改全局 PATH。应用通过 `PROTEIN_MEMORY_FOLDSEEK` 指向该路径即可启用。

```bash
.venv/bin/python benchmarks/interface_smoke.py \
  --foldseek "$PWD/.tools/foldseek/bin/foldseek" \
  --structure benchmark-results/2026-09-17-interface/1tim.pdb \
  --output benchmark-results/interface-repeat
```

公开输入来自 [Foldseek 官方 1tim 示例](https://github.com/steineggerlab/foldseek/blob/master/example/1tim.pdb.gz)，算法入口见 [官方 interface 文档](https://github.com/steineggerlab/foldseek#interface)。数据、原始 TSV/report 和结构哈希保存在 `benchmark-results/2026-09-17-interface/`；二进制版本及 SHA-256 记录在 report.json。

真实 1tim 自匹配 interface lDDT=1.0，链映射 A,B → A,B，验证了命令执行、输出解析和记录关联。它仅是接口 smoke，不能证明远缘检索精度、binder 效果或性能优势。ESM 路径本轮未改变，旧版自身召回成绩也不能作为双模态质量结论。

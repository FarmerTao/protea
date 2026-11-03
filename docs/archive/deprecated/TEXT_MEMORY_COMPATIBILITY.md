# Protein Memory 文本记忆与身份

本文描述当前实现；旧 design/workflow 分区和“用户消息回退到 agent”方案已停用。

## Harness 消息路由

| 消息 | 路由 | 说明 |
|---|---|---|
| 用户文本 | 配置的 conversation backend → EverOS `users/` | 未配置或投递失败时 `store` 返回 `False`；不写入 agent 记忆 |
| assistant/tool 执行记录 | `agents/<configured-agent>/.cases/` | 通用和设计经验使用同一真实 agent 身份 |
| 显式设计 JSON | 同一 agent 的 case 和原始证据 | `design_case_v2` / `protein_design_case_v2` 字段用于领域分类，不切换 agent |
| 混合文本块 | 分离设计块、用户对话和 agent 记录 | 邻接普通文本不会被设计 JSON 吞掉；独立投递失败仍会报告 |

`HarnessBackend` 构造函数绑定 app/project/agent；消息中的身份字段不能覆盖它。
`recall(user_id=...)` 只委托 conversation backend；`recall(agent_id=...)` 只读取配置
agent 的 case/skill。旧 `WorkflowMemory` 入口保留兼容，但已经委托统一 agent 存储。

## 内容分类与技能

蛋白 case 由明确的设计 schema、序列、结构引用或设计标记识别，不依赖 agent 名称。
结构/序列引用在注册时保存稳定 ID、哈希和角色；结构比较必须提供链角色。

所有 PROTEA 新 skill 只由 cluster / Dream 发布到原 case 所属 agent：

- cluster：匹配角色的 Foldseek-interface / MMseqs2 门槛 → text embedding → Laya complete-link 归组。
- Dream：按内容领域反思普通 case；封存数值轨迹复用真实历史树回放。

无生物引用的设计 case 只走文本归组，不推断结构或序列相似性。不同 agent 的案例
不会自动混合，`protein-design` 仅在显式配置为真实 agent ID 时创建。

## 示例

```python
messages = [
    {"role": "user", "content": "帮我设计一个抗体"},
    {"role": "assistant", "content": "需要确认目标抗原"},
]
# 用户消息交给 conversation backend；assistant 记录保留在配置 agent 下。
# 缺少用户 backend 时返回失败，不把用户消息塞到 agent 下。
ok = await backend.store("session-1", messages)
```

详细目录、失败重试和验证限制见 [agent_case_discriminative.md](agent_case_discriminative.md)。

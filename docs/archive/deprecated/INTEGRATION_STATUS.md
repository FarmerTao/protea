# Protein Memory 集成状态

## ✅ 已完成的工作

### 1. 文档整理与归档
- 核心文档：`ARCHITECTURE.md`, `STORAGE_PLAN.md`, `mcp.md`
- 历史分析文档归档到 `docs/archive/`
- 更新 `docs/README.md` 索引

### 2. OpenDDE Harness Plugin 集成
**位置**：`/data/tyy/dev/opendde_harness/opendde_harness/plugin/memory/protea/`

**文件**：
- `opendde-harness-plugin.toml` - Plugin manifest
- `__init__.py` - Plugin factory 函数

**状态**：✅ Plugin 已被 harness 扫描到

### 3. 文本记忆兼容性修复
**问题**：原代码在没有 `conversation_backend` 时无法存储用户对话

**当前行为**：不再将用户消息降级为 agent 记忆。
- 用户文本委托配置的 `conversation_backend`；缺少或失败时显式返回投递失败。
- 普通与设计 agent case 共存于 `agents/<configured-agent>/.cases/`。
- 所有新 skill 仅通过 cluster / Dream 发布，领域不改变 agent 身份。

**存储架构**：
```
protea/<project>/
├── users/<user>/...                      # 原生用户记忆
├── agents/<configured-agent>/.cases/...  # 通用与设计 case
├── agents/<configured-agent>/skills/...  # 两条学习路径
└── runs/<configured-agent>/<task>/...
```

当前实现与测试限制见 [agent_case_discriminative.md](agent_case_discriminative.md)。

### 4. Storage 架构实现
**已实现**：
- `src/protein_memory/storage/blob.py` - 内容寻址 blob 存储（zstd 压缩）
- `src/protein_memory/storage/evidence.py` - 集成 BlobStore
- `src/protein_memory/storage/cli.py` - 管理命令（init/stats/verify/migrate）

**状态**：✅ 核心实现完成

### 5. Dream 系统简化
**保留**：
- `trajectory_dream.py` - 核心 Dream 模块
- `dream_utils.py` - 共享工具函数

**删除**：
- `experimental/` - 实验性 Dream 模块
- `workflows/` - 未使用的工作流

**Laya 触发点**：
- `trajectory_dream_trigger` - 判断何时触发 dream
- `trajectory_cluster_trigger` - 判断何时聚类
- ✅ Skills 沉淀由 Laya 判断，不需要 agent 参与决策

## ⚠️  待完成

### 1. Harness 环境依赖
需要安装：
```bash
cd /data/tyy/dev/opendde_harness
.venv/bin/pip install zstandard
```

### 2. Harness 配置修复
修改 `~/.opendde_harness/config.json`：
- `providers.yunjintao.baseUrl` → `apiBase`
- `providers.yunjintao.api` → `apiMode`

### 3. 设计实验测试
启动测试任务验证 plugin 集成：
```bash
ddeharness tui
# 或
ddeharness protein-design validate <task.yaml>
```

## 技术细节

### Plugin Factory
```python
# opendde_harness/plugin/memory/protea/__init__.py
def create_harness_backend(ctx):
    """Plugin factory for OpenDDE Harness."""
    from protein_memory.adapters.harness import make_backend
    return make_backend(ctx)
```

### 文本记忆存储

用户文本使用 conversation backend，agent 文本使用构造函数配置的身份。
不自动切换到 `default` 或 `protein-design`；宿主来源仅写入 `source`。
参见 [TEXT_MEMORY_COMPATIBILITY.md](TEXT_MEMORY_COMPATIBILITY.md)。

## 下一步

1. 安装 harness 依赖（zstandard）
2. 修复 harness 配置文件
3. 启动测试设计实验
4. 验证文本记忆存储和检索
5. 验证 Dream 系统自动触发

## 相关文档

- `docs/TEXT_MEMORY_COMPATIBILITY.md` - 文本记忆兼容性详细说明
- `docs/STORAGE_PLAN.md` - 存储架构设计
- `docs/archive/` - 历史分析文档

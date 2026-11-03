# Protein Memory - 文件清理指南

## 🎯 目标：保留新实现，移除 EverOS 依赖的旧代码

---

## ✅ 保留的文件（新实现，无 EverOS 依赖）

### 核心模块
```
src/protein_memory/
├── __init__.py                      ✅ 保留（已更新）
├── protein_memory.py                ✅ 保留（新实现，主类）
├── mmseqs2_wrapper.py               ✅ 保留（新实现）
├── foldseek_wrapper.py              ✅ 保留（新实现）
├── evidence_graph.py                ✅ 保留（新实现）
│
├── storage/                         ✅ 保留（Chain-of-Evidence）
│   ├── __init__.py
│   ├── evidence_reference.py        ✅ 无 EverOS 依赖
│   ├── skill_with_evidence.py       ✅ 无 EverOS 依赖
│   └── migrate_evidence_schema.py   ✅ 无 EverOS 依赖
│
└── validation/                      ✅ 保留
    ├── __init__.py
    └── applicability_validator.py   ✅ 无 EverOS 依赖
```

---

## ❌ 删除的文件（旧代码，有 EverOS 依赖）

### 需要删除的文件
```
src/protein_memory/
├── __main__.py                      ❌ 删除（旧代码）
├── roles.py                         ❌ 删除（旧代码）
├── laya_server.py                   ❌ 删除（旧代码）
├── server.py                        ❌ 删除（旧代码）
│
├── adapters/                        ❌ 整个目录删除
│   ├── agent_tools.py
│   ├── conversation.py
│   ├── design_bridge.py
│   ├── everos_extension.py          ← EverOS 依赖
│   ├── harness.py
│   ├── native_runtime.py
│   └── remote.py
│
├── memory/                          ❌ 检查后删除有依赖的
│   ├── case_learning.py             ? 可能有依赖，检查
│   ├── evolution.py                 ? 可能有依赖
│   ├── governance.py                ? 可能有依赖
│   └── trajectory_dream.py          ? 可能有依赖
│
└── storage/                         
    ├── agent_case.py                ❌ 删除（有依赖）
    ├── agent_catalog.py             ❌ 删除（有依赖）
    ├── everos.py                    ❌ 删除（EverOS 专用）
    ├── project.py                   ❌ 删除（有依赖）
    ├── project_files.py             ❌ 删除（有依赖）
    ├── store.py                     ❌ 删除（有依赖）
    └── workflow.py                  ❌ 删除（有依赖）
```

---

## 🔧 清理脚本

### 方式 1：手动删除（推荐，安全）

```bash
cd src/protein_memory

# 删除旧文件
rm -f __main__.py roles.py laya_server.py server.py

# 删除有依赖的目录
rm -rf adapters/

# 删除 storage 中有依赖的文件
cd storage/
rm -f agent_case.py agent_catalog.py everos.py project.py project_files.py store.py workflow.py
cd ..

# 检查 memory/ 目录（可能需要手动判断）
# 如果这些文件不被新代码使用，可以删除
```

### 方式 2：自动清理脚本

```bash
#!/bin/bash
# clean_everos_deps.sh

echo "🧹 清理 EverOS 依赖的旧代码..."

cd src/protein_memory

# 备份（安全起见）
echo "📦 创建备份..."
tar -czf ../../protein_memory_backup_$(date +%Y%m%d_%H%M%S).tar.gz .

# 删除旧文件
echo "🗑️  删除旧文件..."
rm -f __main__.py roles.py laya_server.py server.py

# 删除 adapters
echo "🗑️  删除 adapters/ 目录..."
rm -rf adapters/

# 删除 storage 中有依赖的文件
echo "🗑️  清理 storage/ 目录..."
cd storage/
rm -f agent_case.py agent_catalog.py everos.py project.py project_files.py store.py workflow.py
cd ..

echo "✅ 清理完成！"
echo "📦 备份保存在: ../../protein_memory_backup_*.tar.gz"
```

---

## ✅ 清理后的干净结构

```
src/protein_memory/
├── __init__.py                      # 包入口
├── protein_memory.py                # 主类
├── mmseqs2_wrapper.py               # MMseqs2 包装
├── foldseek_wrapper.py              # Foldseek 包装
├── evidence_graph.py                # 证据图
│
├── storage/                         # 仅保留 Chain-of-Evidence
│   ├── __init__.py
│   ├── evidence_reference.py
│   ├── skill_with_evidence.py
│   └── migrate_evidence_schema.py
│
└── validation/
    ├── __init__.py
    └── applicability_validator.py
```

---

## 🔍 依赖检查

清理后检查是否还有 EverOS 依赖：

```bash
# 检查所有 Python 文件
find src/protein_memory -name "*.py" | xargs grep -l "everos\|EverOS"

# 应该返回空（无结果）
```

---

## 📦 新的依赖列表

### Python 包
```
memvid>=0.1.0          # 文本/向量搜索
```

### 系统工具
```
MMseqs2                # 序列搜索
Foldseek               # 结构搜索
```

### 无需依赖
- ❌ EverOS
- ❌ 其他 OpenDDE 组件

---

## ✨ 验证清理成功

### 1. 导入测试
```python
# 应该可以正常导入
from protein_memory import ProteinMemory

# 应该没有 EverOS 相关导入
mem = ProteinMemory("./test_memory")
```

### 2. 依赖检查
```bash
# 检查 import
python -c "from protein_memory import ProteinMemory; print('✅ 导入成功')"

# 检查没有 everos
grep -r "everos\|EverOS" src/protein_memory/ && echo "❌ 还有依赖" || echo "✅ 无依赖"
```

---

## 🎯 总结

清理后的 Protein Memory：
- ✅ 保留 Memvid（文本/向量搜索）
- ✅ 保留 MMseqs2/Foldseek（序列/结构搜索）
- ✅ 保留 Chain-of-Evidence（无 EverOS 依赖）
- ✅ 移除所有 EverOS 依赖
- ✅ 干净、独立、可移植

**运行清理脚本即可完成！** 🎉

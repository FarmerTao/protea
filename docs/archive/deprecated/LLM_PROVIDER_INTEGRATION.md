# LLM 模型接入标准化方案分析

## 问题：不同厂商 API 格式各异

### 原始问题
```python
# OpenAI
response = openai.ChatCompletion.create(
    model="gpt-4",
    messages=[{"role": "user", "content": "Hello"}],
    temperature=0.7
)

# 扣子（Coze）
response = coze.chat(
    bot_id="bot_123",
    user_id="user_456",
    query="Hello",
    stream=False
)

# 智谱 AI
response = zhipu.invoke(
    model="glm-4",
    prompt=[{"role": "user", "content": "Hello"}],
    temperature=0.7
)

# Anthropic
response = anthropic.messages.create(
    model="claude-3-5-sonnet",
    max_tokens=1024,
    messages=[{"role": "user", "content": "Hello"}]
)
```

**挑战**：
- ❌ 每个厂商 API 都不同
- ❌ 切换模型需要改代码
- ❌ 维护成本高
- ❌ 测试复杂

---

## 解决方案架构

### 方案 1：LiteLLM（统一抽象层）

**核心思想**：所有厂商统一到 OpenAI 格式

```python
# 安装
pip install litellm

# 统一调用
from litellm import completion

# OpenAI
response = completion(
    model="gpt-4",
    messages=[{"role": "user", "content": "Hello"}],
    api_key="sk-..."
)

# 扣子（通过 OpenAI 兼容接口）
response = completion(
    model="coze/bot_123",
    messages=[{"role": "user", "content": "Hello"}],
    api_key="coze_key",
    api_base="https://api.coze.com/v1"
)

# 智谱 AI
response = completion(
    model="zhipu/glm-4",
    messages=[{"role": "user", "content": "Hello"}],
    api_key="zhipu_key"
)

# Anthropic
response = completion(
    model="anthropic/claude-3-5-sonnet",
    messages=[{"role": "user", "content": "Hello"}],
    api_key="anthropic_key"
)
```

**优势**：
- ✅ 统一接口
- ✅ 自动处理格式转换
- ✅ 支持 100+ 厂商
- ✅ 自动重试、负载均衡

**LiteLLM 内部处理**：
```python
# LiteLLM 内部逻辑（简化）
def completion(model, messages, **kwargs):
    # 1. 解析 model 前缀
    provider, model_name = parse_model(model)  # "zhipu/glm-4" → ("zhipu", "glm-4")
    
    # 2. 转换为厂商格式
    if provider == "zhipu":
        payload = {
            "model": model_name,
            "prompt": messages,  # OpenAI messages → 智谱 prompt
            "temperature": kwargs.get("temperature", 0.95),
        }
        response = zhipu_api.invoke(payload, api_key=kwargs["api_key"])
        
    elif provider == "anthropic":
        payload = {
            "model": model_name,
            "messages": messages,
            "max_tokens": kwargs.get("max_tokens", 4096),
        }
        response = anthropic_api.create(payload, api_key=kwargs["api_key"])
    
    # 3. 标准化响应
    return standardize_response(response)
```

---

### 方案 2：OpenAI 兼容接口（厂商自适配）

**核心思想**：厂商提供 OpenAI 兼容的 API 端点

```python
# 很多厂商现在提供 OpenAI 兼容接口

# SiliconFlow（硅基流动）
from openai import OpenAI

client = OpenAI(
    api_key="sk-silicon-...",
    base_url="https://api.siliconflow.cn/v1"
)

response = client.chat.completions.create(
    model="Qwen/Qwen2.5-7B-Instruct",
    messages=[{"role": "user", "content": "Hello"}]
)

# 通义千问
client = OpenAI(
    api_key="sk-tongyi-...",
    base_url="https://dashscope.aliyuncs.com/compatible-mode/v1"
)

# 智谱 AI（v4 SDK 兼容）
client = OpenAI(
    api_key="zhipu_key",
    base_url="https://open.bigmodel.cn/api/paas/v4"
)
```

**优势**：
- ✅ 直接用 OpenAI SDK
- ✅ 无额外依赖
- ✅ 厂商维护兼容性

**局限**：
- ⚠️  不是所有厂商都支持
- ⚠️  特殊功能可能不兼容

---

### 方案 3：Provider Registry（OpenDDE Harness 方案）

**架构**：LiteLLM + Provider Registry + 统一配置

```python
# 1. Provider Registry 定义
@dataclass
class ProviderSpec:
    name: str                    # 厂商名称（如 "zhipu"）
    keywords: tuple[str, ...]    # 模型关键词（如 "glm", "chatglm"）
    env_key: str                 # 环境变量名（如 "ZHIPUAI_API_KEY"）
    display_name: str            # 显示名称
    via_driver: str              # 通过哪个驱动（如 "openai"）
    default_api_base: str        # 默认 API 地址
    model_overrides: dict        # 模型特殊参数

# 2. 注册所有厂商
PROVIDERS = [
    # OpenRouter（网关）
    ProviderSpec(
        name="openrouter",
        keywords=("openrouter",),
        env_key="OPENROUTER_API_KEY",
        display_name="OpenRouter",
        is_gateway=True,
        default_api_base="https://openrouter.ai/api/v1",
    ),
    
    # 智谱 AI
    ProviderSpec(
        name="zhipu",
        keywords=("glm", "chatglm", "zhipu"),
        env_key="ZHIPUAI_API_KEY",
        display_name="智谱AI",
        env_extras=(("ZHIPUAI_API_KEY", "{api_key}"),),
    ),
    
    # 通义千问
    ProviderSpec(
        name="dashscope",
        keywords=("qwen", "tongyi"),
        env_key="DASHSCOPE_API_KEY",
        display_name="通义千问",
    ),
    
    # SiliconFlow（通过 OpenAI 驱动）
    ProviderSpec(
        name="siliconflow",
        keywords=("siliconflow", "silicon"),
        env_key="SILICONFLOW_API_KEY",
        display_name="SiliconFlow",
        via_driver="openai",
        default_api_base="https://api.siliconflow.cn/v1",
    ),
]

# 3. 统一配置
config = {
    "providers": {
        "zhipu": {
            "apiKey": "zhipu_key_123",
            "models": ["glm-4", "glm-4v"]
        },
        "dashscope": {
            "apiKey": "dashscope_key_456",
            "apiBase": "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "models": ["qwen-turbo", "qwen-plus"]
        },
        "siliconflow": {
            "apiKey": "silicon_key_789",
            "models": ["Qwen/Qwen2.5-7B-Instruct"]
        }
    }
}

# 4. 自动路由
def make_provider(model_name, config):
    # 根据模型名匹配厂商
    for spec in PROVIDERS:
        for keyword in spec.keywords:
            if keyword in model_name.lower():
                return LiteLLMProvider(spec, config.providers[spec.name])
    
    # 默认 OpenAI
    return LiteLLMProvider(openai_spec, config.providers["openai"])

# 5. 统一调用
provider = make_provider("glm-4", config)
response = provider.complete(
    model="glm-4",
    messages=[{"role": "user", "content": "Hello"}]
)
```

**优势**：
- ✅ 配置驱动（用户只改配置文件）
- ✅ 自动匹配厂商
- ✅ 环境变量管理
- ✅ 模型能力探测

---

## 具体实现细节

### 1. 模型名称标准化

```python
# 统一格式：provider/model
"openai/gpt-4"
"anthropic/claude-3-5-sonnet"
"zhipu/glm-4"
"dashscope/qwen-turbo"
"siliconflow/Qwen/Qwen2.5-7B-Instruct"

# 自动补全
"gpt-4" → "openai/gpt-4"  # 通过 keywords 匹配
"glm-4" → "zhipu/glm-4"
```

### 2. API Key 管理

```python
# 方式 1：环境变量（推荐）
export ZHIPUAI_API_KEY="your_key"
export DASHSCOPE_API_KEY="your_key"

# 方式 2：配置文件
{
    "providers": {
        "zhipu": {"apiKey": "your_key"}
    }
}

# 方式 3：代码传参
completion(model="zhipu/glm-4", api_key="your_key")

# 优先级：代码传参 > 配置文件 > 环境变量
```

### 3. 特殊参数处理

```python
# 不同厂商的特殊参数
model_overrides = {
    # Kimi 需要 temperature=1.0
    "kimi-k2.5": {"temperature": 1.0},
    
    # Claude 需要 max_tokens
    "claude-3-5-sonnet": {"max_tokens": 4096},
    
    # 某些模型不支持 stream
    "gpt-4-vision": {"stream": False},
}

# 自动应用
def apply_overrides(model, params):
    if model in model_overrides:
        params.update(model_overrides[model])
    return params
```

### 4. 错误处理和降级

```python
# 多厂商降级
providers_config = {
    "primary": "openai/gpt-4",
    "fallbacks": [
        "anthropic/claude-3-5-sonnet",
        "zhipu/glm-4",
        "dashscope/qwen-plus"
    ]
}

async def completion_with_fallback(messages):
    for model in [providers_config["primary"]] + providers_config["fallbacks"]:
        try:
            return await completion(model=model, messages=messages)
        except Exception as e:
            logger.warning(f"Model {model} failed: {e}, trying next...")
    raise Exception("All models failed")
```

### 5. 多端点负载均衡

```python
# 配置多个 API key
config = {
    "providers": {
        "openai": {
            "endpoints": [
                {"label": "us-west", "apiKey": "key1", "apiBase": "https://api.openai.com/v1"},
                {"label": "us-east", "apiKey": "key2", "apiBase": "https://api.openai.com/v1"},
                {"label": "proxy", "apiKey": "key3", "apiBase": "https://proxy.example.com/v1"}
            ],
            "endpointStrategy": "round_robin"  # 或 "sticky"
        }
    }
}

# 自动轮询
class EndpointRotor:
    def next_endpoint(self):
        if self.strategy == "round_robin":
            endpoint = self.endpoints[self.index]
            self.index = (self.index + 1) % len(self.endpoints)
            return endpoint
```

---

## 集成到记忆系统

### Protein Memory + EverOS 的方案

```python
# 1. EverOS 内部使用 LiteLLM
class EverOSClient:
    def __init__(self, base_url, api_key):
        self.base_url = base_url
        self.api_key = api_key
    
    def request(self, endpoint, body):
        # EverOS 服务端内部使用 LiteLLM
        # 调用 EverOS API，由服务端决定用哪个模型
        response = http.post(
            self.base_url + endpoint,
            json=body,
            headers={"Authorization": f"Bearer {self.api_key}"}
        )
        return response.json()

# 2. Protein Memory 只需配置 EverOS 地址
store = EverOSMemory(
    path="protein-evidence.sqlite3",
    scope="project_001",
    base_url="http://localhost:18790",  # EverOS 服务地址
    api_key="everos_key"
)

# 3. EverOS 服务端配置模型
# everos_config.yaml
llm:
  extraction:
    model: "zhipu/glm-4"  # 用于信息提取
  consolidation:
    model: "anthropic/claude-3-5-sonnet"  # 用于合并
  embedding:
    model: "text-embedding-3-large"  # 用于向量化
```

**优势**：
- ✅ Protein Memory 无需关心模型细节
- ✅ EverOS 统一管理模型配置
- ✅ 切换模型不影响客户端代码

---

## Harness 的完整方案

```python
# 1. 用户配置（~/.opendde_harness/config.json）
{
    "agents": {
        "defaults": {
            "model": "zhipu/glm-4"  # 默认模型
        }
    },
    "providers": {
        "zhipu": {
            "apiKey": "zhipu_key",
            "apiMode": "responses",  # 或 "chat"
            "models": ["glm-4", "glm-4v"]
        },
        "openai": {
            "apiKey": "openai_key",
            "models": ["gpt-4", "gpt-4-turbo"]
        }
    }
}

# 2. 自动路由
def get_provider(model_name):
    # 从 registry 查找
    spec = find_provider_by_model(model_name)
    
    # 从配置获取凭证
    provider_config = config.providers[spec.name]
    
    # 创建 provider
    if spec.via_driver:
        # 通过 OpenAI 兼容接口
        return OpenAICompatibleProvider(spec, provider_config)
    else:
        # 通过 LiteLLM
        return LiteLLMProvider(spec, provider_config)

# 3. 统一调用
provider = get_provider("glm-4")
response = provider.complete(messages=[...])
```

---

## 总结

### 三层架构

```
应用层（Protein Memory / Harness）
    ↓
抽象层（Provider Registry + LiteLLM）
    ↓
厂商层（OpenAI / Anthropic / 智谱 / 通义 / ...）
```

### 核心组件

1. **LiteLLM**：统一 API 格式转换
2. **Provider Registry**：厂商元数据管理
3. **配置系统**：用户级配置
4. **路由器**：自动模型匹配

### 对记忆系统的影响

- ✅ **解耦**：记忆系统不关心具体模型
- ✅ **灵活**：用户可自由切换模型
- ✅ **降级**：支持多厂商 fallback
- ✅ **成本优化**：不同任务用不同价位模型

### 扩展性

添加新厂商只需：
1. 在 Provider Registry 添加一条记录
2. 配置文件添加 API key
3. 无需改任何业务代码

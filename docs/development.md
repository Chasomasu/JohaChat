# Joha 二次开发指南

## 1. 开发环境搭建

### 1.1 前置要求

- Python >= 3.10
- 运行中的 NapCatQQ（WebSocket 端口开放）
- Git

### 1.2 安装步骤

```bash
# 1. 克隆项目
git clone <your-repo-url>
cd JohaChat

# 2. 创建虚拟环境（推荐）
python -m venv venv
venv\Scripts\activate  # Windows
# source venv/bin/activate  # macOS/Linux

# 3. 安装依赖
pip install -r requirements.txt

# 4. 复制配置文件
cp config.example/config.json config/config.json

# 5. 编辑配置文件
#    config/config.json      — 填入 API Key
#    config/connection.yaml — 填入 WebSocket 地址和 QQ 号

# 6. 确保 NapCatQQ 已启动，然后运行
python run.py
```

---

## 2. 项目结构速查

```
JohaChat/
├── run.py                          # 统一启动入口
├── requirements.txt                # Python 依赖
├── CHANGELOG.md                    # 更新日志
│
├── config/                          # 运行时配置（不入库，模板见 config.example/）
│   ├── config.json                 # AI Provider / LLM 配置
│   ├── connection.yaml             # OneBot 后端连接配置（含凭据）
│   └── personas/<实例>/<id>.json    # 人设正文
├── config.example/                  # 配置模板（入库）
├── data/                            # 运行时数据（自动创建）
│   ├── logs/                       # 运行日志
│   ├── system/                     # 凭证
│   ├── output/                     # 工具产出
│   └── instances/<实例>/           # 按账号隔离的业务数据
│
├── joha/                           # 核心代码包
│   ├── adapter/                    # OneBot 适配层（transport/protocol/core，支持 napcat/snowluma）
│   ├── core/                       # 编排入口层（扁平）
│   ├── ai/                         # AI 驱动层
│   ├── decision/                   # 决策大脑层
│   ├── managers/                   # 数据管理层
│   ├── tools/                      # 工具层
│   └── config/                     # 配置与基础设施（扁平）
│       └── personas/               # 多人设目录（personas.json + 各人设 .txt）
│
├── tests/                          # 单元测试
├── docs/                           # 文档目录
└── README.md                       # 项目说明
```

---

## 3. 添加新命令

以添加 `/天气 <城市>` 命令为例：

编辑 `joha/commands/commands.py`：

```python
async def handle_weather(cmd_args: str, event, api) -> str:
    """处理 /天气 命令"""
    city = cmd_args.strip()
    if not city:
        return "请指定城市，例如：/天气 北京"
    
    weather_info = await fetch_weather(city)
    return weather_info
```

在 `CommandHandler.handle_command()` 中注册分支：

```python
elif cmd == "/天气" and len(parts) >= 2:
    response = await handle_weather(parts[1], msg_group_id, bot_api)
```

添加自然语言别名（可选），编辑 `joha/commands/commands.py` 的 `FALLBACK_COMMAND_ALIASES`：

```python
FALLBACK_COMMAND_ALIASES = {
    # ... 已有别名
    "天气": "/天气",
    "查天气": "/天气",
}
```

---

## 4. 添加新工具

工具系统使用 MCP 风格的 JSON 描述符 + Python 实现分离架构，ToolRegistry 自动发现。

### 步骤

1. 在 `joha/tools/` 下新建目录（如 `weather/`）
2. 创建 `tool.json`（MCP 风格接口描述）：
   ```json
   {
     "name": "weather",
     "description": "查询指定城市的天气",
     "aliases": ["天气", "w"],
     "arguments": {
       "type": "object",
       "properties": {
         "city": {
           "type": "string",
           "description": "城市名",
           "examples": ["北京", "上海"]
         }
       },
       "required": ["city"]
     }
   }
   ```
3. 创建 `tool.py`，导出 `execute()` 和 `TOOL_META`（向后兼容）：
   ```python
   """天气查询工具"""

   TOOL_META = {
       "name": "weather",
       "description": "查询指定城市的天气",
       "parameters": {
           "city": {"type": "str", "required": True, "description": "城市名"},
       },
       "aliases": ["天气", "w"],
   }

   def execute(city: str) -> str:
       return f"{city}今天晴，25°C"
   ```

   > 注意：`execute()` 为**同步函数**，ToolRegistry 的 `call_tool()` 直接同步调用、不 await。
4. 可选：创建 `core.py` 放真实实现，`tool.py` 调用它
5. 重启 Bot，ToolRegistry 自动发现
6. 用户直接发 `/weather 北京` 或 `/天气 北京` 即可使用

### 旧式类风格（仍兼容）

```python
# joha/tools/weather/core.py
class WeatherTool:
    def query(self, city: str) -> str:
        return f"{city}今天晴，25°C"
```

### 两者关系

| 文件 | 是否必需 | 说明 |
|------|---------|------|
| `tool.json` | 推荐 | MCP 描述符（接口定义 + 参数校验） |
| `tool.py` | 推荐 | `execute()` 函数（ToolRegistry 核心调度入口） |
| `core.py` | 可选 | 真实实现，被 `tool.py` 调用 |

---

## 5. 配置系统

### 5.1 连接配置

`config/connection.yaml`：

```yaml
# 选择 OneBot 后端：napcat / snowluma
adapter: napcat

napcat:
  ws_url: ws://127.0.0.1:3002
  access_token: ""
  bot_uin: "你的机器人QQ号"

snowluma:
  ws_url: ws://127.0.0.1:3001
  access_token: ""
  bot_uin: "你的机器人QQ号"
```

可在 `run.py` 的 `RUN_CONNECT_CONFIG` 中覆盖：

```python
RUN_CONNECT_CONFIG = {
    "ws_url": "ws://127.0.0.1:3002",  # 覆盖 YAML 配置
    "access_token": "",
    "bot_uin": "1234567890",
    "debug": True,
}
```

### 5.2 机器人配置

`config/config.json`：

```json
{
  "llm": {
    "active_provider": "deepseek",
    "providers": [
      {
        "name": "deepseek",
        "role": "chat",
        "api_key": "sk-xxx",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-v4-flash",
        "default": true
      }
    ]
  },
  "admin": {
    "admins": ["你的QQ号"]
  }
}
```

### 5.3 决策参数

`config/reply_decision.json`：回复概率计算参数，支持热重载。

---

## 6. 日志系统

```python
from joha.config.logger import tprint, johalog_logger, ai_logger

tprint("info", "消息内容")           # 终端 + 文件
johalog_logger.info("详细日志")       # 仅文件
ai_logger.info("AI 相关日志")         # AI 专用
```

日志文件位于 `data/logs/`，按日期分文件。

---

## 7. 测试

### 7.1 运行测试

```bash
python -m pytest tests -q       # 全部测试
python tests/run.py             # unittest 运行器
```

### 7.2 测试 WebSocket 连接

```python
from joha.adapter import MessageClient

client = MessageClient(
    ws_url="ws://127.0.0.1:3002",
    access_token="",
)

@client.on_group_message()
async def handle(event):
    print(f"收到消息: {event.message.plain_text}")

client.start(debug=True)
```

### 7.3 测试 LLM 调用

```python
from joha.ai.generator import generator
import asyncio

async def test():
    response = await generator.chat(
        messages=[{"role": "user", "content": "你好，请介绍一下自己"}],
    )
    print(response)

asyncio.run(test())
```

---

## 8. 热重载

开发时可启用模块热重载，监控 `joha/` 目录文件变化：

```python
from joha.runtime.hot_reload import hot_reloader

hot_reloader.start()
# 修改 joha/ 下的 .py 文件会自动重载
hot_reloader.stop()
```

也可以在 `config/connection.yaml` 中开启：

```yaml
settings:
  hot_reload: true
```

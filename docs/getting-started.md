# 新手起步

## 环境要求

- Python 3.11+
- OneBot 后端（如 NapCat / SnowLuma，仅 QQ 模式需要）

## 安装

```bash
pip install -r requirements.txt
```

## 配置

### 1. AI 提供商

编辑 `joha/config/config.json`，至少配置一个 `chat-llm` 的 provider：

```json
{
  "chat-llm": {
    "providers": [
      {
        "name": "deepseek",
        "api_key": "${JOHA_DEEPSEEK_API_KEY}",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat"
      }
    ]
  }
}
```

> `api_key` 用 `${VAR}` 引用环境变量，真实密钥写在项目根目录 `.env`（已被 `.gitignore` 忽略），启动时自动加载。详见 [configuration.md](configuration.md#密钥通过环境变量注入)。

支持三路独立配置：
- `chat-llm` — 对话
- `intent-llm` — 意图识别
- `vision-llm` — 视觉理解

### 2. OneBot 后端连接

QQ 模式下，确保 `joha/adapter/connection.yaml` 中 WebSocket 地址正确：

```yaml
ws_uri: "ws://[::1]:3002"
ws_token: ""
```

> OneBot 后端（NapCat）默认监听 IPv6，地址为 `[::1]`。如使用 IPv4 可改为 `ws://127.0.0.1:3002`。

### 3. 人设与群模式

- 人设注册表：`joha/config/persona_registry.json`（正文在 `joha/config/personas/<id>.json`）
- 群组模式：`data/config/group_modes.json`

## 启动

### 一键启动

```bash
start_all.bat
```

直接启动 Joha，需先自行启动 OneBot 后端（NapCat / SnowLuma）。

### 手动启动

```bash
python run.py
```

通过 OneBot 适配器接入 QQ 协议，具备完整 AI 能力（对话 + 工具调用）。

## 验证

- 在配置的 QQ 群中发送消息，观察机器人回复
- 发送 `/帮助` 查看所有可用命令
- 尝试自然对话触发工具调用（如"查一下运势"、"签到"）

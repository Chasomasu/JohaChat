# 开发者指南

## 核心架构

```
QQ 消息输入
  │
  ├─ message_handler   消息解析（文本/图片/@/回复）
  ├─ message_queue     多用户子队列 + LLM 智能合并
  │
  └─ service.process_message()
       ├─ 学习（历史 / 风格 / 画像）
       ├─ DecisionPipeline（模式 → 概率 → 意图 → 动作分级）
       ├─ AI Bot 生成回复（Provider 自动回退）
       └─ bot_api 发送回复
```

## 核心模块职责

| 模块 | 职责 |
|------|------|
| `joha/adapter` | OneBot WebSocket 连接、事件总线、消息 API |
| `joha/engine/message_handler.py` | 消息解析：提取文本、图片、@信息、回复引用 |
| `joha/messaging/message_queue/` | 多用户子队列、优先级插入、LLM 智能合并、超时处理 |
| `joha/engine/service.py` | 编排层：学习 → 决策 → 生成 → 发送 |
| `joha/decision/decision_engine.py` | 决策流水线：模式检查 → 回复概率 → 意图识别 → 动作分级 |
| `joha/decision/reply_decision.py` | 回复决策模型：Logit 累加 + Sigmoid 概率化 + 阈值判断 |
| `joha/ai/bot.py` | AI 层大脑：会话状态、Provider 候选链与回退、Token 记账 |
| `joha/managers/persona_manager.py` | 人设管理：创建/切换/绑定/查询 |
| `joha/managers/style_learner.py` | 风格学习：消息特征分析与风格模仿 |
| `joha/managers/user_profile.py` | 用户画像：活跃度、情感历史、趋势分析 |
| `joha/managers/history_manager.py` | 历史记录：JSON 存储、按用户/群隔离 |
| `joha/tools/base.py` | `Tool` / `ToolResult` / `ToolPolicy` 标准定义 |
| `joha/tools/executor.py` | 工具执行器：从 `ToolRegistry` 调度执行 |
| `joha/tools/search/tool.py` | 搜索工具：DuckDuckGo API + 浏览器提取 + AI 总结 |
| `joha/tools/webpage/core.py` | 网页抓取：正文提取，失败回退截图 |
| `joha/tools/self/tool.py` | 动态添加自定义工具，以及 runtime_info / list_tools / tool_info 只读自省工具 |
| `joha/tools/self/core.py` | 动态工具生成与运行时自省查询逻辑 |

## 扩展开发

### 添加新工具

在 `joha/tools/` 下创建新目录（如 `mytool/`），编写 `tool.py`：

```python
from joha.tools.base import Tool, ToolResult

# 定义工具
my_tool = Tool(
    name="my_tool",
    description="工具描述（供 LLM 理解用途）",
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "查询内容"}
        },
        "required": ["query"]
    },
    handler=my_handler,
    policy="public",       # public / private / admin
    category="utility",    # 分类
    aliases=["mt"],        # 命令别名（可选）
)

def my_handler(user_id="", query="", **kw):
    # 实现工具逻辑
    return ToolResult(success=True, data={"result": "..."})
```

`ToolRegistry` 会自动扫描 `tools/` 下所有 `tool.py` 并注册。handler 签名支持两种模式：
- `**kw` 型：通过 `kw.get("user_id")` 等获取上下文
- 显式参数型：`def handler(user_id, group_id, message, **kw)`

### 添加新决策 Stage

在 `joha/messaging/stages/stages.py` 中新增 Stage 类，继承 `PipelineStage`，实现 `process()` 方法。

### 添加新命令

在 `joha/commands/commands_*.py` 中实现命令处理函数，通过 `command_registry.py` 注册。

### 热重载

修改 `joha/` 下的代码后自动生效，基于 watchdog + `importlib.reload()`。

工具模块重载后会自动重新注册到 `ToolRegistry`，无需重启进程。

## 数据持久化

- 历史记录：`data/users/<qq>/history_learn.json`（学习）与 `history_reply.json`（回复）
- 风格数据：`data/users/<qq>/style.json`
- 群聊记录：`data/conversations/group_<群号>.json`
- 群组模式：`data/config/group_modes.json`
- 用户画像：`data/config/user_profiles.json`
- 冷却数据：`data/state/cooldown.json`
- 群状态：`data/state/group_states.json`
- Token 用量：`data/state/token_usage.json`
- 群长期记忆：`data/memory/group_<群号>.json`
- 旧版迁移来源：`data/legacy/`

## 日志

- 运行日志：`logs/joha.log`
- 历史日志：`logs/joha.log.YYYY-MM-DD`
- OneBot 后端（NapCat）启动日志：`logs/napcat_start.log`

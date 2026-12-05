# 模块详解

## 系统架构

![Joha System Architecture](images/joha_architecture.png)

上图展示了 Joha 系统的整体架构，包括外部系统（OneBot 后端，如 NapCat / SnowLuma）、核心框架层（Adapter、Core、AI、Decision、Managers、Tools）以及数据持久化层。

## joha/ai/ — AI 引擎

| 文件 | 说明 |
|------|------|
| `bot.py` | `AIBot`：AI 层大脑，负责会话状态、Provider 候选链与回退、Token 记账 |
| `generator.py` | `Generator`：兼容层，公开 API 全部委托给 `AIBot` |
| `clients.py` | `OpenAICompatibleClient`：传输、重试、响应归一化与工具调用循环 |
| `providers.py` | `ProviderManager` + `provider_chain()`：Provider 注册、切换与候选链 |
| `token_budget.py` | `TokenBudget`：记录与限制 Token 消耗，防止超额 |

## joha/adapter/ — OneBot 适配层

> 支持 NapCat / SnowLuma 等 OneBot 11 后端，由 `connection.yaml` 顶层 `adapter` 字段自选。

| 文件 | 说明 |
|------|------|
| `onebot_adapter.py` | `OneBotAdapter` 类：装饰器式事件注册、消息路由、连接管理；`ensure_backend_ready()` 负责后端就绪检测 |
| `backends.py` | `BackendSpec` 与 `BACKENDS` 后端注册表（NapCat / SnowLuma） |
| `adapter_config.py` | 适配器配置加载、后端选择解析、日志系统初始化 |
| `connection.yaml` | 各后端 WebSocket 地址、Token、自动启动配置 |
| `protocol/events.py` | `GroupMessageEvent`、`PrivateMessageEvent`、`NoticeEvent` 等 |
| `protocol/event_bus.py` | `EventBus`：事件发布/订阅机制 |
| `protocol/event_dispatcher.py` | `EventDispatcher`：事件路由与分发 |
| `transport/client.py` | `OneBotClient`：WebSocket 长连接、心跳保活、自动重连 |
| `transport/api.py` | `BotAPI`：发送消息、获取群列表、获取消息等 API 封装 |
| `transport/api_methods.py` | 具体 API 方法实现 |
| `transport/segment.py` | 消息段构造器，用于构建 CQ 码消息 |

## joha/engine/ — 应用编排层

> 原 `joha/core` 重命名为 `joha/engine`，并收纳消息处理器与队列驱动。
> 依赖方向：`engine` → `messaging` / `runtime` / `commands`。

| 文件 | 说明 |
|------|------|
| `service.py` | `MessageEngine` 类：对外 API，内部构造 `MessageContext` 并调用 `Pipeline.run()` |
| `message_handler.py` | `MessageHandler` 类：消息提取、命令处理、队列、Pipeline、发送回复 |
| `queue_processor.py` | `start_expired_queue_processor`：定时器任务，处理过期队列 |
| `private_chat.py` | `PrivateChatService`：白名单私聊，独立会话键 `private:<uid>`，支持 `/重置` |
| `learning_service.py` | 学习服务：消息写入历史、风格学习、画像更新 |

## joha/messaging/ — 消息接入与处理

| 文件 | 说明 |
|------|------|
| `pipeline.py` | `Pipeline` 类：Stage 链式调用引擎，`MessageContext` 贯穿所有 Stage |
| `stages/stages.py` | Pipeline Stage 实现：学习、决策、生成、发送等阶段 |
| `message_queue/` | `MessageQueueManager` 包：数据模型、LLM 智能合并、多用户子队列、优先级插入与超时处理 |
| `message_builder.py` | `MessageBuilder`：组装 LLM 上下文（人设 + 历史 + 风格） |
| `image_utils.py` | 图片提取与下载工具 |
| `vision_service.py` | 视觉服务：调用视觉 LLM 理解图片内容 |

## joha/commands/ — 命令系统

| 文件 | 说明 |
|------|------|
| `command_registry.py` | `CommandRegistry`：命令注册、查找、分发 |
| `commands.py` | 通用命令处理逻辑 |
| `commands_admin.py` | 管理员专用命令（/全局启动、/管理员列表等） |
| `commands_model.py` | 模型管理命令（/模型、/切换模型） |
| `commands_persona.py` | 人设管理命令（/人设列表、/切换人设、/绑定人设等） |
| `commands_user.py` | 用户命令（/帮助、/群状态、/画像、/风格等） |

## joha/runtime/ — 运行时支撑

| 文件 | 说明 |
|------|------|
| `runtime_context.py` | `AppContext` / `RuntimeContext`：全局对象容器（config、managers、registries） |
| `runtime_info.py` | 运行时自我模型：固定身份层 + 动态状态层，供 system prompt 注入与只读自省 |
| `tool_registry.py` | `ToolRegistry`：自动扫描 `tools/` 目录，注册标准 `Tool` 对象，提供 `dispatch()`（命令路径）和 `dispatch_tool()`（LLM function calling 路径）统一调度接口 |
| `tool_context.py` | `ToolContext`：将 QQ Event 适配为框架无关的工具调用上下文 |
| `startup_check.py` | 启动检查：验证配置、依赖、目录结构 |
| `hot_reload.py` | 热重载：监控文件变化，自动 `importlib.reload()`，工具模块重载后自动重新注册 |

## joha/decision/ — 决策引擎

| 文件 | 说明 |
|------|------|
| `decision_engine.py` | `DecisionPipeline` 类：统一编排决策流水线 |
| `reply_decision.py` | `evaluate_reply()`、`compute_reply_prob()`：Logit 累加 + Sigmoid 概率化 |
| `reply_config.py` | `ReplyConfig`：从 `reply_decision.json` 热加载决策参数 |
| `group_state.py` | `GroupStateManager`：群消息速率、话题追踪、活跃度判断 |
| `cooldown.py` | `CooldownManager`：回复冷却、用户频率限制、惩罚权重 |

## joha/managers/ — 数据管理

| 文件 | 说明 |
|------|------|
| `persona_manager.py` | `PersonaManager`：参数化人设系统，支持创建/切换/绑定/查询 |
| `style_learner.py` | `StyleLearner`：分析消息风格特征，生成模仿风格，清除风格数据 |
| `user_profile.py` | `UserProfileManager`：用户活跃度、情感历史、趋势分析、TOP 排行 |
| `history_manager.py` | `HistoryManager`：JSON 文件存储，按用户/群隔离，支持学习/回复双文件 |
| `group_mode.py` | `GroupModeConfig`：群组模式管理，支持全局/本群模式 |
| `group_conversation.py` | `GroupConversationManager`：群对话活跃度、话题追踪 |
| `group_memory.py` | `GroupMemory`：群长期记忆、摘要生成 |
| `admin.py` | `AdminManager`：管理员列表管理 |
| `config/persona_registry.json` | 人设注册表（元信息、群绑定、活跃人设）；正文在 `config/personas/<实例>/<id>.json` |

## joha/memory/ — 分层记忆

| 文件 | 说明 |
|------|------|
| `long_term.py` | `LongTermMemory`：长期事实记忆，按 user/group/global 作用域隔离，关键词召回 + 时间衰减 + 相似去重；`extract_explicit_memory()` 从「记住 / 我叫 / 我喜欢 / 别忘了」自动提取；`build_block()` 注入 system prompt |
| `working_memory.py` | `WorkingMemory`：群聊窗口注意力（最近谁发言、自己说了几条、未接住的提问），`build_block()` 注入 system prompt |

## joha/tools/ — 工具模块

| 文件 | 说明 |
|------|------|
| `search/tool.py` | `execute()`：API 搜索 / 浏览器搜索 + AI 总结 |
| `search/core.py` | DuckDuckGo API 调用、Bing 浏览器搜索、AI 总结 |
| `webpage/tool.py` | `execute()`：网页抓取工具 |
| `webpage/core.py` | `WebpageTool`：正文提取，失败回退截图 |
| `screenshot/tool.py` | `execute()`：截图工具 |
| `screenshot/core.py` | `ScreenshotTool`：Playwright 截图 |
| `analysis/tool.py` | `execute()`：词云、发言统计 |
| `analysis/core.py` | jieba 分词、wordcloud 渲染、统计计算 |
| `self/tool.py` | `add_tool` 及只读自省工具 `runtime_info` / `list_tools` / `tool_info` |
| `self/core.py` | 动态工具生成与运行时自省查询逻辑 |
| `base.py` | `Tool` / `ToolResult` / `ToolPolicy` 标准定义 |
| `executor.py` | 工具执行器：从 `ToolRegistry` 调度执行，用于 LLM function calling |
| `url_safety.py` | URL 安全检测，过滤危险链接 |

## joha/config/ — 配置与日志

| 文件 | 说明 |
|------|------|
| `config_manager.py` | `ConfigManager`：JSON 配置热加载、Provider 注册/切换/列表 |
| `envfile.py` | `.env` 加载器（零依赖，系统环境变量优先） |
| `logger.py` | 日志系统：tprint、decision_logger、johalog_logger |
| `paths.py` | 路径常量：`PROJECT_ROOT`、`RUNTIME_CONFIG_DIR`、`LOG_DIR`、各运行时配置文件路径 |

运行时配置（`config.json`、`connection.yaml`、`admin_config.json`、`reply_decision.json`、
`private_chat.json`、人设注册表 `persona_registry.json` 及 `personas/` 正文）统一放在项目根目录 `config/`，
不在代码包内；仓库只提供 `config.example/` 模板，详见 [directory.md](directory.md)。

## joha/utils/ — 工具函数

| 文件 | 说明 |
|------|------|
| `cache.py` | `LRUCache`、`cache_result` 装饰器、`response_cache` 实例 |
| `terminal.py` | `terminal` 对象：美化控制台输出，支持 startup、message、decision、error 等 |

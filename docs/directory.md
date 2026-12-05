# 目录结构

## 项目根目录

```
Joha/
├── run.py                     # 启动入口（OneBot 适配器 + AI Bot）
├── start_all.bat              # 启动器（仅启动 Joha）
├── requirements.txt           # 依赖入口（透传 pyproject.toml）
├── pyproject.toml             # 项目元信息、依赖与构建配置
├── LICENSE                    # MIT 许可证
├── .gitignore                 # 忽略 data/、缓存与本地密钥
├── .env                       # 本地密钥（不提交，自动加载）
├── docs/                      # 项目文档目录
│   ├── README.md              #   项目入口与快速导航
│   ├── getting-started.md     #   新手起步
│   ├── user-guide.md          #   用户手册
│   ├── admin-guide.md         #   管理员手册
│   ├── developer-guide.md     #   开发者指南
│   ├── modules.md             #   模块详解
│   ├── configuration.md       #   配置参考
│   ├── testing.md             #   测试体系
│   ├── directory.md           #   目录结构（本文件）
│   └── faq.md                 #   常见问题
├── tests/                     # 测试套件
├── joha/                      # 核心框架
├── res/                       # 静态资源（表情包图片）
└── data/                      # 运行时数据（JSON 持久化，自动生成）
```

> OneBot 后端（NapCat / SnowLuma）属于外部组件，不在本仓库目录内，详见文末「外部 OneBot 后端」。

## joha/ 核心框架

```
joha/
├── __init__.py
├── ai/                       # AI 引擎
├── adapter/                  # OneBot 适配层
├── engine/                   # 应用编排（消息入口 / 管道驱动 / 私聊 / 学习）
├── messaging/                # 消息处理（Pipeline / 消息队列 / 上下文组装）
├── decision/                 # 决策引擎
├── managers/                 # 数据管理
├── commands/                 # 命令系统
├── runtime/                  # 运行时支撑
├── tools/                    # 工具模块
├── memory/                   # 分层记忆（长期事实 / 工作注意力）
├── config/                   # 配置加载代码（配置正文在项目根 config/）
└── utils/                    # 通用工具函数
```

## joha/ai/ — AI 引擎

```
joha/ai/
├── __init__.py
├── bot.py                    # AI 层大脑（会话状态、Provider 候选链、回退、Token 记账）
├── generator.py              # 兼容层（公开 API 全部委托给 AIBot）
├── clients.py                # AI 客户端工厂（OpenAICompatibleClient 等）
├── providers.py              # Provider 管理（注册、切换、列表）
└── token_budget.py           # Token 预算管理（记录消耗、限额控制）
```

## joha/adapter/ — OneBot 适配层

```
joha/adapter/
├── __init__.py
├── onebot_adapter.py         # OneBot 协议适配器（事件注册、连接生命周期）
├── backends.py               # 后端注册表（NapCat / SnowLuma）
├── adapter_config.py         # 适配器配置与日志初始化
├── protocol/                 # 协议定义
│   ├── __init__.py
│   ├── events.py             # 事件数据类（GroupMessageEvent 等）
│   ├── interfaces.py         # 事件接口定义
│   ├── event_bus.py          # 事件总线（发布/订阅）
│   ├── event_dispatcher.py   # 事件分发器
│   └── emoji_map.py          # QQ 表情映射
└── transport/                # 传输层
    ├── __init__.py
    ├── client.py             # WebSocket 客户端（连接、重连、心跳）
    ├── connection.py         # 连接管理
    ├── api.py                # BotAPI 封装（发送消息、获取信息）
    ├── api_methods.py        # API 方法实现
    └── segment.py            # 消息段构造（CQ 码 / 纯文本）
```

## joha/engine/ — 应用编排层

```
joha/engine/
├── __init__.py               # 包门面（re-export 本层公共对象）
├── service.py                # 消息处理引擎（对外 API，内部使用 Pipeline）
├── message_handler.py        # 消息处理器（提取、路由、队列、Pipeline、发送）
├── queue_processor.py        # 队列驱动（定时处理过期队列）
├── private_chat.py           # 白名单私聊通道（独立会话，与群聊隔离）
└── learning_service.py       # 学习服务（历史/风格/画像写入）
```

> 依赖方向：`engine` → `messaging` / `runtime` / `commands`；下层包不得反向导入本包。

## joha/messaging/ — 消息接入与处理

```
joha/messaging/
├── __init__.py
├── pipeline.py               # Pipeline 引擎（Stage 链式调用）
├── stages/
│   ├── __init__.py
│   └── stages.py             # Pipeline Stage 实现
├── message_queue/            # 消息队列包（模型 + LLM 智能合并 + 管理器）
│   ├── __init__.py           # 全局实例 message_queue_manager
│   ├── models.py             # QueuedMessage / MergedMessage
│   ├── merger.py             # LLM 合并判断与合并文本生成
│   └── manager.py            # MessageQueueManager（多用户子队列 + 超时处理）
├── message_builder.py        # 消息构建器（组装 LLM 上下文）
├── image_utils.py            # 图片处理工具（提取、下载）
└── vision_service.py         # 视觉服务（图片理解）
```

## joha/commands/ — 命令系统

```
joha/commands/
├── __init__.py
├── command_registry.py       # 命令注册中心
├── commands.py               # 通用命令处理
├── commands_admin.py         # 管理员命令
├── commands_model.py         # 模型管理命令（/模型、/切换模型）
├── commands_persona.py       # 人设管理命令（/人设列表、/切换人设等）
└── commands_user.py          # 用户命令（/帮助、/群状态、/画像等）
```

## joha/runtime/ — 运行时支撑

```
joha/runtime/
├── __init__.py
├── runtime_context.py        # 运行时上下文（全局对象容器）
├── runtime_info.py           # 运行时自我模型（身份 + 动态状态）
├── tool_registry.py          # 工具注册中心（自动发现 tools/ 目录）
├── tool_context.py           # 工具调用上下文
├── startup_check.py          # 启动检查（配置、依赖、目录）
└── hot_reload.py             # 热重载（watchdog + importlib）
```

## joha/decision/ — 决策引擎

```
joha/decision/
├── __init__.py
├── decision_engine.py         # 决策流水线（模式检查 → 概率 → 意图 → 动作分级）
├── reply_decision.py          # 回复决策模型（Logit 累加 + Sigmoid 概率化）
├── reply_config.py            # 决策配置加载（reply_decision.json）
├── group_state.py             # 群状态管理（消息速率、话题、活跃度）
└── cooldown.py                # 冷却管理（回复冷却、用户频率限制）
```

## joha/managers/ — 数据管理

```
joha/managers/
├── __init__.py
├── persona_manager.py         # 人设管理（创建/切换/绑定/查询）
├── style_learner.py           # 风格学习（特征分析、风格模仿、报告）
├── user_profile.py            # 用户画像（活跃度、情感历史、趋势）
├── history_manager.py         # 历史记录（JSON 存储、按用户/群隔离）
├── group_mode.py              # 群组模式管理（active/passive/unrestricted）
├── group_conversation.py      # 群对话管理（话题、活跃度）
├── group_memory.py            # 群记忆（长期记忆、摘要）
├── admin.py                   # 管理员管理（列表、添加、删除）
```

> 人设注册表为 `config/persona_registry.json`；各人设正文 `<id>.json` 存放在 `config/personas/<实例>/`

## joha/tools/ — 工具模块

```
joha/tools/
├── __init__.py
├── base.py                    # Tool / ToolResult / ToolPolicy 标准定义
├── executor.py                # ToolExecutor 统一执行器（权限/校验/超时/冷却）
├── url_safety.py              # URL 安全检测
├── search/                    # 搜索工具
│   ├── __init__.py
│   ├── tool.py                # 工具入口（Tool 定义）
│   └── core.py                # 搜索核心逻辑（API / 浏览器 + AI 总结）
├── webpage/                   # 网页抓取工具
│   ├── __init__.py
│   ├── tool.py                # 工具入口
│   └── core.py                # 网页正文提取（失败回退截图）
├── screenshot/                # 截图工具
│   ├── __init__.py
│   ├── tool.py                # 工具入口
│   └── core.py                # 网页截图（Playwright / 回退）
├── analysis/                  # 群分析工具（词云、群总结）
│   ├── __init__.py
│   ├── tool.py                # 工具入口
│   └── core.py                # 词云生成、群总结
├── self/                      # 自写工具
    ├── tool.py                # add_tool 与只读自省工具
    └── core.py                # 工具生成与运行时查询逻辑
```

## joha/memory/ — 分层记忆

```
joha/memory/
├── __init__.py
├── long_term.py               # 长期事实记忆（作用域隔离 / 关键词召回 / 显式记忆提取）
└── working_memory.py          # 工作记忆（群聊窗口注意力 / 未接住提问）
```

## joha/config/ — 配置加载代码

```
joha/config/
├── __init__.py
├── config_manager.py          # 配置管理器（热加载、Provider 管理）
├── envfile.py                 # .env 加载器
├── logger.py                  # 日志系统（控制台 + 文件 + 终端输出）
├── paths.py                   # 路径常量（PROJECT_ROOT / RUNTIME_CONFIG_DIR / LOG_DIR 等）
```

## config/ — 运行时配置（不入库，模板见 config.example/）

```
config/
├── config.json                # AI Provider / LLM 配置
├── connection.yaml            # 各后端 WebSocket 连接配置（含凭据）
├── admin_config.json          # 管理员配置
├── private_chat.json          # 私聊白名单
├── reply_decision.json        # 决策引擎参数配置
├── tool_config.json           # 工具开关
├── persona_registry.json      # 人设注册表
└── personas/<实例>/<id>.json   # 人设正文（按账号隔离）
```

## joha/utils/ — 工具函数

```
joha/utils/
├── __init__.py
├── cache.py                   # 缓存工具（LRU 缓存、装饰器缓存）
└── terminal.py                # 终端美化输出（彩色、进度条、面板）
```

## tests/ — 测试套件

```
tests/
├── __init__.py
├── conftest.py                # 全局 fixtures（事件循环、模块隔离）
├── pytest.ini                 # pytest 配置（asyncio_mode、测试路径）
├── test_ai_bot.py             # AI Bot、Provider 回退、重试逻辑
├── test_decision_engine.py    # 决策流水线、回复概率、意图识别
├── test_group_mode.py         # 群组模式管理
├── test_history_manager.py    # 历史记录读写、存储统计
├── test_message_handler.py    # 消息解析（文本/图片/@/回复）
├── test_message_queue.py      # 消息队列、合并逻辑、快速路径
├── test_persona_manager.py    # 人设创建/切换/绑定/查询
├── test_run_qq.py             # 启动流程、全局对象初始化
├── test_service.py            # service.process_message() 编排
├── test_style_learner.py      # 风格学习、特征分析
├── test_tools_search.py       # 搜索工具、AI 总结、ToolRegistry 集成
└── test_user_profile.py       # 用户画像、活跃度、情感历史
```

## data/ — 运行时数据

启用多实例（同后端多账号）后，业务数据按账号落到 `data/instances/<实例名>/`，
实现记忆、历史、画像、群模式、冷却等按账号隔离；日志、凭证与工具产出保持共享。

```
data/
├── instances/                 # 多账号业务数据（每个账号一套，互不可见）
│   ├── main/                  #   实例 main（单实例模式下业务目录直接在 data/ 根）
│   │   ├── config/            #     可编辑配置
│   │   │   ├── group_modes.json   #   群组模式
│   │   │   └── user_profiles.json #   用户画像
│   │   ├── state/             #     运行时状态（可重建）
│   │   │   ├── cooldown.json      #   冷却数据
│   │   │   └── group_states.json  #   群状态
│   │   ├── users/<qq>/        #     用户资产
│   │   │   ├── history_learn.json #   学习记录
│   │   │   ├── history_reply.json #   回复记录
│   │   │   └── style.json         #   风格特征
│   │   ├── conversations/     #     群聊记录
│   │   ├── memory/            #     群长期记忆
│   │   └── legacy/            #     旧版迁移来源
│   └── ruqiehou/              #   实例 ruqiehou（结构同上）
├── system/                    # 账号与凭证（共享）
│   └── qoder/auth.json        #   Qoder PAT
├── logs/                      # Joha 运行日志（共享）
└── output/                    # 工具产出（共享）
    ├── screenshots/           #   截图 / 词云
    └── abc/                   #   AI 沙箱
```

> 单实例模式（未配置 `instances`）下不创建 `instances/`，业务数据沿用 `data/` 根，行为与旧版一致。

## 外部 OneBot 后端（NapCat）

> 该目录是可选的外部 OneBot 后端，不属于本仓库；仅在选用 NapCat 时部署在 Joha 之外。结构如下，仅供参考：

```
napcat/
├── config/                    # NapCat 配置
│   ├── napcat.json            #   主配置
│   ├── napcat_<qq>.json       #   QQ 号配置
│   ├── onebot11_<qq>.json     #   OneBot 11 协议配置
│   ├── passkey.json           #   访问密钥
│   ├── plugins.json           #   插件列表
│   └── webui.json             #   NapCat WebUI 配置
├── native/                    # 原生模块
│   ├── napi2native/           #   FFI 模块
│   │   └── ffmpeg.dll         #   FFmpeg 动态库
│   └── pty/                   #   PTY 模块
│       ├── linux.arm64/pty.node
│       ├── linux.x64/pty.node
│       └── win32.x64/pty.node + conpty.dll + winpty.dll
├── static/                    # NapCat WebUI 静态资源
│   ├── assets/                #   JS/CSS 资源
│   ├── fonts/                 #   字体文件
│   ├── favicon.ico
│   ├── index.html
│   └── robots.txt
├── worker/                    # Web Worker
│   └── conoutSocketWorker.mjs
├── temp/                      # 临时文件
│   └── napcat-latest.zip
├── cache/                     # 缓存
│   └── qrcode.png             #   登录二维码
├── launcher.bat               # 启动脚本
├── launcher-user.bat          # 用户模式启动
├── launcher-win10.bat         # Win10 启动
├── launcher-win10-user.bat    # Win10 用户模式
├── loadNapCat.js              # Node.js 加载脚本
├── napcat.mjs                 # NapCat 主模块
├── package.json               # Node.js 依赖
├── qqnt.json                  # QQ NT 配置
└── KillQQ.bat                 # 关闭 QQ 脚本
```

## res/ — 静态资源（表情包）

```
res/
└── picture/                    # 随机表情包图片
    └── <hash>.jpg / .png / .gif
```

- 存放用于随机发送的表情包图片
- `message_handler.py` 中随机选取发送

# Joha v4.5.0

> 基于 OneBot 11 协议的智能 QQ 群聊机器人框架（兼容 NapCat / SnowLuma 等后端）。

---

## 快速导航

| 文档 | 说明 |
|------|------|
| [getting-started.md](getting-started.md) | 新手起步：环境要求、安装、配置、启动 |
| [user-guide.md](user-guide.md) | 用户手册：群聊命令、使用场景 |
| [admin-guide.md](admin-guide.md) | 管理员手册：权限管理、模式控制、人设/模型管理 |
| [admin-commands-report.md](admin-commands-report.md) | 管理员命令报告：全部管理员命令、别名与已知限制 |
| [developer-guide.md](developer-guide.md) | 开发者指南：架构设计、数据流、扩展开发 |
| [modules.md](modules.md) | 模块详解：核心代码结构与职责 |
| [configuration.md](configuration.md) | 配置参考：所有配置文件详解 |
| [testing.md](testing.md) | 测试体系：运行方式、覆盖范围、设计原则 |
| [directory.md](directory.md) | 目录结构：完整目录与文件说明 |
| [faq.md](faq.md) | 常见问题：连接、配置、运行故障排查 |

---

## 项目概览

```
Joha/
├── run.py                 # 启动入口（OneBot 适配器 + AI Bot）
├── start_all.bat          # 启动器（仅启动 Joha，连接已运行的后端）
├── requirements.txt       # 依赖
│
├── joha/                  # 核心框架
│   ├── ai/                #   AI 引擎（多 Provider / 工具调用 / 回复生成）
│   ├── adapter/           #   OneBot 适配层（WebSocket / 事件总线 / API）
│   ├── engine/            #   应用编排（消息入口 / 管道驱动 / 私聊 / 学习）
│   ├── messaging/         #   消息处理（Pipeline / 消息队列合并 / 上下文组装）
│   ├── decision/          #   决策引擎（回复概率 / 意图识别 / 冷却 / 群状态）
│   ├── managers/          #   数据管理（人设 / 风格学习 / 用户画像 / 历史）
│   ├── commands/          #   命令系统（注册表 + 用户 / 管理 / 人设 / 模型命令）
│   ├── runtime/           #   运行时支撑（应用上下文 / 工具注册 / 热重载 / 自检）
│   ├── tools/             #   工具模块（搜索 / 网页 / 截图 / 词云 / 邮件 等）
│   ├── config/            #   配置 + 日志 + 路径
│   └── utils/             #   通用工具（终端输出 / 缓存 / 文件 IO）
│
├── tests/                 # 测试套件
├── docs/                  # 项目文档
├── res/                   # 静态资源（表情包图片）
└── data/                  # 运行时数据（JSON 持久化，自动生成）
```

> OneBot 后端（NapCat / SnowLuma）属于外部组件，可部署在独立目录或另一台机器，不在本仓库目录内。

---

## 核心特性

- **三路 LLM 独立配置** — 对话 / 意图识别 / 视觉理解各自独立 Provider
- **多 Provider 自动回退** — 主模型失败时自动切换备选
- **Logit+Sigmoid 决策模型** — 多维度回复概率计算，配合动态阈值
- **AI 意图识别** — 独立 LLM 进行意图分类，带规则回退
- **智能消息合并 v4.0** — 多用户子队列，短时间窗口自动合并
- **参数化人设系统** — 15+ 维度人格特质，支持创建/绑定/切换
- **用户风格学习 + 画像追踪** — 分析消息特征，生成模仿风格，追踪情感历史
- **统一工具系统** — `Tool` 标准定义，自动发现注册，命令别名 + LLM function calling 双路径
- **内置工具集** — 搜索 / 网页 / 截图 / 词云 / 群总结 / 签到 / 邮件 / Qoder / 文件 / Token 统计
- **多实例切换** — 同一后端可配多个实例（如多个 SnowLuma 账号），`/切换实例` 切换成功后自动重启以加载该账号数据，失败自动回滚
- **人设与数据按账号隔离** — 活跃人设、群绑定、群记忆、历史、画像、群模式、冷却按账号独立；日志/凭证/工具产出共享
- **热重载** — watchdog 监控代码变化，自动 `importlib.reload()`，工具模块重载后自动重新注册
- **优雅关闭** — 退出时自动持久化风格/画像/状态数据

---

## 启动方式

### 一键启动

双击 `start_all.bat` 直接启动 Joha（`python run.py`）。

在此之前需先自行启动 OneBot 后端（NapCat / SnowLuma，由 `joha/adapter/connection.yaml` 顶层 `adapter` 字段决定），Joha 只负责连接已运行的实例，不会拉起后端。

### 手动启动

```bash
python run.py
```


> OneBot 后端（NapCat）WS 监听于 IPv6 回环 `[::1]:3002`，配置见 `joha/adapter/connection.yaml`。

详见 [getting-started.md](getting-started.md)。

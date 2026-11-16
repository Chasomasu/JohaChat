# 测试体系

## 测试概览

| 指标 | 数值 |
|------|------|
| 测试框架 | pytest + pytest-asyncio |
| 测试总数 | 118 |
| 通过率 | 100% |
| 测试文件数 | 11 |

## 测试目录

```
tests/
├── conftest.py                # 全局 fixtures（事件循环、模块隔离）
├── pytest.ini                 # pytest 配置（asyncio_mode / sys.path）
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

## 运行测试

```bash
# 全量测试
python -m pytest tests/ -v

# 快速运行
python -m pytest tests/ -q

# 运行指定文件
python -m pytest tests/test_decision_engine.py -v

# 运行指定测试类/方法
python -m pytest tests/test_decision_engine.py::TestReplyDecisionModel -v
python -m pytest tests/test_decision_engine.py::TestReplyDecisionModel::test_evaluate_reply_at_bot -v
```

## 测试覆盖范围

### 决策引擎 (`test_decision_engine.py`)

- 决策流水线初始化与统计
- 模式检查（active / passive / unrestricted）
- `@bot` 与回复机器人概率提升
- `force_reply` 在 passive 模式下的行为
- 停止词识别（intent=stop）
- 问题意图检测
- 私聊与群聊概率对比
- 无判定模式直接回复
- 回复决策模型（Logit + Sigmoid）
- `MessageContext` 构建

### 消息队列 (`test_message_queue.py`)

- `QueuedMessage` / `MergedMessage` 数据类
- 快速路径（@bot / 回复机器人跳过合并）
- 图片消息携带
- 不同群组隔离
- 消息合并与去重
- 合并上下文注入

### 历史管理 (`test_history_manager.py`)

- 添加消息（学习端 / 回复端）
- 获取最近历史
- 清除历史记录
- 不同用户隔离
- 存储统计

### 人设管理 (`test_persona_manager.py`)

- 获取默认人设
- 人设列表查询
- 切换全局人设
- 绑定群组人设

### 风格学习 (`test_style_learner.py`)

- 分析消息风格特征
- 生成模仿风格
- 风格报告查询
- 清除风格数据

### 用户画像 (`test_user_profile.py`)

- 用户统计信息
- 活跃度追踪
- 情感历史分析
- TOP 用户排行

### 群组模式 (`test_group_mode.py`)

- 群组模式配置
- 模式切换
- 全局/本群模式管理

### AI Bot (`test_ai_bot.py`)

- Bot 初始化
- 多 Provider 调用
- 失败自动回退
- 重试逻辑

### 搜索工具 (`test_tools_search.py`)

- 工具元信息
- API 模式搜索
- 浏览器模式搜索
- AI 智能总结
- ToolRegistry 集成

### 消息处理 (`test_message_handler.py`)

- 文本提取
- 图片识别
- @ 信息解析
- 回复引用提取

### 启动流程 (`test_run_qq.py`)

- 全局对象初始化
- 配置加载
- 模块注册

### 服务编排 (`test_service.py`)

- `process_message()` 完整流程
- 学习阶段
- 决策阶段
- 生成阶段
- 发送阶段

## 测试设计原则

- **隔离性**：每个测试通过 `isolate_modules` fixture 清理 `sys.modules`，避免模块状态污染
- **Mock 策略**：对外部依赖（AI Provider、OneBot API、文件系统）使用 `MagicMock` / `AsyncMock` / `patch`
- **异步支持**：通过 `pytest-asyncio` 支持 async 测试
- **实际接口适配**：测试用例根据实际 API 调整，不强行假设接口签名

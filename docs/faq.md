# 常见问题

### QQ 模式连接失败

1. 确认 OneBot 后端（NapCat / SnowLuma）已启动并完成登录
2. 检查 `joha/adapter/connection.yaml` 中的 `ws_uri` 是否正确
3. 确认防火墙未阻断端口

### 工具执行报错

- `got multiple values for argument` — handler 签名中位置参数与 kwargs 冲突，检查 handler 是否使用了 `user_id` 作为位置参数
- `name 'xxx' is not defined` — 通常是旧代码缓存，清理 `__pycache__` 后重启

### 修改工具代码后不生效

1. 热重载默认开启，修改 `joha/tools/` 下文件会自动重载并重新注册工具
2. 如未生效，手动清理 `__pycache__`：`Remove-Item -Recurse -Force joha\tools\*\__pycache__`
3. 重启进程

### AI 回复质量不佳

1. 检查 `joha/config/config.json` 中的 Provider 配置
2. 调整 `reply_decision.json` 中的概率阈值

### 如何切换人设？

使用 `/人设列表` 查看所有人设，`/切换人设 名称` 切换全局人设，`/绑定人设 [群号] 名称` 绑定特定群。

### 如何切换模型？

使用 `/模型列表` 查看可用模型，`/切换模型 名称` 切换对话模型。

### 消息合并不生效？

检查 `config.json` 中 `message_queue.merge_window` 是否过小，以及 `skip_merge_on_at` 是否为 true（@bot 消息会跳过合并）。

### 工具如何工作？

工具分为两条调用路径：
- **命令路径**：用户输入 `/搜索 xxx`，由 `ToolRegistry.dispatch()` 根据别名匹配并调用
- **LLM 路径**：AI 判断需要调用工具时，通过 `ToolRegistry.dispatch_tool()` 执行 function calling

两条路径共享同一套 `Tool` 定义，handler 签名兼容两种调用方式。

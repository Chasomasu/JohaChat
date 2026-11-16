# 工具开发规范

## 架构分层

```
joha/tools/<tool_name>/
  ├── tool.py    # 路由层：定义 TOOL_META、execute()、创建 Tool 对象
  ├── core.py    # 核心层：业务逻辑实现（可选，复杂工具才需要）
  └── __init__.py
```

**原则：tool.py 只负责路由和注册，core.py 负责逻辑。**

简单工具可将逻辑直接写在 tool.py 的 `execute()` 中（如 screenshot 工具）。
复杂工具（网络请求、多步操作）必须拆分 core.py（如 search、webpage）。

---

## 新建工具步骤

### 1. 创建目录

```
joha/tools/<tool_name>/
  __init__.py
  tool.py
  core.py        # 可选
```

### 2. 编写 tool.py（路由注册层）

```python
"""
<工具名> —— 注册与路由层
逻辑实现见 joha.tools.<tool_name>.core（ClassName）
"""
from joha.tools.base import Tool, ToolPolicy, ToolResult
from joha.tools.<tool_name>.core import CoreClass

TOOL_META = {
    "name": "tool_name",           # 英文标识，注册后对应 /tool_name 命令
    "description": "工具描述",      # 给 LLM 看，要清晰
    "category": "general",         # 分类：general / web / media
    "aliases": ["别名"],            # 命令别名，支持中文
    "parameters": {                 # JSON Schema 格式
        "type": "object",
        "properties": {
            "param1": {
                "type": "string",
                "description": "参数说明",
            },
        },
        "required": ["param1"],
        "additionalProperties": False,
    },
}


def execute(param1: str = "", **_kw) -> ToolResult:
    """分发请求到核心实现。"""
    # 参数校验
    # 调用 core 层方法
    # 返回 ToolResult
    pass


tool_name_tool = Tool(
    name=TOOL_META["name"],
    description=TOOL_META["description"],
    parameters=TOOL_META["parameters"],
    handler=execute,
    policy=ToolPolicy(),          # 按需设置权限
    category=TOOL_META["category"],
    aliases=TOOL_META["aliases"],
)

TOOL_META = TOOL_META
```

### 3. 编写 core.py（核心逻辑层，可选）

```python
"""
<工具名>核心逻辑
"""
from __future__ import annotations


class CoreClass:
    """工具核心类"""

    @staticmethod
    def do_something(args) -> tuple[bool, str]:
        """返回 (ok, message)"""
        try:
            # 业务逻辑
            return True, "结果"
        except Exception as e:
            return False, f"失败: {e}"
```

---

## 注册与发现

**无需手动注册。** `ToolRegistry.auto_discover()` 会自动扫描 `tools/*/tool.py`。

加载优先级（tool.py 中）：
1. `tool` 变量（标准 `Tool` 实例）
2. `*_tool` 后缀变量（如 `my_tool`）
3. `TOOLS` 列表（多工具）
4. `TOOL_META` + `execute()` 旧格式

---

## ToolResult 返回值

```python
from joha.tools.base import ToolResult

# 成功
return ToolResult(True, "结果文本")
return ToolResult(True, "结果", data={"extra": "数据"})

# 失败
return ToolResult(False, "错误原因", error_code="NOT_FOUND")
```

---

## ToolPolicy 权限策略

```python
from joha.tools.base import ToolPolicy

policy = ToolPolicy(
    requires_user_id=False,    # 需要用户 ID
    requires_group_id=False,   # 需要群 ID
    admin_only=False,          # 仅管理员可用
    cooldown_seconds=None,     # 冷却时间（秒）
    side_effect=False,         # 是否有副作用（发消息、改文件等）
    network_access=False,      # 需要网络
    browser_access=False,      # 需要浏览器
    subprocess_access=False,   # 需要子进程
    filesystem_read=False,     # 读文件系统
    filesystem_write=False,    # 写文件系统
    ai_model_access=False,     # 需要 AI 模型
)
```

---

## handler 签名

```python
# 标准签名：通过 keyword 参数接收上下文
def execute(query: str, user_id: str = "", group_id: str = "", **kw) -> ToolResult:
    # kw 中可能包含：images, message_id, is_admin 等
    pass

# 简单签名：只关心自己定义的参数
def execute(query: str) -> ToolResult:
    pass
```

executor 会自动注入上下文参数（user_id、group_id、images 等），
handler 只需声明自己需要的参数名即可。

---

## 路径穿越防护（涉及文件操作时）

```python
import os
from joha.config.paths import DATA_ROOT

_ALLOWED_DIR = os.path.normpath(os.path.join(DATA_ROOT, "子目录"))

def resolve_safe(filename: str) -> str | None:
    if "/" in filename or "\\" in filename or ".." in filename:
        return None
    abs_path = os.path.normpath(os.path.join(_ALLOWED_DIR, filename))
    if not abs_path.startswith(_ALLOWED_DIR + os.sep):
        return None
    if not os.path.isfile(abs_path):
        return None
    return abs_path
```

---

## AI function calling 集成

工具注册后自动对 LLM 可见。LLM 通过 `clients.py` 的工具调用循环执行：

1. LLM 生成 tool call → `clients.py` 匹配参数 → 调用 `ToolRegistry`
2. `ToolExecutor` 调用 handler → 返回 ToolResult
3. ToolResult 内容作为 tool response 回传 LLM
4. LLM 生成最终回复

工具无需额外配置即可参与 function calling。

---

## 特殊标记协议

部分工具需要 message_handler 协助发送非文本内容，使用 emoji 标记：

| 标记 | 用途 | 示例 |
|------|------|------|
| `📁文件路径:` | 发送截图 | `📁文件路径: /path/to/img.png` |
| `📎FILE:` | 发送文件 | `📎FILE: /path/to/file.pdf` |

message_handler 会检测这些标记并调用 OneBot API 发送。

---

## 参考示例

| 工具 | 复杂度 | 说明 |
|------|--------|------|
| `screenshot` | 简单 | 逻辑全在 tool.py，无 core.py |
| `search` | 复杂 | tool.py 路由 + core.py 搜索逻辑 |
| `file_sender` | 中等 | tool.py 路由 + core.py 文件校验 |
| `webpage` | 复杂 | tool.py 路由 + core.py 网页抓取 |

---

## 注意事项

- `TOOL_META` 和 `*_tool` 变量名会被自动扫描，不要随意改名
- `category` 会影响工具分组，`disabled_categories` 可批量禁用
- `aliases` 支持中文，注册后可通过 `/别名` 调用
- 工具模块修改后热重载会自动重新注册，无需重启
- `policy.side_effect=True` 的工具会在终端日志中特别标注

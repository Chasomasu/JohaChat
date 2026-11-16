"""
文件发送工具 —— 注册与路由层
逻辑实现见 joha.tools.file_sender.core（FileSender）
"""
from joha.tools.base import Tool, ToolPolicy, ToolResult
from joha.tools.file_sender.core import FileSender

FILE_SENDER_META = {
    "name": "send_file",
    "description": (
        "发送 data/output/abc 目录下的文件给用户（与 workspace_write 共用同一沙箱）。"
        "action=list 列出可用文件，action=send 发送指定文件；filename 可带子目录，如 docs/report.txt。"
    ),
    "category": "general",
    "aliases": ["发文件"],
    "parameters": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "description": "操作类型: list(列出文件) / send(发送文件)，默认按是否给出文件名自动判断",
                "enum": ["list", "send"],
                "default": "list",
            },
            "filename": {
                "type": "string",
                "description": "要发送的文件路径（相对 data/output/abc，可含子目录），仅 action=send 时需要",
                "default": "",
            },
        },
        "required": [],
        "additionalProperties": False,
    },
}


def execute(target: str = "", action: str = "", filename: str = "", **_kw) -> ToolResult:
    """分发请求到核心实现。

    target 是命令入口（/发文件 <路径>）透传的第一个位置参数，
    无 action 时按“有路径即发送、无路径即列出”处理；
    发送路径也兼容直接写在 action 里的情况。
    """
    action = (action or "").strip().lower()
    target = (target or "").strip()
    filename = (filename or "").strip() or target

    if not action:
        action = "send" if filename else "list"
    elif action not in ("list", "send"):
        # 命令入口把路径传进了第一个参数
        filename = filename or action
        action = "send"

    if action == "list":
        ok, msg, files = FileSender.list_files()
        return ToolResult(ok, msg, data={"files": files})

    if action == "send":
        ok, msg, path = FileSender.send_file(filename)
        return ToolResult(
            ok,
            msg,
            data={"path": path},
            error_code=None if ok else "SEND_FILE_FAILED",
            artifacts=[path] if path else [],
        )

    return ToolResult(False, f"未知操作: {action}，支持 list / send", error_code="BAD_ARGS")


file_sender_tool = Tool(
    name=FILE_SENDER_META["name"],
    description=FILE_SENDER_META["description"],
    parameters=FILE_SENDER_META["parameters"],
    handler=execute,
    policy=ToolPolicy(side_effect=True, filesystem_read=True),
    category=FILE_SENDER_META["category"],
    aliases=FILE_SENDER_META["aliases"],
)

TOOL_META = FILE_SENDER_META

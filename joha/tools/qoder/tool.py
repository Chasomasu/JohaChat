"""
Qoder Agent 工具 - 注册与分发层
逻辑实现见 joha.tools.qoder.core（run_qoder）
"""
from joha.tools.base import Tool, ToolPolicy, ToolResult

QODER_TOOL_META = {
    "name": "qoder",
    "description": (
        "调用 Qoder Agent（qoderclicn 运行时）完成代码类任务：读代码、查仓库、定位问题、"
        "生成补丁等。与 workspace_write 共用 data/output/abc 沙箱：默认在沙箱根目录只读执行，"
        "只有 allow_write=true 时才允许修改文件。"
    ),
    "category": "code",
    "aliases": ["q", "编程agent"],
    "parameters": {
        "type": "object",
        "properties": {
            "prompt": {
                "type": "string",
                "description": "交给 Qoder Agent 的任务描述，说明目标、范围和期望输出",
                "minLength": 1,
            },
            "cwd": {
                "type": "string",
                "description": (
                    "Agent 工作目录，须位于 data/output/abc 沙箱内（与 workspace_write 同一沙箱），"
                    "可写相对路径如 notes，留空即沙箱根目录 data/output/abc"
                ),
                "default": "",
            },
            "model": {
                "type": "string",
                "description": "模型名，留空使用 SDK 默认模型",
                "default": "",
            },
            "max_turns": {
                "type": "integer",
                "description": "最大对话轮次，默认 20",
                "minimum": 1,
                "maximum": 100,
                "default": 20,
            },
            "allow_write": {
                "type": "boolean",
                "description": "是否允许 Agent 修改工作区文件，默认 false（只读）",
                "default": False,
            },
        },
        "required": ["prompt"],
        "additionalProperties": False,
    },
}


async def execute(
    prompt: str,
    cwd: str = "",
    model: str = "",
    max_turns: int = 20,
    allow_write: bool = False,
    **_kw,
) -> ToolResult:
    """运行一次 Qoder Agent 任务，返回整理后的文本结果。"""
    try:
        from joha.tools.qoder.core import format_result, run_qoder

        result = await run_qoder(
            prompt,
            cwd=cwd,
            model=model,
            max_turns=max_turns,
            allow_write=bool(allow_write),
        )
        content = format_result(result, prompt)
        if not result.ok:
            return ToolResult(False, content, data=result.__dict__, error_code="QODER_FAILED")
        return ToolResult(True, content, data=result.__dict__)
    except Exception as exc:  # noqa: BLE001
        return ToolResult(False, f"Qoder 工具异常: {exc}", error_code="INTERNAL_ERROR")


qoder_tool = Tool(
    name=QODER_TOOL_META["name"],
    description=QODER_TOOL_META["description"],
    parameters=QODER_TOOL_META["parameters"],
    handler=execute,
    policy=ToolPolicy(
        network_access=True,
        subprocess_access=True,
        filesystem_read=True,
        ai_model_access=True,
        cooldown_seconds=30,
    ),
    category=QODER_TOOL_META["category"],
    aliases=QODER_TOOL_META["aliases"],
)

TOOL_META = QODER_TOOL_META

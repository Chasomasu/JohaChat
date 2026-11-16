"""
网页截图工具入口 - 将网页快照保存为图片（高保真渲染）
使用 Playwright 内核，支持完整页面截取和自定义视口
"""
from joha.tools.base import Tool, ToolPolicy, ToolResult

SCREENSHOT_TOOL_META = {
    "name": "screenshot",
    "description": "对指定 URL 的网页进行高保真截图，返回截图图片的本地路径",
    "category": "web",
    "aliases": ["ss", "snap", "capture"],
    "parameters": {
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "description": "要截图的网页 URL 地址（需包含 http:// 或 https://）",
            }
        },
        "required": ["url"],
        "additionalProperties": False,
    },
}


def execute(url: str) -> ToolResult:
    """
    执行网页截图

    Args:
        url: 网页 URL

    Returns:
        截图结果描述（成功返回文件路径，失败返回错误信息）
    """
    try:
        from joha.tools.screenshot.core import ScreenshotTool

        tool = ScreenshotTool()
        result = tool.snapshot_sync(url=url.strip())

        if result.startswith("❌"):
            return ToolResult(False, result, error_code="SNAPSHOT_FAILED")

        return ToolResult(True, f"✅ 网页截图成功！\n📁 文件路径: {result}", artifacts=[result])

    except Exception as exc:  # noqa: BLE001
        return ToolResult(False, f"❌ 截图失败: {exc}", error_code="INTERNAL_ERROR")


screenshot_tool = Tool(
    name="screenshot",
    description=SCREENSHOT_TOOL_META["description"],
    parameters=SCREENSHOT_TOOL_META["parameters"],
    handler=execute,
    policy=ToolPolicy(
        network_access=True,
        browser_access=True,
        filesystem_write=True,
        side_effect=False,
    ),
    category=SCREENSHOT_TOOL_META["category"],
    aliases=SCREENSHOT_TOOL_META["aliases"],
)

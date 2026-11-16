"""
网页抓取工具 - 注册与分发层
逻辑实现见 joha.tools.webpage.core（WebpageTool.fetch_page）
"""
from joha.tools.base import Tool, ToolPolicy, ToolResult

WEBPAGE_TOOL_META = {
    "name": "webpage",
    "description": "抓取指定 URL 的网页内容，默认用主 LLM 做 AI 总结，可关闭总结只看原文",
    "category": "web",
    "aliases": ["wp", "w"],
    "parameters": {
        "type": "object",
        "properties": {
            "url": {
                "type": "string",
                "description": "网页 URL 地址",
            },
            "screenshot": {
                "type": "boolean",
                "description": "是否同时附带网页截图，默认 false",
                "default": False,
            },
            "summary": {
                "type": "boolean",
                "description": "是否用 AI 总结网页内容，默认 true；设为 false 返回原文",
                "default": True,
            },
        },
        "required": ["url"],
        "additionalProperties": False,
    },
}


def execute(url: str, screenshot: bool = False, summary: bool = True,
            group_id: str = None) -> ToolResult:
    """抓取网页正文并 AI 总结（可选附带截图），基于结构化结果判断成败"""
    try:
        from joha.tools.screenshot.core import ScreenshotTool
        from joha.tools.webpage import WebpageTool
        from joha.tools.webpage.core import summarize_page_with_ai

        webpage = WebpageTool()

        screenshot_path = ""
        if screenshot:
            shot = ScreenshotTool()
            path = shot.snapshot_sync(url=url.strip())
            if not path.startswith("❌"):
                screenshot_path = path

        page = webpage.fetch_page(url.strip(), max_length=4000)

        if not page.ok and not screenshot_path:
            return ToolResult(
                False,
                f"❌ 网页访问失败\n🔗 {url}\n━━━━━━━━━━━━━━\n{page.error}\n请检查网址是否正确或稍后重试",
                error_code="FETCH_FAILED",
            )

        if not page.ok and screenshot_path:
            return ToolResult(
                True,
                f"🔗 网页截图\n━━━━━━━━━━━━━━\n⚠️ 文字提取失败（{page.error}），仅发送截图\n📁 {screenshot_path}",
                artifacts=[screenshot_path],
            )

        header = f"🔗 {page.title}\n━━━━━━━━━━━━━━\n" if page.title else ""
        artifacts = [screenshot_path] if screenshot_path else []

        ai_summary = ""
        if summary:
            ai_summary = summarize_page_with_ai(page.title, page.text, url.strip(), group_id)

        if ai_summary:
            body = f"🤖 AI 总结\n{ai_summary}\n\n📄 原文\n{page.text}"
        elif summary:
            body = f"⚠️ AI 总结失败，以下为原文\n{page.text}"
        else:
            body = page.text

        return ToolResult(True, f"{header}{body}", artifacts=artifacts)
    except Exception as exc:  # noqa: BLE001
        return ToolResult(False, f"网页抓取失败: {exc}", error_code="INTERNAL_ERROR")


webpage_tool = Tool(
    name="webpage",
    description=WEBPAGE_TOOL_META["description"],
    parameters=WEBPAGE_TOOL_META["parameters"],
    handler=execute,
    policy=ToolPolicy(
        network_access=True,
        browser_access=True,
        filesystem_write=True,
        ai_model_access=True,
        side_effect=False,
    ),
    category=WEBPAGE_TOOL_META["category"],
    aliases=WEBPAGE_TOOL_META["aliases"],
)

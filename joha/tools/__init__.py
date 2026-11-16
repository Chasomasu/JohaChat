"""
工具模块 - 搜索、网页抓取、网页截图
每个工具独立子目录管理
"""
from .screenshot.core import ScreenshotTool
from .search.core import SearchTool
from .webpage.core import WebpageTool

# 全局工具实例
search_tool = SearchTool()
webpage_tool = WebpageTool()
screenshot_tool = ScreenshotTool()

__all__ = [
    'SearchTool', 'WebpageTool', 'ScreenshotTool',
    'search_tool', 'webpage_tool', 'screenshot_tool',
]

"""
网页截图工具 - 使用 Playwright 将网页快照保存为图片
高保真渲染，支持完整页面截取、自定义视口和超时控制
"""
import asyncio
import contextlib
import os
import time
from pathlib import Path


class ScreenshotTool:
    """网页截图工具类"""

    def __init__(self, output_dir: str = None, default_timeout: int = 30000):
        """
        初始化截图工具

        Args:
            output_dir: 截图输出目录，默认在 data/output/screenshots/
            default_timeout: 默认超时时间（毫秒）
        """
        if output_dir is None:
            from joha.config.paths import SCREENSHOTS_DIR
            output_dir = SCREENSHOTS_DIR
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.default_timeout = default_timeout

    def _generate_filename(self, url: str, ext: str = "png") -> str:
        """根据 URL 和时间戳生成文件名"""
        from urllib.parse import urlparse
        parsed = urlparse(url)
        domain = parsed.netloc.replace(":", "_") or "unknown"
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        safe_domain = "".join(c if c.isalnum() or c in "._-" else "_" for c in domain)
        return f"{timestamp}_{safe_domain}.{ext}"

    async def snapshot(
        self,
        url: str,
        output_path: str | None = None,
        full_page: bool = True,
        width: int = 1920,
        height: int = 1080,
        wait_until: str = "networkidle",
        timeout: int | None = None,
        wait_for_selector: str | None = None,
    ) -> str:
        """
        将网页快照保存为图片

        Args:
            url: 目标网页 URL
            output_path: 输出图片路径（默认自动生成到 output_dir）
            full_page: 是否截取整个页面（滚动截长图）
            width: 视口宽度
            height: 视口高度
            wait_until: 等待条件: 'load', 'domcontentloaded', 'networkidle'
            timeout: 超时时间（毫秒），默认 self.default_timeout
            wait_for_selector: 等待特定 CSS 选择器出现后再截图

        Returns:
            截图文件的绝对路径
        """
        from joha.tools.url_safety import validate_public_http_url
        ok, reason = validate_public_http_url(url)
        if not ok:
            raise ValueError(f"不安全的 URL: {reason}")

        timeout = timeout or self.default_timeout
        output = output_path or str(self.output_dir / self._generate_filename(url))

        try:
            from playwright.async_api import async_playwright
        except ImportError as e:
            raise ImportError(
                "缺少 Playwright 依赖，请运行: pip install playwright && playwright install chromium"
            ) from e

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            try:
                context = await browser.new_context(
                    viewport={"width": width, "height": height},
                    user_agent=(
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/125.0.0.0 Safari/537.36"
                    ),
                )
                page = await context.new_page()

                await page.goto(url, wait_until=wait_until, timeout=timeout)

                if wait_for_selector:
                    await page.wait_for_selector(wait_for_selector, timeout=timeout)

                await page.screenshot(path=output, full_page=full_page)

                abs_path = os.path.realpath(output)
                return abs_path

            finally:
                await browser.close()

    def snapshot_sync(
        self,
        url: str,
        output_path: str | None = None,
        full_page: bool = True,
        width: int = 1920,
        height: int = 1080,
        wait_until: str = "networkidle",
        timeout: int | None = None,
        wait_for_selector: str | None = None,
    ) -> str:
        """同步版截图。只能在无运行中事件循环的线程里调用。"""
        with contextlib.suppress(RuntimeError):
            asyncio.get_running_loop()
            return "❌ 截图失败: 当前线程已有事件循环，请使用 async snapshot()"

        try:
            return asyncio.run(
                self.snapshot(
                    url=url, output_path=output_path, full_page=full_page,
                    width=width, height=height, wait_until=wait_until,
                    timeout=timeout, wait_for_selector=wait_for_selector,
                )
            )
        except ImportError:
            return "❌ 缺少 Playwright 依赖，请运行: pip install playwright && playwright install chromium"
        except Exception as e:
            return f"❌ 截图失败: {str(e)}"

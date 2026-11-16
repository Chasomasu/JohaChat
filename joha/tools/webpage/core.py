"""
网页抓取工具
支持提取网页内容
"""
from dataclasses import dataclass

import requests
from bs4 import BeautifulSoup

from joha.tools.url_safety import validate_public_http_url


@dataclass
class PageContent:
    """结构化的网页抓取结果"""
    ok: bool
    url: str
    title: str = ""
    text: str = ""
    error: str = ""


class WebpageTool:
    """网页抓取工具类"""

    def __init__(self, timeout: int = 10):
        """
        初始化网页工具

        Args:
            timeout: 请求超时时间（秒）
        """
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        })

    def fetch_page(self, url: str, max_length: int = 3000) -> PageContent:
        """一次请求抓取网页，返回结构化的标题 + 正文"""
        try:
            if not self._is_valid_url(url):
                return PageContent(ok=False, url=url, error=f"无效的 URL: {url}")

            response = self.session.get(url, timeout=self.timeout)
            response.raise_for_status()
            response.encoding = response.apparent_encoding

            soup = BeautifulSoup(response.text, 'html.parser')
            title = soup.title.string.strip() if soup.title and soup.title.string else ""

            for script in soup(['script', 'style', 'nav', 'footer', 'header']):
                script.decompose()

            text = soup.get_text(separator='\n', strip=True)
            lines = [line.strip() for line in text.split('\n') if line.strip()]
            cleaned_text = '\n'.join(lines)

            if len(cleaned_text) > max_length:
                cleaned_text = cleaned_text[:max_length] + "\n\n[内容过长，已截断...]"

            if not cleaned_text:
                return PageContent(ok=False, url=url, title=title, error="未提取到有效内容")

            return PageContent(ok=True, url=url, title=title, text=cleaned_text)

        except requests.exceptions.Timeout:
            return PageContent(ok=False, url=url, error=f"请求超时: {url}")
        except requests.exceptions.ConnectionError:
            return PageContent(ok=False, url=url, error=f"连接失败: {url}")
        except Exception as e:
            return PageContent(ok=False, url=url, error=f"抓取失败: {str(e)}")

    def fetch(self, url: str, max_length: int = 3000) -> str:
        """抓取网页内容（兼容旧调用，返回纯文本或错误描述）"""
        page = self.fetch_page(url, max_length)
        return page.text if page.ok else page.error

    def fetch_title(self, url: str) -> str:
        """获取网页标题"""
        page = self.fetch_page(url)
        if not page.ok:
            return f"获取标题失败: {page.error}"
        return page.title or "无标题"

    def _is_valid_url(self, url: str) -> bool:
        """验证 URL 是否安全可访问"""
        ok, _ = validate_public_http_url(url)
        return ok


def summarize_page_with_ai(title: str, text: str, url: str, group_id: str | None = None) -> str:
    """使用主 LLM（active chat provider）对网页正文做总结。失败时返回空串，由调用方回退到原文。"""
    try:
        from joha.ai.generator import generator

        prompt = f"""你是一个专业的信息总结助手。请根据以下网页内容，为用户提供简洁、准确的总结。

网页标题：{title or "（无标题）"}
网页地址：{url}

网页正文：
{text}

请按照以下要求总结：
1. 先用一两句话说明这个页面在讲什么
2. 再分点概括关键信息、数据和结论，最多 6 点
3. 只依据上面提供的正文，不要编造正文里没有的信息
4. 保持客观中立，不添加个人观点
5. 使用中文回答，控制在 300 字以内

总结："""

        response = generator.chat_sync(
            messages=[{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=800,
            group_id=group_id,
        )
        return response.strip() if response else ""
    except Exception as e:  # noqa: BLE001
        print(f"⚠️ 网页 AI 总结失败: {e}")
        return ""

"""
搜索引擎工具核心逻辑
- api 模式：DuckDuckGo（ddgs）快速搜索
- browser 模式：浏览器打开 + 网页提取 + AI 智能总结
"""
import time
import urllib.parse
import webbrowser


class SearchTool:
    """搜索引擎工具类"""

    def __init__(self):
        self.engine = "duckduckgo"

    # ---------- 公共入口 ----------

    def search(self, query: str, num_results: int = 5) -> str:
        """执行搜索并返回格式化结果（兼容 ai/bot.py 旧调用）"""
        try:
            results = self._duckduckgo_search(query, num_results)
            return self._format_results(results)
        except Exception as e:
            return f"搜索失败: {str(e)}"

    def api_search(self, query: str, num_results: int = 5) -> str:
        """api 模式：DuckDuckGo 快速搜索。失败时抛异常，由上层统一转为 ToolResult(ok=False)。"""
        try:
            results = self._duckduckgo_search(query, num_results)
        except ImportError:
            raise ImportError("缺少依赖：请安装 ddgs\n   pip install ddgs") from None
        return self._format_results(results)

    def browser_search_with_ai_summary(self, query: str) -> str:
        """browser 模式：打开浏览器提取内容，然后使用 AI 智能总结"""
        try:
            # 构造 Bing 搜索 URL
            search_url = f"https://www.bing.com/search?q={urllib.parse.quote(query)}"

            print(f"\n{'='*60}")
            print("🔍 正在启动搜索...")
            print(f"   关键词: {query}")
            print("   模式: 浏览器提取 + AI 智能总结")
            print(f"{'='*60}\n")

            # 步骤1: 打开用户的默认浏览器
            print("⏳ 步骤1/3: 正在打开浏览器...")
            success = webbrowser.open(search_url)
            time.sleep(1)  # 等待浏览器启动

            if not success:
                print("❌ 浏览器启动失败")
                return (
                    f"❌ 无法打开浏览器\n"
                    f"🔍 关键词: {query}\n"
                    f"📎 请手动访问: {search_url}"
                )

            print("✅ 浏览器已启动")

            # 步骤2: 等待页面加载
            print("⏳ 步骤2/3: 等待页面加载 (8秒)...")
            time.sleep(8)  # 给浏览器足够时间加载搜索结果
            print("✅ 页面加载完成")

            # 步骤3: 提取网页内容
            print("⏳ 步骤3/3: 正在提取网页内容...")
            from joha.tools.webpage.core import WebpageTool
            webpage_tool = WebpageTool()
            page = webpage_tool.fetch_page(search_url)

            if not page.ok:
                print(f"⚠️ 内容提取失败: {page.error}")
                return (
                    f"✅ 已在您的默认浏览器中打开搜索\n"
                    f"🔍 关键词: {query}\n"
                    f"📎 URL: {search_url}\n\n"
                    f"⚠️ 内容提取失败: {page.error}\n"
                    f"💡 请在浏览器中手动查看搜索结果"
                )

            text_content = page.text
            print(f"✅ 内容提取成功（{len(text_content)} 字符）")

            # 步骤4: 调用 AI 进行智能总结
            print("⏳ 步骤4/4: 正在调用 AI 进行智能总结...")
            ai_summary = summarize_with_ai(query, text_content)

            if ai_summary.startswith("❌"):
                print(f"⚠️ AI 总结失败: {ai_summary}")
                preview = text_content[:500] if len(text_content) > 500 else text_content
                return (
                    f"✅ 搜索完成！\n"
                    f"🔍 关键词: {query}\n"
                    f"📎 URL: {search_url}\n\n"
                    f"⚠️ AI 总结失败，显示原始内容:\n"
                    f"{preview}\n\n"
                    f"💡 提示：\n"
                    f"   • 浏览器窗口仍保持打开状态\n"
                    f"   • 您可以在浏览器中继续浏览和交互"
                )

            print("✅ AI 总结完成！")

            return (
                f"✅ 搜索完成！\n"
                f"🔍 关键词: {query}\n"
                f"📎 URL: {search_url}\n\n"
                f"🤖 AI 智能总结:\n"
                f"{ai_summary}\n\n"
                f"💡 提示：\n"
                f"   • 浏览器窗口仍保持打开状态\n"
                f"   • 您可以在浏览器中继续浏览和交互\n"
                f"   • 以上内容由 AI 智能总结生成"
            )

        except Exception as e:
            print(f"❌ 错误: {str(e)}")
            import traceback
            traceback.print_exc()
            return f"搜索失败: {str(e)}"

    # ---------- 内部实现 ----------

    def _duckduckgo_search(self, query: str, num_results: int = 5) -> list[dict]:
        """使用 DDGS (DuckDuckGo Search) 进行搜索"""
        from ddgs import DDGS

        results = []
        with DDGS() as ddgs:
            for r in ddgs.text(query, max_results=num_results):
                results.append({
                    'title': r.get('title', ''),
                    'url': r.get('href', ''),
                    'snippet': r.get('body', '')
                })
        return results

    def _format_results(self, results: list[dict]) -> str:
        """格式化搜索结果"""
        if not results:
            return "未找到相关结果"

        lines = []
        for i, r in enumerate(results, 1):
            title = r.get('title', '无标题')
            url = r.get('url', '')
            snippet = r.get('snippet', '')[:150]  # 限制摘要长度

            lines.append(f"{i}. {title}")
            if url:
                lines.append(f"   🔗 {url}")
            if snippet:
                lines.append(f"   📝 {snippet}")
            lines.append("")

        return "\n".join(lines)


def summarize_with_ai(query: str, content: str) -> str:
    """使用主 LLM 对搜索内容进行智能总结"""
    try:
        from joha.ai.generator import generator

        prompt = f"""你是一个专业的信息总结助手。请根据以下搜索结果，为用户的问题提供简洁、准确的总结。

用户问题：{query}

搜索结果内容：
{content[:2000]}

请按照以下要求总结：
1. 用简洁清晰的语言概括核心信息
2. 突出重点内容和关键事实
3. 如果有多个观点，请分别列出
4. 保持客观中立，不要添加个人观点
5. 控制在 200-300 字以内
6. 使用中文回答

总结："""

        messages = [
            {"role": "user", "content": prompt}
        ]

        response = generator.chat_sync(
            messages=messages,
            temperature=0.7,
            max_tokens=500
        )

        if response:
            return response.strip()
        else:
            return "❌ AI 未返回有效内容"

    except Exception as e:
        return f"❌ AI 总结失败: {str(e)}"

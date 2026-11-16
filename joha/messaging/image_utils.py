"""
图片工具函数
从 SDK 消息事件中提取图片，转换为 base64 data URL（供 Qwen 多模态使用）
"""

import base64

import aiofiles
import aiohttp

from joha.utils.terminal import terminal


async def image_to_data_url_from_url(url: str) -> str | None:
    """从 URL 下载图片并转为 base64 data URL"""
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
            async with session.get(url) as resp:
                if resp.status != 200:
                    return None
                raw = await resp.read()
                return _to_data_url(raw, url)
    except Exception:
        return None


async def image_to_data_url_from_file(file_path: str) -> str | None:
    """从本地文件读取图片并转为 base64 data URL"""
    try:
        async with aiofiles.open(file_path, "rb") as f:
            raw = await f.read()
        return _to_data_url(raw, file_path)
    except Exception:
        return None


def _to_data_url(raw: bytes, source: str) -> str | None:
    """根据文件头/扩展名推断 MIME 类型并返回 base64 data URL"""
    mime = "image/jpeg"
    lower = source.lower()
    if lower.endswith(".png"):
        mime = "image/png"
    elif lower.endswith(".gif"):
        mime = "image/gif"
    elif lower.endswith(".webp"):
        mime = "image/webp"
    elif lower.endswith(".bmp"):
        mime = "image/bmp"
    else:
        # 简单 magic bytes 判断
        if raw.startswith(b"\x89PNG\r\n\x1a\n"):
            mime = "image/png"
        elif raw.startswith(b"GIF87a") or raw.startswith(b"GIF89a"):
            mime = "image/gif"
        elif raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
            mime = "image/webp"
    b64 = base64.b64encode(raw).decode("ascii")
    return f"data:{mime};base64,{b64}"


async def extract_images_from_message(event, bot_api) -> list[str]:
    """
    从 SDK GroupMessageEvent 中提取所有图片并转为 base64 data URL

    Args:
        event: SDK GroupMessageEvent 对象
        bot_api: BotAPI 实例（用于 get_image API 调用）

    Returns:
        base64 data URL 列表
    """
    image_urls: list[str] = []

    for seg in event.message.segments:
        if seg.get("type") != "image":
            continue

        data = seg.get("data", {})
        terminal.debug(f"图片段原始数据: {data}", "vl-llm")
        file_key = data.get("file") or data.get("file_id", "")

        # 用 file/file_id 通过 get_image API 获取文件路径
        if file_key and bot_api:
            try:
                terminal.debug(f"get_image 请求: file={file_key}", "vl-llm")
                resp = await bot_api.call("get_image", {"file": file_key})
                terminal.debug(f"get_image 响应: {resp}", "vl-llm")
                if isinstance(resp, dict):
                    # 优先用 URL（NapCat 返回的直链）
                    img_url = resp.get("url", "")
                    if img_url and img_url.startswith("http"):
                        result = await image_to_data_url_from_url(img_url)
                        if result:
                            image_urls.append(result)
                            continue

                    # fallback 到本地文件路径
                    file_path = resp.get("file", "")
                    if file_path:
                        # 去除 file:// 前缀
                        if file_path.startswith("file:///"):
                            file_path = file_path[8:]
                        elif file_path.startswith("file://"):
                            file_path = file_path[7:]
                        result = await image_to_data_url_from_file(file_path)
                        if result:
                            image_urls.append(result)
                            continue
            except Exception as e:
                terminal.debug(f"get_image 失败: {e}", "vl-llm")
                pass

        # fallback：直接从 segment 中的 url 下载
        url = data.get("url", "")
        if url:
            result = await image_to_data_url_from_url(url)
            if result:
                image_urls.append(result)

    return image_urls

"""
视觉服务：用 vl-llm 将图片转成文本描述。
缓存客户端复用连接，避免每次新建 TCP 连接。
"""

from joha.ai.clients import OpenAICompatibleClient
from joha.config.config_manager import config
from joha.config.logger import johalog_logger
from joha.utils.terminal import terminal


def _is_supported_image(img_url: str) -> bool:
    """vl-llm（Gemini 系）不支持 image/gif，GIF 动图需跳过"""
    url = str(img_url or "").lower()
    if "image/gif" in url:  # 覆盖 data:image/gif、base64:data:image/gif 等形态
        return False
    if ".gif" in url.split("?")[0]:
        return False
    return True


class VisionService:
    def __init__(self):
        self._client = None
        self._model = ""
        self._api_key = ""
        self._base_url = ""

    def _get_client(self) -> OpenAICompatibleClient:
        """获取或创建视觉客户端（复用实例）"""
        model = config.vl_llm_model
        api_key = config.vl_llm_api_key
        base_url = config.vl_llm_base_url

        if (self._client is not None and self._model == model
                and self._api_key == api_key and self._base_url == base_url):
            return self._client

        self._model = model
        self._api_key = api_key
        self._base_url = base_url

        if not model or not api_key:
            self._client = None
            return None

        self._client = OpenAICompatibleClient(
            api_key=api_key,
            base_url=base_url,
            model=model,
            enable_tools=False,
        )
        return self._client

    async def describe_images(self, images: list, user_message: str = "", executor=None) -> str:
        if not images:
            return user_message

        # 过滤 vl-llm 不支持的 GIF 动图（含 base64 data URL 与 http URL 两种形态）
        supported = [u for u in images if _is_supported_image(u)]
        skipped = len(images) - len(supported)
        if skipped:
            terminal.warning(f"跳过 {skipped} 个 GIF 动图（vl-llm 不支持 image/gif）", "vl-llm")
        if not supported:
            terminal.warning("全部图片为 GIF，跳过描述", "vl-llm")
            return user_message

        try:
            vision_client = self._get_client()
            if not vision_client:
                terminal.warning("未配置 vl-llm，跳过图片描述", "vl-llm")
                return user_message

            terminal.info(f"使用 {self._model} 描述 {len(supported)} 张图片...", "vl-llm")
            terminal.debug(f"图片数量={len(supported)}", "vl-llm")
            terminal.debug(f"用户消息={user_message!r}", "vl-llm")

            prompt = ("请用50字以内简洁描述这张图片中的内容，"
                      "包括人物、物体、场景、文字、颜色等关键细节。") if not user_message else user_message
            content_parts = [{"type": "text", "text": prompt}]
            for img_url in supported:
                content_parts.append({"type": "image_url", "image_url": {"url": img_url}})

            messages = [{"role": "user", "content": content_parts}]
            terminal.debug(f"请求消息结构: role=user, text={prompt!r}, image_items={len(images)}", "vl-llm")

            # 异步调用：重试退避使用 asyncio.sleep，不再占用 vision_executor 线程
            description = await vision_client.call_with_context_async(
                messages, temperature=0.3, max_tokens=1024,
            )

            if description:
                terminal.success(f"描述结果: {description}", "vl-llm")
                johalog_logger.info(f"[vl-llm] 图片描述: {description}")
                return description

            terminal.warning("描述为空，使用原始消息", "vl-llm")
            return user_message
        except Exception as e:
            terminal.error(f"调用失败: {e}", "vl-llm")
            johalog_logger.error(f"vl-llm 调用失败: {e}", exc_info=True)
            return user_message


vision_service = VisionService()

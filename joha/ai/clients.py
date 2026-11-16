"""
统一的 AI 客户端架构
支持多种 AI Provider，提供统一的调用接口

说明：实际实现只有异步一套；同步入口 run_sync 仅作为线程环境下的桥接。
"""
import asyncio
import concurrent.futures
import inspect
import json
import random
from abc import ABC, abstractmethod

import httpx
from openai import DefaultHttpxClient, OpenAI

from joha.config.logger import tprint


def run_sync(coro):
    """在同步上下文中运行协程。

    若当前线程已有运行中的事件循环（例如同步工具处理函数被 async 调用链间接调用），
    asyncio.run 会抛 RuntimeError: asyncio.run() cannot be called from a running event loop；
    此时改为在独立线程的新事件循环中执行协程。
    """
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        # 当前线程没有运行中的事件循环，直接运行
        return asyncio.run(coro)
    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


class BaseAIClient(ABC):
    """AI 客户端基类"""

    def __init__(self, api_key: str, base_url: str, model: str):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/") if base_url else ""
        self.model = model
        # 本次调用链累计的 token 用量（provider 返回的真实 usage）
        self._usage: dict[str, int] = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}

    # ─── token 用量 ───
    def _reset_usage(self) -> None:
        self._usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}

    def _record_usage(self, response) -> None:
        """从 provider 响应中提取真实 token 用量并累加。"""
        usage = getattr(response, "usage", None)
        if usage is None:
            return
        if isinstance(usage, dict):
            prompt = usage.get("prompt_tokens") or usage.get("input_tokens") or 0
            completion = usage.get("completion_tokens") or usage.get("output_tokens") or 0
            total = usage.get("total_tokens") or 0
        else:
            prompt = getattr(usage, "prompt_tokens", 0) or getattr(usage, "input_tokens", 0) or 0
            completion = getattr(usage, "completion_tokens", 0) or getattr(usage, "output_tokens", 0) or 0
            total = getattr(usage, "total_tokens", 0) or 0
        self._usage["prompt_tokens"] += int(prompt or 0)
        self._usage["completion_tokens"] += int(completion or 0)
        self._usage["total_tokens"] += int(total or 0) or (int(prompt or 0) + int(completion or 0))

    def get_usage(self) -> dict[str, int]:
        """返回本次调用链累计的 token 用量。"""
        return dict(self._usage)

    @abstractmethod
    async def call_with_context_async(self, messages: list[dict], **kwargs) -> str:
        """异步调用 AI 并返回回复"""
        pass

    def call_with_context(self, messages: list[dict], **kwargs) -> str:
        """同步入口 —— 桥接异步实现，供线程池中的同步工具调用"""
        return run_sync(self.call_with_context_async(messages, **kwargs))

    # HTTP 状态码：仅对以下状态码重试（非永久性错误）
    _RETRYABLE_STATUS_CODES = {429, 502, 503, 504}
    # 异常类型关键词：包含以下关键词的异常视为可重试
    _RETRYABLE_ERROR_KEYWORDS = {
        "timeout", "connection", "reset", "unavailable",
        "rate limit", "quota", "overload", "busy",
    }
    # 异常类型关键词：包含以下关键词的异常不重试（永久性错误）
    _NON_RETRYABLE_ERROR_KEYWORDS = {
        "bad request", "invalid", "unauthorized", "forbidden",
        "not found", "authentication", "api key", "incorrect",
    }

    def _is_retryable_error(self, error: Exception) -> bool:
        """判断异常是否可重试（避免对永久性错误盲目重试）"""
        error_str = str(error).lower()

        # 检查是否为非重试错误（优先级更高）
        for kw in self._NON_RETRYABLE_ERROR_KEYWORDS:
            if kw in error_str:
                return False

        # 检查是否有 status_code 属性（如 openai.APIStatusError）
        if hasattr(error, "status_code"):
            sc = error.status_code
            if sc in self._RETRYABLE_STATUS_CODES:
                return True
            # 4xx 客户端错误，不重试
            if 400 <= sc < 500:
                return False
            # 5xx 服务端错误，重试
            if 500 <= sc < 600:
                return True

        # 基于关键词判断
        for kw in self._RETRYABLE_ERROR_KEYWORDS:
            if kw in error_str:
                return True

        # 默认不重试（保守策略：未知错误不重试，避免浪费配额）
        return False

    async def _call_with_retry_async(self, fn, max_retries: int = 3, base_delay: float = 1.0) -> str:
        """异步重试 —— 使用 asyncio.sleep 退避，等待期间不占用任何线程，避免阻塞线程池。"""
        last_error = None
        for attempt in range(max_retries + 1):
            try:
                return await fn()
            except Exception as e:
                last_error = e
                # 不可重试的错误，直接抛出
                if not self._is_retryable_error(e):
                    break
                if attempt < max_retries:
                    delay = base_delay * (2 ** attempt) + random.uniform(0, 0.5)
                    tprint("warning", f"[Retry] 第{attempt+1}次重试，{delay:.1f}s后...")
                    await asyncio.sleep(delay)
        if last_error:
            raise RuntimeError(f"AI 调用失败（重试{max_retries}次后）: {last_error}")
        raise RuntimeError("AI 调用失败（未知错误）")


class OpenAICompatibleClient(BaseAIClient):
    """OpenAI 兼容的客户端实现"""

    # 超时配置：连接 15s，读取 60s，避免单请求过久阻塞线程池
    _TIMEOUT = httpx.Timeout(15.0, read=60.0, write=15.0, pool=10.0)

    def __init__(self, api_key: str, base_url: str, model: str, enable_tools: bool = False, disable_thinking: bool = False):
        super().__init__(api_key, base_url, model)
        # 禁用 OpenAI SDK 内置重试，由 _call_with_retry 统一管理
        self.client = OpenAI(
            api_key=api_key,
            base_url=base_url,
            max_retries=0,
            timeout=self._TIMEOUT,
            http_client=DefaultHttpxClient(timeout=self._TIMEOUT),
        )
        self.enable_tools = enable_tools
        self.tools = []
        self.tool_handlers = {}
        self.disable_thinking = disable_thinking

    def register_tool(self, tool_definition: dict, handler: callable):
        """注册工具"""
        self.tools.append(tool_definition)
        self.tool_handlers[tool_definition["function"]["name"]] = handler

    def _build_request_kwargs(
        self,
        messages: list[dict],
        temperature: float,
        max_tokens: int,
        stream: bool,
        tools: list | None = None,
        tool_choice: str | None = None,
    ) -> dict:
        """构造 chat.completions.create 的请求参数（同步/异步共用）

        显式传入的 tools/tool_choice 优先于实例自身的 self.tools，
        避免调用方传入的工具列表被静默忽略。
        """
        call_kwargs = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": stream,
        }

        # DeepSeek V4 默认启用思考模式，对简短分类任务需禁用
        if self.disable_thinking:
            call_kwargs["extra_body"] = {"thinking": {"type": "disabled"}}

        effective_tools = tools if tools is not None else (self.tools if self.enable_tools else None)
        if effective_tools:
            call_kwargs["tools"] = effective_tools
            if tool_choice is not None:
                call_kwargs["tool_choice"] = tool_choice
            else:
                from joha.config.config_manager import config
                call_kwargs["tool_choice"] = config.get_tool_config("tool_choice", "auto")

        return call_kwargs

    async def call_with_context_async(
        self,
        messages: list[dict],
        temperature: float = 0.7,
        max_tokens: int = 2000,
        stream: bool = False,
        user_id: str | None = None,
        group_id: str | None = None,
        images: list | None = None,
        tools: list | None = None,
        tool_choice: str | None = None,
        **kwargs
    ) -> str:
        """异步调用 AI —— 重试退避使用 asyncio.sleep，等待期间不占用线程，避免阻塞线程池。"""
        self._reset_usage()

        async def _do_call():
            call_kwargs = self._build_request_kwargs(
                messages, temperature, max_tokens, stream, tools, tool_choice
            )
            # 同步 SDK 阻塞调用放入默认线程池执行，避免阻塞事件循环
            response = await asyncio.to_thread(
                self.client.chat.completions.create, **call_kwargs
            )
            self._record_usage(response)

            if stream:
                return self._handle_stream_response(response)
            else:
                return await self._handle_response_async(
                    response, messages, temperature, max_tokens,
                    user_id=user_id, group_id=group_id, images=images,
                )

        return await self._call_with_retry_async(_do_call)

    def _handle_stream_response(self, response) -> str:
        """处理流式响应"""
        full = ""
        for chunk in response:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            if delta.content is not None:
                full += delta.content
        return full

    _MAX_TOOL_ROUNDS = 5

    async def _handle_response_async(
        self, response, messages: list[dict], temperature: float, max_tokens: int,
        user_id: str | None = None, group_id: str | None = None,
        images: list | None = None,
    ) -> str:
        """异步处理普通响应（包括工具调用）—— 工具执行放入线程池，避免阻塞事件循环"""
        # 检查响应类型，处理非标准格式
        if isinstance(response, str):
            tprint("warning", "[AI] 收到字符串响应，尝试解析...")
            try:
                response_obj = json.loads(response)
                if isinstance(response_obj, dict) and 'choices' in response_obj:
                    message = response_obj['choices'][0]['message']
                    return message.get('content', str(message))
            except Exception as e:
                tprint("debug", f"[AI] 字符串响应解析失败，回退原文: {e}")
            return response

        try:
            message = response.choices[0].message
        except AttributeError:
            if hasattr(response, 'content'):
                return response.content
            elif hasattr(response, 'text'):
                return response.text
            return str(response)

        # 检查是否有工具调用
        if hasattr(message, "tool_calls") and message.tool_calls:
            return await self._handle_tool_calls_async(
                message.tool_calls, messages, temperature, max_tokens,
                user_id=user_id, group_id=group_id, images=images,
                reasoning_content=getattr(message, "reasoning_content", None),
            )

        return message.content or ""

    async def _handle_tool_calls_async(
        self, tool_calls, messages: list[dict], temperature: float, max_tokens: int,
        user_id: str | None = None, group_id: str | None = None,
        images: list | None = None, _tool_round: int = 0,
        reasoning_content: str | None = None,
    ) -> str:
        """异步处理工具调用 —— 支持多轮，handler 在线程池执行"""
        work_messages = list(messages)
        # 一轮可能有多个工具调用：先回一条携带全部 tool_calls 的 assistant 消息，再追加各工具结果
        payload_calls = [
            {
                "id": tool_call.id,
                "type": "function",
                "function": {
                    "name": tool_call.function.name,
                    "arguments": tool_call.function.arguments,
                },
            }
            for tool_call in tool_calls
        ]
        assistant_message = {"role": "assistant", "content": "", "tool_calls": payload_calls}
        # 思考模式（如 DeepSeek）要求把上一轮 reasoning_content 原样回传，缺该字段会直接 400
        if reasoning_content is not None:
            assistant_message["reasoning_content"] = reasoning_content
        work_messages.append(assistant_message)

        for tool_call in tool_calls:
            fn_name = tool_call.function.name
            try:
                fn_args = json.loads(tool_call.function.arguments or "{}")
            except json.JSONDecodeError:
                result = f"工具参数不是有效 JSON: {tool_call.function.arguments}"
            else:
                handler = self.tool_handlers.get(fn_name)
                if handler:
                    call_args = dict(fn_args)
                    handler_params = inspect.signature(handler).parameters
                    if "user_id" in handler_params and user_id is not None:
                        call_args["user_id"] = user_id
                    if "group_id" in handler_params and group_id is not None:
                        call_args["group_id"] = str(group_id)
                    if "images" in handler_params and images is not None:
                        call_args["images"] = images
                    if inspect.iscoroutinefunction(handler):
                        result = await handler(**call_args)
                    else:
                        result = await asyncio.to_thread(handler, **call_args)
                else:
                    result = f"未知工具: {fn_name}"
            work_messages.append({"role": "tool", "tool_call_id": tool_call.id, "content": str(result)})

        if _tool_round >= self._MAX_TOOL_ROUNDS:
            tprint("warning", f"[AI] 工具调用轮数已达上限 ({self._MAX_TOOL_ROUNDS})，停止循环")
            return await self._call_final_async(work_messages, temperature, max_tokens)

        async def _do_call():
            return await asyncio.to_thread(
                self.client.chat.completions.create,
                **self._build_request_kwargs(work_messages, temperature, max_tokens, False),
            )

        response = await self._call_with_retry_async(_do_call)
        self._record_usage(response)
        if isinstance(response, str):
            try:
                response_obj = json.loads(response)
                if isinstance(response_obj, dict) and "choices" in response_obj:
                    msg = response_obj["choices"][0]["message"]
                    if msg.get("tool_calls"):
                        return await self._handle_tool_calls_async(
                            msg["tool_calls"], work_messages, temperature, max_tokens,
                            user_id=user_id, group_id=group_id, images=images,
                            _tool_round=_tool_round + 1,
                            reasoning_content=msg.get("reasoning_content"),
                        )
                    return msg.get("content") or ""
            except Exception as e:
                tprint("debug", f"[AI] 字符串响应解析失败，回退原文: {e}")
            return response

        try:
            msg = response.choices[0].message
        except AttributeError:
            return str(response)

        if hasattr(msg, "tool_calls") and msg.tool_calls:
            return await self._handle_tool_calls_async(
                msg.tool_calls, work_messages, temperature, max_tokens,
                user_id=user_id, group_id=group_id, images=images,
                _tool_round=_tool_round + 1,
                reasoning_content=getattr(msg, "reasoning_content", None),
            )
        return msg.content or ""

    async def _call_final_async(self, work_messages: list[dict], temperature: float, max_tokens: int) -> str:
        """异步最终回退调用"""
        async def _do_call():
            return await asyncio.to_thread(
                self.client.chat.completions.create,
                model=self.model, messages=work_messages,
                temperature=temperature, max_tokens=max_tokens,
            )
        response = await self._call_with_retry_async(_do_call)
        if isinstance(response, str):
            try:
                response_obj = json.loads(response)
                if isinstance(response_obj, dict) and "choices" in response_obj:
                    return response_obj["choices"][0]["message"].get("content", str(response_obj))
            except Exception as e:
                tprint("debug", f"[AI] 字符串响应解析失败，回退原文: {e}")
            return response
        try:
            return response.choices[0].message.content
        except AttributeError:
            return str(response)


def create_client_from_provider(provider, enable_tools: bool = False, disable_thinking: bool = False) -> BaseAIClient:
    """
    从 Provider 对象或 provider 配置字典创建 AI 客户端

    Args:
        provider: Provider 对象或包含 name/api_key/base_url/model 的字典
        enable_tools: 是否启用工具
        disable_thinking: 是否禁用思考模式（DeepSeek V4 等模型）

    Returns:
        AI 客户端实例
    """
    def _field(key: str, default: str = "") -> str:
        if isinstance(provider, dict):
            return str(provider.get(key, default) or default)
        return str(getattr(provider, key, default) or default)

    return OpenAICompatibleClient(
        api_key=_field("api_key"),
        base_url=_field("base_url"),
        model=_field("model"),
        enable_tools=enable_tools,
        disable_thinking=disable_thinking
    )

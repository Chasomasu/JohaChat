"""
消息合并逻辑 — LLM 智能合并判断 + 合并文本生成
"""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher

from joha.config.logger import tprint
from .models import QueuedMessage


class LLMergeJudge:
    """LLM智能合并判断器 - 支持动态跟踪 active provider"""

    def __init__(self):
        self._client = None
        self._provider_name = None
        self._model = None
        self._enabled = False
        self._use_active = False  # 是否使用 active provider
        self._last_active_name = None  # 上次使用的 active provider 名称
        self._client_cache: dict = {}  # (provider_name, model) -> OpenAICompatibleClient 缓存
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="llm_merge")
        self._load_config()

    def _load_config(self):
        """从配置加载LLM设置"""
        try:
            from joha.config.config_manager import config

            # 读取 message_queue.llm 配置
            mq_config = config.get('message_queue', {})
            llm_config = mq_config.get('llm', {})

            if llm_config.get('enabled', False):
                raw_provider_name = llm_config.get('provider_name', 'active')

                # 支持 "active" 关键字，动态使用当前激活的 provider
                self._use_active = (raw_provider_name == "active")

                if self._use_active:
                    self._resolve_active_provider()
                else:
                    self._provider_name = raw_provider_name
                    self._build_client(raw_provider_name)

                # 只在成功获取 client 后才启用
                if self._client is not None:
                    self._enabled = True
                    return

        except Exception as e:
            tprint("warning", f"[LLMerge] 加载配置失败: {e}")

        self._enabled = False

    def _resolve_active_provider(self):
        """动态解析当前 chat active provider 并重建客户端"""
        from joha.config.config_manager import config
        active_name = config.get_active_provider_name(role="chat")
        if not active_name:
            tprint("warning", "[LLMerge] chat active_provider 未设置")
            return

        # provider 没变化则跳过
        if self._last_active_name == active_name and self._client is not None:
            return

        self._last_active_name = active_name
        self._build_client(active_name)

    def _build_client(self, provider_name: str):
        """根据 provider 名称构建客户端（使用 chat 角色配置），优先从缓存复用"""
        from joha.config.config_manager import config

        providers = config.get_llm_providers(role="chat")
        for p in providers:
            if p.get('name') == provider_name and not p.get('disabled', False):
                self._provider_name = provider_name
                self._model = p.get('model', '')
                cache_key = (provider_name, self._model)
                if cache_key in self._client_cache:
                    self._client = self._client_cache[cache_key]
                    tprint("debug", f"[LLMerge] 缓存命中: {provider_name} ({self._model})")
                    return
                from joha.ai.clients import OpenAICompatibleClient
                # DeepSeek V4 默认启用思考模式，JSON 判断任务需禁用
                is_deepseek = 'deepseek' in self._model.lower()
                self._client = OpenAICompatibleClient(
                    api_key=p.get('api_key', ''),
                    base_url=p.get('base_url', ''),
                    model=self._model,
                    enable_tools=False,
                    disable_thinking=is_deepseek
                )
                self._client_cache[cache_key] = self._client
                tprint("info", f"[LLMerge] 已加载: {self._provider_name} ({self._model})")
                return

        tprint("warning", f"[LLMerge] provider '{provider_name}' 未找到或已禁用")
        self._enabled = False

    @property
    def enabled(self) -> bool:
        return self._enabled and self._client is not None

    async def should_merge(self, messages: list[QueuedMessage]) -> tuple[bool, str]:
        """
        使用LLM判断消息是否应该合并处理

        Args:
            messages: 待判断的消息列表

        Returns:
            (是否应该合并, 原因)
        """
        if not self.enabled or len(messages) < 2:
            return len(messages) >= 2, "消息数量不足或LLM未启用"

        # 动态解析 active provider（支持运行时切换）
        if self._use_active:
            self._resolve_active_provider()
            if not self._client:
                tprint("warning", "[LLMerge] active provider 解析失败，跳过 LLM 判断")
                return self._fallback_judge(messages)

        # 构建提示词
        msg_texts = []
        for i, msg in enumerate(messages, 1):
            time_diff = ""
            if i > 1:
                diff = msg.timestamp - messages[i-2].timestamp
                time_diff = f" (间隔{diff:.0f}秒)"
            msg_texts.append(f"[{i}] 用户{msg.user_id}: {msg.message}{time_diff}")

        prompt = f"""判断以下消息是否应该合并为一次回复处理。

消息列表：
{chr(10).join(msg_texts)}

判断标准：
1. 是否是同一用户连续发送的相关内容（如分段发送的长消息）
2. 是否是围绕同一话题的讨论
3. 时间间隔是否合理（太长则不合并）
4. 合并后是否能更好理解上下文

请回复 JSON 格式：
{{"merge": true/false, "reason": "原因说明"}}"""

        # 构建候选 provider 列表：当前 provider 优先，其余按顺序
        candidates = [self._client]
        if self._use_active:
            # 获取其他可用 provider 作为备选
            self._build_fallback_clients(candidates)

        last_error = None
        for client in candidates:
            try:
                # 异步调用：重试退避使用 asyncio.sleep，不占用线程池线程
                response = await asyncio.wait_for(
                    client.call_with_context_async(
                        [{"role": "user", "content": prompt}],
                        temperature=0.1,
                        max_tokens=200,
                    ),
                    timeout=15.0
                )

                # 解析响应（鲁棒 JSON 提取）
                result = self._extract_json_from_response(response)
                if result is None:
                    tprint("warning", f"[LLMerge] JSON 解析失败，原始响应: {response[:200]}")
                    continue
                should_merge = result.get("merge", True)
                reason = result.get("reason", "LLM判断")

                tprint("info", f"[LLMerge] 判断结果: {'合并' if should_merge else '分开'} | {reason}")
                return should_merge, reason

            except (asyncio.TimeoutError, Exception) as e:
                last_error = e
                if isinstance(e, asyncio.TimeoutError):
                    tprint("warning", f"[LLMerge] {client.model} 超时(15s)，尝试下一个...")
                else:
                    tprint("warning", f"[LLMerge] {client.model} 失败: {e}，尝试下一个...")
                continue

        # 所有 provider 都失败，回退到规则判断
        if isinstance(last_error, asyncio.TimeoutError):
            tprint("warning", "[LLMerge] 所有 provider 均超时，回退到规则判断")
        else:
            tprint("warning", "[LLMerge] 所有 provider 均失败，回退到规则判断")
        return self._fallback_judge(messages)

    def _build_fallback_clients(self, candidates: list):
        """构建备选 provider 客户端列表（排除当前已使用的 provider）"""
        from joha.config.config_manager import config
        try:
            providers = config.get('chat-llm.providers', [])
            for p in providers:
                name = p.get('name', '')
                if name == self._provider_name or p.get('disabled', False):
                    continue
                if not p.get('api_key') or not p.get('base_url'):
                    continue
                try:
                    model = p.get('model', '')
                    # 复用缓存，避免每次合并判断都新建客户端导致连接池泄漏
                    cache_key = (name, model)
                    cached = self._client_cache.get(cache_key)
                    if cached is not None:
                        candidates.append(cached)
                        continue
                    from joha.ai.clients import OpenAICompatibleClient
                    is_deepseek = 'deepseek' in model.lower()
                    fallback_client = OpenAICompatibleClient(
                        api_key=p.get('api_key', ''),
                        base_url=p.get('base_url', ''),
                        model=model,
                        enable_tools=False,
                        disable_thinking=is_deepseek
                    )
                    self._client_cache[cache_key] = fallback_client
                    candidates.append(fallback_client)
                except Exception as e:
                    tprint("warning", f"[LLMerge] 备选 provider {name} 构建失败: {e}")
        except Exception as e:
            # 配置层异常比单条 provider 构建失败影响更大，缺它意味着没有备选
            tprint("error", f"[LLMerge] 读取备选 provider 配置失败: {e}")

    def _extract_json_from_response(self, response: str) -> dict | None:
        """从 LLM 响应中鲁棒地提取 JSON（支持 markdown 代码块包裹）

        处理以下情况：
        - 纯 JSON: {"merge": true, "reason": "..."}
        - markdown 代码块: ```json {"merge": true} ``` 或 ``` {"merge": true} ```
        - 含前后文本: 一些文字... {"merge": true} ...更多文字
        """
        import json
        if not response:
            return None

        response = response.strip()

        # 尝试直接解析
        try:
            return json.loads(response)
        except json.JSONDecodeError:
            pass

        # 尝试剥离 markdown 代码块
        # 处理 ```json ... ``` 或 ``` ... ``` 格式
        if response.startswith("```"):
            parts = response.split("```", 2)
            if len(parts) >= 3:
                inner = parts[1].strip()
                # 去掉可能的 "json" 前缀
                if inner.startswith("json"):
                    inner = inner[4:].strip()
                try:
                    return json.loads(inner)
                except json.JSONDecodeError:
                    pass

        # 尝试从响应中提取第一个 JSON 对象（查找 { 和匹配的 }）
        start = response.find("{")
        if start != -1:
            brace_count = 0
            for i in range(start, len(response)):
                if response[i] == "{":
                    brace_count += 1
                elif response[i] == "}":
                    brace_count -= 1
                    if brace_count == 0:
                        try:
                            return json.loads(response[start:i+1])
                        except json.JSONDecodeError:
                            break

        return None

    def _fallback_judge(self, messages: list[QueuedMessage]) -> tuple[bool, str]:
        """回退的规则判断"""
        if len(messages) < 2:
            return False, "消息数量不足"

        # 检查时间间隔
        time_span = messages[-1].timestamp - messages[0].timestamp
        if time_span > 60:  # 超过60秒不合并
            return False, f"时间间隔过长({time_span:.0f}秒)"

        # 检查用户是否相同
        users = {m.user_id for m in messages}
        if len(users) == 1:
            # 同一用户，检查内容相关性
            return True, "同一用户的连续消息"

        # 不同用户，不合并
        return False, "不同用户的消息"


def merge_messages(messages: list[str]) -> str:
    """
    智能合并多条消息

    改进：
    - 去重（完全一致跳过）
    - 相似度去重（连续高度相似消息折叠）
    - 空消息过滤
    - 全角半角归一化
    - 长文本快速比较
    """
    if not messages:
        return ""
    if len(messages) == 1:
        return messages[0]

    # 0. 全角半角归一化
    def _normalize(s: str) -> str:
        result = []
        for ch in s.strip():
            code = ord(ch)
            if 0xFF01 <= code <= 0xFF5E:
                result.append(chr(code - 0xFEE0))
            elif code == 0x3000:
                result.append(' ')
            else:
                result.append(ch)
        return ''.join(result)

    # 1. 完全去重（保持顺序）
    seen = set()
    unique = []
    for msg in messages:
        msg = _normalize(msg)
        if not msg:
            continue
        if msg not in seen:
            seen.add(msg)
            unique.append(msg)

    messages = unique
    if len(messages) <= 1:
        return messages[0] if messages else ""

    # 2. 相似度折叠：连续两条相似度 >0.85 时只保留较长的那条
    folded = [messages[0]]
    for i in range(1, len(messages)):
        prev = folded[-1]
        curr = messages[i]
        # 长文本只比较前 100 字符加速
        a = prev[:100] if len(prev) > 100 else prev
        b = curr[:100] if len(curr) > 100 else curr
        sim = SequenceMatcher(None, a, b).quick_ratio()
        if sim > 0.85:
            # 保留较长的
            if len(curr) > len(prev):
                folded[-1] = curr
        else:
            folded.append(curr)

    messages = folded
    if len(messages) <= 1:
        return messages[0] if messages else ""

    # 3. 按平均长度决定连接方式
    avg_len = sum(len(m) for m in messages) / len(messages)
    return " ".join(messages) if avg_len < 15 else "\n".join(messages)


def inject_merge_context(merged_text: str, msg_count: int, users: list) -> str:
    """
    为合并消息注入上下文物权标记
    帮助 AI 理解这是多条连续消息的合并

    格式示例：
    [合并 3 条/2 人发言]
    消息内容...
    """
    if msg_count <= 1 and len(users) <= 1:
        return merged_text
    user_dedup = len(set(users))
    if msg_count > 1 or user_dedup > 1:
        prefix = f"[上方为合并 {msg_count} 条{'/' + str(user_dedup) + '人发言' if user_dedup > 1 else '条消息'}]\n"
        return prefix + merged_text
    return merged_text

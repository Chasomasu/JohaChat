"""
回复决策模型
基于 Logit 累加 + Sigmoid 概率化 + 场景阈值判断

所有可调参数集中到 reply_decision.json（reply_config.py 热加载）
"""
import math
import re
from collections import Counter
from dataclasses import dataclass, field

from joha.decision.cooldown import CooldownManager, cooldown_manager
from joha.decision.group_state import group_state_manager
from joha.decision.reply_config import reply_cfg
from joha.managers.user_profile import user_profile_manager

# ==================== 数据模型 ====================

@dataclass
class DecisionResult:
    """决策输出结果"""
    should_reply: bool
    probability: float
    threshold: float
    intent: str
    intent_confidence: float
    action_level: str = "ignore"
    reasons: list[str] = field(default_factory=list)
    short_reply: str = ""


@dataclass
class MessageContext:
    """消息上下文 —— 决策引擎的输入数据"""
    text: str
    user_id: str
    group_id: str = ""
    is_at_bot: bool = False
    reply_to_bot: bool = False
    has_command_prefix: bool = False
    is_pure_media: bool = False
    is_private: bool = False
    group_msg_per_minute: float = 5.0
    group_msg_per_5min: float = 5.0
    active_human_conversation: bool = False
    last_msg_from_bot: bool = False
    last_bot_msg: str = ""
    contains_sensitive: bool = False
    user_rate_limited: bool = False
    intent: str = "chat"
    intent_confidence: float = 0.0
    reasons: list[str] = field(default_factory=list)


# ==================== 意图检测 ====================

STOP_WORDS = ("别回了", "不要回了", "别说了", "闭嘴", "机器人别插嘴", "别插嘴", "不用你管", "别烦我", "停一下", "安静点")

INTENT_PATTERNS = {
    "question": [
        r'[?？]', r'为什么', r'为啥', r'为何', r'怎么', r'怎样', r'如何',
        r'是什么', r'什么是', r'哪个', r'哪里', r'吗$', r'呢$', r'吧$',
        r'有没有', r'是不是', r'能不能', r'可不可以', r'谁', r'什么时候',
        r'多久', r'多少', r'怎么办', r'怎么样', r'如何做', r'好不好',
        r'行不行', r'对不对',
    ],
    "command": [
        r'^\s*[#!/]', r'^\s*(给我|帮我|请|把)', r'(计算|翻译|搜索|查一下)',
        r'(写|写个|写一个|生成|创建)', r'(设置|配置|修改|切换)',
    ],
    "emotion": [
        r'(开心|高兴|快乐|爽|棒|赞|牛|厉害|太强了)', r'(难过|伤心|痛苦|委屈|哭|泪)',
        r'(生气|愤怒|烦|郁闷|无语|草|卧槽|他妈)', r'(无聊|寂寞|孤单|累|困|饿)',
        r'(爱|喜欢|想你了|抱抱|亲亲)', r'(哈哈哈|哈哈|呵呵|嘿嘿|嘻嘻)',
        r'(加油|冲|坚持|努力|奥利给)', r'(害怕|恐怖|吓人|惊悚)',
    ],
    "continuation": [
        r'^(继续|然后呢|还有呢|展开说说|详细点|举例|细说|展开|为什么|咋说|怎么说)[？?。！!\s]*$',
        r'(继续说|接着说|讲下去|详细讲|举个例子|多说点)',
    ],
    "stop": [
        r'(别回了|不要回了|别说了|闭嘴|机器人别插嘴|别插嘴|不用你管|别烦我|停一下|安静点)',
    ],
    "thanks": [
        r'(谢谢|谢了|感谢|辛苦了|thx|thanks)',
    ],
    "praise": [
        r'(真好|厉害|牛逼|牛啊|好用|聪明|可爱|靠谱)',
    ],
    "spam": [
        r'(加我|加V|加微|加微信|扫码|领取|中奖|抽奖|红包|返利|兼职|刷单)',
        r'(点击链接|复制打开|淘宝|拼多多|京东|抖音)',  # 明显的广告/垃圾信息
    ],
}


def _match_any(text: str, patterns: list[str]) -> bool:
    """检查文本是否匹配任意正则模式（输入长度限 200 字符防 ReDoS）"""
    text_lower = text.lower().strip()[:200]
    return any(re.search(p, text_lower) for p in patterns)


def _intent_matched(text: str, intent: str) -> bool:
    """检查文本是否匹配指定意图"""
    return _match_any(text, INTENT_PATTERNS.get(intent, []))


def is_continuation_text(text: str) -> bool:
    """是否为「继续 / 展开说说」这类承接上文的短句。"""
    return bool(text) and _intent_matched(text, "continuation")


def _detect_intent(text: str) -> tuple[str, float]:
    """基于规则的意图检测

    Returns:
        (intent_name, confidence)
    """
    text_lower = text.lower().strip()
    if not text_lower:
        return "chat", 0.0

    priority = ["stop", "spam", "continuation", "command", "question", "thanks", "praise", "emotion"]
    scores = Counter()
    for intent, patterns in INTENT_PATTERNS.items():
        for p in patterns:
            if re.search(p, text_lower):
                scores[intent] += 1

    if not scores:
        return "chat", 0.3

    mult = reply_cfg.intent_pattern_multiplier
    best_intent = max(priority, key=lambda item: (scores.get(item, 0), -priority.index(item)))
    if scores.get(best_intent, 0) <= 0:
        best_intent = scores.most_common(1)[0][0]
    confidence = min(scores[best_intent] * mult, 1.0)
    return best_intent, confidence


def _is_continuation(text: str, last_bot_msg: str) -> float:
    """判断是否为延续性对话"""
    if not last_bot_msg:
        return 0.0
    last_words = set(re.findall(r'[\u4e00-\u9fff\w]{2,}', last_bot_msg.lower()))
    current_words = set(re.findall(r'[\u4e00-\u9fff\w]{2,}', text.lower()))
    if not last_words or not current_words:
        return 0.0
    overlap = len(last_words & current_words)
    return min(overlap * reply_cfg.continuation_coefficient, 1.0)


def _bot_nickname_in(text: str) -> bool:
    """检查文本中是否包含 bot 昵称"""
    text_lower = text.lower()
    return any(n.lower() in text_lower for n in reply_cfg.bot_nicknames)


def bot_names(group_id: str = "") -> set[str]:
    """机器人可能被叫到的名字：全局昵称 + 本群生效人设名。"""
    names = {str(n).strip().lower() for n in reply_cfg.bot_nicknames if str(n).strip()}
    try:
        from joha.managers.persona_manager import resolve_persona

        persona = resolve_persona(group_id or None)
        for key in ("name", "display_name"):
            value = str(persona.get(key) or "").strip().lower()
            if value:
                names.add(value)
    except Exception:  # noqa: BLE001 - 人设解析失败时只用全局昵称
        pass
    return names


def mentions_bot_name(text: str, group_id: str = "") -> bool:
    """逐行判断是否以机器人名字开头，忽略「用户123:」「[合并标记]」前缀。

    只认句首称呼，避免别人聊天里提到名字就被当成在叫它。
    """
    if not text:
        return False
    names = bot_names(group_id)
    for line in text.splitlines():
        line = re.sub(r"^\s*(?:用户\s*\d+\s*[:：]|\[[^\]]*\])\s*", "", line).strip().lower()
        if line and any(line.startswith(name) for name in names):
            return True
    return False


def is_addressed_to_bot(
    text: str,
    *,
    is_at_bot: bool = False,
    reply_to_bot: bool = False,
    group_id: str = "",
) -> bool:
    """这条消息是否冲着机器人来的：@、引用回复、命令前缀，或句首叫名字。"""
    if is_at_bot or reply_to_bot:
        return True
    text = (text or "").strip()
    if not text:
        return False
    if text[0] in "/!#":
        return True
    return mentions_bot_name(text, group_id)


def _topic_relevance(text: str, group_id: str) -> float:
    """计算文本与群当前话题的相关度"""
    if not group_id:
        return 0.0
    state = group_state_manager.get(group_id)
    top_topics = state.get_top_topics(20)
    if not top_topics:
        return 0.0
    text_lower = text.lower()
    matched = sum(1 for topic, _ in top_topics if topic in text_lower)
    return min(matched * reply_cfg.topic_relevance_coefficient, 1.0)


# ==================== 评分函数 ====================

def _weight(key: str, default: float = 0.0) -> float:
    """获取决策权重"""
    return reply_cfg.weights.get(key, default)


def _compute_spam_score(text: str) -> float:
    """计算文本的垃圾/低质量分数"""
    if not text:
        return 0.0
    sd = reply_cfg.spam_detection
    score = 0.0
    char_diversity = len(set(text)) / max(len(text), 1)
    if char_diversity < sd["low_char_diversity_threshold"]:
        score += sd["low_char_diversity_score"]
    elif char_diversity < sd["med_char_diversity_threshold"]:
        score += sd["med_char_diversity_score"]
    if re.search(r'(.)\1{4,}', text):
        score += sd["repeat_detect_score"]
    if len(text) <= 3 and re.match(r'^[啊哦嗯哼6\.\s]+$', text):
        score += sd["nonsense_score"]
    if re.match(r'^[\d\.\n\s,，!！?？]+$', text):
        score += sd["punctuation_only_score"]
    return min(score, 1.0)


def _group_dynamic_score(ctx: MessageContext) -> float:
    """计算群动态评分"""
    gd = reply_cfg.group_dynamic
    score = 0.0
    mpm = ctx.group_msg_per_minute
    if mpm > gd["very_busy_mpm"]:
        score += gd["very_busy_score"]
    elif mpm > gd["busy_mpm"]:
        score += gd["busy_score"]
    elif mpm < gd["dead_mpm"]:
        score += gd["dead_score"]
    elif mpm < gd["quiet_mpm"]:
        score += gd["quiet_score"]

    if ctx.active_human_conversation:
        score += gd["active_human_score"]
    return score


# ==================== 决策核心 ====================

__all__ = [
    "DecisionResult", "MessageContext",
    "compute_reply_prob", "_get_threshold", "_get_action_level", "_get_short_reply",
    "evaluate_reply", "should_reply", "build_context",
    "bot_names", "mentions_bot_name", "is_addressed_to_bot", "is_continuation_text",
]


def _add_reason(ctx: MessageContext, name: str, value: float):
    ctx.reasons.append(f"{name}:{value:+.2f}")


def compute_reply_prob(ctx: MessageContext, cooldown: CooldownManager = cooldown_manager) -> float:
    """计算回复概率（Logit 累加 + Sigmoid 归一化）"""
    ctx.reasons.clear()
    if ctx.contains_sensitive:
        ctx.intent = "blocked"
        ctx.intent_confidence = 1.0
        _add_reason(ctx, "sensitive_block", -99.0)
        return 0.0

    profile = user_profile_manager.get(ctx.user_id)
    if profile.is_blocked:
        ctx.intent = "blocked"
        ctx.intent_confidence = 1.0
        _add_reason(ctx, "user_blocked", -99.0)
        return 0.0

    if any(word in ctx.text for word in STOP_WORDS):
        ctx.intent = "stop"
        ctx.intent_confidence = 1.0
        _add_reason(ctx, "stop_words", -99.0)
        return 0.0

    ctx.intent, ctx.intent_confidence = _detect_intent(ctx.text)
    _add_reason(ctx, f"intent_{ctx.intent}", ctx.intent_confidence)

    sd = reply_cfg.spam_detection
    if ctx.intent == "spam" and ctx.intent_confidence > sd["block_intent_confidence"]:
        _add_reason(ctx, "spam_intent_block", -99.0)
        return 0.0

    logit = 0.0

    if ctx.is_private:
        private_weight = _weight("private", 1.5)
        logit += private_weight
        _add_reason(ctx, "private", private_weight)
    if ctx.is_at_bot:
        weight = _weight("at_bot")
        logit += weight
        _add_reason(ctx, "at_bot", weight)
    if ctx.reply_to_bot:
        weight = _weight("reply_to_bot")
        logit += weight
        _add_reason(ctx, "reply_to_bot", weight)
    if ctx.has_command_prefix:
        weight = _weight("command")
        logit += weight
        _add_reason(ctx, "command_prefix", weight)
    if _bot_nickname_in(ctx.text):
        weight = _weight("nickname")
        logit += weight
        _add_reason(ctx, "nickname", weight)

    if ctx.is_pure_media:
        weight = _weight("media_penalty")
        logit += weight
        _add_reason(ctx, "pure_media", weight)

    if ctx.intent == "question":
        weight = _weight("question") * ctx.intent_confidence
        logit += weight
        _add_reason(ctx, "question", weight)
    elif ctx.intent == "command":
        weight = _weight("command") * ctx.intent_confidence
        logit += weight
        _add_reason(ctx, "command", weight)
    elif ctx.intent == "emotion":
        weight = _weight("emotion") * ctx.intent_confidence
        logit += weight
        _add_reason(ctx, "emotion", weight)
    elif ctx.intent == "continuation":
        weight = (_weight("continuation") + reply_cfg.threshold_adjustments.get("continuation_extra_weight", 0.8)) * max(ctx.intent_confidence, 0.6)
        logit += weight
        _add_reason(ctx, "continuation_intent", weight)
    elif ctx.intent in {"thanks", "praise"}:
        weight = reply_cfg.threshold_adjustments.get("social_intent_weight", 0.6) * max(ctx.intent_confidence, 0.6)
        logit += weight
        _add_reason(ctx, ctx.intent, weight)
    elif ctx.intent == "programming":
        extra = reply_cfg.threshold_adjustments.get("programming_extra_weight", 1.2)
        weight = _weight("question") * ctx.intent_confidence * extra
        logit += weight
        _add_reason(ctx, "programming", weight)

    spam_score = _compute_spam_score(ctx.text)
    if spam_score > sd["trigger_score"]:
        weight = _weight("spam_penalty") * spam_score
        logit += weight
        _add_reason(ctx, "spam_score", weight)

    topic_weight = _weight("topic_relevance") * _topic_relevance(ctx.text, ctx.group_id)
    if topic_weight:
        logit += topic_weight
        _add_reason(ctx, "topic_relevance", topic_weight)

    continuation_weight = _weight("continuation") * _is_continuation(ctx.text, ctx.last_bot_msg)
    if continuation_weight:
        logit += continuation_weight
        _add_reason(ctx, "last_reply_overlap", continuation_weight)

    lb = reply_cfg.length_bonuses
    n = len(ctx.text)
    if n < lb["too_short_max"]:
        logit += lb["too_short_score"]
        _add_reason(ctx, "too_short", lb["too_short_score"])
    elif n <= lb["good_short_max"]:
        logit += lb["good_short_score"]
        _add_reason(ctx, "good_length", lb["good_short_score"])
    elif n > lb["too_long_min"]:
        logit += lb["too_long_score"]
        _add_reason(ctx, "too_long", lb["too_long_score"])

    if ctx.last_msg_from_bot:
        weight = _weight("last_from_bot")
        logit += weight
        _add_reason(ctx, "last_from_bot", weight)
    if ctx.active_human_conversation:
        weight = _weight("active_human")
        logit += weight
        _add_reason(ctx, "active_human", weight)

    group_weight = _group_dynamic_score(ctx)
    if group_weight:
        logit += group_weight
        _add_reason(ctx, "group_dynamic", group_weight)

    profile_weight = profile.score()
    if profile_weight:
        logit += profile_weight
        _add_reason(ctx, "user_profile", profile_weight)

    cooldown_weight = cooldown.get_cooldown_penalty(ctx.group_id, ctx.user_id)
    if cooldown_weight:
        logit += cooldown_weight
        _add_reason(ctx, "cooldown", cooldown_weight)
    if ctx.user_rate_limited:
        logit += lb["rate_limit_score"]
        _add_reason(ctx, "user_rate_limited", lb["rate_limit_score"])

    _add_reason(ctx, "logit", logit)
    return 1.0 / (1.0 + math.exp(-logit))


def _get_threshold(ctx: MessageContext) -> float:
    """根据场景获取决策阈值"""
    th = reply_cfg.thresholds
    if ctx.is_private:
        base = th["private"]
    else:
        mpm = ctx.group_msg_per_minute
        if mpm > reply_cfg.busy_threshold_mpm:
            base = th["busy"]
        elif mpm < reply_cfg.quiet_threshold_mpm:
            base = th["quiet"]
        else:
            base = th["group"]

    ta = reply_cfg.threshold_adjustments

    if ctx.intent == "question":
        base += ta["question_delta"]
    elif ctx.intent == "spam":
        base += ta["spam_delta"]
    elif ctx.intent == "programming":
        base += ta["programming_delta"]

    return max(th.get("min", 0.15), min(th.get("max", 0.85), base))


def _get_action_level(prob: float, threshold: float, intent: str, ctx: MessageContext) -> str:
    """确定动作级别"""
    if intent in {"stop", "blocked", "spam"} and prob <= 0:
        return "silent"
    if prob >= max(0.85, threshold + 0.2) or ctx.is_private:
        return "llm"
    if prob >= threshold:
        if intent in {"thanks", "praise"}:
            return "short"
        return "llm"
    if intent in {"question", "continuation"} and prob >= threshold - 0.12 and not ctx.active_human_conversation:
        return "confirm"
    return "ignore"


def _get_short_reply(intent: str, action_level: str) -> str:
    """获取简短回复"""
    if action_level == "short":
        if intent == "thanks":
            return "不客气～"
        if intent == "praise":
            return "嘿嘿，谢谢夸奖"
    if action_level == "confirm":
        return "是在问我嘛？@我一下我就认真看～"
    return ""


def evaluate_reply(ctx: MessageContext, cooldown: CooldownManager = cooldown_manager,
                   record: bool = True) -> DecisionResult:
    """评估回复决策（完整流水线）"""
    prob = compute_reply_prob(ctx, cooldown)
    threshold = _get_threshold(ctx)
    action_level = _get_action_level(prob, threshold, ctx.intent, ctx)
    decision = action_level in {"llm", "short", "confirm"}
    if decision and record:
        cooldown.record_reply(ctx.group_id, ctx.user_id)
    return DecisionResult(
        should_reply=decision,
        probability=prob,
        threshold=threshold,
        intent=ctx.intent,
        intent_confidence=ctx.intent_confidence,
        action_level=action_level,
        reasons=list(ctx.reasons),
        short_reply=_get_short_reply(ctx.intent, action_level),
    )


def should_reply(ctx: MessageContext, cooldown: CooldownManager = cooldown_manager) -> bool:
    """快捷判断是否应该回复"""
    return evaluate_reply(ctx, cooldown).should_reply


def build_context(
    text: str,
    user_id: str,
    group_id: str = "",
    is_at_bot: bool = False,
    reply_to_bot: bool = False,
    is_pure_media: bool = False,
    **kwargs
) -> MessageContext:
    """构建消息上下文"""
    ctx = MessageContext(
        text=text,
        user_id=user_id,
        group_id=group_id,
        is_at_bot=is_at_bot,
        reply_to_bot=reply_to_bot,
        is_pure_media=is_pure_media,
        **kwargs
    )
    if group_id:
        try:
            state = group_state_manager.get(group_id)
            ctx.group_msg_per_minute = state.msg_per_minute
            ctx.group_msg_per_5min = state.msg_per_5min
            ctx.active_human_conversation = state.is_active_conversation
            ctx.last_msg_from_bot = state.last_msg_from_bot
            ctx.last_bot_msg = state.last_bot_msg
        except Exception as exc:
            ctx.reasons.append(f"group_state_error:{exc.__class__.__name__}")
    return ctx

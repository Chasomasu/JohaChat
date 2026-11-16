"""
群分析工具 —— 群词云 + 群总结
从群历史消息中提取数据，生成词云图片或 AI 群总结
"""
import json
import logging
import os
import re
from collections import Counter
from datetime import datetime
from typing import Any

from joha.config.paths import (
    CONVERSATIONS_DIR,
    HISTORY_DIR,
    SCREENSHOTS_DIR,
    USERS_DIR,
)
from joha.tools.base import ToolResult

logger = logging.getLogger(__name__)

# 分析类工具的最小样本量
MIN_MESSAGES = 5

# ─── 中文停用词 ───
STOPWORDS = set("""
的 了 在 是 我 有 和 就 不 人 都 一 一个 上 也 很 到 说 要 去 你 会
着 没有 看 好 自己 这 那 她 他 它 们 什么 怎么 吗 呢 吧 啊 嗯 哦 啦
哈 呀 嘛 哎 唉 哇 嗨 嘻 呃 喂 嘿 噢 嗯嗯 哈哈 嘿嘿 哈哈 哦哦
可以 没 所以 因为 如果 但是 而且 或者 虽然 这个 那个 这些 那些
这样 那样 这里 那里 现在 以后 之前 然后 还是 其实 可能 应该 已经
一下 一些 一样 一般 比较 非常 真的 还有 还是 只是 不过 大家
对 对对 不是 被 把 从 跟 给 向 让 用 为 以 将
吧 啊 哦 嗯 呃 呀 哇 嘛 哎 唉 喂 嘿 噢
emmm hhh xswl yyds awsl nb dd 哈哈哈 呜呜 嗷嗷 哦哦 ok
之类的 之类的 之类的 这样的 那样的 什么的 是吧 对吧 怎么样 好吧
""".split())


# ─── 消息源读取 ───
# 群消息存在三处，按可信度从高到低合并：
#   1. conversations/group_<群号>.json  —— 群维度完整对话流（group_conversation 写入，500 条上限）
#   2. users/<用户>/history_learn.json  —— 按用户存的本人发言（history_manager 写入，2000 条上限）
#   3. history/user_*.json              —— 迁移前的旧文件，仅作兼容
_MERGE_HEAD_RE = re.compile(r"\[上方为合并[^\]]*\]\s*")
_AUTHOR_LINE_RE = re.compile(r"^用户(\d+)[:：]\s?(.*)$")
_DEDUP_WINDOW_SECONDS = 10


def _read_json(path: str) -> Any:
    """容错读取 JSON（旧文件可能是 gb18030），失败返回 None"""
    for encoding in ("utf-8", "gb18030"):
        try:
            with open(path, encoding=encoding) as f:
                return json.load(f)
        except UnicodeDecodeError:
            continue
        except (OSError, json.JSONDecodeError):
            return None
    return None


def _safe_id(value: Any) -> str:
    return str(value).replace("/", "_").replace("\\", "_")


def _parse_timestamp(raw: Any) -> datetime | None:
    if not raw:
        return None
    text = str(raw)
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _sort_key(record: dict[str, Any]) -> str:
    parsed = _parse_timestamp(record.get("timestamp"))
    return parsed.strftime("%Y-%m-%d %H:%M:%S") if parsed else ""


def _expand_merged(
    uid: str, timestamp: str, text: str, role: str
) -> list[dict[str, Any]]:
    """
    展开「合并消息」块，恢复每条消息的真实发言人。

    格式（见 message_queue.inject_merge_context）：
        [上方为合并 3 条/2人发言]
        用户123: 第一条
        用户456: 第二条
    单人单条合并没有发言人前缀，整体作为一条保留。
    另外 history_learn 是按行落盘的（原文本被换行拆散），
    所以「用户123: xxx」这样的单行也要还原成「发言人 + 内容」。
    """
    text = (text or "").strip()
    if not text:
        return []

    def _record(author: str, content: str) -> dict[str, Any]:
        return {"timestamp": timestamp, "user_id": author, "role": role, "message": content}

    if not _MERGE_HEAD_RE.search(text):
        authored = _AUTHOR_LINE_RE.match(text)
        if authored:
            return [_record(authored.group(1), authored.group(2).strip())]
        return [_record(uid, text)]

    lines = [line.strip() for line in _MERGE_HEAD_RE.sub("", text, count=1).splitlines() if line.strip()]
    if not lines:
        return []
    if not any(_AUTHOR_LINE_RE.match(line) for line in lines):
        return [_record(uid, "\n".join(lines))]

    expanded: list[dict[str, Any]] = []
    for line in lines:
        matched = _AUTHOR_LINE_RE.match(line)
        if matched:
            expanded.append(_record(matched.group(1), matched.group(2).strip()))
        elif expanded:
            # 多行消息的后续行，归到上一条
            expanded[-1]["message"] = f"{expanded[-1]['message']}\n{line}".strip()
        else:
            expanded.append(_record(uid, line))
    return [item for item in expanded if item["message"]]


def _load_group_conversation(group_id: str, conv_dir: str) -> list[dict[str, Any]]:
    """读取群对话流文件（命名约定见 managers/group_conversation.py）"""
    path = os.path.join(conv_dir, f"group_{_safe_id(group_id)}.json")
    data = _read_json(path)
    if not isinstance(data, dict):
        return []
    return _records_from(data.get("messages", []), "", group_id, "")


def _records_from(
    records: Any, owner_id: str, group_id: str, default_role: str
) -> list[dict[str, Any]]:
    """把原始记录列表转成统一的消息结构（自动展开合并块）"""
    if not isinstance(records, list):
        return []
    result: list[dict[str, Any]] = []
    for item in records:
        if not isinstance(item, dict):
            continue
        text = str(item.get("message") or "")
        if not text.strip():
            continue
        uid = str(item.get("user_id") or owner_id or "unknown")
        role = "assistant" if item.get("role") == "assistant" else (default_role or "user")
        result.extend(_expand_merged(uid, str(item.get("timestamp") or ""), text, role))
    return result


def _load_user_histories(group_id: str, users_dir: str) -> list[dict[str, Any]]:
    """扫描 users/<用户>/history_learn.json，取该群消息（每条属于文件主人）"""
    if not os.path.isdir(users_dir):
        return []
    result: list[dict[str, Any]] = []
    for name in os.listdir(users_dir):
        path = os.path.join(users_dir, name, "history_learn.json")
        if not os.path.isfile(path):
            continue
        data = _read_json(path)
        if not isinstance(data, dict):
            continue
        groups = data.get("groups")
        if not isinstance(groups, dict) or group_id not in groups:
            continue
        group_data = groups[group_id]
        records = group_data.get("messages", []) if isinstance(group_data, dict) else group_data
        result.extend(_records_from(records, str(data.get("user_id") or name), group_id, "user"))
    return result


def _load_legacy_histories(group_id: str, history_dir: str) -> list[dict[str, Any]]:
    """兼容迁移前的 history/user_*.json"""
    if not os.path.isdir(history_dir):
        return []
    result: list[dict[str, Any]] = []
    for name in os.listdir(history_dir):
        if not name.startswith("user_") or not name.endswith(".json"):
            continue
        data = _read_json(os.path.join(history_dir, name))
        if not isinstance(data, dict):
            continue
        groups = data.get("groups")
        if not isinstance(groups, dict) or group_id not in groups:
            continue
        group_data = groups[group_id]
        records = group_data.get("messages", []) if isinstance(group_data, dict) else group_data
        owner = str(data.get("user_id") or name[len("user_"):-len(".json")])
        result.extend(_records_from(records, owner, group_id, "user"))
    return result


def _dedupe(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    跨数据源去重：同一条消息会被 conversations 与 history_learn 同时记录，
    同一用户、同一内容且时间相近（±10 秒）视为重复。
    """
    seen: dict[tuple[str, str], list[datetime]] = {}
    result: list[dict[str, Any]] = []
    for record in messages:
        key = (record["user_id"], record["message"])
        stamps = seen.setdefault(key, [])
        parsed = _parse_timestamp(record.get("timestamp"))
        if parsed is None:
            if stamps:
                continue
        elif any(abs((parsed - prev).total_seconds()) <= _DEDUP_WINDOW_SECONDS for prev in stamps):
            continue
        if parsed is not None:
            stamps.append(parsed)
        result.append(record)
    return result


def collect_group_messages(
    group_id: str,
    limit: int = 0,
    include_bot: bool = False,
    conv_dir: str = "",
    users_dir: str = "",
    legacy_dir: str = "",
) -> list[dict[str, Any]]:
    """
    收集指定群的消息（多数据源合并 + 去重 + 展开合并块）

    Args:
        group_id: 群号
        limit: 最大消息数，0 表示不限制（按时间取最近的 N 条）
        include_bot: 是否包含机器人自己的回复
        conv_dir/users_dir/legacy_dir: 数据目录覆盖，便于测试

    Returns:
        消息列表，每条包含 timestamp, user_id, role, message
    """
    gid = str(group_id)
    messages: list[dict[str, Any]] = []
    messages.extend(_load_group_conversation(gid, conv_dir or CONVERSATIONS_DIR))
    messages.extend(_load_user_histories(gid, users_dir or USERS_DIR))
    messages.extend(_load_legacy_histories(gid, legacy_dir or HISTORY_DIR))

    messages = _dedupe(messages)
    if not include_bot:
        messages = [m for m in messages if m.get("role") != "assistant"]
    messages.sort(key=_sort_key)

    if limit > 0:
        messages = messages[-limit:]
    return messages


def _find_cjk_font() -> str | None:
    """查找系统中可用的中文字体"""
    candidates = [
        # Windows
        r"C:\Windows\Fonts\msyh.ttc",
        r"C:\Windows\Fonts\msyhbd.ttc",
        r"C:\Windows\Fonts\simhei.ttf",
        r"C:\Windows\Fonts\simsun.ttc",
        # Linux
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
        # macOS
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Light.ttc",
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return None


def _segment_text(messages: list[dict[str, Any]]) -> str:
    """用 jieba 分词并过滤停用词，返回空格分隔的词语字符串"""
    try:
        import jieba
    except ImportError as e:
        raise RuntimeError("缺少 jieba 库，请运行: pip install jieba") from e

    # 拼接所有消息文本
    raw_text = " ".join(m["message"] for m in messages)

    # 过滤掉明显的非内容标记
    raw_text = re.sub(r"\[上方为合并.*?\]", "", raw_text)
    raw_text = re.sub(r"\[表情:[^\]]*\]", "", raw_text)
    raw_text = re.sub(r"https?://\S+", "", raw_text)
    raw_text = re.sub(r"@\d+", "", raw_text)
    raw_text = re.sub(r"\[图片\]|\[语音\]|\[视频\]|\[文件\]", "", raw_text)

    words = jieba.cut(raw_text)
    filtered = [
        w.strip()
        for w in words
        if len(w.strip()) >= 2
        and w.strip() not in STOPWORDS
        and not w.strip().isdigit()
        and not all(c in ".,!?;:，。！？；：、…~～" for c in w.strip())
    ]
    return " ".join(filtered)


def generate_wordcloud_image(
    messages: list[dict[str, Any]],
    group_id: str,
    max_words: int = 150,
) -> tuple[str | None, str]:
    """
    生成群词云图片

    Args:
        messages: 消息列表
        group_id: 群号
        max_words: 词云最大词数

    Returns:
        (图片路径, 错误信息) —— 成功时错误信息为空，失败时图片路径为 None
    """
    if len(messages) < MIN_MESSAGES:
        return None, _too_few_message(len(messages))

    try:
        from wordcloud import WordCloud
    except ImportError:
        return None, "缺少 wordcloud 库，请运行: pip install wordcloud matplotlib"

    font_path = _find_cjk_font()
    if not font_path:
        return None, "未找到中文字体，请安装中文字体后重试"

    try:
        text = _segment_text(messages)
        if not text.strip():
            return None, "分词后没有有效内容，可能是消息太短或全是表情"

        word_freq = Counter(text.split())
        top_words = word_freq.most_common(20)
        top_words_str = "、".join(f"{w}({c})" for w, c in top_words[:10])

        wc = WordCloud(
            font_path=font_path,
            width=1200,
            height=800,
            max_words=max_words,
            background_color="white",
            colormap="viridis",
            max_font_size=120,
            min_font_size=14,
            random_state=42,
            collocations=False,
        )
        wc.generate(text)

        os.makedirs(SCREENSHOTS_DIR, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_path = os.path.join(SCREENSHOTS_DIR, f"wordcloud_{group_id}_{ts}.png")
        wc.to_file(output_path)

        return output_path, top_words_str

    except Exception as e:
        logger.error(f"词云生成失败: {e}", exc_info=True)
        return None, f"词云生成失败: {e}"


def build_group_summary(messages: list[dict[str, Any]], group_id: str) -> str | None:
    """
    使用 AI 生成群聊总结

    Args:
        messages: 消息列表
        group_id: 群号

    Returns:
        总结文本，失败返回 None
    """
    if len(messages) < MIN_MESSAGES:
        return None

    # 构建消息摘要
    lines = []
    user_msg_count: dict[str, int] = {}
    for m in messages:
        uid = m["user_id"]
        ts = m.get("timestamp", "")
        msg = m["message"]
        # 截断过长消息
        if len(msg) > 100:
            msg = msg[:100] + "..."
        if m.get("role") == "assistant" or uid == "bot":
            lines.append(f"[{ts}] 马苏(Bot): {msg}")
            continue
        user_msg_count[uid] = user_msg_count.get(uid, 0) + 1
        lines.append(f"[{ts}] 用户{uid}: {msg}")

    chat_log = "\n".join(lines)

    # 活跃用户统计
    top_users = sorted(user_msg_count.items(), key=lambda x: x[1], reverse=True)[:5]
    active_users_str = "、".join(f"用户{uid}({count}条)" for uid, count in top_users)

    prompt = f"""请根据以下群聊记录，生成一份简洁的群聊总结。

群号：{group_id}
消息总数：{len(messages)} 条
最活跃用户：{active_users_str}

聊天记录：
{chat_log[:4000]}

请按照以下格式总结（直接输出，不要加前缀）：

📌 今日话题：列出聊到的主要话题（2-4 个）
🔥 活跃成员：最活跃的几位用户
😊 整体氛围：用一句话描述群聊氛围
💡 精彩瞬间：如果有有趣的对话或亮点，简要提及

要求：
- 使用简洁自然的中文
- 保持轻松的语气
- 控制在 200 字以内
- 如果记录太少或内容空泛，就如实说明"""

    try:
        from joha.ai.generator import generator
        messages_for_ai = [{"role": "user", "content": prompt}]
        response = generator.chat_sync(
            messages=messages_for_ai,
            temperature=0.7,
            max_tokens=500,
        )
        return response.strip() if response else None
    except Exception as e:
        logger.error(f"AI 群总结生成失败: {e}", exc_info=True)
        return None


# ─── 编排入口（tool.py 只做路由，业务判断在此） ───

def _parse_limit(args: str, default: int) -> int:
    raw = (args or "").strip()
    if not raw:
        return default
    first = raw.split()[0]
    if first.isdigit():
        return max(0, int(first))
    return default


def _too_few_message(available: int, requested: int = 0) -> str:
    """区分两种不足：群里本来就没几条 vs 调用方要的条数太小"""
    if available >= MIN_MESSAGES and 0 < requested < MIN_MESSAGES:
        return f"指定的条数太少（至少 {MIN_MESSAGES} 条），不填条数则自动取最近的若干条~"
    return f"消息太少（至少需要 {MIN_MESSAGES} 条），多聊聊天再来吧~"


def _collect_for_analysis(group_id: str, limit: int) -> tuple[list[dict[str, Any]], str]:
    """
    收集该群消息并按 limit 截断

    Returns:
        (消息列表, 错误提示)；出错时消息列表为空
    """
    messages = collect_group_messages(group_id, limit=0)
    if len(messages) < MIN_MESSAGES:
        return [], _too_few_message(len(messages))
    if 0 < limit < MIN_MESSAGES:
        return [], _too_few_message(len(messages), limit)
    return (messages[-limit:] if limit > 0 else messages), ""


def run_wordcloud(args: str = "", group_id: str = None, limit: int = None) -> "ToolResult":
    """生成群词云图片。可选参数：消息条数上限，0 表示不限制。"""
    from joha.tools.base import ToolResult

    if not group_id:
        return ToolResult(False, "❌ 群词云只能在群聊中使用", error_code="FORBIDDEN")

    # LLM 路径通过 limit 关键字传参，命令路径通过 args 文本传参
    if limit is None:
        limit = _parse_limit(args, default=0)
    messages, error = _collect_for_analysis(str(group_id), limit)
    if error:
        return ToolResult(False, f"❌ {error}", error_code="GENERATION_FAILED")

    img_path, info = generate_wordcloud_image(messages, str(group_id))

    if img_path:
        return ToolResult(True, f"☁ 本群词云（{len(messages)}条消息）\n📊 高频词：{info}\n📁 {img_path}", artifacts=[img_path])
    return ToolResult(False, f"❌ {info}", error_code="GENERATION_FAILED")


def run_group_summary(args: str = "", group_id: str = None, limit: int = None) -> "ToolResult":
    """AI 生成群聊总结。可选参数：消息条数上限，默认 200。"""
    from joha.tools.base import ToolResult

    if not group_id:
        return ToolResult(False, "❌ 群总结只能在群聊中使用", error_code="FORBIDDEN")

    if limit is None:
        limit = _parse_limit(args, default=200)
    messages, error = _collect_for_analysis(str(group_id), limit)
    if error:
        return ToolResult(False, error, error_code="BAD_ARGS")

    summary = build_group_summary(messages, str(group_id))
    if summary:
        # 同步写入群长期记忆，供后续对话作为上下文使用
        try:
            from joha.managers.group_memory import group_memory_manager
            group_memory_manager.update_summary(str(group_id), summary)
        except Exception as e:
            logger.debug(f"群记忆摘要写入失败: {e}")
        return ToolResult(True, f"📝 群聊总结（近{len(messages)}条消息）\n━━━━━━━━━━━━━━\n{summary}")
    return ToolResult(False, "❌ 群总结生成失败，请稍后再试", error_code="INTERNAL_ERROR")


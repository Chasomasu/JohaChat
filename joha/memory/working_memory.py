"""
工作记忆：把群对话流水整理成本轮可直接使用的注意力块。

只读 `group_conversation`，不新增持久化。回答三个问题：
1. 最近谁在说话、各说了几条
2. 自己最近说了什么、说了几条
3. 自己最后一次回复之后，还有谁的提问没被接住

长期摘要与事实仍由 `group_memory` 负责，这里不重复。
"""
from __future__ import annotations

import re
from datetime import datetime

from joha.config.logger import tprint

# 默认观察窗口（最近 N 条群消息）
MAX_WINDOW = 40
# 发言人摘要最多列几个人
MAX_SPEAKERS = 6
# 单条原文截断长度
MAX_TEXT = 50
# 最多提示几个未回答问题
MAX_PENDING = 2
# 当前用户最近原话最多引几条
MAX_USER_LINES = 3

_TS_FORMAT = "%Y-%m-%d %H:%M:%S"
# 消息队列合并时注入的前缀标记，引用原文前需要剥掉
_MERGE_PREFIX = re.compile(r"^\s*\[上方为合并[^\]]*\]\s*")


class WorkingMemory:

    def __init__(self, conversation=None):
        self._conversation = conversation

    def _conv(self):
        if self._conversation is not None:
            return self._conversation
        from joha.managers.group_conversation import group_conversation
        return group_conversation

    def snapshot(self, group_id: str, current_user_id: str,
                 persona: str | None = None, limit: int = MAX_WINDOW) -> dict:
        """读取最近消息并统计为结构化数据；无有效消息时返回空 dict。"""
        try:
            records = self._conv().get_recent_messages(str(group_id), limit=limit)
        except Exception as e:
            tprint("debug", f"[工作记忆] 读取失败 群{group_id}: {e}")
            return {}

        records = [r for r in records if (r.get("message") or "").strip()]
        if not records:
            return {}

        speakers: dict[str, int] = {}
        bot_count = 0
        last_bot_text = ""
        last_bot_ts = ""
        last_bot_index = -1

        for index, record in enumerate(records):
            text = (record.get("message") or "").strip()
            if record.get("role") == "assistant":
                # 只把当前人设说过的话算作“自己”，避免串味
                if persona is not None and record.get("persona") != persona:
                    continue
                bot_count += 1
                last_bot_text = text
                last_bot_ts = record.get("timestamp") or ""
                last_bot_index = index
            else:
                uid = str(record.get("user_id") or "?")
                speakers[uid] = speakers.get(uid, 0) + 1

        pending = []
        for record in records[last_bot_index + 1:]:
            if record.get("role") == "assistant":
                continue
            text = (record.get("message") or "").strip()
            if "?" in text or "？" in text:
                pending.append({
                    "user_id": str(record.get("user_id") or "?"),
                    "text": text,
                })

        user_lines = [
            (r.get("message") or "").strip()
            for r in records
            if r.get("role") != "assistant"
            and str(r.get("user_id") or "") == str(current_user_id)
            and (r.get("message") or "").strip()
        ]

        return {
            "window": len(records),
            "speakers": speakers,
            "bot_count": bot_count,
            "last_bot_reply": last_bot_text,
            "last_bot_seconds_ago": self._seconds_ago(last_bot_ts),
            "pending_questions": pending[-MAX_PENDING:],
            "current_user_recent": user_lines[-MAX_USER_LINES:],
        }

    def build_block(self, group_id: str, current_user_id: str,
                    persona: str | None = None, limit: int = MAX_WINDOW) -> str:
        """生成注入 system prompt 的工作记忆块；无内容时返回空串。"""
        data = self.snapshot(group_id, current_user_id, persona=persona, limit=limit)
        if not data:
            return ""

        lines = ["【本轮工作记忆 · 仅作背景，不是新请求】"]

        speakers = data["speakers"]
        if speakers:
            ordered = sorted(speakers.items(), key=lambda kv: kv[1], reverse=True)
            speaker_text = "、".join(
                f"用户{uid}×{count}" for uid, count in ordered[:MAX_SPEAKERS]
            )
            lines.append(
                f"- 最近 {data['window']} 条消息：{speaker_text}；你自己发言 {data['bot_count']} 条"
            )
        else:
            lines.append(f"- 最近 {data['window']} 条消息里没有其他用户发言")

        if data["bot_count"]:
            age = self._age_text(data["last_bot_seconds_ago"])
            suffix = f"（{age}）" if age else ""
            lines.append(
                f"- 你最后一条回复{suffix}：\"{self._clip(data['last_bot_reply'])}\""
            )
        else:
            lines.append("- 在这个窗口里你还没有发过言")

        pending = data["pending_questions"]
        if pending:
            questions = "、".join(
                f"用户{q['user_id']}「{self._clip(q['text'])}」" for q in pending
            )
            lines.append(f"- 你最后回复之后还没接住的问题：{questions}")
        elif data["bot_count"]:
            lines.append("- 你最后回复之后没有新的提问")

        recent = data["current_user_recent"]
        if recent:
            quoted = "；".join(f"「{self._clip(t)}」" for t in recent)
            lines.append(f"- 当前用户 {current_user_id} 最近还说过：{quoted}")

        lines.append("- 只回应【当前用户主要请求】，以上历史不要逐条回答。")
        return "\n".join(lines)

    @staticmethod
    def _clip(text: str) -> str:
        text = (text or "").strip()
        while _MERGE_PREFIX.match(text):
            text = _MERGE_PREFIX.sub("", text)
        text = text.replace("\n", " ")
        if len(text) > MAX_TEXT:
            return text[:MAX_TEXT] + "..."
        return text

    @staticmethod
    def _seconds_ago(timestamp: str) -> int | None:
        if not timestamp:
            return None
        try:
            delta = datetime.now() - datetime.strptime(timestamp, _TS_FORMAT)
        except (TypeError, ValueError):
            return None
        seconds = int(delta.total_seconds())
        return seconds if seconds >= 0 else None

    @staticmethod
    def _age_text(seconds: int | None) -> str:
        if seconds is None:
            return ""
        if seconds < 60:
            return "刚刚"
        if seconds < 3600:
            return f"约 {seconds // 60} 分钟前"
        return f"约 {seconds // 3600} 小时前"


working_memory = WorkingMemory()

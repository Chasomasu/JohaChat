"""
群聊记忆管理器

维护每个群的长期记忆摘要，包括：
- 话题摘要（最近讨论的主题）
- 长期事实（群配置、用户偏好、约定等）
- 用户关系标签

不与 `group_conversation` 混用，独立文件：
  data/memory/group_{group_id}.json
"""
import json
import os
import threading
import time
from datetime import datetime

from joha.config.logger import tprint
from joha.config.paths import MEMORY_DIR
from joha.utils.fileio import atomic_write_json

MAX_FACTS = 50
CACHE_TTL = 120
# 记忆刷新节流：同一群两轮刷新之间的最小间隔（秒）
REFRESH_INTERVAL = 1800
# 参与刷新所需的最少消息条数
REFRESH_MIN_MESSAGES = 8
# 每次刷新提交给模型的消息条数上限
REFRESH_MAX_MESSAGES = 80


class GroupMemory:

    def __init__(self, group_id: str):
        self.group_id = str(group_id)
        self._path = os.path.join(MEMORY_DIR, f"group_{self.group_id}.json")
        self._lock = threading.Lock()
        self._cache: dict | None = None

    def _default(self) -> dict:
        return {
            "group_id": self.group_id,
            "summary": "",
            "topics": [],
            "facts": [],
            "updated_at": "",
            "version": 1,
        }

    def _load(self) -> dict:
        if os.path.exists(self._path):
            try:
                with open(self._path, encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                tprint("warning", f"[群记忆] 读取失败 群{self.group_id}: {e}")
        return self._default()

    def _save(self, data: dict):
        try:
            data["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            atomic_write_json(self._path, data)
            self._cache = data
        except Exception as e:
            tprint("warning", f"[群记忆] 保存失败 群{self.group_id}: {e}")

    def get(self) -> dict:
        if self._cache is None:
            self._cache = self._load()
        return self._cache

    def update_summary(self, summary: str):
        """更新群聊摘要"""
        with self._lock:
            data = self.get()
            data["summary"] = summary
            self._save(data)

    def update_topics(self, topics: list[str]):
        """更新最近话题标签"""
        with self._lock:
            data = self.get()
            data["topics"] = topics[:10]
            self._save(data)

    def add_fact(self, fact: str) -> bool:
        """添加一条长期事实（去重）"""
        with self._lock:
            data = self.get()
            facts = data.get("facts", [])
            if fact in facts:
                return False
            facts.append(fact)
            # 上限裁剪
            if len(facts) > MAX_FACTS:
                facts = facts[-MAX_FACTS:]
            data["facts"] = facts
            self._save(data)
            return True

    def remove_fact(self, fact: str) -> bool:
        """删除一条事实"""
        with self._lock:
            data = self.get()
            facts = data.get("facts", [])
            try:
                facts.remove(fact)
                data["facts"] = facts
                self._save(data)
                return True
            except ValueError:
                return False

    def reset(self):
        """清空该群记忆（摘要/话题/事实）"""
        with self._lock:
            self._save(self._default())

    def get_context_prompt(self, max_facts: int = 5) -> str:
        """生成供 LLM 上下文的记忆片段"""
        data = self.get()
        parts = []

        if data.get("topics"):
            parts.append(f"【近期群聊话题】{'、'.join(data['topics'][:5])}")

        if data.get("facts"):
            parts.append("【群内长期事实】\n" + "\n".join(
                f"- {f}" for f in data["facts"][:max_facts]
            ))

        if data.get("summary"):
            parts.append(f"【群聊摘要】\n{data['summary'][:600]}")

        return "\n\n".join(parts)

    def get_memory_block(self) -> str:
        """快速获取记忆块（供 context_messages 插入）"""
        prompt = self.get_context_prompt()
        if prompt:
            return f"📚 群聊记忆：\n{prompt}"
        return ""


class GroupMemoryRefresher:
    """后台刷新群记忆：定期用 LLM 从近期群聊中提炼摘要、话题和长期事实。

    - 节流：同一群两次刷新间隔不小于 REFRESH_INTERVAL
    - 学习型调用：只读 group_conversation 记录，失败静默，不影响主链路
    """

    def __init__(self):
        self._last_refresh: dict[str, float] = {}
        self._lock = threading.Lock()

    def _allowed(self, group_id: str) -> bool:
        now = time.time()
        with self._lock:
            last = self._last_refresh.get(group_id, 0.0)
            return now - last >= REFRESH_INTERVAL

    def _mark(self, group_id: str) -> None:
        with self._lock:
            self._last_refresh[group_id] = time.time()

    async def maybe_refresh(self, group_id: str, app_ctx=None) -> None:
        """满足条件时刷新一个群的记忆（在后台任务中调用）"""
        group_id = str(group_id)
        if not self._allowed(group_id):
            return

        try:
            from joha.managers.group_conversation import group_conversation
            messages = group_conversation.get_recent_messages(
                group_id, limit=REFRESH_MAX_MESSAGES)
            if len(messages) < REFRESH_MIN_MESSAGES:
                return

            # 拼聊天记录（截断过长消息）
            lines = []
            for m in messages:
                text = (m.get("message") or "").strip()
                if not text:
                    continue
                if len(text) > 120:
                    text = text[:120] + "..."
                if m.get("role") == "assistant":
                    lines.append(f"Bot: {text}")
                else:
                    lines.append(f"用户{m.get('user_id', '?')}: {text}")
            if len(lines) < REFRESH_MIN_MESSAGES:
                return
            chat_log = "\n".join(lines)[-4000:]

            memory = self._get_memory(group_id)
            old_summary = memory.get().get("summary", "")
            old_facts = memory.get().get("facts", [])

            self._mark(group_id)
            result = await self._extract(chat_log, old_summary, old_facts)
            if not result:
                return

            summary, topics, facts = result
            if summary:
                memory.update_summary(summary)
            if topics:
                memory.update_topics(topics)
            for fact in facts or []:
                if fact and fact not in old_facts:
                    memory.add_fact(fact)

            tprint("info", f"[群记忆] 已刷新 群{group_id}")
        except Exception as e:
            tprint("debug", f"[群记忆] 刷新失败 群{group_id}: {e}")

    def _get_memory(self, group_id: str):
        from joha.managers.group_memory import group_memory_manager
        return group_memory_manager._get_instance(group_id)

    async def _extract(self, chat_log: str, old_summary: str, old_facts: list) -> tuple | None:
        """调用 LLM 提炼摘要/话题/事实，返回 (summary, topics, facts)"""
        from joha.ai.generator import generator

        facts_str = "\n".join(f"- {f}" for f in old_facts) if old_facts else "（无）"
        prompt = (
            "请根据以下群聊记录，提炼该群的长期记忆。\n"
            f"已有摘要：{old_summary or '（无）'}\n"
            f"已有长期事实：\n{facts_str}\n\n"
            f"群聊记录：\n{chat_log}\n\n"
            "请输出 JSON（不要输出其他内容）：\n"
            '{"summary": "100字以内的群聊氛围/主题摘要", '
            '"topics": ["近期话题标签，最多5个"], '
            '"facts": ["值得长期记住的事实（群约定、成员偏好、重要事件等），最多5条；没有就给空数组"]}'
        )
        response = await generator.chat_async(
            messages=[{"role": "user", "content": prompt}],
            temperature=0.3,
            max_tokens=500,
        )
        if not response:
            return None
        return self._parse_json(response)

    @staticmethod
    def _parse_json(text: str) -> tuple | None:
        """从模型输出中解析 JSON（容忍 markdown 代码块）"""
        import json as _json
        text = text.strip()
        if text.startswith("```"):
            text = text.strip("`")
            if text.lower().startswith("json"):
                text = text[4:]
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            return None
        try:
            data = _json.loads(text[start:end + 1])
        except Exception:
            return None
        summary = str(data.get("summary") or "").strip()
        topics = [str(t).strip() for t in (data.get("topics") or []) if str(t).strip()]
        facts = [str(f).strip() for f in (data.get("facts") or []) if str(f).strip()]
        if not summary and not topics and not facts:
            return None
        return summary, topics[:10], facts[:5]


class GroupMemoryManager:

    def __init__(self):
        os.makedirs(MEMORY_DIR, exist_ok=True)
        self._instances: dict[str, GroupMemory] = {}
        self._lock = threading.Lock()

    def _get_instance(self, group_id: str) -> GroupMemory:
        with self._lock:
            if group_id not in self._instances:
                self._instances[group_id] = GroupMemory(group_id)
            return self._instances[group_id]

    def update_summary(self, group_id: str, summary: str):
        self._get_instance(group_id).update_summary(summary)

    def update_topics(self, group_id: str, topics: list[str]):
        self._get_instance(group_id).update_topics(topics)

    def add_fact(self, group_id: str, fact: str) -> bool:
        return self._get_instance(group_id).add_fact(fact)

    def remove_fact(self, group_id: str, fact: str) -> bool:
        return self._get_instance(group_id).remove_fact(fact)

    def get_context_prompt(self, group_id: str, max_facts: int = 5) -> str:
        return self._get_instance(group_id).get_context_prompt(max_facts)

    def get_memory_block(self, group_id: str) -> str:
        return self._get_instance(group_id).get_memory_block()

    def reset(self, group_id: str):
        self._get_instance(group_id).reset()


# 全局实例
group_memory_manager = GroupMemoryManager()
memory_refresher = GroupMemoryRefresher()

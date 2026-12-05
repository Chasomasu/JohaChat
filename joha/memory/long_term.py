"""
长期记忆：可持久化、按作用域检索的事实条目。

与另外两层记忆的分工：
- `group_conversation`：原始聊天流水
- `group_memory`：LLM 定期提炼的群摘要 / 话题
- 本模块：明确值得记住的短事实（用户偏好、身份、约定），支持按当前消息召回

存储：`data/memory/long_term.json`，按实例隔离。
"""
from __future__ import annotations

import json
import os
import re
import threading
import uuid
from datetime import datetime

from joha.config.logger import tprint
from joha.config.paths import MEMORY_DIR
from joha.utils.fileio import atomic_write_json

MAX_ITEMS = 500
MAX_CONTENT = 200
MAX_CLIP = 80
DEFAULT_LIMIT = 5
# 作用域优先级：用户级最具体，其次本群，最后通用
SCOPE_BOOST = {"user": 0.15, "group": 0.10, "global": 0.05}
# 时间衰减天数：超过该天数后不再加分
RECENCY_DAYS = 180

_TS_FORMAT = "%Y-%m-%d %H:%M:%S"
_CJK = re.compile(r"[\u4e00-\u9fff]+")
_WORD = re.compile(r"[a-zA-Z0-9_]{2,}")
_STOP_BIGRAMS = {
    "我们", "你们", "他们", "这个", "那个", "什么", "怎么", "可以", "一个",
    "没有", "知道", "觉得", "现在", "今天", "明天", "昨天", "因为", "所以",
    "但是", "如果", "然后", "还是", "已经", "自己", "东西", "时候", "这样",
    "那样", "这些", "那些", "就是", "不是", "有没", "的话",
}


def tokenize(text: str) -> set[str]:
    """轻量分词：中文双字 + 英文数字词，用于关键词召回。"""
    text = (text or "").lower()
    tokens: set[str] = set()
    for segment in _CJK.findall(text):
        if len(segment) == 1:
            tokens.add(segment)
            continue
        for i in range(len(segment) - 1):
            bigram = segment[i:i + 2]
            if bigram not in _STOP_BIGRAMS:
                tokens.add(bigram)
    tokens.update(_WORD.findall(text))
    return tokens


def _normalize(text: str) -> str:
    text = re.sub(r"\s+", " ", (text or "").strip())
    return text[:MAX_CONTENT]


def _clip(text: str) -> str:
    text = _normalize(text)
    return text[:MAX_CLIP] + "..." if len(text) > MAX_CLIP else text


class LongTermMemory:

    def __init__(self, path: str | None = None):
        self._path = path or os.path.join(MEMORY_DIR, "long_term.json")
        self._lock = threading.Lock()
        self._items: list[dict] | None = None

    # ── 存取 ──

    def _load(self) -> list[dict]:
        if self._items is not None:
            return self._items
        items: list[dict] = []
        if os.path.exists(self._path):
            try:
                with open(self._path, encoding="utf-8") as file:
                    data = json.load(file)
                if isinstance(data, dict) and isinstance(data.get("items"), list):
                    items = [item for item in data["items"] if isinstance(item, dict)]
            except Exception as e:
                tprint("warning", f"[长期记忆] 读取失败: {e}")
        self._items = items
        return items

    def _save(self, items: list[dict]) -> None:
        try:
            os.makedirs(os.path.dirname(self._path), exist_ok=True)
            atomic_write_json(self._path, {
                "version": 1,
                "updated_at": datetime.now().strftime(_TS_FORMAT),
                "items": items,
            })
            self._items = items
        except Exception as e:
            tprint("warning", f"[长期记忆] 保存失败: {e}")

    def _trim(self, items: list[dict]) -> list[dict]:
        if len(items) <= MAX_ITEMS:
            return items
        ordered = sorted(items, key=lambda item: item.get("updated_at", ""), reverse=True)
        return ordered[:MAX_ITEMS]

    # ── 写入 ──

    def remember(self, content: str, *, scope: str = "group", scope_id: str = "",
                 kind: str = "fact", user_id: str | None = None,
                 group_id: str | None = None, source: str = "manual") -> dict | None:
        """写入一条记忆；完全重复或高度相似时更新原条目。"""
        content = _normalize(content)
        if not content:
            return None

        scope = scope if scope in SCOPE_BOOST else "group"
        scope_id = str(scope_id or "")
        tokens = tokenize(content)
        now = datetime.now().strftime(_TS_FORMAT)

        with self._lock:
            items = self._load()
            for item in items:
                if item.get("scope") != scope or item.get("scope_id") != scope_id:
                    continue
                if self._is_same(item, content, tokens):
                    item["content"] = content
                    item["keywords"] = sorted(tokens)
                    item["kind"] = kind or item.get("kind", "fact")
                    item["updated_at"] = now
                    self._save(items)
                    return item

            item = {
                "id": uuid.uuid4().hex[:8],
                "scope": scope,
                "scope_id": scope_id,
                "kind": kind or "fact",
                "content": content,
                "keywords": sorted(tokens),
                "source": source,
                "user_id": str(user_id or ""),
                "group_id": str(group_id or ""),
                "created_at": now,
                "updated_at": now,
            }
            items.append(item)
            self._save(self._trim(items))
            return item

    @staticmethod
    def _is_same(item: dict, content: str, tokens: set[str]) -> bool:
        if item.get("content") == content:
            return True
        old = set(item.get("keywords") or tokenize(item.get("content", "")))
        if len(tokens) < 2 or len(old) < 2:
            return False
        return len(tokens & old) / len(tokens | old) >= 0.8

    # ── 读取 ──

    def recall(self, query: str, *, group_id: str | None = None,
               user_id: str | None = None, limit: int = DEFAULT_LIMIT) -> list[dict]:
        """按当前消息召回相关记忆；query 为空时按作用域和时间返回最近条目。"""
        query = (query or "").strip()
        query_tokens = tokenize(query)
        now = datetime.now()

        scored: list[tuple[float, dict]] = []
        for item in list(self._load()):
            if not self._visible(item, group_id, user_id):
                continue

            score = 0.0
            if query_tokens:
                tokens = set(item.get("keywords") or tokenize(item.get("content", "")))
                overlap = len(query_tokens & tokens)
                if not overlap:
                    continue
                score = overlap / max(len(query_tokens), 1)
                content = item.get("content", "")
                if content and (content in query or query in content):
                    score += 0.3

            score += SCOPE_BOOST.get(item.get("scope"), 0.0)
            score += self._recency(item.get("updated_at"), now)
            scored.append((score, item))

        scored.sort(key=lambda pair: (pair[0], pair[1].get("updated_at", "")), reverse=True)
        return [item for _, item in scored[:limit]]

    def build_block(self, query: str, *, group_id: str | None = None,
                    user_id: str | None = None, limit: int = DEFAULT_LIMIT) -> str:
        """生成注入 system prompt 的长期记忆块。"""
        items = self.recall(query, group_id=group_id, user_id=user_id, limit=limit)
        if not items:
            return ""

        labels = {"user": "用户", "group": "本群", "global": "通用"}
        lines = ["【相关长期记忆 · 背景信息】"]
        for item in items:
            scope = item.get("scope")
            label = labels.get(scope, "")
            if scope == "user":
                label = f"用户{item.get('scope_id')}"
            lines.append(f"- {label}：{_clip(item.get('content', ''))}")
        return "\n".join(lines)

    def list_items(self, *, group_id: str | None = None,
                   user_id: str | None = None, limit: int = 20) -> list[dict]:
        items = [item for item in list(self._load())
                 if self._visible(item, group_id, user_id)]
        items.sort(key=lambda item: item.get("updated_at", ""), reverse=True)
        return items[:limit]

    def forget(self, keyword: str, *, group_id: str | None = None,
               user_id: str | None = None) -> int:
        """删除可见范围内内容包含关键词的条目，返回删除数量。"""
        keyword = (keyword or "").strip()
        if not keyword:
            return 0
        with self._lock:
            items = self._load()
            kept = [
                item for item in items
                if not (self._visible(item, group_id, user_id)
                        and keyword in item.get("content", ""))
            ]
            removed = len(items) - len(kept)
            if removed:
                self._save(kept)
            return removed

    def clear_group(self, group_id: str) -> int:
        """清空某个群作用域的记忆，不动用户级条目。"""
        with self._lock:
            items = self._load()
            kept = [
                item for item in items
                if not (item.get("scope") == "group" and item.get("scope_id") == str(group_id))
            ]
            removed = len(items) - len(kept)
            if removed:
                self._save(kept)
            return removed

    @staticmethod
    def _visible(item: dict, group_id: str | None, user_id: str | None) -> bool:
        scope = item.get("scope")
        if scope == "global":
            return True
        if scope == "group":
            return bool(group_id) and item.get("scope_id") == str(group_id)
        if scope == "user":
            return bool(user_id) and item.get("scope_id") == str(user_id)
        return False

    @staticmethod
    def _recency(timestamp: str, now: datetime) -> float:
        if not timestamp:
            return 0.0
        try:
            age_days = (now - datetime.strptime(timestamp, _TS_FORMAT)).total_seconds() / 86400
        except (TypeError, ValueError):
            return 0.0
        return max(0.0, 0.2 * (1 - age_days / RECENCY_DAYS))


# ── 显式记忆提取 ────────────────────────────────────────────────────────

_STOP_NAMES = {"你", "我", "他", "她", "它", "谁", "什么", "啥", "人"}


def extract_explicit_memory(message: str) -> dict | None:
    """从一句话里识别明确的记忆意图，返回 {content, kind, scope}。

    只处理陈述句；提问不写入，避免把“你记住了吗”当成记忆。
    """
    text = (message or "").strip()
    if not text or "?" in text or "？" in text:
        return None

    match = re.search(r"(?:请)?(?:记住|记一下|帮我记住)[：:，,\s]*(.{2,120})", text)
    if match:
        content = match.group(1).strip("。！!，, ")
        if content:
            return {"content": content, "kind": "fact", "scope": _scope_of(content)}

    match = re.search(r"别忘了(.{2,120})", text)
    if match:
        content = match.group(1).strip("。！!，, ")
        if content:
            return {"content": content, "kind": "promise", "scope": _scope_of(content)}

    match = re.search(
        r"我叫([\u4e00-\u9fff]{1,4}|[A-Za-z0-9_]{2,12})"
        r"(?=[，。！!?？\s]|$|[呀啊哦呢])",
        text,
    )
    if match:
        name = match.group(1)
        if name not in _STOP_NAMES:
            return {"content": f"我叫{name}", "kind": "fact", "scope": "user"}

    match = re.search(r"我(?:很|最|不)?(喜欢|不喜欢|讨厌)([^，。！？!?,]{1,20})", text)
    if match:
        content = f"我{match.group(1)}{match.group(2).strip()}"
        return {"content": content, "kind": "preference", "scope": "user"}

    return None


def _scope_of(content: str) -> str:
    if content.startswith(("本群", "群里", "这个群", "该群")):
        return "group"
    # 说的是自己就归到用户级，其余默认按群内约定处理
    if content.startswith(("我", "本人", "咱")):
        return "user"
    return "group"


long_term_memory = LongTermMemory()

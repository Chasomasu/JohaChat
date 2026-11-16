"""
Token 预算控制器

限制每个群/全局在时间窗口内的 token 消耗量，防止 LLM 被过度调用导致费用超支。
"""
from __future__ import annotations

import time
import threading
from collections import defaultdict


def estimate_tokens(text: str) -> int:
    """估算文本的 token 数（中英文混合：中文 ~1.5 token/字，英文 ~4 token/词）"""
    if not text:
        return 0
    # 粗略估算
    chinese_chars = sum(1 for c in text if '\u4e00' <= c <= '\u9fff')
    other_chars = len(text) - chinese_chars
    return int(chinese_chars * 1.5 + other_chars * 0.25) + 10  # +10 基础开销


class TokenBudgetTracker:
    """Token 预算追踪器

    用法:
        tracker = TokenBudgetTracker()
        # 原子检查并记账（推荐）：并发下不会突破预算
        ok, reason = tracker.check_and_record("group_123", estimated_tokens)
        if not ok:
            return  # 预算超限
    """

    def __init__(self, global_budget: int = 100_000, group_budget: int = 20_000,
                 window_seconds: int = 60):
        """
        Args:
            global_budget: 全局时间窗口内最大 token 数（默认 100k/min）
            group_budget:  单群时间窗口内最大 token 数（默认 20k/min）
            window_seconds: 时间窗口（秒，默认 60）
        """
        self.global_budget = global_budget
        self.group_budget = group_budget
        self.window_seconds = window_seconds
        self._records: dict[str, list[tuple[float, int]]] = defaultdict(list)  # key -> [(timestamp, tokens)]
        self._lock = threading.RLock()

    def _prune(self, key: str):
        """清理窗口外的旧记录"""
        now = time.time()
        cutoff = now - self.window_seconds
        self._records[key] = [(ts, t) for ts, t in self._records[key] if ts > cutoff]

    def _window_total(self, key: str) -> int:
        self._prune(key)
        return sum(t for _, t in self._records[key])

    def _allow_locked(self, group_id: str | None, estimated_tokens: int) -> tuple[bool, str]:
        """在已持有锁的前提下执行预算检查"""
        # 全局预算检查
        global_used = self._window_total("_global")
        if global_used + estimated_tokens > self.global_budget:
            return False, f"全局 token 预算超限 ({global_used}/{self.global_budget})"

        # 群预算检查
        if group_id:
            group_used = self._window_total(group_id)
            if group_used + estimated_tokens > self.group_budget:
                return False, f"群 {group_id} token 预算超限 ({group_used}/{self.group_budget})"

        return True, ""

    def _record_locked(self, group_id: str | None, tokens: int):
        """在已持有锁的前提下写入消费记录"""
        now = time.time()
        self._records["_global"].append((now, tokens))
        if group_id:
            self._records[group_id].append((now, tokens))

    def check_and_record(self, group_id: str | None = None, tokens: int = 0) -> tuple[bool, str]:
        """原子地检查预算并记账，避免 allow/record 分离导致的 TOCTOU 超限

        Returns:
            (是否允许, 拒绝原因)；允许时已同时写入本次消费
        """
        with self._lock:
            allowed, reason = self._allow_locked(group_id, tokens)
            if not allowed:
                return False, reason
            self._record_locked(group_id, tokens)
            return True, ""

    def allow(self, group_id: str | None = None, estimated_tokens: int = 0) -> tuple[bool, str]:
        """检查是否允许此次 LLM 调用（只读）

        Returns:
            (是否允许, 拒绝原因)
        """
        with self._lock:
            return self._allow_locked(group_id, estimated_tokens)

    def record(self, group_id: str | None = None, tokens: int = 0):
        """记录一次 LLM 调用的 token 消耗"""
        with self._lock:
            self._record_locked(group_id, tokens)

    def get_stats(self, group_id: str | None = None) -> dict:
        """获取预算使用统计"""
        with self._lock:
            return {
                "global_used": self._window_total("_global"),
                "global_budget": self.global_budget,
                "group_used": self._window_total(group_id) if group_id else 0,
                "group_budget": self.group_budget,
                "window_seconds": self.window_seconds,
            }


# 全局实例
token_budget = TokenBudgetTracker()

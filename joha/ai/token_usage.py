"""
Token 用量统计

记录每次 LLM 调用的真实 token 消耗（prompt / completion / total），
按天、按模型、按会话（群 / 私聊）聚合，并持久化到 data/state/token_usage.json。

数据来源优先级：
1. Provider 返回的 usage 字段（真实值）
2. 估算值（provider 未返回 usage 时，用 estimate_tokens 粗算）
"""
from __future__ import annotations

import json
import os
import threading
from datetime import date, datetime, timedelta
from typing import Any

from joha.config.paths import STATE_DIR
from joha.utils.fileio import atomic_write_json

USAGE_FILE = os.path.join(STATE_DIR, "token_usage.json")
# 保留最近多少天的明细，避免文件无限增长
KEEP_DAYS = 60

_EMPTY_BUCKET = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}


def _new_bucket() -> dict[str, int]:
    return dict(_EMPTY_BUCKET)


def _add(bucket: dict[str, int], prompt: int, completion: int, total: int, calls: int = 1) -> None:
    bucket["calls"] += int(calls)
    bucket["prompt_tokens"] += prompt
    bucket["completion_tokens"] += completion
    bucket["total_tokens"] += total


class TokenUsageTracker:
    """持久化的 token 用量记录器（线程安全）"""

    def __init__(self, path: str = USAGE_FILE):
        self.path = path
        self._lock = threading.RLock()
        self._data: dict[str, Any] = self._load()

    # ─── 持久化 ───
    def _load(self) -> dict[str, Any]:
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get("days"), dict):
                return data
        except (OSError, json.JSONDecodeError):
            pass
        return {"days": {}}

    def _save(self) -> None:
        try:
            atomic_write_json(self.path, self._data)
        except OSError:
            # 统计失败不能影响主链路
            pass

    def _prune(self) -> None:
        days: dict[str, Any] = self._data["days"]
        cutoff = (date.today() - timedelta(days=KEEP_DAYS)).isoformat()
        for key in [k for k in days if k < cutoff]:
            days.pop(key, None)

    # ─── 写入 ───
    def record(
        self,
        model: str = "",
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        total_tokens: int = 0,
        group_id: str | None = None,
        user_id: str | None = None,
        estimated: bool = False,
    ) -> None:
        prompt_tokens = max(0, int(prompt_tokens or 0))
        completion_tokens = max(0, int(completion_tokens or 0))
        total_tokens = max(0, int(total_tokens or 0)) or (prompt_tokens + completion_tokens)
        if total_tokens <= 0:
            return

        day_key = date.today().isoformat()
        model_key = model or "unknown"
        scope_key = f"group:{group_id}" if group_id else (f"user:{user_id}" if user_id else "system")

        with self._lock:
            day = self._data["days"].setdefault(
                day_key,
                {"total": _new_bucket(), "models": {}, "scopes": {}, "estimated_calls": 0},
            )
            _add(day["total"], prompt_tokens, completion_tokens, total_tokens)
            _add(day["models"].setdefault(model_key, _new_bucket()), prompt_tokens, completion_tokens, total_tokens)
            _add(day["scopes"].setdefault(scope_key, _new_bucket()), prompt_tokens, completion_tokens, total_tokens)
            if estimated:
                day["estimated_calls"] += 1
            self._data["updated_at"] = datetime.now().isoformat(timespec="seconds")
            self._prune()
            self._save()

    # ─── 读取 ───
    def summary(self, days: int = 1, group_id: str | None = None) -> dict[str, Any]:
        """聚合最近 N 天（含今天）的用量。

        Args:
            days: 统计天数，0 表示全部
            group_id: 只统计指定群的用量；为 None 时统计全部会话
        """
        with self._lock:
            all_days: dict[str, Any] = self._data.get("days", {})
            keys = sorted(all_days)
            if days > 0:
                keys = keys[-days:]

            total = _new_bucket()
            models: dict[str, dict[str, int]] = {}
            scopes: dict[str, dict[str, int]] = {}
            estimated_calls = 0

            for key in keys:
                day = all_days.get(key) or {}
                if group_id:
                    bucket = (day.get("scopes") or {}).get(f"group:{group_id}")
                    if not bucket:
                        continue
                    _add(total, bucket.get("prompt_tokens", 0), bucket.get("completion_tokens", 0), bucket.get("total_tokens", 0), bucket.get("calls", 1))
                else:
                    day_total = day.get("total") or {}
                    _add(total, day_total.get("prompt_tokens", 0), day_total.get("completion_tokens", 0), day_total.get("total_tokens", 0), day_total.get("calls", 1))
                    for name, bucket in (day.get("models") or {}).items():
                        _add(models.setdefault(name, _new_bucket()), bucket.get("prompt_tokens", 0), bucket.get("completion_tokens", 0), bucket.get("total_tokens", 0), bucket.get("calls", 1))
                    for name, bucket in (day.get("scopes") or {}).items():
                        _add(scopes.setdefault(name, _new_bucket()), bucket.get("prompt_tokens", 0), bucket.get("completion_tokens", 0), bucket.get("total_tokens", 0), bucket.get("calls", 1))
                estimated_calls += int(day.get("estimated_calls", 0) or 0)

            return {
                "days": len(keys),
                "start": keys[0] if keys else "",
                "end": keys[-1] if keys else "",
                "total": total,
                "models": models,
                "scopes": scopes,
                "estimated_calls": estimated_calls,
            }

    def today(self, group_id: str | None = None) -> dict[str, Any]:
        return self.summary(days=1, group_id=group_id)


token_usage = TokenUsageTracker()

"""
回复决策配置加载器
从独立的 reply_decision.json 中读取，支持热读取
"""
import json
import os
from dataclasses import dataclass
from typing import Any

REPLY_DECISION_FILE = os.path.join(
    os.path.dirname(os.path.dirname(__file__)),
    "config",
    "reply_decision.json"
)


_CACHE_MTIME: float = -1.0
_CACHE_DATA: dict[str, Any] = {}


def _load_data() -> dict[str, Any]:
    global _CACHE_MTIME, _CACHE_DATA
    try:
        if not os.path.exists(REPLY_DECISION_FILE):
            _CACHE_MTIME = -1.0
            _CACHE_DATA = {}
            return _CACHE_DATA

        mtime = os.path.getmtime(REPLY_DECISION_FILE)
        if mtime == _CACHE_MTIME:
            return _CACHE_DATA

        with open(REPLY_DECISION_FILE, encoding="utf-8") as f:
            _CACHE_DATA = json.load(f)
        _CACHE_MTIME = mtime
        return _CACHE_DATA
    except Exception:
        return _CACHE_DATA


@dataclass(frozen=True)
class ReplyConfig:
    """回复决策配置（每次调用懒加载最新值）"""

    @property
    def bot_nicknames(self) -> set:
        return set(_load_data().get("bot_nicknames", ["bot", "机器人"]))

    @property
    def weights(self) -> dict[str, float]:
        return _load_data().get("weights", {})

    @property
    def thresholds(self) -> dict[str, float]:
        return _load_data().get("thresholds", {})

    @property
    def group_dynamic(self) -> dict[str, float]:
        return _load_data().get("group_dynamic", {})

    @property
    def length_bonuses(self) -> dict[str, float]:
        return _load_data().get("length_bonuses", {})

    @property
    def spam_detection(self) -> dict[str, float]:
        return _load_data().get("spam_detection", {})

    @property
    def threshold_adjustments(self) -> dict[str, float]:
        return _load_data().get("threshold_adjustments", {})

    def __getattr__(self, name):
        return _load_data().get(name)


reply_cfg = ReplyConfig()

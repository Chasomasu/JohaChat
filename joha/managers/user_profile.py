import json
import os
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from joha.config.logger import johalog_logger
from joha.config.paths import DATA_ROOT, USER_PROFILES_FILE
from joha.utils.fileio import atomic_write_json

PROFILES_DIR = DATA_ROOT
PROFILES_FILE = USER_PROFILES_FILE

# 情感分析窗口大小
SENTIMENT_WINDOW = 20


class SentimentHistory:
    """情感历史记录"""
    def __init__(self, max_size: int = SENTIMENT_WINDOW):
        self.history: list[float] = []
        self.max_size = max_size

    def add(self, value: float):
        """添加情感值 (-1.0 到 1.0)"""
        self.history.append(max(-1.0, min(1.0, value)))
        if len(self.history) > self.max_size:
            self.history = self.history[-self.max_size:]

    @property
    def average(self) -> float:
        """平均情感值"""
        return sum(self.history) / len(self.history) if self.history else 0.0

    @property
    def trend(self) -> str:
        """情绪趋势: rising/stable/falling"""
        if len(self.history) < 3:
            return "stable"

        # 将数据分为两半进行比较
        mid = len(self.history) // 2
        older = self.history[:mid]
        recent = self.history[mid:]

        # 确保列表不为空
        if not older or not recent:
            return "stable"

        recent_avg = sum(recent) / len(recent)
        older_avg = sum(older) / len(older)
        diff = recent_avg - older_avg

        if diff > 0.2:
            return "rising"
        elif diff < -0.2:
            return "falling"
        return "stable"

    @property
    def latest(self) -> float:
        """最近一次情感值"""
        return self.history[-1] if self.history else 0.0

    def to_list(self) -> list[float]:
        return self.history.copy()

    @classmethod
    def from_list(cls, data: list[float]) -> 'SentimentHistory':
        obj = cls()
        obj.history = data[-SENTIMENT_WINDOW:]  # 确保不超过窗口大小
        return obj


@dataclass
class UserProfile:
    user_id: str

    # 基础信息
    nickname: str = ""
    first_seen_ts: float = 0.0
    last_seen_ts: float = 0.0
    groups: list[str] = field(default_factory=list)

    # 交互统计
    total_interactions: int = 0
    last_interaction_ts: float = 0.0

    # 行为统计
    total_messages: int = 0
    total_replies_received: int = 0
    avg_message_length: float = 0.0
    message_length_sum: int = 0
    question_count: int = 0
    command_count: int = 0

    # 活跃时段分布 (24小时)
    hour_distribution: list[int] = field(default_factory=lambda: [0] * 24)

    # 情感分析
    sentiment_history: list[float] = field(default_factory=list)

    # 个性化标签
    tags: list[str] = field(default_factory=list)
    interests: list[str] = field(default_factory=list)
    personality_traits: list[str] = field(default_factory=list)
    preferred_style: str = ""  # casual/formal/humorous

    # 状态标记
    is_blocked: bool = False
    is_vip: bool = False

    def __post_init__(self):
        """初始化后处理"""
        if not self.first_seen_ts:
            self.first_seen_ts = time.time()
        if not self.last_seen_ts:
            self.last_seen_ts = self.last_interaction_ts or time.time()

    @property
    def sentiment(self) -> SentimentHistory:
        """获取情感历史对象"""
        return SentimentHistory.from_list(self.sentiment_history)

    def record_message(self, message: str, is_question: bool = False, is_command: bool = False):
        """记录一条消息"""
        self.total_messages += 1
        self.total_interactions += 1
        self.last_interaction_ts = time.time()
        self.last_seen_ts = time.time()

        # 更新消息长度统计
        msg_len = len(message)
        self.message_length_sum += msg_len
        self.avg_message_length = self.message_length_sum / self.total_messages

        # 更新提问/命令计数
        if is_question:
            self.question_count += 1
        if is_command:
            self.command_count += 1

        # 更新活跃时段
        hour = datetime.now().hour
        self.hour_distribution[hour] += 1

    def add_sentiment(self, value: float):
        """添加情感值"""
        self.sentiment_history.append(max(-1.0, min(1.0, value)))
        if len(self.sentiment_history) > SENTIMENT_WINDOW:
            self.sentiment_history = self.sentiment_history[-SENTIMENT_WINDOW:]

    def add_group(self, group_id: str):
        """添加群组"""
        if group_id and group_id not in self.groups:
            self.groups.append(group_id)
            # 只保留最近的20个群组
            if len(self.groups) > 20:
                self.groups = self.groups[-20:]

    def add_tag(self, tag: str):
        """添加标签"""
        if tag and tag not in self.tags:
            self.tags.append(tag)
            if len(self.tags) > 10:
                self.tags = self.tags[-10:]

    def add_interest(self, interest: str):
        """添加兴趣"""
        if interest and interest not in self.interests:
            self.interests.append(interest)
            if len(self.interests) > 10:
                self.interests = self.interests[-10:]

    def add_personality_trait(self, trait: str):
        """添加性格特征"""
        if trait and trait not in self.personality_traits:
            self.personality_traits.append(trait)
            if len(self.personality_traits) > 5:
                self.personality_traits = self.personality_traits[-5:]

    def get_most_active_hour(self) -> int | None:
        """获取最活跃的小时"""
        if not any(self.hour_distribution):
            return None
        return self.hour_distribution.index(max(self.hour_distribution))

    def get_activity_level(self) -> str:
        """获取活跃度等级"""
        if self.total_messages >= 100:
            return "very_active"
        elif self.total_messages >= 30:
            return "active"
        elif self.total_messages >= 10:
            return "moderate"
        elif self.total_messages > 0:
            return "low"
        return "inactive"

    def score(self) -> float:
        """计算用户分数（用于决策权重）"""
        if self.is_blocked:
            return -5.0

        score = 0.0

        # 1. 活跃度奖励
        activity_level = self.get_activity_level()
        activity_bonus = {
            "very_active": 0.8,
            "active": 0.5,
            "moderate": 0.2,
            "low": 0.0,
            "inactive": -0.3
        }
        score += activity_bonus.get(activity_level, 0.0)

        # 2. 情感因素
        sentiment = self.sentiment
        if sentiment.history:
            avg_sentiment = sentiment.average
            # 积极情感加分，消极情感减分
            score += avg_sentiment * 0.5

        # 3. 冷却惩罚
        gap = time.time() - self.last_interaction_ts
        if gap < 10:
            score -= 1.5
        elif gap < 60:
            score -= 0.5

        # 4. 消息频率惩罚（防止刷屏）
        if self.total_messages > 0:
            msg_per_hour = self.total_messages / max((time.time() - self.first_seen_ts) / 3600, 1)
            if msg_per_hour > 50:  # 每小时超过50条消息
                score -= 1.0

        return score

    def to_dict(self) -> dict[str, Any]:
        """转换为字典用于JSON序列化"""
        return {
            "user_id": self.user_id,

            # 基础信息
            "nickname": self.nickname,
            "first_seen_ts": self.first_seen_ts,
            "last_seen_ts": self.last_seen_ts,
            "groups": self.groups,

            # 交互统计
            "total_interactions": self.total_interactions,
            "last_interaction_ts": self.last_interaction_ts,

            # 行为统计
            "total_messages": self.total_messages,
            "total_replies_received": self.total_replies_received,
            "avg_message_length": round(self.avg_message_length, 1),
            "message_length_sum": self.message_length_sum,
            "question_count": self.question_count,
            "command_count": self.command_count,

            # 活跃时段
            "hour_distribution": self.hour_distribution,

            # 情感分析
            "sentiment_history": self.sentiment_history,

            # 个性化标签
            "tags": self.tags,
            "interests": self.interests,
            "personality_traits": self.personality_traits,
            "preferred_style": self.preferred_style,

            # 状态标记
            "is_blocked": self.is_blocked,
            "is_vip": self.is_vip,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "UserProfile":
        """从字典创建UserProfile"""
        return cls(
            user_id=data.get("user_id", ""),

            # 基础信息
            nickname=data.get("nickname", ""),
            first_seen_ts=data.get("first_seen_ts", 0.0),
            last_seen_ts=data.get("last_seen_ts", 0.0),
            groups=data.get("groups", []),

            # 交互统计
            total_interactions=data.get("total_interactions", 0),
            last_interaction_ts=data.get("last_interaction_ts", 0.0),

            # 行为统计
            total_messages=data.get("total_messages", 0),
            total_replies_received=data.get("total_replies_received", 0),
            avg_message_length=data.get("avg_message_length", 0.0),
            message_length_sum=data.get("message_length_sum", 0),
            question_count=data.get("question_count", 0),
            command_count=data.get("command_count", 0),

            # 活跃时段
            hour_distribution=data.get("hour_distribution", [0] * 24),

            # 情感分析
            sentiment_history=data.get("sentiment_history", []),

            # 个性化标签
            tags=data.get("tags", []),
            interests=data.get("interests", []),
            personality_traits=data.get("personality_traits", []),
            preferred_style=data.get("preferred_style", ""),

            # 状态标记
            is_blocked=bool(data.get("is_blocked", False)),
            is_vip=bool(data.get("is_vip", False)),
        )


class UserProfileManager:

    def __init__(self):
        self._cache: dict[str, UserProfile] = {}
        self._dirty: set = set()
        self._load_from_disk()

    def _load_from_disk(self):
        """从磁盘加载用户画像数据"""
        try:
            if os.path.exists(PROFILES_FILE):
                with open(PROFILES_FILE, encoding="utf-8") as f:
                    data = json.load(f)

                for user_id, profile_data in data.items():
                    self._cache[user_id] = UserProfile.from_dict(profile_data)

                johalog_logger.info(f"已加载 {len(self._cache)} 个用户画像")
        except Exception as e:
            johalog_logger.error(f"加载用户画像失败: {e}")

    def _save_to_disk(self):
        """保存所有用户画像到磁盘"""
        try:
            data = {}
            for user_id, profile in self._cache.items():
                data[user_id] = profile.to_dict()

            atomic_write_json(PROFILES_FILE, data)

            self._dirty.clear()
        except Exception as e:
            johalog_logger.error(f"保存用户画像失败: {e}")

    def _mark_dirty(self, user_id: str):
        """标记用户画像为待保存"""
        self._dirty.add(user_id)

    def get(self, user_id: str) -> UserProfile:
        if user_id in self._cache:
            return self._cache[user_id]

        # 如果缓存中没有，创建新的默认画像
        profile = UserProfile(user_id=user_id)
        self._cache[user_id] = profile
        self._mark_dirty(user_id)
        return profile

    def record_interaction(self, user_id: str):
        p = self.get(user_id)
        p.total_interactions += 1
        p.last_interaction_ts = time.time()
        self._mark_dirty(user_id)

    def record_message(
        self,
        user_id: str,
        message: str,
        group_id: str = None,
        is_question: bool = False,
        is_command: bool = False,
        sentiment: float = None,
        nickname: str = None,
    ):
        """记录一条用户消息

        Args:
            user_id: 用户ID
            message: 消息内容
            group_id: 群组ID
            is_question: 是否为提问
            is_command: 是否为命令
            sentiment: 情感值 (-1.0 到 1.0)
            nickname: 用户昵称
        """
        p = self.get(user_id)

        # 记录消息统计
        p.record_message(message, is_question=is_question, is_command=is_command)

        # 更新群组
        if group_id:
            p.add_group(group_id)

        # 更新昵称
        if nickname and not p.nickname:
            p.nickname = nickname

        # 记录情感
        if sentiment is not None:
            p.add_sentiment(sentiment)

        self._mark_dirty(user_id)

    def add_reply_received(self, user_id: str):
        """记录用户收到回复"""
        p = self.get(user_id)
        p.total_replies_received += 1
        self._mark_dirty(user_id)

    def update_interests(self, user_id: str, interests: list[str]):
        """更新用户兴趣标签"""
        p = self.get(user_id)
        for interest in interests:
            p.add_interest(interest)
        self._mark_dirty(user_id)

    def update_personality(self, user_id: str, traits: list[str]):
        """更新用户性格特征"""
        p = self.get(user_id)
        for trait in traits:
            p.add_personality_trait(trait)
        self._mark_dirty(user_id)

    def add_tag(self, user_id: str, tag: str):
        """添加自定义标签"""
        self.get(user_id).add_tag(tag)
        self._mark_dirty(user_id)

    def set_nickname(self, user_id: str, nickname: str):
        """设置用户昵称"""
        self.get(user_id).nickname = nickname
        self._mark_dirty(user_id)

    def set_preferred_style(self, user_id: str, style: str):
        """设置偏好风格"""
        if style in ["casual", "formal", "humorous", "concise", "detailed"]:
            self.get(user_id).preferred_style = style
            self._mark_dirty(user_id)

    def set_blocked(self, user_id: str, blocked: bool):
        self.get(user_id).is_blocked = blocked
        self._mark_dirty(user_id)

    def set_vip(self, user_id: str, vip: bool):
        self.get(user_id).is_vip = vip
        self._mark_dirty(user_id)

    def get_user_stats(self, user_id: str) -> dict[str, Any]:
        """获取用户统计信息"""
        p = self.get(user_id)
        sentiment = p.sentiment

        return {
            "user_id": p.user_id,
            "nickname": p.nickname,
            "activity_level": p.get_activity_level(),
            "total_messages": p.total_messages,
            "total_interactions": p.total_interactions,
            "avg_message_length": round(p.avg_message_length, 1),
            "question_ratio": round(p.question_count / max(p.total_messages, 1), 2),
            "most_active_hour": p.get_most_active_hour(),
            "sentiment_average": round(sentiment.average, 2),
            "sentiment_trend": sentiment.trend,
            "tags": p.tags,
            "interests": p.interests,
            "personality_traits": p.personality_traits,
            "preferred_style": p.preferred_style,
            "is_vip": p.is_vip,
            "score": round(p.score(), 2),
        }

    def get_top_users(self, limit: int = 10) -> list[dict[str, Any]]:
        """获取最活跃的用户"""
        sorted_users = sorted(
            self._cache.values(),
            key=lambda p: p.total_messages,
            reverse=True
        )[:limit]

        return [
            {
                "user_id": p.user_id,
                "nickname": p.nickname,
                "total_messages": p.total_messages,
                "activity_level": p.get_activity_level(),
            }
            for p in sorted_users
        ]

    def save_all(self):
        """保存所有待保存的用户画像"""
        if self._dirty:
            self._save_to_disk()


user_profile_manager = UserProfileManager()

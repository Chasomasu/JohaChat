"""
用户风格学习器 - JSON 存储版
分析并学习用户的说话方式，支持更丰富的用户画像

特征提取见 style_analyzer，本模块负责累积、持久化与 prompt 生成。
"""
import json
import os
import threading
from collections import Counter
from typing import Any

from joha.config.logger import johalog_logger
from joha.config.paths import STYLES_DIR, USERS_DIR
from joha.managers.style_analyzer import analyze_message as analyze_style_message
from joha.utils.fileio import atomic_write_json


class StyleLearner:

    def __init__(self, users_dir: str = "", legacy_styles_dir: str = ""):
        self.styles: dict[str, dict[str, Any]] = {}
        self._dirty: set = set()
        self._lock = threading.RLock()
        self.users_dir = users_dir or USERS_DIR
        self.legacy_styles_dir = legacy_styles_dir or STYLES_DIR
        os.makedirs(self.users_dir, exist_ok=True)
        self._migrate_all_legacy_files()
        # 延迟加载：用户文件在 learn_from_message / get_user_style_prompt 时按需加载
        johalog_logger.info("用户风格记录已就绪（延迟加载模式）")

    def _migrate_all_legacy_files(self) -> None:
        if not os.path.isdir(self.legacy_styles_dir):
            return
        for name in os.listdir(self.legacy_styles_dir):
            if not name.endswith(".json"):
                continue
            userid = name[:-5]
            user_dir = os.path.join(self.users_dir, userid)
            os.makedirs(user_dir, exist_ok=True)
            target = os.path.join(user_dir, "style.json")
            if not os.path.exists(target):
                os.replace(os.path.join(self.legacy_styles_dir, name), target)

    def _user_file_path(self, userid: str) -> str:
        """获取用户风格文件路径，并迁移旧文件。"""
        safe_id = str(userid).replace("/", "_").replace("\\", "_")
        user_dir = os.path.join(self.users_dir, safe_id)
        os.makedirs(user_dir, exist_ok=True)
        path = os.path.join(user_dir, "style.json")
        legacy = os.path.join(self.legacy_styles_dir, f"{safe_id}.json")
        if not os.path.exists(path) and os.path.exists(legacy):
            os.replace(legacy, path)
        return path

    def _load_all_from_disk(self):
        """从磁盘加载所有用户风格"""
        try:
            userids = {
                name for name in os.listdir(self.users_dir)
                if os.path.isdir(os.path.join(self.users_dir, name))
            }
            if os.path.isdir(self.legacy_styles_dir):
                userids.update(
                    name[:-5] for name in os.listdir(self.legacy_styles_dir)
                    if name.endswith(".json")
                )
            for userid in userids:
                self._load_user_from_file(userid)
        except Exception as e:
            johalog_logger.error(f"加载风格数据失败: {e}")

    def _load_user_from_file(self, userid: str) -> dict | None:
        """从文件加载单个用户风格"""
        path = self._user_file_path(userid)
        if not os.path.exists(path):
            return None

        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)

            if "sentence_types" in data and isinstance(data["sentence_types"], dict):
                data["sentence_types"] = Counter(data["sentence_types"])

            defaults = {
                "message_count": 0,
                "avg_length": 0,
                "emoji_usage": 0.0,
                "common_particles": [],
                "sentence_types": Counter(),
                "sample_messages": [],
                "punctuation_avg": {"ellipsis": 0, "comma": 0, "period": 0, "exclamation": 0, "question": 0, "tilde": 0},
                "english_ratio": 0.0,
                "network_slang_usage": 0.0,
                "common_slang": [],
                "formality_score": 0.0,
                "humor_score": 0.0,
                "sentiment_score": 0.5,
                "active_hours": Counter(),
                "vocabulary": [],
            }

            need_save = False
            for key, default_value in defaults.items():
                if key not in data:
                    data[key] = default_value
                    need_save = True

            if isinstance(data.get("active_hours"), dict):
                data["active_hours"] = Counter({int(k): v for k, v in data["active_hours"].items()})

            if need_save:
                sample_messages = data.get("sample_messages", [])
                if sample_messages:
                    self._analyze_existing_samples(userid, data, sample_messages)
                    self._dirty.add(userid)

            self.styles[userid] = data
            return data
        except Exception as e:
            johalog_logger.error(f"读取用户 {userid} 风格文件失败: {e}")
            return None

    def _analyze_existing_samples(self, userid: str, data: dict, samples: list[str]):
        """分析现有样本消息，为旧数据填充新字段"""
        recent_samples = samples[-20:]

        for msg in recent_samples:
            features = self.analyze_message(msg)

            punct = features["punctuation_style"]
            for key in data["punctuation_avg"]:
                data["punctuation_avg"][key] = (
                    data["punctuation_avg"][key] + punct.get(key, 0)
                ) / 2

            data["english_ratio"] = (
                data["english_ratio"] + features["language_mix"]["english_ratio"]
            ) / 2

            if features["network_slang"]:
                data["network_slang_usage"] = min(data["network_slang_usage"] + 0.1, 1.0)
                for slang in features["network_slang"]:
                    if slang not in data["common_slang"]:
                        data["common_slang"].append(slang)

            data["formality_score"] = (data["formality_score"] + features["formality"]) / 2
            data["humor_score"] = (data["humor_score"] + features["humor"]) / 2
            data["sentiment_score"] = (data["sentiment_score"] + features["sentiment"]) / 2

            if isinstance(data["active_hours"], Counter):
                data["active_hours"][int(features["hour"])] += 1
            else:
                data["active_hours"] = Counter({int(features["hour"]): 1})

            for word in features["vocab"]:
                if word not in data["vocabulary"]:
                    data["vocabulary"].append(word)

        data["common_slang"] = data["common_slang"][:10]
        data["vocabulary"] = data["vocabulary"][:50]

    def _save_user_to_file(self, userid: str):
        """保存单个用户风格到文件"""
        if userid not in self.styles:
            return

        try:
            style = self.styles[userid].copy()
            if "sentence_types" in style and isinstance(style["sentence_types"], Counter):
                style["sentence_types"] = dict(style["sentence_types"])
            if "active_hours" in style and isinstance(style["active_hours"], Counter):
                style["active_hours"] = dict(style["active_hours"])

            path = self._user_file_path(userid)
            atomic_write_json(path, style)

            self._dirty.discard(userid)
        except Exception as e:
            johalog_logger.error(f"保存用户 {userid} 风格失败: {e}")

    def save_all(self):
        """保存所有待保存的用户风格"""
        with self._lock:
            for userid in list(self._dirty):
                self._save_user_to_file(userid)

    def analyze_message(self, message: str) -> dict[str, Any]:
        """提取风格特征（实现见 style_analyzer）"""
        return analyze_style_message(message)

    def learn_from_message(self, userid: str, message: str):
        with self._lock:
            self._learn_from_message_locked(userid, message)

    def _learn_from_message_locked(self, userid: str, message: str):
        if userid not in self.styles:
            self._load_user_from_file(userid)

        if userid not in self.styles:
            self.styles[userid] = {
                "message_count": 0,
                "avg_length": 0,
                "emoji_usage": 0.0,
                "common_particles": [],
                "sentence_types": Counter(),
                "sample_messages": [],
                "punctuation_avg": {"ellipsis": 0, "comma": 0, "period": 0, "exclamation": 0, "question": 0, "tilde": 0},
                "english_ratio": 0.0,
                "network_slang_usage": 0.0,
                "common_slang": [],
                "formality_score": 0.0,
                "humor_score": 0.0,
                "sentiment_score": 0.5,
                "active_hours": Counter(),
                "vocabulary": [],
            }

        user_style = self.styles[userid]
        features = self.analyze_message(message)

        user_style["message_count"] += 1
        n = user_style["message_count"]

        user_style["avg_length"] = (user_style["avg_length"] * (n - 1) + features["length"]) / n
        user_style["emoji_usage"] = (
            user_style["emoji_usage"] * (n - 1) + (1 if features["has_emoji"] else 0)
        ) / n

        for particle in features["modal_particles"]:
            if particle not in user_style["common_particles"]:
                user_style["common_particles"].append(particle)

        user_style["sentence_types"][features["sentence_type"]] += 1

        user_style["sample_messages"].append(message)
        if len(user_style["sample_messages"]) > 10:
            user_style["sample_messages"] = user_style["sample_messages"][-10:]

        if "punctuation_avg" not in user_style:
            user_style["punctuation_avg"] = {"ellipsis": 0, "comma": 0, "period": 0, "exclamation": 0, "question": 0, "tilde": 0}
        punct = features["punctuation_style"]
        for key in user_style["punctuation_avg"]:
            user_style["punctuation_avg"][key] = (
                user_style["punctuation_avg"][key] * (n - 1) + punct.get(key, 0)
            ) / n

        if "english_ratio" not in user_style:
            user_style["english_ratio"] = 0.0
        user_style["english_ratio"] = (
            user_style["english_ratio"] * (n - 1) + features["language_mix"]["english_ratio"]
        ) / n

        if "network_slang_usage" not in user_style:
            user_style["network_slang_usage"] = 0.0
        user_style["network_slang_usage"] = (
            user_style["network_slang_usage"] * (n - 1) + (1 if features["network_slang"] else 0)
        ) / n

        if "common_slang" not in user_style:
            user_style["common_slang"] = []
        for slang in features["network_slang"]:
            if slang not in user_style["common_slang"]:
                user_style["common_slang"].append(slang)
        user_style["common_slang"] = user_style["common_slang"][:10]

        if "formality_score" not in user_style:
            user_style["formality_score"] = 0.0
        user_style["formality_score"] = (
            user_style["formality_score"] * (n - 1) + features["formality"]
        ) / n

        if "humor_score" not in user_style:
            user_style["humor_score"] = 0.0
        user_style["humor_score"] = (
            user_style["humor_score"] * (n - 1) + features["humor"]
        ) / n

        if "sentiment_score" not in user_style:
            user_style["sentiment_score"] = 0.5
        user_style["sentiment_score"] = (
            user_style["sentiment_score"] * (n - 1) + features["sentiment"]
        ) / n

        if "active_hours" not in user_style:
            user_style["active_hours"] = Counter()
        if isinstance(user_style["active_hours"], dict):
            user_style["active_hours"] = Counter({int(k): v for k, v in user_style["active_hours"].items()})
        user_style["active_hours"][int(features["hour"])] += 1

        if "vocabulary" not in user_style:
            user_style["vocabulary"] = []
        for word in features["vocab"]:
            if word not in user_style["vocabulary"]:
                user_style["vocabulary"].append(word)
        user_style["vocabulary"] = user_style["vocabulary"][:50]

        if n % 10 == 0:
            self._save_user_to_file(userid)
        else:
            self._dirty.add(userid)

        johalog_logger.debug(f"[风格学习] 用户 {userid} 已学习 {n} 条消息")

    def get_user_style_prompt(self, userid: str) -> str:
        with self._lock:
            return self._get_user_style_prompt_locked(userid)

    def _get_user_style_prompt_locked(self, userid: str) -> str:
        if userid not in self.styles:
            self._load_user_from_file(userid)

        if userid not in self.styles:
            return ""
        
        # 安全获取 message_count，默认为 0
        message_count = self.styles[userid].get("message_count", 0)
        if message_count < 3:
            return ""

        user_style = self.styles[userid]
        style_parts = []

        avg_len = user_style.get("avg_length", 0)
        if avg_len < 10:
            style_parts.append("回复很短，通常10字以内")
        elif avg_len < 30:
            style_parts.append("回复简短，一般10-30字")
        else:
            style_parts.append("回复较长")

        emoji_usage = user_style.get("emoji_usage", 0.0)
        if emoji_usage > 0.3:
            style_parts.append("经常使用表情符号")
        elif emoji_usage < 0.1:
            style_parts.append("很少用表情")

        common_particles = user_style.get("common_particles", [])
        if common_particles:
            particles = '、'.join(common_particles[:5])
            style_parts.append(f"喜欢用语气词：{particles}")

        sentence_types = user_style.get("sentence_types", Counter())
        if sentence_types:
            most_common = sentence_types.most_common(1)[0][0]
            type_map = {
                "question": "喜欢提问",
                "exclamation": "语气较强",
                "trailing": "说话留有余地",
                "statement": "陈述为主"
            }
            style_parts.append(type_map.get(most_common, ""))

        punct_avg = user_style.get("punctuation_avg", {})
        if punct_avg.get("tilde", 0) > 0.5:
            style_parts.append("喜欢用波浪号~")
        if punct_avg.get("ellipsis", 0) > 0.3:
            style_parts.append("常用省略号...")
        if punct_avg.get("exclamation", 0) > 0.5:
            style_parts.append("感叹号较多")

        english_ratio = user_style.get("english_ratio", 0)
        if english_ratio > 0.3:
            style_parts.append("中英混用较多")
        elif english_ratio > 0.1:
            style_parts.append("偶尔夹杂英文")

        slang_usage = user_style.get("network_slang_usage", 0)
        if slang_usage > 0.3:
            style_parts.append("喜欢用网络流行语")
            common_slang = user_style.get("common_slang", [])
            if common_slang:
                style_parts.append(f"常用：{'、'.join(common_slang[:3])}")

        formality = user_style.get("formality_score", 0)
        if formality > 0.6:
            style_parts.append("说话比较正式礼貌")
        elif formality < 0.2:
            style_parts.append("说话比较随意")

        humor = user_style.get("humor_score", 0)
        if humor > 0.5:
            style_parts.append("幽默感较强，喜欢开玩笑")
        elif humor > 0.3:
            style_parts.append("有点幽默")

        sentiment = user_style.get("sentiment_score", 0.5)
        if sentiment > 0.7:
            style_parts.append("情绪偏积极正面")
        elif sentiment < 0.3:
            style_parts.append("情绪偏消极")

        active_hours = user_style.get("active_hours", {})
        if isinstance(active_hours, Counter):
            active_hours = dict(active_hours)
        if active_hours:
            top_hours = sorted(active_hours.items(), key=lambda x: x[1], reverse=True)[:3]
            hour_ranges = []
            for hour, _ in top_hours:
                hour = int(hour)
                if 6 <= hour < 12:
                    hour_ranges.append("上午")
                elif 12 <= hour < 18:
                    hour_ranges.append("下午")
                elif 18 <= hour < 24:
                    hour_ranges.append("晚上")
                else:
                    hour_ranges.append("凌晨")
            if hour_ranges:
                style_parts.append(f"活跃时段：{'、'.join(set(hour_ranges))}")

        if style_parts:
            return f"模仿对方说话风格：{'；'.join(style_parts)}。"
        return ""

    def get_sample_messages(self, userid: str, count: int = 3) -> list[str]:
        if userid not in self.styles:
            self._load_user_from_file(userid)
        if userid not in self.styles:
            return []
        # 安全获取 sample_messages，默认为空列表
        return self.styles[userid].get("sample_messages", [])[-count:]

    def clear_user_style(self, userid: str):
        if userid in self.styles:
            del self.styles[userid]

        # 删除文件
        path = self._user_file_path(userid)
        if os.path.exists(path):
            try:
                os.remove(path)
            except Exception as e:
                johalog_logger.error(f"删除用户 {userid} 风格文件失败: {e}")

        self._dirty.discard(userid)
        johalog_logger.info(f"已清除用户 {userid} 的风格数据")

    def get_user_count(self) -> int:
        return len(self.styles)


style_learner = StyleLearner()

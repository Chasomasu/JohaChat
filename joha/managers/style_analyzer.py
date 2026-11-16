"""
用户说话风格特征分析 —— 纯函数，无 IO、无共享状态

从消息文本中提取可量化的风格特征，供 StyleLearner 累积学习。
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

NETWORK_SLANG = [
    '哈哈', 'hh', '233', '笑死', '绝了', '6', '666', '牛', 'nb', 'tql',
    'yyds', '无语', '离谱', '破防', 'emo', '社死', '躺平', '摆烂',
    '卷', '内卷', '摆', '寄', '润', '绷', '孝', '典', '乐', '赢',
    '蚌', '批', 'u1s1', '有一说一', 'srds', '虽然但是', 'awsl',
    'xswl', 'zqsg', 'ssfd', 'dbq', 'nsdd', 'bhys', 'pyq',
]

FORMAL_WORDS = [
    '您', '请问', '麻烦', '感谢', '谢谢', '抱歉', '不好意思',
    '可以', '能否', '是否', '建议', '希望', '期待', '敬请',
    '贵', '敝', '鄙人', '阁下', '先生', '女士',
]

HUMOR_WORDS = [
    '哈哈', '嘿嘿', '233', '笑死', 'xswl', 'lol', 'haha',
    'doge', '滑稽', '手动狗头', '（', '）', '(((', ')))',
]

POSITIVE_WORDS = [
    '好', '棒', '赞', '喜欢', '爱', '开心', '高兴', '不错',
    '优秀', '厉害', '完美', '棒棒', 'nice', 'good', 'great',
    'amazing', 'wonderful', 'happy', 'love',
]

NEGATIVE_WORDS = [
    '不好', '差', '讨厌', '烦', '累', '难过', '伤心', '无语',
    '无聊', '糟糕', '垃圾', 'sad', 'bad', 'tired', 'angry',
    'hate', 'terrible', 'awful',
]

MODAL_PARTICLES = ['嗯', '啊', '吧', '呢', '嘛', '哦', '呀', '哈', '嘿嘿', '哈哈']

EMOJI_PATTERN = re.compile(
    r'[\U0001F600-\U0001F64F\U0001F300-\U0001F5FF'
    r'\U0001F680-\U0001F6FF\u2600-\u26FF\u2700-\u27BF]'
)


def has_emoji(message: str) -> bool:
    return bool(EMOJI_PATTERN.search(message))


def analyze_punctuation(message: str) -> dict[str, int]:
    return {
        "ellipsis": len(re.findall(r'\.{3}|…', message)),
        "comma": message.count(',') + message.count('，'),
        "period": message.count('.') + message.count('。'),
        "exclamation": message.count('!') + message.count('！'),
        "question": message.count('?') + message.count('？'),
        "tilde": message.count('~') + message.count('～'),
    }


def analyze_language_mix(message: str) -> dict[str, float]:
    chinese_chars = len(re.findall(r'[\u4e00-\u9fff]', message))
    english_chars = len(re.findall(r'[a-zA-Z]', message))
    total = chinese_chars + english_chars
    if total == 0:
        return {"chinese_ratio": 1.0, "english_ratio": 0.0}
    return {
        "chinese_ratio": chinese_chars / total,
        "english_ratio": english_chars / total,
    }


def analyze_formality(message: str) -> float:
    formal_count = sum(1 for w in FORMAL_WORDS if w in message)
    return min(formal_count / 3.0, 1.0)


def analyze_humor(message: str) -> float:
    humor_count = sum(1 for w in HUMOR_WORDS if w in message.lower())
    score = min(humor_count / 2.0, 1.0)
    if re.search(r'[!！]{2,}', message):
        score = min(score + 0.3, 1.0)
    if re.search(r'(.)\1{2,}', message):
        score = min(score + 0.2, 1.0)
    return score


def analyze_sentiment(message: str) -> float:
    pos_count = sum(1 for w in POSITIVE_WORDS if w in message.lower())
    neg_count = sum(1 for w in NEGATIVE_WORDS if w in message.lower())
    total = pos_count + neg_count
    if total == 0:
        return 0.5
    return pos_count / total


def extract_vocab(message: str) -> list[str]:
    words = re.findall(r'[\u4e00-\u9fff]+|[a-zA-Z]+', message)
    return [w for w in words if len(w) >= 2][:10]


def analyze_message(message: str) -> dict[str, Any]:
    """提取一条消息的全部风格特征"""
    has_question = '?' in message or '？' in message
    has_exclamation = '!' in message or '！' in message

    if message.endswith('...') or message.endswith('…'):
        sentence_type = "trailing"
    elif has_question:
        sentence_type = "question"
    elif has_exclamation:
        sentence_type = "exclamation"
    else:
        sentence_type = "statement"

    return {
        "length": len(message),
        "has_emoji": has_emoji(message),
        "has_question": has_question,
        "has_exclamation": has_exclamation,
        "lowercase_ratio": sum(1 for c in message if c.islower()) / max(len(message), 1),
        "avg_word_length": sum(len(word) for word in message.split()) / max(len(message.split()), 1),
        "modal_particles": [p for p in MODAL_PARTICLES if p in message],
        "sentence_type": sentence_type,
        "punctuation_style": analyze_punctuation(message),
        "language_mix": analyze_language_mix(message),
        "network_slang": [w for w in NETWORK_SLANG if w in message.lower()],
        "formality": analyze_formality(message),
        "humor": analyze_humor(message),
        "sentiment": analyze_sentiment(message),
        "hour": datetime.now().hour,
        "vocab": extract_vocab(message),
    }

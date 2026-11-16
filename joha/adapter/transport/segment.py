"""
消息段构建器 —— 用于构建 NapCat 数组格式的消息

NapCat 的 message 支持数组格式：
```python
[
    {"type": "text", "data": {"text": "你好，"}},
    {"type": "image", "data": {"file": "https://example.com/pic.png"}},
    {"type": "text", "data": {"text": "这是图片！"}},
]
```
"""

import json
from typing import Any

from ..protocol.interfaces import MessageSegmentType


class MessageSegment:
    """消息段构建器 —— 用于构建 NapCat 数组格式的消息"""

    @staticmethod
    def text(content: str) -> MessageSegmentType:
        """文字消息段"""
        return {"type": "text", "data": {"text": content}}

    @staticmethod
    def image(file: str, summary: str = "") -> MessageSegmentType:
        """图片消息段
        Args:
            file: 图片路径（本地路径或 URL）
            summary: 图片简介（可选，用于加载失败时显示）
        """
        data: dict[str, Any] = {"file": file}
        if summary:
            data["summary"] = summary
        return {"type": "image", "data": data}

    @staticmethod
    def at(qq: int | str) -> MessageSegmentType:
        """@某人消息段"""
        return {"type": "at", "data": {"qq": str(qq)}}

    @staticmethod
    def reply(message_id: int) -> MessageSegmentType:
        """回复消息段"""
        return {"type": "reply", "data": {"id": message_id}}

    @staticmethod
    def face(face_id: int) -> MessageSegmentType:
        """QQ 表情消息段 (face id)"""
        return {"type": "face", "data": {"id": face_id}}

    @staticmethod
    def dice() -> MessageSegmentType:
        """骰子消息段"""
        return {"type": "dice", "data": {}}

    @staticmethod
    def rps() -> MessageSegmentType:
        """猜拳消息段"""
        return {"type": "rps", "data": {}}

    @staticmethod
    def file(file: str, filename: str = "") -> MessageSegmentType:
        """文件消息段
        Args:
            file: 文件路径（本地绝对路径或 URL）
            filename: 显示文件名（可选）
        """
        data: dict[str, Any] = {"file": file}
        if filename:
            data["filename"] = filename
        return {"type": "file", "data": data}

    @staticmethod
    def json_data(data: dict[str, Any] | str) -> MessageSegmentType:
        """JSON 卡片消息段"""
        if isinstance(data, dict):
            data = json.dumps(data, ensure_ascii=False)
        return {"type": "json", "data": {"data": data}}

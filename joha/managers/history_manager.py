"""
历史记录管理器 - JSON 存储版
按用户 QQ 分文件，文件内按群隔离消息
"""
import json
import logging
import os
from collections import Counter
from datetime import datetime, timedelta
from typing import Any

from joha.config.paths import HISTORY_DIR, USERS_DIR
from joha.utils.cache import LRUCache
from joha.utils.fileio import atomic_write_json

logger = logging.getLogger(__name__)

MAX_HISTORY_LENGTH = 2000
CACHE_TTL = 300
STORAGE_DIR = HISTORY_DIR
SCHEMA_VERSION = 2
GLOBAL_GROUP_ID = "global"
# 历史存储分档：学习端 / 回复端
STORE_KINDS = {
    "learn": "history_learn.json",
    "reply": "history_reply.json",
}


class HistoryManager:

    def __init__(self, history_dir: str = "", users_dir: str = ""):
        self.history_dir = history_dir or STORAGE_DIR
        self.users_dir = users_dir or USERS_DIR
        self._cache: LRUCache = LRUCache(capacity=50)
        os.makedirs(self.users_dir, exist_ok=True)
        self._migrate_all_legacy_files()

    def _migrate_all_legacy_files(self) -> None:
        if not os.path.isdir(self.history_dir):
            return
        for name in os.listdir(self.history_dir):
            if not name.startswith("user_") or not name.endswith(".json"):
                continue
            stem = name[len("user_"):-len(".json")]
            suffix = "learn"
            if stem.endswith("_learn"):
                userid = stem[:-len("_learn")]
            elif stem.endswith("_reply"):
                userid = stem[:-len("_reply")]
                suffix = "reply"
            else:
                userid = stem
            source = os.path.join(self.history_dir, name)
            target = os.path.join(self._user_dir(userid), f"history_{suffix}.json")
            try:
                if os.path.exists(target):
                    self._merge_history_files(userid, source, target)
                    os.remove(source)
                else:
                    os.replace(source, target)
            except (OSError, UnicodeError, json.JSONDecodeError) as exc:
                logger.warning("迁移历史文件失败，已保留源文件 %s: %s", source, exc)

    def _merge_history_files(self, userid: str, source: str, target: str) -> None:
        with open(source, encoding="utf-8") as file:
            source_store = self._normalize_store(userid, json.load(file))
        with open(target, encoding="utf-8") as file:
            target_store = self._normalize_store(userid, json.load(file))
        for group_id, group in source_store["groups"].items():
            messages = target_store["groups"].setdefault(group_id, {"messages": []})["messages"]
            known = {(item.get("timestamp"), item.get("message")) for item in messages}
            messages.extend(
                item for item in group.get("messages", [])
                if (item.get("timestamp"), item.get("message")) not in known
            )
            messages.sort(key=lambda item: item.get("timestamp", ""))
            target_store["groups"][group_id]["messages"] = messages[-MAX_HISTORY_LENGTH:]
        target_store["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        atomic_write_json(target, target_store)

    @staticmethod
    def _safe_userid(userid: str) -> str:
        return str(userid).replace("/", "_").replace("\\", "_")

    def _user_dir(self, userid: str) -> str:
        path = os.path.join(self.users_dir, self._safe_userid(userid))
        os.makedirs(path, exist_ok=True)
        return path

    def _migrate_legacy_file(self, userid: str, suffix: str, target: str) -> None:
        legacy = os.path.join(self.history_dir, f"user_{self._safe_userid(userid)}_{suffix}.json")
        if not os.path.exists(target) and os.path.exists(legacy):
            os.replace(legacy, target)

    def _store_path(self, userid: str, kind: str) -> str:
        path = os.path.join(self._user_dir(userid), STORE_KINDS[kind])
        self._migrate_legacy_file(userid, kind, path)
        return path

    def _empty_store(self, userid: str) -> dict[str, Any]:
        return {
            "version": SCHEMA_VERSION,
            "user_id": str(userid),
            "updated_at": "",
            "groups": {},
        }

    def _normalize_group_id(self, group_id: str | None) -> str:
        return str(group_id) if group_id else GLOBAL_GROUP_ID

    def _normalize_record(self, record: dict[str, Any], group_id: str) -> dict[str, Any]:
        # 解析并校验时间戳，支持多种格式；若无效则使用当前时间；若为未来时间则修正为当前时间
        raw_ts = record.get("timestamp")
        ts = None
        if raw_ts:
            ts = self._parse_timestamp(str(raw_ts))
        if not ts:
            ts = datetime.now()
        # 如果时间在未来，则修正为现在
        now = datetime.now()
        if ts > now:
            ts = now

        item = {
            "timestamp": ts.strftime("%Y-%m-%d %H:%M:%S"),
            "group_id": str(record.get("group_id") or group_id),
            "message": str(record.get("message") or ""),
        }
        if record.get("response"):
            item["response"] = str(record.get("response"))
        return item

    def _parse_timestamp(self, ts_str: str) -> datetime | None:
        """
        尝试解析时间字符串，支持常见格式，失败返回 None
        """
        if not ts_str:
            return None
        # 常见格式尝试
        fmts = ["%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"]
        for f in fmts:
            try:
                return datetime.strptime(ts_str, f)
            except Exception:
                continue
        # 尝试 ISO 8601
        try:
            return datetime.fromisoformat(ts_str)
        except Exception:
            return None

    def _normalize_records(self, records: Any, group_id: str) -> list[dict[str, Any]]:
        if not isinstance(records, list):
            return []
        normalized = []
        for record in records:
            if isinstance(record, dict):
                item = self._normalize_record(record, group_id)
                if item["message"]:
                    normalized.append(item)
        return normalized[-MAX_HISTORY_LENGTH:]

    def _normalize_store(self, userid: str, data: Any) -> dict[str, Any]:
        store = self._empty_store(userid)
        groups: dict[str, list[dict[str, Any]]] = {}

        if isinstance(data, dict) and isinstance(data.get("groups"), dict):
            for group_id, group_data in data["groups"].items():
                gid = self._normalize_group_id(group_id)
                if isinstance(group_data, dict):
                    records = group_data.get("messages", [])
                else:
                    records = group_data
                groups[gid] = self._normalize_records(records, gid)
            store["updated_at"] = str(data.get("updated_at") or "")
        elif isinstance(data, dict):
            for group_id, records in data.items():
                if group_id in {"version", "user_id", "updated_at"}:
                    continue
                gid = self._normalize_group_id(group_id)
                groups[gid] = self._normalize_records(records, gid)
        elif isinstance(data, list):
            for record in data:
                if not isinstance(record, dict):
                    continue
                gid = self._normalize_group_id(record.get("group_id"))
                groups.setdefault(gid, []).append(self._normalize_record(record, gid))
            for gid in list(groups.keys()):
                groups[gid] = groups[gid][-MAX_HISTORY_LENGTH:]

        store["groups"] = {gid: {"messages": records} for gid, records in groups.items() if records}
        return store

    def _read_store(self, userid: str, store_path: str) -> dict[str, Any]:
        path = store_path
        if not os.path.exists(path):
            return self._empty_store(userid)
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            return self._normalize_store(userid, data)
        except Exception as e:
            logger.error(f"读取历史记录失败 {userid}: {e}")
            return self._empty_store(userid)

    def _write_store(self, userid: str, store: dict[str, Any], store_path: str) -> bool:
        path = store_path
        try:
            normalized = self._normalize_store(userid, store)
            normalized["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            atomic_write_json(path, normalized)
            return True
        except Exception as e:
            logger.error(f"保存历史记录失败 {userid}: {e}")
            return False

    def _read_kind(self, userid: str, kind: str) -> dict[str, list[dict[str, Any]]]:
        store = self._read_store(userid, self._store_path(userid, kind))
        return {
            group_id: self._normalize_records(group_data.get("messages", []), group_id)
            for group_id, group_data in store.get("groups", {}).items()
        }

    def _write_kind(
        self,
        userid: str,
        history: dict[str, list[dict[str, Any]]],
        kind: str,
    ) -> bool:
        store = self._empty_store(userid)
        store["groups"] = {
            self._normalize_group_id(group_id): {"messages": self._normalize_records(records, str(group_id))}
            for group_id, records in history.items()
        }
        return self._write_store(userid, store, self._store_path(userid, kind))

    def _invalidate_user_cache(self, userid: str, group_id: str | None = None):
        userid_str = str(userid)
        prefixes = [f"history_{userid_str}_all_"]
        if group_id is not None:
            prefixes.append(f"history_{userid_str}_{self._normalize_group_id(group_id)}_")
        for key in list(self._cache.cache.keys()):
            if any(key.startswith(prefix) for prefix in prefixes):
                self._cache.delete(key)

    def load_history(self, userid: str, group_id: str | None = None, limit: int = None) -> list[dict[str, Any]]:
        """从学习文件读取历史上下文

        Args:
            userid: 用户 ID
            group_id: 群 ID（可选，None 则加载所有群）
            limit: 返回的最大消息数（None 则不限制，默认 None）
        """
        userid_str = str(userid)
        gid = self._normalize_group_id(group_id) if group_id is not None else "all"
        cache_key = f"history_{userid_str}_{gid}_{limit}"

        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        all_history = self._read_kind(userid_str, "learn")
        if group_id is not None:
            history = all_history.get(self._normalize_group_id(group_id), [])
        else:
            history = []
            for records in all_history.values():
                history.extend(records)
            def _sort_key(rec: dict[str, Any]):
                ts = rec.get("timestamp", "")
                dt = self._parse_timestamp(ts) or datetime.strptime("1970-01-01 00:00:00", "%Y-%m-%d %H:%M:%S")
                return dt
            history.sort(key=_sort_key)

        # 应用限制：取最近的 N 条
        if limit is not None and limit > 0:
            history = history[-limit:]

        self._cache.set(cache_key, history, ttl=CACHE_TTL)
        return history

    def save_history(self, userid: str, history: dict[str, list[dict[str, Any]]]) -> bool:
        """保存学习历史（兼容旧接口，实际写入学习文件）"""
        userid_str = str(userid)
        ok = self._write_kind(userid_str, history, "learn")
        self._invalidate_user_cache(userid_str)
        return ok

    def _append_message(
        self,
        userid: str,
        message: str,
        group_id: str | None,
        kind: str,
        response: str | None = None,
    ) -> None:
        userid_str = str(userid)
        gid = self._normalize_group_id(group_id)
        all_history = self._read_kind(userid_str, kind)
        all_history.setdefault(gid, [])

        messages = message.split('\n') if '\n' in message else [message]
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        for msg in messages:
            text = msg.strip()
            if text:
                record = {
                    "timestamp": now,
                    "group_id": gid,
                    "message": text,
                }
                if response:
                    record["response"] = response
                all_history[gid].append(record)

        all_history[gid] = all_history[gid][-MAX_HISTORY_LENGTH:]
        self._write_kind(userid_str, all_history, kind)
        self._invalidate_user_cache(userid_str, group_id=group_id)

    def add_learn_message(self, userid: str, message: str,
                          group_id: str | None = None) -> list[dict[str, Any]]:
        """学习端写入：记录用户消息到学习文件"""
        self._append_message(userid, message, group_id, "learn")
        return self.load_history(userid, group_id=group_id)

    def add_reply_message(self, userid: str, message: str,
                          group_id: str | None = None,
                          response: str | None = None) -> list[dict[str, Any]]:
        """回复端写入：记录回复到回复文件"""
        self._append_message(userid, message, group_id, "reply", response)
        gid = self._normalize_group_id(group_id)
        return self._read_kind(str(userid), "reply").get(gid, [])

    def add_message(self, userid: str, message: str,
                    group_id: str | None = None,
                    response: str | None = None) -> list[dict[str, Any]]:
        """兼容旧接口：无 response 走学习，有 response 走回复"""
        if response:
            self.add_reply_message(userid, message, group_id=group_id, response=response)
            return self.load_history(userid, group_id=group_id)
        return self.add_learn_message(userid, message, group_id=group_id)

    def clear_history(self, userid: str, group_id: str | None = None) -> bool:
        userid_str = str(userid)
        try:
            if group_id is not None:
                all_history = self._read_kind(userid_str, "learn")
                gid = self._normalize_group_id(group_id)
                if gid in all_history:
                    del all_history[gid]
                self._write_kind(userid_str, all_history, "learn")
                logger.info(f"已清空用户 {userid_str} 在群组 {gid} 的学习记录")
            else:
                learn_path = self._store_path(userid_str, "learn")
                if os.path.exists(learn_path):
                    os.remove(learn_path)
                logger.info(f"已清空用户 {userid_str} 的所有学习记录")

            self._invalidate_user_cache(userid_str, group_id=group_id)
            return True
        except Exception as e:
            logger.error(f"清空历史记录失败 {userid_str}: {e}")
            return False

    def get_recent_history(self, userid: str, limit: int = 10,
                           group_id: str | None = None) -> list[dict[str, Any]]:
        history = self.load_history(userid, group_id=group_id)
        return history[-limit:]

    def has_history(self, userid: str) -> bool:
        return any(self._read_kind(str(userid), "learn").values())

    def cleanup_old_entries(self, userid: str, max_age_days: int = 7) -> int:
        userid_str = str(userid)
        cutoff = datetime.now() - timedelta(days=max_age_days)
        all_history = self._read_kind(userid_str, "learn")
        total_removed = 0

        for group_id, records in all_history.items():
            kept = []
            removed = 0
            for record in records:
                ts = record.get("timestamp", "")
                try:
                    dt = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")
                except Exception:
                    kept.append(record)
                    continue
                if dt < cutoff:
                    removed += 1
                else:
                    kept.append(record)

            if removed > 0:
                all_history[group_id] = kept
                total_removed += removed
                logger.info(f"清理用户 {userid_str} 在群组 {group_id} 的 {removed} 条旧记录")

        if total_removed > 0:
            self._write_kind(userid_str, all_history, "learn")
            self._invalidate_user_cache(userid_str)
            logger.info(f"总共清理用户 {userid_str} 的 {total_removed} 条旧记录")

        return total_removed

    def get_storage_stats(self) -> dict[str, Any]:
        stats = {
            "user_count": 0,
            "record_count": 0,
            "group_count": 0,
            "top_groups": [],
            "storage_size_kb": 0.0,
        }
        try:
            group_counter = Counter()
            for userid in os.listdir(self.users_dir):
                path = os.path.join(self.users_dir, userid, "history_learn.json")
                if not os.path.isfile(path):
                    continue
                stats["user_count"] += 1
                stats["storage_size_kb"] += os.path.getsize(path) / 1024
                with open(path, encoding="utf-8") as f:
                    store = self._normalize_store(userid, json.load(f))
                for group_id, group_data in store.get("groups", {}).items():
                    records = group_data.get("messages", [])
                    stats["record_count"] += len(records)
                    if group_id != GLOBAL_GROUP_ID:
                        group_counter[group_id] += len(records)
            stats["storage_size_kb"] = round(stats["storage_size_kb"], 1)
            stats["group_count"] = len(group_counter)
            stats["top_groups"] = group_counter.most_common(3)
            return stats
        except Exception as e:
            logger.error(f"获取历史统计失败: {e}")
            return stats


history_manager = HistoryManager()


def load_history(userid: str, group_id: str | None = None, limit: int = None) -> list[dict[str, Any]]:
    return history_manager.load_history(userid, group_id=group_id, limit=limit)


def save_history(userid: str, history: dict[str, list[dict[str, Any]]]) -> bool:
    return history_manager.save_history(userid, history)


def add_message_to_history(userid: str, message: str,
                          group_id: str | None = None) -> list[dict[str, Any]]:
    return history_manager.add_message(userid, message, group_id=group_id)

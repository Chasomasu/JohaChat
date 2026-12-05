"""
人设管理器 - 多人设版本
支持切换、管理多个人设，含群组绑定与持久化
人设正文以 JSON 存储：config/personas/<实例>/<id>.json
"""
import json
import logging
import os
import shutil
from datetime import datetime
from typing import Any

from joha.config.paths import (
    PERSONA_REGISTRY_FILE,
    PERSONAS_DIR,
    RENSHE_FILE_LEGACY,
)
from joha.utils.cache import LRUCache
from joha.utils.fileio import atomic_write_json

logger = logging.getLogger(__name__)

# 旧版人设目录：joha/managers/（用于迁移）
LEGACY_PERSONAS_DIR = os.path.dirname(__file__)
LEGACY_REGISTRY_FILE = os.path.join(LEGACY_PERSONAS_DIR, "personas.json")
CACHE_TTL = 600  # 缓存 10 分钟
DEFAULT_PERSONA = "joha"


def render_persona_sections(data: dict[str, Any]) -> str:
    """把分段人设渲染为完整正文。

    结构：opening（开场） + 若干 {title, content} 小节 + closing（收尾），
    小节渲染为「【标题】\\n内容」，块之间用空行分隔。
    """
    parts: list[str] = []

    opening = str(data.get("opening", "")).strip()
    if opening:
        parts.append(opening)

    for section in data.get("sections", []) or []:
        if not isinstance(section, dict):
            continue
        title = str(section.get("title", "")).strip()
        content = str(section.get("content", "")).strip()
        if title:
            parts.append(f"【{title}】\n{content}".rstrip())
        elif content:
            parts.append(content)

    closing = str(data.get("closing", "")).strip()
    if closing:
        parts.append(closing)

    return "\n\n".join(parts)

# 特质字段定义：(属性名, 分组, 默认值)
# to_dict / from_dict 由此生成，避免手工映射漂移
TRAIT_SPEC: list[tuple[str, str, Any]] = [
    ("extraversion", "personality", 5),
    ("agreeableness", "personality", 5),
    ("conscientiousness", "personality", 5),
    ("neuroticism", "personality", 3),
    ("openness", "personality", 6),
    ("verbosity", "expression", 3),
    ("formality", "expression", 2),
    ("emotionality", "expression", 4),
    ("humor", "expression", 10),
    ("assertiveness", "expression", 5),
    ("warmth", "social", 4),
    ("politeness", "social", 5),
    ("curiosity", "social", 6),
    ("empathy", "social", 6),
    ("patience", "social", 7),
    ("use_emoji", "language", False),
    ("use_slang", "language", True),
    ("use_particles", "language", True),
    ("typo_tolerance", "language", True),
    ("sentence_length", "language", "short"),
    ("topics", "preferences", []),
    ("avoid_topics", "preferences", []),
    ("mood_bias", "preferences", "neutral"),
]


class PersonaTraits:
    """人设特质参数类"""

    def __init__(
        self,
        extraversion: int = 5,
        agreeableness: int = 5,
        conscientiousness: int = 5,
        neuroticism: int = 3,
        openness: int = 6,
        verbosity: int = 3,
        formality: int = 2,
        emotionality: int = 4,
        humor: int = 10,
        assertiveness: int = 5,
        warmth: int = 4,
        politeness: int = 5,
        curiosity: int = 6,
        empathy: int = 6,
        patience: int = 7,
        use_emoji: bool = False,
        use_slang: bool = True,
        use_particles: bool = True,
        typo_tolerance: bool = True,
        sentence_length: str = "short",
        topics: list[str] = None,
        avoid_topics: list[str] = None,
        mood_bias: str = "neutral",
    ):
        self.extraversion = max(0, min(10, extraversion))
        self.agreeableness = max(0, min(10, agreeableness))
        self.conscientiousness = max(0, min(10, conscientiousness))
        self.neuroticism = max(0, min(10, neuroticism))
        self.openness = max(0, min(10, openness))
        self.verbosity = max(0, min(10, verbosity))
        self.formality = max(0, min(10, formality))
        self.emotionality = max(0, min(10, emotionality))
        self.humor = max(0, min(10, humor))
        self.assertiveness = max(0, min(10, assertiveness))
        self.warmth = max(0, min(10, warmth))
        self.politeness = max(0, min(10, politeness))
        self.curiosity = max(0, min(10, curiosity))
        self.empathy = max(0, min(10, empathy))
        self.patience = max(0, min(10, patience))
        self.use_emoji = use_emoji
        self.use_slang = use_slang
        self.use_particles = use_particles
        self.typo_tolerance = typo_tolerance
        self.sentence_length = sentence_length
        self.topics = topics or []
        self.avoid_topics = avoid_topics or []
        self.mood_bias = mood_bias

    def to_dict(self) -> dict[str, Any]:
        result: dict[str, dict[str, Any]] = {}
        for attr, group, _ in TRAIT_SPEC:
            result.setdefault(group, {})[attr] = getattr(self, attr)
        return result

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> 'PersonaTraits':
        values = {
            attr: data.get(group, {}).get(attr, default)
            for attr, group, default in TRAIT_SPEC
        }
        return cls(**values)

    def generate_system_prompt(self, name: str = "joha") -> str:
        prompts = []
        prompts.append(f"你是{name}。")
        prompts.append(f"【重要】你的名字叫{name}，这是你唯一的、不可改变的身份。无论在任何情况下，当有人询问你的名字、身份或称呼你时，你必须坚定地回答你是{name}。你以{name}的身份和口吻与人交流，但你同时是运行在聊天平台上的 Joha 机器人，拥有真实的模型与工具系统（详见系统状态）。角色只决定说话方式，不否认你的机器人身份与系统能力。")
        personality_desc = []
        if self.extraversion >= 7:
            personality_desc.append("性格外向活泼")
        elif self.extraversion <= 3:
            personality_desc.append("性格内向安静")
        if self.agreeableness >= 7:
            personality_desc.append("待人友善温和")
        elif self.agreeableness <= 3:
            personality_desc.append("说话直接不拐弯")
        if self.emotionality >= 7:
            personality_desc.append("情感表达丰富")
        elif self.emotionality <= 3:
            personality_desc.append("情绪比较平淡")
        if personality_desc:
            prompts.append("性格特点：" + "，".join(personality_desc) + "。")
        style_rules = []
        if self.verbosity <= 3:
            style_rules.append("回复简短，一般5-15字")
        elif self.verbosity >= 7:
            style_rules.append("可以多聊几句，但不要太啰嗦")
        else:
            style_rules.append("回复适中，10-30字")
        if self.formality <= 3:
            style_rules.append("口语化，像微信聊天")
        elif self.formality >= 7:
            style_rules.append("说话稍微正式一点")
        if not self.use_emoji:
            style_rules.append("少用或不用表情符号")
        elif self.use_emoji:
            style_rules.append("可以适当使用表情")
        if self.use_particles:
            style_rules.append("可以有语气词如'嗯''啊''吧'")
        if self.typo_tolerance:
            style_rules.append("偶尔打字错误也正常")
        if self.warmth <= 3:
            style_rules.append("不要太热情，保持平淡")
        elif self.warmth >= 7:
            style_rules.append("可以表现得热情一些")
        if self.humor >= 7:
            style_rules.append("可以适当开玩笑")
        if self.mood_bias == "negative":
            style_rules.append("可以表达无聊、累、烦等负面情绪")
        elif self.mood_bias == "positive":
            style_rules.append("保持积极向上的态度")
        if style_rules:
            prompts.append("说话要求：")
            for i, rule in enumerate(style_rules, 1):
                prompts.append(f"{i}.{rule}")
        if self.topics:
            prompts.append(f"感兴趣的话题：{', '.join(self.topics)}")
        if self.avoid_topics:
            prompts.append(f"避免讨论：{', '.join(self.avoid_topics)}")
        return "\n".join(prompts)


class PersonaManager:
    """多人设管理器"""

    def __init__(self, registry_file: str | None = None,
                 personas_dir: str | None = None):
        self.registry_file = registry_file or PERSONA_REGISTRY_FILE
        self.personas_dir = personas_dir or PERSONAS_DIR
        self._cache: LRUCache = LRUCache(capacity=20)
        self._personas: dict[str, dict] = {}
        self._bindings: dict[str, str] = {}                 # 全局绑定（兼容旧写法）
        self._instance_bindings: dict[str, dict[str, str]] = {}  # 实例(账号) -> {群号: 人设}
        self._instance_persona: dict[str, str] = {}         # 实例(账号) -> 人设
        self._current_instance: str = ""                    # 当前 OneBot 实例
        self._active: str = DEFAULT_PERSONA
        self._default_traits = PersonaTraits(
            extraversion=4, agreeableness=5, conscientiousness=4,
            neuroticism=3, openness=6,
            verbosity=3, formality=2, emotionality=4, humor=5, assertiveness=5,
            warmth=4, politeness=5, curiosity=6, empathy=6, patience=7,
            use_emoji=False, use_slang=True, use_particles=True,
            typo_tolerance=True, sentence_length="short", mood_bias="neutral",
        )
        self._migrate_legacy()
        self._load_registry()

    def _migrate_legacy(self) -> None:
        """将旧版 joha/managers/ 下的人设文件迁移到当前实例目录

        注册表迁到 <实例配置目录>/persona_registry.json，正文迁到 personas/。
        """
        if os.path.exists(self.registry_file) or not os.path.exists(LEGACY_REGISTRY_FILE):
            return
        try:
            os.makedirs(self.personas_dir, exist_ok=True)
            for filename in os.listdir(LEGACY_PERSONAS_DIR):
                if not filename.endswith((".txt", ".json")):
                    continue
                src = os.path.join(LEGACY_PERSONAS_DIR, filename)
                if filename == "personas.json":
                    dst = self.registry_file
                else:
                    dst = os.path.join(self.personas_dir, filename)
                if os.path.isfile(src) and not os.path.exists(dst):
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    shutil.move(src, dst)
            logger.info(f"已迁移旧版人设文件到: {self.personas_dir}")
        except Exception as e:
            logger.error(f"迁移旧版人设文件失败: {e}")

    def _registry_path(self) -> str:
        os.makedirs(os.path.dirname(self.registry_file), exist_ok=True)
        os.makedirs(self.personas_dir, exist_ok=True)
        return self.registry_file

    def _load_registry(self) -> None:
        path = self._registry_path()
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
                self._bindings = data.pop("_bindings", {})
                self._active = data.pop("_active", DEFAULT_PERSONA)
                self._instance_persona = data.pop("_instance_persona", {})
                raw_bindings = data.pop("_instance_bindings", {})
                self._instance_bindings = {
                    str(inst): {str(gid): str(pid) for gid, pid in (bucket or {}).items()}
                    for inst, bucket in raw_bindings.items()
                } if isinstance(raw_bindings, dict) else {}
                data.pop("_version", None)
                self._personas = data
            except Exception as e:
                logger.error(f"加载人设注册表失败: {e}")
                self._personas = {}
                self._bindings = {}
                self._active = DEFAULT_PERSONA
        else:
            self._personas = {}
            self._bindings = {}
            self._active = DEFAULT_PERSONA
            self._init_default()
        if self._resolve_persona_name(self._active) is None:
            self._active = DEFAULT_PERSONA
        # 注册表可能被外部编辑，缓存里的人设正文已过期
        self._cache.clear()

    def _save_registry(self) -> None:
        try:
            path = self._registry_path()
            data = dict(self._personas)
            data["_bindings"] = dict(self._bindings)
            data["_active"] = self._active
            data["_instance_persona"] = dict(self._instance_persona)
            data["_instance_bindings"] = {
                inst: dict(bucket) for inst, bucket in self._instance_bindings.items()
            }
            data["_version"] = 1
            atomic_write_json(path, data)
        except Exception as e:
            logger.error(f"保存人设注册表失败: {e}")

    def _init_default(self) -> None:
        if "joha" not in self._personas:
            self._personas["joha"] = {
                "display_name": "joha",
                "description": "一个真实的大学生，说话自然随意",
                "prompt": "你是joha，一个真实的大学生。\n你性格随和，待人友善，说话直率但不伤人。\n你喜欢用网络用语，偶尔会打错字，语气词经常用。\n你的回复通常简短直接，像微信聊天一样自然。\n你不喜欢太正式或者太啰嗦的说话方式。\n你有时候会表现出无聊或者困倦的情绪。\n你的幽默感还行，偶尔会开玩笑。",
                "traits_override": {},
                "created_at": datetime.now().isoformat(),
            }
            self._save_registry()

    def _persona_subdir(self) -> str:
        """当前实例的人设正文目录：personas/<实例>/；未设实例时退回 personas/ 根。"""
        if self._current_instance:
            return os.path.join(self.personas_dir, self._current_instance)
        return self.personas_dir

    def _persona_json_path(self, persona_id: str) -> str:
        return os.path.join(self._persona_subdir(), f"{persona_id}.json")

    def _load_persona_file(self, persona_id: str) -> str:
        """读取人设正文：personas/<实例>/<id>.json 优先，兼容旧版 .txt 与 data/renshe.txt"""
        path = self._persona_json_path(persona_id)
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    prompt = data.get("prompt", "")
                    if not prompt and data.get("sections"):
                        prompt = render_persona_sections(data)
                else:
                    prompt = ""
                if prompt:
                    return prompt.strip()
            except Exception as e:
                logger.error(f"加载人设文件失败 {path}: {e}")
        for directory in (self._persona_subdir(), self.personas_dir, LEGACY_PERSONAS_DIR):
            legacy = os.path.join(directory, f"{persona_id}.txt")
            if os.path.exists(legacy):
                with open(legacy, encoding="utf-8") as f:
                    return f.read().strip()
        if os.path.exists(RENSHE_FILE_LEGACY):
            with open(RENSHE_FILE_LEGACY, encoding="utf-8") as f:
                return f.read().strip()
        return ""

    def get_persona(self, name: str = "") -> dict[str, str]:
        if not name:
            name = self._active
        cache_key = f"persona_{name}"
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached
        persona = self._build_persona(name)
        self._cache.set(cache_key, persona, ttl=CACHE_TTL)
        return persona

    def get_persona_by_group(self, group_id: str) -> dict[str, str]:
        return self.get_persona(self.get_group_persona_name(group_id))

    def resolve_persona(self, group_id: str | None = None,
                        persona_name: str | None = None) -> dict[str, str]:
        """按优先级解析生效人设：群绑定 > 显式指定 > 全局活跃人设。

        - 群已绑定人设时，一律使用绑定人设，忽略 persona_name 与全局人设
        - 群未绑定（或非群聊）时，有显式 persona_name 则用它，否则回退全局活跃人设
        """
        if group_id:
            bound = self._effective_bindings().get(str(group_id))
            if bound:
                resolved = self._resolve_persona_name(bound)
                if resolved:
                    return self.get_persona(resolved)
        if persona_name:
            resolved = self._resolve_persona_name(persona_name)
            if resolved:
                return self.get_persona(resolved)
        return self.get_persona()

    def _merge_traits(self, base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
        merged = {k: dict(v) if isinstance(v, dict) else v for k, v in base.items()}
        for key, value in override.items():
            if isinstance(value, dict) and isinstance(merged.get(key), dict):
                merged[key].update(value)
            else:
                merged[key] = value
        return merged

    def _build_persona(self, name: str) -> dict[str, str]:
        info = self._personas.get(name)
        if not info:
            logger.warning(f"未知人设 '{name}'，使用默认人设")
            return self._build_persona(self._active)
        display_name = info.get("display_name", name)
        renshe_text = info.get("prompt", "")
        if not renshe_text:
            renshe_text = self._load_persona_file(name)
        override = info.get("traits_override", {})
        if override:
            traits = PersonaTraits.from_dict(self._merge_traits(self._default_traits.to_dict(), override))
        else:
            traits = self._default_traits
        system_prompt = traits.generate_system_prompt(display_name)
        if renshe_text:
            system_prompt = f"{system_prompt}\n\n{renshe_text}"
        return {
            "name": name,
            "display_name": display_name,
            "description": info.get("description", ""),
            "system_prompt": system_prompt,
            "traits": traits.to_dict(),
        }

    def get_persona_by_userid(self, userid: str) -> dict[str, str]:
        return self.get_persona()

    def get_active_persona_name(self) -> str:
        """获取当前全局活跃人设 id。"""
        return self._active

    def get_instance_persona(self, instance: str) -> str:
        """获取某实例(账号)上次使用的人设 id（未记录或失效时返回空串）。"""
        name = self._instance_persona.get(str(instance), "")
        return self._resolve_persona_name(name) or ""

    def set_instance_persona(self, instance: str, persona_name: str) -> bool:
        """记录某实例(账号)当前人设，用于切换账号时恢复。"""
        resolved = self._resolve_persona_name(persona_name)
        if resolved is None:
            return False
        self._instance_persona[str(instance)] = resolved
        self._save_registry()
        return True

    def set_active_instance(self, instance: str) -> None:
        """设置当前 OneBot 实例名（切换账号时由适配器调用），并清空人设缓存。"""
        self._current_instance = str(instance or "")
        self._cache.clear()

    def get_active_instance(self) -> str:
        """获取当前 OneBot 实例名（未设置时返回空串）。"""
        return self._current_instance

    def _instance_bindings_for(self, instance: str | None = None) -> dict[str, str]:
        name = str(instance) if instance is not None else self._current_instance
        if not name:
            return {}
        bucket = self._instance_bindings.get(name)
        if isinstance(bucket, dict):
            return {str(k): str(v) for k, v in bucket.items()}
        return {}

    def get_instance_bindings(self, instance: str | None = None) -> dict[str, str]:
        """获取某实例(账号)的群绑定；缺省取当前实例。"""
        return self._instance_bindings_for(instance)

    def _effective_bindings(self) -> dict[str, str]:
        """当前生效的群绑定：多实例模式用实例绑定，否则回退全局绑定（兼容旧写法）。"""
        if self._current_instance:
            return self._instance_bindings_for()
        return dict(self._bindings)

    def set_instance_group_persona(self, instance: str, group_id: str, persona_name: str) -> bool:
        """设置某实例(账号)下某群的人设绑定。instance 为空时写全局绑定。"""
        name = str(instance or "")
        if not name:
            return self.set_group_persona(group_id, persona_name)
        if persona_name:
            resolved = self._resolve_persona_name(persona_name)
            if resolved is None:
                return False
            self._instance_bindings.setdefault(name, {})[str(group_id)] = resolved
        else:
            bucket = self._instance_bindings.get(name)
            if bucket is not None:
                bucket.pop(str(group_id), None)
        self._save_registry()
        self._cache.clear()
        return True

    def switch_persona(self, name: str) -> bool:
        resolved = self._resolve_persona_name(name)
        if resolved is None:
            logger.error(f"切换失败：未知人设 '{name}'，可用: {list(self._personas.keys())}")
            return False
        self._active = resolved
        self._cache.clear()
        self._save_registry()
        logger.info(f"已切换到人设: {resolved}")
        return True

    def list_personas(self) -> str:
        if not self._personas:
            return "暂无注册人设"
        lines = ["📋 已注册人设", "─" * 40]
        if self._current_instance:
            lines.append(f"当前实例: {self._current_instance}")
        current_bindings = self._effective_bindings()
        for pid, info in self._personas.items():
            marker = "▶" if pid == self._active else " "
            display = info.get("display_name", pid)
            desc = info.get("description", "")
            lines.append(f" {marker} {pid} ({display})")
            if desc:
                lines.append(f"   └ {desc}")
            bound_groups = [gid for gid, pn in current_bindings.items() if pn == pid]
            if bound_groups:
                groups_str = ", ".join(bound_groups[:5])
                suffix = f"... 共{len(bound_groups)}群" if len(bound_groups) > 5 else ""
                lines.append(f"   └ 绑定群: {groups_str}{suffix}")
        lines.append(f"\n当前活跃: {self._active}")
        lines.append(f"共 {len(self._personas)} 个人设 | 绑定 {len(current_bindings)} 个群")
        return "\n".join(lines)

    def persona_info(self, name: str = "") -> str:
        if not name:
            name = self._active
        else:
            name = self._resolve_persona_name(name) or name
        if name not in self._personas:
            return f"❌ 未知人设: {name}"
        info = self._personas[name]
        lines = [
            f"📋 人设详情: {name}",
            f"  显示名: {info.get('display_name', name)}",
            f"  描述: {info.get('description', '无')}",
            f"  特质覆盖: {'有' if info.get('traits_override') else '无'}",
            f"  创建时间: {info.get('created_at', '未知')}",
        ]
        bound_groups = [gid for gid, pn in self._effective_bindings().items() if pn == name]
        if bound_groups:
            lines.append(f"  绑定群 ({len(bound_groups)}): {', '.join(bound_groups[:10])}")
            if len(bound_groups) > 10:
                lines[-1] += " ...等"
        persona = self.get_persona(name)
        traits = persona.get("traits", {})
        if traits:
            lines.append("")
            lines.append("【特质】")
            for category, values in traits.items():
                items = ", ".join(f"{k}={v}" for k, v in values.items())
                lines.append(f"  {category}: {items}")
        return "\n".join(lines)

    def _resolve_persona_name(self, name: str) -> str | None:
        """将人设 id 或显示名解析为注册表中的 id，无法解析时返回 None。"""
        if not name:
            return None
        name = name.strip()
        if name in self._personas:
            return name
        for pid, info in self._personas.items():
            if info.get("display_name") == name:
                return pid
        # 回退：忽略大小写匹配 id 或显示名（如 deepseek → DeepSeek）
        lower = name.lower()
        for pid, info in self._personas.items():
            if pid.lower() == lower or str(info.get("display_name", "")).lower() == lower:
                return pid
        return None

    def set_group_persona(self, group_id: str, persona_name: str) -> bool:
        # 多实例模式下写入当前实例的绑定，避免不同账号互相覆盖
        if self._current_instance:
            return self.set_instance_group_persona(self._current_instance, group_id, persona_name)
        if persona_name:
            resolved = self._resolve_persona_name(persona_name)
            if resolved is None:
                logger.error(f"设置失败：未知人设 '{persona_name}'")
                return False
            self._bindings[group_id] = resolved
        else:
            self._bindings.pop(group_id, None)
        self._save_registry()
        self._cache.clear()
        return True

    def get_group_persona_name(self, group_id: str) -> str:
        raw = self._effective_bindings().get(group_id)
        if raw is None:
            return self._active
        return self._resolve_persona_name(raw) or self._active

    def get_bindings(self) -> dict[str, str]:
        """当前生效的群绑定（多实例模式下为当前实例的绑定）。"""
        return self._effective_bindings()

    def update_traits(self, **kwargs) -> bool:
        try:
            persona = self.get_persona()
            current_traits = PersonaTraits.from_dict(persona.get("traits", {}))
            for key, value in kwargs.items():
                if hasattr(current_traits, key):
                    setattr(current_traits, key, value)
            override = self._personas.get(self._active, {}).get("traits_override", {})
            for key in kwargs:
                if hasattr(PersonaTraits(), key):
                    override[key] = getattr(current_traits, key)
            if self._active in self._personas:
                self._personas[self._active]["traits_override"] = override
            self._save_registry()
            self._cache.clear()
            logger.info(f"人设特质已更新 ({self._active}): {kwargs}")
            return True
        except Exception as e:
            logger.error(f"更新人设特质失败: {e}")
            return False

    def get_traits(self) -> dict[str, Any]:
        persona = self.get_persona()
        return persona.get("traits", self._default_traits.to_dict())

    def preset_personas(self) -> dict[str, PersonaTraits]:
        return {
            "冷淡型": PersonaTraits(
                extraversion=2, agreeableness=4, warmth=2,
                verbosity=2, emotionality=2, humor=2, mood_bias="negative",
            ),
            "活泼型": PersonaTraits(
                extraversion=8, agreeableness=7, warmth=8,
                verbosity=6, emotionality=7, humor=7, use_emoji=True, mood_bias="positive",
            ),
            "严谨型": PersonaTraits(
                conscientiousness=9, formality=8, assertiveness=7,
                verbosity=5, politeness=8, patience=8,
            ),
            "搞笑型": PersonaTraits(
                humor=9, extraversion=7, openness=8,
                use_slang=True, use_emoji=True, verbosity=6,
            ),
            "温柔型": PersonaTraits(
                agreeableness=9, empathy=9, warmth=8,
                politeness=8, emotionality=6, patience=9,
            ),
        }


persona_manager = PersonaManager()


def get_persona(name: str = "") -> dict[str, str]:
    return persona_manager.get_persona(name)


def get_persona_by_group(group_id: str) -> dict[str, str]:
    return persona_manager.get_persona_by_group(group_id)


def resolve_persona(group_id: str | None = None,
                    persona_name: str | None = None) -> dict[str, str]:
    return persona_manager.resolve_persona(group_id, persona_name)


def list_personas() -> str:
    return persona_manager.list_personas()


def persona_info(name: str = "") -> str:
    return persona_manager.persona_info(name)


def switch_persona(name: str) -> bool:
    return persona_manager.switch_persona(name)


def set_group_persona(group_id: str, persona_name: str) -> bool:
    return persona_manager.set_group_persona(group_id, persona_name)


def get_group_persona_name(group_id: str) -> str:
    return persona_manager.get_group_persona_name(group_id)


def get_bindings() -> dict[str, str]:
    return persona_manager.get_bindings()


def set_active_instance(instance: str) -> None:
    """切换当前 OneBot 实例（切换账号时由适配器调用）。"""
    persona_manager.set_active_instance(instance)


def get_instance_bindings(instance: str | None = None) -> dict[str, str]:
    return persona_manager.get_instance_bindings(instance)


def set_instance_group_persona(instance: str, group_id: str, persona_name: str) -> bool:
    return persona_manager.set_instance_group_persona(instance, group_id, persona_name)


def update_traits(**kwargs) -> bool:
    return persona_manager.update_traits(**kwargs)


def get_traits() -> dict[str, Any]:
    return persona_manager.get_traits()


def apply_preset(preset_name: str) -> bool:
    presets = persona_manager.preset_personas()
    if preset_name not in presets:
        logger.error(f"未知的预设人设: {preset_name}，可用选项: {list(presets.keys())}")
        return False
    traits = presets[preset_name]
    return persona_manager.update_traits(**traits.__dict__)

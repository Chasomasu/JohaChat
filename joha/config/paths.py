"""
统一存储路径配置
所有模块共用，便于迁移和管理

data/ 按数据性质分区：
- system/        账号、凭证（共享）
- config/        可编辑配置（按实例隔离）
- state/         运行时状态（按实例隔离）
- users/         用户资产（历史、风格、画像，按实例隔离）
- conversations/ 群聊记录（按实例隔离）
- logs/          日志（共享）
- output/        工具产出（截图、沙箱文件，共享）
- memory/        群记忆（按实例隔离）
- legacy/        旧版迁移来源（按实例隔离）

多实例（同后端多账号）模式下，业务数据落到 data/instances/<实例名>/，
实现人设、群记忆、历史、画像、群模式、冷却等按账号隔离；
logs、system、output 作为运行支撑保持共享。
"""
import os
import shutil
import sys


def _resolve_project_root() -> str:
    # PyInstaller 冻结后，根目录取 exe 所在目录（便于旁路 napcat/data/tupi）
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    # 源码运行：joha/config 的上两级
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


# 项目根目录
PROJECT_ROOT = _resolve_project_root()

# 运行时配置目录（独立于 joha 包，便于部署时外挂/覆盖）
RUNTIME_CONFIG_DIR = os.path.join(PROJECT_ROOT, "config")

# 尽早加载项目根目录的 .env（系统环境变量优先，不覆盖已有值）
from joha.config.envfile import load_env_file  # noqa: E402

load_env_file(os.path.join(PROJECT_ROOT, ".env"))


# ---------------------------------------------------------------------------
# 实例（账号）作用域
# ---------------------------------------------------------------------------
# 实例名解析优先级：
#   1. 环境变量 JOHA_INSTANCE（显式指定，便于测试与部署）
#   2. connection.yaml 中当前后端的 active_instance
#   3. 空串 —— 单实例模式，沿用 data/ 根目录
# 这里刻意不依赖 joha.adapter，避免启动链路的循环导入。

def _active_instance_from_config(data: dict) -> str:
    """从 connection.yaml 解析 active_instance：优先顶层 adapter 指定的分节。"""
    adapter = data.get("adapter")
    if adapter:
        section = data.get(str(adapter))
        if isinstance(section, dict):
            active = section.get("active_instance")
            if active:
                return str(active).strip()
    # 兜底：任意分节里的 active_instance
    for value in data.values():
        if isinstance(value, dict) and value.get("active_instance"):
            return str(value["active_instance"]).strip()
    return ""


def _parse_active_instance_text(path: str) -> str:
    """无 PyYAML 时的极简兜底：逐行找 active_instance。"""
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                if stripped.startswith("active_instance:"):
                    value = stripped.split(":", 1)[1].strip()
                    return value.strip("\"'")
    except Exception:
        pass
    return ""


def _resolve_instance_name() -> str:
    env = os.environ.get("JOHA_INSTANCE", "").strip()
    if env:
        return env

    yaml_path = os.path.join(RUNTIME_CONFIG_DIR, "connection.yaml")
    if not os.path.exists(yaml_path):
        return ""

    try:
        import yaml  # 延迟导入：缺少 PyYAML 时不影响路径模块本身可用

        with open(yaml_path, encoding="utf-8") as f:
            data = yaml.safe_load(f)
        if isinstance(data, dict):
            active = _active_instance_from_config(data)
            if active:
                return active
    except Exception:
        pass

    return _parse_active_instance_text(yaml_path)


# 当前实例名（空串表示单实例模式）
INSTANCE_NAME = _resolve_instance_name()

# 共享数据根：日志、凭证、工具产出等跨账号共用
SHARED_DATA_ROOT = os.path.join(PROJECT_ROOT, "data")

# 业务数据根：多实例模式按账号拆分，单实例沿用 data/ 根
if INSTANCE_NAME:
    DATA_ROOT = os.path.join(SHARED_DATA_ROOT, "instances", INSTANCE_NAME)
else:
    DATA_ROOT = SHARED_DATA_ROOT

# ---- 隔离分区：随实例切换（人设/记忆/历史/画像/群模式/状态/冷却）----
CONFIG_DIR = os.path.join(DATA_ROOT, "config")
STATE_DIR = os.path.join(DATA_ROOT, "state")
USERS_DIR = os.path.join(DATA_ROOT, "users")
CONVERSATIONS_DIR = os.path.join(DATA_ROOT, "conversations")
MEMORY_DIR = os.path.join(DATA_ROOT, "memory")
LEGACY_DIR = os.path.join(DATA_ROOT, "legacy")

# ---- 共享分区：不随实例切换 ----
SYSTEM_DIR = os.path.join(SHARED_DATA_ROOT, "system")
LOG_DIR = os.path.join(SHARED_DATA_ROOT, "logs")
OUTPUT_DIR = os.path.join(SHARED_DATA_ROOT, "output")

# 产出子目录
SCREENSHOTS_DIR = os.path.join(OUTPUT_DIR, "screenshots")
WORKSPACE_DIR = os.path.join(OUTPUT_DIR, "abc")

# 旧数据迁移来源
HISTORY_DIR = os.path.join(LEGACY_DIR, "history")
STYLES_DIR = os.path.join(LEGACY_DIR, "styles")

# ---- 运行时配置文件（根 config/，跨实例共享）----
MAIN_CONFIG_FILE = os.path.join(RUNTIME_CONFIG_DIR, "config.json")
TOOL_CONFIG_FILE = os.path.join(RUNTIME_CONFIG_DIR, "tool_config.json")
ADMIN_CONFIG_FILE = os.path.join(RUNTIME_CONFIG_DIR, "admin_config.json")
PRIVATE_CHAT_FILE = os.path.join(RUNTIME_CONFIG_DIR, "private_chat.json")
REPLY_DECISION_FILE = os.path.join(RUNTIME_CONFIG_DIR, "reply_decision.json")
CONNECTION_FILE = os.path.join(RUNTIME_CONFIG_DIR, "connection.yaml")

# 必需数据文件
QODER_AUTH_FILE = os.path.join(SYSTEM_DIR, "qoder", "auth.json")

# 配置数据文件
GROUP_MODES_FILE = os.path.join(CONFIG_DIR, "group_modes.json")
USER_PROFILES_FILE = os.path.join(CONFIG_DIR, "user_profiles.json")
# 人设注册表与正文（根 config/；正文按实例放在 personas/<实例>/ 子目录）
PERSONA_REGISTRY_FILE = os.path.join(RUNTIME_CONFIG_DIR, "persona_registry.json")
PERSONAS_DIR = os.path.join(RUNTIME_CONFIG_DIR, "personas")

# 运行时状态文件
GROUP_STATES_FILE = os.path.join(STATE_DIR, "group_states.json")
GROUP_STATE_FILE = GROUP_STATES_FILE  # 别名，兼容旧代码
COOLDOWN_FILE = os.path.join(STATE_DIR, "cooldown.json")

# 旧人设文本
RENSHE_FILE_LEGACY = os.path.join(LEGACY_DIR, "renshe.txt")

# 静态资源
PICTURES_DIR = os.path.join(PROJECT_ROOT, "res", "pic")


# 需要按实例隔离的业务子目录（首次启用多实例时从 data/ 根迁入实例目录）
_ISOLATED_SUBDIRS = ("config", "state", "users", "conversations", "memory", "legacy")


def _dir_is_empty(path: str) -> bool:
    try:
        return os.path.isdir(path) and not os.listdir(path)
    except OSError:
        return False


def migrate_layout(shared_root: str, instance_name: str) -> list[str]:
    """把 shared_root 下的业务子目录迁入 shared_root/instances/<instance_name>/。

    纯函数版，便于测试。逐目录判定，幂等：
    - 目标已有数据 → 以目标为准，跳过（不覆盖）
    - 目标只是占位空目录（模块 import 时预先建过）→ 把源内容移入后清掉空壳
    - 目标不存在 → 整体移动
    只搬运、不删除任何数据；返回已迁移的子目录名列表。
    """
    if not instance_name or not os.path.exists(shared_root):
        return []

    target = os.path.join(shared_root, "instances", instance_name)
    os.makedirs(target, exist_ok=True)

    moved: list[str] = []
    for sub in _ISOLATED_SUBDIRS:
        src = os.path.join(shared_root, sub)
        dst = os.path.join(target, sub)
        if not os.path.exists(src):
            continue
        if os.path.exists(dst):
            if not _dir_is_empty(dst):
                continue
            for item in os.listdir(src):
                shutil.move(os.path.join(src, item), os.path.join(dst, item))
            if _dir_is_empty(src):
                os.rmdir(src)
        else:
            os.rename(src, dst)
        moved.append(sub)

    return moved


def migrate_legacy_data_layout() -> list[str]:
    """把 data/ 根下的业务数据迁入当前实例目录（首次启用多实例时）。

    仅在多实例模式、且 data/instances/ 尚不存在时执行，幂等。
    只移动业务目录，不删除任何数据；logs/system/output 保持共享、不迁移。
    返回已迁移的子目录名列表。
    """
    return migrate_layout(SHARED_DATA_ROOT, INSTANCE_NAME)


def ensure_dirs():
    """确保所有存储目录存在"""
    for d in [
        SYSTEM_DIR,
        CONFIG_DIR,
        STATE_DIR,
        USERS_DIR,
        CONVERSATIONS_DIR,
        LOG_DIR,
        OUTPUT_DIR,
        SCREENSHOTS_DIR,
        WORKSPACE_DIR,
        MEMORY_DIR,
        LEGACY_DIR,
    ]:
        os.makedirs(d, exist_ok=True)

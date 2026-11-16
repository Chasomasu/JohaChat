# 数据管理模块 - 用户数据和状态管理
from .admin import admin_manager
from .group_mode import GroupModeConfig, group_mode_config
from .history_manager import history_manager, load_history
from .persona_manager import (
    apply_preset,
    get_bindings,
    get_group_persona_name,
    get_persona,
    get_persona_by_group,
    get_traits,
    list_personas,
    persona_info,
    persona_manager,
    set_group_persona,
    switch_persona,
    update_traits,
)
from .style_learner import style_learner
from .user_profile import UserProfile, user_profile_manager

__all__ = [
    'history_manager', 'load_history',
    'user_profile_manager', 'UserProfile',
    'style_learner',
    'persona_manager', 'get_persona', 'get_persona_by_group',
    'list_personas', 'persona_info', 'switch_persona',
    'set_group_persona', 'get_group_persona_name', 'get_bindings',
    'update_traits', 'get_traits', 'apply_preset',
    'admin_manager', 'group_mode_config', 'GroupModeConfig',
]

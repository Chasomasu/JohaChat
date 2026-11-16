"""
用户命令 — 所有人可用
"""
from __future__ import annotations

from joha.commands.command_registry import get_command_registry

_registry = get_command_registry()


@_registry.register("/群状态", description="查看当前群决策状态", category="general")
async def cmd_group_state(userid: str, group_id: int, bot_api, reply_message_id: int, **kwargs):
    from joha.decision.cooldown import cooldown_manager
    from joha.decision.group_state import group_state_manager
    gid = str(group_id)
    state = group_state_manager.get(gid)
    cd_stats = cooldown_manager.get_group_stats(gid)
    return (
        f"📊 群 {group_id} 状态\n"
        f"━━━━━━━━━━━━━━\n"
        f"消息频率: {state.msg_per_minute:.1f} 条/分钟\n"
        f"5分钟均频: {state.msg_per_5min:.1f} 条/分钟\n"
        f"总消息数: {state.total_messages}\n"
        f"机器人回复: {state.bot_replies}\n"
        f"活跃对话: {'是' if state.is_active_conversation else '否'}\n"
        f"距上次回复: {cd_stats['last_reply_seconds_ago']:.0f}秒\n"
        f"群回复数: {cd_stats['total_replies']}\n"
        f"━━━━━━━━━━━━━━"
    )


@_registry.register("/画像", description="查看用户画像", category="general")
async def cmd_profile(userid: str, group_id: int, bot_api, reply_message_id: int, args: list, **kwargs):
    from joha.managers.user_profile import user_profile_manager

    target_user = args[1] if len(args) >= 2 else userid
    is_self = (target_user == userid)
    stats = user_profile_manager.get_user_stats(target_user)

    if stats.get('total_messages', 0) == 0:
        if is_self:
            return "你还没有画像数据，多聊聊天就有了~"
        return f"用户 {target_user} 还没有画像数据"

    active_hour = stats.get("most_active_hour")
    if active_hour is not None:
        if 6 <= active_hour < 12:
            active_str = "上午"
        elif 12 <= active_hour < 18:
            active_str = "下午"
        elif 18 <= active_hour < 24:
            active_str = "晚上"
        else:
            active_str = "凌晨"
        active_str += f"({active_hour}点)"
    else:
        active_str = "未知"

    activity_map = {
        "very_active": "非常活跃", "active": "活跃",
        "moderate": "中等", "low": "低频", "inactive": "不活跃"
    }
    activity_cn = activity_map.get(stats["activity_level"], stats["activity_level"])

    trend_map = {"rising": "上升 ↑", "stable": "稳定 →", "falling": "下降 ↓"}
    trend_cn = trend_map.get(stats["sentiment_trend"], stats["sentiment_trend"])

    user_label = "你的" if is_self else f"{target_user} 的"
    return (
        f"👤 {user_label}画像\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"📛 昵称：{stats['nickname'] or '未设置'}\n"
        f"📊 活跃度：{activity_cn}\n"
        f"💬 消息数：{stats['total_messages']}\n"
        f"📏 平均长度：{stats['avg_message_length']}字\n"
        f"❓ 提问比例：{stats['question_ratio']*100:.0f}%\n"
        f"⏰ 活跃时段：{active_str}\n"
        f"\n"
        f"😊 情感分析\n"
        f"  平均值：{stats['sentiment_average']}\n"
        f"  趋势：{trend_cn}\n"
        f"\n"
        f"🏷️ 标签：{'、'.join(stats['tags']) if stats['tags'] else '无'}\n"
        f"💡 兴趣：{'、'.join(stats['interests']) if stats['interests'] else '未知'}\n"
        f"🎭 性格：{'、'.join(stats['personality_traits']) if stats['personality_traits'] else '未知'}\n"
        f"✨ 偏好风格：{stats['preferred_style'] or '未设置'}\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"⭐ 综合评分：{stats['score']}"
    )


@_registry.register("/活跃榜", description="查看活跃用户排行榜", category="general")
async def cmd_leaderboard(userid: str, group_id: int, bot_api, reply_message_id: int, **kwargs):
    from joha.managers.user_profile import user_profile_manager

    top_users = user_profile_manager.get_top_users(limit=10)
    if not top_users:
        return "📊 暂无用户数据"

    activity_map = {
        "very_active": "🔥", "active": "⭐",
        "moderate": "📘", "low": "💤", "inactive": "❌"
    }
    lines = ["📊 活跃用户榜 TOP10", "━━━━━━━━━━━━━━"]
    for i, user in enumerate(top_users, 1):
        icon = activity_map.get(user["activity_level"], "")
        nickname = user["nickname"] or user["user_id"][-4:]
        lines.append(f"{i}. {icon} {nickname} - {user['total_messages']}条消息")
    lines.append("━━━━━━━━━━━━━━")
    lines.append("💡 使用 /画像 QQ号 查看详细画像")
    return "\n".join(lines)


@_registry.register("/风格", description="查看用户聊天风格", category="general")
async def cmd_style(userid: str, group_id: int, bot_api, reply_message_id: int, args: list, **kwargs):
    from joha.managers.style_learner import style_learner

    target_user = args[1] if len(args) >= 2 else userid
    is_self = (target_user == userid)
    style_info = style_learner.styles.get(target_user, {})

    if not style_info:
        if is_self:
            return "你还没有风格数据，多聊聊天就有了~"
        return f"用户 {target_user} 还没有风格数据"

    msg_count = style_info.get('message_count', 0)
    avg_len = style_info.get('avg_length', 0)
    emoji_rate = style_info.get('emoji_usage', 0)
    particles = style_info.get('common_particles', [])

    sentence_types = style_info.get('sentence_types', {})
    if hasattr(sentence_types, 'most_common'):
        top_types = sentence_types.most_common(3)
    else:
        top_types = sorted(sentence_types.items(), key=lambda x: x[1], reverse=True)[:3]
    type_map = {"statement": "陈述", "question": "提问", "exclamation": "感叹", "trailing": "省略"}
    type_str = "、".join([f"{type_map.get(t, t)}({c})" for t, c in top_types])

    punct_avg = style_info.get('punctuation_avg', {})
    punct_parts = []
    if punct_avg.get('tilde', 0) > 0.3:
        punct_parts.append("波浪号~")
    if punct_avg.get('ellipsis', 0) > 0.2:
        punct_parts.append("省略号...")
    if punct_avg.get('exclamation', 0) > 0.3:
        punct_parts.append("感叹号!")
    punct_str = "、".join(punct_parts) if punct_parts else "无特殊偏好"

    english_ratio = style_info.get('english_ratio', 0)
    slang_usage = style_info.get('network_slang_usage', 0)
    common_slang = style_info.get('common_slang', [])

    formality = style_info.get('formality_score', 0)
    humor = style_info.get('humor_score', 0)
    sentiment = style_info.get('sentiment_score', 0.5)

    active_hours = style_info.get('active_hours', {})
    if hasattr(active_hours, 'items'):
        top_hours = sorted(active_hours.items(), key=lambda x: x[1], reverse=True)[:3]
        hour_ranges = []
        for h, _ in top_hours:
            h = int(h)
            if 6 <= h < 12:
                hour_ranges.append("上午")
            elif 12 <= h < 18:
                hour_ranges.append("下午")
            elif 18 <= h < 24:
                hour_ranges.append("晚上")
            else:
                hour_ranges.append("凌晨")
        active_str = "、".join(set(hour_ranges)) if hour_ranges else "未知"
    else:
        active_str = "未知"

    vocabulary = style_info.get('vocabulary', [])
    vocab_sample = "、".join(vocabulary[:8]) if vocabulary else "无"

    formality_desc = "正式礼貌" if formality > 0.6 else "比较随意" if formality < 0.3 else "适中"
    humor_desc = "幽默感强" if humor > 0.5 else "有点幽默" if humor > 0.3 else "较少幽默"
    sentiment_desc = "积极正面" if sentiment > 0.7 else "偏消极" if sentiment < 0.3 else "中性"

    user_label = "你的" if is_self else f"用户 {target_user} 的"
    return (
        f"📊 {user_label}风格报告\n"
        f"━━━━━━━━━━━━━━━━━━\n"
        f"📝 基础信息\n"
        f"  消息数：{msg_count}\n"
        f"  平均长度：{avg_len:.1f}字\n"
        f"  表情使用率：{emoji_rate*100:.0f}%\n"
        f"  语气词：{'、'.join(particles[:5]) if particles else '无'}\n\n"
        f"💬 句子类型\n"
        f"  {type_str}\n\n"
        f"✏️ 标点习惯\n"
        f"  {punct_str}\n\n"
        f"🌐 语言特点\n"
        f"  中英混用：{english_ratio*100:.0f}%\n"
        f"  网络用语：{'是' if slang_usage > 0.2 else '否'}"
        f"{'（' + '、'.join(common_slang[:3]) + '）' if common_slang else ''}\n"
        f"  正式程度：{formality_desc}\n"
        f"  幽默风格：{humor_desc}\n"
        f"  情感倾向：{sentiment_desc}\n\n"
        f"⏰ 活跃时段：{active_str}\n\n"
        f"📚 常用词汇\n"
        f"  {vocab_sample}"
    )

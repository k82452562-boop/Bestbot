"""Guild-scoped staff points and automatic rank progression for NEXO SYSTEM."""
from __future__ import annotations
from typing import Any
import discord
from database import _connect, adjust_staff_points, get_guild_config, log_event

DEFAULT_AWARDS = {
    "ticket_claim": 1,
    "ticket_close": 2,
    "warn": 1,
    "timeout": 2,
    "ban": 3,
    "kick": 1,
    "event_host": 3,
    "event_win": 2,
    "event_participation": 1,
    "manual_bonus": 0,
    "violation_penalty": -1,
}


def award_value(cfg: dict[str, Any], event: str) -> int:
    promo = cfg.get("promotions", {})
    awards = {**DEFAULT_AWARDS, **promo.get("point_awards", {})}
    return int(awards.get(event, 0))


def is_staff_member(member: discord.Member, cfg: dict[str, Any]) -> bool:
    promo = cfg.get("promotions", {})
    role_ids = set()
    for tier in ("junior", "middle", "senior"):
        for item in promo.get("rank_paths", {}).get(tier, []):
            rid = str(item.get("role_id", ""))
            if rid.isdigit():
                role_ids.add(rid)
    for key in ("admin", "moderator", "helper"):
        rid = str(cfg.get("roles", {}).get(key, ""))
        if rid.isdigit():
            role_ids.add(rid)
    for ticket_type in cfg.get("ticket_types", []):
        for rid in ticket_type.get("staff_role_ids", []):
            if str(rid).isdigit():
                role_ids.add(str(rid))
    return any(str(r.id) in role_ids for r in member.roles) or member.guild_permissions.administrator


def ordered_ranks(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    paths = cfg.get("promotions", {}).get("rank_paths", {})
    out: list[dict[str, Any]] = []
    for tier in ("junior", "middle", "senior"):
        for rank in paths.get(tier, []):
            item = dict(rank)
            item["tier"] = tier
            out.append(item)
    return out


async def evaluate_promotion(guild: discord.Guild, member: discord.Member, actor_id: str = "system") -> str | None:
    cfg = get_guild_config(str(guild.id), guild.name)
    promo = cfg.get("promotions", {})
    if not promo.get("auto_enabled", False):
        return None
    ranks = ordered_ranks(cfg)
    if not ranks:
        return None
    with _connect() as conn:
        row = conn.execute("SELECT points FROM staff_records WHERE guild_id=? AND user_id=?", (str(guild.id), str(member.id))).fetchone()
    points = int(row["points"]) if row else 0
    member_role_ids = {str(role.id) for role in member.roles}
    current_index = -1
    for idx, rank in enumerate(ranks):
        if str(rank.get("role_id", "")) in member_role_ids:
            current_index = idx
    next_index = current_index + 1
    if next_index >= len(ranks):
        return None
    target = ranks[next_index]
    required = max(0, int(target.get("required_points", 0)))
    if points < required:
        return None
    min_days = max(0, int(target.get("min_days", 0)))
    if current_index >= 0 and min_days:
        current_role = guild.get_role(int(ranks[current_index]["role_id"]))
        if current_role:
            # Discord does not expose when a role was assigned; use persisted promotion timestamp.
            with _connect() as conn:
                stamp = conn.execute("SELECT created_at FROM audit_logs WHERE guild_id=? AND category='promotions' AND action=? ORDER BY id DESC LIMIT 1", (str(guild.id), f"promoted:{member.id}")).fetchone()
            if stamp:
                from datetime import datetime, timezone
                try:
                    elapsed = (discord.utils.utcnow() - datetime.fromisoformat(stamp["created_at"]).replace(tzinfo=timezone.utc)).days
                    if elapsed < min_days:
                        return None
                except Exception:
                    return None
    role_id = str(target.get("role_id", ""))
    role = guild.get_role(int(role_id)) if role_id.isdigit() else None
    if not role:
        return None
    bot_member = guild.me
    if not bot_member or role >= bot_member.top_role:
        log_event(str(guild.id), "promotions", "تعذر تنفيذ ترقية", f"رتبة {role.name} أعلى من رتبة البوت أو غير متاحة", str(actor_id))
        return None
    previous_roles = []
    if promo.get("remove_previous_rank_roles", True):
        for old in ranks[:next_index]:
            old_id = str(old.get("role_id", ""))
            old_role = guild.get_role(int(old_id)) if old_id.isdigit() else None
            if old_role and old_role in member.roles:
                previous_roles.append(old_role)
    try:
        await member.add_roles(role, reason=f"ترقية تلقائية — {points}/{required} نقطة")
        if previous_roles:
            await member.remove_roles(*previous_roles, reason="ترقية تلقائية عبر NEXO SYSTEM")
    except discord.Forbidden:
        log_event(str(guild.id), "promotions", "فشل تنفيذ ترقية", f"لا يملك البوت صلاحية تعديل رتب {member}", str(actor_id))
        return None
    if target.get("reset_points", False):
        with _connect() as conn:
            conn.execute("UPDATE staff_records SET points=0, updated_at=CURRENT_TIMESTAMP WHERE guild_id=? AND user_id=?", (str(guild.id), str(member.id)))
    log_event(str(guild.id), "promotions", f"promoted:{member.id}", f"تمت ترقية {member} إلى {role.name} بعد بلوغ {points} نقطة", str(actor_id))
    log_channel_id = str(cfg.get("logs", {}).get("promotions", ""))
    log_channel = guild.get_channel(int(log_channel_id)) if log_channel_id.isdigit() else None
    if isinstance(log_channel, discord.TextChannel):
        await log_channel.send(embed=discord.Embed(title="ترقية تلقائية", description=f"الموظف: {member.mention}\nالرتبة الجديدة: {role.mention}\nالنقاط: **{points}**", color=0x2B2D31))
    try:
        await member.send(f"مبروك! تمت ترقيتك في **{guild.name}** إلى رتبة **{role.name}** بعد وصولك إلى {points} نقطة.")
    except discord.HTTPException:
        pass
    return role.name


async def award_staff_action(guild: discord.Guild, member: discord.Member, event: str, reason: str, actor_id: str = "system") -> tuple[int, int, str | None]:
    cfg = get_guild_config(str(guild.id), guild.name)
    if not is_staff_member(member, cfg):
        return 0, 0, None
    delta = award_value(cfg, event)
    if delta == 0:
        with _connect() as conn:
            row = conn.execute("SELECT points FROM staff_records WHERE guild_id=? AND user_id=?", (str(guild.id), str(member.id))).fetchone()
        return 0, int(row["points"]) if row else 0, None
    total = adjust_staff_points(str(guild.id), str(member.id), delta, reason, actor_id)
    log_event(str(guild.id), "points", f"{event}:{member.id}", f"{delta:+} نقطة — {reason}", actor_id)
    promoted = await evaluate_promotion(guild, member, actor_id)
    return delta, total, promoted

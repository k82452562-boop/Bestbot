import asyncio
import time
from datetime import timedelta
import discord
from discord.ext import commands
from discord import app_commands

from config_manager import (
    BANS_FILE,
    DATA_FILE,
    EXTRA_STATE_FILE,
    backup_file_to_guild,
    get_guild_config,
    load_json,
    parse_duration_to_seconds,
    save_json,
    send_log_embed,
)

active_event = {
    "running": False,
    "guild_id": 0,
    "activity_type": "all",
    "description": "",
    "participants": {}
}

def is_guild_owner(member: discord.Member, guild: discord.Guild) -> bool:
    if not member or not guild:
        return False
    if guild.owner_id == member.id:
        return True
    cfg = get_guild_config(guild)
    return member.id in cfg.get("owners", [])

def is_deputy_or_owner(member: discord.Member, guild: discord.Guild) -> bool:
    if is_guild_owner(member, guild):
        return True
    cfg = get_guild_config(guild)
    return member.id in cfg.get("deputies", [])

def has_admin_authority_member(member: discord.Member, guild: discord.Guild) -> bool:
    if not guild or not isinstance(member, discord.Member):
        return False
    if is_deputy_or_owner(member, guild) or member.guild_permissions.administrator:
        return True
    cfg = get_guild_config(guild)
    mgr_id = cfg.get("admin_manager_role_id", 0)
    return bool(mgr_id and any(r.id == mgr_id for r in member.roles))

def has_admin_authority(ctx_or_inter) -> bool:
    author = ctx_or_inter.author if hasattr(ctx_or_inter, "author") else ctx_or_inter.user
    return has_admin_authority_member(author, ctx_or_inter.guild)

def can_manage_role_assignments(member: discord.Member, guild: discord.Guild) -> bool:
    if not guild or not isinstance(member, discord.Member):
        return False
    if has_admin_authority_member(member, guild):
        return True
    cfg = get_guild_config(guild)
    return member.id in cfg.get("role_givers", [])

def get_required_points_for_member(member: discord.Member, cfg: dict) -> int:
    tiers = cfg.get("promotion_tiers", [])
    if isinstance(tiers, list) and tiers:
        for tier in sorted(tiers, key=lambda x: int(x.get("points", 0))):
            rid = int(tier.get("role_id", 0))
            pts = int(tier.get("points", 0))
            if pts > 0 and (not rid or not any(r.id == rid for r in member.roles)):
                return pts
        return int(tiers[-1].get("points", cfg.get("middle_points_req", 70)))
    return int(cfg.get("junior_points_req", 40))

async def check_and_promote_member(bot_client: discord.Client, guild: discord.Guild, member: discord.Member, current_pts: int) -> None:
    if not guild or not isinstance(member, discord.Member):
        return
    cfg = get_guild_config(guild)
    tiers = cfg.get("promotion_tiers", [])
    if not isinstance(tiers, list) or not tiers:
        return

    sorted_tiers = sorted(tiers, key=lambda x: int(x.get("points", 0)))
    next_tier = None
    for tier in sorted_tiers:
        rid = int(tier.get("role_id", 0))
        req = int(tier.get("points", 0))
        if rid and req > 0 and current_pts >= req and not any(r.id == rid for r in member.roles):
            next_tier = tier
            break

    if not next_tier:
        return

    target_role = guild.get_role(int(next_tier["role_id"]))
    if not target_role or target_role >= guild.me.top_role:
        return

    try:
        tier_role_ids = {int(t.get("role_id", 0)) for t in sorted_tiers if t.get("role_id")}
        old_roles = [
            r for r in member.roles
            if r.id in tier_role_ids and r.id != target_role.id and r < guild.me.top_role
        ]
        if old_roles:
            await member.remove_roles(*old_roles, reason="تحديث رتبة الترقية الإدارية")
        await member.add_roles(target_role, reason="استحقاق الترقية الإدارية")

        data = load_json(DATA_FILE)
        uid = str(member.id)
        if uid in data and isinstance(data[uid], dict):
            data[uid]["points"] = 0
            data[uid]["promotions"] = data[uid].get("promotions", 0) + 1
            save_json(DATA_FILE, data)
            bot_client.loop.create_task(
                backup_file_to_guild(bot_client, guild, DATA_FILE, "points_backup.json", "سجل النقاط")
            )

        tier_title = next_tier.get("name") or target_role.name
        await send_log_embed(
            guild,
            "points_log_channel_id",
            "إشعار ترقية إدارية",
            f"**العضو:** {member.mention}\n**الرتبة الجديدة:** {target_role.mention} ({tier_title})\n**الرصيد:** تم تصفيره لبدء مرحلة جديدة.",
            discord.Color.gold()
        )
    except Exception as e:
        print(f"خطأ أثناء تنفيذ الترقية: {e}")

async def add_action_points(
    bot_client: discord.Client,
    guild: discord.Guild,
    staff: discord.Member,
    action_key: str,
    action_label: str
) -> None:
    if not guild or not isinstance(staff, discord.Member):
        return
    cfg = get_guild_config(guild)
    pts_map = cfg.get("points_config", {})
    points_to_add = int(pts_map.get(action_key, 1))

    data = load_json(DATA_FILE)
    uid = str(staff.id)
    if uid not in data or not isinstance(data[uid], dict):
        data[uid] = {
            "points": 0,
            "tickets": 0,
            "identities": 0,
            "warns": 0,
            "timeouts": 0,
            "bans": 0,
            "jails": 0,
            "investigations": 0,
            "promotions": 0
        }

    data[uid]["points"] = data[uid].get("points", 0) + points_to_add
    counter_map = {
        "ticket": "tickets",
        "apply_accept": "identities",
        "warn": "warns",
        "timeout": "timeouts",
        "ban": "bans",
        "jail": "jails",
        "investigation": "investigations"
    }
    if action_key in counter_map:
        col = counter_map[action_key]
        data[uid][col] = data[uid].get(col, 0) + 1

    current_pts = data[uid]["points"]
    save_json(DATA_FILE, data)
    bot_client.loop.create_task(
        backup_file_to_guild(bot_client, guild, DATA_FILE, "points_backup.json", "سجل النقاط")
    )

    if active_event["running"] and active_event["guild_id"] == guild.id:
        ev_type = active_event["activity_type"]
        if ev_type in ("all", action_key):
            active_event["participants"][staff.id] = active_event["participants"].get(staff.id, 0) + 1

    await send_log_embed(
        guild,
        "points_log_channel_id",
        "سجل النقاط الإدارية",
        f"**الإداري:** {staff.mention}\n**الإجراء:** {action_label}\n**النقاط المضافة:** `+{points_to_add}`\n**الرصيد الحالي:** `{current_pts}`",
        discord.Color.green()
    )

    await check_and_promote_member(bot_client, guild, staff, current_pts)

def register_moderation_points(bot_client: commands.Bot) -> None:
    @bot_client.command(name="رتبة", aliases=["منح_رتبة", "giverole"])
    async def cmd_give_role(ctx: commands.Context, member: discord.Member, role: discord.Role):
        if not can_manage_role_assignments(ctx.author, ctx.guild):
            return await ctx.send("لا تملك صلاحية منح الرتب في هذا السيرفر.", delete_after=7)
        if not is_guild_owner(ctx.author, ctx.guild) and (member.id == ctx.author.id or ctx.author.top_role <= role):
            return await ctx.send("لا يمكنك منح رتبة مساوية أو أعلى من رتبتك الحالية.", delete_after=7)
        if role >= ctx.guild.me.top_role:
            return await ctx.send("رتبة البوت أقل من الرتبة المطلوب منحها.", delete_after=7)

        try:
            await member.add_roles(role, reason=f"منح رتبة بواسطة {ctx.author}")
            await ctx.send(f"تم منح رتبة {role.mention} للعضو {member.mention}.")
            await send_log_embed(
                ctx.guild,
                "admin_action_log_channel_id",
                "منح رتبة",
                f"**المسؤول:** {ctx.author.mention}\n**العضو:** {member.mention}\n**الرتبة:** {role.mention}",
                discord.Color.blue()
            )
        except Exception as e:
            await ctx.send(f"تعذر منح الرتبة: {e}")

    @bot_client.command(name="سحب_رتبة", aliases=["removerole"])
    async def cmd_remove_role(ctx: commands.Context, member: discord.Member, role: discord.Role):
        if not can_manage_role_assignments(ctx.author, ctx.guild):
            return await ctx.send("لا تملك صلاحية سحب الرتب في هذا السيرفر.", delete_after=7)
        if not is_guild_owner(ctx.author, ctx.guild) and (member.id == ctx.author.id or ctx.author.top_role <= role):
            return await ctx.send("لا يمكنك سحب رتبة مساوية أو أعلى من رتبتك الحالية.", delete_after=7)
        if role >= ctx.guild.me.top_role:
            return await ctx.send("رتبة البوت أقل من الرتبة المطلوب سحبها.", delete_after=7)

        try:
            await member.remove_roles(role, reason=f"سحب رتبة بواسطة {ctx.author}")
            await ctx.send(f"تم سحب رتبة {role.mention} من العضو {member.mention}.")
            await send_log_embed(
                ctx.guild,
                "admin_action_log_channel_id",
                "سحب رتبة",
                f"**المسؤول:** {ctx.author.mention}\n**العضو:** {member.mention}\n**الرتبة:** {role.mention}",
                discord.Color.orange()
            )
        except Exception as e:
            await ctx.send(f"تعذر سحب الرتبة: {e}")

    @bot_client.command(name="نقاط", aliases=["رصيد", "points"])
    async def cmd_points(ctx: commands.Context, member: discord.Member = None):
        target = member or ctx.author
        cfg = get_guild_config(ctx.guild)
        data = load_json(DATA_FILE)
        u = data.get(str(target.id), {})
        pts = u.get("points", 0) if isinstance(u, dict) else (u if isinstance(u, int) else 0)
        req = max(1, get_required_points_for_member(target, cfg))
        rem = max(0, req - pts)
        pct = min(100, int((pts / req) * 100))

        embed = discord.Embed(
            title="رصيد النقاط والترقية",
            description=(
                f"**العضو:** {target.mention}\n"
                f"**النقاط الحالية:** `{pts}`\n"
                f"**المطلوب للترقية:** `{req}`\n"
                f"**المتبقي:** `{rem}`\n"
                f"**نسبة التقدم:** `{pct}%`"
            ),
            color=discord.Color.green(),
            timestamp=discord.utils.utcnow()
        )
        await ctx.send(embed=embed)

    @bot_client.command(name="إضافة_نقاط", aliases=["addpoints"])
    async def cmd_add_points(ctx: commands.Context, member: discord.Member, amount: int):
        if not has_admin_authority(ctx):
            return await ctx.send("هذا الأمر مخصص للإدارة المصرح لها.", delete_after=6)
        if amount <= 0:
            return await ctx.send("يجب أن تكون عدد النقاط أكبر من صفر.", delete_after=6)

        data = load_json(DATA_FILE)
        uid = str(member.id)
        if uid not in data or not isinstance(data[uid], dict):
            data[uid] = {"points": 0, "promotions": 0}
        data[uid]["points"] = data[uid].get("points", 0) + amount
        new_pts = data[uid]["points"]
        save_json(DATA_FILE, data)
        bot_client.loop.create_task(
            backup_file_to_guild(bot_client, ctx.guild, DATA_FILE, "points_backup.json", "سجل النقاط")
        )

        await ctx.send(f"تمت إضافة `{amount}` نقطة للعضو {member.mention}.")
        await send_log_embed(
            ctx.guild,
            "points_log_channel_id",
            "إضافة نقاط يدوية",
            f"**المسؤول:** {ctx.author.mention}\n**العضو:** {member.mention}\n**المضاف:** `+{amount}`\n**الرصيد:** `{new_pts}`",
            discord.Color.green()
        )
        await check_and_promote_member(bot_client, ctx.guild, member, new_pts)

    @bot_client.command(name="خصم_نقاط", aliases=["removepoints"])
    async def cmd_remove_points(ctx: commands.Context, member: discord.Member, amount: int):
        if not has_admin_authority(ctx):
            return await ctx.send("هذا الأمر مخصص للإدارة المصرح لها.", delete_after=6)
        if amount <= 0:
            return await ctx.send("يجب أن تكون عدد النقاط أكبر من صفر.", delete_after=6)

        data = load_json(DATA_FILE)
        uid = str(member.id)
        if uid in data and isinstance(data[uid], dict):
            data[uid]["points"] = max(0, data[uid].get("points", 0) - amount)
            save_json(DATA_FILE, data)
            await ctx.send(f"تم خصم `{amount}` نقطة من العضو {member.mention}.")
            await send_log_embed(
                ctx.guild,
                "points_log_channel_id",
                "خصم نقاط يدوي",
                f"**المسؤول:** {ctx.author.mention}\n**العضو:** {member.mention}\n**المخصوم:** `-{amount}`\n**الرصيد:** `{data[uid]['points']}`",
                discord.Color.orange()
            )

    @bot_client.command(name="فعاليات", aliases=["فعالية"])
    async def cmd_events(ctx: commands.Context, action: str = "بدء", activity_type: str = "all", *, title: str = "فعالية إدارية"):
        if not has_admin_authority(ctx):
            return await ctx.send("هذا الأمر مخصص للإدارة المصرح لها.", delete_after=6)

        cfg = get_guild_config(ctx.guild)
        ev_channel = ctx.guild.get_channel(cfg.get("event_announce_channel_id", 0)) or ctx.channel
        global active_event

        if action in ("إنهاء", "انهاء", "stop", "end"):
            if not active_event["running"] or active_event["guild_id"] != ctx.guild.id:
                return await ctx.send("لا توجد فعالية نشطة حالياً في هذا السيرفر.")
            active_event["running"] = False
            parts = sorted(active_event["participants"].items(), key=lambda x: x[1], reverse=True)
            lines = [f"`#{i}` <@{uid}> — الإنجازات: `{cnt}`" for i, (uid, cnt) in enumerate(parts[:10], 1)] or ["لم يتم تسجيل مشاركات."]
            embed = discord.Embed(
                title="نتائج فعالية الإدارة",
                description="\n".join(lines),
                color=discord.Color.gold(),
                timestamp=discord.utils.utcnow()
            )
            await ev_channel.send(embed=embed)
            active_event["participants"] = {}
            return await ctx.send("تم إنهاء الفعالية ونشر النتائج.")

        if active_event["running"] and active_event["guild_id"] == ctx.guild.id:
            return await ctx.send("توجد فعالية نشطة بالفعل في هذا السيرفر.")

        valid_types = {
            "all": "all", "الكل": "all",
            "ticket": "ticket", "تذاكر": "ticket", "تكتات": "ticket",
            "apply_accept": "apply_accept", "هويات": "apply_accept",
            "warn": "warn", "تحذيرات": "warn",
            "timeout": "timeout", "تايم": "timeout",
            "ban": "ban", "حرمان": "ban",
            "jail": "jail", "سجن": "jail",
            "investigation": "investigation", "تحقيق": "investigation"
        }
        mapped = valid_types.get(activity_type.lower(), "all")
        active_event = {
            "running": True,
            "guild_id": ctx.guild.id,
            "activity_type": mapped,
            "description": title,
            "participants": {}
        }

        mention_role_id = cfg.get("staff_mention_role_id") or cfg.get("staff_role_id", 0)
        mention_txt = f"<@&{mention_role_id}>" if mention_role_id else ""
        embed = discord.Embed(
            title="بدء فعالية إدارية",
            description=f"**العنوان:** {title}\n**النشاط المحتسب:** `{mapped}`\n**الحالة:** جارية",
            color=discord.Color.blurple(),
            timestamp=discord.utils.utcnow()
        )
        await ev_channel.send(content=mention_txt or None, embed=embed)
        await ctx.send("تم إطلاق الفعالية الإدارية.")

    @bot_client.tree.command(name="تحذير", description="تسجيل تحذير إداري رسمي")
    @app_commands.describe(member="العضو", duration="المدة", reason="السبب", proof="الدليل (اختياري)")
    async def slash_warn(interaction: discord.Interaction, member: discord.Member, duration: str, reason: str, proof: str = "لا يوجد"):
        if not has_admin_authority(interaction):
            return await interaction.response.send_message("لا تملك صلاحية إصدار التحذيرات.", ephemeral=True)

        cfg = get_guild_config(interaction.guild)
        r1 = interaction.guild.get_role(cfg.get("warn_1_id", 0))
        r2 = interaction.guild.get_role(cfg.get("warn_2_id", 0))
        r3 = interaction.guild.get_role(cfg.get("warn_3_id", 0))

        warn_type = "تحذير أول"
        try:
            if r2 and r2 in member.roles:
                await member.remove_roles(r2)
                if r3:
                    await member.add_roles(r3)
                warn_type = "تحذير ثالث"
            elif r1 and r1 in member.roles:
                await member.remove_roles(r1)
                if r2:
                    await member.add_roles(r2)
                warn_type = "تحذير ثاني"
            elif r1:
                await member.add_roles(r1)
                warn_type = "تحذير أول"
        except Exception as e:
            print(f"خطأ في رتب التحذير: {e}")

        records = load_json(EXTRA_STATE_FILE)
        gid = str(interaction.guild.id)
        records.setdefault(gid, {}).setdefault("warns_history", []).append({
            "user_id": member.id,
            "admin_id": interaction.user.id,
            "type": warn_type,
            "duration": duration,
            "reason": reason,
            "ts": int(time.time())
        })
        save_json(EXTRA_STATE_FILE, records)

        await send_log_embed(
            interaction.guild,
            "penalty_log_channel_id",
            "سجل التحذيرات",
            f"**الإداري:** {interaction.user.mention}\n**العضو:** {member.mention}\n**النوع:** {warn_type}\n**المدة:** {duration}\n**السبب:** {reason}\n**الدليل:** {proof}",
            discord.Color.orange()
        )
        await add_action_points(bot_client, interaction.guild, interaction.user, "warn", f"إصدار {warn_type}")
        await interaction.response.send_message(f"تم تسجيل {warn_type} للعضو {member.mention}.", ephemeral=True)

    @bot_client.tree.command(name="تحذيرات", description="عرض تحذيرات عضو محدد")
    @app_commands.describe(member="العضو")
    async def slash_warns_list(interaction: discord.Interaction, member: discord.Member):
        records = load_json(EXTRA_STATE_FILE)
        gid = str(interaction.guild.id)
        items = [w for w in records.get(gid, {}).get("warns_history", []) if w.get("user_id") == member.id]
        if not items:
            return await interaction.response.send_message(f"لا توجد تحذيرات مسجلة للعضو {member.mention}.", ephemeral=True)
        lines = [
            f"`#{idx}` **{w.get('type')}** — السبب: {w.get('reason')} ({w.get('duration')})"
            for idx, w in enumerate(items[-10:], 1)
        ]
        embed = discord.Embed(title=f"تحذيرات {member.display_name}", description="\n".join(lines), color=discord.Color.orange())
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @bot_client.tree.command(name="حذف-تحذير", description="حذف آخر تحذير مسجل لعضو")
    @app_commands.describe(member="العضو")
    async def slash_remove_warn(interaction: discord.Interaction, member: discord.Member):
        if not has_admin_authority(interaction):
            return await interaction.response.send_message("لا تملك صلاحية حذف التحذيرات.", ephemeral=True)
        records = load_json(EXTRA_STATE_FILE)
        gid = str(interaction.guild.id)
        warns = records.get(gid, {}).get("warns_history", [])
        for idx in range(len(warns) - 1, -1, -1):
            if warns[idx].get("user_id") == member.id:
                removed = warns.pop(idx)
                save_json(EXTRA_STATE_FILE, records)
                return await interaction.response.send_message(f"تم حذف آخر تحذير ({removed.get('type')}) للعضو {member.mention}.", ephemeral=True)
        await interaction.response.send_message("لا توجد تحذيرات لحذفها لهذا العضو.", ephemeral=True)

    @bot_client.tree.command(name="تايم_أوت", description="إسكات عضو مؤقتاً بالدقائق")
    @app_commands.describe(member="العضو", minutes="المدة بالدقائق", reason="السبب", proof="الدليل (اختياري)")
    async def slash_timeout(interaction: discord.Interaction, member: discord.Member, minutes: int, reason: str, proof: str = "لا يوجد"):
        if not has_admin_authority(interaction):
            return await interaction.response.send_message("لا تملك صلاحية تطبيق التايم أوت.", ephemeral=True)
        try:
            until = discord.utils.utcnow() + timedelta(minutes=max(1, minutes))
            await member.timeout(until, reason=reason)
            await send_log_embed(
                interaction.guild,
                "penalty_log_channel_id",
                "سجل التايم أوت",
                f"**الإداري:** {interaction.user.mention}\n**العضو:** {member.mention}\n**المدة:** {minutes} دقيقة\n**السبب:** {reason}\n**الدليل:** {proof}",
                discord.Color.orange()
            )
            await add_action_points(bot_client, interaction.guild, interaction.user, "timeout", "تطبيق تايم أوت")
            await interaction.response.send_message(f"تم تطبيق التايم أوت على {member.mention} لمدة {minutes} دقيقة.", ephemeral=True)
        except Exception as e:
            await interaction.response.send_message(f"تعذر تنفيذ التايم أوت: {e}", ephemeral=True)

    @bot_client.tree.command(name="حرمان", description="حرمان عضو من رتبه مؤقتاً وإرجاعها تلقائياً")
    @app_commands.describe(member="العضو", duration="المدة (مثال: 3 أيام)", reason="السبب", proof="الدليل (اختياري)")
    async def slash_ban_roles(interaction: discord.Interaction, member: discord.Member, duration: str, reason: str, proof: str = "لا يوجد"):
        if not has_admin_authority(interaction):
            return await interaction.response.send_message("لا تملك صلاحية تطبيق الحرمان.", ephemeral=True)

        cfg = get_guild_config(interaction.guild)
        ban_role = interaction.guild.get_role(cfg.get("ban_role_id", 0))
        if not ban_role:
            return await interaction.response.send_message("لم يتم تحديد رتبة الحرمان في إعدادات السيرفر.", ephemeral=True)

        try:
            saved_ids = [
                r.id for r in member.roles
                if not r.is_default() and r.id != ban_role.id and r < interaction.guild.me.top_role and not r.managed
            ]
            removable = [interaction.guild.get_role(rid) for rid in saved_ids if interaction.guild.get_role(rid)]
            if removable:
                await member.remove_roles(*removable, reason=f"حرمان بواسطة {interaction.user}")
            await member.add_roles(ban_role, reason=f"حرمان بواسطة {interaction.user}")

            expires_at = time.time() + parse_duration_to_seconds(duration)
            bans_data = load_json(BANS_FILE)
            gid = str(interaction.guild.id)
            bans_data.setdefault(gid, {})[str(member.id)] = {
                "saved_roles": saved_ids,
                "expires_at": expires_at
            }
            save_json(BANS_FILE, bans_data)

            await send_log_embed(
                interaction.guild,
                "penalty_log_channel_id",
                "سجل الحرمان",
                f"**الإداري:** {interaction.user.mention}\n**العضو:** {member.mention}\n**المدة:** {duration}\n**السبب:** {reason}\n**الدليل:** {proof}",
                discord.Color.red()
            )
            await add_action_points(bot_client, interaction.guild, interaction.user, "ban", "تطبيق حرمان")
            await interaction.response.send_message(f"تم تطبيق الحرمان على {member.mention}.", ephemeral=True)
        except Exception as e:
            await interaction.response.send_message(f"تعذر تطبيق الحرمان: {e}", ephemeral=True)

    @bot_client.tree.command(name="سجن", description="منح رتبة السجن أو التحقيق لعضو")
    @app_commands.describe(member="العضو", mode="نوع الإجراء: سجن أو تحقيق", reason="السبب")
    @app_commands.choices(mode=[
        app_commands.Choice(name="سجن", value="jail"),
        app_commands.Choice(name="تحقيق", value="investigation")
    ])
    async def slash_jail_investigate(interaction: discord.Interaction, member: discord.Member, mode: app_commands.Choice[str], reason: str):
        if not has_admin_authority(interaction):
            return await interaction.response.send_message("لا تملك صلاحية تنفيذ هذا الإجراء.", ephemeral=True)

        cfg = get_guild_config(interaction.guild)
        role_key = "jail_role_id" if mode.value == "jail" else "investigation_role_id"
        target_role = interaction.guild.get_role(cfg.get(role_key, 0))
        if not target_role:
            return await interaction.response.send_message("لم يتم تحديد رتبة السجن أو التحقيق في إعدادات السيرفر.", ephemeral=True)

        try:
            await member.add_roles(target_role, reason=f"{mode.name} بواسطة {interaction.user}: {reason}")
            await send_log_embed(
                interaction.guild,
                "penalty_log_channel_id",
                f"إجراء {mode.name}",
                f"**المسؤول:** {interaction.user.mention}\n**العضو:** {member.mention}\n**الرتبة:** {target_role.mention}\n**السبب:** {reason}",
                discord.Color.dark_red()
            )
            await add_action_points(bot_client, interaction.guild, interaction.user, mode.value, f"إجراء {mode.name}")
            await interaction.response.send_message(f"تم تطبيق إجراء ({mode.name}) على {member.mention}.", ephemeral=True)
        except Exception as e:
            await interaction.response.send_message(f"تعذر تنفيذ الإجراء: {e}", ephemeral=True)

    @bot_client.tree.command(name="فصل", description="سحب الرتب الإدارية وتوثيق نموذج إنهاء الخدمة")
    @app_commands.describe(member="العضو", reason="السبب")
    async def slash_dismiss(interaction: discord.Interaction, member: discord.Member, reason: str):
        if not has_admin_authority(interaction):
            return await interaction.response.send_message("لا تملك صلاحية تنفيذ أمر الفصل.", ephemeral=True)

        cfg = get_guild_config(interaction.guild)
        managed_ids = {
            int(t.get("role_id", 0)) for t in cfg.get("promotion_tiers", []) if t.get("role_id")
        }
        for key in ("staff_role_id", "admin_manager_role_id", "jail_role_id", "investigation_role_id"):
            if cfg.get(key):
                managed_ids.add(cfg[key])

        held_roles = [r for r in member.roles if r.id in managed_ids and not r.is_default()]
        highest_role_str = max(held_roles, key=lambda r: r.position).mention if held_roles else "غير محددة"

        try:
            removable = [r for r in held_roles if r < interaction.guild.me.top_role]
            if removable:
                await member.remove_roles(*removable, reason=f"فصل إداري بواسطة {interaction.user}: {reason}")
        except Exception as e:
            print(f"خطأ في سحب رتب الفصل: {e}")

        model_tpl = cfg.get("custom_models", {}).get("dismiss_model", "")
        formatted = model_tpl.format(
            admin=interaction.user.mention,
            admin_role=interaction.user.top_role.name,
            member=member.mention,
            target_role=highest_role_str,
            reason=reason
        )
        await send_log_embed(
            interaction.guild,
            "admin_action_log_channel_id",
            "سجل إنهاء الخدمة الإدارية",
            formatted,
            discord.Color.red()
        )
        await interaction.response.send_message(f"تم إنهاء الخدمة الإدارية للعضو {member.mention}.", ephemeral=True)

async def process_expired_bans_loop(bot_client: discord.Client) -> None:
    while not bot_client.is_closed():
        await asyncio.sleep(60)
        bans_data = load_json(BANS_FILE)
        if not bans_data:
            continue
        now = time.time()
        changed = False
        for gid_str, members_map in list(bans_data.items()):
            guild = bot_client.get_guild(int(gid_str))
            if not guild:
                continue
            cfg = get_guild_config(guild)
            ban_role = guild.get_role(cfg.get("ban_role_id", 0))
            for uid_str, info in list(members_map.items()):
                if now >= info.get("expires_at", 0):
                    member = guild.get_member(int(uid_str))
                    if member:
                        try:
                            if ban_role and ban_role in member.roles and ban_role < guild.me.top_role:
                                await member.remove_roles(ban_role, reason="انتهاء مدة الحرمان")
                            restore_roles = [
                                guild.get_role(rid) for rid in info.get("saved_roles", [])
                                if guild.get_role(rid) and guild.get_role(rid) < guild.me.top_role and not guild.get_role(rid).is_default()
                            ]
                            if restore_roles:
                                await member.add_roles(*restore_roles, reason="استرجاع الرتب بعد انتهاء الحرمان")
                        except Exception as e:
                            print(f"خطأ في إرجاع الرتب بعد الحرمان: {e}")
                    del members_map[uid_str]
                    changed = True
            if not members_map:
                del bans_data[gid_str]
        if changed:
            save_json(BANS_FILE, bans_data)

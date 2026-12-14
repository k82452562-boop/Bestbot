import time
from collections import defaultdict, deque
from datetime import timedelta
import discord
from discord.ext import commands
from discord import app_commands

from config_manager import (
    DATA_FILE,
    EXTRA_STATE_FILE,
    get_guild_config,
    load_json,
    save_guild_config,
    save_json,
    send_log_embed,
)
from moderation_points import has_admin_authority, has_admin_authority_member, is_deputy_or_owner

_spam_tracker: dict[tuple[int, int], deque[float]] = defaultdict(lambda: deque(maxlen=15))
_channel_delete_tracker: dict[tuple[int, int], deque[float]] = defaultdict(lambda: deque(maxlen=10))
_guild_rename_tracker: dict[tuple[int, int], deque[float]] = defaultdict(lambda: deque(maxlen=10))

def _guild_records(guild_id: int) -> dict:
    all_rec = load_json(EXTRA_STATE_FILE)
    return all_rec.setdefault(str(guild_id), {
        "warns_history": [],
        "notes": {},
        "shifts": [],
        "auto_replies": {},
        "blacklist": [],
        "leaves": [],
        "forms": []
    })

def _save_guild_records(guild_id: int, rec: dict) -> None:
    all_rec = load_json(EXTRA_STATE_FILE)
    all_rec[str(guild_id)] = rec
    save_json(EXTRA_STATE_FILE, all_rec)

def register_general_and_security(bot_client: commands.Bot) -> None:
    @bot_client.command(name="say", aliases=["قول", "إعلان"])
    async def cmd_say(ctx: commands.Context, *, message_text: str):
        if not has_admin_authority(ctx):
            return await ctx.send("هذا الأمر مخصص للإدارة المصرح لها.", delete_after=6)
        try:
            await ctx.message.delete()
        except Exception:
            pass
        await ctx.send(message_text[:2000])

    @bot_client.command(name="مسح", aliases=["clear", "حذف_رسائل"])
    async def cmd_clear(ctx: commands.Context, amount: int = 10):
        if not has_admin_authority(ctx):
            return await ctx.send("هذا الأمر مخصص للإدارة المصرح لها.", delete_after=6)
        if amount < 1 or amount > 100:
            return await ctx.send("يرجى إدخال عدد بين 1 و 100.", delete_after=6)
        try:
            await ctx.message.delete()
        except Exception:
            pass
        deleted = await ctx.channel.purge(limit=amount)
        await ctx.send(f"تم مسح `{len(deleted)}` رسالة.", delete_after=5)
        await send_log_embed(
            ctx.guild,
            "admin_action_log_channel_id",
            "مسح رسائل",
            f"**المسؤول:** {ctx.author.mention}\n**الروم:** {ctx.channel.mention}\n**العدد:** `{len(deleted)}`",
            discord.Color.blue()
        )

    @bot_client.command(name="قفل", aliases=["lock"])
    async def cmd_lock(ctx: commands.Context):
        if not has_admin_authority(ctx):
            return await ctx.send("هذا الأمر مخصص للإدارة المصرح لها.", delete_after=6)
        try:
            overwrite = ctx.channel.overwrites_for(ctx.guild.default_role)
            overwrite.send_messages = False
            await ctx.channel.set_permissions(ctx.guild.default_role, overwrite=overwrite, reason=f"قفل الروم بواسطة {ctx.author}")
            await ctx.send("تم قفل الروم بنجاح.")
            await send_log_embed(
                ctx.guild,
                "admin_action_log_channel_id",
                "قفل روم",
                f"**المسؤول:** {ctx.author.mention}\n**الروم:** {ctx.channel.mention}",
                discord.Color.orange()
            )
        except Exception as e:
            await ctx.send(f"تعذر قفل الروم: {e}")

    @bot_client.command(name="فتح", aliases=["unlock"])
    async def cmd_unlock(ctx: commands.Context):
        if not has_admin_authority(ctx):
            return await ctx.send("هذا الأمر مخصص للإدارة المصرح لها.", delete_after=6)
        try:
            overwrite = ctx.channel.overwrites_for(ctx.guild.default_role)
            overwrite.send_messages = True
            await ctx.channel.set_permissions(ctx.guild.default_role, overwrite=overwrite, reason=f"فتح الروم بواسطة {ctx.author}")
            await ctx.send("تم فتح الروم بنجاح.")
            await send_log_embed(
                ctx.guild,
                "admin_action_log_channel_id",
                "فتح روم",
                f"**المسؤول:** {ctx.author.mention}\n**الروم:** {ctx.channel.mention}",
                discord.Color.green()
            )
        except Exception as e:
            await ctx.send(f"تعذر فتح الروم: {e}")

    @bot_client.command(name="معلومات", aliases=["سيرفر", "serverinfo"])
    async def cmd_server_info(ctx: commands.Context):
        g = ctx.guild
        embed = discord.Embed(
            title=f"معلومات السيرفر — {g.name}",
            color=discord.Color.blurple(),
            timestamp=discord.utils.utcnow()
        )
        if g.icon:
            embed.set_thumbnail(url=g.icon.url)
        embed.add_field(name="المالك", value=f"<@{g.owner_id}>", inline=True)
        embed.add_field(name="عدد الأعضاء", value=f"`{g.member_count}`", inline=True)
        embed.add_field(name="عدد الرومات", value=f"`{len(g.channels)}`", inline=True)
        embed.add_field(name="عدد الرتب", value=f"`{len(g.roles)}`", inline=True)
        await ctx.send(embed=embed)

    @bot_client.command(name="عضو", aliases=["userinfo"])
    async def cmd_user_info(ctx: commands.Context, member: discord.Member = None):
        target = member or ctx.author
        roles_list = [r.mention for r in target.roles if not r.is_default()][:10]
        embed = discord.Embed(
            title=f"معلومات العضو — {target.display_name}",
            color=discord.Color.blurple(),
            timestamp=discord.utils.utcnow()
        )
        embed.set_thumbnail(url=target.display_avatar.url)
        embed.add_field(name="المعرف", value=f"`{target.id}`", inline=True)
        embed.add_field(name="أعلى رتبة", value=target.top_role.mention, inline=True)
        embed.add_field(name="الرتب", value=", ".join(roles_list) if roles_list else "`لا توجد`", inline=False)
        await ctx.send(embed=embed)

    @bot_client.tree.command(name="help", description="عرض قائمة الأوامر والأنظمة المتاحة")
    async def slash_help(interaction: discord.Interaction):
        embed = discord.Embed(
            title="دليل أوامر وأنظمة البوت",
            description=(
                "• **الإعدادات والقوائم:** `.command` | **إدارة التذاكر:** `.إدارة_التذاكر` | **بانل التذاكر:** `.بانل_تذاكر`\n"
                "• **النقاط والفعاليات:** `.نقاط`، `.إضافة_نقاط`، `.خصم_نقاط`، `.فعاليات`\n"
                "• **الأداء والملفات:** `/أداء`، `/ملاحظة`، `/ملف`، `/إجازة`، `/استمارة`\n"
                "• **المناوبات:** `/جدول-المناوبات` (`عام` / `الكل` / `تسجيل`)\n"
                "• **العقوبات والحماية:** `/تحذير`، `/تحذيرات`، `/حذف-تحذير`، `/اسكات`، `/حظر`، `/سجن`، `/حرمان`، `/فصل`\n"
                "• **الطوارئ والهجوم والردود:** `/طوارئ-تشغيل`، `/طوارئ-حالة`، `/فتح`، `/وضع-الهجوم`، `/رد`، `/سجل`، `/سحب`، `/قائمة-سوداء-إضافة`، `/كتابة`، `/نطق-اسمي`، `/نفذ`"
            ),
            color=discord.Color.blurple()
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @bot_client.tree.command(name="أداء", description="عرض أداء عضو أو ملخص أداء الإدارة")
    @app_commands.describe(member="العضو المطلوب فحص أدائه (اختياري)")
    async def slash_performance(interaction: discord.Interaction, member: discord.Member = None):
        pts_data = load_json(DATA_FILE)
        if member:
            u = pts_data.get(str(member.id), {})
            embed = discord.Embed(
                title=f"تقرير أداء — {member.display_name}",
                description=(
                    f"**النقاط:** `{u.get('points', 0)}`\n"
                    f"**التذاكر المغلقة:** `{u.get('tickets', 0)}`\n"
                    f"**الهويات المقبولة:** `{u.get('identities', 0)}`\n"
                    f"**التحذيرات المسجلة:** `{u.get('warns', 0)}`\n"
                    f"**الترقيات:** `{u.get('promotions', 0)}`"
                ),
                color=discord.Color.green()
            )
            return await interaction.response.send_message(embed=embed, ephemeral=True)

        ranked = sorted(
            [(k, v) for k, v in pts_data.items() if isinstance(v, dict)],
            key=lambda x: x[1].get("points", 0),
            reverse=True
        )[:10]
        lines = [f"`#{i}` <@{uid}> — النقاط: `{info.get('points', 0)}`" for i, (uid, info) in enumerate(ranked, 1)] or ["لا توجد بيانات أداء مسجلة."]
        embed = discord.Embed(title="أداء الطاقم الإداري", description="\n".join(lines), color=discord.Color.blurple())
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @bot_client.tree.command(name="ملاحظة", description="إضافة ملاحظة داخلية على ملف عضو")
    @app_commands.describe(member="العضو", note="نص الملاحظة")
    async def slash_note(interaction: discord.Interaction, member: discord.Member, note: str):
        if not has_admin_authority(interaction):
            return await interaction.response.send_message("هذا الأمر مخصص للإدارة المصرح لها.", ephemeral=True)
        rec = _guild_records(interaction.guild.id)
        rec.setdefault("notes", {}).setdefault(str(member.id), []).append({
            "by": interaction.user.id,
            "note": note,
            "ts": int(time.time())
        })
        _save_guild_records(interaction.guild.id, rec)
        await interaction.response.send_message(f"تمت إضافة ملاحظة داخلية على ملف {member.mention}.", ephemeral=True)

    @bot_client.tree.command(name="ملف", description="عرض ملف عضو شامل")
    @app_commands.describe(member="العضو")
    async def slash_file(interaction: discord.Interaction, member: discord.Member):
        pts_data = load_json(DATA_FILE).get(str(member.id), {})
        rec = _guild_records(interaction.guild.id)
        warns = [w for w in rec.get("warns_history", []) if w.get("user_id") == member.id]
        notes = rec.get("notes", {}).get(str(member.id), [])
        roles_str = ", ".join(r.mention for r in member.roles if not r.is_default())[:500] or "لا توجد"

        embed = discord.Embed(
            title=f"ملف العضو — {member.display_name}",
            description=(
                f"**المعرف:** `{member.id}`\n"
                f"**النقاط:** `{pts_data.get('points', 0) if isinstance(pts_data, dict) else 0}`\n"
                f"**عدد التحذيرات:** `{len(warns)}`\n"
                f"**عدد الملاحظات:** `{len(notes)}`\n"
                f"**الرتب:** {roles_str}"
            ),
            color=discord.Color.blurple(),
            timestamp=discord.utils.utcnow()
        )
        embed.set_thumbnail(url=member.display_avatar.url)
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @bot_client.tree.command(name="إجازة", description="طلب إجازة إدارية")
    @app_commands.describe(duration="مدة الإجازة", reason="سبب الإجازة")
    async def slash_leave(interaction: discord.Interaction, duration: str, reason: str):
        rec = _guild_records(interaction.guild.id)
        rec.setdefault("leaves", []).append({
            "user_id": interaction.user.id,
            "duration": duration,
            "reason": reason,
            "ts": int(time.time())
        })
        _save_guild_records(interaction.guild.id, rec)
        await send_log_embed(
            interaction.guild,
            "admin_action_log_channel_id",
            "طلب إجازة إدارية",
            f"**المقدم:** {interaction.user.mention}\n**المدة:** {duration}\n**السبب:** {reason}",
            discord.Color.blue()
        )
        await interaction.response.send_message("تم تسجيل طلب الإجازة وإرساله للإدارة.", ephemeral=True)

    @bot_client.tree.command(name="استمارة", description="تقديم استمارة رسمية")
    @app_commands.describe(details="تفاصيل الاستمارة")
    async def slash_form(interaction: discord.Interaction, details: str):
        rec = _guild_records(interaction.guild.id)
        rec.setdefault("forms", []).append({
            "user_id": interaction.user.id,
            "details": details,
            "ts": int(time.time())
        })
        _save_guild_records(interaction.guild.id, rec)
        await send_log_embed(
            interaction.guild,
            "admin_action_log_channel_id",
            "استمارة مقدمة",
            f"**العضو:** {interaction.user.mention}\n**التفاصيل:** {details}",
            discord.Color.blurple()
        )
        await interaction.response.send_message("تم استلام الاستمارة بنجاح.", ephemeral=True)

    @bot_client.tree.command(name="جدول-المناوبات", description="إدارة وعرض جدول المناوبات")
    @app_commands.describe(mode="عام أو الكل أو تسجيل", shift_info="تفاصيل المناوبة عند التسجيل")
    @app_commands.choices(mode=[
        app_commands.Choice(name="عام", value="public"),
        app_commands.Choice(name="الكل", value="all"),
        app_commands.Choice(name="تسجيل", value="register")
    ])
    async def slash_shifts(interaction: discord.Interaction, mode: app_commands.Choice[str], shift_info: str = "مناوبة إدارية"):
        rec = _guild_records(interaction.guild.id)
        shifts = rec.setdefault("shifts", [])
        if mode.value == "register":
            shifts.append({"user_id": interaction.user.id, "info": shift_info, "ts": int(time.time())})
            _save_guild_records(interaction.guild.id, rec)
            return await interaction.response.send_message("تم تسجيلك في جدول المناوبات بنجاح.", ephemeral=True)

        if not shifts:
            return await interaction.response.send_message("لا توجد مناوبات مسجلة حالياً.", ephemeral=True)

        limit = 10 if mode.value == "public" else 25
        lines = [f"`#{i}` <@{s.get('user_id')}> — {s.get('info')}" for i, s in enumerate(shifts[-limit:], 1)]
        embed = discord.Embed(title="جدول المناوبات", description="\n".join(lines), color=discord.Color.blurple())
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @bot_client.tree.command(name="حالة-البوت", description="عرض حالة البوت والخدمات")
    async def slash_bot_status(interaction: discord.Interaction):
        cfg = get_guild_config(interaction.guild)
        embed = discord.Embed(
            title="حالة البوت والأنظمة",
            description=(
                f"**الحالة:** متصل (`Online`)\n"
                f"**عدد السيرفرات:** `{len(bot_client.guilds)}`\n"
                f"**وضع الطوارئ:** `{'مفعل' if cfg.get('emergency_mode') else 'معطل'}`\n"
                f"**وضع الهجوم:** `{'مفعل' if cfg.get('attack_mode') else 'معطل'}`\n"
                f"**التقديم:** `{'مفتوح' if cfg.get('applications_open', True) else 'مغلق'}`"
            ),
            color=discord.Color.green()
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @bot_client.tree.command(name="اسكات", description="تطبيق إسكات مؤقت على عضو")
    @app_commands.describe(member="العضو", minutes="المدة بالدقائق", reason="السبب")
    async def slash_mute(interaction: discord.Interaction, member: discord.Member, minutes: int, reason: str = "مخالفة الأنظمة"):
        if not has_admin_authority(interaction):
            return await interaction.response.send_message("هذا الأمر مخصص للإدارة المصرح لها.", ephemeral=True)
        try:
            await member.timeout(discord.utils.utcnow() + timedelta(minutes=max(1, minutes)), reason=reason)
            await interaction.response.send_message(f"تم إسكات {member.mention} لمدة {minutes} دقيقة.", ephemeral=True)
        except Exception as e:
            await interaction.response.send_message(f"تعذر تنفيذ الإسكات: {e}", ephemeral=True)

    @bot_client.tree.command(name="حظر", description="حظر عضو من السيرفر")
    @app_commands.describe(member="العضو", reason="السبب")
    async def slash_ban_user(interaction: discord.Interaction, member: discord.Member, reason: str = "مخالفة جسيمة"):
        if not has_admin_authority(interaction):
            return await interaction.response.send_message("هذا الأمر مخصص للإدارة المصرح لها.", ephemeral=True)
        try:
            await member.ban(reason=reason)
            await send_log_embed(
                interaction.guild,
                "penalty_log_channel_id",
                "حظر عضو",
                f"**المسؤول:** {interaction.user.mention}\n**العضو:** {member.mention}\n**السبب:** {reason}",
                discord.Color.red()
            )
            await interaction.response.send_message(f"تم حظر {member.mention} بنجاح.", ephemeral=True)
        except Exception as e:
            await interaction.response.send_message(f"تعذر حظر العضو: {e}", ephemeral=True)

    @bot_client.tree.command(name="طوارئ-تشغيل", description="تشغيل أو إيقاف وضع الطوارئ")
    async def slash_emergency_toggle(interaction: discord.Interaction):
        if not has_admin_authority(interaction):
            return await interaction.response.send_message("هذا الأمر مخصص للإدارة المصرح لها.", ephemeral=True)
        cfg = get_guild_config(interaction.guild)
        cfg["emergency_mode"] = not bool(cfg.get("emergency_mode", False))
        save_guild_config(bot_client, interaction.guild, cfg)
        await interaction.response.send_message(
            f"تم {'تشغيل' if cfg['emergency_mode'] else 'إيقاف'} وضع الطوارئ.",
            ephemeral=True
        )

    @bot_client.tree.command(name="طوارئ-حالة", description="عرض حالة وضع الطوارئ")
    async def slash_emergency_status(interaction: discord.Interaction):
        cfg = get_guild_config(interaction.guild)
        st = "مفعل حالياً" if cfg.get("emergency_mode", False) else "معطل حالياً"
        await interaction.response.send_message(f"حالة وضع الطوارئ: `{st}`.", ephemeral=True)

    @bot_client.tree.command(name="وضع-الهجوم", description="تفعيل أو إيقاف وضع الهجوم وحماية السيرفر")
    async def slash_attack_mode(interaction: discord.Interaction):
        if not has_admin_authority(interaction):
            return await interaction.response.send_message("هذا الأمر مخصص للإدارة المصرح لها.", ephemeral=True)
        cfg = get_guild_config(interaction.guild)
        new_val = not bool(cfg.get("attack_mode", False))
        cfg["attack_mode"] = new_val
        cfg["anti_nuke_enabled"] = True
        cfg["anti_spam_enabled"] = True
        save_guild_config(bot_client, interaction.guild, cfg)
        await interaction.response.send_message(
            f"تم {'تفعيل' if new_val else 'إيقاف'} وضع الهجوم ورفع مستوى الحماية.",
            ephemeral=True
        )

    @bot_client.tree.command(name="رد", description="إضافة رد تلقائي لكلمة مفتاحية")
    @app_commands.describe(keyword="الكلمة المفتاحية", reply="نص الرد")
    async def slash_auto_reply(interaction: discord.Interaction, keyword: str, reply: str):
        if not has_admin_authority(interaction):
            return await interaction.response.send_message("هذا الأمر مخصص للإدارة المصرح لها.", ephemeral=True)
        rec = _guild_records(interaction.guild.id)
        rec.setdefault("auto_replies", {})[keyword.strip()] = reply.strip()
        _save_guild_records(interaction.guild.id, rec)
        await interaction.response.send_message(f"تم حفظ الرد التلقائي للكلمة `{keyword.strip()}`.", ephemeral=True)

    @bot_client.tree.command(name="سجل", description="عرض سجل الإجراءات الأخيرة في السيرفر")
    async def slash_log_view(interaction: discord.Interaction):
        rec = _guild_records(interaction.guild.id)
        warns = rec.get("warns_history", [])[-5:]
        lines = [f"• تحذير: <@{w.get('user_id')}> — {w.get('reason')}" for w in warns] or ["لا توجد سجلات حديثة."]
        embed = discord.Embed(title="آخر السجلات المسجلة", description="\n".join(lines), color=discord.Color.blurple())
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @bot_client.tree.command(name="سحب", description="سحب رتبة أو تسجيل سحب")
    @app_commands.describe(member="العضو", role="الرتبة المراد سحبها (اختياري)")
    async def slash_pull(interaction: discord.Interaction, member: discord.Member, role: discord.Role = None):
        if not has_admin_authority(interaction):
            return await interaction.response.send_message("هذا الأمر مخصص للإدارة المصرح لها.", ephemeral=True)
        if role and role < interaction.guild.me.top_role and role in member.roles:
            await member.remove_roles(role, reason=f"سحب بواسطة {interaction.user}")
            return await interaction.response.send_message(f"تم سحب رتبة {role.mention} من {member.mention}.", ephemeral=True)
        await interaction.response.send_message(f"تم تسجيل عملية السحب للعضو {member.mention}.", ephemeral=True)

    @bot_client.tree.command(name="قائمة-سوداء-إضافة", description="إضافة عضو إلى القائمة السوداء")
    @app_commands.describe(member="العضو", reason="السبب")
    async def slash_blacklist_add(interaction: discord.Interaction, member: discord.Member, reason: str = "مخالفة"):
        if not has_admin_authority(interaction):
            return await interaction.response.send_message("هذا الأمر مخصص للإدارة المصرح لها.", ephemeral=True)
        rec = _guild_records(interaction.guild.id)
        bl = rec.setdefault("blacklist", [])
        if member.id not in [x.get("user_id") for x in bl]:
            bl.append({"user_id": member.id, "reason": reason, "ts": int(time.time())})
            _save_guild_records(interaction.guild.id, rec)
        await interaction.response.send_message(f"تمت إضافة {member.mention} إلى القائمة السوداء.", ephemeral=True)

    @bot_client.tree.command(name="كتابة", description="إرسال إعلان أو رسالة إدارية منسقة")
    @app_commands.describe(text="نص الرسالة", channel="الروم المستهدف (اختياري)")
    async def slash_write(interaction: discord.Interaction, text: str, channel: discord.TextChannel = None):
        if not has_admin_authority(interaction):
            return await interaction.response.send_message("هذا الأمر مخصص للإدارة المصرح لها.", ephemeral=True)
        target_ch = channel or interaction.channel
        embed = discord.Embed(description=text[:4000], color=discord.Color.blurple(), timestamp=discord.utils.utcnow())
        await target_ch.send(embed=embed)
        await interaction.response.send_message("تم إرسال الرسالة بنجاح.", ephemeral=True)

    @bot_client.tree.command(name="نطق-اسمي", description="تحديد اسم عرض مخصص للبوت في السيرفر")
    @app_commands.describe(nickname="الاسم الجديد للبوت")
    async def slash_bot_speak_name(interaction: discord.Interaction, nickname: str):
        if not has_admin_authority(interaction):
            return await interaction.response.send_message("هذا الأمر مخصص للإدارة المصرح لها.", ephemeral=True)
        cfg = get_guild_config(interaction.guild)
        cfg["bot_nick"] = nickname.strip()[:32]
        save_guild_config(bot_client, interaction.guild, cfg)
        if interaction.guild.me:
            try:
                await interaction.guild.me.edit(nick=cfg["bot_nick"] or None, reason="تحديث اسم البوت")
            except Exception as e:
                return await interaction.response.send_message(f"تعذر تحديث الاسم: {e}", ephemeral=True)
        await interaction.response.send_message(f"تم تحديث اسم البوت في السيرفر إلى `{cfg['bot_nick']}`.", ephemeral=True)

    @bot_client.tree.command(name="نفذ", description="تنفيذ إجراء إداري محدد (قفل الروم أو مسح أو تفعيل الحماية)")
    @app_commands.describe(action="نوع الإجراء: قفل أو فتح أو مسح أو حماية")
    @app_commands.choices(action=[
        app_commands.Choice(name="قفل الروم", value="lock"),
        app_commands.Choice(name="فتح الروم", value="unlock"),
        app_commands.Choice(name="مسح 10 رسائل", value="clear10"),
        app_commands.Choice(name="تفعيل الحماية", value="protect")
    ])
    async def slash_execute(interaction: discord.Interaction, action: app_commands.Choice[str]):
        if not has_admin_authority(interaction):
            return await interaction.response.send_message("هذا الأمر مخصص للإدارة المصرح لها.", ephemeral=True)
        if action.value == "lock":
            ow = interaction.channel.overwrites_for(interaction.guild.default_role)
            ow.send_messages = False
            await interaction.channel.set_permissions(interaction.guild.default_role, overwrite=ow)
            await interaction.response.send_message("تم قفل الروم.", ephemeral=True)
        elif action.value == "unlock":
            ow = interaction.channel.overwrites_for(interaction.guild.default_role)
            ow.send_messages = True
            await interaction.channel.set_permissions(interaction.guild.default_role, overwrite=ow)
            await interaction.response.send_message("تم فتح الروم.", ephemeral=True)
        elif action.value == "clear10":
            deleted = await interaction.channel.purge(limit=10)
            await interaction.response.send_message(f"تم مسح `{len(deleted)}` رسالة.", ephemeral=True)
        elif action.value == "protect":
            cfg = get_guild_config(interaction.guild)
            cfg["anti_nuke_enabled"] = True
            cfg["anti_spam_enabled"] = True
            save_guild_config(bot_client, interaction.guild, cfg)
            await interaction.response.send_message("تم تفعيل أنظمة الحماية بالكامل.", ephemeral=True)

async def handle_anti_spam_and_replies(message: discord.Message) -> bool:
    if message.author.bot or not message.guild or not isinstance(message.author, discord.Member):
        return False

    rec = _guild_records(message.guild.id)
    bl_ids = {x.get("user_id") for x in rec.get("blacklist", [])}
    if message.author.id in bl_ids:
        try:
            await message.delete()
        except Exception:
            pass
        return True

    cfg = get_guild_config(message.guild)
    if cfg.get("anti_spam_enabled", True) and not (is_deputy_or_owner(message.author, message.guild) or message.author.guild_permissions.administrator):
        now = time.time()
        key = (message.guild.id, message.author.id)
        window = int(cfg.get("spam_window_seconds", 6))
        limit_cnt = int(cfg.get("max_spam_messages", 5))
        dq = _spam_tracker[key]
        dq.append(now)
        while dq and now - dq[0] > window:
            dq.popleft()
        if len(dq) >= limit_cnt:
            dq.clear()
            try:
                await message.delete()
            except Exception:
                pass
            try:
                await message.author.timeout(discord.utils.utcnow() + timedelta(minutes=5), reason="نظام الحماية: سبام")
            except Exception:
                pass
            await send_log_embed(
                message.guild,
                "penalty_log_channel_id",
                "تنبيه نظام الحماية: مكافحة السبام",
                f"**العضو:** {message.author.mention}\n**الروم:** {message.channel.mention}\n**الإجراء:** إسكات مؤقت 5 دقائق.",
                discord.Color.red()
            )
            return True

    replies = rec.get("auto_replies", {})
    txt = message.content.strip()
    if txt in replies and not txt.startswith(("!", ".")):
        await message.reply(replies[txt][:2000], mention_author=False)
    return False

async def _strip_dangerous_permissions(member: discord.Member, reason: str) -> None:
    for role in member.roles:
        if role.is_default() or role >= member.guild.me.top_role or role.managed:
            continue
        perms = role.permissions
        if perms.administrator or perms.manage_channels or perms.manage_guild or perms.ban_members or perms.kick_members:
            try:
                await member.remove_roles(role, reason=reason)
            except Exception:
                pass

async def monitor_guild_channel_delete(channel: discord.abc.GuildChannel) -> None:
    guild = getattr(channel, "guild", None)
    if not guild:
        return
    cfg = get_guild_config(guild)
    if not cfg.get("anti_nuke_enabled", True):
        return

    actor = None
    try:
        async for entry in guild.audit_logs(limit=3, action=discord.AuditLogAction.channel_delete):
            if entry.target and entry.target.id == channel.id:
                actor = entry.user
                break
    except Exception:
        return

    if not actor or actor.bot or actor.id == guild.owner_id:
        return
    member = guild.get_member(actor.id)
    if not member or is_deputy_or_owner(member, guild):
        return

    now = time.time()
    key = (guild.id, member.id)
    dq = _channel_delete_tracker[key]
    dq.append(now)
    while dq and now - dq[0] > 15:
        dq.popleft()

    max_del = int(cfg.get("max_channel_deletes", 2))
    if len(dq) >= max_del:
        dq.clear()
        await _strip_dangerous_permissions(member, "نظام الحماية: حذف متعدد للرومات")
        await send_log_embed(
            guild,
            "admin_action_log_channel_id",
            "إجراء حماية طارئ: حذف رومات متكرر",
            f"**المتسبب:** {member.mention}\n**الروم المحذوف:** `#{channel.name}`\n**الإجراء:** سحب الصلاحيات الحساسة تلقائياً.",
            discord.Color.dark_red()
        )

async def monitor_guild_update(before: discord.Guild, after: discord.Guild) -> None:
    cfg = get_guild_config(after)
    if not cfg.get("anti_nuke_enabled", True):
        return
    if before.name == after.name:
        return

    actor = None
    try:
        async for entry in after.audit_logs(limit=3, action=discord.AuditLogAction.guild_update):
            actor = entry.user
            break
    except Exception:
        return

    if not actor or actor.bot or actor.id == after.owner_id:
        return
    member = after.get_member(actor.id)
    if not member or is_deputy_or_owner(member, after):
        return

    now = time.time()
    key = (after.id, member.id)
    dq = _guild_rename_tracker[key]
    dq.append(now)
    while dq and now - dq[0] > 20:
        dq.popleft()

    if len(dq) >= 2:
        dq.clear()
        await _strip_dangerous_permissions(member, "نظام الحماية: محاولة تغيير اسم السيرفر")
        try:
            await after.edit(name=before.name, reason="نظام الحماية: استعادة اسم السيرفر")
        except Exception:
            pass
        await send_log_embed(
            after,
            "admin_action_log_channel_id",
            "إجراء حماية طارئ: تغيير اسم السيرفر",
            f"**المتسبب:** {member.mention}\n**الاسم السابق:** `{before.name}`\n**الاسم الجديد:** `{after.name}`\n**الإجراء:** استعادة الاسم وسحب الصلاحيات الحساسة.",
            discord.Color.dark_red()
        )

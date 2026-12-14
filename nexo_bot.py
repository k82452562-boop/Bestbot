import asyncio
import datetime
import os
import re
import time
from collections import defaultdict, deque

import discord
from discord.ext import commands

from commands_catalog import CATEGORIES, COMMAND_DEFINITIONS
from database import (
    add_event_participant,
    add_message_xp,
    adjust_staff_points,
    create_application_submission,
    get_guild_config,
    log_event,
)
from web_dashboard import BOT_INVITE_URL, set_bot_instance


class NexoBot(commands.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.all()
        super().__init__(command_prefix=self._dynamic_prefix, intents=intents, help_command=None)
        self.spam_tracker: dict[tuple[str, str], deque[float]] = defaultdict(lambda: deque(maxlen=10))
        self.nuke_tracker: dict[tuple[str, str, str], deque[float]] = defaultdict(lambda: deque(maxlen=15))

    async def _dynamic_prefix(self, bot: commands.Bot, message: discord.Message) -> str:
        if not message.guild:
            return "!"
        cfg = get_guild_config(str(message.guild.id), message.guild.name)
        return cfg.get("prefix", "!") or "!"

    async def setup_hook(self) -> None:
        set_bot_instance(self)

    def _get_log_channel(self, guild: discord.Guild, category: str) -> discord.TextChannel | None:
        cfg = get_guild_config(str(guild.id), guild.name)
        logs_map = cfg.get("logs", {})
        cid = logs_map.get(category) or logs_map.get("general") or ""
        if str(cid).isdigit():
            ch = guild.get_channel(int(cid))
            if isinstance(ch, discord.TextChannel):
                return ch
        return None

    async def send_log(self, guild: discord.Guild, category: str, title: str, description: str, color: int = 0x2B2D31) -> None:
        ch = self._get_log_channel(guild, category)
        if not ch:
            return
        cfg = get_guild_config(str(guild.id), guild.name)
        embed = discord.Embed(
            title=title,
            description=description,
            color=color,
            timestamp=datetime.datetime.now(datetime.timezone.utc),
        )
        embed.set_footer(text=cfg.get("embed_footer") or "NEXO SYSTEM")
        try:
            await ch.send(embed=embed)
        except discord.HTTPException:
            pass

    def dispatch_dashboard_log(self, guild_id: str, category: str, action: str, details: str = "") -> None:
        if not self.loop or not guild_id.isdigit():
            return
        guild = self.get_guild(int(guild_id))
        if guild:
            asyncio.run_coroutine_threadsafe(self.send_log(guild, category, f"لوحة التحكم • {action}", details), self.loop)

    def dispatch_application_result(self, guild_id: str, submission: dict) -> None:
        if not self.loop or not guild_id.isdigit():
            return
        guild = self.get_guild(int(guild_id))
        if not guild:
            return
        status_ar = "تم القبول ✅" if submission.get("status") == "accepted" else "تم الرفض ❌"
        desc = f"المتقدم: <@{submission.get('applicant_id')}>\nالنموذج: **{submission.get('app_title')}**\nالحالة: **{status_ar}**"
        asyncio.run_coroutine_threadsafe(self.send_log(guild, "applications", "نتيجة مراجعة تقديم", desc), self.loop)

    async def on_member_join(self, member: discord.Member) -> None:
        cfg = get_guild_config(str(member.guild.id), member.guild.name)
        await self.send_log(member.guild, "members", "دخول عضو جديد", f"العضو: {member.mention} (`{member.id}`)", 0x22C55E)
        comm = cfg.get("community", {})
        if comm.get("welcome_enabled") and str(comm.get("welcome_channel_id", "")).isdigit():
            wch = member.guild.get_channel(int(comm["welcome_channel_id"]))
            if isinstance(wch, discord.TextChannel):
                msg = str(comm.get("welcome_message", "")).format(
                    user=member.mention, guild=member.guild.name, count=member.guild.member_count
                )
                await wch.send(msg)

    async def on_member_remove(self, member: discord.Member) -> None:
        await self.send_log(member.guild, "members", "خروج عضو من السيرفر", f"العضو: {member} (`{member.id}`)", 0xEF4444)

    async def on_message_delete(self, message: discord.Message) -> None:
        if not message.guild or message.author.bot:
            return
        await self.send_log(
            message.guild,
            "messages",
            "حذف رسالة",
            f"الكاتب: {message.author.mention}\nالروم: {message.channel.mention}\nالمحتوى: {message.content[:800] or '[مرفق/إمبيد]'}",
        )

    async def on_message_edit(self, before: discord.Message, after: discord.Message) -> None:
        if not before.guild or before.author.bot or before.content == after.content:
            return
        await self.send_log(
            before.guild,
            "messages",
            "تعديل رسالة",
            f"الكاتب: {before.author.mention}\nالروم: {before.channel.mention}\nقبل: {before.content[:400]}\nبعد: {after.content[:400]}",
        )

    async def _apply_security_punishment(self, guild: discord.Guild, offender: discord.Member, reason: str) -> None:
        cfg = get_guild_config(str(guild.id), guild.name)
        sec = cfg.get("security", {})
        if offender.id == guild.owner_id or str(offender.id) in [str(x) for x in sec.get("whitelist_users", [])]:
            return
        punish = sec.get("punishment", "strip_roles")
        try:
            if punish == "ban":
                await offender.ban(reason=reason)
            elif punish == "kick":
                await offender.kick(reason=reason)
            elif punish == "timeout":
                await offender.timeout(datetime.timedelta(minutes=15), reason=reason)
            else:
                removable = [r for r in offender.roles if r != guild.default_role and r < guild.me.top_role]
                if removable:
                    await offender.remove_roles(*removable, reason=reason)
        except discord.HTTPException:
            pass
        log_event(str(guild.id), "security", f"إجراء أمني ضد {offender}", reason, str(offender.id))
        await self.send_log(guild, "security", "تنبيه حماية أمنية", f"العضو: {offender.mention} (`{offender.id}`)\nالسبب: {reason}", 0xEF4444)

    async def on_message(self, message: discord.Message) -> None:
        if not message.guild or message.author.bot:
            return
        gid = str(message.guild.id)
        cfg = get_guild_config(gid, message.guild.name)
        sec = cfg.get("security", {})

        if sec.get("enabled"):
            if sec.get("anti_spam"):
                q = self.spam_tracker[(gid, str(message.author.id))]
                now = time.time()
                q.append(now)
                recent = [t for t in q if now - t <= 6]
                if len(recent) >= 6:
                    await self._apply_security_punishment(message.guild, message.author, "رصد سبام متكرر")
                    return

            if sec.get("anti_mass_mention") and len(message.mentions) >= 5:
                await self._apply_security_punishment(message.guild, message.author, "منشن جماعي مفرط")
                return

            if sec.get("anti_suspicious_links") and re.search(r"https?://\S+", message.content):
                if not message.author.guild_permissions.manage_messages:
                    try:
                        await message.delete()
                    except discord.HTTPException:
                        pass
                    await self.send_log(message.guild, "security", "حذف رابط", f"العضو: {message.author.mention} في {message.channel.mention}")

            for bw in sec.get("banned_words", []):
                if bw and bw.lower() in message.content.lower():
                    try:
                        await message.delete()
                    except discord.HTTPException:
                        pass
                    await self.send_log(message.guild, "security", "حذف كلمة ممنوعة", f"العضو: {message.author.mention} في {message.channel.mention}")
                    break

        comm = cfg.get("community", {})
        if comm.get("levels_enabled"):
            add_message_xp(gid, str(message.author.id), int(comm.get("xp_per_message", 15)))

        prefix = await self._dynamic_prefix(self, message)
        if message.content.startswith(prefix):
            raw_cmd = message.content[len(prefix):].strip().split()[0].lower() if message.content[len(prefix):].strip() else ""
            disabled = (cfg.get("commands_control") or {}).get("disabled_commands", [])
            if raw_cmd in disabled:
                await message.reply("هذا الأمر معطّل حالياً من لوحة التحكم.", mention_author=False)
                return
            customs = (cfg.get("commands_control") or {}).get("custom_commands", {})
            if raw_cmd in customs:
                await message.reply(str(customs[raw_cmd]), mention_author=False)
                return

        await self.process_commands(message)

    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        cfg = get_guild_config(str(channel.guild.id), channel.guild.name)
        await self.send_log(channel.guild, "channels", "حذف روم", f"الاسم: `#{channel.name}` (`{channel.id}`)")
        if cfg.get("security", {}).get("enabled") and cfg.get("security", {}).get("anti_channel_nuke"):
            async for entry in channel.guild.audit_logs(limit=1, action=discord.AuditLogAction.channel_delete):
                if entry.user and not entry.user.bot:
                    member = channel.guild.get_member(entry.user.id)
                    if member:
                        await self._apply_security_punishment(channel.guild, member, f"حذف الروم {channel.name}")

    async def on_guild_role_delete(self, role: discord.Role) -> None:
        cfg = get_guild_config(str(role.guild.id), role.guild.name)
        await self.send_log(role.guild, "roles", "حذف رتبة", f"الرتبة: `{role.name}` (`{role.id}`)")
        if cfg.get("security", {}).get("enabled") and cfg.get("security", {}).get("anti_role_nuke"):
            async for entry in role.guild.audit_logs(limit=1, action=discord.AuditLogAction.role_delete):
                if entry.user and not entry.user.bot:
                    member = role.guild.get_member(entry.user.id)
                    if member:
                        await self._apply_security_punishment(role.guild, member, f"حذف الرتبة {role.name}")


bot = NexoBot()


@bot.command(name="help")
async def cmd_help(ctx: commands.Context, section: str = "") -> None:
    if not section:
        lines = [f"• **`{k}`** — {v}" for k, v in CATEGORIES.items()]
        embed = discord.Embed(
            title=f"قائمة أقسام NEXO SYSTEM ({len(COMMAND_DEFINITIONS)} أمر)",
            description="\n".join(lines) + f"\n\n[إضافة البوت إلى سيرفرك]({BOT_INVITE_URL})",
            color=0x2B2D31,
        )
        await ctx.send(embed=embed)
        return
    matched = [f"`!{c[0]}`: {c[2]}" for c in COMMAND_DEFINITIONS if c[1] == section.lower()]
    if not matched:
        await ctx.send("القسم غير موجود. اكتب `!help` لعرض الأقسام.")
        return
    await ctx.send(f"**أوامر قسم {section}:**\n" + "\n".join(matched[:25]))


@bot.command(name="ban")
@commands.has_permissions(ban_members=True)
async def cmd_ban(ctx: commands.Context, member: discord.Member, *, reason: str = "مخالفة القوانين") -> None:
    await member.ban(reason=reason)
    log_event(str(ctx.guild.id), "penalties", f"حظر {member}", reason, str(ctx.author.id))
    await bot.send_log(ctx.guild, "penalties", "إجراء حظر (Ban)", f"العضو: {member} (`{member.id}`)\nبواسطة: {ctx.author.mention}\nالسبب: {reason}", 0xEF4444)
    await ctx.send(f"تم حظر {member.mention} — السبب: {reason}")


@bot.command(name="kick")
@commands.has_permissions(kick_members=True)
async def cmd_kick(ctx: commands.Context, member: discord.Member, *, reason: str = "مخالفة القوانين") -> None:
    await member.kick(reason=reason)
    log_event(str(ctx.guild.id), "penalties", f"طرد {member}", reason, str(ctx.author.id))
    await bot.send_log(ctx.guild, "penalties", "إجراء طرد (Kick)", f"العضو: {member} (`{member.id}`)\nبواسطة: {ctx.author.mention}\nالسبب: {reason}", 0xF59E0B)
    await ctx.send(f"تم طرد {member.mention} — السبب: {reason}")


@bot.command(name="timeout")
@commands.has_permissions(moderate_members=True)
async def cmd_timeout(ctx: commands.Context, member: discord.Member, minutes: int = 10, *, reason: str = "مخالفة") -> None:
    await member.timeout(datetime.timedelta(minutes=max(1, minutes)), reason=reason)
    log_event(str(ctx.guild.id), "penalties", f"تايم أوت {member} ({minutes}د)", reason, str(ctx.author.id))
    await bot.send_log(ctx.guild, "penalties", "إجراء تايم أوت", f"العضو: {member.mention}\nالمدة: {minutes} دقيقة\nالسبب: {reason}", 0xF59E0B)
    await ctx.send(f"تم تطبيق التايم أوت على {member.mention} لمدة {minutes} دقيقة.")


@bot.command(name="clear")
@commands.has_permissions(manage_messages=True)
async def cmd_clear(ctx: commands.Context, amount: int = 10) -> None:
    deleted = await ctx.channel.purge(limit=min(max(1, amount), 100) + 1)
    await ctx.send(f"تم مسح {max(0, len(deleted) - 1)} رسالة.", delete_after=4)


@bot.command(name="userinfo")
async def cmd_userinfo(ctx: commands.Context, member: discord.Member | None = None) -> None:
    target = member or ctx.author
    embed = discord.Embed(title=f"معلومات العضو • {target}", color=0x2B2D31)
    embed.add_field(name="المعرف ID", value=str(target.id))
    embed.add_field(name="تاريخ دخول السيرفر", value=str(target.joined_at)[:10] if target.joined_at else "غير متوفر")
    embed.add_field(name="أعلى رتبة", value=target.top_role.mention)
    await ctx.send(embed=embed)


@bot.command(name="serverinfo")
async def cmd_serverinfo(ctx: commands.Context) -> None:
    g = ctx.guild
    embed = discord.Embed(title=f"معلومات السيرفر • {g.name}", color=0x2B2D31)
    embed.add_field(name="المعرف ID", value=str(g.id))
    embed.add_field(name="عدد الأعضاء", value=str(g.member_count))
    embed.add_field(name="عدد الرتب", value=str(len(g.roles)))
    await ctx.send(embed=embed)


@bot.command(name="points")
async def cmd_points(ctx: commands.Context, member: discord.Member | None = None) -> None:
    target = member or ctx.author
    pts = adjust_staff_points(str(ctx.guild.id), str(target.id), 0, "استعلام نقاط", str(ctx.author.id))
    await ctx.send(f"رصيد نقاط {target.mention}: **{pts}** نقطة.")


@bot.command(name="addpoints")
@commands.has_permissions(administrator=True)
async def cmd_addpoints(ctx: commands.Context, member: discord.Member, delta: int, *, reason: str = "إنجاز إداري") -> None:
    pts = adjust_staff_points(str(ctx.guild.id), str(member.id), delta, reason, str(ctx.author.id))
    log_event(str(ctx.guild.id), "points", f"تعديل نقاط {member} ({delta:+d})", reason, str(ctx.author.id))
    await bot.send_log(ctx.guild, "points", "تعديل نقاط إداري", f"الإداري: {member.mention}\nالتغيير: `{delta:+d}`\nالسبب: {reason}\nالرصيد الحالي: **{pts}**")
    await ctx.send(f"تم تحديث نقاط {member.mention} إلى **{pts}** نقطة.")


@bot.command(name="apply")
async def cmd_apply(ctx: commands.Context, app_index: int = 1) -> None:
    cfg = get_guild_config(str(ctx.guild.id), ctx.guild.name)
    apps = [a for a in cfg.get("applications", []) if a.get("enabled", True)]
    if not apps or app_index < 1 or app_index > len(apps):
        await ctx.send("لا يوجد نموذج تقديم متاح بهذا الرقم حالياً.")
        return
    chosen = apps[app_index - 1]
    answers: dict[str, str] = {}
    await ctx.send(f"بدء التقديم على **{chosen['title']}**. أجب على كل سؤال خلال 60 ثانية:")
    for q in chosen.get("questions", []):
        prompt = f"**{q['text']}** {'(أجب بـ نعم أو لا)' if q.get('type') == 'yes_no' else ''}"
        await ctx.send(prompt)
        try:
            reply = await bot.wait_for(
                "message",
                timeout=60.0,
                check=lambda m: m.author.id == ctx.author.id and m.channel.id == ctx.channel.id,
            )
            answers[q["text"]] = reply.content.strip()
        except asyncio.TimeoutError:
            await ctx.send("انتهى وقت الإجابة، تم إلغاء التقديم.")
            return
    sub_id = create_application_submission(
        str(ctx.guild.id), chosen["id"], chosen["title"], str(ctx.author.id), str(ctx.author), answers
    )
    log_event(str(ctx.guild.id), "applications", f"تقديم جديد #{sub_id} ({chosen['title']})", f"المتقدم: <@{ctx.author.id}>", str(ctx.author.id))
    await bot.send_log(ctx.guild, "applications", f"طلب تقديم جديد #{sub_id}", f"النموذج: **{chosen['title']}**\nالمتقدم: {ctx.author.mention}")
    await ctx.send(f"تم إرسال طلبك بنجاح برقم **#{sub_id}**.")


@bot.command(name="join")
async def cmd_join_event(ctx: commands.Context, event_id: str) -> None:
    cfg = get_guild_config(str(ctx.guild.id), ctx.guild.name)
    ev = next((e for e in cfg.get("events", []) if str(e.get("id")) == event_id), None)
    if not ev:
        await ctx.send("لم يتم العثور على فعالية بهذا المعرف.")
        return
    add_event_participant(str(ctx.guild.id), event_id, str(ctx.author.id), str(ctx.author), 0)
    log_event(str(ctx.guild.id), "events", f"انضمام {ctx.author} للفعالية {ev['title']}", "", str(ctx.author.id))
    await ctx.send(f"تم تسجيل مشاركتك في فعالية **{ev['title']}**.")


@bot.event
async def on_command_error(ctx: commands.Context, error: commands.CommandError) -> None:
    if isinstance(error, commands.MissingPermissions):
        await ctx.send("ليس لديك الصلاحية المطلوبة لاستخدام هذا الأمر.")
    elif isinstance(error, commands.CommandNotFound):
        return
    else:
        await ctx.send(f"تعذر تنفيذ الأمر: {error}")


def run_discord_bot() -> None:
    token = os.getenv("DISCORD_TOKEN", "").strip()
    if not token:
        raise RuntimeError("DISCORD_TOKEN غير مضبوط في متغيرات البيئة.")
    bot.run(token)

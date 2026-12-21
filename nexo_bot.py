import asyncio
import datetime
import json
import os
import time
from typing import Any

import discord
from discord.ext import commands, tasks
from discord import app_commands
from promotion_service import award_staff_action, is_staff_member

from commands_catalog import CATEGORIES, COMMAND_DEFINITIONS
from database import (
    _connect,
    add_message_xp,
    adjust_staff_points,
    create_application_submission,
    create_time_machine_snapshot,
    get_guild_config,
    get_guild_overview,
    init_db,
    log_event,
    save_guild_config,
)

BOT_TOKEN = os.getenv("DISCORD_TOKEN", "")
DEFAULT_PREFIX = "."

intents = discord.Intents.default()
intents.message_content = True
intents.members = True
intents.guilds = True
intents.voice_states = True

def resolve_prefix(bot_instance, message):
    if message.guild:
        try:
            return str(get_guild_config(str(message.guild.id), message.guild.name).get("prefix", DEFAULT_PREFIX))
        except Exception:
            pass
    return DEFAULT_PREFIX

bot = commands.Bot(command_prefix=resolve_prefix, intents=intents, help_command=None)


def _schedule_coro(coro) -> None:
    """Schedule a coroutine safely on the bot event loop."""
    try:
        loop = bot.loop
        if loop and loop.is_running():
            loop.call_soon_threadsafe(asyncio.create_task, coro)
            return
    except Exception:
        pass
    try:
        coro.close()
    except Exception:
        pass

_spam_tracker: dict[tuple[str, str], list[float]] = {}
_nuke_tracker: dict[tuple[str, str], list[float]] = {}
_xp_cooldowns: dict[tuple[str, str], float] = {}


def _is_admin_or_staff(member: discord.Member, cfg: dict[str, Any]) -> bool:
    if member.guild_permissions.administrator or member.guild_permissions.manage_guild:
        return True
    role_ids = {str(r.id) for r in member.roles}
    staff_ids = {
        str(cfg.get("roles", {}).get("admin", "")),
        str(cfg.get("roles", {}).get("moderator", "")),
        str(cfg.get("roles", {}).get("helper", "")),
    }
    return bool(role_ids & staff_ids)


def _send_log(guild: discord.Guild, category: str, title: str, description: str) -> None:
    cfg = get_guild_config(str(guild.id), guild.name)
    ch_id = str(cfg.get("logs", {}).get(category) or cfg.get("channels", {}).get("logs") or "").strip()
    if not ch_id.isdigit():
        return
    channel = guild.get_channel(int(ch_id))
    if not isinstance(channel, discord.TextChannel):
        return
    emb = discord.Embed(
        title=title,
        description=description[:3900],
        color=0x2B2D31,
        timestamp=datetime.datetime.now(datetime.timezone.utc),
    )
    emb.set_footer(text=cfg.get("embed_footer", "NEXO SYSTEM"))
    _schedule_coro(channel.send(embed=emb))


def _dispatch_dashboard_log(guild_id: str, category: str, title: str, description: str) -> None:
    if not str(guild_id).isdigit():
        return
    guild = bot.get_guild(int(guild_id))
    if guild:
        _send_log(guild, category, title, description)


def _dispatch_text_to_channel(guild_id: str, channel_id: str, content: str, dispatch_type: str = "announce") -> bool:
    if not (str(guild_id).isdigit() and str(channel_id).isdigit()):
        return False
    guild = bot.get_guild(int(guild_id))
    if not guild:
        return False
    ch = guild.get_channel(int(channel_id))
    if not isinstance(ch, discord.TextChannel):
        return False

    async def _send() -> None:
        await ch.send(content[:3900])
        with _connect() as conn:
            conn.execute(
                "INSERT INTO dispatch_history (guild_id, dispatch_type, target_info, summary) VALUES (?, ?, ?, ?)",
                (str(guild_id), dispatch_type, f"#{ch.name} ({ch.id})", content[:200]),
            )

    _schedule_coro(_send())
    return True


def _dispatch_dm_to_user(guild_id: str, user_id: str, text: str) -> bool:
    if not (str(guild_id).isdigit() and str(user_id).isdigit()):
        return False
    guild = bot.get_guild(int(guild_id))
    if not guild:
        return False

    async def _dm() -> None:
        member = guild.get_member(int(user_id))
        if not member:
            try:
                member = await guild.fetch_member(int(user_id))
            except Exception:
                member = None
        if member:
            personalized = text.replace("{user}", member.mention).replace("{username}", member.display_name)
            await member.send(personalized[:1900])
            with _connect() as conn:
                conn.execute(
                    "INSERT INTO dispatch_history (guild_id, dispatch_type, target_info, summary) VALUES (?, ?, ?, ?)",
                    (str(guild_id), "dm", f"{member} ({member.id})", personalized[:200]),
                )

    _schedule_coro(_dm())
    return True


def _dispatch_application_result(guild_id: str, sub: dict[str, Any]) -> None:
    if not str(guild_id).isdigit():
        return
    guild = bot.get_guild(int(guild_id))
    if not guild:
        return
    cfg = get_guild_config(guild_id, guild.name)

    async def _apply() -> None:
        app_cfg = next((a for a in cfg.get("applications", []) if a.get("id") == sub.get("app_id")), None)
        reward_role_id = str((app_cfg or {}).get("reward_role_id", "")).strip()
        member = guild.get_member(int(sub["applicant_id"]))
        if not member:
            try:
                member = await guild.fetch_member(int(sub["applicant_id"]))
            except Exception:
                member = None
        if member and sub.get("status") == "accepted" and reward_role_id.isdigit():
            role = guild.get_role(int(reward_role_id))
            if role:
                try:
                    await member.add_roles(role, reason="قبول تقديم عبر NEXO SYSTEM")
                except Exception:
                    pass
        if member:
            msg = (
                f"تم **قبول** تقديمك في **{sub['app_title']}**."
                if sub.get("status") == "accepted"
                else f"نعتذر، تم **رفض** تقديمك في **{sub['app_title']}**."
            )
            if sub.get("review_note"):
                msg += f"\nملاحظة: {sub['review_note']}"
            try:
                await member.send(msg)
            except Exception:
                pass

    _schedule_coro(_apply())


bot.dispatch_dashboard_log = _dispatch_dashboard_log  # type: ignore[attr-defined]
bot.dispatch_text_to_channel = _dispatch_text_to_channel  # type: ignore[attr-defined]
bot.dispatch_dm_to_user = _dispatch_dm_to_user  # type: ignore[attr-defined]
bot.dispatch_application_result = _dispatch_application_result  # type: ignore[attr-defined]


class RatingView(discord.ui.View):
    def __init__(self, guild_id: str, ticket_id: int):
        super().__init__(timeout=600)
        self.guild_id = guild_id
        self.ticket_id = ticket_id

    @discord.ui.button(label="⭐ 1", style=discord.ButtonStyle.secondary)
    async def r1(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._save_rating(interaction, 1)

    @discord.ui.button(label="⭐⭐ 2", style=discord.ButtonStyle.secondary)
    async def r2(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._save_rating(interaction, 2)

    @discord.ui.button(label="⭐⭐⭐ 3", style=discord.ButtonStyle.secondary)
    async def r3(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._save_rating(interaction, 3)

    @discord.ui.button(label="⭐⭐⭐⭐ 4", style=discord.ButtonStyle.secondary)
    async def r4(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._save_rating(interaction, 4)

    @discord.ui.button(label="⭐⭐⭐⭐⭐ 5", style=discord.ButtonStyle.success)
    async def r5(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._save_rating(interaction, 5)

    async def _save_rating(self, interaction: discord.Interaction, stars: int) -> None:
        with _connect() as conn:
            conn.execute(
                "UPDATE tickets_log SET rating = ? WHERE id = ? AND guild_id = ?",
                (stars, self.ticket_id, self.guild_id),
            )
        await interaction.response.send_message(f"شكراً لتقييمك ({stars}/5 نجوم).", ephemeral=True)


class TicketControlView(discord.ui.View):
    def __init__(self, guild_id: str, ticket_id: int, is_test: bool = False):
        super().__init__(timeout=None)
        self.guild_id = guild_id
        self.ticket_id = ticket_id
        self.is_test = is_test

    @discord.ui.button(label="استلام التذكرة", style=discord.ButtonStyle.primary, custom_id="nx_tkt_claim")
    async def claim(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return await interaction.response.send_message("هذا الإجراء متاح داخل السيرفر فقط.", ephemeral=True)
        cfg = get_guild_config(self.guild_id, interaction.guild.name)
        if not is_staff_member(interaction.user, cfg):
            return await interaction.response.send_message("لا تملك رتبة تسمح لك باستلام التذاكر.", ephemeral=True)
        with _connect() as conn:
            cur = conn.execute(
                "UPDATE tickets_log SET claimed_by = ? WHERE id = ? AND guild_id = ? AND status = 'open' AND (claimed_by = '' OR claimed_by IS NULL)",
                (str(interaction.user.id), self.ticket_id, self.guild_id),
            )
            claimed = cur.rowcount == 1
        if not claimed:
            return await interaction.response.send_message("التذكرة مستلمة مسبقاً أو مغلقة.", ephemeral=True)
        delta,total,promoted = await award_staff_action(interaction.guild, interaction.user, "ticket_claim", f"استلام التذكرة #{self.ticket_id}", str(interaction.user.id))
        msg = f"تم استلام التذكرة بواسطة {interaction.user.mention}. نقاط الاستلام: {delta:+} — رصيدك: {total}."
        if promoted: msg += f"\nمبروك! تمت ترقيتك إلى **{promoted}**."
        await interaction.response.send_message(msg)

    @discord.ui.button(label="تصعيد التذكرة", style=discord.ButtonStyle.secondary, custom_id="nx_tkt_esc")
    async def escalate(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            return await interaction.response.send_message("هذا الإجراء متاح داخل السيرفر فقط.", ephemeral=True)
        cfg = get_guild_config(self.guild_id, interaction.guild.name)
        if not is_staff_member(interaction.user, cfg):
            return await interaction.response.send_message("تصعيد التذكرة متاح لطاقم الإدارة فقط.", ephemeral=True)
        with _connect() as conn:
            cur = conn.execute(
                "UPDATE tickets_log SET escalated = 1 WHERE id = ? AND guild_id = ? AND status = 'open'",
                (self.ticket_id, self.guild_id),
            )
        if cur.rowcount != 1:
            return await interaction.response.send_message("التذكرة غير موجودة أو مغلقة.", ephemeral=True)
        await interaction.response.send_message(f"تم تصعيد التذكرة بواسطة {interaction.user.mention}.")

    @discord.ui.button(label="إغلاق التذكرة", style=discord.ButtonStyle.danger, custom_id="nx_tkt_close")
    async def close_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not isinstance(interaction.channel, discord.TextChannel) or not interaction.guild:
            return
        transcript_lines = []
        msg_cnt = 0
        async for m in interaction.channel.history(limit=200, oldest_first=True):
            msg_cnt += 1
            transcript_lines.append(f"[{m.created_at:%Y-%m-%d %H:%M}] {m.author}: {m.content}")
        transcript_text = "\n".join(transcript_lines)

        with _connect() as conn:
            row = conn.execute("SELECT * FROM tickets_log WHERE id = ? AND guild_id = ?", (self.ticket_id, self.guild_id)).fetchone()
            if not row or (not self.is_test and row["status"] != "open"):
                return await interaction.response.send_message("هذه التذكرة مغلقة مسبقاً أو غير موجودة.", ephemeral=True)
            cfg = get_guild_config(self.guild_id, interaction.guild.name)
            is_staff = isinstance(interaction.user, discord.Member) and is_staff_member(interaction.user, cfg)
            is_opener = str(row["opener_id"]) == str(interaction.user.id)
            if not (is_staff or is_opener):
                return await interaction.response.send_message("إغلاق التذكرة متاح لصاحبها أو لطاقم الإدارة فقط.", ephemeral=True)
            if self.is_test:
                conn.execute("DELETE FROM tickets_log WHERE id = ? AND guild_id = ?", (self.ticket_id, self.guild_id))
            else:
                cur = conn.execute(
                    """
                    UPDATE tickets_log
                    SET status = 'closed', messages_count = ?, transcript_text = ?, closed_at = CURRENT_TIMESTAMP
                    WHERE id = ? AND guild_id = ? AND status = 'open'
                    """,
                    (msg_cnt, transcript_text, self.ticket_id, self.guild_id),
                )
                if cur.rowcount != 1:
                    return await interaction.response.send_message("تم إغلاق التذكرة بالفعل.", ephemeral=True)
                if row and row["claimed_by"] and str(row["claimed_by"]).isdigit():
                    cfg = get_guild_config(self.guild_id, interaction.guild.name)
                    conn.execute(
                        "UPDATE staff_records SET tickets_handled = tickets_handled + 1 WHERE guild_id = ? AND user_id = ?",
                        (self.guild_id, str(row["claimed_by"])),
                    )

        if not self.is_test and row and row["claimed_by"] and interaction.guild:
            staff_member = interaction.guild.get_member(int(row["claimed_by"]))
            if staff_member:
                await award_staff_action(interaction.guild, staff_member, "ticket_close", f"إغلاق التذكرة #{self.ticket_id}", str(interaction.user.id))

        await interaction.response.send_message("جاري إغلاق التذكرة وحفظ النسخة...", ephemeral=True)
        if not self.is_test:
            _send_log(
                interaction.guild,
                "tickets",
                f"إغلاق التذكرة #{self.ticket_id}",
                f"القناة: #{interaction.channel.name}\nبواسطة: {interaction.user.mention}\nعدد الرسائل: {msg_cnt}",
            )
            try:
                opener = interaction.guild.get_member(int(row["opener_id"])) if row else None
                if opener:
                    await opener.send(f"تم إغلاق تذكرتك في **{interaction.guild.name}**.", view=RatingView(self.guild_id, self.ticket_id))
            except Exception:
                pass
        await asyncio.sleep(2)
        try:
            await interaction.channel.delete(reason="إغلاق تذكرة")
        except Exception:
            pass


class ApplicationModal(discord.ui.Modal):
    def __init__(self, guild_id: str, app_cfg: dict[str, Any]):
        super().__init__(title=str(app_cfg.get("title", "نموذج تقديم"))[:45])
        self.guild_id = guild_id
        self.app_cfg = app_cfg
        self.inputs: list[tuple[str, discord.ui.TextInput]] = []
        for q in (app_cfg.get("questions") or [])[:5]:
            ti = discord.ui.TextInput(
                label=str(q.get("text", "سؤال"))[:45],
                required=bool(q.get("required", True)),
                max_length=500,
            )
            self.add_item(ti)
            self.inputs.append((str(q.get("text", "سؤال")), ti))

    async def on_submit(self, interaction: discord.Interaction) -> None:
        answers = {label: ti.value for label, ti in self.inputs}
        sub_id = create_application_submission(
            self.guild_id,
            str(self.app_cfg.get("id", "")),
            str(self.app_cfg.get("title", "تقديم")),
            str(interaction.user.id),
            str(interaction.user),
            answers,
        )
        if interaction.guild:
            _send_log(
                interaction.guild,
                "applications",
                f"تقديم جديد #{sub_id} — {self.app_cfg.get('title', '')}",
                f"المتقدم: {interaction.user.mention} (`{interaction.user.id}`)",
            )
        await interaction.response.send_message(f"تم استلام تقديمك بنجاح (رقم الطلب: **#{sub_id}**).", ephemeral=True)


class AdminRequestModal(discord.ui.Modal):
    def __init__(self, guild_id: str, req_label: str):
        super().__init__(title=req_label[:45])
        self.guild_id = guild_id
        self.req_label = req_label
        self.details_input = discord.ui.TextInput(
            label="تفاصيل الطلب / المدة / السبب",
            style=discord.TextStyle.paragraph,
            required=True,
            max_length=800,
        )
        self.add_item(self.details_input)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        with _connect() as conn:
            cur = conn.execute(
                "INSERT INTO admin_requests_log (guild_id, request_type, requester_id, details, status) VALUES (?, ?, ?, ?, 'pending')",
                (self.guild_id, self.req_label, str(interaction.user.id), self.details_input.value),
            )
            req_id = cur.lastrowid
        if interaction.guild:
            _send_log(
                interaction.guild,
                "admin",
                f"طلب إداري #{req_id} — {self.req_label}",
                f"مقدم الطلب: {interaction.user.mention}\nالتفاصيل: {self.details_input.value}",
            )
        await interaction.response.send_message(f"تم إرسال طلبك (**#{req_id}**) إلى الإدارة.", ephemeral=True)



class SetupRoleSelect(discord.ui.RoleSelect):
    def __init__(self, guild: discord.Guild, key: str, label: str, *, multiple: bool = False, row: int = 0):
        super().__init__(placeholder=label, min_values=0, max_values=(10 if multiple else 1), row=row)
        self.guild_id = str(guild.id)
        self.guild_name = guild.name
        self.key = key
        self.multiple = multiple

    async def callback(self, interaction: discord.Interaction) -> None:
        cfg = get_guild_config(self.guild_id, self.guild_name)
        selected = [str(r.id) for r in self.values]
        if self.key == 'ticket_staff':
            ticket_types = cfg.setdefault('ticket_types', [{}])
            if not ticket_types:
                ticket_types.append({'id': 'support', 'name': 'الدعم الفني', 'staff_role_ids': []})
            ticket_types[0]['staff_role_ids'] = selected
        else:
            cfg.setdefault('roles', {})[self.key] = selected[0] if selected else ''
        save_guild_config(self.guild_id, cfg, self.guild_name)
        names = '، '.join(r.name for r in self.values) if self.values else 'لم يتم اختيار رتبة'
        await interaction.response.send_message(f'تم حفظ الاختيار: **{names}**', ephemeral=True)


class SetupChannelSelect(discord.ui.ChannelSelect):
    def __init__(self, guild: discord.Guild, key: str, label: str, *, categories: bool = False, row: int = 0):
        types = [discord.ChannelType.category] if categories else [discord.ChannelType.text]
        super().__init__(placeholder=label, min_values=0, max_values=1, channel_types=types, row=row)
        self.guild_id = str(guild.id)
        self.guild_name = guild.name
        self.key = key

    async def callback(self, interaction: discord.Interaction) -> None:
        cfg = get_guild_config(self.guild_id, self.guild_name)
        selected = self.values[0] if self.values else None
        value = str(selected.id) if selected else ''
        if self.key == 'ticket_category':
            tickets = cfg.setdefault('ticket_types', [{}])
            if not tickets:
                tickets.append({'id': 'support', 'name': 'الدعم الفني'})
            tickets[0]['category_id'] = value
        elif self.key == 'ticket_log':
            tickets = cfg.setdefault('ticket_types', [{}])
            if not tickets:
                tickets.append({'id': 'support', 'name': 'الدعم الفني'})
            tickets[0]['log_channel_id'] = value
        elif self.key in ('warn_logs', 'investigation', 'warning_forms', 'timeout_forms', 'timeout_logs'):
            cfg.setdefault('moderation', {})[self.key] = value
        else:
            cfg.setdefault('channels', {})[self.key] = value
        save_guild_config(self.guild_id, cfg, self.guild_name)
        await interaction.response.send_message(
            f'تم حفظ الروم: {selected.mention if selected else "تم إلغاء التحديد"}', ephemeral=True
        )


class SetupSelectView(discord.ui.View):
    def __init__(self, guild: discord.Guild, kind: str):
        super().__init__(timeout=180)
        self.guild = guild
        if kind == 'punishment_roles':
            self.add_item(SetupRoleSelect(guild, 'warning', 'اختر الرتبة التي تُمنح عند التحذير', row=0))
        elif kind == 'roles':
            self.add_item(SetupRoleSelect(guild, 'admin', 'اختر رتبة الإدارة', row=0))
            self.add_item(SetupRoleSelect(guild, 'moderator', 'اختر رتبة الإشراف', row=1))
            self.add_item(SetupRoleSelect(guild, 'helper', 'اختر رتبة المساعدة', row=2))
            self.add_item(SetupRoleSelect(guild, 'ticket_staff', 'اختر رتب طاقم التذاكر', multiple=True, row=3))
        elif kind == 'moderation':
            self.add_item(SetupChannelSelect(guild, 'warn_logs', 'اختر روم سجلات التحذيرات', row=0))
            self.add_item(SetupChannelSelect(guild, 'investigation', 'اختر روم التحقيقات', row=1))
            self.add_item(SetupChannelSelect(guild, 'warning_forms', 'اختر روم نماذج التحذيرات', row=2))
            self.add_item(SetupChannelSelect(guild, 'timeout_forms', 'اختر روم نماذج الإسكات', row=3))
            self.add_item(SetupChannelSelect(guild, 'timeout_logs', 'اختر روم سجلات الإسكات', row=4))
        else:
            self.add_item(SetupChannelSelect(guild, 'logs', 'اختر روم السجلات', row=0))
            self.add_item(SetupChannelSelect(guild, 'tickets', 'اختر روم نشر لوحة التذاكر', row=1))
            self.add_item(SetupChannelSelect(guild, 'ticket_category', 'اختر تصنيف التذاكر', categories=True, row=2))
            self.add_item(SetupChannelSelect(guild, 'ticket_log', 'اختر روم سجلات التذاكر', row=3))
            self.add_item(SetupChannelSelect(guild, 'applications', 'اختر روم التقديمات', row=4))


class GeneralSettingsModal(discord.ui.Modal, title='الإعدادات العامة'):
    def __init__(self, guild: discord.Guild):
        super().__init__()
        self.guild = guild
        cfg = get_guild_config(str(guild.id), guild.name)
        self.prefix = discord.ui.TextInput(label='بادئة الأوامر المختصرة', default=str(cfg.get('prefix', '.'))[:3], required=True, max_length=3)
        self.footer = discord.ui.TextInput(label='النص أسفل رسائل البوت', default=str(cfg.get('embed_footer', 'NEXO SYSTEM'))[:100], required=False, max_length=100)
        self.add_item(self.prefix)
        self.add_item(self.footer)

    async def on_submit(self, interaction: discord.Interaction):
        cfg = get_guild_config(str(self.guild.id), self.guild.name)
        cfg['prefix'] = self.prefix.value.strip()
        cfg['language'] = 'ar'
        cfg['embed_footer'] = self.footer.value.strip() or 'NEXO SYSTEM'
        save_guild_config(str(self.guild.id), cfg, self.guild.name)
        await interaction.response.send_message('تم حفظ الإعدادات العامة باللغة العربية.', ephemeral=True)


class SecuritySettingsModal(discord.ui.Modal, title='إعدادات الحماية'):
    def __init__(self, guild: discord.Guild):
        super().__init__()
        self.guild = guild
        cfg = get_guild_config(str(guild.id), guild.name)
        sec = cfg.get('security', {})
        self.age = discord.ui.TextInput(label='أقل عمر للحساب بالأيام (0 لإيقافه)', default=str(sec.get('min_account_age_days', 3)), required=True, max_length=4)
        self.actions = discord.ui.TextInput(label='عدد الإجراءات المسموح خلال فترة الحماية', default=str(sec.get('max_actions_window', 3)), required=True, max_length=3)
        self.add_item(self.age)
        self.add_item(self.actions)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            age, actions = int(self.age.value), int(self.actions.value)
            if not 0 <= age <= 3650 or not 1 <= actions <= 100:
                raise ValueError
        except ValueError:
            return await interaction.response.send_message('تحقق من الأرقام: عمر الحساب من 0 إلى 3650، وعدد الإجراءات من 1 إلى 100.', ephemeral=True)
        cfg = get_guild_config(str(self.guild.id), self.guild.name)
        cfg.setdefault('security', {})['min_account_age_days'] = age
        cfg['security']['max_actions_window'] = actions
        save_guild_config(str(self.guild.id), cfg, self.guild.name)
        await interaction.response.send_message('تم حفظ إعدادات الحماية.', ephemeral=True)


class NexoSetupView(discord.ui.View):
    def __init__(self, guild: discord.Guild):
        super().__init__(timeout=300)
        self.guild = guild

    async def _open(self, interaction: discord.Interaction, kind: str):
        if not interaction.user.guild_permissions.manage_guild and not interaction.user.guild_permissions.administrator:
            return await interaction.response.send_message('تحتاج صلاحية إدارة السيرفر لاستخدام الإعدادات.', ephemeral=True)
        title = 'اختر الرتب من القائمة' if kind == 'roles' else 'اختر الرومات والتصنيفات من القائمة'
        await interaction.response.send_message(title, view=SetupSelectView(self.guild, kind), ephemeral=True)

    @discord.ui.button(label='إعداد الرتب', style=discord.ButtonStyle.primary, emoji='🛡️', row=0)
    async def roles(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._open(interaction, 'roles')

    @discord.ui.button(label='إعداد الرومات', style=discord.ButtonStyle.primary, emoji='🗂️', row=0)
    async def channels(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._open(interaction, 'channels')

    @discord.ui.button(label='الإعدادات العامة', style=discord.ButtonStyle.secondary, emoji='⚙️', row=1)
    async def general(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._open(interaction, 'general')

    @discord.ui.button(label='الحماية', style=discord.ButtonStyle.danger, emoji='🔒', row=1)
    async def security(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._open(interaction, 'security')

    @discord.ui.button(label='التحذيرات والتحقيقات', style=discord.ButtonStyle.secondary, emoji='📝', row=2)
    async def moderation(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._open(interaction, 'moderation')

    @discord.ui.button(label='رتبة التحذير', style=discord.ButtonStyle.secondary, emoji='⚠️', row=2)
    async def warning_role(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._open(interaction, 'punishment_roles')


@bot.tree.command(name='setup', description='إعداد البوت من قوائم الرتب والرومات')
@app_commands.guild_only()
@app_commands.checks.has_permissions(manage_guild=True)
async def setup_command(interaction: discord.Interaction) -> None:
    if not interaction.guild:
        return await interaction.response.send_message('هذا الأمر متاح داخل السيرفر فقط.', ephemeral=True)
    cfg = get_guild_config(str(interaction.guild.id), interaction.guild.name)
    embed = discord.Embed(
        title='إعداد NEXO SYSTEM',
        description='اختر القسم، ثم اختر الرتب والرومات من القوائم. لن تحتاج إلى نسخ أي معرّفات أو كتابة أكواد. تحفظ الإعدادات لهذا السيرفر فقط.',
        color=0x2B2D31,
    )
    embed.add_field(name='حالة الإعداد', value=f"رتبة الإدارة: {'محددة' if cfg.get('roles', {}).get('admin') else 'غير محددة'}\nروم السجلات: {'محدد' if cfg.get('channels', {}).get('logs') else 'غير محدد'}", inline=False)
    embed.set_footer(text='NEXO SYSTEM | لوحة إعداد السيرفر')
    await interaction.response.send_message(embed=embed, view=NexoSetupView(interaction.guild), ephemeral=True)


@bot.event
async def on_ready() -> None:
    print(f"NEXO SYSTEM Bot logged in as {bot.user} ({bot.user.id})")
    try:
        await bot.tree.sync()
    except Exception as exc:
        print(f"Slash command sync failed: {exc}")
    if not daily_maintenance_task.is_running():
        daily_maintenance_task.start()


@bot.event
async def on_member_join(member: discord.Member) -> None:
    gid = str(member.guild.id)
    cfg = get_guild_config(gid, member.guild.name)
    sec = cfg.get("security", {})

    # درع الحسابات الجديدة
    if sec.get("anti_suspicious_accounts", True):
        min_days = int(sec.get("min_account_age_days", 0))
        if min_days > 0 and member.created_at:
            age_days = (datetime.datetime.now(datetime.timezone.utc) - member.created_at).days
            if age_days < min_days:
                log_event(gid, "security", "حساب حديث مشبوه", f"العضو: {member} ({member.id}) | عمر الحساب: {age_days} يوم", str(member.id))
                _send_log(member.guild, "security", "درع الحسابات — حساب حديث", f"العضو: {member.mention} (`{member.id}`)\nعمر الحساب: {age_days} يوم (الحد: {min_days})")

    # الترحيب
    comm = cfg.get("community", {})
    if comm.get("welcome_enabled") and str(comm.get("welcome_channel_id", "")).isdigit():
        ch = member.guild.get_channel(int(comm["welcome_channel_id"]))
        if isinstance(ch, discord.TextChannel):
            txt = str(comm.get("welcome_message", "أهلاً بك {user}")).format(
                user=member.mention, guild=member.guild.name, count=member.guild.member_count
            )
            await ch.send(txt)

    _send_log(member.guild, "members", "دخول عضو", f"العضو: {member.mention} (`{member.id}`)")


@bot.event
async def on_member_remove(member: discord.Member) -> None:
    _send_log(member.guild, "members", "خروج عضو", f"العضو: {member} (`{member.id}`)")


@bot.event
async def on_message_delete(message: discord.Message) -> None:
    if not message.guild or message.author.bot:
        return
    _send_log(
        message.guild,
        "messages",
        "حذف رسالة",
        f"الكاتب: {message.author.mention} | الروم: <#{message.channel.id}>\nالمحتوى: {message.content or 'مرفق/إطار'}",
    )


@bot.event
async def on_message_edit(before: discord.Message, after: discord.Message) -> None:
    if not after.guild or after.author.bot or before.content == after.content:
        return
    _send_log(
        after.guild,
        "messages",
        "تعديل رسالة",
        f"الكاتب: {after.author.mention} | الروم: <#{after.channel.id}>\nقبل: {before.content}\nبعد: {after.content}",
    )


@bot.event
async def on_guild_channel_delete(channel: discord.abc.GuildChannel) -> None:
    gid = str(channel.guild.id)
    log_event(gid, "security", "حذف روم", f"الروم: {channel.name} ({channel.id})")
    _send_log(channel.guild, "channels", "حذف روم", f"الاسم: **{channel.name}** (`{channel.id}`)")


@bot.event
async def on_guild_role_delete(role: discord.Role) -> None:
    gid = str(role.guild.id)
    log_event(gid, "security", "حذف رتبة", f"الرتبة: {role.name} ({role.id})")
    _send_log(role.guild, "roles", "حذف رتبة", f"الاسم: **{role.name}** (`{role.id}`)")


@bot.event
async def on_message(message: discord.Message) -> None:
    if message.author.bot or not message.guild:
        return

    gid = str(message.guild.id)
    uid = str(message.author.id)
    cfg = get_guild_config(gid, message.guild.name)
    sec = cfg.get("security", {})

    # قفل الطوارئ
    em = sec.get("emergency_lock", {})
    if em.get("active") and isinstance(message.author, discord.Member) and not _is_admin_or_staff(message.author, cfg):
        try:
            await message.delete()
        except Exception:
            pass
        return

    # الفلتر وحماية السبام والمنشن الجماعي
    if isinstance(message.author, discord.Member) and not _is_admin_or_staff(message.author, cfg):
        ex_ch = {str(x) for x in sec.get("exempt_channels", [])}
        ex_rl = {str(x) for x in sec.get("exempt_roles", [])}
        user_rls = {str(r.id) for r in message.author.roles}
        if str(message.channel.id) not in ex_ch and not (user_rls & ex_rl):
            content_low = (message.content or "").lower()
            violated = False
            reason_txt = ""

            for bad_w in sec.get("banned_words", []):
                if bad_w and str(bad_w).lower() in content_low:
                    violated = True
                    reason_txt = f"كلمة محظورة: {bad_w}"
                    break

            if not violated:
                for bad_d in sec.get("banned_domains", []):
                    if bad_d and str(bad_d).lower() in content_low:
                        violated = True
                        reason_txt = f"رابط محظور: {bad_d}"
                        break

            if not violated and sec.get("anti_mass_mention", True) and len(message.mentions) >= 5:
                violated = True
                reason_txt = f"منشن جماعي ({len(message.mentions)})"

            if not violated and sec.get("anti_spam", True):
                now = time.time()
                arr = [t for t in _spam_tracker.get((gid, uid), []) if now - t < 6.0]
                arr.append(now)
                _spam_tracker[(gid, uid)] = arr
                if len(arr) >= 5:
                    violated = True
                    reason_txt = "سبام متكرر"

            if violated:
                if sec.get("simulation_mode"):
                    log_event(gid, "security", "محاكاة مخالفة (وضع اختبار)", f"{message.author} — {reason_txt}", uid)
                else:
                    try:
                        await message.delete()
                    except Exception:
                        pass
                    log_event(gid, "security", "مخالفة حماية", f"{message.author} — {reason_txt}", uid)
                    _send_log(message.guild, "security", "إجراء حماية", f"العضو: {message.author.mention}\nالسبب: {reason_txt}")

    # نظام الخبرة والمستويات XP
    comm = cfg.get("community", {})
    if comm.get("levels_enabled", True):
        if str(message.channel.id) not in {str(x) for x in comm.get("excluded_channels", [])}:
            now = time.time()
            cd = int(comm.get("xp_cooldown_seconds", 30))
            last_t = _xp_cooldowns.get((gid, uid), 0.0)
            if now - last_t >= cd:
                _xp_cooldowns[(gid, uid)] = now
                prev_row = None
                with _connect() as conn:
                    prev_row = conn.execute("SELECT level FROM member_levels WHERE guild_id = ? AND user_id = ?", (gid, uid)).fetchone()
                old_lvl = int(prev_row["level"]) if prev_row else 1
                res = add_message_xp(gid, uid, int(comm.get("xp_per_message", 15)))
                if res["level"] > old_lvl:
                    lvl_msg = str(comm.get("level_up_message", "مبارك {user}، وصلت إلى المستوى **{level}**!")).format(
                        user=message.author.mention, level=res["level"]
                    )
                    try:
                        await message.channel.send(lvl_msg)
                    except Exception:
                        pass

    # اختصارات الأوامر النصية: تعمل دون بادئة، مع إعادة تمرير التنفيذ للأمر الأصلي
    # حتى تبقى صلاحيات الأمر وفحوصاته ومعالجة وسائطه فعالة.
    raw_content = (message.content or '').strip()
    first_word = raw_content.split(maxsplit=1)[0].lower() if raw_content else ''
    aliases = cfg.get('command_aliases', {})
    target_command_name = aliases.get(first_word)
    if target_command_name and not raw_content.startswith(('/', '!', '.')):
        target_command = bot.get_command(str(target_command_name))
        if target_command is not None:
            import copy
            alias_message = copy.copy(message)
            remainder = raw_content[len(raw_content.split(maxsplit=1)[0]):]
            configured_prefix = str(cfg.get('prefix') or DEFAULT_PREFIX)
            alias_message.content = f'{configured_prefix}{target_command.name}{remainder}'
            alias_ctx = await bot.get_context(alias_message)
            if alias_ctx.valid:
                await bot.invoke(alias_ctx)
            return

    prefix = str(cfg.get("prefix") or DEFAULT_PREFIX)
    if message.content.startswith(prefix):
        cmd_name = message.content[len(prefix) :].strip().split()[0].lower() if message.content[len(prefix) :].strip() else ""
        disabled = {str(x).lower() for x in cfg.get("commands_control", {}).get("disabled_commands", [])}
        if cmd_name and cmd_name in disabled:
            await message.reply("هذا الأمر معطّل في هذا السيرفر من لوحة التحكم.")
            return

    await bot.process_commands(message)


@bot.command(name="اوامر")
async def cmd_help(ctx: commands.Context, section: str = "all") -> None:
    if not ctx.guild:
        return
    prefix = str(get_guild_config(str(ctx.guild.id), ctx.guild.name).get("prefix", "."))
    names = sorted({cmd.name for cmd in bot.commands if not cmd.hidden})
    lines = [f"`{prefix}{name}`" for name in names]
    embed = discord.Embed(title="أوامر NEXO SYSTEM", description=" • ".join(lines)[:3900], color=0x2B2D31)
    embed.add_field(name="أوامر Slash", value="اكتب `/` في مربع الكتابة لعرض أوامر الإدارة والتفاعل.", inline=False)
    await ctx.send(embed=embed)


@bot.command(name="تذكرة")
async def cmd_ticket(ctx: commands.Context, mode: str = "normal", *, reason: str = "دعم") -> None:
    if not ctx.guild or not isinstance(ctx.author, discord.Member):
        return
    gid = str(ctx.guild.id)
    cfg = get_guild_config(gid, ctx.guild.name)
    is_test = mode.lower() in ("test", "تجريبي")

    with _connect() as conn:
        open_cnt = conn.execute(
            "SELECT COUNT(*) AS c FROM tickets_log WHERE guild_id = ? AND opener_id = ? AND status = 'open'",
            (gid, str(ctx.author.id)),
        ).fetchone()["c"]
        max_open = int((cfg.get("ticket_types") or [{}])[0].get("max_open_per_user", 2))
        if open_cnt >= max_open:
            await ctx.reply(f"لقد وصلت للحد الأقصى للتذاكر المفتوحة ({max_open}).")
            return

    overwrites = {
        ctx.guild.default_role: discord.PermissionOverwrite(view_channel=False),
        ctx.author: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
        ctx.guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True),
    }
    for r_id in (cfg.get("ticket_types") or [{}])[0].get("staff_role_ids", []):
        if str(r_id).isdigit():
            rl = ctx.guild.get_role(int(r_id))
            if rl:
                overwrites[rl] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)

    prefix_name = "test-ticket" if is_test else "ticket"
    ch = await ctx.guild.create_text_channel(f"{prefix_name}-{ctx.author.name[:12]}", overwrites=overwrites)

    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO tickets_log (guild_id, ticket_type_name, channel_id, opener_id, is_test, status) VALUES (?, ?, ?, ?, ?, 'open')",
            (gid, "تجريبية" if is_test else "دعم", str(ch.id), str(ctx.author.id), 1 if is_test else 0),
        )
        tid = int(cur.lastrowid)

    ticket_cfg = (cfg.get("ticket_types") or [{}])[0]
    welcome = ticket_cfg.get("welcome_message", "مرحباً بك، سيقوم فريق الدعم بخدمتك.")
    staff_roles = [ctx.guild.get_role(int(rid)) for rid in ticket_cfg.get("staff_role_ids", []) if str(rid).isdigit()]
    staff_roles = [r for r in staff_roles if r is not None]
    staff_ping = " ".join(r.mention for r in staff_roles) or "تنبيه: لم يتم تحديد رتب طاقم التذاكر من /setup."
    view = TicketControlView(gid, tid, is_test=is_test)
    await ch.send(
        f"{ctx.author.mention}\n{staff_ping}\n{welcome}\nالسبب: {reason}",
        view=view,
        allowed_mentions=discord.AllowedMentions(users=True, roles=True, everyone=False),
    )
    await ctx.reply(f"تم إنشاء التذكرة {ch.mention}.", mention_author=False)


@bot.command(name="نشر_تقديم")
@commands.has_permissions(administrator=True)
async def cmd_post_app(ctx: commands.Context, app_id: str) -> None:
    if not ctx.guild:
        return
    cfg = get_guild_config(str(ctx.guild.id), ctx.guild.name)
    app_cfg = next((a for a in cfg.get("applications", []) if a.get("id") == app_id), None)
    if not app_cfg:
        await ctx.send("لم يتم العثور على نموذج تقديم بهذا المعرف.")
        return

    view = discord.ui.View(timeout=None)
    btn = discord.ui.Button(label=str(app_cfg.get("button_label", "تقديم"))[:80], style=discord.ButtonStyle.primary)

    async def _on_click(interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(ApplicationModal(str(ctx.guild.id), app_cfg))

    btn.callback = _on_click
    view.add_item(btn)
    emb = discord.Embed(title=str(app_cfg.get("title", "تقديم")), description=str(app_cfg.get("description", "")), color=0x2B2D31)
    await ctx.send(embed=emb, view=view)


@bot.command(name="نشر_طلبات")
@commands.has_permissions(administrator=True)
async def cmd_post_admin_panel(ctx: commands.Context) -> None:
    if not ctx.guild:
        return
    cfg = get_guild_config(str(ctx.guild.id), ctx.guild.name)
    reqs = [r for r in cfg.get("admin_requests", []) if r.get("enabled", True)]
    if not reqs:
        await ctx.send("لا توجد أزرار طلبات إدارية مفعلة.")
        return
    view = discord.ui.View(timeout=None)
    for item in reqs[:20]:
        lbl = f"{item.get('emoji', '')} {item.get('label', 'طلب')}".strip()[:80]
        b = discord.ui.Button(label=lbl, style=discord.ButtonStyle.secondary)

        async def _cb(interaction: discord.Interaction, r_label=str(item.get("label", "طلب"))):
            await interaction.response.send_modal(AdminRequestModal(str(ctx.guild.id), r_label))

        b.callback = _cb
        view.add_item(b)
    await ctx.send("**لوحة الطلبات الإدارية — اختر نوع الطلب:**", view=view)


@bot.command(name="نقاط")
@commands.has_permissions(manage_guild=True)
async def cmd_points(ctx: commands.Context, member: discord.Member, delta: int, *, reason: str = "تعديل إداري") -> None:
    if not ctx.guild:
        return
    pts = adjust_staff_points(str(ctx.guild.id), str(member.id), delta, reason, str(ctx.author.id))
    _send_log(ctx.guild, "points", "تعديل نقاط", f"العضو: {member.mention}\nالتغيير: `{delta:+d}`\nالرصيد الحالي: `{pts}`\nالسبب: {reason}")
    await ctx.send(f"تم تحديث نقاط {member.mention} ({delta:+d}) — الرصيد الحالي: **{pts}**.")


@bot.command(name="تحذير")
@commands.has_permissions(moderate_members=True)
async def cmd_warn(ctx: commands.Context, member: discord.Member, *, reason: str = "مخالفة") -> None:
    if not ctx.guild:
        return
    gid = str(ctx.guild.id)
    with _connect() as conn:
        conn.execute(
            "INSERT INTO punishments_log (guild_id, target_user_id, actor_id, punishment_type, reason) VALUES (?, ?, ?, 'warn', ?)",
            (gid, str(member.id), str(ctx.author.id), reason),
        )
        conn.execute(
            "INSERT INTO staff_records (guild_id, user_id, warnings_count) VALUES (?, ?, 1) ON CONFLICT(guild_id, user_id) DO UPDATE SET warnings_count = staff_records.warnings_count + 1",
            (gid, str(member.id)),
        )
    log_event(gid, "penalties", f"تحذير {member}", reason, str(ctx.author.id))
    if isinstance(ctx.author, discord.Member):
        delta,total,promoted = await award_staff_action(ctx.guild, ctx.author, "warn", f"تحذير العضو {member}: {reason}", str(ctx.author.id))
    else:
        delta,total,promoted = (0,0,None)
    _send_log(ctx.guild, "penalties", "تحذير عضو", f"العضو: {member.mention}\nبواسطة: {ctx.author.mention}\nالسبب: {reason}\nنقاط المنفذ: {delta:+} | رصيده: {total}")
    await ctx.send(f"تم تحذير {member.mention} — السبب: {reason}.")


@bot.command(name="بلاغ")
async def cmd_report(ctx: commands.Context, target: discord.Member, *, description: str) -> None:
    if not ctx.guild:
        return
    gid = str(ctx.guild.id)
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO reports_log (guild_id, reporter_id, target_id, description, status) VALUES (?, ?, ?, ?, 'open')",
            (gid, str(ctx.author.id), str(target.id), description),
        )
        rid = cur.lastrowid
    await ctx.reply(f"تم تسجيل البلاغ رقم **#{rid}**.", mention_author=False)


@bot.command(name="نسخة")
@commands.has_permissions(administrator=True)
async def cmd_snapshot(ctx: commands.Context) -> None:
    if not ctx.guild:
        return
    roles_data = [{"id": str(r.id), "name": r.name, "permissions": r.permissions.value} for r in ctx.guild.roles]
    ch_data = [{"id": str(c.id), "name": c.name, "type": str(c.type)} for c in ctx.guild.channels]
    sid = create_time_machine_snapshot(str(ctx.guild.id), ctx.guild.name, roles_data, ch_data, "command")
    await ctx.send(f"تم حفظ لقطة آلة الزمن رقم **#{sid}**.")


@tasks.loop(hours=24)
async def daily_maintenance_task() -> None:
    for guild in bot.guilds:
        gid = str(guild.id)
        cfg = get_guild_config(gid, guild.name)
        if cfg.get("backup_settings", {}).get("daily_enabled", True):
            roles_data = [{"id": str(r.id), "name": r.name, "permissions": r.permissions.value} for r in guild.roles]
            ch_data = [{"id": str(c.id), "name": c.name, "type": str(c.type)} for c in guild.channels]
            create_time_machine_snapshot(gid, guild.name, roles_data, ch_data, "daily")


def main() -> None:
    from command_modules import register as register_command_modules
    register_command_modules(bot)
    init_db()
    if not BOT_TOKEN:
        raise RuntimeError("DISCORD_TOKEN غير مضبوط في متغيرات البيئة.")

    bot.run(BOT_TOKEN)


if __name__ == "__main__":
    main()

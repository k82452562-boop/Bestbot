import io
import os
import re
import time
from collections import defaultdict, deque
from datetime import timedelta
import discord
from discord.ext import commands

from commands_catalog import make_embed, register_all_catalog_commands
from database import (
    get_conn,
    get_guild_config,
    init_db,
    log_event,
    save_guild_config,
    update_member_stat,
)

intents = discord.Intents.default()
intents.message_content = True
intents.members = True
intents.guilds = True
intents.webhooks = True

async def dynamic_prefix(bot_client: commands.Bot, message: discord.Message):
    if not message.guild:
        return "!"
    cfg = get_guild_config(message.guild.id, message.guild.name)
    pfx = cfg.get("prefix") or "!"
    return (pfx, "!") if pfx != "!" else "!"

bot = commands.Bot(command_prefix=dynamic_prefix, intents=intents, help_command=None)

_spam_buckets = defaultdict(lambda: deque(maxlen=20))
_audit_buckets = defaultdict(lambda: deque(maxlen=15))

async def dispatch_log(guild: discord.Guild, log_type: str, title: str, description: str, color: discord.Color = None) -> None:
    cfg = get_guild_config(guild.id, guild.name)
    logs_map = cfg.get("logs", {})
    ch_id = logs_map.get(log_type) or logs_map.get("general")
    if not ch_id:
        return
    ch = guild.get_channel(int(ch_id)) if str(ch_id).isdigit() else None
    if ch:
        try:
            await ch.send(embed=make_embed(cfg, title, description, color))
        except Exception:
            pass

# ---------------------------------------------------------
# نظام التذاكر التفاعلي الكامل
# ---------------------------------------------------------
class TicketControlView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="استلام التذكرة", style=discord.ButtonStyle.success, emoji="📥", custom_id="nexo_t_claim")
    async def claim_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        conn = get_conn()
        row = conn.execute("SELECT * FROM tickets WHERE channel_id = ?", (str(interaction.channel.id),)).fetchone()
        if not row:
            conn.close()
            return await interaction.response.send_message("هذه القناة ليست مسجلة كتذكرة.", ephemeral=True)
        conn.execute("UPDATE tickets SET claimer_id = ? WHERE channel_id = ?", (str(interaction.user.id), str(interaction.channel.id)))
        conn.commit()
        conn.close()

        cfg = get_guild_config(interaction.guild.id, interaction.guild.name)
        pts = int(cfg.get("promotions", {}).get("points_per_ticket", 2))
        update_member_stat(interaction.guild.id, interaction.user.id, staff_points=pts, tickets_handled=1)
        log_event(interaction.guild.id, "tickets", "استلام تذكرة", f"#{row['ticket_number']}", str(interaction.user.id))
        await interaction.response.send_message(f"📥 تم استلام التذكرة وتولي مسؤوليتها بواسطة {interaction.user.mention}")

    @discord.ui.button(label="إغلاق وحفظ Transcript", style=discord.ButtonStyle.danger, emoji="🔒", custom_id="nexo_t_close")
    async def close_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()
        lines = [f"NEXO SYSTEM TRANSCRIPT — #{interaction.channel.name}", "=" * 50]
        async for msg in interaction.channel.history(limit=400, oldest_first=True):
            lines.append(f"[{msg.created_at.strftime('%Y-%m-%d %H:%M')}] {msg.author}: {msg.content}")
        transcript_str = "\n".join(lines)

        conn = get_conn()
        conn.execute(
            "UPDATE tickets SET status = 'closed', transcript_text = ?, closed_at = ? WHERE channel_id = ?",
            (transcript_str, int(time.time()), str(interaction.channel.id))
        )
        conn.commit()
        conn.close()

        update_member_stat(interaction.guild.id, interaction.user.id, tickets_closed=1)
        log_event(interaction.guild.id, "tickets", "إغلاق تذكرة", interaction.channel.name, str(interaction.user.id))

        cfg = get_guild_config(interaction.guild.id, interaction.guild.name)
        log_ch_id = cfg.get("logs", {}).get("tickets") or cfg.get("logs", {}).get("general")
        if log_ch_id and str(log_ch_id).isdigit():
            log_ch = interaction.guild.get_channel(int(log_ch_id))
            if log_ch:
                f = discord.File(io.BytesIO(transcript_str.encode("utf-8")), filename=f"transcript-{interaction.channel.name}.txt")
                await log_ch.send(
                    embed=make_embed(cfg, "سجل إغلاق تذكرة", f"**التذكرة:** `{interaction.channel.name}`\n**أغلقت بواسطة:** {interaction.user.mention}"),
                    file=f
                )

        await interaction.followup.send("تم إغلاق التذكرة وحفظ السجل. سيتم حذف الروم خلال 5 ثوانٍ...")
        await discord.utils.sleep_until(discord.utils.utcnow() + timedelta(seconds=5))
        try:
            await interaction.channel.delete(reason="إغلاق تذكرة NEXO SYSTEM")
        except Exception:
            pass

class TicketCategorySelect(discord.ui.Select):
    def __init__(self, guild: discord.Guild):
        cfg = get_guild_config(guild.id, guild.name)
        cats = cfg.get("tickets", {}).get("categories", {})
        options = []
        for k, v in list(cats.items())[:25]:
            label = v.get("label", k)
            if not v.get("open", True):
                label = f"{label} (مغلق)"
            options.append(discord.SelectOption(
                label=label[:100],
                value=k[:100],
                description=(v.get("description") or "فتح تذكرة")[:100],
                emoji=v.get("emoji") or None
            ))
        super().__init__(placeholder="اختر قسم التذكرة...", min_values=1, max_values=1, options=options, custom_id="nexo_t_select")

    async def callback(self, interaction: discord.Interaction):
        sec_key = self.values[0]
        cfg = get_guild_config(interaction.guild.id, interaction.guild.name)
        sec = cfg.get("tickets", {}).get("categories", {}).get(sec_key)
        if not sec or not sec.get("open", True):
            return await interaction.response.send_message("هذا القسم مغلق حالياً.", ephemeral=True)

        t_num = int(cfg.get("tickets", {}).get("counter", 0)) + 1
        cfg["tickets"]["counter"] = t_num
        save_guild_config(interaction.guild.id, cfg)

        cat_id = cfg.get("channels", {}).get("ticket_category_id")
        category = interaction.guild.get_channel(int(cat_id)) if cat_id and str(cat_id).isdigit() else None

        overwrites = {
            interaction.guild.default_role: discord.PermissionOverwrite(view_channel=False),
            interaction.user: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
            interaction.guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True)
        }
        for rid in sec.get("staff_roles", []):
            r = interaction.guild.get_role(int(rid)) if str(rid).isdigit() else None
            if r:
                overwrites[r] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)

        ch = await interaction.guild.create_text_channel(
            name=f"ticket-{t_num}",
            category=category,
            overwrites=overwrites
        )
        conn = get_conn()
        conn.execute(
            "INSERT INTO tickets (channel_id, guild_id, ticket_number, category_key, author_id, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (str(ch.id), str(interaction.guild.id), t_num, sec_key, str(interaction.user.id), int(time.time()))
        )
        conn.commit()
        conn.close()

        welcome = cfg.get("tickets", {}).get("welcome_message", "مرحباً {user}").replace("{user}", interaction.user.mention).replace("{category}", sec.get("label", sec_key))
        await ch.send(content=interaction.user.mention, embed=make_embed(cfg, f"تذكرة #{t_num} • {sec.get('label', sec_key)}", welcome), view=TicketControlView())
        await interaction.response.send_message(f"تم فتح تذكرتك: {ch.mention}", ephemeral=True)

class TicketPanelView(discord.ui.View):
    def __init__(self, guild: discord.Guild):
        super().__init__(timeout=None)
        self.add_item(TicketCategorySelect(guild))

# ---------------------------------------------------------
# نظام الحماية المتكامل (Security Engine)
# ---------------------------------------------------------
async def _execute_security_action(guild: discord.Guild, member: discord.Member, reason: str) -> None:
    cfg = get_guild_config(guild.id, guild.name)
    sec = cfg.get("security", {})
    if not sec.get("enabled", True):
        return
    if member.id == guild.owner_id or str(member.id) in [str(x) for x in sec.get("whitelist_users", [])]:
        return
    if any(str(r.id) in [str(x) for x in sec.get("whitelist_roles", [])] for r in member.roles):
        return

    punishment = sec.get("punishment", "strip_roles")
    try:
        if punishment == "ban" and member < guild.me.top_role:
            await member.ban(reason=f"NEXO Security: {reason}")
        elif punishment == "kick" and member < guild.me.top_role:
            await member.kick(reason=f"NEXO Security: {reason}")
        elif punishment == "timeout":
            await member.timeout(discord.utils.utcnow() + timedelta(minutes=30), reason=f"NEXO Security: {reason}")
        else:
            for r in member.roles:
                if not r.is_default() and not r.managed and r < guild.me.top_role:
                    if r.permissions.administrator or r.permissions.manage_channels or r.permissions.manage_roles or r.permissions.ban_members:
                        await member.remove_roles(r, reason=f"NEXO Security: {reason}")
    except Exception:
        pass

    log_event(guild.id, "security", "تدخل نظام الحماية", reason, str(member.id))
    await dispatch_log(
        guild,
        "security",
        "🛡️ تنبيه نظام الحماية — NEXO SECURITY",
        f"**المنفذ:** {member.mention} (`{member.id}`)\n**السبب:** {reason}\n**الإجراء المتخذ:** `{punishment}`",
        discord.Color.red()
    )

@bot.event
async def on_message(message: discord.Message):
    if message.author.bot or not message.guild or not isinstance(message.author, discord.Member):
        return

    cfg = get_guild_config(message.guild.id, message.guild.name)
    sec = cfg.get("security", {})

    # 1. حماية الدردشة والسبام والروابط والكلمات الممنوعة
    if sec.get("enabled", True) and not message.author.guild_permissions.administrator:
        content_lower = message.content.lower()
        for bw in sec.get("banned_words", []):
            if bw and bw.lower() in content_lower:
                try:
                    await message.delete()
                except Exception:
                    pass
                return

        if sec.get("anti_links", True) and re.search(r"(https?://|discord\.gg/)", content_lower):
            try:
                await message.delete()
            except Exception:
                pass
            return

        if sec.get("anti_mass_mention", True) and (len(message.mentions) >= 5 or message.mention_everyone):
            try:
                await message.delete()
            except Exception:
                pass
            await _execute_security_action(message.guild, message.author, "محاولة منشن جماعي")
            return

        if sec.get("anti_spam", True):
            now = time.time()
            dq = _spam_buckets[(message.guild.id, message.author.id)]
            dq.append(now)
            win = int(sec.get("spam_seconds", 6))
            while dq and now - dq[0] > win:
                dq.popleft()
            if len(dq) >= int(sec.get("spam_limit", 5)):
                dq.clear()
                try:
                    await message.delete()
                except Exception:
                    pass
                await _execute_security_action(message.guild, message.author, "تكرار رسائل مفرط (Spam)")
                return

    # 2. نظام تغيير أسماء الأعضاء التلقائي
    nick_cfg = cfg.get("nickname_system", {})
    nick_ch = cfg.get("channels", {}).get("nickname_channel_id")
    if nick_cfg.get("enabled", True) and nick_ch and str(message.channel.id) == str(nick_ch):
        raw_name = message.content.strip()
        try:
            await message.delete()
        except Exception:
            pass
        if nick_cfg.get("min_len", 2) <= len(raw_name) <= nick_cfg.get("max_len", 20):
            if not any(fw.lower() in raw_name.lower() for fw in nick_cfg.get("forbidden_words", [])):
                fmt = nick_cfg.get("format", "{tag} | {name}")
                final_nick = fmt.replace("{tag}", nick_cfg.get("tag", "NX")).replace("{name}", raw_name)[:32]
                try:
                    await message.author.edit(nick=final_nick)
                    r_id = cfg.get("roles", {}).get("nickname_role_id")
                    if r_id and str(r_id).isdigit():
                        role = message.guild.get_role(int(r_id))
                        if role and role < message.guild.me.top_role:
                            await message.author.add_roles(role)
                    update_member_stat(message.guild.id, message.author.id, name_changes=1)
                except Exception:
                    pass
        return

    # 3. نظام المستويات والردود التلقائية والأوامر المخصصة
    comm = cfg.get("community", {})
    if comm.get("levels_enabled", True):
        update_member_stat(message.guild.id, message.author.id, xp=int(comm.get("xp_per_message", 15)), messages=1)

    auto_resp = comm.get("auto_responses", {})
    if message.content.strip() in auto_resp:
        await message.reply(auto_resp[message.content.strip()][:2000], mention_author=False)

    pfx = cfg.get("prefix") or "!"
    if message.content.startswith(pfx):
        cmd_word = message.content[len(pfx):].strip().split()[0].lower() if len(message.content) > len(pfx) else ""
        custom_cmds = cfg.get("commands_control", {}).get("custom_commands", {})
        if cmd_word in custom_cmds:
            return await message.channel.send(embed=make_embed(cfg, cmd_word, custom_cmds[cmd_word]))

        aliases = cfg.get("commands_control", {}).get("command_aliases", {})
        if cmd_word in aliases:
            message.content = message.content.replace(f"{pfx}{cmd_word}", f"{pfx}{aliases[cmd_word]}", 1)

    await bot.process_commands(message)

@bot.event
async def on_guild_channel_delete(channel: discord.abc.GuildChannel):
    guild = getattr(channel, "guild", None)
    if not guild:
        return
    cfg = get_guild_config(guild.id, guild.name)
    if not cfg.get("security", {}).get("anti_channel_nuke", True):
        return
    async for entry in guild.audit_logs(limit=2, action=discord.AuditLogAction.channel_delete):
        if entry.user and not entry.user.bot:
            member = guild.get_member(entry.user.id)
            if member:
                dq = _audit_buckets[(guild.id, member.id, "ch_del")]
                now = time.time()
                dq.append(now)
                while dq and now - dq[0] > 12:
                    dq.popleft()
                if len(dq) >= int(cfg.get("security", {}).get("max_actions_window", 3)):
                    dq.clear()
                    await _execute_security_action(guild, member, "حذف قنوات بشكل متكرر")
        break

@bot.event
async def on_guild_role_delete(role: discord.Role):
    guild = role.guild
    cfg = get_guild_config(guild.id, guild.name)
    if not cfg.get("security", {}).get("anti_role_nuke", True):
        return
    async for entry in guild.audit_logs(limit=2, action=discord.AuditLogAction.role_delete):
        if entry.user and not entry.user.bot:
            member = guild.get_member(entry.user.id)
            if member:
                dq = _audit_buckets[(guild.id, member.id, "role_del")]
                now = time.time()
                dq.append(now)
                while dq and now - dq[0] > 12:
                    dq.popleft()
                if len(dq) >= int(cfg.get("security", {}).get("max_actions_window", 3)):
                    dq.clear()
                    await _execute_security_action(guild, member, "حذف رتب بشكل متكرر")
        break

@bot.event
async def on_member_join(member: discord.Member):
    if member.bot:
        cfg = get_guild_config(member.guild.id, member.guild.name)
        if cfg.get("security", {}).get("anti_bot_webhook", True):
            async for entry in member.guild.audit_logs(limit=2, action=discord.AuditLogAction.bot_add):
                if entry.user:
                    inviter = member.guild.get_member(entry.user.id)
                    if inviter:
                        await _execute_security_action(member.guild, inviter, f"إضافة بوت غير مصرح: {member.name}")
                break
        return

    cfg = get_guild_config(member.guild.id, member.guild.name)
    comm = cfg.get("community", {})
    w_ch_id = cfg.get("channels", {}).get("welcome_channel_id")
    if comm.get("welcome_enabled", True) and w_ch_id and str(w_ch_id).isdigit():
        ch = member.guild.get_channel(int(w_ch_id))
        if ch:
            txt = comm.get("welcome_message", "أهلاً بك {user}").replace("{user}", member.mention).replace("{guild}", member.guild.name).replace("{count}", str(member.guild.member_count))
            await ch.send(embed=make_embed(cfg, "ترحيب جديد", txt))

@bot.event
async def on_ready():
    init_db()
    register_all_catalog_commands(bot)
    bot.add_view(TicketControlView())
    for g in bot.guilds:
        bot.add_view(TicketPanelView(g))
    print(f"[NEXO SYSTEM] Bot is online as {bot.user} across {len(bot.guilds)} guilds.")

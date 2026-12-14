import os
import re
from threading import Thread
import discord
from discord.ext import commands
from flask import Flask, render_template

from config_manager import (
    DEFAULT_PREFIXES,
    get_guild_config,
    get_guild_prefixes,
    restore_backups_on_start,
    save_guild_config,
)
from moderation_points import (
    has_admin_authority,
    is_guild_owner,
    process_expired_bans_loop,
    register_moderation_points,
)
from applications_verify import (
    ApplicationStartView,
    handle_account_name_verification,
    register_applications_verify,
)
from tickets_system import (
    TicketControlView,
    TicketOpenView,
    register_tickets_system,
)

TOKEN = os.getenv("DISCORD_TOKEN")

intents = discord.Intents.default()
intents.message_content = True
intents.members = True
intents.guilds = True

async def dynamic_prefix(bot_client: commands.Bot, message: discord.Message):
    if not message.guild:
        return DEFAULT_PREFIXES
    return get_guild_prefixes(message.guild)

bot = commands.Bot(command_prefix=dynamic_prefix, intents=intents, help_command=None)

# ----------------------------------------------------
# لوحة إعدادات السيرفر الشاملة (.command)
# ----------------------------------------------------
def build_server_settings_embed(guild: discord.Guild) -> discord.Embed:
    cfg = get_guild_config(guild)

    def r_fmt(key):
        rid = cfg.get(key, 0)
        return f"<@&{rid}>" if rid else "`غير محدد`"

    def c_fmt(key):
        cid = cfg.get(key, 0)
        return f"<#{cid}>" if cid else "`غير محدد`"

    def u_fmt(key):
        uids = cfg.get(key, [])
        if not uids:
            return "`غير محدد`"
        return ", ".join(f"<@{u}>" for u in uids[:6]) + (f" (+{len(uids)-6})" if len(uids) > 6 else "")

    prefixes_display = ", ".join(f"`{p}`" for p in get_guild_prefixes(guild))
    aliases_display = ", ".join(f"`{k}` → `{v}`" for k, v in cfg.get("custom_aliases", {}).items()) or "`لا يوجد`"
    pts_cfg = cfg.get("points_config", {})

    embed = discord.Embed(
        title="لوحة إعدادات السيرفر والتحكم",
        description="جميع الإعدادات مستقلة لهذا السيرفر. اختر الإعداد المراد تعديله من القائمة أدناه.",
        color=discord.Color.blurple(),
        timestamp=discord.utils.utcnow()
    )
    embed.add_field(
        name="الهوية والبادئة والاختصارات",
        value=(
            f"• **البادئات:** {prefixes_display}\n"
            f"• **اسم البوت بالسيرفر:** `{cfg.get('bot_nick') or 'الافتراضي'}`\n"
            f"• **الاختصارات:** {aliases_display}"
        ),
        inline=False
    )
    embed.add_field(
        name="الأدوار والصلاحيات",
        value=(
            f"• **الأونرات:** {u_fmt('owners')} | **النواب:** {u_fmt('deputies')}\n"
            f"• **طاقم الإدارة:** {r_fmt('staff_role_id')} | **مسؤول الإدارة:** {r_fmt('admin_manager_role_id')}\n"
            f"• **مُعطو الرتب:** {u_fmt('role_givers')}\n"
            f"• **الموثقون / غير الموثقين / الزوار:** {r_fmt('verified_role_id')} / {r_fmt('unverified_role_id')} / {r_fmt('visitor_role_id')}\n"
            f"• **الحرمان / السجن / التحقيق:** {r_fmt('ban_role_id')} / {r_fmt('jail_role_id')} / {r_fmt('investigation_role_id')}"
        ),
        inline=False
    )
    embed.add_field(
        name="السجلات الستة والرومات",
        value=(
            f"• **الحفظ التلقائي:** {c_fmt('backup_channel_id')} | **النقاط والترقيات:** {c_fmt('points_log_channel_id')}\n"
            f"• **التذاكر:** {c_fmt('ticket_log_channel_id')} | **نتائج التقديم:** {c_fmt('apply_result_channel_id')}\n"
            f"• **التحذيرات والحرمان:** {c_fmt('penalty_log_channel_id')} | **الإجراءات الإدارية:** {c_fmt('admin_action_log_channel_id')}\n"
            f"• **الفعاليات:** {c_fmt('event_announce_channel_id')} | **التحقق من الاسم:** {c_fmt('nickname_channel_id')} | **كاتجوري التذاكر:** {c_fmt('ticket_category_id')}"
        ),
        inline=False
    )
    embed.add_field(
        name="النقاط والترقيات",
        value=(
            f"• **نقاط الإجراءات:** تذكرة `{pts_cfg.get('ticket', 1)}` | هوية `{pts_cfg.get('apply_accept', 1)}` | تحذير `{pts_cfg.get('warn', 1)}` | تايم `{pts_cfg.get('timeout', 1)}` | حرمان `{pts_cfg.get('ban', 2)}` | سجن `{pts_cfg.get('jail', 2)}`\n"
            f"• **مستويات الترقيات المسجلة:** `{len(cfg.get('promotion_tiers', []))}` مستوى"
        ),
        inline=False
    )
    return embed

class TextOrIdSettingModal(discord.ui.Modal):
    def __init__(self, guild: discord.Guild, mode: str, title: str, label: str, placeholder: str, current_val: str = ""):
        super().__init__(title=title[:45])
        self.guild = guild
        self.mode = mode
        self.inp = discord.ui.TextInput(
            label=label[:45],
            placeholder=placeholder[:100],
            default=current_val[:200] if current_val else None,
            required=True,
            max_length=400
        )
        self.add_item(self.inp)

    async def on_submit(self, interaction: discord.Interaction):
        cfg = get_guild_config(self.guild)
        raw = self.inp.value.strip()

        if self.mode == "prefix":
            cfg["prefix"] = raw[:5]
        elif self.mode == "bot_nick":
            cfg["bot_nick"] = raw[:32]
            if interaction.guild.me:
                try:
                    await interaction.guild.me.edit(nick=raw[:32] or None, reason="تحديث اسم البوت في السيرفر")
                except Exception as e:
                    return await interaction.response.send_message(f"تعذر تغيير اسم البوت: {e}", ephemeral=True)
        elif self.mode == "alias":
            if "=" not in raw:
                return await interaction.response.send_message("الصيغة المطلوبة: الاختصار=الأمر (مثال: نقاطي=نقاط)", ephemeral=True)
            k, v = raw.split("=", 1)
            k = k.strip().lstrip("!. ")
            v = v.strip().lstrip("!. ")
            if k and v:
                cfg.setdefault("custom_aliases", {})[k] = v
        elif self.mode == "points_cfg":
            # مثال: ticket=1,apply_accept=1,warn=1,timeout=1,ban=2,jail=2
            pts = cfg.get("points_config", {})
            for part in raw.split(","):
                if "=" in part:
                    pk, pv = part.split("=", 1)
                    pk = pk.strip()
                    try:
                        pts[pk] = int(pv.strip())
                    except ValueError:
                        pass
            cfg["points_config"] = pts
        elif self.mode == "promotion_tiers":
            # مثال: 123456789012345678:40:المستوى الأول, 987654321098765432:80:المستوى الثاني
            tiers = []
            for entry in raw.split(","):
                chunks = [c.strip() for c in entry.split(":")]
                ids = re.findall(r"\d{15,20}", chunks[0] if chunks else "")
                if ids and len(chunks) >= 2:
                    try:
                        tiers.append({
                            "role_id": int(ids[0]),
                            "points": max(1, int(re.findall(r"\d+", chunks[1])[0])),
                            "name": chunks[2] if len(chunks) >= 3 and chunks[2] else "رتبة ترقية"
                        })
                    except Exception:
                        pass
            if not tiers:
                return await interaction.response.send_message("صيغة الترقيات غير صحيحة. مثال: RoleID:40:رتبة 1, RoleID2:80:رتبة 2", ephemeral=True)
            cfg["promotion_tiers"] = tiers
        elif self.mode.endswith("_list"):
            ids = [int(x) for x in re.findall(r"\d{15,20}", raw)]
            if not ids:
                return await interaction.response.send_message("يرجى إدخال معرف (ID) صحيح واحد على الأقل.", ephemeral=True)
            field_name = self.mode[:-5]
            cfg[field_name] = ids
        else:
            ids = [int(x) for x in re.findall(r"\d{15,20}", raw)]
            if not ids:
                return await interaction.response.send_message("يرجى إدخال معرف (ID) صحيح.", ephemeral=True)
            cfg[self.mode] = ids[0]

        save_guild_config(bot, self.guild, cfg)
        await interaction.response.send_message("تم حفظ الإعداد بنجاح.", ephemeral=True)
        try:
            await interaction.message.edit(embed=build_server_settings_embed(self.guild))
        except Exception:
            pass

class ServerSettingsSelect(discord.ui.Select):
    def __init__(self, guild: discord.Guild):
        self.guild = guild
        options = [
            discord.SelectOption(label="البادئة (Prefix)", value="prefix", description="تحديد بادئة مخصصة للسيرفر"),
            discord.SelectOption(label="اسم البوت داخل السيرفر", value="bot_nick", description="تخصيص اسم البوت في هذا السيرفر"),
            discord.SelectOption(label="اختصار أمر", value="alias", description="مثال: نقاطي=نقاط"),
            discord.SelectOption(label="الأونرات والنواب ومُعطو الرتب", value="owners_list", description="تحديد معرفات الأونرات (أرقام مفصولة)"),
            discord.SelectOption(label="تحديد النواب", value="deputies_list", description="تحديد معرفات النواب"),
            discord.SelectOption(label="تحديد مُعطي الرتب", value="role_givers_list", description="تحديد الأعضاء المصرح لهم بمنح الرتب"),
            discord.SelectOption(label="رتبة الإدارة ومسؤول الإدارة", value="admin_manager_role_id", description="تحديد معرف رتبة مسؤول الإدارة"),
            discord.SelectOption(label="رتبة طاقم الإدارة", value="staff_role_id", description="تحديد معرف رتبة طاقم الإدارة"),
            discord.SelectOption(label="رتب التوثيق والزوار والسجن والحرمان", value="verified_role_id", description="تحديد رتبة الموثقين / القبول"),
            discord.SelectOption(label="رتبة السجن أو التحقيق", value="jail_role_id", description="تحديد رتبة السجن"),
            discord.SelectOption(label="سجل الحفظ التلقائي", value="backup_channel_id", description="تحديد روم الحفظ التلقائي"),
            discord.SelectOption(label="سجل النقاط والترقيات", value="points_log_channel_id", description="تحديد روم سجل النقاط والترقيات"),
            discord.SelectOption(label="سجل التذاكر ونتائج التقديم", value="ticket_log_channel_id", description="تحديد روم سجل التذاكر"),
            discord.SelectOption(label="روم نتائج قبول الهوية", value="apply_result_channel_id", description="تحديد روم نتائج التقديم"),
            discord.SelectOption(label="روم فعاليات الإدارة", value="event_announce_channel_id", description="تحديد روم فعاليات الإدارة"),
            discord.SelectOption(label="كاتجوري وروم التحقق من الاسم", value="ticket_category_id", description="تحديد كاتجوري التذاكر"),
            discord.SelectOption(label="نقاط الإجراءات ومستويات الترقيات", value="points_cfg", description="مثال: ticket=1,apply_accept=1,warn=1,ban=2"),
            discord.SelectOption(label="رتب وشروط الترقيات", value="promotion_tiers", description="مثال: RoleID:40:المستوى 1, RoleID2:80:المستوى 2")
        ]
        super().__init__(placeholder="اختر الإعداد المطلوب تخصيصه...", min_values=1, max_values=1, options=options)

    async def callback(self, interaction: discord.Interaction):
        val = self.values[0]
        cfg = get_guild_config(self.guild)
        specs = {
            "prefix": ("تحديد البادئة", "البادئة الجديدة", "مثال: $ أو #", cfg.get("prefix", "")),
            "bot_nick": ("تخصيص اسم البوت", "الاسم داخل السيرفر", "أدخل الاسم المطلوب", cfg.get("bot_nick", "")),
            "alias": ("إضافة اختصار أمر", "الاختصار=الأمر", "مثال: نقاطي=نقاط", ""),
            "owners_list": ("تحديد الأونرات", "معرفات الأونرات", "أدخل IDs مفصولة بفاصلة", ", ".join(str(x) for x in cfg.get("owners", []))),
            "deputies_list": ("تحديد النواب", "معرفات النواب", "أدخل IDs مفصولة بفاصلة", ", ".join(str(x) for x in cfg.get("deputies", []))),
            "role_givers_list": ("مُعطو الرتب", "معرفات الأعضاء", "أدخل IDs مفصولة بفاصلة", ", ".join(str(x) for x in cfg.get("role_givers", []))),
            "admin_manager_role_id": ("مسؤول الإدارة", "معرف الرتبة (Role ID)", "أدخل ID الرتبة", str(cfg.get("admin_manager_role_id", ""))),
            "staff_role_id": ("رتبة طاقم الإدارة", "معرف الرتبة (Role ID)", "أدخل ID الرتبة", str(cfg.get("staff_role_id", ""))),
            "verified_role_id": ("رتبة الموثقين / القبول", "معرف الرتبة (Role ID)", "أدخل ID الرتبة", str(cfg.get("verified_role_id", ""))),
            "jail_role_id": ("رتبة السجن", "معرف الرتبة (Role ID)", "أدخل ID الرتبة", str(cfg.get("jail_role_id", ""))),
            "backup_channel_id": ("سجل الحفظ التلقائي", "معرف الروم (Channel ID)", "أدخل ID الروم", str(cfg.get("backup_channel_id", ""))),
            "points_log_channel_id": ("سجل النقاط والترقيات", "معرف الروم (Channel ID)", "أدخل ID الروم", str(cfg.get("points_log_channel_id", ""))),
            "ticket_log_channel_id": ("سجل التذاكر", "معرف الروم (Channel ID)", "أدخل ID الروم", str(cfg.get("ticket_log_channel_id", ""))),
            "apply_result_channel_id": ("نتائج قبول الهوية", "معرف الروم (Channel ID)", "أدخل ID الروم", str(cfg.get("apply_result_channel_id", ""))),
            "event_announce_channel_id": ("فعاليات الإدارة", "معرف الروم (Channel ID)", "أدخل ID الروم", str(cfg.get("event_announce_channel_id", ""))),
            "ticket_category_id": ("كاتجوري التذاكر", "معرف الكاتجوري (Category ID)", "أدخل ID الكاتجوري", str(cfg.get("ticket_category_id", ""))),
            "points_cfg": ("نقاط الإجراءات", "الإجراء=النقاط (مفصولة بفاصلة)", "ticket=1,apply_accept=1,warn=1,timeout=1,ban=2,jail=2", ""),
            "promotion_tiers": ("رتب وشروط الترقيات", "رتبة:نقاط:اسم (مفصولة بفاصلة)", "RoleID:40:المستوى 1, RoleID2:80:المستوى 2", "")
        }
        title, label, ph, cur = specs[val]
        await interaction.response.send_modal(TextOrIdSettingModal(self.guild, val, title, label, ph, cur))

class ServerSettingsView(discord.ui.View):
    def __init__(self, guild: discord.Guild):
        super().__init__(timeout=300)
        self.add_item(ServerSettingsSelect(guild))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not is_guild_owner(interaction.user, interaction.guild) and not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message("هذا الأمر مخصص لمالك السيرفر أو الإدارة العليا.", ephemeral=True)
            return False
        return True

@bot.command(name="command", aliases=["commands", "إعدادات", "اعدادات"])
async def cmd_command_panel(ctx: commands.Context):
    if not is_guild_owner(ctx.author, ctx.guild) and not ctx.author.guild_permissions.administrator:
        return await ctx.send("هذا الأمر مخصص لمالك السيرفر أو الإدارة العليا.", delete_after=6)
    try:
        await ctx.message.delete()
    except Exception:
        pass
    await ctx.send(embed=build_server_settings_embed(ctx.guild), view=ServerSettingsView(ctx.guild))

# ----------------------------------------------------
# توجيه الرسائل والاختصارات والتحقق من الاسم
# ----------------------------------------------------
@bot.event
async def on_message(message: discord.Message):
    if message.author.bot or not message.guild:
        return

    cfg = get_guild_config(message.guild)
    aliases = cfg.get("custom_aliases", {})
    content = message.content.strip()

    for pfx in get_guild_prefixes(message.guild):
        if content.startswith(pfx):
            rest = content[len(pfx):].strip()
            if rest:
                parts = rest.split(maxsplit=1)
                cmd_name = parts[0]
                tail = f" {parts[1]}" if len(parts) > 1 else ""
                if cmd_name in aliases:
                    message.content = f"{pfx}{aliases[cmd_name]}{tail}"
            break

    await bot.process_commands(message)
    await handle_account_name_verification(message)

@bot.event
async def on_guild_join(guild: discord.Guild):
    cfg = get_guild_config(guild)
    save_guild_config(bot, guild, cfg)

@bot.event
async def on_ready():
    await restore_backups_on_start(bot)
    bot.add_view(ApplicationStartView(bot))
    bot.add_view(TicketControlView(bot))
    for g in bot.guilds:
        bot.add_view(TicketOpenView(bot, g))
        cfg = get_guild_config(g)
        if cfg.get("bot_nick") and g.me and g.me.nick != cfg["bot_nick"]:
            try:
                await g.me.edit(nick=cfg["bot_nick"], reason="تطبيق اسم البوت المخصص للسيرفر")
            except Exception:
                pass

    bot.loop.create_task(process_expired_bans_loop(bot))
    try:
        synced = await bot.tree.sync()
        print(f"تمت مزامنة {len(synced)} أمر سلاش.")
    except Exception as e:
        print(f"خطأ أثناء مزامنة أوامر السلاش: {e}")
    print(f"البوت متصل باسم: {bot.user}")

register_moderation_points(bot)
register_applications_verify(bot)
register_tickets_system(bot)

# ----------------------------------------------------
# خادم الويب المرافق (للاستضافة المستمرة)
# ----------------------------------------------------
app = Flask(__name__)

@app.route("/")
def home():
    return render_template("index.html")

def run_flask():
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)

def start_flask():
    t = Thread(target=run_flask)
    t.daemon = True
    t.start()

if __name__ == "__main__":
    if TOKEN:
        start_flask()
        bot.run(TOKEN)
    else:
        print("يرجى ضبط متغير البيئة DISCORD_TOKEN قبل التشغيل.")

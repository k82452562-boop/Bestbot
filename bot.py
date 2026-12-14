import os
from threading import Thread
import discord
from discord.ext import commands
from flask import Flask

from config_manager import (
    DEFAULT_PREFIXES,
    get_guild_config,
    get_guild_prefixes,
    restore_backups_on_start,
    save_guild_config,
)
from moderation_points import (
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
    ClosedTicketActionsView,
    TicketCenterView,
    TicketClaimAndManageView,
    register_tickets_system,
)
from security_general import (
    handle_anti_spam_and_replies,
    monitor_guild_channel_delete,
    monitor_guild_update,
    register_general_and_security,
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

def build_server_settings_embed(guild: discord.Guild) -> discord.Embed:
    cfg = get_guild_config(guild)

    def r_fmt(key):
        rid = cfg.get(key, 0)
        return f"<@&{rid}>" if rid else "`غير محدد`"

    def c_fmt(key):
        cid = cfg.get(key, 0)
        return f"<#{cid}>" if cid else "`غير محدد`"

    prefixes_display = ", ".join(f"`{p}`" for p in get_guild_prefixes(guild))
    tiers = cfg.get("promotion_tiers", [])
    tiers_txt = " | ".join(
        f"<@&{t.get('role_id')}> (`{t.get('points')}` نقطة)"
        for t in tiers if t.get("role_id")
    ) or "`لم تُحدد مستويات بعد`"

    embed = discord.Embed(
        title="لوحة التحكم والإعدادات الشاملة",
        description="اختر من القوائم أدناه لتحديد الرتب والرومات والترقيات والحماية بسهولة وسرعة.",
        color=discord.Color.blurple(),
        timestamp=discord.utils.utcnow()
    )
    embed.add_field(
        name="الهوية والبادئة",
        value=(
            f"• **البادئات:** {prefixes_display}\n"
            f"• **اسم البوت بالسيرفر:** `{cfg.get('bot_nick') or 'الافتراضي'}`\n"
            f"• **منشن الإدارة:** {r_fmt('staff_mention_role_id')}"
        ),
        inline=False
    )
    embed.add_field(
        name="الرتب الإدارية والأنظمة",
        value=(
            f"• **طاقم الإدارة:** {r_fmt('staff_role_id')} | **مسؤول الإدارة:** {r_fmt('admin_manager_role_id')}\n"
            f"• **الموثقون / غير الموثقين / الزوار:** {r_fmt('verified_role_id')} / {r_fmt('unverified_role_id')} / {r_fmt('visitor_role_id')}\n"
            f"• **الحرمان / السجن / التحقيق:** {r_fmt('ban_role_id')} / {r_fmt('jail_role_id')} / {r_fmt('investigation_role_id')}"
        ),
        inline=False
    )
    embed.add_field(
        name="الترقيات والحماية",
        value=(
            f"• **مسارات الترقيات:** {tiers_txt}\n"
            f"• **الحماية من التخريب:** `{'مفعّلة' if cfg.get('anti_nuke_enabled', True) else 'معطّلة'}` | **مكافحة السبام:** `{'مفعّلة' if cfg.get('anti_spam_enabled', True) else 'معطّلة'}`"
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
    return embed

class RoleTargetSelect(discord.ui.RoleSelect):
    def __init__(self, guild: discord.Guild, field_key: str, placeholder: str):
        self.guild = guild
        self.field_key = field_key
        super().__init__(placeholder=placeholder, min_values=1, max_values=1)

    async def callback(self, interaction: discord.Interaction):
        selected_role = self.values[0]
        cfg = get_guild_config(self.guild)
        cfg[self.field_key] = selected_role.id
        save_guild_config(bot, self.guild, cfg)
        await interaction.response.send_message(f"تم تحديد الرتبة {selected_role.mention} بنجاح.", ephemeral=True)
        try:
            await interaction.message.edit(embed=build_server_settings_embed(self.guild))
        except Exception:
            pass

class ChannelTargetSelect(discord.ui.ChannelSelect):
    def __init__(self, guild: discord.Guild, field_key: str, placeholder: str, channel_types: list[discord.ChannelType] = None):
        self.guild = guild
        self.field_key = field_key
        super().__init__(
            placeholder=placeholder,
            min_values=1,
            max_values=1,
            channel_types=channel_types or [discord.ChannelType.text]
        )

    async def callback(self, interaction: discord.Interaction):
        selected_ch = self.values[0]
        cfg = get_guild_config(self.guild)
        cfg[self.field_key] = selected_ch.id
        save_guild_config(bot, self.guild, cfg)
        await interaction.response.send_message(f"تم تحديد الروم/الكاتجوري <#{selected_ch.id}> بنجاح.", ephemeral=True)
        try:
            await interaction.message.edit(embed=build_server_settings_embed(self.guild))
        except Exception:
            pass

class PromotionPointsModal(discord.ui.Modal, title="تحديد نقاط الرتبة القادمة للترقية"):
    points_inp = discord.ui.TextInput(
        label="عدد النقاط المطلوبة لهذه الرتبة",
        placeholder="مثال: 40 أو 70 أو 100",
        required=True,
        max_length=6
    )
    tier_name_inp = discord.ui.TextInput(
        label="اسم مستوى الترقية (اختياري)",
        placeholder="مثال: إداري مبتدئ",
        required=False,
        max_length=50
    )

    def __init__(self, guild: discord.Guild, role: discord.Role):
        super().__init__()
        self.guild = guild
        self.role = role

    async def on_submit(self, interaction: discord.Interaction):
        digits = "".join(c for c in self.points_inp.value if c.isdigit())
        if not digits or int(digits) < 1:
            return await interaction.response.send_message("يرجى إدخال رقم نقاط صحيح أكبر من صفر.", ephemeral=True)
        req_pts = int(digits)
        tier_label = self.tier_name_inp.value.strip() or self.role.name

        cfg = get_guild_config(self.guild)
        tiers = [t for t in cfg.get("promotion_tiers", []) if int(t.get("role_id", 0)) != self.role.id]
        tiers.append({"role_id": self.role.id, "points": req_pts, "name": tier_label})
        tiers.sort(key=lambda x: int(x.get("points", 0)))
        cfg["promotion_tiers"] = tiers
        save_guild_config(bot, self.guild, cfg)

        await interaction.response.send_message(
            f"تمت إضافة رتبة الترقية {self.role.mention} بمطلب `{req_pts}` نقطة.",
            ephemeral=True
        )
        try:
            await interaction.message.edit(embed=build_server_settings_embed(self.guild))
        except Exception:
            pass

class PromotionRoleSelect(discord.ui.RoleSelect):
    def __init__(self, guild: discord.Guild):
        self.guild = guild
        super().__init__(placeholder="اختر رتبة الترقية القادمة من القائمة...", min_values=1, max_values=1)

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.send_modal(PromotionPointsModal(self.guild, self.values[0]))

class ShortTextModal(discord.ui.Modal):
    def __init__(self, guild: discord.Guild, mode: str, title: str, label: str, placeholder: str, current_val: str = ""):
        super().__init__(title=title[:45])
        self.guild = guild
        self.mode = mode
        self.inp = discord.ui.TextInput(
            label=label[:45],
            placeholder=placeholder[:100],
            default=current_val[:200] if current_val else None,
            required=True,
            max_length=250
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
                return await interaction.response.send_message("الصيغة: الاختصار=الأمر (مثال: نقاطي=نقاط)", ephemeral=True)
            k, v = raw.split("=", 1)
            if k.strip() and v.strip():
                cfg.setdefault("custom_aliases", {})[k.strip()] = v.strip()
        save_guild_config(bot, self.guild, cfg)
        await interaction.response.send_message("تم حفظ التعديل بنجاح.", ephemeral=True)
        try:
            await interaction.message.edit(embed=build_server_settings_embed(self.guild))
        except Exception:
            pass

class CategoryActionSelect(discord.ui.Select):
    def __init__(self, guild: discord.Guild):
        self.guild = guild
        options = [
            discord.SelectOption(label="اختيار رتبة من القائمة", value="pick_role", description="تحديد رتب الإدارة أو المنشن أو العقوبات أو التوثيق"),
            discord.SelectOption(label="اختيار روم أو كاتجوري من القائمة", value="pick_channel", description="تحديد السجلات الستة أو الفعاليات أو التذاكر"),
            discord.SelectOption(label="إضافة أو تعديل رتبة ترقية", value="pick_promo_role", description="اختر رتبة الترقية من القائمة وحدد النقاط"),
            discord.SelectOption(label="تخصيص البادئة / اسم البوت / اختصار", value="text_cfg", description="تعديل البادئة أو اسم البوت بالسيرفر أو اختصار أمر"),
            discord.SelectOption(label="تبديل نظام الحماية ضد التخريب والسبام", value="toggle_sec", description="تفعيل أو تعطيل الحماية التلقائية")
        ]
        super().__init__(placeholder="اختر القسم المطلوب إعداده...", min_values=1, max_values=1, options=options)

    async def callback(self, interaction: discord.Interaction):
        choice = self.values[0]
        if choice == "pick_role":
            role_menu = discord.ui.Select(
                placeholder="اختر نوع الرتبة المطلوب تحديدها...",
                options=[
                    discord.SelectOption(label="منشن الإدارة", value="staff_mention_role_id"),
                    discord.SelectOption(label="رتبة طاقم الإدارة", value="staff_role_id"),
                    discord.SelectOption(label="رتبة مسؤول الإدارة", value="admin_manager_role_id"),
                    discord.SelectOption(label="رتبة الموثقين / القبول", value="verified_role_id"),
                    discord.SelectOption(label="رتبة غير الموثقين", value="unverified_role_id"),
                    discord.SelectOption(label="رتبة الزوار", value="visitor_role_id"),
                    discord.SelectOption(label="رتبة الحرمان", value="ban_role_id"),
                    discord.SelectOption(label="رتبة السجن", value="jail_role_id"),
                    discord.SelectOption(label="رتبة التحقيق", value="investigation_role_id"),
                ]
            )

            async def on_role_type(inter: discord.Interaction):
                r_key = role_menu.values[0]
                v = discord.ui.View(timeout=120)
                v.add_item(RoleTargetSelect(self.guild, r_key, "اختر الرتبة من القائمة..."))
                await inter.response.send_message("اختر الرتبة المطلوبة:", view=v, ephemeral=True)

            role_menu.callback = on_role_type
            v1 = discord.ui.View(timeout=120)
            v1.add_item(role_menu)
            await interaction.response.send_message("اختر نوع الرتبة:", view=v1, ephemeral=True)

        elif choice == "pick_channel":
            ch_menu = discord.ui.Select(
                placeholder="اختر الروم أو الكاتجوري المطلوب تحديده...",
                options=[
                    discord.SelectOption(label="سجل الحفظ التلقائي", value="backup_channel_id"),
                    discord.SelectOption(label="سجل النقاط والترقيات", value="points_log_channel_id"),
                    discord.SelectOption(label="سجل التذاكر", value="ticket_log_channel_id"),
                    discord.SelectOption(label="روم نتائج التقديم", value="apply_result_channel_id"),
                    discord.SelectOption(label="سجل التحذيرات والحرمان", value="penalty_log_channel_id"),
                    discord.SelectOption(label="سجل الإجراءات الإدارية", value="admin_action_log_channel_id"),
                    discord.SelectOption(label="روم مراجعة التقديمات", value="apply_review_channel_id"),
                    discord.SelectOption(label="روم الاقتراحات", value="suggestion_channel_id"),
                    discord.SelectOption(label="روم فعاليات الإدارة", value="event_announce_channel_id"),
                    discord.SelectOption(label="روم التحقق من الاسم", value="nickname_channel_id"),
                    discord.SelectOption(label="كاتجوري التذاكر", value="ticket_category_id"),
                ]
            )

            async def on_ch_type(inter: discord.Interaction):
                c_key = ch_menu.values[0]
                types = [discord.ChannelType.category] if c_key == "ticket_category_id" else [discord.ChannelType.text]
                v = discord.ui.View(timeout=120)
                v.add_item(ChannelTargetSelect(self.guild, c_key, "اختر الروم/الكاتجوري من القائمة...", types))
                await inter.response.send_message("اختر الروم المطلوب:", view=v, ephemeral=True)

            ch_menu.callback = on_ch_type
            v1 = discord.ui.View(timeout=120)
            v1.add_item(ch_menu)
            await interaction.response.send_message("اختر نوع الروم:", view=v1, ephemeral=True)

        elif choice == "pick_promo_role":
            v = discord.ui.View(timeout=120)
            v.add_item(PromotionRoleSelect(self.guild))
            await interaction.response.send_message("اختر رتبة الترقية القادمة من القائمة:", view=v, ephemeral=True)

        elif choice == "text_cfg":
            cfg = get_guild_config(self.guild)
            await interaction.response.send_modal(
                ShortTextModal(self.guild, "prefix", "تخصيص البادئة", "البادئة الجديدة", "مثال: $ أو #", cfg.get("prefix", ""))
            )

        elif choice == "toggle_sec":
            cfg = get_guild_config(self.guild)
            new_state = not bool(cfg.get("anti_nuke_enabled", True))
            cfg["anti_nuke_enabled"] = new_state
            cfg["anti_spam_enabled"] = new_state
            save_guild_config(bot, self.guild, cfg)
            await interaction.response.send_message(
                f"تم {'تفعيل' if new_state else 'تعطيل'} نظام الحماية الكامل للسيرفر.",
                ephemeral=True
            )
            try:
                await interaction.message.edit(embed=build_server_settings_embed(self.guild))
            except Exception:
                pass

class ServerSettingsView(discord.ui.View):
    def __init__(self, guild: discord.Guild):
        super().__init__(timeout=300)
        self.add_item(CategoryActionSelect(guild))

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

@bot.event
async def on_message(message: discord.Message):
    if message.author.bot or not message.guild:
        return

    if await handle_anti_spam_and_replies(message):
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
async def on_guild_channel_delete(channel: discord.abc.GuildChannel):
    await monitor_guild_channel_delete(channel)

@bot.event
async def on_guild_update(before: discord.Guild, after: discord.Guild):
    await monitor_guild_update(before, after)

@bot.event
async def on_guild_join(guild: discord.Guild):
    cfg = get_guild_config(guild)
    save_guild_config(bot, guild, cfg)

@bot.event
async def on_ready():
    await restore_backups_on_start(bot)
    bot.add_view(ApplicationStartView(bot))
    bot.add_view(TicketClaimAndManageView(bot))
    bot.add_view(ClosedTicketActionsView(bot))
    for g in bot.guilds:
        bot.add_view(TicketCenterView(bot, g))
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
register_general_and_security(bot)

app = Flask(__name__)

@app.route("/")
def home():
    return "Bot is running", 200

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

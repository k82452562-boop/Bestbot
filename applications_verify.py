import asyncio
import re
import time
import discord
from discord.ext import commands
from discord import app_commands

from config_manager import (
    COOLDOWN_FILE,
    DEFAULT_CUSTOM_MODELS,
    get_guild_config,
    load_json,
    save_json,
    send_log_embed,
)
from moderation_points import add_action_points, has_admin_authority

def is_valid_account_name(name: str, min_len: int, max_len: int) -> tuple[bool, str]:
    cleaned = name.strip()
    if len(cleaned) < min_len or len(cleaned) > max_len:
        return False, f"يجب أن يكون طول الاسم بين {min_len} و {max_len} أحرف."
    if not re.match(r"^[\w\u0600-\u06FF\s._-]+$", cleaned, flags=re.UNICODE):
        return False, "يحتوي الاسم على رموز غير مسموح بها."
    if re.search(r"(https?://|discord\.gg|@everyone|@here)", cleaned, flags=re.IGNORECASE):
        return False, "غير مسموح بإدخال روابط أو منشنات داخل الاسم."
    return True, cleaned

class ApplicationReviewView(discord.ui.View):
    def __init__(self, bot_client: commands.Bot, applicant: discord.Member, guild: discord.Guild):
        super().__init__(timeout=None)
        self.bot = bot_client
        self.applicant = applicant
        self.guild = guild
        self.decided = False

    @discord.ui.button(label="قبول الهوية", style=discord.ButtonStyle.green, custom_id="app_accept_btn_v1")
    async def accept_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not has_admin_authority(interaction):
            return await interaction.response.send_message("لا تملك صلاحية اعتماد الطلبات.", ephemeral=True)
        if self.decided:
            return await interaction.response.send_message("تم البت في هذا الطلب مسبقاً.", ephemeral=True)

        self.decided = True
        for child in self.children:
            child.disabled = True
        try:
            await interaction.message.edit(view=self)
        except Exception:
            pass

        cfg = get_guild_config(self.guild)
        unverified = self.guild.get_role(cfg.get("unverified_role_id", 0))
        verified = self.guild.get_role(cfg.get("verified_role_id", 0))
        visitor = self.guild.get_role(cfg.get("visitor_role_id", 0))

        try:
            if unverified and unverified in self.applicant.roles and unverified < self.guild.me.top_role:
                await self.applicant.remove_roles(unverified, reason="قبول الهوية")
            if visitor and visitor in self.applicant.roles and visitor < self.guild.me.top_role:
                await self.applicant.remove_roles(visitor, reason="قبول الهوية")
            if verified and verified not in self.applicant.roles and verified < self.guild.me.top_role:
                await self.applicant.add_roles(verified, reason="قبول الهوية")
        except Exception as e:
            print(f"خطأ في تعديل رتب القبول: {e}")

        dm_tpl = cfg.get("custom_models", {}).get("apply_accept_dm", DEFAULT_CUSTOM_MODELS["apply_accept_dm"])
        try:
            await self.applicant.send(dm_tpl.format(guild=self.guild.name, member=self.applicant.mention))
        except Exception:
            pass

        await add_action_points(self.bot, self.guild, interaction.user, "apply_accept", f"قبول هوية ({self.applicant})")

        desc = (
            f"**العضو:** {self.applicant.mention}\n"
            f"**المسؤول:** {interaction.user.mention}\n"
            f"**الرتبة الممنوحة:** {verified.mention if verified else 'غير محددة'}"
        )
        await send_log_embed(self.guild, "apply_result_channel_id", "نتيجة تقديم الهوية: مقبول", desc, discord.Color.green())
        await interaction.response.send_message(f"تم قبول هوية {self.applicant.mention} ونشر النتيجة.", ephemeral=True)

    @discord.ui.button(label="رفض الهوية", style=discord.ButtonStyle.red, custom_id="app_reject_btn_v1")
    async def reject_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not has_admin_authority(interaction):
            return await interaction.response.send_message("لا تملك صلاحية رفض الطلبات.", ephemeral=True)
        if self.decided:
            return await interaction.response.send_message("تم البت في هذا الطلب مسبقاً.", ephemeral=True)

        self.decided = True
        for child in self.children:
            child.disabled = True
        try:
            await interaction.message.edit(view=self)
        except Exception:
            pass

        cooldowns = load_json(COOLDOWN_FILE)
        cooldowns[str(self.applicant.id)] = time.time()
        save_json(COOLDOWN_FILE, cooldowns)

        cfg = get_guild_config(self.guild)
        rej_tpl = cfg.get("custom_models", {}).get("apply_reject_dm", DEFAULT_CUSTOM_MODELS["apply_reject_dm"])
        try:
            await self.applicant.send(rej_tpl.format(guild=self.guild.name, member=self.applicant.mention))
        except Exception:
            pass

        desc = f"**العضو:** {self.applicant.mention}\n**المسؤول:** {interaction.user.mention}\n**الحالة:** مرفوض (انتظار 10 دقائق)"
        await send_log_embed(self.guild, "apply_result_channel_id", "نتيجة تقديم الهوية: مرفوض", desc, discord.Color.red())
        await interaction.response.send_message(f"تم رفض هوية {self.applicant.mention} ونشر النتيجة.", ephemeral=True)

class ApplicationStartView(discord.ui.View):
    def __init__(self, bot_client: commands.Bot):
        super().__init__(timeout=None)
        self.bot = bot_client

    @discord.ui.button(label="تقديم الهوية", style=discord.ButtonStyle.blurple, custom_id="open_app_flow_v1")
    async def start_application(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = get_guild_config(interaction.guild)
        if not bool(cfg.get("applications_open", True)):
            return await interaction.response.send_message("باب التقديم مغلق حالياً في هذا السيرفر.", ephemeral=True)

        uid = str(interaction.user.id)
        cooldowns = load_json(COOLDOWN_FILE)
        if uid in cooldowns:
            elapsed = time.time() - cooldowns[uid]
            if elapsed < 600:
                rem = int(600 - elapsed)
                return await interaction.response.send_message(
                    f"يرجى الانتظار `{rem // 60} دقيقة و {rem % 60} ثانية` قبل إعادة التقديم.",
                    ephemeral=True
                )

        cooldowns[uid] = time.time()
        save_json(COOLDOWN_FILE, cooldowns)
        await interaction.response.defer(ephemeral=True)

        try:
            await interaction.user.send("تم بدء تقديم الهوية. يرجى الإجابة على الأسئلة التالية بالترتيب.")
        except discord.Forbidden:
            return await interaction.followup.send("يرجى تفعيل الرسائل الخاصة (DM) لاستلام الأسئلة.", ephemeral=True)

        questions = [
            "**1. الاسم الكامل:**",
            "**2. العمر:**",
            "**3. اسم الحساب في اللعبة:**",
            "**4. الإقرار بالالتزام بالأنظمة وعدم الإضرار بالسيرفر (اكتب: أقر):**"
        ]
        answers = []

        def dm_check(m: discord.Message):
            return m.author.id == interaction.user.id and isinstance(m.channel, discord.DMChannel)

        for q in questions:
            await interaction.user.send(q)
            try:
                msg = await self.bot.wait_for("message", timeout=120.0, check=dm_check)
                answers.append(msg.content.strip())
            except asyncio.TimeoutError:
                return await interaction.user.send("انتهى الوقت المحدد للإجابة. يمكنك بدء التقديم مجدداً.")

        review_ch = interaction.guild.get_channel(cfg.get("apply_review_channel_id", 0))
        if review_ch:
            embed = discord.Embed(
                title="طلب تقديم هوية",
                color=discord.Color.blurple(),
                timestamp=discord.utils.utcnow()
            )
            embed.set_thumbnail(url=interaction.user.display_avatar.url)
            embed.add_field(name="المتقدم", value=f"{interaction.user.mention} (`{interaction.user.id}`)", inline=False)
            embed.add_field(name="1. الاسم", value=answers[0], inline=False)
            embed.add_field(name="2. العمر", value=answers[1], inline=False)
            embed.add_field(name="3. اسم الحساب", value=answers[2], inline=False)
            embed.add_field(name="4. الإقرار", value=answers[3], inline=False)

            mention_role_id = cfg.get("staff_mention_role_id") or cfg.get("staff_role_id", 0)
            mention = f"<@&{mention_role_id}>" if mention_role_id else None
            view = ApplicationReviewView(self.bot, interaction.user, interaction.guild)
            await review_ch.send(content=mention, embed=embed, view=view)

        await interaction.user.send("تم إرسال طلبك بنجاح.")

async def handle_account_name_verification(message: discord.Message) -> bool:
    if message.author.bot or not message.guild:
        return False
    cfg = get_guild_config(message.guild)
    nick_ch_id = cfg.get("nickname_channel_id", 0)
    if not nick_ch_id or message.channel.id != nick_ch_id:
        return False

    try:
        await message.delete()
    except Exception:
        pass

    min_len = int(cfg.get("nickname_min_len", 2))
    max_len = int(cfg.get("nickname_max_len", 24))
    prefix = (cfg.get("nickname_prefix") or "").strip()

    ok, result = is_valid_account_name(message.content, min_len, max_len)
    if not ok:
        try:
            await message.author.send(f"تعذر اعتماد الاسم في سيرفر **{message.guild.name}**: {result}")
        except Exception:
            pass
        return True

    final_nick = f"{prefix} | {result}" if prefix else result
    final_nick = final_nick[:32]

    try:
        await message.author.edit(nick=final_nick, reason="التحقق من اسم الحساب وتحديثه")
        nick_role = message.guild.get_role(cfg.get("nickname_role_id", 0))
        if nick_role and nick_role not in message.author.roles and nick_role < message.guild.me.top_role:
            await message.author.add_roles(nick_role, reason="منح رتبة التحقق من الاسم")
        try:
            await message.author.send(f"تم التحقق من اسمك واعتماده في سيرفر **{message.guild.name}** باسم: `{final_nick}`")
        except Exception:
            pass
    except Exception as e:
        print(f"خطأ أثناء تحديث اسم العضو: {e}")
    return True

def register_applications_verify(bot_client: commands.Bot) -> None:
    @bot_client.command(name="بانل_تقديم", aliases=["panel_apply"])
    async def cmd_panel_apply(ctx: commands.Context):
        if not has_admin_authority(ctx):
            return await ctx.send("هذا الأمر مخصص للإدارة المصرح لها.", delete_after=6)
        try:
            await ctx.message.delete()
        except Exception:
            pass
        embed = discord.Embed(
            title="لوحة تقديم الهوية",
            description="اضغط على الزر أدناه لبدء إجراءات التقديم عبر الرسائل الخاصة.",
            color=discord.Color.blurple()
        )
        await ctx.send(embed=embed, view=ApplicationStartView(bot_client))

    @bot_client.command(name="فحص", aliases=["فحص_الرتب", "audit"])
    async def cmd_audit_members(ctx: commands.Context):
        if not has_admin_authority(ctx):
            return await ctx.send("هذا الأمر مخصص للإدارة المصرح لها.", delete_after=6)

        cfg = get_guild_config(ctx.guild)
        unverified_role = ctx.guild.get_role(cfg.get("unverified_role_id", 0))
        visitor_role = ctx.guild.get_role(cfg.get("visitor_role_id", 0))
        target_role = unverified_role or visitor_role

        total_members = len([m for m in ctx.guild.members if not m.bot])
        no_role_members = [m for m in ctx.guild.members if not m.bot and len(m.roles) <= 1]

        assigned_count = 0
        if target_role and target_role < ctx.guild.me.top_role:
            for m in no_role_members:
                try:
                    await m.add_roles(target_role, reason="فحص تلقائي للأعضاء بدون رتب")
                    assigned_count += 1
                    await asyncio.sleep(0.3)
                except Exception:
                    pass

        embed = discord.Embed(
            title="تقرير الفحص الشامل للسيرفر",
            description=(
                f"**إجمالي الأعضاء:** `{total_members}`\n"
                f"**الأعضاء بدون رتب عند الفحص:** `{len(no_role_members)}`\n"
                f"**الأعضاء الممنوحون رتبة ({target_role.name if target_role else 'غير محددة'}):** `{assigned_count}`"
            ),
            color=discord.Color.blurple(),
            timestamp=discord.utils.utcnow()
        )
        await ctx.send(embed=embed)
        await send_log_embed(
            ctx.guild,
            "admin_action_log_channel_id",
            "تنفيذ فحص الأعضاء والرتب",
            f"**المسؤول:** {ctx.author.mention}\n**الأعضاء بدون رتب:** `{len(no_role_members)}`\n**الممنوحون:** `{assigned_count}`",
            discord.Color.blue()
        )

    @bot_client.tree.command(name="التقديم-فتح", description="فتح باب التقديم في السيرفر")
    async def slash_open_apply(interaction: discord.Interaction):
        if not has_admin_authority(interaction):
            return await interaction.response.send_message("هذا الأمر مخصص للإدارة المصرح لها.", ephemeral=True)
        cfg = get_guild_config(interaction.guild)
        cfg["applications_open"] = True
        from config_manager import save_guild_config
        save_guild_config(bot_client, interaction.guild, cfg)
        await interaction.response.send_message("تم فتح باب التقديم بنجاح.", ephemeral=True)

    @bot_client.tree.command(name="التقديم-اغلاق", description="إغلاق باب التقديم في السيرفر")
    async def slash_close_apply(interaction: discord.Interaction):
        if not has_admin_authority(interaction):
            return await interaction.response.send_message("هذا الأمر مخصص للإدارة المصرح لها.", ephemeral=True)
        cfg = get_guild_config(interaction.guild)
        cfg["applications_open"] = False
        from config_manager import save_guild_config
        save_guild_config(bot_client, interaction.guild, cfg)
        await interaction.response.send_message("تم إغلاق باب التقديم بنجاح.", ephemeral=True)

    @bot_client.tree.command(name="اقتراح", description="إرسال اقتراح جديد للسيرفر")
    @app_commands.describe(suggestion="نص الاقتراح")
    async def slash_suggest(interaction: discord.Interaction, suggestion: str):
        cfg = get_guild_config(interaction.guild)
        ch = interaction.guild.get_channel(cfg.get("suggestion_channel_id", 0)) or interaction.channel
        embed = discord.Embed(
            title="اقتراح جديد",
            description=suggestion[:2000],
            color=discord.Color.blurple(),
            timestamp=discord.utils.utcnow()
        )
        embed.set_author(name=interaction.user.display_name, icon_url=interaction.user.display_avatar.url)
        msg = await ch.send(embed=embed)
        try:
            await msg.add_reaction("👍")
            await msg.add_reaction("👎")
        except Exception:
            pass
        await interaction.response.send_message("تم إرسال اقتراحك بنجاح.", ephemeral=True)

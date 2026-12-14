import io
import re
import discord
from discord.ext import commands

from config_manager import (
    TICKETS_FILE,
    get_guild_config,
    load_json,
    save_guild_config,
    save_json,
)
from moderation_points import add_action_points, has_admin_authority_member

DEFAULT_TICKET_SECTIONS = {
    "support": {
        "label": "التواصل مع الدعم الفني",
        "description": "للتواصل مع فريق الدعم الفني.",
        "emoji": "🛠️",
        "open": True,
        "allowed_roles": [],
        "allowed_users": []
    }
}

def get_tickets_state() -> dict:
    return load_json(TICKETS_FILE)

def save_tickets_state(state: dict) -> None:
    save_json(TICKETS_FILE, state)

def get_guild_ticket_sections(guild: discord.Guild) -> dict:
    cfg = get_guild_config(guild)
    sections = cfg.get("ticket_types")
    if not isinstance(sections, dict):
        return dict(DEFAULT_TICKET_SECTIONS)
    return sections

def parse_hex_color(raw: str, fallback: int = 0xF1C40F) -> int:
    cleaned = (raw or "").strip().lstrip("#")
    if re.fullmatch(r"[0-9a-fA-F]{6}", cleaned):
        return int(cleaned, 16)
    return fallback

def parse_ids(raw: str) -> list[int]:
    return [int(x) for x in re.findall(r"\d{15,20}", raw or "")]

def user_can_view_section(member: discord.Member, guild: discord.Guild, sec_cfg: dict) -> bool:
    if has_admin_authority_member(member, guild):
        return True
    if member.id in sec_cfg.get("allowed_users", []):
        return True
    allowed_roles = sec_cfg.get("allowed_roles", [])
    return any(r.id in allowed_roles for r in member.roles)

def user_is_claimer_or_admin(member: discord.Member, guild: discord.Guild, ticket_info: dict) -> bool:
    if has_admin_authority_member(member, guild):
        return True
    claimer_id = ticket_info.get("claimed_by", 0)
    if not claimer_id:
        return True
    return member.id == claimer_id

def build_ticket_center_embed(guild: discord.Guild) -> discord.Embed:
    cfg = get_guild_config(guild)
    sections = get_guild_ticket_sections(guild)

    panel_title = cfg.get("ticket_panel_title") or "🛠️ مركز التذاكر"
    panel_intro = cfg.get("ticket_panel_intro") or "مرحباً بك في نظام التذاكر\nاختر القسم المناسب لتواصلك من القائمة بالأسفل."
    panel_warning = cfg.get("ticket_panel_warning") or "يُمنع فتح تذكرة دون سبب واضح، وقد يُطبق إجراء إداري عند مخالفة ذلك."

    sections_lines = []
    status_lines = []
    for _, sec in sections.items():
        emoji = sec.get("emoji") or "•"
        label = sec.get("label") or "قسم"
        is_open = bool(sec.get("open", True))
        sections_lines.append(f"{emoji} {label}")
        state_dot = "🟢" if is_open else "🔴"
        state_txt = "مفتوح" if is_open else "مغلق حالياً"
        status_lines.append(f"{state_dot} {label}: {state_txt}")

    desc_parts = [panel_intro]
    if sections_lines:
        desc_parts.append("\n".join(sections_lines))
    if panel_warning:
        desc_parts.append(f"**تنبيه**\n{panel_warning}")
    if status_lines:
        desc_parts.append("**حالة الأقسام:**\n" + "\n".join(status_lines))

    color_val = int(cfg.get("ticket_panel_color", 0xF1C40F))
    embed = discord.Embed(
        title=panel_title[:256],
        description="\n\n".join(desc_parts)[:4096],
        color=discord.Color(color_val),
        timestamp=discord.utils.utcnow()
    )
    thumb = (cfg.get("ticket_thumbnail_url") or "").strip()
    if thumb.startswith(("http://", "https://")):
        embed.set_thumbnail(url=thumb)

    footer_txt = cfg.get("ticket_footer_text") or f"{guild.name} • SUPPORT CENTER"
    embed.set_footer(text=footer_txt[:2048])
    return embed

async def build_transcript_file(channel: discord.TextChannel) -> discord.File:
    lines = [f"سجل تذكرة: #{channel.name} ({channel.id})", "=" * 48]
    async for msg in channel.history(limit=500, oldest_first=True):
        ts = msg.created_at.strftime("%Y-%m-%d %H:%M:%S")
        txt = msg.content or "[بدون نص]"
        lines.append(f"[{ts}] {msg.author} ({msg.author.id}): {txt}")
        for att in msg.attachments:
            lines.append(f"   مرفق: {att.url}")
    return discord.File(io.BytesIO("\n".join(lines).encode("utf-8")), filename=f"transcript-{channel.name}.txt")

# ----------------------------------------------------
# نوافذ التعديل داخل التذاكر
# ----------------------------------------------------
class RenameTicketModal(discord.ui.Modal, title="تغيير اسم التذكرة"):
    new_name = discord.ui.TextInput(
        label="الاسم الجديد للتذكرة",
        placeholder="أدخل الاسم الجديد",
        required=True,
        max_length=50
    )

    async def on_submit(self, interaction: discord.Interaction):
        cleaned = self.new_name.value.strip().replace(" ", "-")[:40]
        if not cleaned:
            return await interaction.response.send_message("يرجى إدخال اسم صالح.", ephemeral=True)
        try:
            await interaction.channel.edit(name=cleaned, reason=f"تغيير اسم التذكرة بواسطة {interaction.user}")
            await interaction.response.send_message(f"تم تحديث اسم التذكرة إلى `{cleaned}`.")
        except Exception as e:
            await interaction.response.send_message(f"تعذر تغيير اسم التذكرة: {e}", ephemeral=True)

class AddUserToTicketModal(discord.ui.Modal, title="إضافة عضو إلى التذكرة"):
    user_input = discord.ui.TextInput(
        label="معرف العضو (User ID)",
        placeholder="أدخل ID العضو المراد إضافته",
        required=True,
        max_length=25
    )

    async def on_submit(self, interaction: discord.Interaction):
        ids = parse_ids(self.user_input.value)
        if not ids:
            return await interaction.response.send_message("يرجى إدخال معرف عضو صحيح.", ephemeral=True)
        member = interaction.guild.get_member(ids[0])
        if not member:
            return await interaction.response.send_message("لم يتم العثور على العضو في السيرفر.", ephemeral=True)
        try:
            await interaction.channel.set_permissions(member, view_channel=True, send_messages=True, read_message_history=True)
            await interaction.response.send_message(f"تمت إضافة {member.mention} إلى التذكرة.")
        except Exception as e:
            await interaction.response.send_message(f"تعذر إضافة العضو: {e}", ephemeral=True)

# ----------------------------------------------------
# أزرار داخل التذكرة
# ----------------------------------------------------
class TicketClaimAndManageView(discord.ui.View):
    def __init__(self, bot_client: commands.Bot):
        super().__init__(timeout=None)
        self.bot = bot_client

    @discord.ui.button(label="استلام التذكرة", style=discord.ButtonStyle.success, emoji="📥", custom_id="rp_ticket_claim_v3", row=0)
    async def claim_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        state = get_tickets_state()
        ch_key = str(interaction.channel.id)
        info = state.get(ch_key, {})
        sec_cfg = get_guild_ticket_sections(interaction.guild).get(info.get("section_key", ""), {})

        if not user_can_view_section(interaction.user, interaction.guild, sec_cfg):
            return await interaction.response.send_message("لا تملك صلاحية استلام هذا النوع من التذاكر.", ephemeral=True)

        current_claimer = info.get("claimed_by", 0)
        if current_claimer and current_claimer != interaction.user.id and not has_admin_authority_member(interaction.user, interaction.guild):
            return await interaction.response.send_message(f"التذكرة مستلمة بالفعل بواسطة <@{current_claimer}>.", ephemeral=True)

        info["claimed_by"] = interaction.user.id
        state[ch_key] = info
        save_tickets_state(state)

        try:
            for rid in sec_cfg.get("allowed_roles", []):
                role = interaction.guild.get_role(rid)
                if role:
                    await interaction.channel.set_permissions(role, view_channel=False, reason="حصر التذكرة بالمسؤول المستلم")
            await interaction.channel.set_permissions(interaction.user, view_channel=True, send_messages=True, read_message_history=True)
            author = interaction.guild.get_member(info.get("author_id", 0))
            if author:
                await interaction.channel.set_permissions(author, view_channel=True, send_messages=True, read_message_history=True)
        except Exception as e:
            print(f"خطأ أثناء حصر التذكرة بالمستلم: {e}")

        await interaction.response.send_message(f"📥 تم استلامها من قِبل {interaction.user.mention}")

    @discord.ui.button(label="إلغاء الاستلام", style=discord.ButtonStyle.primary, emoji="📤", custom_id="rp_ticket_unclaim_v3", row=0)
    async def unclaim_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        state = get_tickets_state()
        ch_key = str(interaction.channel.id)
        info = state.get(ch_key, {})
        claimer_id = info.get("claimed_by", 0)

        if not claimer_id:
            return await interaction.response.send_message("التذكرة غير مستلمة حالياً.", ephemeral=True)
        if interaction.user.id != claimer_id and not has_admin_authority_member(interaction.user, interaction.guild):
            return await interaction.response.send_message("يمكن للمستلم الحالي أو الإدارة العليا فقط إلغاء الاستلام.", ephemeral=True)

        info["claimed_by"] = 0
        state[ch_key] = info
        save_tickets_state(state)

        sec_cfg = get_guild_ticket_sections(interaction.guild).get(info.get("section_key", ""), {})
        try:
            for rid in sec_cfg.get("allowed_roles", []):
                role = interaction.guild.get_role(rid)
                if role:
                    await interaction.channel.set_permissions(role, view_channel=True, send_messages=True, read_message_history=True)
        except Exception:
            pass

        await interaction.response.send_message(f"تم إلغاء استلام التذكرة بواسطة {interaction.user.mention}.")

    @discord.ui.button(label="تذكير الشخص", style=discord.ButtonStyle.secondary, emoji="🔔", custom_id="rp_ticket_remind_v3", row=1)
    async def remind_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        state = get_tickets_state()
        info = state.get(str(interaction.channel.id), {})
        author = interaction.guild.get_member(info.get("author_id", 0))
        if not author:
            return await interaction.response.send_message("تعذر العثور على صاحب التذكرة.", ephemeral=True)
        await interaction.response.send_message(f"تنبيه لصاحب التذكرة {author.mention}، يرجى متابعة التذكرة والرد على الاستفسارات.")

    @discord.ui.button(label="إضافة شخص", style=discord.ButtonStyle.primary, emoji="👤", custom_id="rp_ticket_add_user_v3", row=1)
    async def add_user_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        state = get_tickets_state()
        info = state.get(str(interaction.channel.id), {})
        if not user_is_claimer_or_admin(interaction.user, interaction.guild, info):
            return await interaction.response.send_message("التذكرة محصورة بالمستلم الحالي.", ephemeral=True)
        await interaction.response.send_modal(AddUserToTicketModal())

    @discord.ui.button(label="تغيير الاسم", style=discord.ButtonStyle.secondary, emoji="✏️", custom_id="rp_ticket_rename_v3", row=2)
    async def rename_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        state = get_tickets_state()
        info = state.get(str(interaction.channel.id), {})
        if not user_is_claimer_or_admin(interaction.user, interaction.guild, info):
            return await interaction.response.send_message("التذكرة محصورة بالمستلم الحالي.", ephemeral=True)
        await interaction.response.send_modal(RenameTicketModal())

    @discord.ui.button(label="إغلاق التكت", style=discord.ButtonStyle.danger, emoji="✖️", custom_id="rp_ticket_close_v3", row=2)
    async def close_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        state = get_tickets_state()
        ch_key = str(interaction.channel.id)
        info = state.get(ch_key, {})
        if not user_is_claimer_or_admin(interaction.user, interaction.guild, info):
            return await interaction.response.send_message("التذكرة محصورة بالمستلم الحالي.", ephemeral=True)

        author = interaction.guild.get_member(info.get("author_id", 0))
        if author:
            try:
                await interaction.channel.set_permissions(author, send_messages=False, view_channel=True)
            except Exception:
                pass

        info["closed"] = True
        state[ch_key] = info
        save_tickets_state(state)

        transcript = await build_transcript_file(interaction.channel)
        cfg = get_guild_config(interaction.guild)
        log_ch = interaction.guild.get_channel(cfg.get("ticket_log_channel_id", 0))
        if log_ch:
            claimer_id = info.get("claimed_by", 0)
            claimer_txt = f"<@{claimer_id}>" if claimer_id else "غير محدد"
            log_emb = discord.Embed(
                title="سجل إغلاق تذكرة",
                description=(
                    f"**التذكرة:** `{interaction.channel.name}`\n"
                    f"**صاحب التذكرة:** <@{info.get('author_id', 0)}>\n"
                    f"**المستلم:** {claimer_txt}\n"
                    f"**أُغلقت بواسطة:** {interaction.user.mention}"
                ),
                color=discord.Color.red(),
                timestamp=discord.utils.utcnow()
            )
            await log_ch.send(embed=log_emb, file=transcript)

        await add_action_points(self.bot, interaction.guild, interaction.user, "ticket", "إغلاق تذكرة")
        await interaction.response.send_message(
            f"تم إغلاق التذكرة بواسطة {interaction.user.mention} وحفظ نسختها.",
            view=ClosedTicketActionsView(self.bot)
        )

class ClosedTicketActionsView(discord.ui.View):
    def __init__(self, bot_client: commands.Bot):
        super().__init__(timeout=None)
        self.bot = bot_client

    @discord.ui.button(label="إعادة فتح", style=discord.ButtonStyle.green, emoji="🔓", custom_id="rp_ticket_reopen_v3")
    async def reopen_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        state = get_tickets_state()
        ch_key = str(interaction.channel.id)
        info = state.get(ch_key, {})
        if not user_is_claimer_or_admin(interaction.user, interaction.guild, info):
            return await interaction.response.send_message("التذكرة محصورة بالمستلم الحالي.", ephemeral=True)

        author = interaction.guild.get_member(info.get("author_id", 0))
        if author:
            try:
                await interaction.channel.set_permissions(author, send_messages=True, view_channel=True)
            except Exception:
                pass
        info["closed"] = False
        state[ch_key] = info
        save_tickets_state(state)
        await interaction.response.send_message(f"تمت إعادة فتح التذكرة بواسطة {interaction.user.mention}.")

    @discord.ui.button(label="حذف التكت", style=discord.ButtonStyle.danger, emoji="🗑️", custom_id="rp_ticket_delete_v3")
    async def delete_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        state = get_tickets_state()
        ch_key = str(interaction.channel.id)
        info = state.get(ch_key, {})
        if not has_admin_authority_member(interaction.user, interaction.guild) and interaction.user.id != info.get("claimed_by"):
            return await interaction.response.send_message("حذف التذكرة متاح للمستلم أو الإدارة العليا فقط.", ephemeral=True)

        await interaction.response.send_message("سيتم حذف التذكرة خلال ثانيتين...")
        if ch_key in state:
            del state[ch_key]
            save_tickets_state(state)
        await interaction.channel.delete(reason=f"حذف تذكرة بواسطة {interaction.user}")

# ----------------------------------------------------
# قائمة اختيار نوع التذكرة للعضو
# ----------------------------------------------------
class TicketSectionSelect(discord.ui.Select):
    def __init__(self, bot_client: commands.Bot, guild: discord.Guild):
        self.bot = bot_client
        sections = get_guild_ticket_sections(guild)
        options = []
        for sec_key, sec_cfg in list(sections.items())[:25]:
            is_open = bool(sec_cfg.get("open", True))
            title = sec_cfg.get("label") or sec_key
            if not is_open:
                title = f"{title} — مغلق حالياً"
            desc = (
                "هذا القسم مغلق حالياً — لا يمكن فتح تذكرة منه."
                if not is_open
                else (sec_cfg.get("description") or "فتح تذكرة جديدة")
            )
            options.append(
                discord.SelectOption(
                    label=title[:100],
                    value=sec_key[:100],
                    description=desc[:100],
                    emoji=sec_cfg.get("emoji") or None
                )
            )
        if not options:
            options.append(discord.SelectOption(label="لا توجد أقسام مضافة حالياً", value="none", description="أضف قسماً من لوحة إدارة التذاكر"))

        super().__init__(
            placeholder="اختر نوع التذكرة",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="rp_ticket_section_select_v3"
        )

    async def callback(self, interaction: discord.Interaction):
        sec_key = self.values[0]
        if sec_key == "none":
            return await interaction.response.send_message("لم يتم إضافة أي قسم تذاكر بعد.", ephemeral=True)

        sections = get_guild_ticket_sections(interaction.guild)
        sec_cfg = sections.get(sec_key)
        if not sec_cfg:
            return await interaction.response.send_message("القسم المحدد غير متاح.", ephemeral=True)

        if not bool(sec_cfg.get("open", True)):
            return await interaction.response.send_message("هذا القسم مغلق حالياً ولا يمكن فتح تذكرة منه.", ephemeral=True)

        cfg = get_guild_config(interaction.guild)
        ticket_num = int(cfg.get("ticket_counter", 0)) + 1
        cfg["ticket_counter"] = ticket_num
        save_guild_config(self.bot, interaction.guild, cfg)

        category = interaction.guild.get_channel(cfg.get("ticket_category_id", 0))
        if category and not isinstance(category, discord.CategoryChannel):
            category = None

        overwrites = {
            interaction.guild.default_role: discord.PermissionOverwrite(view_channel=False),
            interaction.user: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
            interaction.guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True)
        }
        for rid in sec_cfg.get("allowed_roles", []):
            role = interaction.guild.get_role(rid)
            if role:
                overwrites[role] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
        for uid in sec_cfg.get("allowed_users", []):
            member = interaction.guild.get_member(uid)
            if member:
                overwrites[member] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)

        slug = "".join(c for c in (sec_cfg.get("label") or sec_key).lower().replace(" ", "-") if c.isalnum() or c == "-")[:18] or "ticket"
        ch_name = f"{slug}-{ticket_num}"

        try:
            ticket_ch = await interaction.guild.create_text_channel(
                name=ch_name,
                category=category,
                overwrites=overwrites,
                reason=f"فتح تذكرة رقم {ticket_num} بواسطة {interaction.user}"
            )
        except Exception as e:
            return await interaction.response.send_message(f"تعذر إنشاء روم التذكرة: {e}", ephemeral=True)

        state = get_tickets_state()
        state[str(ticket_ch.id)] = {
            "guild_id": interaction.guild.id,
            "ticket_number": ticket_num,
            "author_id": interaction.user.id,
            "section_key": sec_key,
            "claimed_by": 0,
            "closed": False
        }
        save_tickets_state(state)

        sec_label = sec_cfg.get("label") or sec_key
        welcome_tpl = cfg.get("ticket_welcome_message") or (
            "مرحباً {member}، سيقوم فريق العمل بمساعدتك قريباً.\n"
            "يرجى وصف مشكلتك أو طلبك بالتفصيل والانتظار."
        )
        welcome_body = (
            welcome_tpl
            .replace("{member}", interaction.user.mention)
            .replace("{section}", sec_label)
            .replace("{number}", str(ticket_num))
        )

        embed = discord.Embed(
            title=f"تذكرة #{ticket_num} — {sec_label}",
            description=welcome_body[:4096],
            color=discord.Color(int(cfg.get("ticket_panel_color", 0xF1C40F))),
            timestamp=discord.utils.utcnow()
        )
        thumb = (cfg.get("ticket_thumbnail_url") or "").strip()
        if thumb.startswith(("http://", "https://")):
            embed.set_thumbnail(url=thumb)

        role_mentions = " ".join(f"<@&{rid}>" for rid in sec_cfg.get("allowed_roles", []))
        header_line = f"{interaction.user.mention} {role_mentions}".strip()

        await ticket_ch.send(content=header_line or None, embed=embed, view=TicketClaimAndManageView(self.bot))
        await interaction.response.send_message(f"تم فتح التذكرة: {ticket_ch.mention}", ephemeral=True)

class TicketCenterView(discord.ui.View):
    def __init__(self, bot_client: commands.Bot, guild: discord.Guild):
        super().__init__(timeout=None)
        self.add_item(TicketSectionSelect(bot_client, guild))

# ----------------------------------------------------
# لوحة إدارة التذاكر والأقسام من داخل ديسكورد
# ----------------------------------------------------
class AddOrEditSectionModal(discord.ui.Modal, title="إضافة أو تعديل قسم تذكرة"):
    sec_key_inp = discord.ui.TextInput(
        label="مفتاح القسم (بالإنجليزية بدون مسافات)",
        placeholder="مثال: support أو vip أو complaint",
        required=True,
        max_length=30
    )
    sec_label_inp = discord.ui.TextInput(
        label="اسم القسم الظاهر",
        placeholder="مثال: التواصل مع الدعم الفني",
        required=True,
        max_length=80
    )
    sec_desc_inp = discord.ui.TextInput(
        label="وصف القسم",
        placeholder="وصف مختصر يظهر في القائمة",
        required=True,
        max_length=100
    )
    sec_emoji_inp = discord.ui.TextInput(
        label="إيموجي القسم (اختياري)",
        placeholder="مثال: 🛠️ أو ⚙️ أو 🚨",
        required=False,
        max_length=15
    )
    sec_perms_inp = discord.ui.TextInput(
        label="معرفات رتب أو أعضاء الرؤية (اختياري)",
        placeholder="أدخل IDs مفصولة بفاصلة",
        required=False,
        max_length=250
    )

    def __init__(self, bot_client: commands.Bot, guild: discord.Guild):
        super().__init__()
        self.bot = bot_client
        self.guild = guild

    async def on_submit(self, interaction: discord.Interaction):
        key = re.sub(r"[^a-zA-Z0-9_-]", "", self.sec_key_inp.value.strip().lower())
        if not key:
            return await interaction.response.send_message("مفتاح القسم يجب أن يحتوي على أحرف إنجليزية أو أرقام.", ephemeral=True)

        ids = parse_ids(self.sec_perms_inp.value)
        role_ids = [i for i in ids if self.guild.get_role(i)]
        user_ids = [i for i in ids if i not in role_ids]

        cfg = get_guild_config(self.guild)
        sections = get_guild_ticket_sections(self.guild)
        existing = sections.get(key, {})

        sections[key] = {
            "label": self.sec_label_inp.value.strip(),
            "description": self.sec_desc_inp.value.strip(),
            "emoji": self.sec_emoji_inp.value.strip(),
            "open": existing.get("open", True),
            "allowed_roles": role_ids if role_ids else existing.get("allowed_roles", []),
            "allowed_users": user_ids if user_ids else existing.get("allowed_users", [])
        }
        cfg["ticket_types"] = sections
        save_guild_config(self.bot, self.guild, cfg)
        await interaction.response.send_message(f"تم حفظ القسم **{sections[key]['label']}** (`{key}`).", ephemeral=True)

class TicketStyleAndChannelsModal(discord.ui.Modal, title="تخصيص رومات ومظهر التذاكر"):
    cat_inp = discord.ui.TextInput(
        label="معرف كاتجوري التذاكر (Category ID)",
        placeholder="اتركه فارغاً أو أدخل ID الكاتجوري",
        required=False,
        max_length=25
    )
    log_inp = discord.ui.TextInput(
        label="معرف روم سجل التذاكر (Log Channel ID)",
        placeholder="أدخل ID روم السجل",
        required=False,
        max_length=25
    )
    color_inp = discord.ui.TextInput(
        label="لون اللوحة (Hex مثل #F1C40F)",
        placeholder="مثال: #F1C40F أو #2B2D31",
        required=False,
        max_length=12
    )
    thumb_inp = discord.ui.TextInput(
        label="رابط صورة اللوحة المصغرة (URL)",
        placeholder="https://...",
        required=False,
        max_length=300
    )
    welcome_inp = discord.ui.TextInput(
        label="رسالة الترحيب داخل التذكرة",
        style=discord.TextStyle.paragraph,
        placeholder="استخدم {member} لمنشن العضو و {section} لاسم القسم",
        required=False,
        max_length=500
    )

    def __init__(self, bot_client: commands.Bot, guild: discord.Guild):
        super().__init__()
        self.bot = bot_client
        self.guild = guild
        cfg = get_guild_config(guild)
        if cfg.get("ticket_category_id"):
            self.cat_inp.default = str(cfg["ticket_category_id"])
        if cfg.get("ticket_log_channel_id"):
            self.log_inp.default = str(cfg["ticket_log_channel_id"])
        self.color_inp.default = f"#{int(cfg.get('ticket_panel_color', 0xF1C40F)):06X}"
        if cfg.get("ticket_thumbnail_url"):
            self.thumb_inp.default = str(cfg["ticket_thumbnail_url"])
        if cfg.get("ticket_welcome_message"):
            self.welcome_inp.default = str(cfg["ticket_welcome_message"])

    async def on_submit(self, interaction: discord.Interaction):
        cfg = get_guild_config(self.guild)
        cat_ids = parse_ids(self.cat_inp.value)
        if cat_ids:
            cfg["ticket_category_id"] = cat_ids[0]
        log_ids = parse_ids(self.log_inp.value)
        if log_ids:
            cfg["ticket_log_channel_id"] = log_ids[0]
        if self.color_inp.value.strip():
            cfg["ticket_panel_color"] = parse_hex_color(self.color_inp.value, int(cfg.get("ticket_panel_color", 0xF1C40F)))
        if self.thumb_inp.value.strip():
            cfg["ticket_thumbnail_url"] = self.thumb_inp.value.strip()
        if self.welcome_inp.value.strip():
            cfg["ticket_welcome_message"] = self.welcome_inp.value.strip()

        save_guild_config(self.bot, self.guild, cfg)
        await interaction.response.send_message("تم تحديث إعدادات التذاكر والمظهر بنجاح.", ephemeral=True)

class SectionActionSelect(discord.ui.Select):
    def __init__(self, bot_client: commands.Bot, guild: discord.Guild, mode: str):
        self.bot = bot_client
        self.guild = guild
        self.mode = mode
        sections = get_guild_ticket_sections(guild)
        options = [
            discord.SelectOption(
                label=(sec.get("label") or k)[:100],
                value=k[:100],
                description=("فتح/إغلاق القسم" if mode == "toggle" else "حذف القسم نهائياً")
            )
            for k, sec in list(sections.items())[:25]
        ] or [discord.SelectOption(label="لا توجد أقسام", value="none")]
        super().__init__(
            placeholder=("اختر قسماً لفتح أو إغلاق حالته..." if mode == "toggle" else "اختر قسماً لحذفه..."),
            min_values=1,
            max_values=1,
            options=options
        )

    async def callback(self, interaction: discord.Interaction):
        key = self.values[0]
        if key == "none":
            return await interaction.response.send_message("لا توجد أقسام متاحة.", ephemeral=True)
        cfg = get_guild_config(self.guild)
        sections = get_guild_ticket_sections(self.guild)
        if key not in sections:
            return await interaction.response.send_message("القسم غير موجود.", ephemeral=True)

        if self.mode == "toggle":
            sections[key]["open"] = not bool(sections[key].get("open", True))
            cfg["ticket_types"] = sections
            save_guild_config(self.bot, self.guild, cfg)
            st = "مفتوح" if sections[key]["open"] else "مغلق حالياً"
            await interaction.response.send_message(f"تم تغيير حالة القسم **{sections[key]['label']}** إلى `{st}`.", ephemeral=True)
        else:
            removed_label = sections[key].get("label") or key
            del sections[key]
            cfg["ticket_types"] = sections
            save_guild_config(self.bot, self.guild, cfg)
            await interaction.response.send_message(f"تم حذف القسم **{removed_label}**.", ephemeral=True)

class TicketAdminPanelView(discord.ui.View):
    def __init__(self, bot_client: commands.Bot, guild: discord.Guild):
        super().__init__(timeout=300)
        self.bot = bot_client
        self.guild = guild

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not has_admin_authority_member(interaction.user, interaction.guild):
            await interaction.response.send_message("هذا الأمر مخصص للإدارة المصرح لها.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="إضافة / تعديل قسم", style=discord.ButtonStyle.green, row=0)
    async def add_section_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(AddOrEditSectionModal(self.bot, self.guild))

    @discord.ui.button(label="فتح / إغلاق قسم", style=discord.ButtonStyle.primary, row=0)
    async def toggle_section_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        view = discord.ui.View(timeout=120)
        view.add_item(SectionActionSelect(self.bot, self.guild, "toggle"))
        await interaction.response.send_message("اختر القسم لتبديل حالته:", view=view, ephemeral=True)

    @discord.ui.button(label="حذف قسم", style=discord.ButtonStyle.danger, row=0)
    async def delete_section_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        view = discord.ui.View(timeout=120)
        view.add_item(SectionActionSelect(self.bot, self.guild, "delete"))
        await interaction.response.send_message("اختر القسم المراد حذفه:", view=view, ephemeral=True)

    @discord.ui.button(label="تخصيص الرومات والمظهر", style=discord.ButtonStyle.secondary, row=1)
    async def style_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(TicketStyleAndChannelsModal(self.bot, self.guild))

    @discord.ui.button(label="إرسال لوحة التذاكر هنا", style=discord.ButtonStyle.blurple, row=1)
    async def send_panel_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.channel.send(embed=build_ticket_center_embed(self.guild), view=TicketCenterView(self.bot, self.guild))
        await interaction.response.send_message("تم إرسال لوحة مركز التذاكر في هذا الروم.", ephemeral=True)

def register_tickets_system(bot_client: commands.Bot) -> None:
    @bot_client.command(name="إدارة_التذاكر", aliases=["ادارة_التذاكر", "ticket_admin"])
    async def cmd_ticket_admin(ctx: commands.Context):
        if not has_admin_authority_member(ctx.author, ctx.guild):
            return await ctx.send("هذا الأمر مخصص للإدارة المصرح لها.", delete_after=6)
        cfg = get_guild_config(ctx.guild)
        sections = get_guild_ticket_sections(ctx.guild)

        cat_id = cfg.get("ticket_category_id", 0)
        log_id = cfg.get("ticket_log_channel_id", 0)
        cat_display = f"<#{cat_id}>" if cat_id else "`غير محدد`"
        log_display = f"<#{log_id}>" if log_id else "`غير محدد`"

        sec_summary = "\n".join(
            f"• `{k}` — **{v.get('label')}** ({'مفتوح' if v.get('open', True) else 'مغلق'}) | رتب: `{len(v.get('allowed_roles', []))}`"
            for k, v in sections.items()
        ) or "`لا توجد أقسام`"

        embed = discord.Embed(
            title="لوحة تحكم نظام التذاكر",
            description=(
                f"**الكاتجوري:** {cat_display}\n"
                f"**روم السجل:** {log_display}\n\n"
                f"**الأقسام الحالية:**\n{sec_summary}"
            ),
            color=discord.Color.blurple()
        )
        await ctx.send(embed=embed, view=TicketAdminPanelView(bot_client, ctx.guild))

    @bot_client.command(name="بانل_تذاكر", aliases=["ticket_panel", "تذاكر"])
    async def cmd_ticket_panel(ctx: commands.Context):
        if not has_admin_authority_member(ctx.author, ctx.guild):
            return await ctx.send("هذا الأمر مخصص للإدارة المصرح لها.", delete_after=6)
        try:
            await ctx.message.delete()
        except Exception:
            pass
        await ctx.send(embed=build_ticket_center_embed(ctx.guild), view=TicketCenterView(bot_client, ctx.guild))

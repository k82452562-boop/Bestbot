import io
import discord
from discord.ext import commands

from config_manager import (
    DEFAULT_CUSTOM_MODELS,
    TICKETS_FILE,
    get_guild_config,
    load_json,
    save_json,
    send_log_embed,
)
from moderation_points import add_action_points, has_admin_authority_member

def get_tickets_state() -> dict:
    return load_json(TICKETS_FILE)

def save_tickets_state(state: dict) -> None:
    save_json(TICKETS_FILE, state)

def user_can_view_type(member: discord.Member, guild: discord.Guild, type_cfg: dict) -> bool:
    if has_admin_authority_member(member, guild):
        return True
    allowed_users = type_cfg.get("allowed_users", [])
    if member.id in allowed_users:
        return True
    allowed_roles = type_cfg.get("allowed_roles", [])
    return any(r.id in allowed_roles for r in member.roles)

def user_can_manage_claimed_ticket(member: discord.Member, guild: discord.Guild, ticket_info: dict) -> bool:
    if has_admin_authority_member(member, guild):
        return True
    claimer_id = ticket_info.get("claimed_by", 0)
    if not claimer_id:
        return True
    return member.id == claimer_id

async def build_transcript_file(channel: discord.TextChannel) -> discord.File:
    lines = [f"سجل تذكرة: #{channel.name} ({channel.id})", "=" * 45]
    async for msg in channel.history(limit=500, oldest_first=True):
        ts = msg.created_at.strftime("%Y-%m-%d %H:%M:%S")
        content = msg.content or "[بدون نص]"
        lines.append(f"[{ts}] {msg.author} ({msg.author.id}): {content}")
        for att in msg.attachments:
            lines.append(f"   مرفق: {att.url}")
    raw_bytes = "\n".join(lines).encode("utf-8")
    return discord.File(io.BytesIO(raw_bytes), filename=f"transcript-{channel.name}.txt")

class TicketControlView(discord.ui.View):
    def __init__(self, bot_client: commands.Bot):
        super().__init__(timeout=None)
        self.bot = bot_client

    @discord.ui.button(label="استلام التذكرة", style=discord.ButtonStyle.primary, custom_id="ticket_claim_v1")
    async def claim_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        state = get_tickets_state()
        ch_key = str(interaction.channel.id)
        info = state.get(ch_key)
        if not info:
            return await interaction.response.send_message("تعذر العثور على بيانات هذه التذكرة.", ephemeral=True)

        type_key = info.get("type_key", "عام")
        cfg = get_guild_config(interaction.guild)
        type_cfg = cfg.get("ticket_types", {}).get(type_key, {})

        if not user_can_view_type(interaction.user, interaction.guild, type_cfg):
            return await interaction.response.send_message("لا تملك صلاحية استلام هذا النوع من التذاكر.", ephemeral=True)

        if info.get("claimed_by") and info["claimed_by"] != interaction.user.id and not has_admin_authority_member(interaction.user, interaction.guild):
            return await interaction.response.send_message(f"التذكرة مستلمة بالفعل بواسطة <@{info['claimed_by']}>.", ephemeral=True)

        info["claimed_by"] = interaction.user.id
        state[ch_key] = info
        save_tickets_state(state)

        # حصر التذكرة بالمستلم وصاحب التذكرة والصلاحيات العليا
        try:
            for r_id in type_cfg.get("allowed_roles", []):
                role = interaction.guild.get_role(r_id)
                if role:
                    await interaction.channel.set_permissions(role, view_channel=False, reason="حصر التذكرة بالمسؤول المستلم")
            await interaction.channel.set_permissions(
                interaction.user,
                view_channel=True,
                send_messages=True,
                read_message_history=True
            )
            owner_member = interaction.guild.get_member(info.get("author_id", 0))
            if owner_member:
                await interaction.channel.set_permissions(
                    owner_member,
                    view_channel=True,
                    send_messages=True,
                    read_message_history=True
                )
        except Exception as e:
            print(f"خطأ في تحديث صلاحيات الاستلام: {e}")

        await interaction.response.send_message(f"تم استلام التذكرة بواسطة {interaction.user.mention}.")

    @discord.ui.button(label="إغلاق التذكرة", style=discord.ButtonStyle.secondary, custom_id="ticket_close_v1")
    async def close_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        state = get_tickets_state()
        ch_key = str(interaction.channel.id)
        info = state.get(ch_key, {})

        if not user_can_manage_claimed_ticket(interaction.user, interaction.guild, info):
            return await interaction.response.send_message("التذكرة مخصصة للمستلم الحالي فقط.", ephemeral=True)

        author_member = interaction.guild.get_member(info.get("author_id", 0))
        if author_member:
            try:
                await interaction.channel.set_permissions(author_member, send_messages=False, view_channel=True)
            except Exception:
                pass

        info["closed"] = True
        state[ch_key] = info
        save_tickets_state(state)

        transcript_file = await build_transcript_file(interaction.channel)
        cfg = get_guild_config(interaction.guild)
        log_ch = interaction.guild.get_channel(cfg.get("ticket_log_channel_id", 0))
        if log_ch:
            log_embed = discord.Embed(
                title="سجل إغلاق تذكرة",
                description=(
                    f"**التذكرة:** `{interaction.channel.name}`\n"
                    f"**صاحب التذكرة:** <@{info.get('author_id', 0)}>\n"
                    f"**المستلم:** {f'<@{info[\"claimed_by\"]}>' if info.get('claimed_by') else 'غير محدد'}\n"
                    f"**أُغلقت بواسطة:** {interaction.user.mention}"
                ),
                color=discord.Color.orange(),
                timestamp=discord.utils.utcnow()
            )
            await log_ch.send(embed=log_embed, file=transcript_file)

        await add_action_points(self.bot, interaction.guild, interaction.user, "ticket", "إغلاق تذكرة")
        await interaction.response.send_message(f"تم إغلاق التذكرة بواسطة {interaction.user.mention} وحفظ نسختها.")

    @discord.ui.button(label="إعادة فتح", style=discord.ButtonStyle.green, custom_id="ticket_reopen_v1")
    async def reopen_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        state = get_tickets_state()
        ch_key = str(interaction.channel.id)
        info = state.get(ch_key, {})

        if not user_can_manage_claimed_ticket(interaction.user, interaction.guild, info):
            return await interaction.response.send_message("لا تملك صلاحية إعادة فتح هذه التذكرة.", ephemeral=True)

        author_member = interaction.guild.get_member(info.get("author_id", 0))
        if author_member:
            try:
                await interaction.channel.set_permissions(author_member, send_messages=True, view_channel=True)
            except Exception:
                pass

        info["closed"] = False
        state[ch_key] = info
        save_tickets_state(state)
        await interaction.response.send_message(f"تمت إعادة فتح التذكرة بواسطة {interaction.user.mention}.")

    @discord.ui.button(label="حذف التذكرة", style=discord.ButtonStyle.red, custom_id="ticket_delete_v1")
    async def delete_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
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

class TicketTypeSelect(discord.ui.Select):
    def __init__(self, bot_client: commands.Bot, guild: discord.Guild):
        self.bot = bot_client
        cfg = get_guild_config(guild)
        types_map = cfg.get("ticket_types", {})
        options = []
        for key, item in list(types_map.items())[:25]:
            options.append(
                discord.SelectOption(
                    label=(item.get("label") or key)[:100],
                    value=key[:100],
                    description=(item.get("description") or "فتح تذكرة جديدة")[:100]
                )
            )
        super().__init__(placeholder="اختر نوع التذكرة لفتحها...", min_values=1, max_values=1, options=options, custom_id="ticket_type_select_v1")

    async def callback(self, interaction: discord.Interaction):
        type_key = self.values[0]
        cfg = get_guild_config(interaction.guild)
        type_cfg = cfg.get("ticket_types", {}).get(type_key, {})
        category = interaction.guild.get_channel(cfg.get("ticket_category_id", 0))
        if category and not isinstance(category, discord.CategoryChannel):
            category = None

        overwrites = {
            interaction.guild.default_role: discord.PermissionOverwrite(view_channel=False),
            interaction.user: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
            interaction.guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True)
        }
        for rid in type_cfg.get("allowed_roles", []):
            r = interaction.guild.get_role(rid)
            if r:
                overwrites[r] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
        for uid in type_cfg.get("allowed_users", []):
            m = interaction.guild.get_member(uid)
            if m:
                overwrites[m] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)

        clean_user = "".join(c for c in interaction.user.name.lower() if c.isalnum())[:12] or "member"
        ch_name = f"ticket-{clean_user}"

        try:
            ticket_ch = await interaction.guild.create_text_channel(
                name=ch_name,
                category=category,
                overwrites=overwrites,
                reason=f"فتح تذكرة ({type_key}) بواسطة {interaction.user}"
            )
        except Exception as e:
            return await interaction.response.send_message(f"تعذر إنشاء روم التذكرة: {e}", ephemeral=True)

        state = get_tickets_state()
        state[str(ticket_ch.id)] = {
            "guild_id": interaction.guild.id,
            "author_id": interaction.user.id,
            "type_key": type_key,
            "claimed_by": 0,
            "closed": False
        }
        save_tickets_state(state)

        welcome_tpl = cfg.get("custom_models", {}).get("ticket_welcome", DEFAULT_CUSTOM_MODELS["ticket_welcome"])
        welcome_text = welcome_tpl.format(
            category_name=type_cfg.get("label") or type_key,
            author=interaction.user.mention
        )
        embed = discord.Embed(title=type_cfg.get("label") or type_key, description=welcome_text, color=discord.Color.blurple())
        await ticket_ch.send(content=interaction.user.mention, embed=embed, view=TicketControlView(self.bot))
        await interaction.response.send_message(f"تم فتح التذكرة: {ticket_ch.mention}", ephemeral=True)

class TicketOpenView(discord.ui.View):
    def __init__(self, bot_client: commands.Bot, guild: discord.Guild):
        super().__init__(timeout=None)
        self.add_item(TicketTypeSelect(bot_client, guild))

def register_tickets_system(bot_client: commands.Bot) -> None:
    @bot_client.command(name="إضافة_نوع_تذكرة", aliases=["add_ticket_type"])
    async def cmd_add_ticket_type(ctx: commands.Context, type_key: str, label: str, *, description: str = "فتح تذكرة جديدة"):
        if not has_admin_authority_member(ctx.author, ctx.guild):
            return await ctx.send("هذا الأمر مخصص للإدارة المصرح لها.", delete_after=6)
        cfg = get_guild_config(ctx.guild)
        cfg.setdefault("ticket_types", {})[type_key.strip()] = {
            "label": label.strip(),
            "description": description.strip(),
            "allowed_roles": [],
            "allowed_users": []
        }
        from config_manager import save_guild_config
        save_guild_config(bot_client, ctx.guild, cfg)
        await ctx.send(f"تم إضافة نوع التذكرة `{label}` بنجاح.")

    @bot_client.command(name="بانل_تذاكر", aliases=["ticket_panel"])
    async def cmd_ticket_panel(ctx: commands.Context):
        if not has_admin_authority_member(ctx.author, ctx.guild):
            return await ctx.send("هذا الأمر مخصص للإدارة المصرح لها.", delete_after=6)
        try:
            await ctx.message.delete()
        except Exception:
            pass
        embed = discord.Embed(
            title="مركز التذاكر",
            description="اختر نوع التذكرة المناسب من القائمة أدناه لفتح تذكرة جديدة.",
            color=discord.Color.blurple()
        )
        await ctx.send(embed=embed, view=TicketOpenView(bot_client, ctx.guild))

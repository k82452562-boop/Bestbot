"""Operational Discord-native command pack for NEXO SYSTEM.
All state is scoped by guild_id and stored in SQLite.
"""
from __future__ import annotations
import datetime
import json
import discord
from discord import app_commands
from discord.ext import commands
from database import _connect, get_guild_config, save_guild_config, adjust_staff_points, create_time_machine_snapshot, log_event
from promotion_service import award_staff_action

DARK = 0x2B2D31



class AliasCreateModal(discord.ui.Modal):
    def __init__(self, guild: discord.Guild, command_name: str):
        super().__init__(title='إنشاء اختصار للأمر')
        self.guild = guild
        self.command_name = command_name
        self.alias_input = discord.ui.TextInput(
            label='الاختصار الذي ستكتبه في الشات',
            placeholder='مثال: تحذير أو نقاط',
            min_length=1,
            max_length=32,
            required=True,
        )
        self.add_item(self.alias_input)

    async def on_submit(self, interaction: discord.Interaction):
        alias = str(self.alias_input.value).strip().lower()
        if not alias or any(ch.isspace() for ch in alias) or alias.startswith(('/', '!', '.')):
            return await interaction.response.send_message(
                'اكتب اختصاراً من كلمة واحدة، بدون / أو ! أو نقطة.', ephemeral=True
            )
        if alias.startswith('<@') or alias in {'cmd', 'setup'}:
            return await interaction.response.send_message('هذا الاختصار غير مسموح.', ephemeral=True)
        cfg = get_guild_config(str(self.guild.id), self.guild.name)
        aliases = cfg.setdefault('command_aliases', {})
        if alias in aliases:
            return await interaction.response.send_message('هذا الاختصار مستخدم مسبقاً. احذف الاختصار القديم أو اختر اسماً آخر.', ephemeral=True)
        aliases[alias] = self.command_name
        save_guild_config(str(self.guild.id), cfg, self.guild.name)
        await interaction.response.send_message(
            f'تم إنشاء الاختصار بنجاح.\n**الأمر:** `{self.command_name}`\n**الاختصار:** `{alias}`\n\nاكتب `{alias}` في الشات لتشغيله بدون بادئة.',
            ephemeral=True,
        )


class AliasCommandSelect(discord.ui.Select):
    def __init__(self, bot: commands.Bot):
        commands_list = [c for c in bot.commands if not c.hidden and c.name not in {'cmd'}]
        options = [
            discord.SelectOption(label=c.name[:100], description=(c.help or 'أمر من أوامر البوت')[:100], value=c.name)
            for c in commands_list[:25]
        ]
        if not options:
            options = [discord.SelectOption(label='لا توجد أوامر Prefix', value='__none__')]
        super().__init__(placeholder='اختر الأمر الذي تريد إنشاء اختصار له', min_values=1, max_values=1, options=options)
        self.bot_ref = bot

    async def callback(self, interaction: discord.Interaction):
        selected = self.values[0]
        if selected == '__none__':
            return await interaction.response.send_message('لا توجد أوامر نصية متاحة للاختصار حالياً.', ephemeral=True)
        await interaction.response.send_modal(AliasCreateModal(interaction.guild, selected))


class AliasPanelView(discord.ui.View):
    def __init__(self, bot: commands.Bot):
        super().__init__(timeout=180)
        self.bot_ref = bot
        self.add_item(AliasCommandSelect(bot))

    @discord.ui.button(label='عرض الاختصارات الحالية', style=discord.ButtonStyle.secondary, emoji='📋')
    async def show_aliases(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = get_guild_config(str(interaction.guild.id), interaction.guild.name)
        aliases = cfg.get('command_aliases', {})
        if not aliases:
            return await interaction.response.send_message('لا توجد اختصارات محفوظة في هذا السيرفر.', ephemeral=True)
        body = '\n'.join(f'• `{alias}` ← `{command}`' for alias, command in sorted(aliases.items()))
        await interaction.response.send_message(embed=discord.Embed(title='اختصارات الأوامر', description=body[:3900], color=DARK), ephemeral=True)

    @discord.ui.button(label='حذف اختصار', style=discord.ButtonStyle.danger, emoji='🗑️')
    async def delete_alias(self, interaction: discord.Interaction, button: discord.ui.Button):
        cfg = get_guild_config(str(interaction.guild.id), interaction.guild.name)
        aliases = cfg.get('command_aliases', {})
        if not aliases:
            return await interaction.response.send_message('لا توجد اختصارات لحذفها.', ephemeral=True)
        view = AliasDeleteView(interaction.guild, aliases)
        await interaction.response.send_message('اختر الاختصار الذي تريد حذفه:', view=view, ephemeral=True)


class AliasDeleteSelect(discord.ui.Select):
    def __init__(self, guild: discord.Guild, aliases: dict):
        self.guild_ref = guild
        opts = [discord.SelectOption(label=a[:100], description=f'الأمر: {c}'[:100], value=a) for a, c in list(aliases.items())[:25]]
        super().__init__(placeholder='حدد الاختصار للحذف', min_values=1, max_values=1, options=opts)

    async def callback(self, interaction: discord.Interaction):
        cfg = get_guild_config(str(self.guild_ref.id), self.guild_ref.name)
        aliases = cfg.setdefault('command_aliases', {})
        removed = aliases.pop(self.values[0], None)
        save_guild_config(str(self.guild_ref.id), cfg, self.guild_ref.name)
        await interaction.response.send_message('تم حذف الاختصار.' if removed else 'لم يتم العثور على الاختصار.', ephemeral=True)


class AliasDeleteView(discord.ui.View):
    def __init__(self, guild: discord.Guild, aliases: dict):
        super().__init__(timeout=120)
        self.add_item(AliasDeleteSelect(guild, aliases))

def register(bot: commands.Bot) -> None:
    def guild_only(interaction: discord.Interaction) -> bool:
        return interaction.guild is not None

    def cfg_for(g: discord.Guild):
        return get_guild_config(str(g.id), g.name)

    async def deny(inter: discord.Interaction, text: str):
        if inter.response.is_done(): await inter.followup.send(text, ephemeral=True)
        else: await inter.response.send_message(text, ephemeral=True)

    async def log(g: discord.Guild, kind: str, title: str, desc: str):
        cfg = cfg_for(g)
        logs = cfg.get('logs', {})
        moderation = cfg.get('moderation', {})
        moderation_target = moderation.get('warn_logs') if 'تحذير' in title else moderation.get('timeout_logs') if ('إسكات' in title or 'تايم' in title) else ''
        cid = str(moderation_target or logs.get(kind) or cfg.get('channels', {}).get('logs') or '')
        ch = g.get_channel(int(cid)) if cid.isdigit() else None
        if isinstance(ch, discord.TextChannel):
            e = discord.Embed(title=title, description=desc[:3900], color=DARK, timestamp=discord.utils.utcnow())
            e.set_footer(text=cfg.get('embed_footer', 'NEXO SYSTEM'))
            await ch.send(embed=e)


    @bot.tree.command(name='cmd', description='إنشاء وإدارة اختصارات أوامر البوت')
    @app_commands.guild_only()
    @app_commands.checks.has_permissions(manage_guild=True)
    async def command_alias_panel(i: discord.Interaction):
        embed = discord.Embed(
            title='⚡ إدارة اختصارات الأوامر',
            description='اختر الأمر من القائمة، ثم اكتب الاختصار الذي تريده. سيعمل الاختصار بمجرد كتابته في الشات دون بادئة.',
            color=DARK,
        )
        embed.add_field(name='مثال', value='اختر أمر `تحذير` ثم اجعل اختصاره `تنبيه`.\nبعدها اكتب `تنبيه @العضو السبب` لتشغيل الأمر.', inline=False)
        embed.set_footer(text='الاختصارات محفوظة لهذا السيرفر وتبقى بعد إعادة تشغيل البوت.')
        await i.response.send_message(embed=embed, view=AliasPanelView(bot), ephemeral=True)

    @bot.tree.command(name='تحذير', description='تسجيل تحذير على عضو')
    @app_commands.checks.has_permissions(moderate_members=True)
    async def warn(i: discord.Interaction, member: discord.Member, reason: str):
        if not i.guild: return
        with _connect() as c:
            c.execute("INSERT INTO punishments_log (guild_id,target_user_id,actor_id,punishment_type,reason) VALUES (?,?,?,'warn',?)", (str(i.guild.id),str(member.id),str(i.user.id),reason))
        log_event(str(i.guild.id),'penalties',f'تحذير {member}',reason,str(i.user.id))
        warning_role_id = str(cfg_for(i.guild).get('roles', {}).get('warning', '')).strip()
        if warning_role_id.isdigit():
            warning_role = i.guild.get_role(int(warning_role_id))
            if warning_role and warning_role < i.guild.me.top_role and warning_role not in member.roles:
                try:
                    await member.add_roles(warning_role, reason=f'تحذير إداري بواسطة {i.user}: {reason}')
                except discord.Forbidden:
                    pass
        delta,total,promoted=await award_staff_action(i.guild,i.user,'warn',f'تحذير العضو {member}: {reason}',str(i.user.id))
        await log(i.guild,'penalties','تحذير عضو',f'{member.mention}\nبواسطة: {i.user.mention}\nالسبب: {reason}\nنقاط المنفذ: {delta:+} | رصيده: {total}')
        await i.response.send_message(f'تم تسجيل تحذير على {member.mention}.', ephemeral=True)

    @bot.tree.command(name='تايم_اوت', description='إسكات عضو لمدة محددة بالدقائق')
    @app_commands.checks.has_permissions(moderate_members=True)
    async def timeout(i: discord.Interaction, member: discord.Member, minutes: app_commands.Range[int,1,40320], reason: str):
        if not i.guild: return
        if member.top_role >= i.user.top_role and i.guild.owner_id != i.user.id:
            return await deny(i,'لا يمكنك معاقبة عضو رتبته مساوية أو أعلى من رتبتك.')
        until = discord.utils.utcnow() + datetime.timedelta(minutes=minutes)
        await member.timeout(until, reason=reason)
        with _connect() as c:
            c.execute("INSERT INTO punishments_log (guild_id,target_user_id,actor_id,punishment_type,duration_minutes,reason) VALUES (?,?,?,'timeout',?,?)",(str(i.guild.id),str(member.id),str(i.user.id),str(minutes),reason))
        delta,total,promoted=await award_staff_action(i.guild,i.user,'timeout',f'إسكات العضو {member} لمدة {minutes} دقيقة: {reason}',str(i.user.id))
        await log(i.guild,'penalties','إسكات عضو',f'{member.mention}\nالمدة: {minutes} دقيقة\nالسبب: {reason}\nنقاط المنفذ: {delta:+} | رصيده: {total}')
        await i.response.send_message(f'تم إسكات {member.mention} لمدة {minutes} دقيقة.',ephemeral=True)

    @bot.tree.command(name='فك_التايم', description='إزالة الإسكات عن عضو')
    @app_commands.checks.has_permissions(moderate_members=True)
    async def untimeout(i: discord.Interaction, member: discord.Member, reason: str='إزالة الإسكات'):
        await member.timeout(None, reason=reason)
        await i.response.send_message(f'تمت إزالة الإسكات عن {member.mention}.',ephemeral=True)

    @bot.tree.command(name='طرد', description='طرد عضو من السيرفر')
    @app_commands.checks.has_permissions(kick_members=True)
    async def kick(i: discord.Interaction, member: discord.Member, reason: str):
        if not i.guild: return
        await member.kick(reason=f'{i.user}: {reason}')
        delta,total,promoted=await award_staff_action(i.guild,i.user,'kick',f'طرد العضو {member}: {reason}',str(i.user.id))
        await log(i.guild,'penalties','طرد عضو',f'العضو: {member}\nبواسطة: {i.user.mention}\nالسبب: {reason}\nنقاط المنفذ: {delta:+} | رصيده: {total}')
        await i.response.send_message(f'تم طرد **{member}**.',ephemeral=True)

    @bot.tree.command(name='حظر', description='حظر عضو من السيرفر')
    @app_commands.checks.has_permissions(ban_members=True)
    async def ban(i: discord.Interaction, member: discord.Member, reason: str, delete_message_days: app_commands.Range[int,0,7]=0):
        if not i.guild: return
        await i.guild.ban(member, reason=f'{i.user}: {reason}', delete_message_seconds=delete_message_days*86400)
        with _connect() as c:
            c.execute("INSERT INTO punishments_log (guild_id,target_user_id,actor_id,punishment_type,reason) VALUES (?,?,?,'ban',?)",(str(i.guild.id),str(member.id),str(i.user.id),reason))
        delta,total,promoted=await award_staff_action(i.guild,i.user,'ban',f'حظر العضو {member}: {reason}',str(i.user.id))
        await log(i.guild,'penalties','حظر عضو',f'{member}\nبواسطة: {i.user.mention}\nالسبب: {reason}\nنقاط المنفذ: {delta:+} | رصيده: {total}')
        await i.response.send_message(f'تم حظر **{member}**.',ephemeral=True)

    @bot.tree.command(name='فك_الحظر', description='فك حظر عضو باستخدام معرفه')
    @app_commands.checks.has_permissions(ban_members=True)
    async def unban(i: discord.Interaction, user_id: str, reason: str='فك الحظر'):
        if not i.guild or not user_id.isdigit(): return await deny(i,'أدخل معرف مستخدم صحيحاً.')
        await i.guild.unban(discord.Object(id=int(user_id)), reason=f'{i.user}: {reason}')
        await i.response.send_message(f'تم فك الحظر عن `{user_id}`.',ephemeral=True)

    @bot.tree.command(name='حذف_رسائل', description='حذف عدد من الرسائل')
    @app_commands.checks.has_permissions(manage_messages=True)
    async def purge(i: discord.Interaction, amount: app_commands.Range[int,1,100]):
        if not isinstance(i.channel,discord.TextChannel): return
        await i.response.defer(ephemeral=True)
        deleted=await i.channel.purge(limit=amount)
        await i.followup.send(f'تم حذف {len(deleted)} رسالة.',ephemeral=True)

    @bot.tree.command(name='بطء_الكتابة', description='تحديد مهلة الكتابة في الروم بالثواني')
    @app_commands.checks.has_permissions(manage_channels=True)
    async def slowmode(i: discord.Interaction, seconds: app_commands.Range[int,0,21600]):
        if not isinstance(i.channel,discord.TextChannel): return await deny(i,'استخدم الأمر داخل روم كتابي.')
        await i.channel.edit(slowmode_delay=seconds,reason=f'ضبط بواسطة {i.user}')
        await i.response.send_message(f'تم ضبط تم ضبط مهلة الكتابة إلى {seconds} ثانية.',ephemeral=True)

    async def set_channel_lock(i: discord.Interaction, locked: bool):
        if not isinstance(i.channel,discord.TextChannel): return await deny(i,'استخدم الأمر داخل روم كتابي.')
        ow=i.channel.overwrites_for(i.guild.default_role)
        ow.send_messages=not locked
        await i.channel.set_permissions(i.guild.default_role,overwrite=ow,reason=f'إعداد بواسطة {i.user}')
        await i.response.send_message('تم قفل الروم.' if locked else 'تم فتح الروم.',ephemeral=True)

    @bot.tree.command(name='قفل_الروم', description='قفل الروم الحالي أمام الأعضاء')
    @app_commands.checks.has_permissions(manage_channels=True)
    async def lock(i: discord.Interaction): await set_channel_lock(i,True)

    @bot.tree.command(name='فتح_الروم', description='فتح الروم الحالي')
    @app_commands.checks.has_permissions(manage_channels=True)
    async def unlock(i: discord.Interaction): await set_channel_lock(i,False)

    @bot.tree.command(name='اعلان', description='نشر إعلان في روم تختاره')
    @app_commands.checks.has_permissions(manage_messages=True)
    async def announce(i: discord.Interaction, channel: discord.TextChannel, title: str, message: str):
        e=discord.Embed(title=title,description=message,color=DARK,timestamp=discord.utils.utcnow())
        e.set_footer(text='NEXO SYSTEM')
        await channel.send(embed=e)
        await i.response.send_message(f'تم نشر الإعلان في {channel.mention}.',ephemeral=True)

    @bot.tree.command(name='ارسال_رسالة', description='إرسال نص من البوت في روم تختاره')
    @app_commands.checks.has_permissions(manage_messages=True)
    async def say(i: discord.Interaction, channel: discord.TextChannel, message: str):
        await channel.send(message[:1900],allowed_mentions=discord.AllowedMentions.none())
        await i.response.send_message('تم الإرسال.',ephemeral=True)

    @bot.tree.command(name='تغيير_اللقب', description='تغيير لقب عضو')
    @app_commands.checks.has_permissions(manage_nicknames=True)
    async def nickname(i: discord.Interaction, member: discord.Member, nickname: str=''):
        await member.edit(nick=nickname or None,reason=f'تعديل بواسطة {i.user}')
        await i.response.send_message(f'تم تحديث لقب {member.mention}.',ephemeral=True)

    @bot.tree.command(name='اعطاء_رتبة', description='إعطاء رتبة لعضو')
    @app_commands.checks.has_permissions(manage_roles=True)
    async def role_add(i: discord.Interaction, member: discord.Member, role: discord.Role):
        if role >= i.guild.me.top_role: return await deny(i,'رتبة البوت يجب أن تكون أعلى من الرتبة المطلوبة.')
        await member.add_roles(role,reason=f'بواسطة {i.user}')
        await i.response.send_message(f'تم إعطاء {role.mention} إلى {member.mention}.',ephemeral=True)

    @bot.tree.command(name='سحب_رتبة', description='سحب رتبة من عضو')
    @app_commands.checks.has_permissions(manage_roles=True)
    async def role_remove(i: discord.Interaction, member: discord.Member, role: discord.Role):
        if role >= i.guild.me.top_role: return await deny(i,'رتبة البوت يجب أن تكون أعلى من الرتبة المطلوبة.')
        await member.remove_roles(role,reason=f'بواسطة {i.user}')
        await i.response.send_message(f'تم سحب {role.mention} من {member.mention}.',ephemeral=True)

    @bot.tree.command(name='تعديل_النقاط', description='إضافة أو خصم نقاط من سجل الطاقم')
    @app_commands.checks.has_permissions(manage_guild=True)
    async def points_add(i: discord.Interaction, member: discord.Member, amount: int, reason: str):
        pts=adjust_staff_points(str(i.guild.id),str(member.id),amount,reason,str(i.user.id))
        await log(i.guild,'points','تعديل نقاط',f'{member.mention}\nالتغيير: {amount:+}\nالرصيد: {pts}\nالسبب: {reason}')
        await i.response.send_message(f'تم تحديث نقاط {member.mention}. الرصيد: **{pts}**',ephemeral=True)

    @bot.tree.command(name='عرض_النقاط', description='عرض نقاط عضو')
    async def points_view(i: discord.Interaction, member: discord.Member=None):
        member=member or i.user
        with _connect() as c:
            row=c.execute('SELECT points,warnings_count,tickets_handled FROM staff_records WHERE guild_id=? AND user_id=?',(str(i.guild.id),str(member.id))).fetchone()
        pts=int(row['points']) if row else 0
        warns=int(row['warnings_count']) if row else 0
        tickets=int(row['tickets_handled']) if row else 0
        await i.response.send_message(f'**سجل {member.mention}**\nالنقاط: `{pts}`\nالتحذيرات: `{warns}`\nالتذاكر: `{tickets}`',ephemeral=True)

    @bot.tree.command(name='بلاغ', description='إرسال بلاغ للإدارة عن عضو')
    async def report(i: discord.Interaction, target: discord.Member, details: str):
        with _connect() as c:
            cur=c.execute("INSERT INTO reports_log (guild_id,reporter_id,target_id,description,status) VALUES (?,?,?,?,'open')",(str(i.guild.id),str(i.user.id),str(target.id),details))
            rid=cur.lastrowid
        await log(i.guild,'reports',f'بلاغ جديد #{rid}',f'المبلّغ: {i.user.mention}\nالمبلّغ عليه: {target.mention}\nالتفاصيل: {details}')
        await i.response.send_message(f'تم تسجيل بلاغك برقم **#{rid}**.',ephemeral=True)

    @bot.tree.command(name='معلومات_عضو', description='عرض معلومات عضو')
    async def userinfo(i: discord.Interaction, member: discord.Member=None):
        member=member or i.user
        e=discord.Embed(title=f'معلومات العضو: {member}',color=DARK)
        e.set_thumbnail(url=member.display_avatar.url)
        e.add_field(name='المعرف',value=str(member.id),inline=True)
        e.add_field(name='تاريخ الانضمام',value=discord.utils.format_dt(member.joined_at,style='D') if member.joined_at else 'غير معروف',inline=True)
        e.add_field(name='تاريخ إنشاء الحساب',value=discord.utils.format_dt(member.created_at,style='D'),inline=True)
        e.add_field(name='أعلى رتبة',value=member.top_role.mention,inline=True)
        await i.response.send_message(embed=e,ephemeral=True)

    @bot.tree.command(name='معلومات_السيرفر', description='عرض معلومات السيرفر')
    async def serverinfo(i: discord.Interaction):
        g=i.guild
        e=discord.Embed(title=g.name,color=DARK)
        if g.icon: e.set_thumbnail(url=g.icon.url)
        e.add_field(name='المعرف',value=str(g.id))
        e.add_field(name='الأعضاء',value=str(g.member_count or 0))
        e.add_field(name='الرومات',value=str(len(g.channels)))
        e.add_field(name='الرتب',value=str(len(g.roles)))
        e.add_field(name='المالك',value=f'<@{g.owner_id}>')
        await i.response.send_message(embed=e,ephemeral=True)

    @bot.tree.command(name='الصورة_الشخصية', description='عرض صورة عضو')
    async def avatar(i: discord.Interaction, member: discord.Member=None):
        member=member or i.user
        e=discord.Embed(title=f'الصورة الشخصية — {member}',color=DARK)
        e.set_image(url=member.display_avatar.url)
        await i.response.send_message(embed=e,ephemeral=True)

    @bot.tree.command(name='تصويت', description='إنشاء تصويت بخيارين')
    @app_commands.checks.has_permissions(manage_messages=True)
    async def poll(i: discord.Interaction, question: str, option_a: str, option_b: str):
        e=discord.Embed(title='تصويت',description=f'**{question}**\n\n👍 {option_a}\n👎 {option_b}',color=DARK)
        msg=await i.channel.send(embed=e)
        await msg.add_reaction('👍'); await msg.add_reaction('👎')
        await i.response.send_message(f'تم إنشاء التصويت: {msg.jump_url}',ephemeral=True)

    @bot.tree.command(name='تغيير_البادئة', description='تغيير بادئة أوامر البوت لهذا السيرفر')
    @app_commands.checks.has_permissions(manage_guild=True)
    async def set_prefix(i: discord.Interaction, prefix: str):
        cfg=cfg_for(i.guild); cfg['prefix']=prefix
        save_guild_config(str(i.guild.id),cfg,i.guild.name)
        await i.response.send_message(f'تم تغيير البادئة إلى `{prefix}`.',ephemeral=True)

    @bot.tree.command(name='لغة_البوت', description='تحديد لغة النظام لهذا السيرفر')
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.choices(language=[app_commands.Choice(name='العربية',value='ar'),app_commands.Choice(name='English',value='en')])
    async def set_language(i: discord.Interaction, language: app_commands.Choice[str]):
        cfg=cfg_for(i.guild); cfg['language']=language.value
        save_guild_config(str(i.guild.id),cfg,i.guild.name)
        await i.response.send_message(f'تم ضبط اللغة إلى {language.name}.',ephemeral=True)

    @bot.tree.command(name='تحديد_روم_السجلات', description='تحديد روم السجلات لقسم معين')
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.choices(category=[app_commands.Choice(name=x,value=x) for x in ['general','members','messages','roles','penalties','tickets','applications','promotions','points','admin','security','events','channels','reports']])
    async def set_log_channel(i: discord.Interaction, category: app_commands.Choice[str], channel: discord.TextChannel):
        cfg=cfg_for(i.guild); cfg.setdefault('logs',{})[category.value]=str(channel.id)
        save_guild_config(str(i.guild.id),cfg,i.guild.name)
        await i.response.send_message(f'تم ربط سجل **{category.name}** بالروم {channel.mention}.',ephemeral=True)

    @bot.tree.command(name='تحديد_رتب_الطاقم', description='تحديد رتب الإدارة والإشراف والمساعدة')
    @app_commands.checks.has_permissions(manage_guild=True)
    async def set_staff_roles(i: discord.Interaction, admin: discord.Role=None, moderator: discord.Role=None, helper: discord.Role=None):
        cfg=cfg_for(i.guild); cfg.setdefault('roles',{})
        for key,val in [('admin',admin),('moderator',moderator),('helper',helper)]:
            if val: cfg['roles'][key]=str(val.id)
        save_guild_config(str(i.guild.id),cfg,i.guild.name)
        await i.response.send_message('تم حفظ رتب النظام لهذا السيرفر.',ephemeral=True)

    @bot.tree.command(name='نسخة_احتياطية', description='حفظ لقطة من بنية السيرفر في قاعدة البيانات')
    @app_commands.checks.has_permissions(administrator=True)
    async def snapshot(i: discord.Interaction):
        g=i.guild
        roles=[{'id':str(r.id),'name':r.name,'permissions':r.permissions.value} for r in g.roles]
        chans=[{'id':str(c.id),'name':c.name,'type':str(c.type)} for c in g.channels]
        sid=create_time_machine_snapshot(str(g.id),g.name,roles,chans,'manual')
        await i.response.send_message(f'تم حفظ اللقطة رقم **#{sid}**.',ephemeral=True)

    @bot.tree.command(name='اضافة_ملاحظة', description='إضافة ملاحظة إدارية خاصة بعضو')
    @app_commands.checks.has_permissions(manage_guild=True)
    async def note_add(i: discord.Interaction, member: discord.Member, note: str):
        with _connect() as c:
            c.execute('INSERT INTO member_notes (guild_id,user_id,author_id,note) VALUES (?,?,?,?)',(str(i.guild.id),str(member.id),str(i.user.id),note))
        await i.response.send_message(f'تم حفظ ملاحظة إدارية على {member.mention}.',ephemeral=True)

    @bot.tree.command(name='سجل_الملاحظات', description='عرض الملاحظات الإدارية لعضو')
    @app_commands.checks.has_permissions(manage_guild=True)
    async def note_list(i: discord.Interaction, member: discord.Member):
        with _connect() as c:
            rows=c.execute('SELECT note,author_id,created_at FROM member_notes WHERE guild_id=? AND user_id=? ORDER BY id DESC LIMIT 10',(str(i.guild.id),str(member.id))).fetchall()
        if not rows: return await deny(i,'لا توجد ملاحظات لهذا العضو.')
        body='\n'.join(f'• {r["note"]} — <@{r["author_id"]}>' for r in rows)
        await i.response.send_message(body[:1900],ephemeral=True)

    @bot.tree.command(name='لوحة_التذاكر', description='نشر لوحة إنشاء التذاكر')
    @app_commands.checks.has_permissions(manage_guild=True)
    async def ticket_panel(i: discord.Interaction, channel: discord.TextChannel, title: str='الدعم الفني', description: str='اضغط الزر لفتح تذكرة جديدة.'):
        view=discord.ui.View(timeout=None)
        button=discord.ui.Button(label='فتح تذكرة',style=discord.ButtonStyle.primary,custom_id='nexo_open_ticket_panel')
        async def callback(btn_inter: discord.Interaction):
            if not btn_inter.guild: return
            category=None
            cfg=cfg_for(btn_inter.guild)
            tid_cfg=(cfg.get('ticket_types') or [{}])[0]
            cid=str(tid_cfg.get('category_id') or '')
            if cid.isdigit():
                candidate=btn_inter.guild.get_channel(int(cid))
                if isinstance(candidate,discord.CategoryChannel): category=candidate
            ow={btn_inter.guild.default_role:discord.PermissionOverwrite(view_channel=False),btn_inter.user:discord.PermissionOverwrite(view_channel=True,send_messages=True,read_message_history=True)}
            for role_id in tid_cfg.get('staff_role_ids',[]):
                if str(role_id).isdigit():
                    staff_role=btn_inter.guild.get_role(int(role_id))
                    if staff_role: ow[staff_role]=discord.PermissionOverwrite(view_channel=True,send_messages=True,read_message_history=True)
            me=btn_inter.guild.me
            if me: ow[me]=discord.PermissionOverwrite(view_channel=True,send_messages=True,manage_channels=True,read_message_history=True)
            ch=await btn_inter.guild.create_text_channel(f'ticket-{btn_inter.user.name[:15]}',category=category,overwrites=ow)
            with _connect() as c:
                cur=c.execute("INSERT INTO tickets_log (guild_id,ticket_type_name,channel_id,opener_id,status) VALUES (?,?,?,?,'open')",(str(btn_inter.guild.id),'دعم',str(ch.id),str(btn_inter.user.id)))
                ticket_id=cur.lastrowid
            from nexo_bot import TicketControlView
            staff_roles = [btn_inter.guild.get_role(int(rid)) for rid in tid_cfg.get('staff_role_ids', []) if str(rid).isdigit()]
            staff_roles = [r for r in staff_roles if r is not None]
            staff_ping = ' '.join(r.mention for r in staff_roles) or 'تنبيه: لم يتم تحديد رتب طاقم التذاكر من /setup.'
            await ch.send(
                f'{btn_inter.user.mention}\n{staff_ping}\n{tid_cfg.get("welcome_message","مرحباً بك في تذكرتك.")}\nرقم التذكرة: #{ticket_id}',
                view=TicketControlView(str(btn_inter.guild.id), int(ticket_id)),
                allowed_mentions=discord.AllowedMentions(users=True, roles=True, everyone=False),
            )
            await btn_inter.response.send_message(f'تم فتح تذكرتك: {ch.mention}',ephemeral=True)
        button.callback=callback; view.add_item(button)
        await channel.send(embed=discord.Embed(title=title,description=description,color=DARK),view=view)
        await i.response.send_message(f'تم نشر لوحة التذاكر في {channel.mention}.',ephemeral=True)


    @bot.tree.command(name='ضبط_الترحيب', description='تفعيل الترحيب وتحديد رومه ونص الرسالة')
    @app_commands.checks.has_permissions(manage_guild=True)
    async def set_welcome(i: discord.Interaction, channel: discord.TextChannel, message: str):
        cfg=cfg_for(i.guild); comm=cfg.setdefault('community',{})
        comm['welcome_enabled']=True; comm['welcome_channel_id']=str(channel.id); comm['welcome_message']=message[:1000]
        save_guild_config(str(i.guild.id),cfg,i.guild.name)
        await i.response.send_message(f'تم تفعيل الترحيب في {channel.mention}. استخدم {{user}} و{{guild}} و{{count}} داخل الرسالة.',ephemeral=True)

    @bot.tree.command(name='ايقاف_الترحيب', description='إيقاف رسائل الترحيب')
    @app_commands.checks.has_permissions(manage_guild=True)
    async def welcome_off(i: discord.Interaction):
        cfg=cfg_for(i.guild); cfg.setdefault('community',{})['welcome_enabled']=False
        save_guild_config(str(i.guild.id),cfg,i.guild.name)
        await i.response.send_message('تم إيقاف الترحيب.',ephemeral=True)

    @bot.tree.command(name='تفعيل_الحماية', description='تشغيل أو إيقاف ميزة حماية محددة')
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.choices(feature=[app_commands.Choice(name='الحماية العامة',value='enabled'),app_commands.Choice(name='مكافحة السبام',value='anti_spam'),app_commands.Choice(name='منع المنشن الجماعي',value='anti_mass_mention'),app_commands.Choice(name='مكافحة الحسابات الحديثة',value='anti_suspicious_accounts'),app_commands.Choice(name='مكافحة الروابط المحظورة',value='anti_suspicious_links')])
    async def security_toggle(i: discord.Interaction, feature: app_commands.Choice[str], enabled: bool):
        cfg=cfg_for(i.guild); cfg.setdefault('security',{})[feature.value]=enabled
        save_guild_config(str(i.guild.id),cfg,i.guild.name)
        await i.response.send_message(f'تم {"تفعيل" if enabled else "إيقاف"} إعداد الحماية **{feature.name}**.',ephemeral=True)

    @bot.tree.command(name='قفل_الطوارئ', description='تفعيل قفل الطوارئ ومنع الأعضاء من إرسال الرسائل')
    @app_commands.checks.has_permissions(administrator=True)
    async def emergency_lock(i: discord.Interaction, reason: str='إجراء احترازي'):
        cfg=cfg_for(i.guild); cfg.setdefault('security',{}).setdefault('emergency_lock',{}).update({'active':True,'reason':reason,'locked_by':str(i.user.id),'started_at':discord.utils.utcnow().isoformat()})
        save_guild_config(str(i.guild.id),cfg,i.guild.name)
        await i.response.send_message(f'تم تفعيل قفل الطوارئ. السبب: {reason}',ephemeral=True)

    @bot.tree.command(name='إلغاء_قفل_الطوارئ', description='إلغاء قفل الطوارئ')
    @app_commands.checks.has_permissions(administrator=True)
    async def emergency_unlock(i: discord.Interaction):
        cfg=cfg_for(i.guild); cfg.setdefault('security',{}).setdefault('emergency_lock',{}).update({'active':False,'unlocked_by':str(i.user.id)})
        save_guild_config(str(i.guild.id),cfg,i.guild.name)
        await i.response.send_message('تم إلغاء قفل الطوارئ.',ephemeral=True)

    @bot.tree.command(name='إضافة_فلتر', description='إضافة كلمة أو نطاق إلى قائمة الحظر')
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.choices(kind=[app_commands.Choice(name='كلمة محظورة',value='banned_words'),app_commands.Choice(name='نطاق محظور',value='banned_domains')])
    async def filter_add(i: discord.Interaction, kind: app_commands.Choice[str], value: str):
        cfg=cfg_for(i.guild); arr=cfg.setdefault('security',{}).setdefault(kind.value,[])
        if value.lower() not in [str(x).lower() for x in arr]: arr.append(value.lower())
        save_guild_config(str(i.guild.id),cfg,i.guild.name)
        await i.response.send_message(f'تمت إضافة `{value}` إلى قائمة الحظر.',ephemeral=True)

    @bot.tree.command(name='حذف_فلتر', description='إزالة كلمة أو نطاق من قائمة الحظر')
    @app_commands.checks.has_permissions(manage_guild=True)
    @app_commands.choices(kind=[app_commands.Choice(name='كلمة محظورة',value='banned_words'),app_commands.Choice(name='نطاق محظور',value='banned_domains')])
    async def filter_remove(i: discord.Interaction, kind: app_commands.Choice[str], value: str):
        cfg=cfg_for(i.guild); arr=cfg.setdefault('security',{}).setdefault(kind.value,[])
        cfg['security'][kind.value]=[x for x in arr if str(x).lower()!=value.lower()]
        save_guild_config(str(i.guild.id),cfg,i.guild.name)
        await i.response.send_message(f'تمت إزالة `{value}` من قائمة الحظر إن كانت موجودة.',ephemeral=True)

    @bot.tree.command(name='إنشاء_تقديم', description='إنشاء نموذج تقديم بخمسة أسئلة كحد أقصى')
    @app_commands.checks.has_permissions(manage_guild=True)
    async def application_create(i: discord.Interaction, title: str, question1: str, question2: str=None, question3: str=None, question4: str=None, question5: str=None):
        questions=[{'text':q,'required':True} for q in [question1,question2,question3,question4,question5] if q]
        cfg=cfg_for(i.guild); apps=cfg.setdefault('applications',[])
        app_id=f'app_{int(discord.utils.utcnow().timestamp())}'
        apps.append({'id':app_id,'title':title[:90],'description':'نموذج تقديم عبر NEXO SYSTEM','button_label':'بدء التقديم','questions':questions,'enabled':True})
        save_guild_config(str(i.guild.id),cfg,i.guild.name)
        await i.response.send_message(f'تم إنشاء النموذج **{title}**. المعرف: `{app_id}` وعدد الأسئلة: {len(questions)}. استخدم `.نشر_تقديم {app_id}` لنشره.',ephemeral=True)

    @bot.tree.command(name='قائمة_التقديمات', description='عرض نماذج التقديم المحفوظة')
    @app_commands.checks.has_permissions(manage_guild=True)
    async def application_list(i: discord.Interaction):
        apps=cfg_for(i.guild).get('applications',[])
        if not apps: return await deny(i,'لا توجد نماذج تقديم محفوظة.')
        body='\n'.join(f'• **{a.get("title","تقديم")}** — `{a.get("id")}` — {len(a.get("questions",[]))} سؤال' for a in apps)
        await i.response.send_message(body[:1900],ephemeral=True)

    @bot.tree.command(name='إعدادات_المستويات', description='ضبط نقاط الخبرة وفترة التهدئة')
    @app_commands.checks.has_permissions(manage_guild=True)
    async def level_settings(i: discord.Interaction, xp_per_message: app_commands.Range[int,1,100], cooldown_seconds: app_commands.Range[int,5,3600], enabled: bool=True):
        cfg=cfg_for(i.guild); comm=cfg.setdefault('community',{})
        comm.update({'xp_per_message':xp_per_message,'xp_cooldown_seconds':cooldown_seconds,'levels_enabled':enabled})
        save_guild_config(str(i.guild.id),cfg,i.guild.name)
        await i.response.send_message(f'تم حفظ إعدادات المستويات: {xp_per_message} XP كل {cooldown_seconds} ثانية. الحالة: {"مفعلة" if enabled else "متوقفة"}.',ephemeral=True)

    @bot.tree.command(name='إنشاء_فعالية', description='إنشاء فعالية وإعلانها في روم')
    @app_commands.checks.has_permissions(manage_guild=True)
    async def event_create(i: discord.Interaction, channel: discord.TextChannel, title: str, details: str, start_time: str='يحدد لاحقاً'):
        cfg=cfg_for(i.guild); events=cfg.setdefault('events',[])
        event_id=f'evt_{int(discord.utils.utcnow().timestamp())}'
        events.append({'id':event_id,'title':title,'details':details,'start_time':start_time,'created_by':str(i.user.id),'status':'open','participants':[]})
        save_guild_config(str(i.guild.id),cfg,i.guild.name)
        embed=discord.Embed(title=title,description=details,color=DARK)
        embed.add_field(name='الموعد',value=start_time)
        embed.set_footer(text=f'NEXO EVENT • {event_id}')
        msg=await channel.send(embed=embed)
        await msg.add_reaction('✅')
        await i.response.send_message(f'تم إنشاء الفعالية ونشرها: {msg.jump_url}',ephemeral=True)

    @bot.tree.command(name='قائمة_الفعاليات', description='عرض الفعاليات المحفوظة')
    async def event_list(i: discord.Interaction):
        events=cfg_for(i.guild).get('events',[])
        if not events: return await deny(i,'لا توجد فعاليات محفوظة.')
        body='\n'.join(f'• **{e.get("title")}** — {e.get("status")} — `{e.get("id")}`' for e in events[-15:])
        await i.response.send_message(body[:1900],ephemeral=True)

    @bot.tree.command(name='مستوى_عضو', description='عرض مستوى وخبرة عضو')
    async def member_level(i: discord.Interaction, member: discord.Member=None):
        member=member or i.user
        with _connect() as c:
            row=c.execute('SELECT xp,level FROM member_levels WHERE guild_id=? AND user_id=?',(str(i.guild.id),str(member.id))).fetchone()
        xp=int(row['xp']) if row else 0; level=int(row['level']) if row else 1
        await i.response.send_message(f'مستوى {member.mention}: **{level}**\nالخبرة: **{xp} XP**',ephemeral=True)

    @bot.tree.command(name='حالة_البوت', description='عرض حالة إعدادات NEXO في السيرفر')
    async def nexo_status(i: discord.Interaction):
        cfg=cfg_for(i.guild)
        e=discord.Embed(title='NEXO SYSTEM | حالة النظام',color=DARK)
        e.add_field(name='البادئة',value=f'`{cfg.get("prefix", ".")}`')
        e.add_field(name='اللغة',value=cfg.get('language','ar'))
        e.add_field(name='رتبة الإدارة',value=f'<@&{cfg.get("roles",{}).get("admin")}> ' if cfg.get('roles',{}).get('admin') else 'غير محددة')
        e.add_field(name='روم السجلات',value=f'<#{cfg.get("channels",{}).get("logs")}> ' if cfg.get('channels',{}).get('logs') else 'غير محدد')
        e.add_field(name='الحماية',value='مفعلة' if cfg.get('security',{}).get('enabled',True) else 'معطلة')
        await i.response.send_message(embed=e,ephemeral=True)

    @bot.tree.command(name='قائمة_الأوامر', description='عرض أوامر NEXO SYSTEM المتاحة')
    async def commands_list(i: discord.Interaction):
        names=sorted(c.name for c in bot.tree.get_commands())
        await i.response.send_message('**أوامر NEXO SYSTEM**\n'+' • '.join(f'`/{n}`' for n in names),ephemeral=True)

    # ==================== STAFF POINTS & AUTO PROMOTIONS ====================
    @bot.tree.command(name='ضبط_نقاط_الترقية', description='تحديد نقاط كل إجراء إداري أو تذكرة')
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.choices(event=[
        app_commands.Choice(name='استلام تذكرة', value='ticket_claim'),
        app_commands.Choice(name='إغلاق تذكرة', value='ticket_close'),
        app_commands.Choice(name='تحذير', value='warn'),
        app_commands.Choice(name='تايم أوت', value='timeout'),
        app_commands.Choice(name='باند', value='ban'),
        app_commands.Choice(name='طرد', value='kick'),
        app_commands.Choice(name='استضافة فعالية', value='event_host'),
        app_commands.Choice(name='الفوز بفعالية', value='event_win'),
        app_commands.Choice(name='المشاركة بفعالية', value='event_participation'),
        app_commands.Choice(name='مكافأة يدوية', value='manual_bonus'),
        app_commands.Choice(name='مخالفة إدارية (خصم)', value='violation_penalty'),
    ])
    async def promotion_points_set(i: discord.Interaction, event: app_commands.Choice[str], points: app_commands.Range[int, -100, 100]):
        cfg=cfg_for(i.guild); promo=cfg.setdefault('promotions',{})
        promo.setdefault('point_awards',{})[event.value]=int(points)
        save_guild_config(str(i.guild.id),cfg,i.guild.name)
        await i.response.send_message(f'تم ضبط **{event.name}** على `{points:+}` نقطة.',ephemeral=True)

    @bot.tree.command(name='اضافة_رتبة_ترقية', description='إضافة رتبة إلى مسار الترقيات وتحديد نقاطها')
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.choices(tier=[
        app_commands.Choice(name='الإدارة الصغرى',value='junior'),
        app_commands.Choice(name='الإدارة الوسطى',value='middle'),
        app_commands.Choice(name='الإدارة العليا',value='senior'),
    ])
    async def promotion_rank_add(i: discord.Interaction, tier: app_commands.Choice[str], role: discord.Role, required_points: app_commands.Range[int,0,100000], min_days: app_commands.Range[int,0,365]=0, reset_points: bool=False):
        if role >= i.guild.me.top_role:
            return await deny(i,'يجب أن تكون رتبة البوت أعلى من الرتبة التي تضيفها.')
        cfg=cfg_for(i.guild); promo=cfg.setdefault('promotions',{}); paths=promo.setdefault('rank_paths',{'junior':[],'middle':[],'senior':[]})
        for key in ('junior','middle','senior'):
            paths[key]=[r for r in paths.get(key,[]) if str(r.get('role_id'))!=str(role.id)]
        paths.setdefault(tier.value,[]).append({'role_id':str(role.id),'name':role.name,'required_points':int(required_points),'min_days':int(min_days),'reset_points':bool(reset_points)})
        save_guild_config(str(i.guild.id),cfg,i.guild.name)
        await i.response.send_message(f'تمت إضافة {role.mention} إلى مسار **{tier.name}**.\nالنقاط المطلوبة: **{required_points}**\nأقل مدة بالرتبة السابقة: **{min_days} يوم**\nتصفير النقاط بعد الترقية: **{"نعم" if reset_points else "لا"}**',ephemeral=True)

    @bot.tree.command(name='حذف_رتبة_ترقية', description='حذف رتبة من مسار الترقيات')
    @app_commands.checks.has_permissions(administrator=True)
    async def promotion_rank_remove(i: discord.Interaction, role: discord.Role):
        cfg=cfg_for(i.guild); paths=cfg.setdefault('promotions',{}).setdefault('rank_paths',{})
        removed=0
        for key in ('junior','middle','senior'):
            old=paths.get(key,[]); paths[key]=[r for r in old if str(r.get('role_id'))!=str(role.id)]; removed += len(old)-len(paths[key])
        save_guild_config(str(i.guild.id),cfg,i.guild.name)
        await i.response.send_message('تم حذف الرتبة من مسار الترقيات.' if removed else 'هذه الرتبة غير موجودة في المسار.',ephemeral=True)

    @bot.tree.command(name='الترقية_التلقائية', description='تشغيل أو إيقاف الترقيات التلقائية')
    @app_commands.checks.has_permissions(administrator=True)
    async def promotion_auto(i: discord.Interaction, enabled: bool, remove_previous_rank_roles: bool=True):
        cfg=cfg_for(i.guild); promo=cfg.setdefault('promotions',{})
        promo['auto_enabled']=enabled; promo['remove_previous_rank_roles']=remove_previous_rank_roles
        save_guild_config(str(i.guild.id),cfg,i.guild.name)
        await i.response.send_message(f'الترقيات التلقائية: **{"مفعلة" if enabled else "متوقفة"}**. سحب الرتب السابقة عند الترقية: **{"نعم" if remove_previous_rank_roles else "لا"}**.',ephemeral=True)

    @bot.tree.command(name='مسارات_الترقية', description='عرض رتب الصغرى والوسطى والعليا ونقاطها')
    async def promotion_rank_list(i: discord.Interaction):
        cfg=cfg_for(i.guild); promo=cfg.get('promotions',{}); paths=promo.get('rank_paths',{})
        labels={'junior':'الإدارة الصغرى','middle':'الإدارة الوسطى','senior':'الإدارة العليا'}
        e=discord.Embed(title='مسار الترقيات — NEXO SYSTEM',color=DARK)
        for key in ('junior','middle','senior'):
            rows=paths.get(key,[])
            value='\n'.join(f'<@&{r.get("role_id")}> — **{r.get("required_points",0)} نقطة**'+(f' — {r.get("min_days")} يوم' if r.get('min_days') else '') for r in rows) or 'لم تتم إضافة رتب بعد.'
            e.add_field(name=labels[key],value=value[:1000],inline=False)
        e.set_footer(text='الترقيات التلقائية: مفعلة' if promo.get('auto_enabled') else 'الترقيات التلقائية: متوقفة')
        await i.response.send_message(embed=e,ephemeral=True)

    @bot.tree.command(name='فحص_الترقية', description='فحص نقاط عضو وتنفيذ ترقيته إذا استوفى الشروط')
    @app_commands.checks.has_permissions(manage_guild=True)
    async def promotion_check(i: discord.Interaction, member: discord.Member):
        from promotion_service import evaluate_promotion
        result=await evaluate_promotion(i.guild,member,str(i.user.id))
        if result:
            await i.response.send_message(f'تمت ترقية {member.mention} إلى **{result}**.',ephemeral=True)
        else:
            await i.response.send_message('لم تتم الترقية. تحقق من تفعيل النظام، ومسار الرتب، والنقاط المطلوبة، وصلاحيات البوت.',ephemeral=True)

    @bot.tree.command(name='تعديل_نقاط_موظف', description='إضافة أو خصم نقاط لموظف مع فحص الترقية')
    @app_commands.checks.has_permissions(manage_guild=True)
    async def promotion_points_adjust(i: discord.Interaction, member: discord.Member, points: app_commands.Range[int,-10000,10000], reason: str):
        total=adjust_staff_points(str(i.guild.id),str(member.id),points,reason,str(i.user.id))
        from promotion_service import evaluate_promotion
        promoted=await evaluate_promotion(i.guild,member,str(i.user.id))
        await log(i.guild,'points','تعديل نقاط الطاقم',f'{member.mention}\nالتغيير: `{points:+}`\nالرصيد: `{total}`\nالسبب: {reason}')
        msg=f'تم تحديث نقاط {member.mention}. الرصيد الحالي: **{total}**.'
        if promoted: msg+=f'\nتمت ترقيته تلقائياً إلى **{promoted}**.'
        await i.response.send_message(msg,ephemeral=True)

    @bot.tree.command(name='ملف_الموظف', description='عرض سجل نقاط وترقيات موظف')
    async def promotion_profile(i: discord.Interaction, member: discord.Member=None):
        member=member or i.user
        with _connect() as c:
            row=c.execute('SELECT points,tickets_handled,warnings_count FROM staff_records WHERE guild_id=? AND user_id=?',(str(i.guild.id),str(member.id))).fetchone()
            history=c.execute('SELECT delta,reason,created_at FROM point_history WHERE guild_id=? AND user_id=? ORDER BY id DESC LIMIT 8',(str(i.guild.id),str(member.id))).fetchall()
            promotions=c.execute("SELECT action,details,created_at FROM audit_logs WHERE guild_id=? AND category='promotions' AND action=? ORDER BY id DESC LIMIT 5",(str(i.guild.id),f'promoted:{member.id}')).fetchall()
        points=int(row['points']) if row else 0
        body='\n'.join(f'• `{r["delta"]:+}` — {r["reason"]} ({r["created_at"]})' for r in history) or 'لا يوجد سجل نقاط بعد.'
        promo_body='\n'.join(f'• {r["details"]} ({r["created_at"]})' for r in promotions) or 'لا توجد ترقيات مسجلة.'
        e=discord.Embed(title=f'السجل الوظيفي — {member}',color=DARK)
        e.add_field(name='الرصيد الحالي',value=f'**{points} نقطة**')
        e.add_field(name='سجل النقاط الأخير',value=body[:1000],inline=False)
        e.add_field(name='سجل الترقيات',value=promo_body[:1000],inline=False)
        await i.response.send_message(embed=e,ephemeral=True)

    @bot.tree.command(name='قائمة_نقاط_الترقية', description='عرض نقاط كل عملية إدارية وتذاكر')
    async def promotion_points_list(i: discord.Interaction):
        from promotion_service import DEFAULT_AWARDS
        cfg=cfg_for(i.guild); awards={**DEFAULT_AWARDS,**cfg.get('promotions',{}).get('point_awards',{})}
        labels={'ticket_claim':'استلام تذكرة','ticket_close':'إغلاق تذكرة','warn':'تحذير','timeout':'تايم أوت','ban':'باند','kick':'طرد','event_host':'استضافة فعالية','event_win':'فوز بفعالية','event_participation':'مشاركة بفعالية','manual_bonus':'مكافأة يدوية','violation_penalty':'مخالفة إدارية'}
        body='\n'.join(f'• **{labels.get(k,k)}:** `{v:+}` نقطة' for k,v in awards.items())
        await i.response.send_message(embed=discord.Embed(title='جدول احتساب النقاط',description=body[:3900],color=DARK),ephemeral=True)

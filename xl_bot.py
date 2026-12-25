from __future__ import annotations
import os, sqlite3, json, datetime, random, asyncio, re
from contextlib import contextmanager
from pathlib import Path
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands, tasks
from dotenv import load_dotenv

load_dotenv()
TOKEN = os.getenv('DISCORD_TOKEN', '').strip()
DB_PATH = os.getenv('XL_DATABASE_PATH', 'xl_data.sqlite3')
ROLE_LOG_CHANNEL_ID = 1583896717315805306
PRISON_ROLE_ID = 1583896466496159814
LEVEL_CHANNEL_ID = 1583896581692981370
BOT_OWNER_ID = 391638472022163456
AFK_VOICE_STATUS = 'الي يطرد البوت ببنده'
ROLE_MANAGER_ROLE_ID = 1583896324573757694
DARK = 0x5865F2

intents = discord.Intents.default()
intents.members = True
intents.message_content = True
intents.guilds = True
bot = commands.Bot(command_prefix='!', intents=intents, help_command=None)


@contextmanager
def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def init_db():
    with db() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS role_cases (
          guild_id TEXT NOT NULL, user_id TEXT NOT NULL, case_type TEXT NOT NULL,
          roles_json TEXT NOT NULL, expires_at TEXT, actor_id TEXT, log_message_id TEXT,
          PRIMARY KEY(guild_id,user_id,case_type));
        CREATE TABLE IF NOT EXISTS levels (
          guild_id TEXT NOT NULL, user_id TEXT NOT NULL, xp INTEGER NOT NULL DEFAULT 0,
          level INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(guild_id,user_id));
        CREATE TABLE IF NOT EXISTS shortcuts (
          guild_id TEXT NOT NULL, alias TEXT NOT NULL, action TEXT NOT NULL,
          PRIMARY KEY(guild_id,alias));
        CREATE TABLE IF NOT EXISTS account_name_settings (
          guild_id TEXT PRIMARY KEY, channel_id TEXT, role_id TEXT);
        CREATE TABLE IF NOT EXISTS afk_voice_settings (
          guild_id TEXT PRIMARY KEY, channel_id TEXT NOT NULL, owner_id TEXT NOT NULL);
        ''')


def hierarchy_error(actor: discord.Member, target: discord.Member) -> Optional[str]:
    if actor.id == target.id:
        return 'لا يمكنك تنفيذ هذا الإجراء على نفسك.'
    if actor.guild.owner_id != actor.id and target.top_role >= actor.top_role:
        return 'ما تقدر تنفذ هذا الإجراء؛ رتبة العضو أعلى منك أو مساوية لرتبتك.'
    if target.guild.owner_id == target.id:
        return 'لا يمكن تنفيذ هذا الإجراء على مالك السيرفر.'
    me = target.guild.me
    if me is None or target.top_role >= me.top_role:
        return 'رتبة البوت يجب أن تكون أعلى من جميع رتب العضو حتى يتمكن من تنفيذ الإجراء.'
    return None


def restorable_roles(member: discord.Member):
    return [r for r in member.roles if r != member.guild.default_role and not r.managed]


def get_case(guild_id: int, user_id: int, case_type: str):
    with db() as c:
        return c.execute('SELECT * FROM role_cases WHERE guild_id=? AND user_id=? AND case_type=?',
                         (str(guild_id), str(user_id), case_type)).fetchone()


async def save_case(interaction: discord.Interaction, member: discord.Member, case_type: str,
                    roles: list[discord.Role], expires: Optional[datetime.datetime] = None):
    role_ids = [str(r.id) for r in roles]
    log_channel = interaction.guild.get_channel(ROLE_LOG_CHANNEL_ID)
    embed = discord.Embed(title='XL | سجل حفظ الرتب', color=DARK, timestamp=discord.utils.utcnow())
    embed.add_field(name='العضو', value=f'{member.mention} (`{member.id}`)', inline=False)
    embed.add_field(name='نوع الإجراء', value='سجن' if case_type == 'prison' else 'تايم', inline=True)
    embed.add_field(name='الرتب المحفوظة', value='\n'.join(f'<@&{rid}>' for rid in role_ids)[:1000] or 'لا توجد رتب إضافية', inline=False)
    if expires:
        embed.add_field(name='ينتهي في', value=discord.utils.format_dt(expires, style='F'), inline=False)
    embed.set_footer(text='XL | منتدى اكسل')
    msg = await log_channel.send(embed=embed) if isinstance(log_channel, discord.TextChannel) else None
    with db() as c:
        c.execute('''INSERT OR REPLACE INTO role_cases
          (guild_id,user_id,case_type,roles_json,expires_at,actor_id,log_message_id)
          VALUES(?,?,?,?,?,?,?)''',
          (str(interaction.guild.id), str(member.id), case_type, json.dumps(role_ids),
           expires.isoformat() if expires else None, str(interaction.user.id), str(msg.id) if msg else None))


async def restore_case(guild: discord.Guild, member: discord.Member, case_type: str, reason: str):
    row = get_case(guild.id, member.id, case_type)
    if not row:
        return False, 'لا يوجد سجل رتب محفوظ لهذا العضو.'
    try:
        ids = json.loads(row['roles_json'])
    except Exception:
        ids = []
    prison_role = guild.get_role(PRISON_ROLE_ID)
    if case_type == 'prison' and prison_role and prison_role in member.roles:
        await member.remove_roles(prison_role, reason=reason)
    if case_type == 'timeout':
        try:
            await member.timeout(None, reason=reason)
        except discord.HTTPException:
            pass
    restored, skipped = [], []
    for rid in ids:
        role = guild.get_role(int(rid))
        if not role or role.managed or role >= guild.me.top_role:
            skipped.append(rid)
            continue
        if role not in member.roles:
            try:
                await member.add_roles(role, reason=reason)
                restored.append(role.name)
            except discord.HTTPException:
                skipped.append(rid)
    if not skipped:
        with db() as c:
            c.execute('DELETE FROM role_cases WHERE guild_id=? AND user_id=? AND case_type=?',
                      (str(guild.id), str(member.id), case_type))
    return True, (f'تمت استعادة {len(restored)} رتبة.' + (f' تعذر استعادة {len(skipped)} رتبة بسبب صلاحيات Discord أو حذفها. بقي سجل الحفظ لإعادة المحاولة.' if skipped else ''))


async def staff_role_operation(interaction: discord.Interaction, member: discord.Member, case_type: str):
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return await interaction.response.send_message('هذا الأمر داخل السيرفر فقط.', ephemeral=True)
    err = hierarchy_error(interaction.user, member)
    if err:
        return await interaction.response.send_message(err, ephemeral=True)
    if not interaction.user.guild_permissions.manage_roles or (not interaction.user.guild_permissions.moderate_members and not interaction.user.guild_permissions.administrator):
        return await interaction.response.send_message('تحتاج صلاحية Manage Roles بالإضافة إلى Moderate Members أو Administrator.', ephemeral=True)
    if not interaction.guild.me.guild_permissions.manage_roles:
        return await interaction.response.send_message('البوت يحتاج صلاحية Manage Roles.', ephemeral=True)
    if not isinstance(interaction.guild.get_channel(ROLE_LOG_CHANNEL_ID), discord.TextChannel):
        return await interaction.response.send_message('روم حفظ الرتب المحدد غير موجود أو ليس روم نصياً. لم يتم تنفيذ العملية.', ephemeral=True)
    if get_case(interaction.guild.id, member.id, case_type):
        return await interaction.response.send_message('يوجد إجراء محفوظ من نفس النوع على هذا العضو بالفعل.', ephemeral=True)
    roles = restorable_roles(member)
    prison_role = interaction.guild.get_role(PRISON_ROLE_ID) if case_type == 'prison' else None
    if case_type == 'prison' and (not prison_role or prison_role >= interaction.guild.me.top_role):
        return await interaction.response.send_message('رتبة السجن غير موجودة أو أن رتبة البوت ليست أعلى منها.', ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    await save_case(interaction, member, case_type, roles)
    try:
        if roles:
            await member.remove_roles(*roles, reason=f'XL {case_type} by {interaction.user}')
        if case_type == 'prison':
            await member.add_roles(prison_role, reason=f'XL prison by {interaction.user}')
            await interaction.followup.send(f'تم سجن {member.mention} وحفظ رتبه في روم الحفظ.', ephemeral=True)
    except discord.HTTPException as exc:
        for role in roles:
            if role < interaction.guild.me.top_role:
                try: await member.add_roles(role, reason='XL rollback after failed role operation')
                except discord.HTTPException: pass
        if prison_role and prison_role in member.roles:
            try: await member.remove_roles(prison_role, reason='XL rollback after failed prison operation')
            except discord.HTTPException: pass
        with db() as c:
            c.execute('DELETE FROM role_cases WHERE guild_id=? AND user_id=? AND case_type=?',
                      (str(interaction.guild.id), str(member.id), case_type))
        await interaction.followup.send(f'تعذر تنفيذ العملية وتمت محاولة إعادة الرتب. تفاصيل الخطأ: {exc}', ephemeral=True)


@bot.tree.command(name='سجن', description='سحب رتب العضو وحفظها ثم إعطاؤه رتبة السجن')
@app_commands.describe(member='العضو المراد سجنه')
async def prison(interaction: discord.Interaction, member: discord.Member):
    await staff_role_operation(interaction, member, 'prison')


@bot.tree.command(name='اخراج', description='إخراج العضو من السجن واستعادة رتبه المحفوظة')
async def release(interaction: discord.Interaction, member: discord.Member):
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return await interaction.response.send_message('هذا الأمر داخل السيرفر فقط.', ephemeral=True)
    err = hierarchy_error(interaction.user, member)
    if err:
        return await interaction.response.send_message(err, ephemeral=True)
    if not interaction.user.guild_permissions.manage_roles:
        return await interaction.response.send_message('تحتاج صلاحية Manage Roles.', ephemeral=True)
    if not interaction.guild.me.guild_permissions.manage_roles:
        return await interaction.response.send_message('البوت يحتاج صلاحية Manage Roles.', ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    ok, msg = await restore_case(interaction.guild, member, 'prison', f'XL release by {interaction.user}')
    await interaction.followup.send(f'{member.mention}: {msg}', ephemeral=True)


@bot.tree.command(name='تايم', description='إيقاف العضو مؤقتاً مع حفظ جميع رتبته وإعادتها تلقائياً')
@app_commands.describe(member='العضو', minutes='مدة التايم بالدقائق', reason='سبب التايم')
async def timed_timeout(interaction: discord.Interaction, member: discord.Member,
                        minutes: app_commands.Range[int, 1, 40320], reason: str = 'مخالفة'):
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return await interaction.response.send_message('هذا الأمر داخل السيرفر فقط.', ephemeral=True)
    err = hierarchy_error(interaction.user, member)
    if err:
        return await interaction.response.send_message(err, ephemeral=True)
    if not interaction.user.guild_permissions.manage_roles or (not interaction.user.guild_permissions.moderate_members and not interaction.user.guild_permissions.administrator):
        return await interaction.response.send_message('تحتاج صلاحية Manage Roles بالإضافة إلى Moderate Members أو Administrator.', ephemeral=True)
    if not interaction.guild.me.guild_permissions.manage_roles or not interaction.guild.me.guild_permissions.moderate_members:
        return await interaction.response.send_message('البوت يحتاج صلاحيات Manage Roles وModerate Members.', ephemeral=True)
    if not isinstance(interaction.guild.get_channel(ROLE_LOG_CHANNEL_ID), discord.TextChannel):
        return await interaction.response.send_message('روم حفظ الرتب المحدد غير موجود أو ليس روم نصياً. لم يتم تنفيذ العملية.', ephemeral=True)
    if get_case(interaction.guild.id, member.id, 'timeout'):
        return await interaction.response.send_message('يوجد تايم فعال ومحفوظ لهذا العضو بالفعل.', ephemeral=True)
    expires = discord.utils.utcnow() + datetime.timedelta(minutes=minutes)
    # التايم يسحب فقط الرتب التي تمنح صلاحية Administrator؛ بقية الرتب تبقى مع العضو.
    roles = [r for r in restorable_roles(member) if r.permissions.administrator]
    await interaction.response.defer(ephemeral=True)
    await save_case(interaction, member, 'timeout', roles, expires)
    try:
        if roles:
            await member.remove_roles(*roles, reason=f'XL timeout by {interaction.user}: {reason}')
        await member.timeout(expires, reason=f'XL timeout by {interaction.user}: {reason}')
    except discord.HTTPException as exc:
        # Best-effort rollback so a failed timeout does not strand the member without roles.
        for role in roles:
            if role < interaction.guild.me.top_role:
                try: await member.add_roles(role, reason='XL timeout rollback')
                except discord.HTTPException: pass
        with db() as c:
            c.execute('DELETE FROM role_cases WHERE guild_id=? AND user_id=? AND case_type=?',
                      (str(interaction.guild.id), str(member.id), 'timeout'))
        return await interaction.followup.send(f'فشل تطبيق التايم: {exc}', ephemeral=True)
    await interaction.followup.send(f'تم تطبيق التايم على {member.mention} لمدة **{minutes} دقيقة**.\nالسبب: {reason}', ephemeral=True)


@bot.tree.command(name='فك_تايم', description='إلغاء التايم فوراً واستعادة رتب Administrator المحفوظة')
@app_commands.describe(member='العضو المراد فك التايم عنه')
async def remove_timeout(interaction: discord.Interaction, member: discord.Member):
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return await interaction.response.send_message('هذا الأمر داخل السيرفر فقط.', ephemeral=True)
    err = hierarchy_error(interaction.user, member)
    if err:
        return await interaction.response.send_message(err, ephemeral=True)
    if not interaction.user.guild_permissions.manage_roles or not (interaction.user.guild_permissions.moderate_members or interaction.user.guild_permissions.administrator):
        return await interaction.response.send_message('تحتاج صلاحية Manage Roles بالإضافة إلى Moderate Members أو Administrator.', ephemeral=True)
    if not interaction.guild.me.guild_permissions.manage_roles or not interaction.guild.me.guild_permissions.moderate_members:
        return await interaction.response.send_message('البوت يحتاج صلاحيات Manage Roles وModerate Members.', ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    ok, msg = await restore_case(interaction.guild, member, 'timeout', f'XL timeout removed by {interaction.user}')
    await interaction.followup.send(f'{member.mention}: {msg}', ephemeral=True)


@bot.tree.command(name='باند', description='حظر عضو وإرسال إشعار رسمي إلى الخاص')
async def ban_member(interaction: discord.Interaction, member: discord.Member, reason: str = 'مخالفة قوانين السيرفر'):
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return await interaction.response.send_message('هذا الأمر داخل السيرفر فقط.', ephemeral=True)
    err = hierarchy_error(interaction.user, member)
    if err:
        return await interaction.response.send_message(err, ephemeral=True)
    if not interaction.user.guild_permissions.ban_members and not interaction.user.guild_permissions.administrator:
        return await interaction.response.send_message('تحتاج صلاحية Ban Members أو Administrator.', ephemeral=True)
    if not interaction.guild.me.guild_permissions.ban_members:
        return await interaction.response.send_message('البوت يحتاج صلاحية Ban Members.', ephemeral=True)
    await interaction.response.defer(ephemeral=True)
    dm = discord.Embed(title='✈️ XL | SERVER BAN NOTICE', description='**تم حظرك من منتدى اكسل**\nYou have been banned from **XL Forum**.', color=0xD83C3E)
    dm.add_field(name='Username | اسم المستخدم', value=f'{discord.utils.escape_markdown(str(member))} (`{member.id}`)', inline=False)
    dm.add_field(name='Reason | السبب', value=reason[:1000], inline=False)
    dm.set_footer(text='XL | منتدى اكسل')
    try: await member.send(embed=dm)
    except discord.Forbidden: pass
    await interaction.guild.ban(member, reason=f'{interaction.user}: {reason}', delete_message_seconds=0)
    await interaction.followup.send(f'✈️ تم حظر **{member}** بنجاح.\nتم إرسال إشعار الخاص إن كانت رسائله الخاصة متاحة.', ephemeral=True)


@bot.tree.command(name='say', description='إرسال رسالة من البوت في الروم الحالي')
async def say(interaction: discord.Interaction, message: str):
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return await interaction.response.send_message('هذا الأمر داخل السيرفر فقط.', ephemeral=True)
    if not (interaction.user.guild_permissions.manage_messages or interaction.user.guild_permissions.administrator):
        return await interaction.response.send_message('تحتاج صلاحية Manage Messages أو Administrator.', ephemeral=True)
    await interaction.channel.send(message[:2000], allowed_mentions=discord.AllowedMentions.none())
    await interaction.response.send_message('تم إرسال الرسالة.', ephemeral=True)


@bot.tree.command(name='فك_باند', description='إلغاء حظر مستخدم من السيرفر باستخدام الآيدي')
@app_commands.describe(user_id='آيدي المستخدم المحظور')
async def unban_member(interaction: discord.Interaction, user_id: str):
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return await interaction.response.send_message('هذا الأمر داخل السيرفر فقط.', ephemeral=True)
    if not (interaction.user.guild_permissions.ban_members or interaction.user.guild_permissions.administrator):
        return await interaction.response.send_message('تحتاج صلاحية Ban Members أو Administrator.', ephemeral=True)
    if not interaction.guild.me.guild_permissions.ban_members:
        return await interaction.response.send_message('البوت يحتاج صلاحية Ban Members.', ephemeral=True)
    if not user_id.isdigit():
        return await interaction.response.send_message('أدخل آيدي صحيحاً.', ephemeral=True)
    try:
        entry = await interaction.guild.fetch_ban(discord.Object(id=int(user_id)))
        await interaction.guild.unban(entry.user, reason=f'XL unban by {interaction.user}')
        await interaction.response.send_message(f'تم فك حظر **{entry.user}** (`{user_id}`) بنجاح.', ephemeral=True)
    except discord.NotFound:
        await interaction.response.send_message('هذا المستخدم غير موجود في قائمة المحظورين.', ephemeral=True)
    except discord.HTTPException as exc:
        await interaction.response.send_message(f'تعذر فك الحظر: {exc}', ephemeral=True)



# إدارة الرتب: يسمح فقط لحامل الرتبة المحددة أو لمن لديه Administrator.
def role_manager_allowed(member: discord.Member) -> bool:
    return member.guild_permissions.administrator or any(r.id == ROLE_MANAGER_ROLE_ID for r in member.roles)


@bot.tree.command(name='role', description='إعطاء رتبة لعضو أو سحبها منه')
@app_commands.describe(action='اختر إعطاء أو سحب', member='العضو المستهدف', role='الرتبة المطلوبة')
@app_commands.choices(action=[
    app_commands.Choice(name='إعطاء رتبة', value='add'),
    app_commands.Choice(name='سحب رتبة', value='remove'),
])
async def manage_role_command(interaction: discord.Interaction, action: app_commands.Choice[str],
                              member: discord.Member, role: discord.Role):
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return await interaction.response.send_message('هذا الأمر داخل السيرفر فقط.', ephemeral=True)
    if not role_manager_allowed(interaction.user):
        return await interaction.response.send_message(
            f'هذا الأمر مخصص لحاملي رتبة <@&{ROLE_MANAGER_ROLE_ID}> أو من لديهم Administrator فقط.',
            ephemeral=True
        )
    if role.is_default() or role.managed:
        return await interaction.response.send_message('لا يمكن تعديل هذه الرتبة.', ephemeral=True)
    if interaction.user.id != interaction.guild.owner_id and role >= interaction.user.top_role:
        return await interaction.response.send_message('لا يمكنك تعديل رتبة أعلى من رتبتك أو مساوية لها.', ephemeral=True)
    me = interaction.guild.me
    if not me or not me.guild_permissions.manage_roles:
        return await interaction.response.send_message('البوت يحتاج صلاحية Manage Roles.', ephemeral=True)
    if role >= me.top_role:
        return await interaction.response.send_message('ارفع رتبة البوت فوق الرتبة المطلوب تعديلها.', ephemeral=True)
    if member.id == interaction.guild.owner_id:
        return await interaction.response.send_message('لا يمكن للبوت تعديل رتب هذا العضو بسبب تسلسل الرتب.', ephemeral=True)
    try:
        if action.value == 'add':
            if role in member.roles:
                return await interaction.response.send_message('العضو لديه هذه الرتبة بالفعل.', ephemeral=True)
            await member.add_roles(role, reason=f'/role by {interaction.user} ({interaction.user.id})')
            msg = f'تم إعطاء {role.mention} إلى {member.mention}.'
        else:
            if role not in member.roles:
                return await interaction.response.send_message('العضو لا يملك هذه الرتبة.', ephemeral=True)
            await member.remove_roles(role, reason=f'/role by {interaction.user} ({interaction.user.id})')
            msg = f'تم سحب {role.mention} من {member.mention}.'
        await interaction.response.send_message(msg, ephemeral=True)
    except discord.Forbidden:
        await interaction.response.send_message('رفض Discord العملية. تحقق من صلاحيات البوت وتسلسل الرتب.', ephemeral=True)
    except discord.HTTPException as exc:
        await interaction.response.send_message(f'تعذر تعديل الرتبة: {exc}', ephemeral=True)


def save_role_template(role: discord.Role):
    with db() as c:
        c.execute('''INSERT INTO protected_role_templates
            (guild_id,role_id,name,permissions,colour,hoist,mentionable,position)
            VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(guild_id,role_id) DO UPDATE SET
            name=excluded.name, permissions=excluded.permissions, colour=excluded.colour,
            hoist=excluded.hoist, mentionable=excluded.mentionable, position=excluded.position''',
            (str(role.guild.id), str(role.id), role.name, role.permissions.value,
             role.colour.value, int(role.hoist), int(role.mentionable), role.position))


def snapshot_member_roles(member: discord.Member):
    with db() as c:
        c.execute('DELETE FROM protected_role_members WHERE guild_id=? AND member_id=?',
                  (str(member.guild.id), str(member.id)))
        c.executemany('INSERT OR IGNORE INTO protected_role_members(guild_id,role_id,member_id) VALUES(?,?,?)',
                      [(str(member.guild.id), str(r.id), str(member.id))
                       for r in member.roles if r != member.guild.default_role and not r.managed])
        for role in member.roles:
            if role != member.guild.default_role and not role.managed:
                c.execute('''INSERT INTO protected_role_templates
                    (guild_id,role_id,name,permissions,colour,hoist,mentionable,position)
                    VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(guild_id,role_id) DO UPDATE SET
                    name=excluded.name, permissions=excluded.permissions, colour=excluded.colour,
                    hoist=excluded.hoist, mentionable=excluded.mentionable, position=excluded.position''',
                    (str(member.guild.id), str(role.id), role.name, role.permissions.value,
                     role.colour.value, int(role.hoist), int(role.mentionable), role.position))


@bot.event
async def on_member_update(before: discord.Member, after: discord.Member):
    snapshot_member_roles(after)


@bot.event
async def on_guild_role_create(role: discord.Role):
    if not role.managed and not role.is_default():
        save_role_template(role)


@bot.event
async def on_guild_role_update(before: discord.Role, after: discord.Role):
    if not after.managed and not after.is_default():
        save_role_template(after)


@bot.event
async def on_guild_role_delete(role: discord.Role):
    if role.is_default() or role.managed:
        return
    guild = role.guild
    save_role_template(role)
    actor_id = None
    try:
        # انتظر قليلاً حتى يظهر حدث الحذف في سجل التدقيق.
        await asyncio.sleep(1.5)
        async for entry in guild.audit_logs(limit=6, action=discord.AuditLogAction.role_delete):
            if entry.target and entry.target.id == role.id:
                actor_id = entry.user.id if entry.user else None
                break
    except (discord.Forbidden, discord.HTTPException) as exc:
        print(f'Role protection could not read audit log in guild {guild.id}: {exc}')

    if actor_id in {guild.owner_id, BOT_OWNER_ID}:
        print(f'Role protection skipped intentional deletion of {role.id} by exempt owner {actor_id}.')
        return
    if actor_id is None:
        print(f'Role protection: actor for deleted role {role.id} is unknown; skipped restore to avoid overriding an owner deletion. Ensure the bot has View Audit Log.')
        log_ch = guild.get_channel(ROLE_LOG_CHANNEL_ID)
        if isinstance(log_ch, discord.TextChannel):
            await log_ch.send('⚠️ تعذر تحديد منفذ حذف رتبة؛ لم أستعدها حتى لا أتجاوز حذف مالك السيرفر أو مالك البوت. فعّل للبوت صلاحية View Audit Log.')
        return

    with db() as c:
        template = c.execute('SELECT * FROM protected_role_templates WHERE guild_id=? AND role_id=?',
                             (str(guild.id), str(role.id))).fetchone()
        rows = c.execute('SELECT member_id FROM protected_role_members WHERE guild_id=? AND role_id=?',
                         (str(guild.id), str(role.id))).fetchall()
    if not template:
        print(f'Role protection: no saved template for deleted role {role.id}; cannot recreate.')
        return
    me = guild.me
    if not me or not me.guild_permissions.manage_roles:
        print(f'Role protection: missing Manage Roles in guild {guild.id}.')
        return
    try:
        restored_role = await guild.create_role(
            name=template['name'], permissions=discord.Permissions(int(template['permissions'])),
            colour=discord.Colour(int(template['colour'])), hoist=bool(template['hoist']),
            mentionable=bool(template['mentionable']), reason='XL anti-role-deletion protection'
        )
        try:
            desired_position = min(int(template['position']), max(1, me.top_role.position - 1))
            if desired_position > 0:
                await restored_role.edit(position=desired_position, reason='XL restore deleted role position')
        except discord.HTTPException as exc:
            print(f'Role protection: could not restore position for {restored_role.id}: {exc}')
    except discord.HTTPException as exc:
        print(f'Role protection: role recreation failed in guild {guild.id}: {exc}')
        return

    restored_count, skipped_count = 0, 0
    for row in rows:
        member_id = int(row['member_id'])
        try:
            member = guild.get_member(member_id) or await guild.fetch_member(member_id)
            await member.add_roles(restored_role, reason='XL restore membership after role deletion')
            restored_count += 1
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            skipped_count += 1
    log_ch = guild.get_channel(ROLE_LOG_CHANNEL_ID)
    if isinstance(log_ch, discord.TextChannel):
        actor_text = f'<@{actor_id}>' if actor_id else 'غير معروف (تعذر تحديده من سجل التدقيق)'
        await log_ch.send(
            f'⚠️ **XL | حماية حذف الرتب**\n'
            f'تم حذف الرتبة **{discord.utils.escape_markdown(template["name"])}**. '
            f'تم إنشاء رتبة بديلة {restored_role.mention}.\n'
            f'المنفذ: {actor_text}\n'
            f'تمت إعادة الرتبة إلى **{restored_count}** عضو، وتعذر على **{skipped_count}** عضو.'
        )


def xp_for_next(level: int) -> int:
    return 100 + max(0, level) * 25


def level_from_total(total: int) -> int:
    level, remaining = 0, max(0, total)
    while level < 100:
        need = xp_for_next(level)
        if remaining < need: break
        remaining -= need
        level += 1
    return level


def total_for_level(level: int) -> int:
    return sum(xp_for_next(n) for n in range(max(0, min(level, 100))))


@bot.tree.command(name='top', description='عرض أعلى الأعضاء في نظام اللفلات')
async def top_levels(interaction: discord.Interaction):
    if not interaction.guild:
        return await interaction.response.send_message('هذا الأمر داخل السيرفر فقط.', ephemeral=True)
    with db() as c:
        rows = c.execute('SELECT user_id,xp,level FROM levels WHERE guild_id=? ORDER BY level DESC,xp DESC LIMIT 10',
                         (str(interaction.guild.id),)).fetchall()
    lines = [f'**{idx}.** <@{r["user_id"]}> — Level **{r["level"]}** · {r["xp"]} XP' for idx, r in enumerate(rows, 1)]
    embed = discord.Embed(title='🏆 XL | أفضل مستويات السيرفر', description='\n'.join(lines) or 'لا توجد بيانات لفل حتى الآن.', color=DARK)
    embed.set_footer(text='الحد الأعلى للمستوى: 100 | XL Forum')
    await interaction.response.send_message(embed=embed)




def get_account_name_settings(guild_id: int):
    with db() as c:
        return c.execute('SELECT * FROM account_name_settings WHERE guild_id=?',
                         (str(guild_id),)).fetchone()


@bot.tree.command(name='تحديد_روم_اسم_حسابك', description='تحديد الروم الذي يكتب فيه العضو اسمه ليصبح اسمه في السيرفر')
@app_commands.describe(channel='الروم المخصص لكتابة اسم الحساب')
async def set_account_name_channel(interaction: discord.Interaction, channel: discord.TextChannel):
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return await interaction.response.send_message('هذا الأمر داخل السيرفر فقط.', ephemeral=True)
    if not (interaction.user.guild_permissions.manage_guild or interaction.user.guild_permissions.administrator):
        return await interaction.response.send_message('تحتاج صلاحية Manage Server أو Administrator.', ephemeral=True)
    with db() as c:
        c.execute('''INSERT INTO account_name_settings(guild_id,channel_id,role_id) VALUES(?,?,NULL)
                     ON CONFLICT(guild_id) DO UPDATE SET channel_id=excluded.channel_id''',
                  (str(interaction.guild.id), str(channel.id)))
    await interaction.response.send_message(f'تم تحديد {channel.mention} رومًا لاسم الحساب.', ephemeral=True)


@bot.tree.command(name='تحديد_رتبه_اسم_حسابك', description='تحديد الرتبة التي يحصل عليها العضو عند كتابة اسمه')
@app_commands.describe(role='الرتبة التي يحصل عليها العضو')
async def set_account_name_role(interaction: discord.Interaction, role: discord.Role):
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return await interaction.response.send_message('هذا الأمر داخل السيرفر فقط.', ephemeral=True)
    if not (interaction.user.guild_permissions.manage_roles or interaction.user.guild_permissions.administrator):
        return await interaction.response.send_message('تحتاج صلاحية Manage Roles أو Administrator.', ephemeral=True)
    me = interaction.guild.me
    if role.is_default() or role.managed or (me and role >= me.top_role):
        return await interaction.response.send_message('لا يمكن للبوت إعطاء هذه الرتبة؛ ارفع رتبة البوت فوقها.', ephemeral=True)
    with db() as c:
        c.execute('''INSERT INTO account_name_settings(guild_id,channel_id,role_id) VALUES(?,NULL,?)
                     ON CONFLICT(guild_id) DO UPDATE SET role_id=excluded.role_id''',
                  (str(interaction.guild.id), str(role.id)))
    await interaction.response.send_message(f'تم تحديد رتبة {role.mention}.', ephemeral=True)


@bot.tree.command(name='الشعار', description='إرسال اسمك بجانب شعار السيرفر')
async def server_logo(interaction: discord.Interaction):
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return await interaction.response.send_message('هذا الأمر داخل السيرفر فقط.', ephemeral=True)
    embed = discord.Embed(
        description=f'**{discord.utils.escape_markdown(interaction.user.display_name)} | شعار السيرفر**',
        color=DARK
    )
    if interaction.guild.icon:
        embed.set_thumbnail(url=interaction.guild.icon.url)
    else:
        embed.description += '\\n*لا توجد صورة شعار مضافة للسيرفر حالياً.*'
    await interaction.response.send_message(embed=embed)


SHORTCUT_COMMANDS = {
    'سجن': 'سجن', 'اخراج': 'اخراج', 'تايم': 'تايم', 'فك_تايم': 'فك_تايم',
    'باند': 'باند', 'فك_باند': 'فك_باند', 'say': 'say', 'top': 'top'
}

class ShortcutModal(discord.ui.Modal, title='إنشاء اختصار أمر'):
    alias = discord.ui.TextInput(label='الاختصار (بدون بادئة)', placeholder='مثال: عقوبة', max_length=32)
    def __init__(self, command_name: str):
        super().__init__()
        self.command_name = command_name
    async def on_submit(self, interaction: discord.Interaction):
        if not interaction.guild:
            return await interaction.response.send_message('هذا الأمر داخل السيرفر فقط.', ephemeral=True)
        a = str(self.alias.value).strip().lower()
        if not re.fullmatch(r'[\w\u0600-\u06FF-]{1,32}', a):
            return await interaction.response.send_message('صيغة الاختصار غير صحيحة.', ephemeral=True)
        with db() as c:
            c.execute('INSERT OR REPLACE INTO shortcuts(guild_id,alias,action) VALUES(?,?,?)',
                      (str(interaction.guild.id), a, self.command_name))
        await interaction.response.send_message(f'تم ربط `{a}` بالأمر `/{self.command_name}`. اكتب الاختصار ثم الخيارات المطلوبة بدون أي بادئة.', ephemeral=True)

class ShortcutCommandSelect(discord.ui.Select):
    def __init__(self):
        options = [discord.SelectOption(label='/' + n, value=n, description='إنشاء اختصار مباشر لهذا الأمر') for n in SHORTCUT_COMMANDS]
        super().__init__(placeholder='اختر أمر السلاش الذي تريد اختصاره', min_values=1, max_values=1, options=options)
    async def callback(self, interaction: discord.Interaction):
        await interaction.response.send_modal(ShortcutModal(self.values[0]))

class ShortcutCommandView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=120)
        self.add_item(ShortcutCommandSelect())

@bot.tree.command(name='cmd', description='إنشاء اختصار بدون بادئة لأحد أوامر البوت')
async def cmd_shortcut(interaction: discord.Interaction):
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return await interaction.response.send_message('هذا الأمر داخل السيرفر فقط.', ephemeral=True)
    if not (interaction.user.guild_permissions.manage_guild or interaction.user.guild_permissions.administrator):
        return await interaction.response.send_message('تحتاج صلاحية Manage Server أو Administrator.', ephemeral=True)
    await interaction.response.send_message('اختر الأمر من القائمة، ثم اكتب الاختصار الذي تريده. الاختصار يعمل مباشرة دون ! أو .', view=ShortcutCommandView(), ephemeral=True)

class ShortcutResponse:
    def __init__(self, channel): self.channel = channel
    async def send_message(self, content=None, *, embed=None, ephemeral=False, **kwargs):
        await self.channel.send(content=content, embed=embed, **kwargs)
    async def defer(self, ephemeral=False, **kwargs): pass

class ShortcutFollowup:
    def __init__(self, channel): self.channel = channel
    async def send(self, content=None, *, embed=None, ephemeral=False, **kwargs):
        await self.channel.send(content=content, embed=embed, **kwargs)

class ShortcutInteraction:
    def __init__(self, message):
        self.guild, self.user, self.channel = message.guild, message.author, message.channel
        self.response, self.followup = ShortcutResponse(message.channel), ShortcutFollowup(message.channel)

async def execute_shortcut(message: discord.Message, command_name: str, raw_args: str):
    command = bot.tree.get_command(command_name)
    if command is None:
        return await message.reply('الأمر المرتبط بهذا الاختصار لم يعد موجوداً.', mention_author=False)
    args = raw_args.strip()
    fake = ShortcutInteraction(message)
    try:
        if command_name in ('top',):
            if args: raise ValueError('هذا الأمر لا يحتاج خيارات.')
            await command.callback(fake)
        elif command_name in ('سجن', 'اخراج', 'فك_تايم'):
            m = re.search(r'<@!?(\d+)>', args)
            if not m: raise ValueError('اكتب منشن العضو بعد الاختصار.')
            member = message.guild.get_member(int(m.group(1))) or await message.guild.fetch_member(int(m.group(1)))
            await command.callback(fake, member)
        elif command_name == 'تايم':
            m = re.match(r'<@!?(\d+)>\s+(\d+)(?:\s+([\s\S]*))?$', args)
            if not m: raise ValueError('الصيغة: الاختصار @العضو عدد_الدقائق السبب')
            member = message.guild.get_member(int(m.group(1))) or await message.guild.fetch_member(int(m.group(1)))
            await command.callback(fake, member, int(m.group(2)), m.group(3) or 'مخالفة')
        elif command_name == 'باند':
            m = re.match(r'<@!?(\d+)>(?:\s+([\s\S]*))?$', args)
            if not m: raise ValueError('الصيغة: الاختصار @العضو السبب')
            member = message.guild.get_member(int(m.group(1))) or await message.guild.fetch_member(int(m.group(1)))
            await command.callback(fake, member, m.group(2) or 'مخالفة قوانين السيرفر')
        elif command_name == 'فك_باند':
            if not args.isdigit(): raise ValueError('الصيغة: الاختصار آيدي_المستخدم')
            await command.callback(fake, args)
        elif command_name == 'say':
            if not args: raise ValueError('اكتب الرسالة بعد الاختصار.')
            await command.callback(fake, args)
        else:
            raise ValueError('هذا الأمر غير مدعوم كاختصار مباشر.')
    except (ValueError, discord.NotFound) as exc:
        await message.reply(str(exc), mention_author=False)
    except discord.HTTPException:
        await message.reply('تعذر تنفيذ الاختصار بسبب صلاحيات Discord أو خطأ في الطلب.', mention_author=False)


@bot.event
async def on_message(message: discord.Message):
    if message.author.bot or not message.guild:
        return
    settings = get_account_name_settings(message.guild.id)
    if settings and settings['channel_id'] and str(message.channel.id) == settings['channel_id']:
        nickname = message.content.strip()
        if not nickname:
            await message.reply('اكتب الاسم الذي تريد استخدامه في السيرفر.', mention_author=False, delete_after=8)
            return
        if len(nickname) > 32:
            await message.reply('الاسم طويل؛ الحد الأقصى 32 حرفاً.', mention_author=False, delete_after=8)
            return
        if not isinstance(message.author, discord.Member):
            return
        try:
            await message.author.edit(nick=nickname, reason='XL account-name channel')
            result = f'تم تعيين اسمك إلى **{discord.utils.escape_markdown(nickname)}**.'
            if settings['role_id']:
                role = message.guild.get_role(int(settings['role_id']))
                me = message.guild.me
                if role and not role.managed and me and role < me.top_role:
                    if role not in message.author.roles:
                        await message.author.add_roles(role, reason='XL account-name role')
                    result += f' وتم منحك رتبة {role.mention}.'
                else:
                    result += ' لكن تعذر منح الرتبة المحددة؛ تحقق من وجودها وترتيب رتب البوت.'
            await message.reply(result, mention_author=False, allowed_mentions=discord.AllowedMentions.none())
        except discord.Forbidden:
            await message.reply('تعذر تغيير اسمك أو منحك الرتبة. تحقق من صلاحيات البوت وترتيب الرتب.', mention_author=False)
        except discord.HTTPException:
            await message.reply('حدث خطأ أثناء تحديث الاسم أو الرتبة. حاول مرة أخرى.', mention_author=False)
        return
    # اختصارات فعلية: تنفذ أمر السلاش المرتبط مع تمرير الخيارات بعد الاختصار.
    if message.content and not message.content.startswith(('!', '/', '.')):
        parts = message.content.strip().split(maxsplit=1)
        key = parts[0].lower()
        with db() as c:
            row = c.execute('SELECT action FROM shortcuts WHERE guild_id=? AND alias=?', (str(message.guild.id), key)).fetchone()
        if row:
            await execute_shortcut(message, str(row['action']), parts[1] if len(parts) > 1 else '')
            return
    # XP anti-spam: rapid repeated messages are ignored and warned.
    now = discord.utils.utcnow().timestamp()
    k = (message.guild.id, message.author.id)
    history = xp_activity.setdefault(k, [])
    history[:] = [t for t in history if now - t < 8]
    history.append(now)
    if len(history) >= 5:
        if now - spam_warned.get(k, 0) > 30:
            spam_warned[k] = now
            e = discord.Embed(title='تنبيه نظام الخبرة', description=f'{message.author.mention} يرجى عدم إرسال الرسائل بشكل متكرر بهدف جمع XP. تم إيقاف احتساب الخبرة مؤقتاً عنك.', color=0xE0A12E)
            try: await message.channel.send(embed=e, delete_after=12)
            except discord.HTTPException: pass
        return
    # Award XP for each message that passes the anti-spam check.
    gained = random.randint(15, 25)
    with db() as c:
        row = c.execute('SELECT xp,level FROM levels WHERE guild_id=? AND user_id=?', (str(message.guild.id), str(message.author.id))).fetchone()
        old_xp = int(row['xp']) if row else 0
        old_level = int(row['level']) if row else 0
        new_xp = min(old_xp + gained, total_for_level(100))
        new_level = level_from_total(new_xp)
        c.execute('INSERT INTO levels(guild_id,user_id,xp,level) VALUES(?,?,?,?) ON CONFLICT(guild_id,user_id) DO UPDATE SET xp=excluded.xp,level=excluded.level',
                  (str(message.guild.id), str(message.author.id), new_xp, new_level))
    if new_level > old_level:
        archive = message.guild.get_channel(ROLE_LOG_CHANNEL_ID)
        if isinstance(archive, discord.TextChannel):
            saved = discord.Embed(title='XL | حفظ بيانات اللفل', description=f'العضو: {message.author.mention} (`{message.author.id}`)\nالمستوى الجديد: **{new_level}**\nإجمالي XP: **{new_xp}**', color=DARK, timestamp=discord.utils.utcnow())
            saved.set_footer(text='XL | منتدى اكسل')
            await archive.send(embed=saved)
        channel = message.guild.get_channel(LEVEL_CHANNEL_ID)
        if isinstance(channel, discord.TextChannel):
            remaining = new_xp - total_for_level(new_level)
            needed = xp_for_next(new_level) if new_level < 100 else 0
            embed = discord.Embed(title='🎉 ترقية مستوى جديدة!', description=f'مبروك {message.author.mention}! وصلت إلى المستوى **{new_level}**.', color=DARK)
            embed.add_field(name='الخبرة الحالية', value=f'{remaining}/{needed} XP' if needed else 'وصلت للمستوى الأعلى 100')
            embed.set_thumbnail(url=message.author.display_avatar.url)
            embed.set_footer(text='XL | منتدى اكسل')
            await channel.send(embed=embed)
    await bot.process_commands(message)


xp_activity: dict[tuple[int, int], list[float]] = {}
spam_warned: dict[tuple[int, int], float] = {}


@tasks.loop(seconds=30)
async def restore_expired_timeouts():
    with db() as c:
        rows = c.execute("SELECT * FROM role_cases WHERE case_type='timeout' AND expires_at IS NOT NULL").fetchall()
    now = discord.utils.utcnow()
    for row in rows:
        try: expiry = datetime.datetime.fromisoformat(row['expires_at'])
        except Exception: continue
        if expiry.tzinfo is None: expiry = expiry.replace(tzinfo=datetime.timezone.utc)
        if expiry > now: continue
        guild = bot.get_guild(int(row['guild_id']))
        if not guild: continue
        try: member = guild.get_member(int(row['user_id'])) or await guild.fetch_member(int(row['user_id']))
        except discord.HTTPException: member = None
        if not member: continue
        try:
            ok, msg = await restore_case(guild, member, 'timeout', 'XL automatic timeout expiry role restoration')
            log_ch = guild.get_channel(ROLE_LOG_CHANNEL_ID)
            if isinstance(log_ch, discord.TextChannel):
                await log_ch.send(f'**XL | انتهاء التايم**\nالعضو: {member.mention}\n{msg}')
        except discord.HTTPException:
            continue


@bot.event
async def on_member_join(member: discord.Member):
    snapshot_member_roles(member)
    row = get_case(member.guild.id, member.id, 'timeout')
    if not row or not row['expires_at']:
        return
    try:
        expiry = datetime.datetime.fromisoformat(row['expires_at'])
        if expiry.tzinfo is None:
            expiry = expiry.replace(tzinfo=datetime.timezone.utc)
        if expiry <= discord.utils.utcnow():
            ok, msg = await restore_case(member.guild, member, 'timeout', 'XL automatic timeout expiry after member rejoined')
            log_ch = member.guild.get_channel(ROLE_LOG_CHANNEL_ID)
            if isinstance(log_ch, discord.TextChannel):
                await log_ch.send(f'**XL | استعادة رتب بعد انتهاء التايم**\nالعضو: {member.mention}\n{msg}')
    except (ValueError, discord.HTTPException):
        pass



def get_afk_voice_channel_id(guild_id: int) -> Optional[int]:
    with db() as c:
        row = c.execute(
            'SELECT channel_id FROM afk_voice_settings WHERE guild_id=?',
            (str(guild_id),)
        ).fetchone()
    return int(row['channel_id']) if row else None


async def set_voice_channel_status(channel: discord.VoiceChannel, status: str):
    route = discord.http.Route(
        'PUT', '/channels/{channel_id}/voice-status', channel_id=channel.id
    )
    await bot.http.request(route, json={'status': status})


async def connect_to_afk_channel(guild: discord.Guild) -> bool:
    channel_id = get_afk_voice_channel_id(guild.id)
    if not channel_id:
        return False
    channel = guild.get_channel(channel_id)
    if not isinstance(channel, discord.VoiceChannel):
        print(f'AFK voice channel {channel_id} is missing or is not a voice channel.')
        return False
    me = guild.me
    permissions = channel.permissions_for(me) if me else None
    if not permissions or not permissions.connect:
        print(f'AFK: missing CONNECT permission in voice channel {channel_id}.')
        return False
    voice_client = guild.voice_client
    try:
        if voice_client and voice_client.is_connected():
            if voice_client.channel and voice_client.channel.id != channel.id:
                await voice_client.move_to(channel)
        else:
            if voice_client:
                try:
                    await voice_client.disconnect(force=True)
                except (discord.HTTPException, discord.ClientException):
                    pass
            await channel.connect(reconnect=True, timeout=30, self_deaf=True)
        return True
    except (discord.HTTPException, discord.ClientException, asyncio.TimeoutError) as exc:
        print(f'AFK voice reconnect failed in guild {guild.id}: {exc}')
        return False


_afk_reconnect_tasks: dict[int, asyncio.Task] = {}


def schedule_afk_reconnect(guild: discord.Guild):
    existing = _afk_reconnect_tasks.get(guild.id)
    if existing and not existing.done():
        return

    async def reconnect_loop():
        try:
            while get_afk_voice_channel_id(guild.id):
                if await connect_to_afk_channel(guild):
                    return
                await asyncio.sleep(15)
        finally:
            _afk_reconnect_tasks.pop(guild.id, None)

    _afk_reconnect_tasks[guild.id] = asyncio.create_task(reconnect_loop())


@bot.tree.command(name='afk', description='إبقاء البوت في روم صوتي محدد بشكل دائم')
@app_commands.describe(channel='الروم الصوتي الذي تريد أن يبقى البوت فيه')
async def afk_voice(interaction: discord.Interaction, channel: discord.VoiceChannel):
    if interaction.user.id != BOT_OWNER_ID:
        return await interaction.response.send_message(
            'هذا الأمر مخصص لمالك البوت فقط.', ephemeral=True
        )
    if not interaction.guild:
        return await interaction.response.send_message(
            'استخدم الأمر داخل السيرفر الذي يحتوي على الروم الصوتي.', ephemeral=True
        )
    permissions = channel.permissions_for(interaction.guild.me)
    if not permissions.view_channel or not permissions.connect:
        return await interaction.response.send_message(
            'البوت يحتاج صلاحية View Channel وConnect في الروم المحدد.', ephemeral=True
        )
    with db() as c:
        c.execute(
            "INSERT INTO afk_voice_settings(guild_id,channel_id,owner_id) VALUES(?,?,?) "
            "ON CONFLICT(guild_id) DO UPDATE SET "
            "channel_id=excluded.channel_id, owner_id=excluded.owner_id",
            (str(interaction.guild.id), str(channel.id), str(interaction.user.id))
        )
    await interaction.response.defer(ephemeral=True)
    try:
        await set_voice_channel_status(channel, AFK_VOICE_STATUS)
        status_result = 'وتم تحديث استاتس الروم.'
    except discord.HTTPException as exc:
        status_result = (
            'لكن تعذر تحديث استاتس الروم؛ تأكد من صلاحية '
            '`Set Voice Channel Status`'
            + (f' (HTTP {exc.status}).' if getattr(exc, 'status', None) else '.')
        )
    connected = await connect_to_afk_channel(interaction.guild)
    if connected:
        await interaction.followup.send(
            f'تم تفعيل نظام AFK في {channel.mention}.\n'
            f'{status_result}\nسيحاول البوت العودة تلقائياً إذا انقطع أو تم نقله.',
            ephemeral=True
        )
    else:
        schedule_afk_reconnect(interaction.guild)
        await interaction.followup.send(
            f'تم حفظ {channel.mention} كالروم الدائم، لكن تعذر الاتصال الآن. '
            f'سيعيد البوت المحاولة تلقائياً كل 15 ثانية.\n{status_result}',
            ephemeral=True
        )


@bot.tree.command(name='afk_ايقاف', description='إيقاف نظام البقاء في الروم الصوتي')
async def stop_afk_voice(interaction: discord.Interaction):
    if interaction.user.id != BOT_OWNER_ID:
        return await interaction.response.send_message(
            'هذا الأمر مخصص لمالك البوت فقط.', ephemeral=True
        )
    if not interaction.guild:
        return await interaction.response.send_message(
            'استخدم الأمر داخل السيرفر.', ephemeral=True
        )
    with db() as c:
        c.execute('DELETE FROM afk_voice_settings WHERE guild_id=?',
                  (str(interaction.guild.id),))
    task = _afk_reconnect_tasks.pop(interaction.guild.id, None)
    if task and not task.done():
        task.cancel()
    voice_client = interaction.guild.voice_client
    if voice_client:
        try:
            await voice_client.disconnect(force=True)
        except discord.HTTPException:
            pass
    await interaction.response.send_message(
        'تم إيقاف نظام AFK وفصل البوت من الروم الصوتي.', ephemeral=True
    )


@bot.event
async def on_voice_state_update(member: discord.Member,
                                before: discord.VoiceState,
                                after: discord.VoiceState):
    if bot.user and member.id == bot.user.id:
        target_id = get_afk_voice_channel_id(member.guild.id)
        if target_id and (after.channel is None or after.channel.id != target_id):
            channel = member.guild.get_channel(target_id)
            if isinstance(channel, discord.VoiceChannel):
                try:
                    await set_voice_channel_status(channel, AFK_VOICE_STATUS)
                except discord.HTTPException as exc:
                    print(f'AFK status update failed in guild {member.guild.id}: {exc}')
            schedule_afk_reconnect(member.guild)


@bot.event
async def on_ready():
    if not restore_expired_timeouts.is_running():
        restore_expired_timeouts.start()
    try:
        synced = await bot.tree.sync()
        print(f'XL bot ready as {bot.user}; synced {len(synced)} commands')
    except Exception as exc:
        print(f'Command sync failed: {exc}')

    for guild in bot.guilds:
        # تهيئة نسخة احتياطية للرتب والأعضاء الموجودين عند تشغيل البوت.
        for role in guild.roles:
            if not role.managed and not role.is_default():
                save_role_template(role)
        try:
            async for member in guild.fetch_members(limit=None):
                snapshot_member_roles(member)
        except (discord.Forbidden, discord.HTTPException) as exc:
            print(f'Role protection: member snapshot incomplete in guild {guild.id}: {exc}')
        if get_afk_voice_channel_id(guild.id):
            schedule_afk_reconnect(guild)


def main():
    if not TOKEN:
        raise RuntimeError('DISCORD_TOKEN is missing. Add it to environment variables.')
    init_db()
    bot.run(TOKEN)

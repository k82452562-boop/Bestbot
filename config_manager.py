import json
import os
import re
import discord

CONFIG_FILE = "guild_configs.json"
DATA_FILE = "points.json"
COOLDOWN_FILE = "cooldowns.json"
BANS_FILE = "active_bans.json"
RATINGS_FILE = "ratings.json"
TICKETS_FILE = "tickets_state.json"
EXTRA_STATE_FILE = "system_records.json"

DEFAULT_PREFIXES = ("!", ".")

DEFAULT_POINTS_VALUES = {
    "ticket": 1,
    "warn": 1,
    "timeout": 1,
    "ban": 2,
    "apply_accept": 1,
    "jail": 2,
    "investigation": 1
}

DEFAULT_CUSTOM_MODELS = {
    "apply_accept_dm": "تم اعتماد طلب الهوية في سيرفر **{guild}** ومنحك الرتبة المحددة.",
    "apply_reject_dm": "نعتذر، تم رفض طلب الهوية في سيرفر **{guild}**. يمكنك إعادة التقديم بعد 10 دقائق.",
    "dismiss_model": (
        "**نموذج إنهاء خدمة إدارية**\n"
        "- **المسؤول:** {admin}\n"
        "- **رتبة المسؤول:** {admin_role}\n"
        "- **العضو:** {member}\n"
        "- **الرتبة السابقة:** {target_role}\n"
        "- **السبب:** {reason}"
    ),
    "ticket_welcome": (
        "**تذكرة جديدة — {category_name}**\n"
        "- **صاحب التذكرة:** {author}\n"
        "- **الحالة:** بانتظار الاستلام\n"
        "يرجى توضيح التفاصيل المطلوبة وسيتولى أحد المختصين متابعة طلبك."
    )
}

def load_json(filename: str) -> dict:
    if os.path.exists(filename):
        try:
            with open(filename, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, dict) else {}
        except Exception:
            return {}
    return {}

def save_json(filename: str, data: dict) -> None:
    try:
        temp_path = f"{filename}.tmp"
        with open(temp_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=4)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, filename)
    except Exception as e:
        print(f"خطأ في حفظ الملف {filename}: {e}")

def default_guild_config(guild: discord.Guild = None) -> dict:
    owners = [guild.owner_id] if guild and guild.owner_id else []
    return {
        "prefix": "",
        "bot_nick": "",
        "owners": owners,
        "deputies": [],
        "role_givers": [],
        "staff_role_id": 0,
        "admin_manager_role_id": 0,
        "staff_mention_role_id": 0,
        "unverified_role_id": 0,
        "verified_role_id": 0,
        "visitor_role_id": 0,
        "ban_role_id": 0,
        "jail_role_id": 0,
        "investigation_role_id": 0,
        "warn_1_id": 0,
        "warn_2_id": 0,
        "warn_3_id": 0,
        "nickname_role_id": 0,
        # السجلات الستة المستقلة
        "backup_channel_id": 0,
        "points_log_channel_id": 0,
        "ticket_log_channel_id": 0,
        "apply_result_channel_id": 0,
        "penalty_log_channel_id": 0,
        "admin_action_log_channel_id": 0,
        # رومات الأنظمة والفعاليات والتحقق والتذاكر والتقديم والاقتراحات
        "apply_review_channel_id": 0,
        "suggestion_channel_id": 0,
        "event_announce_channel_id": 0,
        "nickname_channel_id": 0,
        "nickname_min_len": 2,
        "nickname_max_len": 24,
        "nickname_prefix": "",
        "ticket_panel_channel_id": 0,
        "ticket_category_id": 0,
        "applications_open": True,
        "emergency_mode": False,
        "attack_mode": False,
        "ticket_types": {
            "support": {
                "label": "التواصل مع الدعم الفني",
                "description": "للتواصل مع فريق الدعم الفني.",
                "emoji": "🛠️",
                "open": True,
                "allowed_roles": [],
                "allowed_users": []
            }
        },
        # النقاط والترقيات والحماية
        "points_config": dict(DEFAULT_POINTS_VALUES),
        "junior_points_req": 40,
        "middle_points_req": 70,
        "promotion_tiers": [],
        "anti_nuke_enabled": True,
        "anti_spam_enabled": True,
        "max_channel_deletes": 2,
        "max_spam_messages": 5,
        "spam_window_seconds": 6,
        "custom_models": dict(DEFAULT_CUSTOM_MODELS),
        "custom_aliases": {}
    }

def get_guild_config(guild: discord.Guild) -> dict:
    configs = load_json(CONFIG_FILE)
    gid = str(guild.id)
    cfg = default_guild_config(guild)
    if gid in configs and isinstance(configs[gid], dict):
        cfg.update(configs[gid])
        merged_pts = dict(DEFAULT_POINTS_VALUES)
        merged_pts.update(cfg.get("points_config", {}))
        cfg["points_config"] = merged_pts

        merged_models = dict(DEFAULT_CUSTOM_MODELS)
        merged_models.update(cfg.get("custom_models", {}))
        cfg["custom_models"] = merged_models

        if not isinstance(cfg.get("custom_aliases"), dict):
            cfg["custom_aliases"] = {}
        if not isinstance(cfg.get("promotion_tiers"), list):
            cfg["promotion_tiers"] = []
        if not isinstance(cfg.get("ticket_types"), dict) or not cfg["ticket_types"]:
            cfg["ticket_types"] = default_guild_config(guild)["ticket_types"]
    return cfg

def save_guild_config(bot_client: discord.Client, guild: discord.Guild, cfg: dict) -> None:
    configs = load_json(CONFIG_FILE)
    configs[str(guild.id)] = cfg
    save_json(CONFIG_FILE, configs)
    if bot_client and guild:
        bot_client.loop.create_task(
            backup_file_to_guild(bot_client, guild, CONFIG_FILE, "guild_configs_backup.json", "إعدادات السيرفر")
        )

def get_guild_prefixes(guild: discord.Guild) -> tuple:
    if not guild:
        return DEFAULT_PREFIXES
    cfg = get_guild_config(guild)
    custom = (cfg.get("prefix") or "").strip()
    if custom and custom not in DEFAULT_PREFIXES:
        return (custom, *DEFAULT_PREFIXES)
    return DEFAULT_PREFIXES

def parse_duration_to_seconds(duration_str: str) -> int:
    duration_str = (duration_str or "").strip().lower()
    nums = re.findall(r"\d+", duration_str)
    if not nums:
        return 86400
    val = int(nums[0])
    if any(k in duration_str for k in ("دقيقة", "دقائق", "m")):
        return val * 60
    if any(k in duration_str for k in ("ساعة", "ساعات", "h")):
        return val * 3600
    if any(k in duration_str for k in ("يوم", "أيام", "ايام", "d")):
        return val * 86400
    if any(k in duration_str for k in ("شهر", "أشهر", "اشهر")):
        return val * 86400 * 30
    return val * 86400

async def backup_file_to_guild(bot_client: discord.Client, guild: discord.Guild, local_path: str, filename: str, label: str) -> None:
    try:
        if not guild or not os.path.exists(local_path):
            return
        cfg = get_guild_config(guild)
        ch_id = cfg.get("backup_channel_id", 0)
        if not ch_id:
            return
        channel = guild.get_channel(ch_id)
        if not channel:
            return

        async for msg in channel.history(limit=15):
            if msg.author == bot_client.user and msg.attachments:
                for att in msg.attachments:
                    if att.filename == filename:
                        try:
                            await msg.delete()
                        except Exception:
                            pass

        file = discord.File(local_path, filename=filename)
        await channel.send(f"**سجل الحفظ التلقائي:** {label}", file=file)
    except Exception as e:
        print(f"تعذر رفع النسخة الاحتياطية ({filename}): {e}")

async def restore_backups_on_start(bot_client: discord.Client) -> None:
    try:
        for guild in bot_client.guilds:
            cfg = get_guild_config(guild)
            ch_id = cfg.get("backup_channel_id", 0)
            if not ch_id:
                continue
            channel = guild.get_channel(ch_id)
            if not channel:
                continue
            async for msg in channel.history(limit=40):
                if not msg.attachments:
                    continue
                for att in msg.attachments:
                    mapping = {
                        "points_backup.json": DATA_FILE,
                        "ratings_backup.json": RATINGS_FILE,
                        "tickets_backup.json": TICKETS_FILE,
                        "guild_configs_backup.json": CONFIG_FILE,
                        "system_records_backup.json": EXTRA_STATE_FILE
                    }
                    target = mapping.get(att.filename)
                    if target and not os.path.exists(target):
                        await att.save(target)
    except Exception as e:
        print(f"خطأ أثناء استرجاع النسخ الاحتياطية: {e}")

async def send_log_embed(
    guild: discord.Guild,
    log_key: str,
    title: str,
    description: str,
    color: discord.Color = discord.Color.blurple()
) -> None:
    if not guild:
        return
    cfg = get_guild_config(guild)
    ch_id = cfg.get(log_key) or cfg.get("admin_action_log_channel_id", 0)
    if not ch_id:
        return
    channel = guild.get_channel(ch_id)
    if channel:
        embed = discord.Embed(title=title, description=description, color=color, timestamp=discord.utils.utcnow())
        await channel.send(embed=embed)

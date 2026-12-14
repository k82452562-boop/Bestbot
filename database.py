import json
import os
import sqlite3
import threading
import time
from typing import Any

DB_PATH = os.getenv("NEXO_DB_PATH", "nexo_system.db")
_db_lock = threading.Lock()

DEFAULT_CATEGORIES = [
    "moderation", "security", "tickets", "applications", "members",
    "roles", "promotions", "levels", "giveaways", "announcements",
    "logs", "info", "fun", "customization"
]

def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def init_db() -> None:
    with _db_lock:
        conn = get_conn()
        cur = conn.cursor()
        cur.executescript("""
        CREATE TABLE IF NOT EXISTS guild_settings (
            guild_id TEXT PRIMARY KEY,
            config_json TEXT NOT NULL,
            updated_at INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id TEXT NOT NULL,
            category TEXT NOT NULL,
            actor_id TEXT,
            target_id TEXT,
            action TEXT NOT NULL,
            details TEXT,
            created_at INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS member_stats (
            guild_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            xp INTEGER DEFAULT 0,
            level INTEGER DEFAULT 1,
            messages INTEGER DEFAULT 0,
            staff_points INTEGER DEFAULT 0,
            tickets_handled INTEGER DEFAULT 0,
            tickets_closed INTEGER DEFAULT 0,
            warns_count INTEGER DEFAULT 0,
            promotions_count INTEGER DEFAULT 0,
            name_changes INTEGER DEFAULT 0,
            notes_json TEXT DEFAULT '[]',
            PRIMARY KEY (guild_id, user_id)
        );

        CREATE TABLE IF NOT EXISTS tickets (
            channel_id TEXT PRIMARY KEY,
            guild_id TEXT NOT NULL,
            ticket_number INTEGER NOT NULL,
            category_key TEXT NOT NULL,
            author_id TEXT NOT NULL,
            claimer_id TEXT,
            status TEXT DEFAULT 'open',
            rating INTEGER DEFAULT 0,
            transcript_text TEXT DEFAULT '',
            created_at INTEGER NOT NULL,
            closed_at INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS applications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id TEXT NOT NULL,
            form_key TEXT NOT NULL,
            applicant_id TEXT NOT NULL,
            answers_json TEXT NOT NULL,
            status TEXT DEFAULT 'pending',
            reviewer_id TEXT,
            created_at INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS warnings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            moderator_id TEXT NOT NULL,
            reason TEXT NOT NULL,
            created_at INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS giveaways (
            message_id TEXT PRIMARY KEY,
            guild_id TEXT NOT NULL,
            channel_id TEXT NOT NULL,
            prize TEXT NOT NULL,
            winners_count INTEGER DEFAULT 1,
            ends_at INTEGER NOT NULL,
            ended INTEGER DEFAULT 0
        );
        """)
        conn.commit()
        conn.close()

def default_guild_config(guild_id: str, guild_name: str = "Server") -> dict:
    return {
        "guild_id": str(guild_id),
        "guild_name": guild_name,
        "prefix": "!",
        "language": "ar",
        "bot_nickname": "NEXO SYSTEM",
        "embed_color": "#2B2D31",
        "embed_footer": "NEXO SYSTEM • Enterprise Discord Infrastructure",
        "embed_thumbnail": "",
        "dashboard_roles": [],
        "readonly_roles": [],
        "section_permissions": {},
        "roles": {
            "staff_role_id": "",
            "admin_manager_role_id": "",
            "verified_role_id": "",
            "unverified_role_id": "",
            "mute_role_id": "",
            "jail_role_id": "",
            "nickname_role_id": ""
        },
        "channels": {
            "welcome_channel_id": "",
            "leave_channel_id": "",
            "announcements_channel_id": "",
            "suggestions_channel_id": "",
            "nickname_channel_id": "",
            "ticket_category_id": "",
            "apply_review_channel_id": "",
            "apply_result_channel_id": ""
        },
        "logs": {
            "general": "",
            "admin": "",
            "security": "",
            "tickets": "",
            "applications": "",
            "promotions": "",
            "penalties": "",
            "messages": "",
            "members": "",
            "roles": "",
            "channels": "",
            "bots_webhooks": "",
            "commands": "",
            "dashboard": ""
        },
        "security": {
            "enabled": True,
            "anti_role_nuke": True,
            "anti_channel_nuke": True,
            "anti_member_nuke": True,
            "anti_bot_webhook": True,
            "anti_spam": True,
            "anti_links": True,
            "anti_mass_mention": True,
            "banned_words": [],
            "max_actions_window": 3,
            "window_seconds": 12,
            "spam_limit": 5,
            "spam_seconds": 6,
            "punishment": "strip_roles",
            "whitelist_users": [],
            "whitelist_roles": [],
            "strict_lockdown": False
        },
        "tickets": {
            "counter": 0,
            "welcome_message": "مرحباً {user} في قسم **{category}**، سيتولى فريق الدعم مساعدتك قريباً.",
            "close_message": "تم إغلاق التذكرة وحفظ سجل المحادثة.",
            "enable_rating": True,
            "categories": {
                "support": {
                    "label": "الدعم الفني",
                    "description": "للاستفسارات والمساعدة العامة",
                    "emoji": "🛠️",
                    "open": True,
                    "staff_roles": [],
                    "open_roles": []
                },
                "complaints": {
                    "label": "الشكاوى والبلاغات",
                    "description": "لتقديم شكوى رسمية للإدارة",
                    "emoji": "🚨",
                    "open": True,
                    "staff_roles": [],
                    "open_roles": []
                }
            }
        },
        "applications": {
            "forms": {
                "staff": {
                    "title": "تقديم الإدارة",
                    "description": "نموذج التقديم للانضمام إلى طاقم الإدارة",
                    "open": True,
                    "required_role_id": "",
                    "accept_role_id": "",
                    "reject_role_id": "",
                    "reviewer_role_id": "",
                    "accept_message": "مبارك! تم قبول طلبك في **{guild}**.",
                    "reject_message": "نعتذر، تم رفض طلبك في **{guild}**.",
                    "questions": [
                        "ما هو اسمك وعمرك؟",
                        "ما هي خبراتك السابقة في إدارة السيرفرات؟",
                        "كم ساعة يمكنك التواجد يومياً؟"
                    ]
                }
            }
        },
        "nickname_system": {
            "enabled": True,
            "format": "{tag} | {name}",
            "tag": "NX",
            "min_len": 2,
            "max_len": 20,
            "max_changes": 3,
            "auto_approve": True,
            "allowed_roles": [],
            "forbidden_words": ["admin", "owner", "discord", "nexo"],
            "success_message": "تم اعتماد اسمك الجديد **{final_name}** ومنحك الرتبة المخصصة."
        },
        "promotions": {
            "points_per_ticket": 2,
            "points_per_apply": 2,
            "points_per_warn": 1,
            "tiers": []
        },
        "community": {
            "welcome_enabled": True,
            "welcome_message": "أهلاً بك {user} في **{guild}**! أنت العضو رقم `{count}`.",
            "leave_enabled": True,
            "leave_message": "غادر العضو **{user}** السيرفر.",
            "levels_enabled": True,
            "xp_per_message": 15,
            "auto_responses": {},
            "reaction_roles": {}
        },
        "commands_control": {
            "disabled_commands": [],
            "command_roles": {},
            "command_aliases": {},
            "custom_commands": {}
        }
    }

def get_guild_config(guild_id: str, guild_name: str = "Server") -> dict:
    init_db()
    gid = str(guild_id)
    with _db_lock:
        conn = get_conn()
        row = conn.execute("SELECT config_json FROM guild_settings WHERE guild_id = ?", (gid,)).fetchone()
        conn.close()
    base = default_guild_config(gid, guild_name)
    if row:
        try:
            saved = json.loads(row["config_json"])
            for k, v in saved.items():
                if isinstance(v, dict) and isinstance(base.get(k), dict):
                    base[k].update(v)
                else:
                    base[k] = v
        except Exception:
            pass
    return base

def save_guild_config(guild_id: str, cfg: dict) -> None:
    init_db()
    gid = str(guild_id)
    now = int(time.time())
    payload = json.dumps(cfg, ensure_ascii=False)
    with _db_lock:
        conn = get_conn()
        conn.execute(
            "INSERT INTO guild_settings (guild_id, config_json, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(guild_id) DO UPDATE SET config_json = excluded.config_json, updated_at = excluded.updated_at",
            (gid, payload, now)
        )
        conn.commit()
        conn.close()

def log_event(guild_id: str, category: str, action: str, details: str = "", actor_id: str = "", target_id: str = "") -> None:
    init_db()
    with _db_lock:
        conn = get_conn()
        conn.execute(
            "INSERT INTO audit_logs (guild_id, category, actor_id, target_id, action, details, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (str(guild_id), category, str(actor_id), str(target_id), action, details, int(time.time()))
        )
        conn.commit()
        conn.close()

def update_member_stat(guild_id: str, user_id: str, **increments: int) -> dict:
    init_db()
    gid, uid = str(guild_id), str(user_id)
    with _db_lock:
        conn = get_conn()
        conn.execute(
            "INSERT OR IGNORE INTO member_stats (guild_id, user_id) VALUES (?, ?)",
            (gid, uid)
        )
        for col, val in increments.items():
            if col in {"xp", "messages", "staff_points", "tickets_handled", "tickets_closed", "warns_count", "promotions_count", "name_changes"}:
                conn.execute(f"UPDATE member_stats SET {col} = MAX(0, {col} + ?) WHERE guild_id = ? AND user_id = ?", (int(val), gid, uid))
        row = conn.execute("SELECT * FROM member_stats WHERE guild_id = ? AND user_id = ?", (gid, uid)).fetchone()
        new_lvl = max(1, (row["xp"] // 120) + 1)
        if new_lvl != row["level"]:
            conn.execute("UPDATE member_stats SET level = ? WHERE guild_id = ? AND user_id = ?", (new_lvl, gid, uid))
        conn.commit()
        row = conn.execute("SELECT * FROM member_stats WHERE guild_id = ? AND user_id = ?", (gid, uid)).fetchone()
        conn.close()
    return dict(row)

def get_dashboard_analytics(guild_id: str) -> dict:
    init_db()
    gid = str(guild_id)
    with _db_lock:
        conn = get_conn()
        tickets_total = conn.execute("SELECT COUNT(*) c FROM tickets WHERE guild_id = ?", (gid,)).fetchone()["c"]
        tickets_open = conn.execute("SELECT COUNT(*) c FROM tickets WHERE guild_id = ? AND status = 'open'", (gid,)).fetchone()["c"]
        apps_total = conn.execute("SELECT COUNT(*) c FROM applications WHERE guild_id = ?", (gid,)).fetchone()["c"]
        apps_accepted = conn.execute("SELECT COUNT(*) c FROM applications WHERE guild_id = ? AND status = 'accepted'", (gid,)).fetchone()["c"]
        apps_rejected = conn.execute("SELECT COUNT(*) c FROM applications WHERE guild_id = ? AND status = 'rejected'", (gid,)).fetchone()["c"]
        warns_total = conn.execute("SELECT COUNT(*) c FROM warnings WHERE guild_id = ?", (gid,)).fetchone()["c"]
        promos_total = conn.execute("SELECT COALESCE(SUM(promotions_count), 0) c FROM member_stats WHERE guild_id = ?", (gid,)).fetchone()["c"]
        msgs_total = conn.execute("SELECT COALESCE(SUM(messages), 0) c FROM member_stats WHERE guild_id = ?", (gid,)).fetchone()["c"]

        top_members = [
            dict(r) for r in conn.execute(
                "SELECT user_id, xp, level, messages FROM member_stats WHERE guild_id = ? ORDER BY xp DESC LIMIT 5",
                (gid,)
            ).fetchall()
        ]
        top_staff = [
            dict(r) for r in conn.execute(
                "SELECT user_id, staff_points, tickets_handled, tickets_closed FROM member_stats WHERE guild_id = ? ORDER BY staff_points DESC LIMIT 5",
                (gid,)
            ).fetchall()
        ]
        recent_logs = [
            dict(r) for r in conn.execute(
                "SELECT category, actor_id, action, details, created_at FROM audit_logs WHERE guild_id = ? ORDER BY id DESC LIMIT 12",
                (gid,)
            ).fetchall()
        ]
        conn.close()

    return {
        "tickets_total": tickets_total,
        "tickets_open": tickets_open,
        "tickets_closed": max(0, tickets_total - tickets_open),
        "apps_total": apps_total,
        "apps_accepted": apps_accepted,
        "apps_rejected": apps_rejected,
        "apps_pending": max(0, apps_total - apps_accepted - apps_rejected),
        "warns_total": warns_total,
        "promotions_total": promos_total,
        "messages_total": msgs_total,
        "top_members": top_members,
        "top_staff": top_staff,
        "recent_logs": recent_logs
    }

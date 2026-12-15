import datetime
import json
import os
import shutil
import sqlite3
from typing import Any

DB_PATH = os.getenv("NEXO_DB_PATH", "./data/nexo_system.db")
BACKUP_DIR = os.getenv("NEXO_BACKUP_DIR", "./data/nexo_backups")

DEFAULT_GUILD_CONFIG: dict[str, Any] = {
    "prefix": ".",
    "language": "ar",
    "channel_languages": {},
    "favorite_guild": False,
    "favorite_pages": ["overview", "tickets", "security"],
    "embed_color": "#2B2D31",
    "embed_footer": "NEXO SYSTEM • Enterprise Management",
    "embed_thumbnail": "",
    "channels": {
        "logs": "",
        "announcements": "",
        "applications": "",
        "tickets": "",
        "admin_requests": "",
        "reports": "",
        "welcome": "",
        "voice_waiting": "",
        "voice_category": "",
    },
    "roles": {
        "admin": "",
        "moderator": "",
        "helper": "",
        "muted": "",
        "emergency_lock": [],
    },
    "dashboard_access": {
        "allowed_users": [],
        "allowed_roles": [],
        "member_permissions": {
            "can_edit_security": True,
            "can_edit_tickets": True,
            "can_edit_applications": True,
            "can_edit_promotions": True,
            "can_edit_events": True,
            "can_edit_logs": True,
            "can_edit_settings": True,
            "can_use_automation": True,
        },
    },
    "security": {
        "enabled": True,
        "anti_nuke": True,
        "anti_spam": True,
        "anti_flood": True,
        "anti_suspicious_accounts": True,
        "min_account_age_days": 3,
        "account_shield_wait_minutes": 0,
        "anti_suspicious_links": True,
        "anti_mass_mention": True,
        "anti_channel_nuke": True,
        "anti_role_nuke": True,
        "audit_watch": True,
        "simulation_mode": False,
        "emergency_lock": {
            "active": False,
            "reason": "",
            "duration_minutes": 30,
            "locked_by": "",
            "unlocked_by": "",
            "started_at": "",
        },
        "punishment": "strip_roles",
        "punishment_duration_minutes": 15,
        "max_actions_window": 3,
        "filter_rules": [],
        "banned_words": [],
        "banned_domains": [],
        "exempt_channels": [],
        "exempt_roles": [],
        "whitelist_users": [],
        "whitelist_roles": [],
    },
    "logs": {
        "members": "",
        "messages": "",
        "roles": "",
        "penalties": "",
        "tickets": "",
        "applications": "",
        "promotions": "",
        "points": "",
        "admin": "",
        "security": "",
        "server_settings": "",
        "events": "",
        "channels": "",
        "general": "",
    },
    "reports": {
        "auto_daily": False,
        "auto_weekly": False,
        "auto_monthly": False,
        "report_channel_id": "",
        "newspaper_channel_id": "",
    },
    "promotions": {
        "auto_enabled": False,
        "remove_previous_rank_roles": True,
        "point_awards": {
            "ticket_claim": 1, "ticket_close": 2, "warn": 1, "timeout": 2,
            "ban": 3, "kick": 1, "event_host": 3, "event_win": 2,
            "event_participation": 1, "manual_bonus": 0, "violation_penalty": -1
        },
        "rank_paths": {"junior": [], "middle": [], "senior": []},
        "tracks": []
    },
    "ticket_types": [
        {
            "id": "tkt_support",
            "name": "الدعم الفني",
            "category_id": "",
            "log_channel_id": "",
            "staff_role_ids": [],
            "first_response_minutes": 15,
            "max_open_per_user": 2,
            "priority": "normal",
            "enabled": True,
            "all_sections": True,
            "sections": [],
            "welcome_message": "مرحباً بك في تذكرة الدعم الفني، سيقوم فريق الإدارة بخدمتك قريباً.",
            "close_message": "تم إغلاق التذكرة، شكراً لتواصلك معنا.",
            "rating_message": "يرجى تقييم الخدمة من 1 إلى 5 نجوم.",
            "buttons": [
                "استلام التذكرة",
                "تحويل التذكرة",
                "إضافة عضو",
                "تصعيد التذكرة",
                "إغلاق التذكرة",
            ],
        }
    ],
    "voice_queue": {
        "enabled": False,
        "waiting_channel_id": "",
        "helper_role_ids": [],
        "auto_create_rooms": True,
        "welcome_text": "تم استقبالك في طابور الدعم الصوتي، سيقوم أحد المساعدين بالانضمام إليك.",
    },
    "applications": [],
    "admin_requests": [
        {"id": "req_leave", "label": "طلب إجازة", "emoji": "🌴", "role_ids": [], "enabled": True},
        {"id": "req_resign", "label": "طلب استقالة", "emoji": "📄", "role_ids": [], "enabled": True},
        {"id": "req_promo", "label": "طلب ترقية", "emoji": "⬆️", "role_ids": [], "enabled": True},
        {"id": "req_excuse", "label": "طلب عذر غياب", "emoji": "📝", "role_ids": [], "enabled": True},
        {"id": "req_absence", "label": "طلب غياب", "emoji": "⏳", "role_ids": [], "enabled": True},
        {"id": "req_role_change", "label": "طلب تغيير رتبة", "emoji": "🎖️", "role_ids": [], "enabled": True},
        {"id": "req_help", "label": "طلب مساعدة", "emoji": "🆘", "role_ids": [], "enabled": True},
    ],
    "events": [],
    "community": {
        "welcome_enabled": False,
        "welcome_channel_id": "",
        "welcome_message": "أهلاً بك {user} في {guild} — نحن الآن {count} عضو.",
        "leave_enabled": False,
        "leave_channel_id": "",
        "leave_message": "غادر {user} السيرفر.",
        "levels_enabled": True,
        "xp_per_message": 15,
        "xp_cooldown_seconds": 30,
        "excluded_channels": [],
        "excluded_roles": [],
        "level_roles": {},
        "level_up_message": "مبارك {user}، وصلت إلى المستوى **{level}**!",
    },
    "templates": [],
    "automations": [],
    "alerts": {
        "bot_down": {"enabled": True, "channel_id": "", "role_ids": [], "cooldown_sec": 300, "mention_everyone": False, "dm_user_id": ""},
        "send_failed": {"enabled": True, "channel_id": "", "role_ids": [], "cooldown_sec": 120, "mention_everyone": False, "dm_user_id": ""},
        "api_error": {"enabled": True, "channel_id": "", "role_ids": [], "cooldown_sec": 180, "mention_everyone": False, "dm_user_id": ""},
        "security": {"enabled": True, "channel_id": "", "role_ids": [], "cooldown_sec": 60, "mention_everyone": False, "dm_user_id": ""},
        "applications": {"enabled": True, "channel_id": "", "role_ids": [], "cooldown_sec": 60, "mention_everyone": False, "dm_user_id": ""},
        "tickets": {"enabled": True, "channel_id": "", "role_ids": [], "cooldown_sec": 60, "mention_everyone": False, "dm_user_id": ""},
        "admin_requests": {"enabled": True, "channel_id": "", "role_ids": [], "cooldown_sec": 60, "mention_everyone": False, "dm_user_id": ""},
    },
    "backup_settings": {
        "daily_enabled": True,
        "retention_days": 14,
    },
    "commands_control": {
        "disabled_commands": [],
        "custom_commands": {},
    },
}


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def _deep_merge(base: dict, override: dict) -> dict:
    out = json.loads(json.dumps(base))
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def init_db() -> None:
    os.makedirs(BACKUP_DIR, exist_ok=True)
    with _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS guild_configs (
                guild_id TEXT PRIMARY KEY,
                guild_name TEXT DEFAULT '',
                config_json TEXT NOT NULL,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS staff_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                role_title TEXT DEFAULT 'عضو طاقم',
                points INTEGER DEFAULT 0,
                tickets_handled INTEGER DEFAULT 0,
                apps_reviewed INTEGER DEFAULT 0,
                events_hosted INTEGER DEFAULT 0,
                warnings_count INTEGER DEFAULT 0,
                leave_status TEXT DEFAULT 'نشط',
                leave_reason TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(guild_id, user_id)
            );

            CREATE TABLE IF NOT EXISTS point_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                actor_id TEXT DEFAULT 'system',
                delta INTEGER NOT NULL,
                reason TEXT NOT NULL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS application_submissions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id TEXT NOT NULL,
                app_id TEXT NOT NULL,
                app_title TEXT NOT NULL,
                applicant_id TEXT NOT NULL,
                applicant_tag TEXT DEFAULT '',
                answers_json TEXT NOT NULL,
                status TEXT DEFAULT 'pending',
                reviewer_id TEXT DEFAULT '',
                review_note TEXT DEFAULT '',
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS tickets_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id TEXT NOT NULL,
                ticket_type_id TEXT DEFAULT '',
                ticket_type_name TEXT DEFAULT 'تذكرة',
                channel_id TEXT DEFAULT '',
                opener_id TEXT NOT NULL,
                claimed_by TEXT DEFAULT '',
                escalated INTEGER DEFAULT 0,
                dormant INTEGER DEFAULT 0,
                is_test INTEGER DEFAULT 0,
                rating INTEGER DEFAULT 0,
                close_reason TEXT DEFAULT '',
                messages_count INTEGER DEFAULT 0,
                status TEXT DEFAULT 'open',
                transcript_text TEXT DEFAULT '',
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                closed_at DATETIME
            );

            CREATE TABLE IF NOT EXISTS event_participants (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id TEXT NOT NULL,
                event_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                user_tag TEXT DEFAULT '',
                points_awarded INTEGER DEFAULT 0,
                joined_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(guild_id, event_id, user_id)
            );

            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id TEXT NOT NULL,
                category TEXT NOT NULL,
                action TEXT NOT NULL,
                details TEXT DEFAULT '',
                actor_id TEXT DEFAULT 'system',
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS member_levels (
                guild_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                xp INTEGER DEFAULT 0,
                level INTEGER DEFAULT 1,
                messages_count INTEGER DEFAULT 0,
                last_msg_ts REAL DEFAULT 0,
                PRIMARY KEY(guild_id, user_id)
            );

            CREATE TABLE IF NOT EXISTS punishments_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id TEXT NOT NULL,
                target_user_id TEXT NOT NULL,
                actor_id TEXT NOT NULL,
                punishment_type TEXT NOT NULL,
                duration_minutes INTEGER DEFAULT 0,
                reason TEXT DEFAULT '',
                active INTEGER DEFAULT 1,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS reports_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id TEXT NOT NULL,
                reporter_id TEXT NOT NULL,
                target_id TEXT DEFAULT '',
                category TEXT DEFAULT 'عام',
                description TEXT NOT NULL,
                assignee_id TEXT DEFAULT '',
                status TEXT DEFAULT 'open',
                resolution_note TEXT DEFAULT '',
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS admin_requests_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id TEXT NOT NULL,
                request_type TEXT NOT NULL,
                requester_id TEXT NOT NULL,
                details TEXT NOT NULL,
                status TEXT DEFAULT 'pending',
                reviewer_id TEXT DEFAULT '',
                note TEXT DEFAULT '',
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS voice_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                helper_id TEXT DEFAULT '',
                status TEXT DEFAULT 'waiting',
                wait_seconds INTEGER DEFAULT 0,
                handle_seconds INTEGER DEFAULT 0,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS dispatch_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id TEXT NOT NULL,
                dispatch_type TEXT NOT NULL,
                target_info TEXT NOT NULL,
                summary TEXT NOT NULL,
                actor_id TEXT DEFAULT 'dashboard',
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS time_machine_backups (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id TEXT NOT NULL,
                snapshot_json TEXT NOT NULL,
                roles_count INTEGER DEFAULT 0,
                channels_count INTEGER DEFAULT 0,
                size_bytes INTEGER DEFAULT 0,
                label TEXT DEFAULT 'daily',
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS member_notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id TEXT NOT NULL,
                user_id TEXT NOT NULL,
                author_id TEXT NOT NULL,
                note TEXT NOT NULL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );
            """
        )


def backup_database_file() -> str:
    os.makedirs(BACKUP_DIR, exist_ok=True)
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
    dest = os.path.join(BACKUP_DIR, f"nexo_db_{ts}.sqlite3")
    if os.path.exists(DB_PATH):
        shutil.copy2(DB_PATH, dest)
    return dest


def get_guild_config(guild_id: str, guild_name: str = "") -> dict[str, Any]:
    with _connect() as conn:
        row = conn.execute("SELECT config_json, guild_name FROM guild_configs WHERE guild_id = ?", (str(guild_id),)).fetchone()
        if not row:
            merged = json.loads(json.dumps(DEFAULT_GUILD_CONFIG))
            conn.execute(
                "INSERT INTO guild_configs (guild_id, guild_name, config_json) VALUES (?, ?, ?)",
                (str(guild_id), guild_name or f"Guild {guild_id}", json.dumps(merged, ensure_ascii=False)),
            )
            return merged
        saved = json.loads(row["config_json"])
        return _deep_merge(DEFAULT_GUILD_CONFIG, saved)


def save_guild_config(guild_id: str, config_data: dict[str, Any], guild_name: str = "") -> dict[str, Any]:
    current = get_guild_config(guild_id, guild_name)
    merged = _deep_merge(current, config_data or {})
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO guild_configs (guild_id, guild_name, config_json, updated_at)
            VALUES (?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(guild_id) DO UPDATE SET
                guild_name = CASE WHEN excluded.guild_name != '' THEN excluded.guild_name ELSE guild_configs.guild_name END,
                config_json = excluded.config_json,
                updated_at = CURRENT_TIMESTAMP
            """,
            (str(guild_id), guild_name, json.dumps(merged, ensure_ascii=False)),
        )
    return merged


def log_event(guild_id: str, category: str, action: str, details: str = "", actor_id: str = "system") -> None:
    with _connect() as conn:
        conn.execute(
            "INSERT INTO audit_logs (guild_id, category, action, details, actor_id) VALUES (?, ?, ?, ?, ?)",
            (str(guild_id), category, action, details, str(actor_id)),
        )


def adjust_staff_points(guild_id: str, user_id: str, delta: int, reason: str, actor_id: str = "dashboard") -> int:
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO staff_records (guild_id, user_id, points)
            VALUES (?, ?, ?)
            ON CONFLICT(guild_id, user_id) DO UPDATE SET
                points = MAX(0, staff_records.points + excluded.points),
                updated_at = CURRENT_TIMESTAMP
            """,
            (str(guild_id), str(user_id), int(delta)),
        )
        conn.execute(
            "INSERT INTO point_history (guild_id, user_id, actor_id, delta, reason) VALUES (?, ?, ?, ?, ?)",
            (str(guild_id), str(user_id), str(actor_id), int(delta), reason),
        )
        row = conn.execute(
            "SELECT points FROM staff_records WHERE guild_id = ? AND user_id = ?",
            (str(guild_id), str(user_id)),
        ).fetchone()
    return int(row["points"]) if row else 0


def upsert_staff_member(guild_id: str, user_id: str, data: dict[str, Any]) -> None:
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO staff_records (
                guild_id, user_id, role_title, points, leave_status, leave_reason, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(guild_id, user_id) DO UPDATE SET
                role_title = excluded.role_title,
                points = excluded.points,
                leave_status = excluded.leave_status,
                leave_reason = excluded.leave_reason,
                notes = excluded.notes,
                updated_at = CURRENT_TIMESTAMP
            """,
            (
                str(guild_id),
                str(user_id),
                str(data.get("role_title", "عضو طاقم")),
                int(data.get("points", 0)),
                str(data.get("leave_status", "نشط")),
                str(data.get("leave_reason", "")),
                str(data.get("notes", "")),
            ),
        )


def create_application_submission(
    guild_id: str, app_id: str, app_title: str, applicant_id: str, applicant_tag: str, answers: dict
) -> int:
    with _connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO application_submissions
                (guild_id, app_id, app_title, applicant_id, applicant_tag, answers_json, status)
            VALUES (?, ?, ?, ?, ?, ?, 'pending')
            """,
            (str(guild_id), str(app_id), app_title, str(applicant_id), applicant_tag, json.dumps(answers, ensure_ascii=False)),
        )
        return int(cur.lastrowid)


def review_application_submission(
    guild_id: str, sub_id: int, decision: str, reviewer_id: str, note: str = ""
) -> dict[str, Any] | None:
    status = "accepted" if decision in ("accept", "accepted", "قبول") else "rejected"
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM application_submissions WHERE id = ? AND guild_id = ?",
            (int(sub_id), str(guild_id)),
        ).fetchone()
        if not row:
            return None
        conn.execute(
            """
            UPDATE application_submissions
            SET status = ?, reviewer_id = ?, review_note = ?
            WHERE id = ? AND guild_id = ?
            """,
            (status, str(reviewer_id), note, int(sub_id), str(guild_id)),
        )
        conn.execute(
            """
            INSERT INTO staff_records (guild_id, user_id, apps_reviewed)
            VALUES (?, ?, 1)
            ON CONFLICT(guild_id, user_id) DO UPDATE SET
                apps_reviewed = staff_records.apps_reviewed + 1
            """,
            (str(guild_id), str(reviewer_id)),
        )
        return dict(row) | {"status": status, "reviewer_id": str(reviewer_id), "review_note": note}


def add_event_participant(guild_id: str, event_id: str, user_id: str, user_tag: str = "", points: int = 0) -> None:
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO event_participants (guild_id, event_id, user_id, user_tag, points_awarded)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(guild_id, event_id, user_id) DO UPDATE SET
                points_awarded = event_participants.points_awarded + excluded.points_awarded
            """,
            (str(guild_id), str(event_id), str(user_id), user_tag, int(points)),
        )


def add_message_xp(guild_id: str, user_id: str, xp_gain: int = 15) -> dict[str, int]:
    with _connect() as conn:
        row = conn.execute(
            "SELECT xp, level, messages_count FROM member_levels WHERE guild_id = ? AND user_id = ?",
            (str(guild_id), str(user_id)),
        ).fetchone()
        xp = (int(row["xp"]) if row else 0) + int(xp_gain)
        msgs = (int(row["messages_count"]) if row else 0) + 1
        level = max(1, (xp // 100) + 1)
        conn.execute(
            """
            INSERT INTO member_levels (guild_id, user_id, xp, level, messages_count)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(guild_id, user_id) DO UPDATE SET
                xp = excluded.xp,
                level = excluded.level,
                messages_count = excluded.messages_count
            """,
            (str(guild_id), str(user_id), xp, level, msgs),
        )
        return {"xp": xp, "level": level, "messages_count": msgs}


def create_time_machine_snapshot(guild_id: str, guild_name: str, roles_data: list[dict], channels_data: list[dict], label: str = "manual") -> int:
    cfg = get_guild_config(guild_id, guild_name)
    snapshot = {
        "guild_id": str(guild_id),
        "guild_name": guild_name,
        "config": cfg,
        "roles": roles_data,
        "channels": channels_data,
    }
    raw = json.dumps(snapshot, ensure_ascii=False)
    size_b = len(raw.encode("utf-8"))
    with _connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO time_machine_backups (guild_id, snapshot_json, roles_count, channels_count, size_bytes, label)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (str(guild_id), raw, len(roles_data), len(channels_data), size_b, label),
        )
        # الإبقاء على أحدث 30 نسخة وضمان حفظ فترة 14 يوماً على الأقل
        cutoff = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=14)).strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            """
            DELETE FROM time_machine_backups
            WHERE guild_id = ?
              AND created_at < ?
              AND id NOT IN (SELECT id FROM time_machine_backups WHERE guild_id = ? ORDER BY id DESC LIMIT 14)
            """,
            (str(guild_id), cutoff, str(guild_id)),
        )
        return int(cur.lastrowid)


def get_guild_overview(guild_id: str) -> dict[str, Any]:
    gid = str(guild_id)
    with _connect() as conn:
        tickets_total = conn.execute("SELECT COUNT(*) AS c FROM tickets_log WHERE guild_id = ? AND is_test = 0", (gid,)).fetchone()["c"]
        tickets_open = conn.execute(
            "SELECT COUNT(*) AS c FROM tickets_log WHERE guild_id = ? AND status = 'open' AND is_test = 0", (gid,)
        ).fetchone()["c"]
        apps_total = conn.execute("SELECT COUNT(*) AS c FROM application_submissions WHERE guild_id = ?", (gid,)).fetchone()["c"]
        apps_pending = conn.execute(
            "SELECT COUNT(*) AS c FROM application_submissions WHERE guild_id = ? AND status = 'pending'", (gid,)
        ).fetchone()["c"]
        promo_logs = conn.execute(
            "SELECT COUNT(*) AS c FROM audit_logs WHERE guild_id = ? AND category = 'promotions'", (gid,)
        ).fetchone()["c"]
        security_logs = conn.execute(
            "SELECT COUNT(*) AS c FROM audit_logs WHERE guild_id = ? AND category = 'security'", (gid,)
        ).fetchone()["c"]
        warns_total = conn.execute(
            "SELECT COUNT(*) AS c FROM punishments_log WHERE guild_id = ? AND punishment_type = 'warn'", (gid,)
        ).fetchone()["c"]
        bans_total = conn.execute(
            "SELECT COUNT(*) AS c FROM punishments_log WHERE guild_id = ? AND punishment_type = 'ban'", (gid,)
        ).fetchone()["c"]
        msgs_total = conn.execute(
            "SELECT COALESCE(SUM(messages_count), 0) AS s FROM member_levels WHERE guild_id = ?", (gid,)
        ).fetchone()["s"]

        staff_rows = [dict(r) for r in conn.execute("SELECT * FROM staff_records WHERE guild_id = ? ORDER BY points DESC", (gid,)).fetchall()]
        point_rows = [dict(r) for r in conn.execute("SELECT * FROM point_history WHERE guild_id = ? ORDER BY id DESC LIMIT 40", (gid,)).fetchall()]
        app_subs = [dict(r) for r in conn.execute("SELECT * FROM application_submissions WHERE guild_id = ? ORDER BY id DESC LIMIT 50", (gid,)).fetchall()]
        tickets_rows = [dict(r) for r in conn.execute("SELECT * FROM tickets_log WHERE guild_id = ? ORDER BY id DESC LIMIT 50", (gid,)).fetchall()]
        participants_rows = [dict(r) for r in conn.execute("SELECT * FROM event_participants WHERE guild_id = ? ORDER BY id DESC LIMIT 100", (gid,)).fetchall()]
        punishments = [dict(r) for r in conn.execute("SELECT * FROM punishments_log WHERE guild_id = ? ORDER BY id DESC LIMIT 50", (gid,)).fetchall()]
        reports = [dict(r) for r in conn.execute("SELECT * FROM reports_log WHERE guild_id = ? ORDER BY id DESC LIMIT 50", (gid,)).fetchall()]
        admin_reqs = [dict(r) for r in conn.execute("SELECT * FROM admin_requests_log WHERE guild_id = ? ORDER BY id DESC LIMIT 50", (gid,)).fetchall()]
        voice_sess = [dict(r) for r in conn.execute("SELECT * FROM voice_sessions WHERE guild_id = ? ORDER BY id DESC LIMIT 50", (gid,)).fetchall()]
        dispatches = [dict(r) for r in conn.execute("SELECT * FROM dispatch_history WHERE guild_id = ? ORDER BY id DESC LIMIT 50", (gid,)).fetchall()]
        backups = [
            {k: v for k, v in dict(r).items() if k != "snapshot_json"}
            for r in conn.execute("SELECT * FROM time_machine_backups WHERE guild_id = ? ORDER BY id DESC LIMIT 20", (gid,)).fetchall()
        ]
        recent_logs = [dict(r) for r in conn.execute("SELECT * FROM audit_logs WHERE guild_id = ? ORDER BY id DESC LIMIT 80", (gid,)).fetchall()]
        top_members = [dict(r) for r in conn.execute("SELECT * FROM member_levels WHERE guild_id = ? ORDER BY xp DESC LIMIT 15", (gid,)).fetchall()]

    return {
        "tickets_total": int(tickets_total),
        "tickets_open": int(tickets_open),
        "apps_total": int(apps_total),
        "apps_pending": int(apps_pending),
        "promotions_total": int(promo_logs),
        "security_incidents": int(security_logs),
        "warns_total": int(warns_total),
        "bans_total": int(bans_total),
        "messages_total": int(msgs_total),
        "staff": staff_rows,
        "point_history": point_rows,
        "submissions": app_subs,
        "tickets": tickets_rows,
        "event_participants": participants_rows,
        "punishments": punishments,
        "reports": reports,
        "admin_requests": admin_reqs,
        "voice_sessions": voice_sess,
        "dispatches": dispatches,
        "backups": backups,
        "recent_logs": recent_logs,
        "top_members": top_members,
    }

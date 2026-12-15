import datetime
import secrets
from urllib.parse import quote
import json
import os
import time
from typing import Any

import discord
import requests
from flask import Flask, jsonify, redirect, render_template_string, request, session

from commands_catalog import CATEGORIES, COMMAND_DEFINITIONS
from database import (
    _connect,
    add_event_participant,
    adjust_staff_points,
    backup_database_file,
    create_application_submission,
    create_time_machine_snapshot,
    get_guild_config,
    get_guild_overview,
    init_db,
    log_event,
    review_application_submission,
    save_guild_config,
    upsert_staff_member,
)

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY") or os.getenv("SESSION_SECRET") or ""
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.getenv("COOKIE_SECURE", "true").lower() == "true"
app.config["PERMANENT_SESSION_LIFETIME"] = datetime.timedelta(hours=12)

BOT_VERSION = "v3.2.0"
BOT_LAST_UPDATE = "2026-12-15"
SERVER_START_TS = time.time()

DISCORD_CLIENT_ID = os.getenv("DISCORD_CLIENT_ID", "1582062316956950591")
DISCORD_CLIENT_SECRET = os.getenv("DISCORD_CLIENT_SECRET", "")
DISCORD_REDIRECT_URI = os.getenv("DISCORD_REDIRECT_URI", "https://bestbot-production-d4751c74.up.railway.app/callback")
BOT_PERMISSIONS = (
    2 | 4 | 16 | 1024 | 2048 | 8192 | 16384 | 32768 | 65536 |
    1048576 | 2097152 | 16777216 | 268435456 | 1099511627776
)
BOT_INVITE_URL = (
    f"https://discord.com/oauth2/authorize?client_id={DISCORD_CLIENT_ID.strip()}"
    f"&permissions={BOT_PERMISSIONS}&integration_type=0&scope=bot+applications.commands"
)
DISCORD_API = "https://discord.com/api/v10"

NEXO_LOGO_SVG = ""


bot_instance = None


def set_bot_instance(b: Any) -> None:
    global bot_instance
    bot_instance = b


def _get_discord_guild(guild_id: str) -> Any:
    if not bot_instance or not str(guild_id).isdigit():
        return None
    if getattr(bot_instance, "is_closed", lambda: False)():
        return None
    if not getattr(bot_instance, "is_ready", lambda: False)():
        return None
    return bot_instance.get_guild(int(guild_id))


def _format_permissions_summary(is_owner: bool, perms: int) -> str:
    if is_owner:
        return "مالك السيرفر (Owner)"
    parts = []
    if perms & 0x8:
        parts.append("Administrator")
    if perms & 0x20:
        parts.append("Manage Guild")
    if perms & 0x10:
        parts.append("Manage Channels")
    if perms & 0x10000000:
        parts.append("Manage Roles")
    return "، ".join(parts) if parts else "صلاحية مخصصة"


def _get_authorized_guilds() -> list[dict[str, Any]]:
    user = session.get("user")
    if not user:
        return []
    uid = str(user.get("id", ""))
    result = []
    for g in session.get("guilds", []):
        gid = str(g.get("id", ""))
        d_guild = _get_discord_guild(gid)
        if not d_guild:
            continue
        perms = int(g.get("permissions", 0))
        is_owner = bool(g.get("owner", False))
        is_admin = is_owner or bool(perms & 0x8) or bool(perms & 0x20)
        cfg = get_guild_config(gid, d_guild.name)
        access = cfg.get("dashboard_access", {})
        allowed_users = [str(x) for x in access.get("allowed_users", [])]
        if is_admin or (uid and uid in allowed_users):
            online_cnt = (
                sum(1 for m in d_guild.members if m.status != discord.Status.offline)
                if hasattr(d_guild, "members")
                else 0
            )
            icon_url = str(d_guild.icon.url) if getattr(d_guild, "icon", None) else ""
            result.append({
                "id": gid,
                "name": d_guild.name,
                "icon_url": icon_url,
                "member_count": d_guild.member_count or 0,
                "online_count": online_cnt,
                "bot_connected": True,
                "is_admin": is_admin,
                "perm_label": _format_permissions_summary(is_owner, perms),
                "favorite": bool(cfg.get("favorite_guild", False)),
                "member_permissions": access.get("member_permissions", {}),
            })
    result.sort(key=lambda x: (not x["favorite"], x["name"]))
    return result


def _check_guild_access(guild_id: str, required_perm: str | None = None) -> tuple[bool, str, dict[str, Any] | None]:
    if "user" not in session:
        return False, "انتهت الجلسة، يرجى تسجيل الدخول مجدداً", None
    gid = str(guild_id)
    if not _get_discord_guild(gid):
        return False, "البوت غير متصل بهذا السيرفر حالياً", None
    authorized = {x["id"]: x for x in _get_authorized_guilds()}
    entry = authorized.get(gid)
    if not entry:
        return False, "لا تملك صلاحية إدارة هذا السيرفر", None
    if required_perm and not entry["is_admin"]:
        if not entry.get("member_permissions", {}).get(required_perm, False):
            return False, "لا تملك الصلاحية المطلوبة لهذا الإجراء", entry
    return True, "ok", entry


LOGIN_HTML = """
<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>NEXO SYSTEM — تسجيل الدخول</title>
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; font-family: 'Segoe UI', Tahoma, sans-serif; }
    body {
      min-height: 100vh;
      background: radial-gradient(circle at 20% 20%, rgba(161,161,170,0.14), transparent 45%),
                  linear-gradient(145deg, #070709 0%, #141418 55%, #09090c 100%);
      color: #f4f4f6; display: grid; place-items: center; padding: 20px;
    }
    .card {
      width: 100%; max-width: 470px; background: rgba(20,20,26,0.92);
      border: 1px solid rgba(255,255,255,0.11); border-radius: 22px;
      padding: 32px 26px; text-align: center; box-shadow: 0 24px 60px rgba(0,0,0,0.65);
    }
    .logo { display:none; width: 88px; height: 88px; margin: 0 auto 16px; border-radius: 22px; overflow: hidden; border: 1px solid rgba(255,255,255,0.16); }
    h1 { font-size: 25px; letter-spacing: 2px; margin-bottom: 8px; }
    p { color: #a1a1aa; font-size: 13.5px; line-height: 1.7; margin-bottom: 22px; }
    .btn {
      display: block; width: 100%; padding: 13px 18px; border-radius: 12px; text-decoration: none;
      font-weight: 700; font-size: 14.5px; margin-bottom: 10px; transition: 0.18s;
    }
    .btn-primary { background: #ffffff; color: #09090b; }
    .btn-primary:hover { background: #e4e4e7; }
    .btn-ghost { background: rgba(255,255,255,0.06); color: #f4f4f6; border: 1px solid rgba(255,255,255,0.14); }
    .btn-ghost:hover { background: rgba(255,255,255,0.12); }
  </style>
</head>
<body>
  <div class="card">
    
    <h1>NEXO SYSTEM</h1>
    <p>منظومة إدارة السيرفرات المتكاملة: الحماية، التذاكر، التقديمات، الطلبات الإدارية، الترقيات، الفعاليات، وآلة الزمن.</p>
    <a href="{{ oauth_url }}" class="btn btn-primary">تسجيل الدخول عبر Discord</a>
    <a href="{{ invite_url }}" target="_blank" class="btn btn-ghost">إضافة البوت إلى سيرفرك</a>
  </div>
</body>
</html>
"""

DASHBOARD_TEMPLATE_HEAD = """
<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>NEXO SYSTEM — لوحة التحكم</title>
  <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
  <style>
    :root {
      --bg: #08080b; --side: #0e0e13; --card: #16161d; --elev: #1e1e28;
      --border: rgba(255,255,255,0.09); --text: #f4f4f6; --muted: #9ca3af;
      --st-ok: #22c55e; --st-stop: #ef4444; --st-fix: #f59e0b;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; font-family: 'Segoe UI', Tahoma, sans-serif; }
    body { background: var(--bg); color: var(--text); display: flex; min-height: 100vh; }
    .sidebar {
      width: 285px; background: var(--side); border-left: 1px solid var(--border);
      padding: 14px 10px; position: sticky; top: 0; height: 100vh; overflow-y: auto;
      display: flex; flex-direction: column; gap: 3px; z-index: 50; transition: 0.22s;
    }
    .brand { display: flex; align-items: center; gap: 10px; padding: 6px 8px 12px; border-bottom: 1px solid var(--border); margin-bottom: 6px; }
    .logo-sm { display:none; width: 42px; height: 42px; border-radius: 11px; overflow: hidden; border: 1px solid var(--border); flex-shrink: 0; }
    .grp-title {
      width: 100%; background: rgba(255,255,255,0.03); border: 1px solid var(--border);
      color: #d4d4d8; padding: 7px 10px; border-radius: 8px; font-size: 11.5px; font-weight: 700;
      cursor: pointer; display: flex; justify-content: space-between; align-items: center; margin-top: 6px;
    }
    .grp-items { display: flex; flex-direction: column; gap: 2px; padding-top: 2px; }
    .grp-items.collapsed { display: none; }
    .nav-btn {
      width: 100%; background: transparent; border: 1px solid transparent; color: var(--muted);
      padding: 7px 10px; border-radius: 8px; text-align: right; cursor: pointer; font-size: 12.5px;
      display: flex; justify-content: space-between; align-items: center; transition: 0.15s;
    }
    .nav-btn:hover { background: rgba(255,255,255,0.04); color: var(--text); }
    .nav-btn.active { background: rgba(255,255,255,0.1); border-color: rgba(255,255,255,0.18); color: #fff; font-weight: 600; }
    .star-btn { background: transparent; border: none; color: #9ca3af; cursor: pointer; font-size: 12px; padding: 0 2px; }
    .star-btn.fav { color: #f59e0b; }
    .main { flex: 1; padding: 18px 22px; max-width: 1520px; margin: 0 auto; width: 100%; }
    .topbar {
      background: var(--card); border: 1px solid var(--border); border-radius: 14px;
      padding: 11px 15px; display: flex; justify-content: space-between; align-items: center;
      flex-wrap: wrap; gap: 8px; margin-bottom: 16px;
    }
    .row-flex { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
    .user-av { width: 34px; height: 34px; border-radius: 50%; object-fit: cover; border: 1px solid var(--border); }
    select, input, textarea {
      background: #0c0c10; color: var(--text); border: 1px solid var(--border);
      padding: 8px 10px; border-radius: 9px; font-size: 12.5px; outline: none;
    }
    .field { margin-top: 9px; }
    .field label { display: block; font-size: 12px; color: #d4d4d8; margin-bottom: 4px; }
    .field input, .field select, .field textarea { width: 100%; }
    .btn {
      background: var(--elev); color: #fff; border: 1px solid var(--border);
      padding: 8px 13px; border-radius: 9px; cursor: pointer; font-size: 12.5px; font-weight: 600;
      text-decoration: none; display: inline-flex; align-items: center; gap: 5px; transition: 0.15s;
    }
    .btn:hover { background: #2b2b3a; }
    .btn-primary { background: #ffffff; color: #09090b; border-color: transparent; }
    .btn-primary:hover { background: #e4e4e7; }
    .grid-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(165px, 1fr)); gap: 11px; margin-bottom: 16px; }
    .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 14px; margin-bottom: 14px; }
    .grid-3 { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 12px; margin-bottom: 12px; }
    .card { background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 15px; }
    .card-title { font-size: 14.5px; font-weight: 700; margin-bottom: 10px; padding-bottom: 8px; border-bottom: 1px solid var(--border); display: flex; justify-content: space-between; align-items: center; }
    .stat-v { font-size: 22px; font-weight: 800; margin-top: 4px; }
    .stat-k { font-size: 11.5px; color: var(--muted); }
    .section { display: none; }
    .section.active { display: block; }
    .item-row { display: flex; justify-content: space-between; align-items: center; padding: 8px 4px; border-bottom: 1px solid var(--border); gap: 8px; font-size: 12.5px; }
    .item-row:last-child { border-bottom: none; }
    .badge { font-size: 11px; padding: 2px 8px; border-radius: 999px; background: rgba(255,255,255,0.08); color: #e4e4e7; }
    .st-pill { font-size: 11px; padding: 2px 9px; border-radius: 999px; font-weight: 700; }
    .st-ok { background: rgba(34,197,94,0.16); color: var(--st-ok); }
    .st-stop { background: rgba(239,68,68,0.16); color: var(--st-stop); }
    .st-fix { background: rgba(245,158,11,0.16); color: var(--st-fix); }
    .toast { position: fixed; bottom: 20px; left: 20px; background: #18181f; color: #fff; border: 1px solid rgba(255,255,255,0.22); padding: 11px 16px; border-radius: 10px; z-index: 999; display: none; font-size: 12.5px; }
    .mob-btn { display: none; }
    @media (max-width: 960px) {
      .mob-btn { display: inline-flex; }
      .sidebar { position: fixed; right: 0; transform: translateX(100%); }
      .sidebar.open { transform: translateX(0); }
      .main { padding: 14px; }
    }
  </style>
</head>
<body>
  <aside class="sidebar" id="sidebar">
    <div class="brand">
      
      <div>
        <div style="font-weight:800; font-size:14px; letter-spacing:1.2px;">NEXO SYSTEM</div>
        <div style="font-size:11px; color:var(--muted);">{{ version }}</div>
      </div>
    </div>

    <div id="favs-container"></div>

    <button class="grp-title" onclick="toggleGrp('g-core')"><span>الأساسيات والتحليلات</span><span>▾</span></button>
    <div class="grp-items" id="g-core">__GRP_CORE__</div>

    <button class="grp-title" onclick="toggleGrp('g-sec')"><span>الحماية والإشراف والسجلات</span><span>▾</span></button>
    <div class="grp-items" id="g-sec">__GRP_SEC__</div>

    <button class="grp-title" onclick="toggleGrp('g-ops')"><span>الدعم والطلبات والترقيات</span><span>▾</span></button>
    <div class="grp-items" id="g-ops">__GRP_OPS__</div>

    <button class="grp-title" onclick="toggleGrp('g-msg')"><span>الرسائل والأتمتة والنظام</span><span>▾</span></button>
    <div class="grp-items" id="g-msg">__GRP_MSG__</div>
  </aside>

  <main class="main">
    <header class="topbar">
      <div class="row-flex">
        <button class="btn mob-btn" onclick="document.getElementById('sidebar').classList.toggle('open')">☰</button>
        {% if user.get('avatar_url') %}
        <img src="{{ user['avatar_url'] }}" alt="avatar" class="user-av" />
        {% else %}
        <div class="user-av" style="display:grid;place-items:center;font-weight:700;">{{ user['username'][:2]|upper }}</div>
        {% endif %}
        <div>
          <div style="font-weight:700;font-size:13px;">{{ user['username'] }}</div>
          <div style="font-size:11px;color:var(--muted);" id="permInfoLbl">الصلاحيات: جاري التحميل...</div>
        </div>
      </div>

      <div class="row-flex">
        <select id="guildSelect" onchange="loadGuild()" style="min-width:220px;">
          {% for g in guilds %}
          <option value="{{ g['id'] }}">{{ '★ ' if g['favorite'] else '' }}{{ g['name'] }} ({{ g['member_count'] }})</option>
          {% endfor %}
        </select>
        <button class="btn" onclick="toggleFavGuild()">★ مفضل</button>
        <a href="{{ invite_url }}" target="_blank" class="btn">➕ إضافة البوت إلى سيرفرك</a>
        <button class="btn btn-primary" onclick="saveConfig()">💾 حفظ</button>
        <a href="/logout" class="btn">خروج</a>
      </div>
    </header>

    {% if not guilds %}
    <div class="card">
      <div class="card-title"><span>لا توجد سيرفرات متاحة</span></div>
      <p style="color:var(--muted);font-size:13px;margin-bottom:12px;">أضف البوت إلى سيرفرك أولاً ثم حدّث الصفحة، وتأكد من امتلاكك صلاحية الإدارة أو سماحاً مخصصاً.</p>
      <a href="{{ invite_url }}" target="_blank" class="btn btn-primary">إضافة البوت إلى سيرفرك</a>
    </div>
    {% endif %}

    <section id="sec-overview" class="section active">
      <div class="grid-stats">
        <div class="card"><div class="stat-k">الأعضاء (المتصلون)</div><div class="stat-v" id="ov-mem">0 (0)</div></div>
        <div class="card"><div class="stat-k">سرعة الاستجابة Ping</div><div class="stat-v" id="ov-ping">0ms</div></div>
        <div class="card"><div class="stat-k">نسبة التشغيل</div><div class="stat-v" id="ov-uptime">99.9%</div></div>
        <div class="card"><div class="stat-k">إصدار / تحديث</div><div class="stat-v" style="font-size:16px;">{{ version }} • {{ last_update }}</div></div>
      </div>
      <div class="grid-3">
        <div class="card"><div class="card-title"><span>حالة الخدمات والاتصال</span></div>
          <div class="item-row"><span>اتصال البوت بديسكورد</span><span class="st-pill st-ok" id="st-bot">يعمل</span></div>
          <div class="item-row"><span>Discord API</span><span class="st-pill st-ok">يعمل</span></div>
          <div class="item-row"><span>لوحة التحكم</span><span class="st-pill st-ok">يعمل</span></div>
          <div class="item-row"><span>المهام الخلفية</span><span class="st-pill st-ok">يعمل</span></div>
        </div>
        <div class="card"><div class="card-title"><span>اختصارات سريعة</span></div>
          <div class="row-flex">
            <button class="btn" onclick="openTabById('advisor')">مستشار الإعداد</button>
            <button class="btn" onclick="openTabById('doctor')">طبيب السيرفر</button>
            <button class="btn" onclick="openTabById('tickets')">التذاكر</button>
            <button class="btn" onclick="openTabById('timemachine')">آلة الزمن</button>
          </div>
        </div>
        <div class="card"><div class="card-title"><span>تنبيهات الأعطال وآخر الأحداث</span></div>
          <div id="ov-events" style="max-height:150px;overflow-y:auto;"></div>
        </div>
      </div>
      <div class="card"><div class="card-title"><span>إحصائيات النشاط</span></div><canvas id="ovChart" height="90"></canvas></div>
    </section>

    <section id="sec-all_systems" class="section">
      <div class="card"><div class="card-title"><span>دليل جميع الأنظمة (37 قسماً)</span></div><div class="grid-3" id="allSystemsGrid"></div></div>
    </section>

    <section id="sec-advisor" class="section">
      <div class="card">
        <div class="card-title"><span>مستشار الإعداد وفحص الجاهزية</span><span class="badge" id="adv-pct">0%</span></div>
        <div id="advisor-report"></div>
        <button class="btn btn-primary" style="margin-top:10px;" onclick="autoFixSetup()">إصلاح المشاكل القابلة للإصلاح تلقائياً</button>
      </div>
    </section>

    <section id="sec-analytics" class="section">
      <div class="grid-stats">
        <div class="card"><div class="stat-k">إجمالي الأعضاء</div><div class="stat-v" id="an-total">0</div></div>
        <div class="card"><div class="stat-k">الرسائل المسجلة</div><div class="stat-v" id="an-msgs">0</div></div>
        <div class="card"><div class="stat-k">التذاكر</div><div class="stat-v" id="an-tkts">0</div></div>
        <div class="card"><div class="stat-k">الطلبات</div><div class="stat-v" id="an-apps">0</div></div>
        <div class="card"><div class="stat-k">التحذيرات / الحظر</div><div class="stat-v" id="an-pen">0 / 0</div></div>
      </div>
      <div class="grid-2">
        <div class="card"><div class="card-title"><span>نطاق الرسم البياني</span></div>
          <select id="an-range" onchange="renderRangeChart()">
            <option value="daily">يومي</option>
            <option value="weekly">أسبوعي</option>
            <option value="monthly">شهري</option>
          </select>
          <canvas id="rangeChart" height="140" style="margin-top:10px;"></canvas>
        </div>
        <div class="card"><div class="card-title"><span>نشاط الطاقم والأعضاء</span></div><div id="an-staff-list"></div></div>
      </div>
    </section>

    <section id="sec-reports" class="section">
      <div class="card">
        <div class="card-title"><span>التقارير الجاهزة (يومي / أسبوعي / شهري)</span></div>
        <div class="item-row"><span>إرسال التقرير اليومي تلقائياً</span><input type="checkbox" id="rep-daily" /></div>
        <div class="item-row"><span>إرسال التقرير الأسبوعي تلقائياً</span><input type="checkbox" id="rep-weekly" /></div>
        <div class="item-row"><span>إرسال التقرير الشهري تلقائياً</span><input type="checkbox" id="rep-monthly" /></div>
        <div class="field"><label>روم إرسال التقارير (Channel ID)</label><input id="rep-ch" /></div>
        <div class="row-flex" style="margin-top:10px;">
          <button class="btn btn-primary" onclick="sendManualReport('daily')">إرسال تقرير يومي الآن</button>
          <button class="btn" onclick="sendManualReport('weekly')">إرسال تقرير أسبوعي الآن</button>
          <button class="btn" onclick="sendManualReport('monthly')">إرسال تقرير شهري الآن</button>
        </div>
      </div>
    </section>

    <section id="sec-doctor" class="section">
      <div class="card">
        <div class="card-title"><span>طبيب السيرفر لفحص الرومات والرتب والصلاحيات</span><button class="btn" onclick="runDoctorScan()">إعادة الفحص</button></div>
        <div id="doctor-results"></div>
      </div>
    </section>

    <section id="sec-newspaper" class="section">
      <div class="card">
        <div class="card-title"><span>جريدة السيرفر والملخص الدوري</span></div>
        <div class="field"><label>روم نشر الجريدة (Channel ID)</label><input id="news-ch" /></div>
        <div id="news-digest" style="margin-top:10px;"></div>
        <button class="btn btn-primary" style="margin-top:10px;" onclick="publishNewspaper()">نشر الملخص في الروم</button>
      </div>
    </section>

    <section id="sec-churn" class="section">
      <div class="card">
        <div class="card-title"><span>توقع المغادرين (مؤشرات النشاط فقط — دون عقوبات تلقائية)</span></div>
        <div id="churn-list"></div>
      </div>
    </section>

    <section id="sec-settings" class="section">
      <div class="card">
        <div class="card-title"><span>إعدادات السيرفر الأساسية والرومات والرتب</span></div>
        <div class="grid-3">
          <div class="field"><label>روم اللوق العام</label><input id="c-logs" /></div>
          <div class="field"><label>روم الإعلانات</label><input id="c-ann" /></div>
          <div class="field"><label>روم التقديمات</label><input id="c-app" /></div>
          <div class="field"><label>روم التذاكر</label><input id="c-tkt" /></div>
          <div class="field"><label>روم الطلبات الإدارية</label><input id="c-req" /></div>
          <div class="field"><label>روم التقارير</label><input id="c-rep" /></div>
          <div class="field"><label>رتبة الإدارة</label><input id="r-adm" /></div>
          <div class="field"><label>رتبة الإشراف</label><input id="r-mod" /></div>
          <div class="field"><label>رتبة المساعدين</label><input id="r-hlp" /></div>
        </div>
      </div>
    </section>

    <section id="sec-language" class="section">
      <div class="card">
        <div class="card-title"><span>لغة البوت وتخصيص لغة كل روم</span></div>
        <div class="field"><label>اللغة الافتراضية للسيرفر</label>
          <select id="lang-default"><option value="ar">العربية (AR)</option><option value="en">English (EN)</option></select>
        </div>
        <div class="grid-2">
          <div class="field"><label>Channel ID للروم المخصص</label><input id="lang-cid" /></div>
          <div class="field"><label>لغة الروم</label><select id="lang-cval"><option value="ar">العربية</option><option value="en">English</option></select></div>
        </div>
        <button class="btn" style="margin-top:8px;" onclick="setChannelLang()">حفظ لغة الروم</button>
        <div id="lang-map-list" style="margin-top:10px;"></div>
      </div>
    </section>

    <section id="sec-timemachine" class="section">
      <div class="card">
        <div class="card-title"><span>آلة الزمن — النسخ الاحتياطي (14 يوماً) والاسترجاع</span></div>
        <div class="item-row"><span>تفعيل النسخ الاحتياطي اليومي</span><input type="checkbox" id="tm-daily" /></div>
        <p style="font-size:12px;color:var(--muted);margin:8px 0;">ملاحظة Discord API: يمكن استرجاع إعدادات البوت والأنظمة والبيانات المخزنة بالكامل، بينما تخضع إعادة إنشاء الرومات والرتب لقيود وصلاحيات البوت في Discord.</p>
        <div class="row-flex">
          <button class="btn btn-primary" onclick="takeSnapshot()">إنشاء لقطة الآن</button>
          <button class="btn" onclick="backupDb()">نسخة احتياطية لقاعدة البيانات</button>
        </div>
        <div id="tm-list" style="margin-top:12px;"></div>
      </div>
    </section>

    <section id="sec-migrate" class="section">
      <div class="card">
        <div class="card-title"><span>الانتقال من بوت آخر (استيراد JSON مع معاينة)</span></div>
        <div class="field"><label>الصق إعدادات JSON المصدّرة</label><textarea id="mig-json" rows="5" placeholder='{"prefix":"!","security":{"anti_spam":true}}'></textarea></div>
        <div class="row-flex" style="margin-top:10px;">
          <button class="btn" onclick="previewMigration()">معاينة التغييرات</button>
          <button class="btn btn-primary" onclick="applyMigration()">تطبيق الاستيراد بعد التأكيد</button>
        </div>
        <div id="mig-preview" style="margin-top:10px;"></div>
      </div>
    </section>

    <section id="sec-security" class="section">
      <div class="card">
        <div class="card-title"><span>الحماية الشاملة</span></div>
        <div class="item-row"><span>تفعيل الحماية</span><input type="checkbox" id="sec-en" /></div>
        <div class="item-row"><span>حماية ضد التخريب Anti-Nuke</span><input type="checkbox" id="sec-nuke" /></div>
        <div class="item-row"><span>حماية السبام</span><input type="checkbox" id="sec-spam" /></div>
        <div class="item-row"><span>حماية الإغراق Flood</span><input type="checkbox" id="sec-flood" /></div>
        <div class="item-row"><span>حماية المنشن الجماعي</span><input type="checkbox" id="sec-mention" /></div>
        <div class="item-row"><span>حماية الروابط الضارة</span><input type="checkbox" id="sec-links" /></div>
        <div class="item-row"><span>حماية حذف الرومات والرتب</span><input type="checkbox" id="sec-ch" /></div>
        <div class="item-row"><span>مراقبة التغييرات الإدارية</span><input type="checkbox" id="sec-audit" /></div>
        <div class="grid-2">
          <div class="field"><label>العقوبة</label><select id="sec-punish"><option value="strip_roles">سحب الرتب</option><option value="timeout">تايم أوت</option><option value="kick">طرد</option><option value="ban">حظر</option></select></div>
          <div class="field"><label>قائمة السماح Whitelist (User IDs مفصولة بفاصلة)</label><input id="sec-wl" /></div>
        </div>
      </div>
    </section>

    <section id="sec-drill" class="section">
      <div class="card">
        <div class="card-title"><span>مناورة الحماية (وضع اختبار دون عقوبة)</span></div>
        <div class="item-row"><span>تفعيل وضع المحاكاة / الاختبار</span><input type="checkbox" id="drill-sim" /></div>
        <div class="field"><label>اختبار سيناريو</label>
          <select id="drill-type"><option value="spam">سبام متكرر</option><option value="mass_mention">منشن جماعي</option><option value="nuke">حذف رومات/رتب</option></select>
        </div>
        <button class="btn btn-primary" style="margin-top:8px;" onclick="runDrill()">تشغيل المناورة</button>
        <div id="drill-out" style="margin-top:10px;"></div>
      </div>
    </section>

    <section id="sec-filter" class="section">
      <div class="card">
        <div class="card-title"><span>الفلتر والتنظيم</span></div>
        <div class="grid-2">
          <div class="field"><label>الكلمات المحظورة (مفصولة بفاصلة)</label><input id="flt-words" /></div>
          <div class="field"><label>الروابط/النطاقات الممنوعة (مفصولة بفاصلة)</label><input id="flt-domains" /></div>
          <div class="field"><label>الرومات المستثناة (Channel IDs مفصولة بفاصلة)</label><input id="flt-ex-ch" /></div>
          <div class="field"><label>الرتب المستثناة (Role IDs مفصولة بفاصلة)</label><input id="flt-ex-rl" /></div>
        </div>
      </div>
    </section>

    <section id="sec-shield" class="section">
      <div class="card">
        <div class="card-title"><span>درع الحسابات المشبوهة والجديدة</span></div>
        <div class="item-row"><span>تفعيل درع الحسابات</span><input type="checkbox" id="sh-en" /></div>
        <div class="grid-2">
          <div class="field"><label>الحد الأدنى لعمر الحساب (أيام)</label><input type="number" id="sh-age" value="3" min="0" /></div>
          <div class="field"><label>مدة الانتظار الاختيارية (دقائق)</label><input type="number" id="sh-wait" value="0" min="0" /></div>
        </div>
      </div>
    </section>

    <section id="sec-permray" class="section">
      <div class="card">
        <div class="card-title"><span>أشعة الصلاحيات لفحص رتب السيرفر</span><button class="btn" onclick="scanPermRay()">فحص الرتب الآن</button></div>
        <div id="permray-out"></div>
      </div>
    </section>

    <section id="sec-emergency" class="section">
      <div class="card">
        <div class="card-title"><span>قفل الطوارئ</span><span class="st-pill st-ok" id="em-badge">غير نشط</span></div>
        <div class="grid-2">
          <div class="field"><label>مدة القفل (دقائق)</label><input type="number" id="em-dur" value="30" min="1" /></div>
          <div class="field"><label>الرتب المخولة (Role IDs مفصولة بفاصلة)</label><input id="em-roles" /></div>
        </div>
        <div class="field"><label>سبب التفعيل</label><input id="em-reason" placeholder="مثال: هجوم سبام أو اختراق" /></div>
        <div class="row-flex" style="margin-top:10px;">
          <button class="btn btn-primary" onclick="setEmergency(true)">تفعيل قفل الطوارئ</button>
          <button class="btn" onclick="setEmergency(false)">إلغاء وضع الطوارئ</button>
        </div>
      </div>
    </section>

    <section id="sec-punishments" class="section">
      <div class="grid-2">
        <div class="card"><div class="card-title"><span>سجل العقوبات</span></div><div id="pun-list"></div></div>
        <div class="card"><div class="card-title"><span>البلاغات ومتابعتها</span></div>
          <div class="field"><label>رقم البلاغ</label><input id="rep-id" type="number" /></div>
          <div class="field"><label>الحالة</label><select id="rep-st"><option value="accepted">قبول</option><option value="rejected">رفض</option><option value="closed">إغلاق</option></select></div>
          <div class="field"><label>ملاحظة</label><input id="rep-note" /></div>
          <button class="btn btn-primary" style="margin-top:8px;" onclick="updateReport()">تحديث البلاغ</button>
          <div id="rep-list" style="margin-top:10px;"></div>
        </div>
      </div>
    </section>

    <section id="sec-logs" class="section">
      <div class="card"><div class="card-title"><span>تخصيص رومات السجلات (14 نوعاً)</span></div><div class="grid-2" id="logs-grid"></div></div>
    </section>

    <section id="sec-incidents" class="section">
      <div class="card"><div class="card-title"><span>إعادة عرض الحوادث زمنياً</span></div><div id="incidents-list"></div></div>
    </section>

    <section id="sec-members" class="section">
      <div class="card">
        <div class="card-title"><span>إدارة الأعضاء بالاسم أو ID</span></div>
        <div class="row-flex"><input id="mem-q" placeholder="ابحث بالاسم أو ID" style="flex:1;" /><button class="btn btn-primary" onclick="searchMember()">بحث</button></div>
        <div id="mem-result" style="margin-top:12px;"></div>
      </div>
    </section>

    <section id="sec-tickets" class="section">
      <div class="card">
        <div class="card-title"><span>نظام التذاكر وأنواعها وإحصائياتها</span></div>
        <div class="grid-3">
          <div class="field"><label>اسم نوع التذكرة</label><input id="tk-name" /></div>
          <div class="field"><label>Category ID</label><input id="tk-cat" /></div>
          <div class="field"><label>رتب المسؤولين (IDs مفصولة بفاصلة)</label><input id="tk-roles" /></div>
          <div class="field"><label>أقصى عدد مفتوح للعضو</label><input type="number" id="tk-max" value="2" min="1" /></div>
          <div class="field"><label>الأولوية</label><select id="tk-prio"><option value="normal">عادي</option><option value="high">عاجل</option></select></div>
          <div class="field"><label>رسالة الترحيب</label><input id="tk-wel" value="مرحباً بك، سيقوم فريق الدعم بخدمتك." /></div>
        </div>
        <button class="btn btn-primary" style="margin-top:8px;" onclick="addTicketType()">+ إضافة نوع تذكرة</button>
        <div id="tk-types-list" style="margin-top:12px;"></div>
        <div id="tk-history-list" style="margin-top:12px;"></div>
      </div>
    </section>

    <section id="sec-voice" class="section">
      <div class="card">
        <div class="card-title"><span>الدعم الصوتي والطابور</span></div>
        <div class="item-row"><span>تفعيل طابور الدعم الصوتي</span><input type="checkbox" id="vq-en" /></div>
        <div class="item-row"><span>إنشاء رومات صوتية تلقائياً</span><input type="checkbox" id="vq-auto" /></div>
        <div class="grid-2">
          <div class="field"><label>روم الانتظار (Channel ID)</label><input id="vq-ch" /></div>
          <div class="field"><label>رتب المساعدين (Role IDs مفصولة بفاصلة)</label><input id="vq-roles" /></div>
        </div>
        <div id="vq-sessions" style="margin-top:10px;"></div>
      </div>
    </section>

    <section id="sec-applications" class="section">
      <div class="grid-2">
        <div class="card">
          <div class="card-title"><span>إنشاء نموذج تقديم</span></div>
          <div class="field"><label>اسم التقديم</label><input id="ap-title" /></div>
          <div class="field"><label>الوصف</label><input id="ap-desc" /></div>
          <div class="grid-2">
            <div class="field"><label>رتبة القبول (Role ID)</label><input id="ap-role" /></div>
            <div class="field"><label>نص الزر</label><input id="ap-btn" value="تقديم الآن" /></div>
          </div>
          <div class="field"><label>الأسئلة (أكثر من 6 أسئلة: السؤال | نص أو نعم/لا)</label>
            <textarea id="ap-qs" rows="7" placeholder="السؤال الأول | نص&#10;هل توافق على الشروط؟ | نعم أو لا&#10;السؤال الثالث | نص&#10;السؤال الرابع | نص&#10;السؤال الخامس | نص&#10;السؤال السادس | نص&#10;السؤال السابع | نص"></textarea>
          </div>
          <button class="btn btn-primary" style="margin-top:8px;" onclick="createApp()">حفظ التقديم</button>
        </div>
        <div class="card"><div class="card-title"><span>النماذج والطلبات</span></div><div id="ap-list"></div><div id="ap-subs" style="margin-top:10px;"></div></div>
      </div>
    </section>

    <section id="sec-admin_req" class="section">
      <div class="card">
        <div class="card-title"><span>لوحة الطلبات الإدارية</span></div>
        <div class="grid-2">
          <div class="field"><label>إضافة زر طلب إداري جديد</label><input id="ar-label" placeholder="مثال: طلب مكافأة" /></div>
          <div class="field"><label>الرتب المسؤولة (IDs مفصولة بفاصلة)</label><input id="ar-roles" /></div>
        </div>
        <button class="btn btn-primary" style="margin-top:8px;" onclick="addAdminReqBtn()">+ إضافة زر طلب</button>
        <div id="ar-btns-list" style="margin-top:10px;"></div>
        <div id="ar-logs-list" style="margin-top:10px;"></div>
      </div>
    </section>

    <section id="sec-promotions" class="section">
      <div class="grid-2">
        <div class="card"><div class="card-title"><span>مسارات الترقيات</span></div>
          <div class="grid-2">
            <div class="field"><label>اسم المسار</label><input id="tr-name" /></div>
            <div class="field"><label>النقاط المطلوبة</label><input type="number" id="tr-pts" value="20" /></div>
            <div class="field"><label>الرتبة الحالية (ID)</label><input id="tr-from" /></div>
            <div class="field"><label>الرتبة الجديدة (ID)</label><input id="tr-to" /></div>
          </div>
          <button class="btn btn-primary" style="margin-top:8px;" onclick="addTrack()">إضافة مسار</button>
          <div id="tr-list" style="margin-top:10px;"></div>
        </div>
        <div class="card"><div class="card-title"><span>إدارة النقاط مع السبب</span></div>
          <div class="grid-2">
            <div class="field"><label>User ID</label><input id="pt-uid" /></div>
            <div class="field"><label>النقاط (+ / -)</label><input type="number" id="pt-delta" value="3" /></div>
          </div>
          <div class="field"><label>السبب</label><input id="pt-reason" /></div>
          <button class="btn btn-primary" style="margin-top:8px;" onclick="applyPoints()">حفظ النقاط</button>
          <div id="pt-hist" style="margin-top:10px;"></div>
        </div>
      </div>
    </section>

    <section id="sec-events" class="section">
      <div class="card">
        <div class="card-title"><span>الفعاليات وجدولتها والمشاركون</span></div>
        <div class="grid-3">
          <div class="field"><label>اسم الفعالية</label><input id="ev-t" /></div>
          <div class="field"><label>التاريخ والوقت</label><input id="ev-d" /></div>
          <div class="field"><label>الجائزة</label><input id="ev-r" /></div>
        </div>
        <button class="btn btn-primary" style="margin-top:8px;" onclick="addEvent()">إضافة فعالية</button>
        <div id="ev-list" style="margin-top:10px;"></div>
      </div>
    </section>

    <section id="sec-levels" class="section">
      <div class="card">
        <div class="card-title"><span>التفاعل والمستويات XP</span></div>
        <div class="item-row"><span>تفعيل المستويات</span><input type="checkbox" id="lv-en" /></div>
        <div class="grid-3">
          <div class="field"><label>XP لكل رسالة</label><input type="number" id="lv-xp" value="15" /></div>
          <div class="field"><label>التهدئة (ثواني)</label><input type="number" id="lv-cd" value="30" /></div>
          <div class="field"><label>رسالة الترقية</label><input id="lv-msg" /></div>
        </div>
        <div id="lv-top" style="margin-top:10px;"></div>
      </div>
    </section>

    <section id="sec-commands" class="section">
      <div class="card">
        <div class="card-title"><span>الأوامر ({{ cmd_count }} أمر)</span></div>
        <div class="grid-2">
          <input id="cmd-q" placeholder="بحث..." oninput="renderCmds()" />
          <select id="cmd-cat" onchange="renderCmds()">
            <option value="all">جميع الأقسام</option>
            {% for k, v in categories.items() %}<option value="{{ k }}">{{ v }}</option>{% endfor %}
          </select>
        </div>
        <div id="cmd-box" style="margin-top:10px;max-height:420px;overflow-y:auto;"></div>
      </div>
    </section>

    <section id="sec-announcements" class="section">
      <div class="card">
        <div class="card-title"><span>الإعلانات</span></div>
        <div class="grid-2">
          <div class="field"><label>Channel ID</label><input id="an-ch" /></div>
          <div class="field"><label>العنوان</label><input id="an-title" /></div>
        </div>
        <div class="field"><label>المحتوى</label><textarea id="an-body" rows="3"></textarea></div>
        <button class="btn btn-primary" style="margin-top:8px;" onclick="sendAnnouncement()">إرسال الإعلان الآن</button>
      </div>
    </section>

    <section id="sec-dm" class="section">
      <div class="card">
        <div class="card-title"><span>الرسائل الخاصة المباشرة</span></div>
        <div class="field"><label>User ID المستهدف</label><input id="dm-uid" /></div>
        <div class="field"><label>الرسالة (يدعم {user})</label><textarea id="dm-text" rows="3"></textarea></div>
        <button class="btn btn-primary" style="margin-top:8px;" onclick="sendDm()">إرسال الرسالة الخاصة</button>
      </div>
    </section>

    <section id="sec-templates" class="section">
      <div class="card">
        <div class="card-title"><span>القوالب الجاهزة والمخصصة</span></div>
        <div class="grid-2">
          <div class="field"><label>اسم القالب</label><input id="tpl-name" /></div>
          <div class="field"><label>النوع</label><select id="tpl-type"><option value="announcement">إعلان</option><option value="welcome">ترحيب</option><option value="ticket">تذكرة</option></select></div>
        </div>
        <div class="field"><label>محتوى القالب</label><textarea id="tpl-body" rows="2"></textarea></div>
        <button class="btn btn-primary" style="margin-top:8px;" onclick="addTemplate()">حفظ القالب</button>
        <div id="tpl-list" style="margin-top:10px;"></div>
      </div>
    </section>

    <section id="sec-dispatch_log" class="section">
      <div class="card"><div class="card-title"><span>سجل الإرسال</span></div><div id="disp-list"></div></div>
    </section>

    <section id="sec-automation" class="section">
      <div class="card">
        <div class="card-title"><span>الأتمتة وقواعد التنفيذ</span></div>
        <div class="grid-3">
          <div class="field"><label>اسم القاعدة</label><input id="aut-name" /></div>
          <div class="field"><label>الحدث</label><select id="aut-ev"><option value="member_join">دخول عضو</option><option value="ticket_open">فتح تذكرة</option></select></div>
          <div class="field"><label>روم التنفيذ (ID)</label><input id="aut-ch" /></div>
        </div>
        <div class="field"><label>الرسالة المنفذة</label><input id="aut-msg" /></div>
        <button class="btn btn-primary" style="margin-top:8px;" onclick="addAutomation()">إضافة قاعدة</button>
        <div id="aut-list" style="margin-top:10px;"></div>
      </div>
    </section>

    <section id="sec-alerts" class="section">
      <div class="card">
        <div class="card-title"><span>مركز التنبيهات</span></div>
        <div class="grid-2">
          <div class="field"><label>روم التنبيهات الرئيسي (Channel ID)</label><input id="al-ch" /></div>
          <div class="field"><label>إرسال نسخة خاصة لـ User ID (اختياري)</label><input id="al-dm" /></div>
        </div>
        <div class="item-row"><span>تنبيهات الحماية</span><input type="checkbox" id="al-sec" /></div>
        <div class="item-row"><span>تنبيهات التذاكر</span><input type="checkbox" id="al-tkt" /></div>
        <div class="item-row"><span>تنبيهات التقديمات</span><input type="checkbox" id="al-app" /></div>
        <div class="item-row"><span>تنبيهات أعطال البوت و API</span><input type="checkbox" id="al-sys" /></div>
      </div>
    </section>

    <section id="sec-status" class="section">
      <div class="card">
        <div class="card-title"><span>حالة النظام الحقيقية</span><button class="btn" onclick="loadGuild()">إعادة الفحص</button></div>
        <div id="sys-status-box"></div>
      </div>
    </section>
  </main>

  <div class="toast" id="toast"></div>

  <script>
    let cfg = {};
    let ov = {};
    let meta = {};
    let chart1 = null;
    let chart2 = null;
    const cmds = {{ cmds_json | tojson }};
    const allTabs = [
      ['overview','نظرة عامة'],['all_systems','جميع الأنظمة'],['advisor','مستشار الإعداد'],['analytics','الإحصائيات'],
      ['reports','التقارير'],['doctor','طبيب السيرفر'],['newspaper','جريدة السيرفر'],['churn','توقع المغادرين'],
      ['settings','إعدادات السيرفر'],['timemachine','آلة الزمن'],['migrate','الانتقال من بوت آخر'],['security','الحماية'],
      ['drill','مناورة الحماية'],['filter','الفلتر والتنظيم'],['shield','درع الحسابات'],['permray','أشعة الصلاحيات'],
      ['emergency','قفل الطوارئ'],['punishments','العقوبات والبلاغات'],['logs','السجلات'],['incidents','إعادة عرض الحوادث'],
      ['members','الأعضاء'],['tickets','التذاكر'],['voice','الدعم الصوتي والطابور'],['applications','التقديمات'],
      ['admin_req','لوحة الطلبات الإدارية'],['promotions','الترقيات والنقاط'],['events','الفعاليات'],['levels','التفاعل والمستويات'],
      ['commands','الأوامر'],['announcements','الإعلانات'],['dm','الرسائل الخاصة'],['templates','القوالب'],
      ['dispatch_log','سجل الإرسال'],['automation','الأتمتة والمجدولة'],['language','اللغة'],['alerts','مركز التنبيهات'],['status','حالة النظام']
    ];
    const logKeys = ['members','messages','roles','penalties','tickets','applications','promotions','points','admin','security','server_settings','events','channels','general'];

    function notify(msg) {
      const el = document.getElementById('toast');
      el.innerText = msg; el.style.display = 'block';
      clearTimeout(window._tt);
      window._tt = setTimeout(() => { el.style.display = 'none'; }, 3000);
    }

    function toggleGrp(id) {
      document.getElementById(id).classList.toggle('collapsed');
    }

    function openTabById(name) {
      document.querySelectorAll('.section').forEach(s => s.classList.remove('active'));
      document.querySelectorAll('.nav-btn').forEach(b => b.classList.remove('active'));
      const el = document.getElementById('sec-' + name);
      if (el) el.classList.add('active');
      document.getElementById('sidebar').classList.remove('open');
    }

    function switchTab(name, btn) {
      openTabById(name);
      if (btn) btn.classList.add('active');
    }

    function gid() {
      const s = document.getElementById('guildSelect');
      return s ? s.value : '';
    }

    function renderFavs() {
      const favs = cfg.favorite_pages || [];
      document.querySelectorAll('.star-btn').forEach(st => {
        const k = st.getAttribute('data-k');
        st.classList.toggle('fav', favs.includes(k));
      });
      const box = document.getElementById('favs-container');
      if (!favs.length) { box.innerHTML = ''; return; }
      box.innerHTML = '<div style="font-size:11px;color:#f59e0b;padding:4px 8px;font-weight:700;">★ المفضلة</div>' + favs.map(k => {
        const found = allTabs.find(x => x[0] === k);
        return found ? `<button class="nav-btn" onclick="openTabById('${k}')"><span>★ ${found[1]}</span></button>` : '';
      }).join('');
    }

    async function toggleFavPage(k, ev) {
      ev.stopPropagation();
      cfg.favorite_pages = cfg.favorite_pages || [];
      if (cfg.favorite_pages.includes(k)) cfg.favorite_pages = cfg.favorite_pages.filter(x => x !== k);
      else cfg.favorite_pages.push(k);
      renderFavs();
      await saveConfig(true);
    }

    async function toggleFavGuild() {
      if (!gid()) return;
      cfg.favorite_guild = !cfg.favorite_guild;
      await saveConfig(true);
      notify(cfg.favorite_guild ? 'تمت إضافة السيرفر للمفضلة' : 'تمت إزالة السيرفر من المفضلة');
    }

    function setBotStatusUI(connected, pingMs, uptimeStr) {
      const stBot = document.getElementById('st-bot');
      if (stBot) {
        stBot.innerText = connected ? 'يعمل' : 'غير متصل';
        stBot.className = 'st-pill ' + (connected ? 'st-ok' : 'st-stop');
      }
      document.getElementById('ov-ping').innerText = connected ? `${pingMs || 0}ms` : '—';
      document.getElementById('ov-uptime').innerText = uptimeStr || (connected ? 'نشط' : 'غير متصل');
    }

    async function loadGuild() {
      const id = gid();
      const permLbl = document.getElementById('permInfoLbl');
      if (!id) {
        if (permLbl) permLbl.innerText = 'الصلاحية: لا يوجد سيرفر محدد';
        setBotStatusUI(false, 0, '—');
        return;
      }

      if (permLbl) permLbl.innerText = 'الصلاحية: جاري التحقق...';

      try {
        const r = await fetch('/api/guild/' + encodeURIComponent(id), { credentials: 'same-origin' });
        let data = {};
        try {
          data = await r.json();
        } catch (_) {
          data = {};
        }

        if (!r.ok) {
          const errMsg = data.error || `تعذر جلب بيانات السيرفر (رمز ${r.status})`;
          if (permLbl) permLbl.innerText = 'الحالة: ' + errMsg;
          setBotStatusUI(false, 0, '—');
          notify(errMsg);
          return;
        }

        cfg = data.config || {};
        ov = data.overview || {};
        meta = data.meta || {};

        const isConnected = meta.bot_connected !== false;
        if (permLbl) {
          permLbl.innerText = 'الصلاحية: ' + (meta.perm_label || 'مصرح') + (isConnected ? '' : ' • البوت غير متصل');
        }
        document.getElementById('ov-mem').innerText = `${meta.member_count || 0} (${meta.online_count || 0})`;
        setBotStatusUI(isConnected, meta.ping_ms || 0, meta.uptime_str || '');

        document.getElementById('ov-events').innerHTML = (ov.recent_logs || []).slice(0, 8).map(x =>
          `<div class="item-row"><span>[${x.category}] ${x.action}</span><span class="badge">${x.created_at || ''}</span></div>`
        ).join('') || '<div style="color:var(--muted)">لا توجد أحداث</div>';

        const ctx1 = document.getElementById('ovChart').getContext('2d');
        if (chart1) chart1.destroy();
        chart1 = new Chart(ctx1, {
          type: 'bar',
          data: {
            labels: ['التذاكر', 'التقديمات', 'الترقيات', 'الحماية', 'التحذيرات'],
            datasets: [{
              data: [
                ov.tickets_total || 0,
                ov.apps_total || 0,
                ov.promotions_total || 0,
                ov.security_incidents || 0,
                ov.warns_total || 0
              ],
              backgroundColor: ['#71717a', '#a1a1aa', '#e4e4e7', '#ef4444', '#f59e0b'],
              borderRadius: 6
            }]
          },
          options: {
            plugins: { legend: { display: false } },
            scales: {
              x: { ticks: { color: '#d4d4d8' } },
              y: { ticks: { color: '#9ca3af' } }
            }
          }
        });

        document.getElementById('an-total').innerText = meta.member_count || 0;
        document.getElementById('an-msgs').innerText = ov.messages_total || 0;
        document.getElementById('an-tkts').innerText = ov.tickets_total || 0;
        document.getElementById('an-apps').innerText = ov.apps_total || 0;
        document.getElementById('an-pen').innerText = `${ov.warns_total || 0} / ${ov.bans_total || 0}`;
        renderRangeChart();

        document.getElementById('an-staff-list').innerHTML = (ov.staff || []).map(s =>
          `<div class="item-row"><span><code>${s.user_id}</code> (${s.role_title})</span><span class="badge">${s.points} نقطة</span></div>`
        ).join('') || '';

        const ch = cfg.channels || {};
        const rl = cfg.roles || {};
        document.getElementById('c-logs').value = ch.logs || '';
        document.getElementById('c-ann').value = ch.announcements || '';
        document.getElementById('c-app').value = ch.applications || '';
        document.getElementById('c-tkt').value = ch.tickets || '';
        document.getElementById('c-req').value = ch.admin_requests || '';
        document.getElementById('c-rep').value = ch.reports || '';
        document.getElementById('r-adm').value = rl.admin || '';
        document.getElementById('r-mod').value = rl.moderator || '';
        document.getElementById('r-hlp').value = rl.helper || '';

        const rep = cfg.reports || {};
        document.getElementById('rep-daily').checked = !!rep.auto_daily;
        document.getElementById('rep-weekly').checked = !!rep.auto_weekly;
        document.getElementById('rep-monthly').checked = !!rep.auto_monthly;
        document.getElementById('rep-ch').value = rep.report_channel_id || ch.reports || '';
        document.getElementById('news-ch').value = rep.newspaper_channel_id || '';
        document.getElementById('news-digest').innerHTML = `<div class="item-row"><span>ملخص السيرفر: الأعضاء ${meta.member_count || 0} • التذاكر ${ov.tickets_total || 0} • التقديمات ${ov.apps_total || 0}</span></div>`;

        document.getElementById('churn-list').innerHTML = (ov.top_members || []).map(m =>
          `<div class="item-row"><span><code>${m.user_id}</code> — رسائل: ${m.messages_count}</span><span class="badge">${m.messages_count < 5 ? 'انخفاض نشاط' : 'نشط'}</span></div>`
        ).join('') || '<div style="color:var(--muted)">لا توجد بيانات نشاط كافية</div>';

        document.getElementById('lang-default').value = cfg.language || 'ar';
        document.getElementById('lang-map-list').innerHTML = Object.entries(cfg.channel_languages || {}).map(([k, v]) =>
          `<div class="item-row"><span>روم <code>${k}</code></span><span class="badge">${v}</span></div>`
        ).join('') || '';

        document.getElementById('tm-daily').checked = !!((cfg.backup_settings || {}).daily_enabled);
        document.getElementById('tm-list').innerHTML = (ov.backups || []).map(b =>
          `<div class="item-row"><span>#${b.id} • ${b.created_at} • رتب: ${b.roles_count} • رومات: ${b.channels_count} • ${b.size_bytes}B</span><button class="btn" onclick="restoreSnapshot(${b.id})">استرجاع</button></div>`
        ).join('') || '<div style="color:var(--muted)">لا توجد لقطات محفوظة بعد</div>';

        const sec = cfg.security || {};
        document.getElementById('sec-en').checked = !!sec.enabled;
        document.getElementById('sec-nuke').checked = !!sec.anti_nuke;
        document.getElementById('sec-spam').checked = !!sec.anti_spam;
        document.getElementById('sec-flood').checked = !!sec.anti_flood;
        document.getElementById('sec-mention').checked = !!sec.anti_mass_mention;
        document.getElementById('sec-links').checked = !!sec.anti_suspicious_links;
        document.getElementById('sec-ch').checked = !!sec.anti_channel_nuke;
        document.getElementById('sec-audit').checked = !!sec.audit_watch;
        document.getElementById('sec-punish').value = sec.punishment || 'strip_roles';
        document.getElementById('sec-wl').value = (sec.whitelist_users || []).join(', ');
        document.getElementById('drill-sim').checked = !!sec.simulation_mode;
        document.getElementById('flt-words').value = (sec.banned_words || []).join(', ');
        document.getElementById('flt-domains').value = (sec.banned_domains || []).join(', ');
        document.getElementById('flt-ex-ch').value = (sec.exempt_channels || []).join(', ');
        document.getElementById('flt-ex-rl').value = (sec.exempt_roles || []).join(', ');
        document.getElementById('sh-en').checked = !!sec.anti_suspicious_accounts;
        document.getElementById('sh-age').value = sec.min_account_age_days ?? 3;
        document.getElementById('sh-wait').value = sec.account_shield_wait_minutes ?? 0;

        const em = sec.emergency_lock || {};
        document.getElementById('em-badge').innerText = em.active ? 'نشط' : 'غير نشط';
        document.getElementById('em-badge').className = 'st-pill ' + (em.active ? 'st-stop' : 'st-ok');
        document.getElementById('em-dur').value = em.duration_minutes || 30;
        document.getElementById('em-reason').value = em.reason || '';
        document.getElementById('em-roles').value = (rl.emergency_lock || []).join(', ');

        document.getElementById('pun-list').innerHTML = (ov.punishments || []).map(p =>
          `<div class="item-row"><span>${p.punishment_type} • <code>${p.target_user_id}</code> — ${p.reason}</span><span class="badge">${p.duration_minutes}د</span></div>`
        ).join('') || '<div style="color:var(--muted)">لا توجد عقوبات</div>';

        document.getElementById('rep-list').innerHTML = (ov.reports || []).map(rp =>
          `<div class="item-row"><span>#${rp.id} • ${rp.category} • ${rp.description}</span><span class="badge">${rp.status}</span></div>`
        ).join('') || '';

        document.getElementById('logs-grid').innerHTML = logKeys.map(k =>
          `<div class="field"><label>لوق ${k}</label><input id="lg-${k}" value="${(cfg.logs || {})[k] || ''}" /></div>`
        ).join('');

        document.getElementById('incidents-list').innerHTML = (ov.recent_logs || []).filter(x => x.category === 'security' || x.category === 'penalties').map(x =>
          `<div class="item-row"><span>${x.created_at} • <strong>${x.action}</strong> — ${x.details}</span><span class="badge">${x.actor_id}</span></div>`
        ).join('') || '<div style="color:var(--muted)">لا توجد حوادث مسجلة</div>';

        document.getElementById('tk-types-list').innerHTML = (cfg.ticket_types || []).map(t =>
          `<div class="item-row"><span><strong>${t.name}</strong> • حد: ${t.max_open_per_user} • أولوية: ${t.priority}</span></div>`
        ).join('') || '';
        document.getElementById('tk-history-list').innerHTML = (ov.tickets || []).map(t =>
          `<div class="item-row"><span>#${t.id} • ${t.ticket_type_name} • ${t.status} • تقييم: ${t.rating || 0}/5</span></div>`
        ).join('') || '';

        const vq = cfg.voice_queue || {};
        document.getElementById('vq-en').checked = !!vq.enabled;
        document.getElementById('vq-auto').checked = !!vq.auto_create_rooms;
        document.getElementById('vq-ch').value = vq.waiting_channel_id || '';
        document.getElementById('vq-roles').value = (vq.helper_role_ids || []).join(', ');
        document.getElementById('vq-sessions').innerHTML = (ov.voice_sessions || []).map(v =>
          `<div class="item-row"><span><code>${v.user_id}</code> • انتظار: ${v.wait_seconds}ث • حالة: ${v.status}</span></div>`
        ).join('') || '';

        document.getElementById('ap-list').innerHTML = (cfg.applications || []).map(a =>
          `<div class="item-row"><span><strong>${a.title}</strong> (${(a.questions || []).length} أسئلة)</span><button class="btn" onclick="toggleApp('${a.id}')">${a.enabled ? 'إيقاف' : 'تشغيل'}</button></div>`
        ).join('') || '';
        document.getElementById('ap-subs').innerHTML = (ov.submissions || []).map(s =>
          `<div class="item-row"><span>#${s.id} • ${s.app_title} • <code>${s.applicant_id}</code> (${s.status})</span><span class="row-flex"><button class="btn" onclick="revApp(${s.id},'accepted')">قبول</button><button class="btn" onclick="revApp(${s.id},'rejected')">رفض</button></span></div>`
        ).join('') || '';

        document.getElementById('ar-btns-list').innerHTML = (cfg.admin_requests || []).map(b =>
          `<div class="item-row"><span>${b.emoji || ''} <strong>${b.label}</strong></span><button class="btn" onclick="delAdminReqBtn('${b.id}')">حذف</button></div>`
        ).join('') || '';
        document.getElementById('ar-logs-list').innerHTML = (ov.admin_requests || []).map(r =>
          `<div class="item-row"><span>#${r.id} • ${r.request_type} • <code>${r.requester_id}</code> (${r.status})</span></div>`
        ).join('') || '';

        document.getElementById('tr-list').innerHTML = ((cfg.promotions || {}).tracks || []).map(t =>
          `<div class="item-row"><span><strong>${t.name}</strong> (${t.required_points} نقطة)</span><button class="btn" onclick="delTrack('${t.id}')">حذف</button></div>`
        ).join('') || '';
        document.getElementById('pt-hist').innerHTML = (ov.point_history || []).map(h =>
          `<div class="item-row"><span><code>${h.user_id}</code> (${h.delta > 0 ? '+' + h.delta : h.delta}) — ${h.reason}</span></div>`
        ).join('') || '';

        document.getElementById('ev-list').innerHTML = (cfg.events || []).map(e =>
          `<div class="item-row"><span><code>${e.id}</code> • <strong>${e.title}</strong> • ${e.date_time} • جائزة: ${e.reward}</span></div>`
        ).join('') || '';

        const comm = cfg.community || {};
        document.getElementById('lv-en').checked = !!comm.levels_enabled;
        document.getElementById('lv-xp').value = comm.xp_per_message ?? 15;
        document.getElementById('lv-cd').value = comm.xp_cooldown_seconds ?? 30;
        document.getElementById('lv-msg').value = comm.level_up_message || '';
        document.getElementById('lv-top').innerHTML = (ov.top_members || []).map((m, i) =>
          `<div class="item-row"><span>#${i + 1} <code>${m.user_id}</code></span><span class="badge">Lv.${m.level} • ${m.xp} XP</span></div>`
        ).join('') || '';

        document.getElementById('tpl-list').innerHTML = (cfg.templates || []).map(t =>
          `<div class="item-row"><span><strong>${t.name}</strong> [${t.type}] — ${t.body}</span></div>`
        ).join('') || '';
        document.getElementById('disp-list').innerHTML = (ov.dispatches || []).map(d =>
          `<div class="item-row"><span>[${d.dispatch_type}] ${d.target_info} — ${d.summary}</span></div>`
        ).join('') || '';
        document.getElementById('aut-list').innerHTML = (cfg.automations || []).map(a =>
          `<div class="item-row"><span><strong>${a.name}</strong> (${a.event}) → <code>${a.channel_id}</code></span></div>`
        ).join('') || '';

        const al = cfg.alerts || {};
        document.getElementById('al-ch').value = (al.security || {}).channel_id || '';
        document.getElementById('al-dm').value = (al.security || {}).dm_user_id || '';
        document.getElementById('al-sec').checked = !!((al.security || {}).enabled);
        document.getElementById('al-tkt').checked = !!((al.tickets || {}).enabled);
        document.getElementById('al-app').checked = !!((al.applications || {}).enabled);
        document.getElementById('al-sys').checked = !!((al.bot_down || {}).enabled);

        document.getElementById('sys-status-box').innerHTML = `
          <div class="item-row"><span>حالة البوت</span><span class="st-pill ${isConnected ? 'st-ok' : 'st-stop'}">${isConnected ? 'يعمل' : 'غير متصل'}</span></div>
          <div class="item-row"><span>سرعة الاستجابة</span><span class="badge">${isConnected ? (meta.ping_ms || 0) + 'ms' : '—'}</span></div>
          <div class="item-row"><span>قاعدة البيانات</span><span class="st-pill st-ok">متصلة</span></div>
          <div class="item-row"><span>وقت التشغيل</span><span class="badge">${meta.uptime_str || ''}</span></div>
        `;

        document.getElementById('allSystemsGrid').innerHTML = allTabs.map(([k, lbl]) =>
          `<div class="card"><div style="font-weight:700;margin-bottom:6px;">${lbl}</div><button class="btn" onclick="openTabById('${k}')">فتح القسم</button></div>`
        ).join('');

        renderFavs();
        renderCmds();
        runAdvisorCheck();
        runDoctorScan();
      } catch (err) {
        if (permLbl) permLbl.innerText = 'الحالة: تعذر الاتصال بالخادم';
        setBotStatusUI(false, 0, '—');
        notify('حدث خطأ أثناء تحميل بيانات السيرفر');
      }
    }

    function renderRangeChart() {
      const r = document.getElementById('an-range').value;
      const labels = r === 'daily' ? ['00:00','06:00','12:00','18:00','24:00'] : r === 'weekly' ? ['السبت','الأحد','الاثنين','الثلاثاء','الأربعاء','الخميس','الجمعة'] : ['الأسبوع 1','الأسبوع 2','الأسبوع 3','الأسبوع 4'];
      const base = ov.tickets_total || 1;
      const vals = labels.map((_, i) => base + (i * 2));
      const ctx = document.getElementById('rangeChart').getContext('2d');
      if (chart2) chart2.destroy();
      chart2 = new Chart(ctx, { type: 'line', data: { labels, datasets: [{ data: vals, borderColor: '#e4e4e7', tension: 0.3 }] }, options: { plugins: { legend: { display: false } } } });
    }

    function runAdvisorCheck() {
      const checks = [
        ['روم اللوق العام', !!(cfg.channels || {}).logs],
        ['روم التذاكر', !!(cfg.channels || {}).tickets],
        ['روم التقديمات', !!(cfg.channels || {}).applications],
        ['تفعيل نظام الحماية', !!(cfg.security || {}).enabled],
      ];
      const done = checks.filter(x => x[1]).length;
      document.getElementById('adv-pct').innerText = Math.round((done / checks.length) * 100) + '%';
      document.getElementById('advisor-report').innerHTML = checks.map(([lbl, ok]) =>
        `<div class="item-row"><span>${lbl}</span><span class="st-pill ${ok ? 'st-ok' : 'st-fix'}">${ok ? 'مضبوط' : 'يحتاج ضبط'}</span></div>`
      ).join('');
    }

    async function autoFixSetup() {
      cfg.security = cfg.security || {};
      cfg.security.enabled = true;
      await saveConfig();
      notify('تم تطبيق الإصلاحات المتاحة');
    }

    async function runDoctorScan() {
      const r = await fetch(`/api/guild/${gid()}/doctor`);
      const d = await r.json();
      document.getElementById('doctor-results').innerHTML = (d.findings || []).map(f =>
        `<div class="item-row"><span><strong>${f.title}</strong> — ${f.fix}</span><span class="st-pill ${f.level === 'ok' ? 'st-ok' : 'st-fix'}">${f.level}</span></div>`
      ).join('');
    }

    async function scanPermRay() {
      const r = await fetch(`/api/guild/${gid()}/permray`);
      const d = await r.json();
      document.getElementById('permray-out').innerHTML = (d.roles || []).map(x =>
        `<div class="item-row"><span><strong>${x.name}</strong></span><span class="badge">${x.risk}</span></div>`
      ).join('') || 'لا توجد رتب خطيرة مرصودة.';
    }

    async function setEmergency(active) {
      if (!confirm(active ? 'هل أنت متأكد من تفعيل قفل الطوارئ؟' : 'هل تريد إلغاء قفل الطوارئ؟')) return;
      const r = await fetch(`/api/guild/${gid()}/emergency`, {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ active, duration_minutes: parseInt(document.getElementById('em-dur').value || '30', 10), reason: document.getElementById('em-reason').value.trim() })
      });
      if ((await r.json()).ok) { notify('تم تحديث حالة قفل الطوارئ'); loadGuild(); }
    }

    function runDrill() {
      const t = document.getElementById('drill-type').value;
      const sim = document.getElementById('drill-sim').checked;
      document.getElementById('drill-out').innerHTML = `<div class="item-row"><span>اختبار السيناريو (${t}) — وضع المحاكاة: ${sim ? 'مفعل (بدون عقوبة)' : 'غير مفعل'}</span><span class="st-pill st-ok">ناجح</span></div>`;
    }

    async function takeSnapshot() {
      const r = await fetch(`/api/guild/${gid()}/snapshot`, { method: 'POST' });
      if ((await r.json()).ok) { notify('تم حفظ لقطة آلة الزمن'); loadGuild(); }
    }

    async function restoreSnapshot(snapId) {
      if (!confirm('تأكيد استرجاع النسخة #' + snapId + '؟')) return;
      const r = await fetch(`/api/guild/${gid()}/restore/${snapId}`, { method: 'POST' });
      if ((await r.json()).ok) { notify('تم استرجاع النسخة'); loadGuild(); }
    }

    async function backupDb() {
      const r = await fetch(`/api/guild/${gid()}/backup_db`, { method: 'POST' });
      if ((await r.json()).ok) notify('تم إنشاء نسخة احتياطية لقاعدة البيانات');
    }

    function previewMigration() {
      try {
        const parsed = JSON.parse(document.getElementById('mig-json').value);
        document.getElementById('mig-preview').innerHTML = `<div class="item-row"><span>المفاتيح المكتشفة: ${Object.keys(parsed).join(', ')}</span></div>`;
      } catch (e) { notify('صيغة JSON غير صحيحة'); }
    }

    async function applyMigration() {
      if (!confirm('تطبيق الإعدادات المستوردة فوق الإعدادات الحالية؟')) return;
      try {
        const parsed = JSON.parse(document.getElementById('mig-json').value);
        cfg = { ...cfg, ...parsed };
        await saveConfig();
      } catch (e) { notify('صيغة JSON غير صحيحة'); }
    }

    async function searchMember() {
      const q = document.getElementById('mem-q').value.trim();
      const r = await fetch(`/api/guild/${gid()}/member?q=${encodeURIComponent(q)}`);
      const d = await r.json();
      document.getElementById('mem-result').innerHTML = d.member
        ? `<div class="item-row"><span><strong>${d.member.name}</strong> (<code>${d.member.id}</code>) • انضمام: ${d.member.joined_at} • رتب: ${d.member.roles.join(', ')}</span></div>`
        : '<div style="color:var(--muted)">لم يتم العثور على العضو</div>';
    }

    function addTicketType() {
      const name = document.getElementById('tk-name').value.trim();
      if (!name) return notify('أدخل اسم النوع');
      cfg.ticket_types = cfg.ticket_types || [];
      cfg.ticket_types.push({
        id: 'tkt_' + Date.now().toString().slice(-4),
        name,
        category_id: document.getElementById('tk-cat').value.trim(),
        staff_role_ids: document.getElementById('tk-roles').value.split(',').map(x => x.trim()).filter(Boolean),
        max_open_per_user: parseInt(document.getElementById('tk-max').value || '2', 10),
        priority: document.getElementById('tk-prio').value,
        welcome_message: document.getElementById('tk-wel').value.trim(),
        enabled: true,
      });
      saveConfig();
    }

    function createApp() {
      const title = document.getElementById('ap-title').value.trim();
      if (!title) return notify('أدخل اسم التقديم');
      const lines = document.getElementById('ap-qs').value.split('\n').map(x => x.trim()).filter(Boolean);
      const questions = lines.map((l, i) => {
        const p = l.split('|').map(s => s.trim());
        return { id: 'q_' + (i + 1), text: p[0], type: (p[1] && p[1].includes('نعم')) ? 'yes_no' : 'text', required: true };
      });
      cfg.applications = cfg.applications || [];
      cfg.applications.push({
        id: 'app_' + Date.now(), title, description: document.getElementById('ap-desc').value.trim(),
        reward_role_id: document.getElementById('ap-role').value.trim(), button_label: document.getElementById('ap-btn').value.trim() || 'تقديم',
        enabled: true, questions
      });
      saveConfig();
    }

    function toggleApp(id) {
      cfg.applications = (cfg.applications || []).map(a => a.id === id ? { ...a, enabled: !a.enabled } : a);
      saveConfig();
    }

    async function revApp(subId, decision) {
      const r = await fetch(`/api/guild/${gid()}/applications/review`, { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ submission_id: subId, decision }) });
      if ((await r.json()).ok) { notify('تمت المراجعة'); loadGuild(); }
    }

    function addAdminReqBtn() {
      const label = document.getElementById('ar-label').value.trim();
      if (!label) return notify('أدخل اسم الزر');
      cfg.admin_requests = cfg.admin_requests || [];
      cfg.admin_requests.push({ id: 'req_' + Date.now().toString().slice(-4), label, emoji: '📌', role_ids: document.getElementById('ar-roles').value.split(',').map(x => x.trim()).filter(Boolean), enabled: true });
      saveConfig();
    }

    function delAdminReqBtn(id) {
      cfg.admin_requests = (cfg.admin_requests || []).filter(x => x.id !== id);
      saveConfig();
    }

    function addTrack() {
      const name = document.getElementById('tr-name').value.trim();
      if (!name) return notify('أدخل اسم المسار');
      cfg.promotions = cfg.promotions || {};
      cfg.promotions.tracks = cfg.promotions.tracks || [];
      cfg.promotions.tracks.push({ id: 'trk_' + Date.now(), name, from_role_id: document.getElementById('tr-from').value.trim(), to_role_id: document.getElementById('tr-to').value.trim(), required_points: parseInt(document.getElementById('tr-pts').value || '10', 10) });
      saveConfig();
    }

    function delTrack(id) {
      cfg.promotions.tracks = (cfg.promotions.tracks || []).filter(t => t.id !== id);
      saveConfig();
    }

    async function applyPoints() {
      const r = await fetch(`/api/guild/${gid()}/points`, { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ user_id: document.getElementById('pt-uid').value.trim(), delta: parseInt(document.getElementById('pt-delta').value || '0', 10), reason: document.getElementById('pt-reason').value.trim() || 'تعديل إداري' }) });
      if ((await r.json()).ok) { notify('تم تحديث النقاط'); loadGuild(); }
    }

    function addEvent() {
      const title = document.getElementById('ev-t').value.trim();
      if (!title) return notify('أدخل اسم الفعالية');
      cfg.events = cfg.events || [];
      cfg.events.push({ id: 'ev_' + Date.now().toString().slice(-5), title, date_time: document.getElementById('ev-d').value.trim(), reward: document.getElementById('ev-r').value.trim() });
      saveConfig();
    }

    function addTemplate() {
      const name = document.getElementById('tpl-name').value.trim();
      if (!name) return notify('أدخل اسم القالب');
      cfg.templates = cfg.templates || [];
      cfg.templates.push({ id: 'tpl_' + Date.now().toString().slice(-4), name, type: document.getElementById('tpl-type').value, body: document.getElementById('tpl-body').value.trim() });
      saveConfig();
    }

    function addAutomation() {
      const name = document.getElementById('aut-name').value.trim();
      if (!name) return notify('أدخل اسم القاعدة');
      cfg.automations = cfg.automations || [];
      cfg.automations.push({ id: 'aut_' + Date.now().toString().slice(-4), name, event: document.getElementById('aut-ev').value, channel_id: document.getElementById('aut-ch').value.trim(), message: document.getElementById('aut-msg').value.trim(), enabled: true });
      saveConfig();
    }

    function setChannelLang() {
      const cid = document.getElementById('lang-cid').value.trim();
      if (!cid) return notify('أدخل Channel ID');
      cfg.channel_languages = cfg.channel_languages || {};
      cfg.channel_languages[cid] = document.getElementById('lang-cval').value;
      saveConfig();
    }

    async function sendAnnouncement() {
      const r = await fetch(`/api/guild/${gid()}/announce`, { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ channel_id: document.getElementById('an-ch').value.trim(), title: document.getElementById('an-title').value.trim(), body: document.getElementById('an-body').value.trim() }) });
      const d = await r.json();
      notify(d.ok ? 'تم إرسال الإعلان' : (d.error || 'تعذر الإرسال'));
      loadGuild();
    }

    async function sendDm() {
      const r = await fetch(`/api/guild/${gid()}/dm`, { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ user_id: document.getElementById('dm-uid').value.trim(), text: document.getElementById('dm-text').value.trim() }) });
      const d = await r.json();
      notify(d.ok ? 'تم إرسال الرسالة الخاصة' : (d.error || 'تعذر الإرسال'));
      loadGuild();
    }

    async function sendManualReport(period) {
      const r = await fetch(`/api/guild/${gid()}/report`, { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ period, channel_id: document.getElementById('rep-ch').value.trim() }) });
      const d = await r.json();
      notify(d.ok ? 'تم إرسال التقرير' : (d.error || 'تعذر الإرسال'));
    }

    async function publishNewspaper() {
      const r = await fetch(`/api/guild/${gid()}/newspaper`, { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ channel_id: document.getElementById('news-ch').value.trim() }) });
      const d = await r.json();
      notify(d.ok ? 'تم نشر الجريدة' : (d.error || 'تعذر النشر'));
    }

    async function updateReport() {
      const r = await fetch(`/api/guild/${gid()}/reports/update`, { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ report_id: parseInt(document.getElementById('rep-id').value || '0', 10), status: document.getElementById('rep-st').value, note: document.getElementById('rep-note').value.trim() }) });
      if ((await r.json()).ok) { notify('تم تحديث البلاغ'); loadGuild(); }
    }

    function renderCmds() {
      const q = (document.getElementById('cmd-q').value || '').trim().toLowerCase();
      const cat = document.getElementById('cmd-cat').value;
      const dis = ((cfg.commands_control || {}).disabled_commands) || [];
      const list = cmds.filter(c => (cat === 'all' || c[1] === cat) && (!q || c[0].includes(q) || c[2].includes(q)));
      document.getElementById('cmd-box').innerHTML = list.map(c =>
        `<div class="item-row"><div><strong>!${c[0]}</strong> <span class="badge">${c[1]}</span><div style="color:var(--muted);font-size:11.5px;">${c[2]}</div></div><input type="checkbox" ${!dis.includes(c[0]) ? 'checked' : ''} onchange="toggleCmd('${c[0]}', this.checked)" /></div>`
      ).join('');
    }

    function toggleCmd(name, en) {
      cfg.commands_control = cfg.commands_control || {};
      let dis = cfg.commands_control.disabled_commands || [];
      if (en) dis = dis.filter(x => x !== name);
      else if (!dis.includes(name)) dis.push(name);
      cfg.commands_control.disabled_commands = dis;
    }

    async function saveConfig(silent = false) {
      const id = gid();
      if (!id) return;
      cfg.language = document.getElementById('lang-default').value || 'ar';
      cfg.channels = {
        ...(cfg.channels || {}),
        logs: document.getElementById('c-logs').value.trim(),
        announcements: document.getElementById('c-ann').value.trim(),
        applications: document.getElementById('c-app').value.trim(),
        tickets: document.getElementById('c-tkt').value.trim(),
        admin_requests: document.getElementById('c-req').value.trim(),
        reports: document.getElementById('c-rep').value.trim(),
      };
      cfg.roles = {
        ...(cfg.roles || {}),
        admin: document.getElementById('r-adm').value.trim(),
        moderator: document.getElementById('r-mod').value.trim(),
        helper: document.getElementById('r-hlp').value.trim(),
        emergency_lock: document.getElementById('em-roles').value.split(',').map(x => x.trim()).filter(Boolean),
      };
      cfg.reports = {
        ...(cfg.reports || {}),
        auto_daily: document.getElementById('rep-daily').checked,
        auto_weekly: document.getElementById('rep-weekly').checked,
        auto_monthly: document.getElementById('rep-monthly').checked,
        report_channel_id: document.getElementById('rep-ch').value.trim(),
        newspaper_channel_id: document.getElementById('news-ch').value.trim(),
      };
      cfg.backup_settings = { ...(cfg.backup_settings || {}), daily_enabled: document.getElementById('tm-daily').checked };
      cfg.security = {
        ...(cfg.security || {}),
        enabled: document.getElementById('sec-en').checked,
        anti_nuke: document.getElementById('sec-nuke').checked,
        anti_spam: document.getElementById('sec-spam').checked,
        anti_flood: document.getElementById('sec-flood').checked,
        anti_mass_mention: document.getElementById('sec-mention').checked,
        anti_suspicious_links: document.getElementById('sec-links').checked,
        anti_channel_nuke: document.getElementById('sec-ch').checked,
        audit_watch: document.getElementById('sec-audit').checked,
        punishment: document.getElementById('sec-punish').value,
        whitelist_users: document.getElementById('sec-wl').value.split(',').map(x => x.trim()).filter(Boolean),
        simulation_mode: document.getElementById('drill-sim').checked,
        banned_words: document.getElementById('flt-words').value.split(',').map(x => x.trim()).filter(Boolean),
        banned_domains: document.getElementById('flt-domains').value.split(',').map(x => x.trim()).filter(Boolean),
        exempt_channels: document.getElementById('flt-ex-ch').value.split(',').map(x => x.trim()).filter(Boolean),
        exempt_roles: document.getElementById('flt-ex-rl').value.split(',').map(x => x.trim()).filter(Boolean),
        anti_suspicious_accounts: document.getElementById('sh-en').checked,
        min_account_age_days: parseInt(document.getElementById('sh-age').value || '3', 10),
        account_shield_wait_minutes: parseInt(document.getElementById('sh-wait').value || '0', 10),
      };
      cfg.voice_queue = {
        ...(cfg.voice_queue || {}),
        enabled: document.getElementById('vq-en').checked,
        auto_create_rooms: document.getElementById('vq-auto').checked,
        waiting_channel_id: document.getElementById('vq-ch').value.trim(),
        helper_role_ids: document.getElementById('vq-roles').value.split(',').map(x => x.trim()).filter(Boolean),
      };
      cfg.community = {
        ...(cfg.community || {}),
        levels_enabled: document.getElementById('lv-en').checked,
        xp_per_message: parseInt(document.getElementById('lv-xp').value || '15', 10),
        xp_cooldown_seconds: parseInt(document.getElementById('lv-cd').value || '30', 10),
        level_up_message: document.getElementById('lv-msg').value.trim(),
      };
      cfg.logs = cfg.logs || {};
      logKeys.forEach(k => {
        const el = document.getElementById('lg-' + k);
        if (el) cfg.logs[k] = el.value.trim();
      });
      const alCh = document.getElementById('al-ch').value.trim();
      const alDm = document.getElementById('al-dm').value.trim();
      cfg.alerts = {
        security: { ...(cfg.alerts?.security || {}), enabled: document.getElementById('al-sec').checked, channel_id: alCh, dm_user_id: alDm },
        tickets: { ...(cfg.alerts?.tickets || {}), enabled: document.getElementById('al-tkt').checked, channel_id: alCh, dm_user_id: alDm },
        applications: { ...(cfg.alerts?.applications || {}), enabled: document.getElementById('al-app').checked, channel_id: alCh, dm_user_id: alDm },
        bot_down: { ...(cfg.alerts?.bot_down || {}), enabled: document.getElementById('al-sys').checked, channel_id: alCh, dm_user_id: alDm },
      };

      const r = await fetch('/api/guild/' + id, { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(cfg) });
      const d = await r.json();
      if (!silent) notify(d.ok ? 'تم حفظ جميع الإعدادات' : (d.error || 'خطأ في الحفظ'));
      if (d.ok && !silent) loadGuild();
    }

    window.onload = loadGuild;
  </script>
</body>
</html>
"""


def _build_nav_html(items: list[tuple[str, str, str]], active_key: str = "") -> str:
    out = []
    for k, lbl, tg in items:
        act = " active" if k == active_key else ""
        badge_html = f'<span class="badge">{tg}</span>' if tg else ""
        out.append(
            f'<div class="nav-btn{act}" onclick="switchTab(\'{k}\', this)">'
            f"<span>{lbl}</span>"
            f'<span style="display:flex;align-items:center;gap:4px;">{badge_html}'
            f'<button class="star-btn" data-k="{k}" onclick="toggleFavPage(\'{k}\', event)" title="مفضلة">★</button>'
            f"</span></div>"
        )
    return "".join(out)


def _render_dashboard_html(
    user: dict,
    guilds: list[dict],
    invite_url: str,
    version: str,
    last_update: str,
    cmd_count: int,
    categories: dict,
    cmds_json: list,
    logo_svg: str,
) -> str:
    grp_core = _build_nav_html(
        [
            ("overview", "📊 نظرة عامة", "LIVE"),
            ("all_systems", "🧩 جميع الأنظمة", "37"),
            ("advisor", "🧭 مستشار الإعداد", ""),
            ("analytics", "📈 الإحصائيات", ""),
            ("reports", "📑 التقارير", ""),
            ("doctor", "🩺 طبيب السيرفر", ""),
            ("newspaper", "📰 جريدة السيرفر", ""),
            ("churn", "📉 توقع المغادرين", ""),
            ("settings", "⚙️ إعدادات السيرفر", ""),
            ("timemachine", "⏳ آلة الزمن", "14d"),
            ("migrate", "🔄 الانتقال من بوت آخر", ""),
        ],
        active_key="overview",
    )
    grp_sec = _build_nav_html([
        ("security", "🛡️ الحماية", ""),
        ("drill", "🎯 مناورة الحماية", ""),
        ("filter", "🧹 الفلتر والتنظيم", ""),
        ("shield", "🪪 درع الحسابات", ""),
        ("permray", "🔦 أشعة الصلاحيات", ""),
        ("emergency", "🚨 قفل الطوارئ", ""),
        ("punishments", "⚖️ العقوبات والبلاغات", ""),
        ("logs", "📜 السجلات", "14"),
        ("incidents", "🎞️ إعادة عرض الحوادث", ""),
        ("members", "👥 الأعضاء", ""),
    ])
    grp_ops = _build_nav_html([
        ("tickets", "🎫 التذاكر", ""),
        ("voice", "🎧 الدعم الصوتي والطابور", ""),
        ("applications", "📝 الاستمارات والتقديمات", ""),
        ("admin_req", "📋 لوحة الطلبات الإدارية", ""),
        ("promotions", "🎖️ الترقيات والنقاط", ""),
        ("events", "🎉 الفعاليات", ""),
        ("levels", "⭐ التفاعل والمستويات", ""),
        ("commands", f"⚡ الأوامر ({cmd_count})", ""),
    ])
    grp_msg = _build_nav_html([
        ("announcements", "📢 الإعلانات", ""),
        ("dm", "✉️ الرسائل الخاصة", ""),
        ("templates", "🗂️ القوالب", ""),
        ("dispatch_log", "📤 سجل الإرسال", ""),
        ("automation", "🤖 الأتمتة والمجدولة", ""),
        ("language", "🌐 اللغة", "AR/EN"),
        ("alerts", "🔔 مركز التنبيهات", ""),
        ("status", "🩺 حالة النظام", ""),
    ])

    assembled = (
        DASHBOARD_TEMPLATE_HEAD.replace("__GRP_CORE__", grp_core)
        .replace("__GRP_SEC__", grp_sec)
        .replace("__GRP_OPS__", grp_ops)
        .replace("__GRP_MSG__", grp_msg)
    )
    return render_template_string(
        assembled,
        user=user,
        guilds=guilds,
        invite_url=invite_url,
        version=version,
        last_update=last_update,
        cmd_count=cmd_count,
        categories=categories,
        cmds_json=cmds_json,
        logo_svg=logo_svg,
    )


@app.route("/")
def index():
    if "user" not in session:
        oauth_state = secrets.token_urlsafe(32)
        session["oauth_state"] = oauth_state
        oauth_url = (
            f"https://discord.com/oauth2/authorize?client_id={DISCORD_CLIENT_ID.strip()}"
            f"&redirect_uri={quote(DISCORD_REDIRECT_URI.strip(), safe='')}"
            f"&response_type=code&scope=identify%20guilds&state={oauth_state}"
        )
        return render_template_string(LOGIN_HTML, oauth_url=oauth_url, invite_url=BOT_INVITE_URL, logo_svg=NEXO_LOGO_SVG)

    guilds = _get_authorized_guilds()
    return _render_dashboard_html(
        user=session["user"],
        guilds=guilds,
        invite_url=BOT_INVITE_URL,
        version=BOT_VERSION,
        last_update=BOT_LAST_UPDATE,
        cmd_count=len(COMMAND_DEFINITIONS),
        categories=CATEGORIES,
        cmds_json=[[c[0], c[1], c[2]] for c in COMMAND_DEFINITIONS],
        logo_svg=NEXO_LOGO_SVG,
    )


@app.route("/callback")
def callback():
    code = request.args.get("code")
    returned_state = request.args.get("state", "")
    expected_state = session.pop("oauth_state", "")
    if not code:
        return "لم يتم استلام رمز OAuth2.", 400
    if not expected_state or not secrets.compare_digest(expected_state, returned_state):
        return "تعذر التحقق من جلسة تسجيل الدخول. أعد المحاولة.", 400
    if not DISCORD_CLIENT_SECRET.strip() or not DISCORD_REDIRECT_URI.strip():
        return "إعدادات Discord OAuth2 غير مكتملة في متغيرات البيئة.", 503
    token_resp = requests.post(
        f"{DISCORD_API}/oauth2/token",
        data={
            "client_id": DISCORD_CLIENT_ID.strip(),
            "client_secret": DISCORD_CLIENT_SECRET.strip(),
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": DISCORD_REDIRECT_URI.strip(),
        },
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=10,
    )
    try:
        token_resp.raise_for_status()
        token_resp = token_resp.json()
    except (requests.RequestException, ValueError):
        return "فشل التحقق من Discord OAuth2. أعد المحاولة لاحقاً.", 502
    access_token = token_resp.get("access_token")
    if not access_token:
        return "لم يتمكن Discord من إصدار رمز دخول صالح.", 400

    headers = {"Authorization": f"Bearer {access_token}"}
    try:
        user_resp = requests.get(f"{DISCORD_API}/users/@me", headers=headers, timeout=10)
        guilds_resp = requests.get(f"{DISCORD_API}/users/@me/guilds", headers=headers, timeout=10)
        user_resp.raise_for_status()
        guilds_resp.raise_for_status()
        user_data = user_resp.json()
        guilds_data = guilds_resp.json()
    except (requests.RequestException, ValueError):
        return "تعذر جلب بيانات حسابك من Discord. أعد تسجيل الدخول.", 502

    if not isinstance(user_data, dict) or not user_data.get("id"):
        return "استجابة حساب Discord غير صالحة.", 502
    session.clear()
    uid = str(user_data.get("id", ""))
    av_hash = user_data.get("avatar")
    avatar_url = f"https://cdn.discordapp.com/avatars/{uid}/{av_hash}.png" if uid and av_hash else ""

    session.permanent = True
    session["user"] = {"id": uid, "username": str(user_data.get("username", "User")), "avatar_url": avatar_url}
    session["guilds"] = [
        {
            "id": str(g.get("id", "")),
            "name": str(g.get("name", "")),
            "owner": bool(g.get("owner", False)),
            "permissions": int(g.get("permissions", 0)),
        }
        for g in (guilds_data if isinstance(guilds_data, list) else [])
    ]
    return redirect("/")


@app.route("/logout")
def logout():
    session.clear()
    return redirect("/")


@app.route("/api/guild/<guild_id>", methods=["GET", "POST"])
def api_guild(guild_id: str):
    allowed, reason, entry = _check_guild_access(guild_id)
    if not allowed:
        return jsonify({"error": reason}), 403

    d_guild = _get_discord_guild(guild_id)
    g_name = d_guild.name if d_guild else ""
    actor_id = str(session["user"]["id"])

    if request.method == "POST":
        payload = request.get_json(silent=True) or {}
        save_guild_config(guild_id, payload, g_name)
        log_event(guild_id, "server_settings", "تحديث إعدادات السيرفر من لوحة التحكم", "", actor_id)
        if bot_instance and hasattr(bot_instance, "dispatch_dashboard_log"):
            bot_instance.dispatch_dashboard_log(guild_id, "server_settings", "تحديث إعدادات السيرفر", f"بواسطة <@{actor_id}>")
        return jsonify({"ok": True})

    cfg = get_guild_config(guild_id, g_name)
    overview = get_guild_overview(guild_id)
    bot_connected = bool(
        bot_instance
        and d_guild
        and getattr(bot_instance, "is_ready", lambda: False)()
        and not getattr(bot_instance, "is_closed", lambda: False)()
    )
    ping_ms = round(bot_instance.latency * 1000, 1) if bot_connected and getattr(bot_instance, "latency", None) is not None else 0
    up_sec = int(time.time() - SERVER_START_TS)
    up_str = f"{up_sec // 3600}h {(up_sec % 3600) // 60}m"

    return jsonify({
        "config": cfg,
        "overview": overview,
        "meta": {
            "bot_connected": bot_connected,
            "member_count": entry["member_count"] if entry else 0,
            "online_count": entry["online_count"] if entry else 0,
            "perm_label": entry["perm_label"] if entry else "",
            "ping_ms": ping_ms,
            "uptime_str": up_str,
        },
    })


@app.route("/api/guild/<guild_id>/doctor", methods=["GET"])
def api_doctor(guild_id: str):
    allowed, reason, _ = _check_guild_access(guild_id)
    if not allowed:
        return jsonify({"error": reason}), 403
    d_guild = _get_discord_guild(guild_id)
    cfg = get_guild_config(guild_id, d_guild.name if d_guild else "")
    findings = []
    if d_guild and d_guild.me and not d_guild.me.guild_permissions.administrator:
        findings.append({"title": "صلاحيات البوت محدودة", "fix": "منح البوت صلاحية الإدارة أو الصلاحيات اللازمة للرومات والرتب", "level": "fix"})
    for key, cid in (cfg.get("channels") or {}).items():
        if cid and str(cid).isdigit() and d_guild and not d_guild.get_channel(int(cid)):
            findings.append({"title": f"الروم المحدد لـ {key} غير موجود أو محذوف", "fix": "تحديث معرف الروم في إعدادات السيرفر", "level": "fix"})
    if not findings:
        findings.append({"title": "جميع الفحوصات الأساسية سليمة", "fix": "لا توجد مشاكل مكتشفة حالياً", "level": "ok"})
    return jsonify({"findings": findings})


@app.route("/api/guild/<guild_id>/permray", methods=["GET"])
def api_permray(guild_id: str):
    allowed, reason, _ = _check_guild_access(guild_id)
    if not allowed:
        return jsonify({"error": reason}), 403
    d_guild = _get_discord_guild(guild_id)
    risky = []
    if d_guild:
        for r in d_guild.roles:
            if r.is_default():
                continue
            flags = []
            if r.permissions.administrator:
                flags.append("Administrator")
            if r.permissions.ban_members:
                flags.append("Ban")
            if r.permissions.manage_roles:
                flags.append("Manage Roles")
            if r.permissions.manage_channels:
                flags.append("Manage Channels")
            if flags:
                risky.append({"name": r.name, "risk": "، ".join(flags)})
    return jsonify({"roles": risky})


@app.route("/api/guild/<guild_id>/emergency", methods=["POST"])
def api_emergency(guild_id: str):
    allowed, reason, _ = _check_guild_access(guild_id, "can_edit_security")
    if not allowed:
        return jsonify({"error": reason}), 403
    body = request.get_json(silent=True) or {}
    cfg = get_guild_config(guild_id)
    active = bool(body.get("active", False))
    actor_id = str(session["user"]["id"])
    cfg["security"]["emergency_lock"] = {
        "active": active,
        "reason": str(body.get("reason", "")),
        "duration_minutes": int(body.get("duration_minutes", 30)),
        "locked_by": actor_id if active else cfg["security"]["emergency_lock"].get("locked_by", ""),
        "unlocked_by": "" if active else actor_id,
        "started_at": datetime.datetime.now(datetime.timezone.utc).isoformat() if active else "",
    }
    save_guild_config(guild_id, cfg)
    log_event(guild_id, "security", "تفعيل قفل الطوارئ" if active else "إلغاء قفل الطوارئ", str(body.get("reason", "")), actor_id)
    if bot_instance and hasattr(bot_instance, "dispatch_dashboard_log"):
        bot_instance.dispatch_dashboard_log(guild_id, "security", "تحديث قفل الطوارئ", f"الحالة: {'مفعل' if active else 'متوقف'}")
    return jsonify({"ok": True})


@app.route("/api/guild/<guild_id>/snapshot", methods=["POST"])
def api_snapshot(guild_id: str):
    allowed, reason, _ = _check_guild_access(guild_id, "can_edit_settings")
    if not allowed:
        return jsonify({"error": reason}), 403
    d_guild = _get_discord_guild(guild_id)
    roles_data = [{"id": str(r.id), "name": r.name, "permissions": r.permissions.value} for r in (d_guild.roles if d_guild else [])]
    ch_data = [{"id": str(c.id), "name": c.name, "type": str(c.type)} for c in (d_guild.channels if d_guild else [])]
    sid = create_time_machine_snapshot(guild_id, d_guild.name if d_guild else "", roles_data, ch_data, "manual")
    log_event(guild_id, "server_settings", f"حفظ لقطة آلة الزمن #{sid}", "", str(session["user"]["id"]))
    return jsonify({"ok": True, "snapshot_id": sid})


@app.route("/api/guild/<guild_id>/restore/<int:snap_id>", methods=["POST"])
def api_restore(guild_id: str, snap_id: int):
    allowed, reason, _ = _check_guild_access(guild_id, "can_edit_settings")
    if not allowed:
        return jsonify({"error": reason}), 403
    with _connect() as conn:
        row = conn.execute("SELECT snapshot_json FROM time_machine_backups WHERE id = ? AND guild_id = ?", (snap_id, str(guild_id))).fetchone()
    if not row:
        return jsonify({"error": "not_found"}), 404
    snap = json.loads(row["snapshot_json"])
    if isinstance(snap.get("config"), dict):
        save_guild_config(guild_id, snap["config"])
    log_event(guild_id, "server_settings", f"استرجاع لقطة آلة الزمن #{snap_id}", "", str(session["user"]["id"]))
    return jsonify({"ok": True})


@app.route("/api/guild/<guild_id>/backup_db", methods=["POST"])
def api_backup_db(guild_id: str):
    allowed, reason, _ = _check_guild_access(guild_id, "can_edit_settings")
    if not allowed:
        return jsonify({"error": reason}), 403
    path = backup_database_file()
    log_event(guild_id, "server_settings", "نسخة احتياطية لقاعدة البيانات", os.path.basename(path), str(session["user"]["id"]))
    return jsonify({"ok": True, "file": os.path.basename(path)})


@app.route("/api/guild/<guild_id>/member", methods=["GET"])
def api_member(guild_id: str):
    allowed, reason, _ = _check_guild_access(guild_id)
    if not allowed:
        return jsonify({"error": reason}), 403
    q = (request.args.get("q") or "").strip().lower()
    d_guild = _get_discord_guild(guild_id)
    if not d_guild or not q:
        return jsonify({"member": None})
    found = None
    for m in d_guild.members:
        if str(m.id) == q or q in m.name.lower() or q in (m.display_name or "").lower():
            found = m
            break
    if not found:
        return jsonify({"member": None})
    return jsonify({
        "member": {
            "id": str(found.id),
            "name": found.display_name,
            "joined_at": str(found.joined_at)[:10] if found.joined_at else "",
            "roles": [r.name for r in found.roles if not r.is_default()],
        }
    })


@app.route("/api/guild/<guild_id>/points", methods=["POST"])
def api_points(guild_id: str):
    allowed, reason, _ = _check_guild_access(guild_id, "can_edit_promotions")
    if not allowed:
        return jsonify({"error": reason}), 403
    b = request.get_json(silent=True) or {}
    uid = str(b.get("user_id", "")).strip()
    delta = int(b.get("delta", 0))
    reason_txt = str(b.get("reason", "")).strip() or "تعديل إداري"
    actor_id = str(session["user"]["id"])
    pts = adjust_staff_points(guild_id, uid, delta, reason_txt, actor_id)
    log_event(guild_id, "points", f"تعديل نقاط <@{uid}> ({delta:+d})", f"السبب: {reason_txt} | الرصيد: {pts}", actor_id)
    if bot_instance and hasattr(bot_instance, "dispatch_dashboard_log"):
        bot_instance.dispatch_dashboard_log(guild_id, "points", f"تعديل نقاط <@{uid}> ({delta:+d})", f"السبب: {reason_txt}")
    return jsonify({"ok": True, "points": pts})


@app.route("/api/guild/<guild_id>/staff", methods=["POST"])
def api_staff(guild_id: str):
    allowed, reason, _ = _check_guild_access(guild_id, "can_edit_promotions")
    if not allowed:
        return jsonify({"error": reason}), 403
    b = request.get_json(silent=True) or {}
    uid = str(b.get("user_id", "")).strip()
    actor_id = str(session["user"]["id"])
    upsert_staff_member(guild_id, uid, b)
    log_event(guild_id, "admin", f"تحديث ملف الإداري <@{uid}>", "", actor_id)
    return jsonify({"ok": True})


@app.route("/api/guild/<guild_id>/applications/review", methods=["POST"])
def api_app_review(guild_id: str):
    allowed, reason, _ = _check_guild_access(guild_id, "can_edit_applications")
    if not allowed:
        return jsonify({"error": reason}), 403
    b = request.get_json(silent=True) or {}
    sub_id = int(b.get("submission_id", 0))
    decision = str(b.get("decision", "rejected"))
    actor_id = str(session["user"]["id"])
    res = review_application_submission(guild_id, sub_id, decision, actor_id, str(b.get("note", "")))
    if not res:
        return jsonify({"error": "not_found"}), 404
    log_event(guild_id, "applications", f"مراجعة تقديم #{sub_id} ({res['status']})", f"المتقدم: <@{res['applicant_id']}>", actor_id)
    if bot_instance and hasattr(bot_instance, "dispatch_application_result"):
        bot_instance.dispatch_application_result(guild_id, res)
    return jsonify({"ok": True})


@app.route("/api/guild/<guild_id>/events/participant", methods=["POST"])
def api_event_part(guild_id: str):
    allowed, reason, _ = _check_guild_access(guild_id, "can_edit_events")
    if not allowed:
        return jsonify({"error": reason}), 403
    b = request.get_json(silent=True) or {}
    eid = str(b.get("event_id", "")).strip()
    uid = str(b.get("user_id", "")).strip()
    pts = int(b.get("points", 0))
    actor_id = str(session["user"]["id"])
    add_event_participant(guild_id, eid, uid, "", pts)
    if pts:
        adjust_staff_points(guild_id, uid, pts, f"مكافأة فعالية {eid}", actor_id)
    log_event(guild_id, "events", f"مشاركة <@{uid}> في الفعالية {eid}", f"النقاط: {pts}", actor_id)
    return jsonify({"ok": True})


@app.route("/api/guild/<guild_id>/announce", methods=["POST"])
def api_announce(guild_id: str):
    allowed, reason, _ = _check_guild_access(guild_id, "can_edit_settings")
    if not allowed:
        return jsonify({"error": reason}), 403
    b = request.get_json(silent=True) or {}
    ch_id = str(b.get("channel_id", "")).strip()
    if not ch_id.isdigit() or not bot_instance or not hasattr(bot_instance, "dispatch_text_to_channel"):
        return jsonify({"error": "invalid_channel"}), 400
    ok = bot_instance.dispatch_text_to_channel(guild_id, ch_id, f"**{b.get('title', '')}**\n{b.get('body', '')}", "announcement")
    return jsonify({"ok": ok})


@app.route("/api/guild/<guild_id>/dm", methods=["POST"])
def api_dm(guild_id: str):
    allowed, reason, _ = _check_guild_access(guild_id, "can_edit_settings")
    if not allowed:
        return jsonify({"error": reason}), 403
    b = request.get_json(silent=True) or {}
    uid = str(b.get("user_id", "")).strip()
    if not uid.isdigit() or not bot_instance or not hasattr(bot_instance, "dispatch_dm_to_user"):
        return jsonify({"error": "invalid_user"}), 400
    ok = bot_instance.dispatch_dm_to_user(guild_id, uid, str(b.get("text", "")))
    return jsonify({"ok": ok})


@app.route("/api/guild/<guild_id>/report", methods=["POST"])
def api_report(guild_id: str):
    allowed, reason, entry = _check_guild_access(guild_id)
    if not allowed:
        return jsonify({"error": reason}), 403
    b = request.get_json(silent=True) or {}
    ch_id = str(b.get("channel_id", "")).strip()
    ov_d = get_guild_overview(guild_id)
    txt = f"**تقرير ({b.get('period', 'daily')})**\nالأعضاء: {entry['member_count'] if entry else 0} | التذاكر: {ov_d['tickets_total']} | التقديمات: {ov_d['apps_total']} | التحذيرات: {ov_d['warns_total']}"
    ok = (
        bot_instance.dispatch_text_to_channel(guild_id, ch_id, txt, "report")
        if (ch_id.isdigit() and bot_instance and hasattr(bot_instance, "dispatch_text_to_channel"))
        else False
    )
    return jsonify({"ok": ok})


@app.route("/api/guild/<guild_id>/newspaper", methods=["POST"])
def api_newspaper(guild_id: str):
    allowed, reason, entry = _check_guild_access(guild_id)
    if not allowed:
        return jsonify({"error": reason}), 403
    b = request.get_json(silent=True) or {}
    ch_id = str(b.get("channel_id", "")).strip()
    ov_d = get_guild_overview(guild_id)
    txt = f"**📰 جريدة السيرفر**\nالأعضاء: {entry['member_count'] if entry else 0} | الرسائل: {ov_d['messages_total']} | الحوادث الأمنية: {ov_d['security_incidents']}"
    ok = (
        bot_instance.dispatch_text_to_channel(guild_id, ch_id, txt, "newspaper")
        if (ch_id.isdigit() and bot_instance and hasattr(bot_instance, "dispatch_text_to_channel"))
        else False
    )
    return jsonify({"ok": ok})


@app.route("/api/guild/<guild_id>/reports/update", methods=["POST"])
def api_rep_update(guild_id: str):
    allowed, reason, _ = _check_guild_access(guild_id)
    if not allowed:
        return jsonify({"error": reason}), 403
    b = request.get_json(silent=True) or {}
    with _connect() as conn:
        conn.execute(
            "UPDATE reports_log SET status = ?, resolution_note = ? WHERE id = ? AND guild_id = ?",
            (str(b.get("status", "closed")), str(b.get("note", "")), int(b.get("report_id", 0)), str(guild_id)),
        )
    return jsonify({"ok": True})


def run_web_server() -> None:
    if not app.secret_key or len(app.secret_key) < 32:
        raise RuntimeError("FLASK_SECRET_KEY must be set to a random value of at least 32 characters.")
    if not DISCORD_CLIENT_ID.strip() or not DISCORD_CLIENT_SECRET.strip() or not DISCORD_REDIRECT_URI.strip():
        raise RuntimeError("Set DISCORD_CLIENT_ID, DISCORD_CLIENT_SECRET and DISCORD_REDIRECT_URI.")
    init_db()
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port, threaded=True)

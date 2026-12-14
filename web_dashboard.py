import os
import uuid
from typing import Any

import requests
from flask import Flask, jsonify, redirect, render_template_string, request, session

from commands_catalog import CATEGORIES, COMMAND_DEFINITIONS
from database import (
    add_event_participant,
    adjust_staff_points,
    create_application_submission,
    get_guild_config,
    get_guild_overview,
    init_db,
    log_event,
    review_application_submission,
    save_guild_config,
    upsert_staff_member,
)

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "nexo-system-enterprise-secret-2026")

DISCORD_CLIENT_ID = os.getenv("DISCORD_CLIENT_ID", "1582062316956950591")
DISCORD_CLIENT_SECRET = os.getenv("DISCORD_CLIENT_SECRET", "")
DISCORD_REDIRECT_URI = os.getenv("DISCORD_REDIRECT_URI", "https://bestbot-production-d4751c74.up.railway.app/callback")
BOT_INVITE_URL = (
    "https://discord.com/oauth2/authorize?client_id=1582062316956950591"
    "&permissions=8&integration_type=0&scope=bot+applications.commands"
)
DISCORD_API = "https://discord.com/api/v10"

NEXO_LOGO_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200" width="100%" height="100%">
  <defs>
    <linearGradient id="nxBgGrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#3f3f46"/>
      <stop offset="55%" stop-color="#18181b"/>
      <stop offset="100%" stop-color="#09090b"/>
    </linearGradient>
    <pattern id="nxGrid" width="20" height="20" patternUnits="userSpaceOnUse">
      <path d="M 20 0 L 0 0 0 20" fill="none" stroke="rgba(255,255,255,0.06)" stroke-width="1"/>
    </pattern>
  </defs>
  <rect width="200" height="200" rx="34" fill="url(#nxBgGrad)"/>
  <rect width="200" height="200" rx="34" fill="url(#nxGrid)"/>
  <g transform="translate(102, 102) rotate(-22)">
    <rect x="-44" y="-58" width="88" height="44" rx="13" fill="#fafafa"/>
    <path d="M-44 -4 Q-44 -8 -40 -8 L40 -8 Q44 -8 44 -4 L44 14 Q44 20 38 20 L-22 20 Q-38 20 -44 6 Z" fill="#f4f4f6"/>
    <path d="M-44 30 Q-44 26 -40 26 L40 26 Q44 26 44 30 L44 48 Q44 54 38 54 L-22 54 Q-38 54 -44 40 Z" fill="#e4e4e7"/>
  </g>
</svg>"""

bot_instance = None


def set_bot_instance(b: Any) -> None:
    global bot_instance
    bot_instance = b


def _bot_has_guild(guild_id: str) -> bool:
    if not bot_instance or not str(guild_id).isdigit():
        return False
    return bot_instance.get_guild(int(guild_id)) is not None


def _get_authorized_guilds() -> list[dict[str, Any]]:
    user = session.get("user")
    if not user:
        return []
    uid = str(user.get("id", ""))
    result = []
    for g in session.get("guilds", []):
        gid = str(g.get("id", ""))
        if not _bot_has_guild(gid):
            continue
        perms = int(g.get("permissions", 0))
        is_admin = bool(g.get("owner")) or bool(perms & 0x8) or bool(perms & 0x20)
        cfg = get_guild_config(gid, str(g.get("name", "")))
        access = cfg.get("dashboard_access", {})
        allowed_users = [str(x) for x in access.get("allowed_users", [])]
        if is_admin or (uid and uid in allowed_users):
            result.append({
                "id": gid,
                "name": str(g.get("name", f"Guild {gid}")),
                "is_admin": is_admin,
                "member_permissions": access.get("member_permissions", {}),
            })
    return result


def _check_guild_access(guild_id: str, required_perm: str | None = None) -> tuple[bool, str, dict[str, Any] | None]:
    if "user" not in session:
        return False, "unauthorized", None
    gid = str(guild_id)
    if not _bot_has_guild(gid):
        return False, "bot_not_in_guild", None
    authorized = {x["id"]: x for x in _get_authorized_guilds()}
    entry = authorized.get(gid)
    if not entry:
        return False, "forbidden", None
    if required_perm and not entry["is_admin"]:
        if not entry.get("member_permissions", {}).get(required_perm, False):
            return False, "permission_denied", entry
    return True, "ok", entry


LOGIN_HTML = """
<!DOCTYPE html>
<html lang="ar" dir="rtl">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>NEXO SYSTEM — بوابة الدخول</title>
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; font-family: 'Segoe UI', Tahoma, sans-serif; }
    body {
      min-height: 100vh;
      background: radial-gradient(circle at 20% 20%, rgba(161,161,170,0.14), transparent 45%),
                  linear-gradient(145deg, #070709 0%, #141418 55%, #09090c 100%);
      color: #f4f4f6;
      display: grid;
      place-items: center;
      padding: 20px;
    }
    .card {
      width: 100%; max-width: 470px;
      background: rgba(20,20,26,0.92);
      border: 1px solid rgba(255,255,255,0.11);
      border-radius: 22px;
      padding: 32px 26px;
      text-align: center;
      box-shadow: 0 24px 60px rgba(0,0,0,0.65);
    }
    .logo { width: 88px; height: 88px; margin: 0 auto 16px; border-radius: 22px; overflow: hidden; border: 1px solid rgba(255,255,255,0.16); }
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
    <div class="logo">{{ logo_svg | safe }}</div>
    <h1>NEXO SYSTEM</h1>
    <p>منظومة إدارة السيرفرات المتكاملة: ترقيات ونقاط، تقديمات، إدارة، فعاليات، حماية، تذاكر، لوقات، وأكثر من 230 أمراً.</p>
    <a href="{{ oauth_url }}" class="btn btn-primary">تسجيل الدخول عبر Discord</a>
    <a href="{{ invite_url }}" target="_blank" class="btn btn-ghost">إضافة البوت إلى سيرفرك</a>
  </div>
</body>
</html>
"""

DASHBOARD_HTML = """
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
    }
    * { box-sizing: border-box; margin: 0; padding: 0; font-family: 'Segoe UI', Tahoma, sans-serif; }
    body { background: var(--bg); color: var(--text); display: flex; min-height: 100vh; }
    .sidebar {
      width: 270px; background: var(--side); border-left: 1px solid var(--border);
      padding: 16px 12px; position: sticky; top: 0; height: 100vh; overflow-y: auto;
      display: flex; flex-direction: column; gap: 4px; z-index: 50; transition: 0.22s;
    }
    .brand { display: flex; align-items: center; gap: 10px; padding: 6px 8px 14px; border-bottom: 1px solid var(--border); margin-bottom: 8px; }
    .logo-sm { width: 42px; height: 42px; border-radius: 11px; overflow: hidden; border: 1px solid var(--border); flex-shrink: 0; }
    .nav-btn {
      width: 100%; background: transparent; border: 1px solid transparent; color: var(--muted);
      padding: 9px 12px; border-radius: 9px; text-align: right; cursor: pointer; font-size: 13px;
      display: flex; justify-content: space-between; align-items: center; transition: 0.16s;
    }
    .nav-btn:hover { background: rgba(255,255,255,0.04); color: var(--text); }
    .nav-btn.active { background: rgba(255,255,255,0.1); border-color: rgba(255,255,255,0.18); color: #fff; font-weight: 600; }
    .main { flex: 1; padding: 20px 24px; max-width: 1480px; margin: 0 auto; width: 100%; }
    .topbar {
      background: var(--card); border: 1px solid var(--border); border-radius: 14px;
      padding: 12px 16px; display: flex; justify-content: space-between; align-items: center;
      flex-wrap: wrap; gap: 10px; margin-bottom: 18px;
    }
    .row-flex { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
    select, input, textarea {
      background: #0c0c10; color: var(--text); border: 1px solid var(--border);
      padding: 9px 11px; border-radius: 9px; font-size: 13px; outline: none;
    }
    .field { margin-top: 10px; }
    .field label { display: block; font-size: 12.5px; color: #d4d4d8; margin-bottom: 4px; }
    .field input, .field select, .field textarea { width: 100%; }
    .btn {
      background: var(--elev); color: #fff; border: 1px solid var(--border);
      padding: 9px 14px; border-radius: 9px; cursor: pointer; font-size: 13px; font-weight: 600;
      text-decoration: none; display: inline-flex; align-items: center; gap: 6px; transition: 0.16s;
    }
    .btn:hover { background: #2a2a38; }
    .btn-primary { background: #ffffff; color: #09090b; border-color: transparent; }
    .btn-primary:hover { background: #e4e4e7; }
    .btn-invite { background: linear-gradient(135deg, #27272a, #18181b); border-color: rgba(255,255,255,0.22); }
    .grid-stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)); gap: 12px; margin-bottom: 18px; }
    .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(330px, 1fr)); gap: 16px; margin-bottom: 16px; }
    .grid-3 { display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 14px; margin-bottom: 14px; }
    .card {
      background: var(--card); border: 1px solid var(--border); border-radius: 14px; padding: 16px;
    }
    .card-title { font-size: 15px; font-weight: 700; margin-bottom: 10px; padding-bottom: 8px; border-bottom: 1px solid var(--border); display: flex; justify-content: space-between; align-items: center; }
    .stat-v { font-size: 24px; font-weight: 800; margin-top: 4px; }
    .stat-k { font-size: 12px; color: var(--muted); }
    .section { display: none; }
    .section.active { display: block; }
    .item-row { display: flex; justify-content: space-between; align-items: center; padding: 9px 4px; border-bottom: 1px solid var(--border); gap: 10px; font-size: 13px; }
    .item-row:last-child { border-bottom: none; }
    .badge { font-size: 11px; padding: 2px 8px; border-radius: 999px; background: rgba(255,255,255,0.08); color: #e4e4e7; }
    .toast { position: fixed; bottom: 20px; left: 20px; background: #18181f; color: #fff; border: 1px solid rgba(255,255,255,0.2); padding: 11px 16px; border-radius: 10px; z-index: 999; display: none; font-size: 13px; }
    .mob-btn { display: none; }
    @media (max-width: 900px) {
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
      <div class="logo-sm">{{ logo_svg | safe }}</div>
      <div>
        <div style="font-weight:800; font-size:14px; letter-spacing:1.2px;">NEXO SYSTEM</div>
        <div style="font-size:11px; color:var(--muted);">إدارة متكاملة للسيرفر</div>
      </div>
    </div>
    <button class="nav-btn active" onclick="tab('overview', this)"><span>📊 الإحصائيات</span><span class="badge">LIVE</span></button>
    <button class="nav-btn" onclick="tab('promotions', this)"><span>🎖️ الترقيات والنقاط</span></button>
    <button class="nav-btn" onclick="tab('applications', this)"><span>📝 التقديمات</span></button>
    <button class="nav-btn" onclick="tab('staff', this)"><span>👥 قسم الإدارة</span></button>
    <button class="nav-btn" onclick="tab('events', this)"><span>🎉 قسم الفعاليات</span></button>
    <button class="nav-btn" onclick="tab('security', this)"><span>🛡️ الحماية والأمان</span></button>
    <button class="nav-btn" onclick="tab('logs', this)"><span>📜 نظام اللوقات</span><span class="badge">14</span></button>
    <button class="nav-btn" onclick="tab('access', this)"><span>🔐 الإعدادات والصلاحيات</span></button>
    <button class="nav-btn" onclick="tab('tickets', this)"><span>🎫 نظام التكتات</span></button>
    <button class="nav-btn" onclick="tab('commands', this)"><span>⚡ الأوامر ({{ cmd_count }})</span></button>
    <button class="nav-btn" onclick="tab('design', this)"><span>🎨 الهوية والتخصيص</span></button>
  </aside>

  <main class="main">
    <header class="topbar">
      <div class="row-flex">
        <button class="btn mob-btn" onclick="document.getElementById('sidebar').classList.toggle('open')">☰</button>
        <strong>{{ user['username'] }}</strong>
        <span class="badge" id="guildBadge">سيرفر متصل</span>
      </div>
      <div class="row-flex">
        <select id="guildSelect" onchange="loadGuild()" style="min-width:210px;">
          {% for g in guilds %}
          <option value="{{ g['id'] }}">{{ g['name'] }}</option>
          {% endfor %}
        </select>
        <a href="{{ invite_url }}" target="_blank" class="btn btn-invite">➕ إضافة البوت إلى سيرفرك</a>
        <button class="btn btn-primary" onclick="saveConfig()">💾 حفظ الإعدادات</button>
        <a href="/logout" class="btn">خروج</a>
      </div>
    </header>

    {% if not guilds %}
    <div class="card">
      <div class="card-title">لا توجد سيرفرات متاحة حالياً</div>
      <p style="color:var(--muted); font-size:13.5px; margin-bottom:12px;">تأكد من إضافة البوت إلى سيرفرك أولاً ثم تحديث الصفحة، وأن تملك صلاحية الإدارة أو سماحاً مخصصاً.</p>
      <a href="{{ invite_url }}" target="_blank" class="btn btn-primary">إضافة البوت إلى سيرفرك</a>
    </div>
    {% endif %}

    <!-- الإحصائيات -->
    <section id="sec-overview" class="section active">
      <div class="grid-stats">
        <div class="card"><div class="stat-k">الأعضاء</div><div class="stat-v" id="ov-members">0</div></div>
        <div class="card"><div class="stat-k">التكتات (مفتوحة/الكل)</div><div class="stat-v" id="ov-tickets">0 / 0</div></div>
        <div class="card"><div class="stat-k">التقديمات</div><div class="stat-v" id="ov-apps">0</div></div>
        <div class="card"><div class="stat-k">الترقيات</div><div class="stat-v" id="ov-promos">0</div></div>
        <div class="card"><div class="stat-k">حوادث الحماية</div><div class="stat-v" id="ov-sec">0</div></div>
      </div>
      <div class="grid-2">
        <div class="card">
          <div class="card-title"><span>مؤشرات النشاط</span></div>
          <canvas id="ovChart" height="145"></canvas>
        </div>
        <div class="card">
          <div class="card-title"><span>آخر السجلات والتعديلات</span></div>
          <div id="ov-logs" style="max-height:240px; overflow-y:auto;"></div>
        </div>
      </div>
    </section>

    <!-- 1. الترقيات والنقاط -->
    <section id="sec-promotions" class="section">
      <div class="grid-2">
        <div class="card">
          <div class="card-title"><span>مسارات الترقيات وإضافة مسار</span></div>
          <div class="grid-2">
            <div class="field"><label>اسم المسار</label><input id="trk-name" placeholder="مثال: مشرف ← إداري" /></div>
            <div class="field"><label>النقاط المطلوبة</label><input type="number" id="trk-pts" value="25" min="1" /></div>
            <div class="field"><label>الرتبة الحالية (Role ID)</label><input id="trk-from" placeholder="اختياري" /></div>
            <div class="field"><label>الرتبة الجديدة (Role ID)</label><input id="trk-to" placeholder="Role ID المطلوب" /></div>
          </div>
          <button class="btn btn-primary" style="margin-top:10px;" onclick="addTrack()">+ إضافة مسار ترقية</button>
          <div id="tracks-list" style="margin-top:12px;"></div>
        </div>
        <div class="card">
          <div class="card-title"><span>إضافة أو خصم نقاط إداري مع السبب</span></div>
          <div class="grid-2">
            <div class="field"><label>معرف الإداري (User ID)</label><input id="pt-uid" placeholder="123456789012345678" /></div>
            <div class="field"><label>مقدار النقاط (+ أو -)</label><input type="number" id="pt-delta" value="5" /></div>
          </div>
          <div class="field"><label>السبب (إلزامي للتوثيق في اللوقات)</label><input id="pt-reason" placeholder="مثال: استلام تذاكر وتنظيم فعالية" /></div>
          <button class="btn btn-primary" style="margin-top:10px;" onclick="applyPoints()">تنفيذ العملية وحفظها</button>
          <div id="pts-history" style="margin-top:12px; max-height:200px; overflow-y:auto;"></div>
        </div>
      </div>
    </section>

    <!-- 2. التقديمات -->
    <section id="sec-applications" class="section">
      <div class="grid-2">
        <div class="card">
          <div class="card-title"><span>إنشاء نموذج تقديم جديد</span></div>
          <div class="field"><label>اسم التقديم</label><input id="app-title" placeholder="مثال: تقديم إدارة / تقديم مختبرين" /></div>
          <div class="field"><label>وصف التقديم</label><input id="app-desc" placeholder="وصف مختصر للمتقدم" /></div>
          <div class="grid-2">
            <div class="field"><label>الرتبة الممنوحة عند القبول (Role ID)</label><input id="app-role" /></div>
            <div class="field"><label>مسؤولو المراجعة (IDs مفصولة بفاصلة)</label><input id="app-reviewers" /></div>
          </div>
          <div class="field">
            <label>الأسئلة (أكثر من 6 أسئلة: سطر لكل سؤال بصيغة: السؤال | نص أو نعم/لا)</label>
            <textarea id="app-questions" rows="7" placeholder="ما اسمك وعمرك؟ | نص&#10;هل تتفرغ يومياً للمساعدة؟ | نعم أو لا&#10;ما خبرتك السابقة في الإدارة؟ | نص&#10;هل تقبل بالقوانين والالتزام؟ | نعم أو لا&#10;كيف تتعامل مع المخالفين؟ | نص&#10;ما أكثر قسم تجيده؟ | نص&#10;هل لديك أي ملاحظات إضافية؟ | نص"></textarea>
          </div>
          <button class="btn btn-primary" style="margin-top:10px;" onclick="createAppForm()">إنشاء التقديم</button>
        </div>
        <div class="card">
          <div class="card-title"><span>النماذج والطلبات الواردة</span></div>
          <div id="apps-forms-list" style="margin-bottom:12px;"></div>
          <div id="apps-subs-list" style="max-height:280px; overflow-y:auto;"></div>
        </div>
      </div>
    </section>

    <!-- 3. قسم الإدارة -->
    <section id="sec-staff" class="section">
      <div class="card">
        <div class="card-title"><span>إدارة الطاقم والإجازات والتحذيرات والأداء</span></div>
        <div class="grid-3">
          <div class="field"><label>User ID للإداري</label><input id="stf-uid" /></div>
          <div class="field"><label>المسمى / الرتبة الإدارية</label><input id="stf-role" placeholder="مشرف عام" /></div>
          <div class="field"><label>حالة الإجازة</label>
            <select id="stf-leave">
              <option value="نشط">نشط</option>
              <option value="في إجازة">في إجازة</option>
              <option value="غياب">غياب</option>
            </select>
          </div>
        </div>
        <div class="grid-2">
          <div class="field"><label>سبب الإجازة أو المخالفة</label><input id="stf-reason" /></div>
          <div class="field"><label>ملاحظات / إنجازات</label><input id="stf-notes" /></div>
        </div>
        <button class="btn btn-primary" style="margin-top:10px;" onclick="saveStaffRecord()">حفظ بيانات الإداري</button>
        <div id="staff-table" style="margin-top:14px;"></div>
      </div>
    </section>

    <!-- 4. قسم الفعاليات -->
    <section id="sec-events" class="section">
      <div class="grid-2">
        <div class="card">
          <div class="card-title"><span>جدولة فعالية جديدة</span></div>
          <div class="field"><label>اسم الفعالية</label><input id="ev-title" placeholder="بطولة / فعالية أسئلة" /></div>
          <div class="grid-2">
            <div class="field"><label>التاريخ والوقت</label><input id="ev-date" placeholder="2026-12-20 21:00" /></div>
            <div class="field"><label>الجائزة / المكافأة</label><input id="ev-reward" placeholder="رتبة VIP + 10 نقاط" /></div>
          </div>
          <div class="field"><label>المسؤولون والمنظمون (IDs مفصولة بفاصلة)</label><input id="ev-hosts" /></div>
          <button class="btn btn-primary" style="margin-top:10px;" onclick="createEventItem()">إضافة الفعالية</button>
        </div>
        <div class="card">
          <div class="card-title"><span>الفعاليات والمشاركون ومنح النقاط</span></div>
          <div id="events-list"></div>
          <div class="grid-3" style="margin-top:10px;">
            <div class="field"><label>Event ID</label><input id="evp-eid" /></div>
            <div class="field"><label>User ID المشارك</label><input id="evp-uid" /></div>
            <div class="field"><label>نقاط المكافأة</label><input type="number" id="evp-pts" value="3" /></div>
          </div>
          <button class="btn" style="margin-top:8px;" onclick="registerEventParticipant()">تسجيل مشارك ومنح نقاط</button>
        </div>
      </div>
    </section>

    <!-- 5. الحماية والأمان -->
    <section id="sec-security" class="section">
      <div class="card">
        <div class="card-title"><span>منظومة الحماية والأمان المتكاملة</span></div>
        <div class="item-row"><span>تفعيل الحماية الشاملة</span><input type="checkbox" id="s-en" /></div>
        <div class="item-row"><span>حماية ضد التخريب (Anti-Nuke)</span><input type="checkbox" id="s-nuke" /></div>
        <div class="item-row"><span>حماية ضد السبام</span><input type="checkbox" id="s-spam" /></div>
        <div class="item-row"><span>حماية ضد المنشن الجماعي</span><input type="checkbox" id="s-mention" /></div>
        <div class="item-row"><span>حماية ضد الروابط المشبوهة</span><input type="checkbox" id="s-links" /></div>
        <div class="item-row"><span>حماية حذف وإنشاء الرومات والرتب</span><input type="checkbox" id="s-ch" /></div>
        <div class="item-row"><span>مراقبة التغييرات الإدارية</span><input type="checkbox" id="s-audit" /></div>
        <div class="grid-2">
          <div class="field"><label>العقوبة التلقائية</label>
            <select id="s-punish">
              <option value="strip_roles">سحب الرتب الحساسة</option>
              <option value="timeout">تايم أوت</option>
              <option value="kick">طرد (Kick)</option>
              <option value="ban">حظر (Ban)</option>
            </select>
          </div>
          <div class="field"><label>قائمة السماح Whitelist (User IDs مفصولة بفاصلة)</label><input id="s-wl" /></div>
        </div>
      </div>
    </section>

    <!-- 6. اللوقات -->
    <section id="sec-logs" class="section">
      <div class="card">
        <div class="card-title"><span>تخصيص رومات اللوقات (14 قسماً)</span></div>
        <div class="grid-2" id="logs-grid"></div>
      </div>
    </section>

    <!-- 7. الإعدادات والصلاحيات -->
    <section id="sec-access" class="section">
      <div class="card">
        <div class="card-title"><span>صلاحيات دخول وتعديل لوحة التحكم</span></div>
        <div class="grid-2">
          <div class="field"><label>الأشخاص المصرح لهم (User IDs مفصولة بفاصلة)</label><input id="acc-users" /></div>
          <div class="field"><label>الرتب المصرح لها (Role IDs مفصولة بفاصلة)</label><input id="acc-roles" /></div>
        </div>
        <div class="item-row"><span>السماح بتعديل الحماية</span><input type="checkbox" id="perm-sec" /></div>
        <div class="item-row"><span>السماح بتعديل التكتات</span><input type="checkbox" id="perm-tkt" /></div>
        <div class="item-row"><span>السماح بتعديل التقديمات</span><input type="checkbox" id="perm-app" /></div>
        <div class="item-row"><span>السماح بتعديل الترقيات والنقاط</span><input type="checkbox" id="perm-prm" /></div>
        <div class="item-row"><span>السماح بتعديل الفعاليات</span><input type="checkbox" id="perm-evt" /></div>
        <div class="item-row"><span>السماح بتعديل اللوقات</span><input type="checkbox" id="perm-log" /></div>
      </div>
    </section>

    <!-- 8. نظام التكتات -->
    <section id="sec-tickets" class="section">
      <div class="card">
        <div class="card-title"><span>إدارة أنواع التكتات والإعدادات</span></div>
        <div class="grid-2">
          <div class="field"><label>اسم نوع التذكرة الجديد</label><input id="tkt-name" placeholder="مثال: شكوى / استفسار" /></div>
          <div class="field"><label>Category ID</label><input id="tkt-cat" /></div>
          <div class="field"><label>رتب المسؤولين (Role IDs مفصولة بفاصلة)</label><input id="tkt-roles" /></div>
          <div class="field"><label>رسالة فتح التذكرة</label><input id="tkt-msg" value="تم فتح التذكرة، سيقوم فريق الدعم بالرد قريباً." /></div>
        </div>
        <button class="btn btn-primary" style="margin-top:10px;" onclick="addTicketType()">+ إضافة نوع تذكرة</button>
        <div id="ticket-types-list" style="margin-top:12px;"></div>
      </div>
    </section>

    <!-- 9. الأوامر -->
    <section id="sec-commands" class="section">
      <div class="card">
        <div class="card-title"><span>كتالوج الأوامر ({{ cmd_count }} أمر)</span></div>
        <div class="grid-2">
          <input id="cmd-q" placeholder="ابحث باسم الأمر..." oninput="renderCmds()" />
          <select id="cmd-cat" onchange="renderCmds()">
            <option value="all">جميع الأقسام</option>
            {% for k, v in categories.items() %}
            <option value="{{ k }}">{{ v }}</option>
            {% endfor %}
          </select>
        </div>
        <div id="cmd-list" style="margin-top:12px; max-height:420px; overflow-y:auto;"></div>
      </div>
    </section>

    <!-- 10. الهوية والتخصيص -->
    <section id="sec-design" class="section">
      <div class="card">
        <div class="card-title"><span>تخصيص الهوية والبادئة</span></div>
        <div class="grid-2">
          <div class="field"><label>بادئة البوت (Prefix)</label><input id="d-prefix" maxlength="5" /></div>
          <div class="field"><label>لون الإمبيدات (HEX)</label><input id="d-color" /></div>
          <div class="field"><label>تذييل الإمبيدات (Footer)</label><input id="d-footer" /></div>
          <div class="field"><label>رابط صورة مصغرة (Thumbnail)</label><input id="d-thumb" /></div>
        </div>
      </div>
    </section>
  </main>

  <div class="toast" id="toast"></div>

  <script>
    let cfg = {};
    let ov = {};
    let chart = null;
    const cmds = {{ cmds_json | tojson }};
    const logFields = [
      ['members', 'لوق دخول وخروج الأعضاء'],
      ['messages', 'لوق الرسائل والحذف والتعديل'],
      ['roles', 'لوق الرتب والصلاحيات'],
      ['penalties', 'لوق الباند والطرد والتايم أوت'],
      ['tickets', 'لوق التكتات'],
      ['applications', 'لوق التقديمات والقبول والرفض'],
      ['promotions', 'لوق الترقيات'],
      ['points', 'لوق النقاط'],
      ['admin', 'لوق الإدارة'],
      ['security', 'لوق الحماية والسبام'],
      ['server_settings', 'لوق التغييرات في إعدادات السيرفر'],
      ['events', 'لوق الفعاليات'],
      ['channels', 'لوق القنوات'],
      ['general', 'اللوق العام الاحتياطي']
    ];

    function notify(msg) {
      const el = document.getElementById('toast');
      el.innerText = msg;
      el.style.display = 'block';
      clearTimeout(window._t);
      window._t = setTimeout(() => { el.style.display = 'none'; }, 3000);
    }

    function tab(name, btn) {
      document.querySelectorAll('.section').forEach(s => s.classList.remove('active'));
      document.querySelectorAll('.nav-btn').forEach(b => b.classList.remove('active'));
      const el = document.getElementById('sec-' + name);
      if (el) el.classList.add('active');
      if (btn) btn.classList.add('active');
      document.getElementById('sidebar').classList.remove('open');
    }

    function gid() {
      const sel = document.getElementById('guildSelect');
      return sel ? sel.value : '';
    }

    async function loadGuild() {
      const id = gid();
      if (!id) return;
      const r = await fetch('/api/guild/' + id);
      const data = await r.json();
      if (!r.ok) { notify(data.error || 'تعذر التحميل'); return; }
      cfg = data.config || {};
      ov = data.overview || {};

      document.getElementById('ov-members').innerText = data.member_count || 0;
      document.getElementById('ov-tickets').innerText = `${ov.tickets_open || 0} / ${ov.tickets_total || 0}`;
      document.getElementById('ov-apps').innerText = ov.apps_total || 0;
      document.getElementById('ov-promos').innerText = ov.promotions_total || 0;
      document.getElementById('ov-sec').innerText = ov.security_incidents || 0;

      document.getElementById('ov-logs').innerHTML = (ov.recent_logs || []).map(x =>
        `<div class="item-row"><span><strong>[${x.category}]</strong> ${x.action}</span><span class="badge">${x.actor_id}</span></div>`
      ).join('') || '<div style="color:var(--muted)">لا توجد سجلات بعد</div>';

      const ctx = document.getElementById('ovChart').getContext('2d');
      if (chart) chart.destroy();
      chart = new Chart(ctx, {
        type: 'bar',
        data: {
          labels: ['التكتات', 'التقديمات', 'الترقيات', 'الحماية'],
          datasets: [{ data: [ov.tickets_total || 0, ov.apps_total || 0, ov.promotions_total || 0, ov.security_incidents || 0], backgroundColor: ['#71717a', '#a1a1aa', '#e4e4e7', '#ef4444'], borderRadius: 6 }]
        },
        options: { plugins: { legend: { display: false } }, scales: { x: { ticks: { color: '#d4d4d8' } }, y: { ticks: { color: '#9ca3af' } } } }
      });

      const sec = cfg.security || {};
      document.getElementById('s-en').checked = !!sec.enabled;
      document.getElementById('s-nuke').checked = !!sec.anti_nuke;
      document.getElementById('s-spam').checked = !!sec.anti_spam;
      document.getElementById('s-mention').checked = !!sec.anti_mass_mention;
      document.getElementById('s-links').checked = !!sec.anti_suspicious_links;
      document.getElementById('s-ch').checked = !!sec.anti_channel_nuke;
      document.getElementById('s-audit').checked = !!sec.audit_watch;
      document.getElementById('s-punish').value = sec.punishment || 'strip_roles';
      document.getElementById('s-wl').value = (sec.whitelist_users || []).join(', ');

      document.getElementById('logs-grid').innerHTML = logFields.map(([k, lbl]) =>
        `<div class="field"><label>${lbl}</label><input id="lg-${k}" value="${(cfg.logs || {})[k] || ''}" placeholder="Channel ID" /></div>`
      ).join('');

      const acc = cfg.dashboard_access || {};
      const mp = acc.member_permissions || {};
      document.getElementById('acc-users').value = (acc.allowed_users || []).join(', ');
      document.getElementById('acc-roles').value = (acc.allowed_roles || []).join(', ');
      document.getElementById('perm-sec').checked = !!mp.can_edit_security;
      document.getElementById('perm-tkt').checked = !!mp.can_edit_tickets;
      document.getElementById('perm-app').checked = !!mp.can_edit_applications;
      document.getElementById('perm-prm').checked = !!mp.can_edit_promotions;
      document.getElementById('perm-evt').checked = !!mp.can_edit_events;
      document.getElementById('perm-log').checked = !!mp.can_edit_logs;

      document.getElementById('d-prefix').value = cfg.prefix || '!';
      document.getElementById('d-color').value = cfg.embed_color || '#2B2D31';
      document.getElementById('d-footer').value = cfg.embed_footer || '';
      document.getElementById('d-thumb').value = cfg.embed_thumbnail || '';

      renderPromotions();
      renderApplications();
      renderStaff();
      renderEvents();
      renderTicketTypes();
      renderCmds();
    }

    function renderPromotions() {
      const tracks = ((cfg.promotions || {}).tracks) || [];
      document.getElementById('tracks-list').innerHTML = tracks.map(t =>
        `<div class="item-row"><span><strong>${t.name}</strong> — ${t.required_points} نقطة</span><button class="btn" onclick="delTrack('${t.id}')">حذف</button></div>`
      ).join('') || '<div style="color:var(--muted)">لا توجد مسارات ترقية</div>';

      document.getElementById('pts-history').innerHTML = (ov.point_history || []).map(h =>
        `<div class="item-row"><span>إداري <code>${h.user_id}</code> (${h.delta > 0 ? '+' + h.delta : h.delta}) — ${h.reason}</span></div>`
      ).join('') || '';
    }

    function addTrack() {
      const name = document.getElementById('trk-name').value.trim();
      const pts = parseInt(document.getElementById('trk-pts').value || '10', 10);
      const fromR = document.getElementById('trk-from').value.trim();
      const toR = document.getElementById('trk-to').value.trim();
      if (!name) return notify('أدخل اسم المسار');
      cfg.promotions = cfg.promotions || {};
      cfg.promotions.tracks = cfg.promotions.tracks || [];
      cfg.promotions.tracks.push({ id: 'trk_' + Date.now(), name, from_role_id: fromR, to_role_id: toR, required_points: pts });
      saveConfig();
    }

    function delTrack(tid) {
      cfg.promotions.tracks = (cfg.promotions.tracks || []).filter(t => t.id !== tid);
      saveConfig();
    }

    async function applyPoints() {
      const uid = document.getElementById('pt-uid').value.trim();
      const delta = parseInt(document.getElementById('pt-delta').value || '0', 10);
      const reason = document.getElementById('pt-reason').value.trim();
      if (!uid || !delta || !reason) return notify('أدخل User ID والنقاط والسبب');
      const r = await fetch(`/api/guild/${gid()}/points`, {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ user_id: uid, delta, reason })
      });
      const out = await r.json();
      if (out.ok) { notify('تم تحديث النقاط وتوثيق السبب'); loadGuild(); }
    }

    function renderApplications() {
      const forms = cfg.applications || [];
      document.getElementById('apps-forms-list').innerHTML = forms.map(f =>
        `<div class="item-row"><span><strong>${f.title}</strong> (${(f.questions || []).length} أسئلة) — ${f.enabled ? 'مفعل' : 'متوقف'}</span><button class="btn" onclick="toggleApp('${f.id}')">تبديل</button></div>`
      ).join('') || '';

      document.getElementById('apps-subs-list').innerHTML = (ov.submissions || []).map(s =>
        `<div class="item-row">
          <span>#${s.id} • ${s.app_title} • <code>${s.applicant_id}</code> (${s.status})</span>
          <span class="row-flex">
            <button class="btn" onclick="reviewSub(${s.id}, 'accepted')">قبول</button>
            <button class="btn" onclick="reviewSub(${s.id}, 'rejected')">رفض</button>
          </span>
        </div>`
      ).join('') || '';
    }

    function createAppForm() {
      const title = document.getElementById('app-title').value.trim();
      if (!title) return notify('أدخل اسم التقديم');
      const lines = document.getElementById('app-questions').value.split('\n').map(x => x.trim()).filter(Boolean);
      const questions = lines.map((line, idx) => {
        const parts = line.split('|').map(p => p.trim());
        return { id: 'q_' + (idx + 1), text: parts[0], type: (parts[1] && parts[1].includes('نعم')) ? 'yes_no' : 'text' };
      });
      cfg.applications = cfg.applications || [];
      cfg.applications.push({
        id: 'app_' + Date.now(),
        title,
        description: document.getElementById('app-desc').value.trim(),
        reward_role_id: document.getElementById('app-role').value.trim(),
        reviewers: document.getElementById('app-reviewers').value.split(',').map(x => x.trim()).filter(Boolean),
        enabled: true,
        questions
      });
      saveConfig();
    }

    function toggleApp(aid) {
      cfg.applications = (cfg.applications || []).map(a => a.id === aid ? {...a, enabled: !a.enabled} : a);
      saveConfig();
    }

    async function reviewSub(subId, decision) {
      const r = await fetch(`/api/guild/${gid()}/applications/review`, {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ submission_id: subId, decision, note: '' })
      });
      const out = await r.json();
      if (out.ok) { notify('تم تحديث حالة الطلب'); loadGuild(); }
    }

    function renderStaff() {
      document.getElementById('staff-table').innerHTML = (ov.staff || []).map(s =>
        `<div class="item-row"><span><code>${s.user_id}</code> — ${s.role_title} | نقاط: <strong>${s.points}</strong> | الحالة: ${s.leave_status}</span><span>${s.notes || ''}</span></div>`
      ).join('') || '<div style="color:var(--muted)">لا توجد سجلات إدارية بعد</div>';
    }

    async function saveStaffRecord() {
      const uid = document.getElementById('stf-uid').value.trim();
      if (!uid) return notify('أدخل User ID');
      const r = await fetch(`/api/guild/${gid()}/staff`, {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          user_id: uid,
          role_title: document.getElementById('stf-role').value.trim() || 'عضو طاقم',
          leave_status: document.getElementById('stf-leave').value,
          leave_reason: document.getElementById('stf-reason').value.trim(),
          notes: document.getElementById('stf-notes').value.trim()
        })
      });
      const out = await r.json();
      if (out.ok) { notify('تم حفظ بيانات الإداري'); loadGuild(); }
    }

    function renderEvents() {
      document.getElementById('events-list').innerHTML = (cfg.events || []).map(e =>
        `<div class="item-row"><span><code>${e.id}</code> • <strong>${e.title}</strong> (${e.date_time}) — جائزة: ${e.reward}</span></div>`
      ).join('') || '';
    }

    function createEventItem() {
      const title = document.getElementById('ev-title').value.trim();
      if (!title) return notify('أدخل اسم الفعالية');
      cfg.events = cfg.events || [];
      cfg.events.push({
        id: 'ev_' + Date.now().toString().slice(-5),
        title,
        date_time: document.getElementById('ev-date').value.trim(),
        reward: document.getElementById('ev-reward').value.trim(),
        hosts: document.getElementById('ev-hosts').value.split(',').map(x => x.trim()).filter(Boolean)
      });
      saveConfig();
    }

    async function registerEventParticipant() {
      const eid = document.getElementById('evp-eid').value.trim();
      const uid = document.getElementById('evp-uid').value.trim();
      const pts = parseInt(document.getElementById('evp-pts').value || '0', 10);
      if (!eid || !uid) return notify('أدخل Event ID و User ID');
      const r = await fetch(`/api/guild/${gid()}/events/participant`, {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ event_id: eid, user_id: uid, points: pts })
      });
      const out = await r.json();
      if (out.ok) { notify('تم تسجيل المشارك ومنح النقاط'); loadGuild(); }
    }

    function renderTicketTypes() {
      document.getElementById('ticket-types-list').innerHTML = (cfg.ticket_types || []).map(t =>
        `<div class="item-row"><span><strong>${t.name}</strong> — Category: <code>${t.category_id || 'غير محدد'}</code></span></div>`
      ).join('') || '';
    }

    function addTicketType() {
      const name = document.getElementById('tkt-name').value.trim();
      if (!name) return notify('أدخل اسم نوع التذكرة');
      cfg.ticket_types = cfg.ticket_types || [];
      cfg.ticket_types.push({
        id: 'tkt_' + Date.now().toString().slice(-4),
        name,
        category_id: document.getElementById('tkt-cat').value.trim(),
        staff_role_ids: document.getElementById('tkt-roles').value.split(',').map(x => x.trim()).filter(Boolean),
        welcome_message: document.getElementById('tkt-msg').value.trim(),
        can_claim: true,
        can_close: true
      });
      saveConfig();
    }

    function renderCmds() {
      const q = (document.getElementById('cmd-q').value || '').trim().toLowerCase();
      const cat = document.getElementById('cmd-cat').value;
      const disabled = ((cfg.commands_control || {}).disabled_commands) || [];
      const list = cmds.filter(c => (cat === 'all' || c[1] === cat) && (!q || c[0].includes(q) || c[2].includes(q)));
      document.getElementById('cmd-list').innerHTML = list.map(c =>
        `<div class="item-row"><div><strong>!${c[0]}</strong> <span class="badge">${c[1]}</span><div style="color:var(--muted);font-size:12px;">${c[2]}</div></div><input type="checkbox" ${!disabled.includes(c[0]) ? 'checked' : ''} onchange="toggleCmd('${c[0]}', this.checked)" /></div>`
      ).join('');
    }

    function toggleCmd(name, en) {
      cfg.commands_control = cfg.commands_control || {};
      let dis = cfg.commands_control.disabled_commands || [];
      if (en) dis = dis.filter(x => x !== name);
      else if (!dis.includes(name)) dis.push(name);
      cfg.commands_control.disabled_commands = dis;
    }

    async function saveConfig() {
      const id = gid();
      if (!id) return;
      cfg.prefix = document.getElementById('d-prefix').value.trim() || '!';
      cfg.embed_color = document.getElementById('d-color').value.trim() || '#2B2D31';
      cfg.embed_footer = document.getElementById('d-footer').value.trim();
      cfg.embed_thumbnail = document.getElementById('d-thumb').value.trim();

      cfg.security = {
        ...(cfg.security || {}),
        enabled: document.getElementById('s-en').checked,
        anti_nuke: document.getElementById('s-nuke').checked,
        anti_spam: document.getElementById('s-spam').checked,
        anti_mass_mention: document.getElementById('s-mention').checked,
        anti_suspicious_links: document.getElementById('s-links').checked,
        anti_channel_nuke: document.getElementById('s-ch').checked,
        audit_watch: document.getElementById('s-audit').checked,
        punishment: document.getElementById('s-punish').value,
        whitelist_users: document.getElementById('s-wl').value.split(',').map(x => x.trim()).filter(Boolean)
      };

      cfg.logs = cfg.logs || {};
      logFields.forEach(([k]) => {
        const inp = document.getElementById('lg-' + k);
        if (inp) cfg.logs[k] = inp.value.trim();
      });

      cfg.dashboard_access = {
        allowed_users: document.getElementById('acc-users').value.split(',').map(x => x.trim()).filter(Boolean),
        allowed_roles: document.getElementById('acc-roles').value.split(',').map(x => x.trim()).filter(Boolean),
        member_permissions: {
          can_edit_security: document.getElementById('perm-sec').checked,
          can_edit_tickets: document.getElementById('perm-tkt').checked,
          can_edit_applications: document.getElementById('perm-app').checked,
          can_edit_promotions: document.getElementById('perm-prm').checked,
          can_edit_events: document.getElementById('perm-evt').checked,
          can_edit_logs: document.getElementById('perm-log').checked,
        }
      };

      const r = await fetch('/api/guild/' + id, {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(cfg)
      });
      const out = await r.json();
      if (out.ok) { notify('تم حفظ جميع الإعدادات وتحديث اللوقات'); loadGuild(); }
      else { notify(out.error || 'خطأ في الحفظ'); }
    }

    window.onload = loadGuild;
  </script>
</body>
</html>
"""


@app.route("/")
def index():
    if "user" not in session:
        oauth_url = (
            f"https://discord.com/oauth2/authorize?client_id={DISCORD_CLIENT_ID.strip()}"
            f"&redirect_uri={DISCORD_REDIRECT_URI.strip()}&response_type=code&scope=identify%20guilds"
        )
        return render_template_string(LOGIN_HTML, oauth_url=oauth_url, invite_url=BOT_INVITE_URL, logo_svg=NEXO_LOGO_SVG)

    guilds = _get_authorized_guilds()
    return render_template_string(
        DASHBOARD_HTML,
        user=session["user"],
        guilds=guilds,
        invite_url=BOT_INVITE_URL,
        cmd_count=len(COMMAND_DEFINITIONS),
        categories=CATEGORIES,
        cmds_json=[[c[0], c[1], c[2]] for c in COMMAND_DEFINITIONS],
        logo_svg=NEXO_LOGO_SVG,
    )


@app.route("/callback")
def callback():
    code = request.args.get("code")
    if not code:
        return "لم يتم استلام رمز OAuth2.", 400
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
    ).json()
    access_token = token_resp.get("access_token")
    if not access_token:
        return f"فشل تسجيل الدخول: {token_resp}", 400

    headers = {"Authorization": f"Bearer {access_token}"}
    user_data = requests.get(f"{DISCORD_API}/users/@me", headers=headers, timeout=10).json()
    guilds_data = requests.get(f"{DISCORD_API}/users/@me/guilds", headers=headers, timeout=10).json()

    session.permanent = True
    session["user"] = {"id": str(user_data.get("id", "")), "username": str(user_data.get("username", "User"))}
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
    allowed, reason, _ = _check_guild_access(guild_id)
    if not allowed:
        return jsonify({"error": reason}), 403

    guild_obj = bot_instance.get_guild(int(guild_id)) if bot_instance and guild_id.isdigit() else None
    g_name = guild_obj.name if guild_obj else ""
    actor_id = str(session["user"]["id"])

    if request.method == "POST":
        payload = request.get_json(silent=True) or {}
        save_guild_config(guild_id, payload, g_name)
        log_event(guild_id, "server_settings", "تحديث إعدادات السيرفر من لوحة التحكم", "", actor_id)
        if bot_instance:
            bot_instance.dispatch_dashboard_log(guild_id, "server_settings", "تحديث إعدادات السيرفر", f"بواسطة <@{actor_id}>")
        return jsonify({"ok": True})

    cfg = get_guild_config(guild_id, g_name)
    overview = get_guild_overview(guild_id)
    return jsonify({
        "config": cfg,
        "overview": overview,
        "member_count": guild_obj.member_count if guild_obj else 0,
    })


@app.route("/api/guild/<guild_id>/points", methods=["POST"])
def api_points(guild_id: str):
    allowed, reason, _ = _check_guild_access(guild_id, "can_edit_promotions")
    if not allowed:
        return jsonify({"error": reason}), 403
    body = request.get_json(silent=True) or {}
    uid = str(body.get("user_id", "")).strip()
    delta = int(body.get("delta", 0))
    reason_txt = str(body.get("reason", "")).strip() or "تعديل إداري"
    actor_id = str(session["user"]["id"])
    new_pts = adjust_staff_points(guild_id, uid, delta, reason_txt, actor_id)
    log_event(guild_id, "points", f"تعديل نقاط <@{uid}> ({delta:+d})", f"السبب: {reason_txt} | الرصيد: {new_pts}", actor_id)
    if bot_instance:
        bot_instance.dispatch_dashboard_log(guild_id, "points", f"تعديل نقاط <@{uid}> ({delta:+d})", f"السبب: {reason_txt}")
    return jsonify({"ok": True, "points": new_pts})


@app.route("/api/guild/<guild_id>/staff", methods=["POST"])
def api_staff(guild_id: str):
    allowed, reason, _ = _check_guild_access(guild_id, "can_edit_promotions")
    if not allowed:
        return jsonify({"error": reason}), 403
    body = request.get_json(silent=True) or {}
    uid = str(body.get("user_id", "")).strip()
    actor_id = str(session["user"]["id"])
    upsert_staff_member(guild_id, uid, body)
    log_event(guild_id, "admin", f"تحديث ملف الإداري <@{uid}>", f"الحالة: {body.get('leave_status', 'نشط')}", actor_id)
    if bot_instance:
        bot_instance.dispatch_dashboard_log(guild_id, "admin", f"تحديث ملف الإداري <@{uid}>", f"الرتبة: {body.get('role_title', '')}")
    return jsonify({"ok": True})


@app.route("/api/guild/<guild_id>/applications/review", methods=["POST"])
def api_app_review(guild_id: str):
    allowed, reason, _ = _check_guild_access(guild_id, "can_edit_applications")
    if not allowed:
        return jsonify({"error": reason}), 403
    body = request.get_json(silent=True) or {}
    sub_id = int(body.get("submission_id", 0))
    decision = str(body.get("decision", "rejected"))
    note = str(body.get("note", ""))
    actor_id = str(session["user"]["id"])
    res = review_application_submission(guild_id, sub_id, decision, actor_id, note)
    if not res:
        return jsonify({"error": "not_found"}), 404
    log_event(guild_id, "applications", f"مراجعة تقديم #{sub_id} ({res['status']})", f"المتقدم: <@{res['applicant_id']}>", actor_id)
    if bot_instance:
        bot_instance.dispatch_application_result(guild_id, res)
    return jsonify({"ok": True, "submission": res})


@app.route("/api/guild/<guild_id>/events/participant", methods=["POST"])
def api_event_participant(guild_id: str):
    allowed, reason, _ = _check_guild_access(guild_id, "can_edit_events")
    if not allowed:
        return jsonify({"error": reason}), 403
    body = request.get_json(silent=True) or {}
    eid = str(body.get("event_id", "")).strip()
    uid = str(body.get("user_id", "")).strip()
    pts = int(body.get("points", 0))
    actor_id = str(session["user"]["id"])
    add_event_participant(guild_id, eid, uid, "", pts)
    if pts:
        adjust_staff_points(guild_id, uid, pts, f"مكافأة فعالية {eid}", actor_id)
    log_event(guild_id, "events", f"تسجيل مشارك <@{uid}> في الفعالية {eid}", f"النقاط: {pts}", actor_id)
    if bot_instance:
        bot_instance.dispatch_dashboard_log(guild_id, "events", f"مشاركة <@{uid}> في الفعالية {eid}", f"النقاط الممنوحة: {pts}")
    return jsonify({"ok": True})


def run_web_server() -> None:
    init_db()
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)

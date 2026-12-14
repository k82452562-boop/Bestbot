import os
import requests
from flask import Flask, jsonify, redirect, render_template_string, request, session

from commands_catalog import COMMAND_DEFINITIONS
from database import get_dashboard_analytics, get_guild_config, init_db, log_event, save_guild_config

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "nexo-system-enterprise-secret-2026")

DISCORD_CLIENT_ID = os.getenv("DISCORD_CLIENT_ID", "")
DISCORD_CLIENT_SECRET = os.getenv("DISCORD_CLIENT_SECRET", "")
DISCORD_REDIRECT_URI = os.getenv("DISCORD_REDIRECT_URI", "https://bestbot-production-d4751c74.up.railway.app/callback")
DISCORD_API = "https://discord.com/api/v10"

# شعار NEXO SYSTEM المدمج بصيغة SVG مطابق للهوية الرصاصية والبيضاء المائلة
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
    <filter id="nxGlow" x="-20%" y="-20%" width="140%" height="140%">
      <feDropShadow dx="0" dy="6" stdDeviation="6" flood-color="#000000" flood-opacity="0.55"/>
    </filter>
  </defs>
  <rect width="200" height="200" rx="34" fill="url(#nxBgGrad)"/>
  <rect width="200" height="200" rx="34" fill="url(#nxGrid)"/>
  <g transform="translate(102, 102) rotate(-22)" filter="url(#nxGlow)">
    <rect x="-44" y="-58" width="88" height="44" rx="13" fill="#fafafa"/>
    <path d="M-44 -4 Q-44 -8 -40 -8 L40 -8 Q44 -8 44 -4 L44 14 Q44 20 38 20 L-22 20 Q-38 20 -44 6 Z" fill="#f4f4f6"/>
    <path d="M-44 30 Q-44 26 -40 26 L40 26 Q44 26 44 30 L44 48 Q44 54 38 54 L-22 54 Q-38 54 -44 40 Z" fill="#e4e4e7"/>
  </g>
</svg>"""

bot_instance = None

def set_bot_instance(b) -> None:
    global bot_instance
    bot_instance = b

def _user_can_manage_guild(guild_id: str) -> tuple[bool, str]:
    user = session.get("user")
    if not user:
        return False, "unauthorized"
    guilds = session.get("guilds", [])
    target = next((g for g in guilds if str(g.get("id")) == str(guild_id)), None)
    if not target:
        return False, "forbidden"
    perms = int(target.get("permissions", 0))
    is_admin = bool(target.get("owner")) or bool(perms & 0x8) or bool(perms & 0x20)
    if not is_admin:
        return False, "no_permissions"
    return True, "ok"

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
      background:
        radial-gradient(circle at 20% 20%, rgba(161, 161, 170, 0.14), transparent 45%),
        radial-gradient(circle at 80% 80%, rgba(82, 82, 91, 0.18), transparent 50%),
        linear-gradient(145deg, #070709 0%, #141418 52%, #09090c 100%);
      color: #f4f4f6;
      display: grid;
      place-items: center;
      padding: 24px;
    }
    .login-card {
      width: 100%;
      max-width: 460px;
      background: rgba(20, 20, 25, 0.9);
      backdrop-filter: blur(16px);
      border: 1px solid rgba(255, 255, 255, 0.1);
      border-radius: 24px;
      padding: 36px 28px;
      text-align: center;
      box-shadow: 0 25px 70px rgba(0, 0, 0, 0.65);
    }
    .logo-wrap {
      width: 96px;
      height: 96px;
      margin: 0 auto 18px;
      border-radius: 24px;
      overflow: hidden;
      border: 1px solid rgba(255, 255, 255, 0.16);
      box-shadow: 0 12px 30px rgba(0, 0, 0, 0.55);
    }
    .pill {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 5px 12px;
      border-radius: 999px;
      font-size: 12px;
      background: rgba(255, 255, 255, 0.06);
      border: 1px solid rgba(255, 255, 255, 0.1);
      color: #d4d4d8;
      margin-bottom: 12px;
    }
    h1 { font-size: 26px; letter-spacing: 2px; font-weight: 800; }
    p.sub { color: #a1a1aa; font-size: 14px; line-height: 1.7; margin: 10px 0 24px; }
    .features-mini {
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 10px;
      margin-bottom: 24px;
      text-align: center;
    }
    .feat-box {
      background: rgba(255, 255, 255, 0.03);
      border: 1px solid rgba(255, 255, 255, 0.07);
      border-radius: 14px;
      padding: 12px 8px;
    }
    .feat-box strong { display: block; font-size: 15px; color: #ffffff; }
    .feat-box span { font-size: 11px; color: #9ca3af; }
    .discord-btn {
      display: flex;
      align-items: center;
      justify-content: center;
      gap: 10px;
      width: 100%;
      padding: 14px 20px;
      border-radius: 14px;
      text-decoration: none;
      font-weight: 700;
      font-size: 15px;
      color: #09090b;
      background: linear-gradient(135deg, #ffffff 0%, #d4d4d8 100%);
      box-shadow: 0 10px 25px rgba(255, 255, 255, 0.12);
      transition: transform 0.18s ease, filter 0.18s ease;
    }
    .discord-btn:hover { transform: translateY(-2px); filter: brightness(1.03); }
    .foot-note { margin-top: 18px; font-size: 12px; color: #71717a; }
  </style>
</head>
<body>
  <div class="login-card">
    <div class="logo-wrap">{{ logo_svg | safe }}</div>
    <div class="pill">MULTI-GUILD ARCHITECTURE • v2.6</div>
    <h1>NEXO SYSTEM</h1>
    <p class="sub">منظومة إدارة وحماية وتطوير سيرفرات Discord المتكاملة — تحكم كامل بالصلاحيات، الحماية، التذاكر، التقديمات، والترقيات من واجهة واحدة.</p>
    <div class="features-mini">
      <div class="feat-box"><strong>220+</strong><span>أمر فعلي</span></div>
      <div class="feat-box"><strong>14</strong><span>قسم لوقات</span></div>
      <div class="feat-box"><strong>100%</strong><span>ربط مباشر</span></div>
    </div>
    <a href="{{ oauth_url }}" class="discord-btn">تسجيل الدخول عبر Discord OAuth2</a>
    <div class="foot-note">يتم التحقق تلقائياً من صلاحيات الإدارة داخل سيرفراتك</div>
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
  <title>NEXO SYSTEM — لوحة التحكم الاحترافية</title>
  <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
  <style>
    :root {
      --bg-void: #070709;
      --bg-sidebar: #0e0e12;
      --bg-surface: #141419;
      --bg-card: #191920;
      --bg-elevated: #22222b;
      --border: rgba(255, 255, 255, 0.08);
      --border-strong: rgba(255, 255, 255, 0.16);
      --text: #f4f4f6;
      --muted: #9ca3af;
      --silver: #e4e4e7;
      --accent: #ffffff;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; font-family: 'Segoe UI', Tahoma, sans-serif; }
    body {
      background:
        radial-gradient(circle at 85% 5%, rgba(161, 161, 170, 0.09), transparent 40%),
        linear-gradient(150deg, var(--bg-void) 0%, #111116 55%, var(--bg-void) 100%);
      color: var(--text);
      min-height: 100vh;
      display: flex;
    }
    .sidebar {
      width: 280px;
      background: var(--bg-sidebar);
      border-left: 1px solid var(--border);
      padding: 18px 14px;
      position: sticky;
      top: 0;
      height: 100vh;
      overflow-y: auto;
      display: flex;
      flex-direction: column;
      gap: 4px;
      z-index: 40;
      transition: transform 0.25s ease;
    }
    .brand-box {
      display: flex;
      align-items: center;
      gap: 12px;
      padding: 8px 10px 16px;
      border-bottom: 1px solid var(--border);
      margin-bottom: 10px;
    }
    .brand-logo {
      width: 44px;
      height: 44px;
      border-radius: 12px;
      overflow: hidden;
      border: 1px solid var(--border-strong);
      flex-shrink: 0;
    }
    .brand-title { font-size: 15px; font-weight: 800; letter-spacing: 1.4px; }
    .brand-sub { font-size: 11px; color: var(--muted); }
    .nav-group-lbl {
      font-size: 11px;
      color: #71717a;
      padding: 10px 12px 4px;
      font-weight: 700;
    }
    .nav-btn {
      width: 100%;
      background: transparent;
      border: 1px solid transparent;
      color: var(--muted);
      padding: 10px 13px;
      border-radius: 10px;
      text-align: right;
      cursor: pointer;
      font-size: 13.5px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      transition: all 0.18s ease;
    }
    .nav-btn:hover { background: rgba(255, 255, 255, 0.04); color: var(--text); }
    .nav-btn.active {
      background: linear-gradient(90deg, rgba(255,255,255,0.11), rgba(255,255,255,0.04));
      color: var(--accent);
      border-color: var(--border-strong);
      font-weight: 600;
    }
    .main { flex: 1; padding: 22px 26px; max-width: 1460px; width: 100%; margin: 0 auto; }
    .topbar {
      background: var(--bg-surface);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 14px 18px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 12px;
      margin-bottom: 22px;
      box-shadow: 0 10px 30px rgba(0, 0, 0, 0.35);
    }
    .user-chip { display: flex; align-items: center; gap: 10px; }
    .avatar-sm {
      width: 36px; height: 36px; border-radius: 50%;
      background: var(--bg-elevated); border: 1px solid var(--border-strong);
      display: grid; place-items: center; font-weight: 700; font-size: 13px;
    }
    .status-dot {
      display: inline-flex; align-items: center; gap: 6px;
      font-size: 12px; padding: 4px 10px; border-radius: 999px;
      background: rgba(255,255,255,0.06); border: 1px solid var(--border);
    }
    .controls-row { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
    select, input, textarea {
      background: var(--bg-void);
      color: var(--text);
      border: 1px solid var(--border);
      padding: 10px 12px;
      border-radius: 10px;
      font-size: 13.5px;
      outline: none;
      transition: border-color 0.18s ease;
    }
    select:focus, input:focus, textarea:focus { border-color: rgba(255,255,255,0.35); }
    .field-block { margin-top: 12px; }
    .field-block label { display: block; font-size: 13px; color: var(--silver); margin-bottom: 4px; }
    .field-block input, .field-block select, .field-block textarea { width: 100%; }
    .btn {
      background: linear-gradient(135deg, #27272f 0%, #15151a 100%);
      color: #fff;
      border: 1px solid var(--border-strong);
      padding: 10px 16px;
      border-radius: 10px;
      cursor: pointer;
      font-size: 13.5px;
      font-weight: 600;
      text-decoration: none;
      display: inline-flex;
      align-items: center;
      gap: 6px;
      transition: all 0.18s ease;
    }
    .btn:hover { background: #32323d; transform: translateY(-1px); }
    .btn-primary {
      background: linear-gradient(135deg, #ffffff 0%, #d4d4d8 100%);
      color: #09090b;
      border-color: transparent;
    }
    .btn-primary:hover { background: #ffffff; }
    .grid-stats {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(195px, 1fr));
      gap: 14px;
      margin-bottom: 20px;
    }
    .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 18px; }
    .grid-3 { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 16px; }
    .card {
      background: linear-gradient(180deg, rgba(28, 28, 36, 0.88) 0%, rgba(20, 20, 26, 0.94) 100%);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 18px;
      box-shadow: 0 8px 24px rgba(0, 0, 0, 0.25);
    }
    .card-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 12px;
      padding-bottom: 10px;
      border-bottom: 1px solid var(--border);
    }
    .card-title { font-size: 15.5px; font-weight: 700; }
    .stat-num { font-size: 26px; font-weight: 800; margin-top: 6px; letter-spacing: -0.5px; }
    .stat-cap { font-size: 12.5px; color: var(--muted); }
    .section { display: none; animation: fadeIn 0.22s ease; }
    .section.active { display: block; }
    @keyframes fadeIn { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: translateY(0); } }
    .switch-row {
      display: flex;
      justify-content: space-between;
      align-items: center;
      padding: 11px 4px;
      border-bottom: 1px solid var(--border);
      gap: 12px;
    }
    .switch-row:last-child { border-bottom: none; }
    .tag {
      font-size: 11px;
      padding: 2px 8px;
      border-radius: 999px;
      background: rgba(255,255,255,0.07);
      color: var(--silver);
      border: 1px solid var(--border);
    }
    .log-item {
      padding: 9px 10px;
      border-radius: 10px;
      background: rgba(255,255,255,0.025);
      border: 1px solid var(--border);
      margin-bottom: 8px;
      font-size: 12.5px;
    }
    .toast {
      position: fixed;
      bottom: 22px;
      left: 22px;
      background: #18181f;
      color: #fff;
      border: 1px solid var(--border-strong);
      padding: 12px 18px;
      border-radius: 12px;
      box-shadow: 0 14px 35px rgba(0,0,0,0.6);
      font-size: 13.5px;
      z-index: 999;
      display: none;
    }
    .mobile-menu-btn { display: none; }
    @media (max-width: 900px) {
      .mobile-menu-btn { display: inline-flex; }
      .sidebar {
        position: fixed;
        right: 0;
        transform: translateX(100%);
      }
      .sidebar.open { transform: translateX(0); }
      .main { padding: 16px; }
    }
  </style>
</head>
<body>
  <aside class="sidebar" id="sidebar">
    <div class="brand-box">
      <div class="brand-logo">{{ logo_svg | safe }}</div>
      <div>
        <div class="brand-title">NEXO SYSTEM</div>
        <div class="brand-sub">Control Suite • Multi-Guild</div>
      </div>
    </div>

    <div class="nav-group-lbl">الرئيسية والتحليلات</div>
    <button class="nav-btn active" onclick="showTab('overview', this)"><span>📊 لوحة الإحصائيات</span><span class="tag">LIVE</span></button>
    <button class="nav-btn" onclick="showTab('commands', this)"><span>⚡ الأوامر والصلاحيات</span><span class="tag">{{ total_commands }}+</span></button>

    <div class="nav-group-lbl">الأمان والإدارة</div>
    <button class="nav-btn" onclick="showTab('security', this)"><span>🛡️ الحماية والأمان</span><span class="tag">ANTI-NUKE</span></button>
    <button class="nav-btn" onclick="showTab('promotions', this)"><span>🎖️ الإدارة والترقيات</span></button>
    <button class="nav-btn" onclick="showTab('logs', this)"><span>📜 نظام اللوقات</span><span class="tag">14</span></button>

    <div class="nav-group-lbl">الأنظمة التفاعلية</div>
    <button class="nav-btn" onclick="showTab('tickets', this)"><span>🎫 نظام التذاكر</span></button>
    <button class="nav-btn" onclick="showTab('applications', this)"><span>📝 نظام التقديمات</span></button>
    <button class="nav-btn" onclick="showTab('nicknames', this)"><span>🪪 تغيير الأسماء</span></button>
    <button class="nav-btn" onclick="showTab('community', this)"><span>🎉 المجتمع والفعاليات</span></button>

    <div class="nav-group-lbl">الهوية والمساعدة</div>
    <button class="nav-btn" onclick="showTab('customization', this)"><span>🎨 تخصيص البوت</span></button>
    <button class="nav-btn" onclick="showTab('guide', this)"><span>📘 دليل الشرح والأسئلة</span></button>
  </aside>

  <main class="main">
    <header class="topbar">
      <div class="user-chip">
        <button class="btn mobile-menu-btn" onclick="toggleSidebar()">☰</button>
        <div class="avatar-sm">{{ user['username'][:2] | upper }}</div>
        <div>
          <div style="font-weight:700; font-size:14px;">{{ user['username'] }}</div>
          <span class="status-dot" id="botStatusBadge">● جاري فحص حالة البوت...</span>
        </div>
      </div>

      <div class="controls-row">
        <select id="guildSelect" style="min-width:225px;" onchange="loadGuildData()">
          {% for g in guilds %}
          <option value="{{ g['id'] }}">{{ g['name'] }}</option>
          {% endfor %}
        </select>
        <button class="btn btn-primary" onclick="saveCurrentConfig()">💾 حفظ الإعدادات</button>
        <a href="/logout" class="btn">خروج</a>
      </div>
    </header>

    <section id="tab-overview" class="section active">
      <div class="grid-stats">
        <div class="card"><div class="stat-cap">إجمالي أعضاء السيرفر</div><div class="stat-num" id="st-members">0</div></div>
        <div class="card"><div class="stat-cap">التذاكر (مفتوحة / الكل)</div><div class="stat-num" id="st-tickets">0 / 0</div></div>
        <div class="card"><div class="stat-cap">التقديمات المسجلة</div><div class="stat-num" id="st-apps">0</div></div>
        <div class="card"><div class="stat-cap">الترقيات المنفذة</div><div class="stat-num" id="st-promos">0</div></div>
        <div class="card"><div class="stat-cap">التحذيرات والعقوبات</div><div class="stat-num" id="st-warns">0</div></div>
        <div class="card"><div class="stat-cap">رسائل التفاعل المسجلة</div><div class="stat-num" id="st-msgs">0</div></div>
      </div>

      <div class="grid-2" style="margin-bottom:18px;">
        <div class="card">
          <div class="card-header"><span class="card-title">📈 توزيع النشاط والإحصائيات</span><span class="tag">REAL-TIME</span></div>
          <canvas id="activityChart" height="150"></canvas>
        </div>
        <div class="card">
          <div class="card-header"><span class="card-title">🕒 آخر العمليات والتعديلات</span><span class="tag">AUDIT</span></div>
          <div id="recentLogsBox" style="max-height:255px; overflow-y:auto;"></div>
        </div>
      </div>

      <div class="grid-2">
        <div class="card">
          <div class="card-header"><span class="card-title">🏆 أكثر الأعضاء تفاعلاً</span></div>
          <div id="topMembersBox" style="font-size:13px; color:var(--muted);"></div>
        </div>
        <div class="card">
          <div class="card-header"><span class="card-title">🎖️ أكثر الإداريين نشاطاً</span></div>
          <div id="topStaffBox" style="font-size:13px; color:var(--muted);"></div>
        </div>
      </div>
    </section>

    <section id="tab-commands" class="section">
      <div class="card" style="margin-bottom:18px;">
        <div class="card-header"><span class="card-title">➕ إضافة أمر مخصص للسيرفر</span><span class="tag">CUSTOM CMD</span></div>
        <div class="grid-2">
          <div class="field-block"><label>اسم الأمر (بدون بادئة)</label><input id="customCmdName" placeholder="مثال: قوانين" /></div>
          <div class="field-block"><label>محتوى الرد التلقائي</label><input id="customCmdReply" placeholder="اكتب نص الرد أو التعليمات..." /></div>
        </div>
        <div style="margin-top:12px; display:flex; gap:10px; flex-wrap:wrap;">
          <button class="btn btn-primary" onclick="addCustomCmd()">إضافة وحفظ الأمر</button>
          <span id="customCmdsPreview" class="tag" style="align-self:center;"></span>
        </div>
      </div>

      <div class="card">
        <div class="card-header"><span class="card-title">⚡ كتالوج الأوامر ({{ total_commands }} أمر)</span><span class="tag">TOGGLE</span></div>
        <div class="grid-2" style="margin-bottom:12px;">
          <input id="cmdSearchInput" placeholder="ابحث عن أمر بالاسم أو الوصف..." oninput="renderCommandsList()" />
          <select id="cmdCatFilter" onchange="renderCommandsList()">
            <option value="all">جميع الفئات (14 فئة)</option>
            <option value="moderation">الإدارة والإشراف</option>
            <option value="security">الحماية والأمان</option>
            <option value="tickets">التذاكر</option>
            <option value="applications">التقديمات</option>
            <option value="members">الأعضاء</option>
            <option value="roles">الرتب والصلاحيات</option>
            <option value="promotions">الترقيات</option>
            <option value="levels">المستويات والتفاعل</option>
            <option value="giveaways">الفعاليات والقيف أواي</option>
            <option value="announcements">الإعلانات</option>
            <option value="logs">اللوقات</option>
            <option value="info">المعلومات</option>
            <option value="fun">الترفيه</option>
            <option value="customization">التخصيص</option>
          </select>
        </div>
        <div id="commandsListBox" style="max-height:440px; overflow-y:auto;"></div>
      </div>
    </section>

    <section id="tab-security" class="section">
      <div class="card">
        <div class="card-header"><span class="card-title">🛡️ منظومة الحماية — NEXO SECURITY</span><span class="tag">SHIELD</span></div>
        <div class="switch-row"><span>تفعيل نظام الحماية الشامل للسيرفر</span><input type="checkbox" id="sec-enabled" /></div>
        <div class="switch-row"><span>مراقبة وحماية القنوات من الحذف والإنشاء الجماعي</span><input type="checkbox" id="sec-ch" /></div>
        <div class="switch-row"><span>مراقبة الرتب والصلاحيات الحساسة ومنع التصعيد</span><input type="checkbox" id="sec-role" /></div>
        <div class="switch-row"><span>مراقبة إضافة البوتات الجديدة والـ Webhooks</span><input type="checkbox" id="sec-bot" /></div>
        <div class="switch-row"><span>مكافحة السبام والروابط والمنشن الجماعي</span><input type="checkbox" id="sec-spam" /></div>

        <div class="grid-2" style="margin-top:10px;">
          <div class="field-block">
            <label>الإجراء الفوري عند رصد مخالفة</label>
            <select id="sec-punish">
              <option value="strip_roles">سحب الرتب الحساسة فوراً</option>
              <option value="timeout">إسكات مؤقت (Timeout)</option>
              <option value="kick">طرد المخالف (Kick)</option>
              <option value="ban">حظر المخالف (Ban)</option>
            </select>
          </div>
          <div class="field-block">
            <label>الحد الأقصى للعمليات خلال نافذة المراقبة</label>
            <input type="number" id="sec-limit" min="1" max="20" value="3" />
          </div>
          <div class="field-block">
            <label>الكلمات الممنوعة (مفصولة بفاصلة)</label>
            <input id="sec-banned-words" placeholder="كلمة1, كلمة2, كلمة3" />
          </div>
          <div class="field-block">
            <label>قائمة السماح Whitelist — معرفات الأعضاء (IDs مفصولة بفاصلة)</label>
            <input id="sec-wl-users" placeholder="123456789012345678, ..." />
          </div>
        </div>
      </div>
    </section>

    <section id="tab-tickets" class="section">
      <div class="card">
        <div class="card-header"><span class="card-title">🎫 إعدادات نظام التذاكر</span><span class="tag">TICKETS</span></div>
        <div class="field-block"><label>معرف كاتجوري التذاكر (Ticket Category ID)</label><input id="t-cat" placeholder="أدخل Channel ID الخاص بالكاتجوري" /></div>
        <div class="field-block"><label>رسالة الترحيب التلقائية داخل التذكرة</label><textarea id="t-welcome" rows="3"></textarea></div>
      </div>
    </section>

    <section id="tab-applications" class="section">
      <div class="card">
        <div class="card-header"><span class="card-title">📝 إعدادات نظام التقديمات</span><span class="tag">APPLICATIONS</span></div>
        <div class="grid-2">
          <div class="field-block"><label>روم استقبال ومراجعة الطلبات (Channel ID)</label><input id="app-review-ch" /></div>
          <div class="field-block"><label>روم إعلان نتائج القبول والرفض (Channel ID)</label><input id="app-result-ch" /></div>
        </div>
      </div>
    </section>

    <section id="tab-nicknames" class="section">
      <div class="card">
        <div class="card-header"><span class="card-title">🪪 نظام تغيير أسماء الأعضاء التلقائي</span><span class="tag">NICKNAMES</span></div>
        <div class="switch-row"><span>تفعيل نظام تغيير الأسماء التلقائي</span><input type="checkbox" id="nick-enabled" /></div>
        <div class="grid-2">
          <div class="field-block"><label>شعار السيرفر (Tag)</label><input id="nick-tag" placeholder="NX" /></div>
          <div class="field-block"><label>صيغة الاسم النهائي</label><input id="nick-format" placeholder="{tag} | {name}" /></div>
          <div class="field-block"><label>روم طلب تغيير الأسماء (Channel ID)</label><input id="nick-ch" /></div>
          <div class="field-block"><label>الرتبة الممنوحة بعد اعتماد الاسم (Role ID)</label><input id="nick-role" /></div>
        </div>
      </div>
    </section>

    <section id="tab-promotions" class="section">
      <div class="card">
        <div class="card-header"><span class="card-title">🎖️ نظام النقاط والترقيات الإدارية</span><span class="tag">STAFF</span></div>
        <div class="grid-3">
          <div class="field-block"><label>نقاط استلام التذكرة</label><input type="number" id="pts-ticket" min="0" /></div>
          <div class="field-block"><label>نقاط قبول التقديم</label><input type="number" id="pts-apply" min="0" /></div>
          <div class="field-block"><label>نقاط إصدار التحذير</label><input type="number" id="pts-warn" min="0" /></div>
        </div>
      </div>
    </section>

    <section id="tab-logs" class="section">
      <div class="card">
        <div class="card-header"><span class="card-title">📜 تخصيص رومات السجلات (14 قسماً)</span><span class="tag">AUDIT LOGS</span></div>
        <p style="font-size:13px; color:var(--muted); margin-bottom:10px;">إذا تركت قسماً فارغاً فسيستخدم البوت روم اللوقات العامة (general) تلقائياً.</p>
        <div class="grid-2" id="logsInputsGrid"></div>
      </div>
    </section>

    <section id="tab-community" class="section">
      <div class="card">
        <div class="card-header"><span class="card-title">🎉 أنظمة المجتمع والترحيب والمستويات</span><span class="tag">COMMUNITY</span></div>
        <div class="switch-row"><span>تفعيل رسائل الترحيب بالأعضاء الجدد</span><input type="checkbox" id="comm-welcome-en" /></div>
        <div class="switch-row"><span>تفعيل نظام المستويات ونقاط الخبرة (XP)</span><input type="checkbox" id="comm-lvl-en" /></div>
        <div class="grid-2">
          <div class="field-block"><label>روم الترحيب (Channel ID)</label><input id="comm-welcome-ch" /></div>
          <div class="field-block"><label>معدل XP لكل رسالة</label><input type="number" id="comm-xp-rate" min="1" max="500" /></div>
        </div>
        <div class="field-block"><label>نص رسالة الترحيب ({user}, {guild}, {count})</label><input id="comm-welcome-msg" /></div>
      </div>
    </section>

    <section id="tab-customization" class="section">
      <div class="card">
        <div class="card-header"><span class="card-title">🎨 هوية وتخصيص NEXO SYSTEM</span><span class="tag">BRANDING</span></div>
        <div style="display:flex; align-items:center; gap:14px; padding:10px 0 16px; border-bottom:1px solid var(--border);">
          <div class="brand-logo" style="width:54px; height:54px;">{{ logo_svg | safe }}</div>
          <div>
            <div style="font-weight:700; font-size:14px;">الشعار الرسمي المدمج للنظام</div>
            <div style="font-size:12px; color:var(--muted);">يمكنك أيضاً وضع رابط صورة مصغرة مخصص للإمبيدات في الحقل أدناه.</div>
          </div>
        </div>
        <div class="grid-2">
          <div class="field-block"><label>بادئة الأوامر (Prefix)</label><input id="cfg-prefix" maxlength="5" /></div>
          <div class="field-block"><label>لون الإمبيدات الأساسي (HEX)</label><input id="cfg-color" placeholder="#2B2D31" /></div>
          <div class="field-block"><label>توقيع الإمبيدات (Footer)</label><input id="cfg-footer" /></div>
          <div class="field-block"><label>رابط الصورة المصغرة للإمبيدات (Thumbnail URL)</label><input id="cfg-thumb" placeholder="https://..." /></div>
        </div>
      </div>
    </section>

    <section id="tab-guide" class="section">
      <div class="card">
        <div class="card-header"><span class="card-title">📘 دليل استخدام NEXO SYSTEM والأسئلة الشائعة</span><span class="tag">DOCS</span></div>
        <div style="line-height:1.9; font-size:13.5px; color:var(--silver);">
          <p><strong>• استقلال الإعدادات لكل سيرفر:</strong> كل تغيير تحفظه يُخزّن حسب معرف السيرفر (Guild ID) ولا يؤثر على أي سيرفر آخر.</p>
          <p><strong>• ربط الأوامر والحماية:</strong> أي أمر تعطّله أو كلمة تمنعها أو حد حماية تحدده يتم تطبيقه فوراً دون إعادة تشغيل البوت.</p>
          <p><strong>• س: لماذا لا يظهر السيرفر في القائمة؟</strong> ج: يجب أن يمتلك حسابك في Discord صلاحية الإدارة (Administrator أو Manage Guild) وأن يكتمل تسجيل الدخول عبر OAuth2.</p>
          <p><strong>• س: كيف أنشر لوحة التذاكر داخل السيرفر؟</strong> ج: اكتب الأمر <code>!ticketpanel</code> في الروم المطلوب بعد ضبط كاتجوري التذاكر.</p>
        </div>
      </div>
    </section>
  </main>

  <div class="toast" id="toastBox"></div>

  <script>
    let currentCfg = {};
    let chartInst = null;
    const allCommands = {{ commands_list | tojson }};
    const logKeys = ['general','admin','security','tickets','applications','promotions','penalties','messages','members','roles','channels','bots_webhooks','commands','dashboard'];
    const logLabelsAr = {
      general: 'اللوقات العامة', admin: 'لوقات الإدارة', security: 'لوقات الحماية',
      tickets: 'لوقات التذاكر', applications: 'لوقات التقديمات', promotions: 'لوقات الترقيات',
      penalties: 'لوقات العقوبات', messages: 'لوقات الرسائل', members: 'لوقات الأعضاء',
      roles: 'لوقات الرتب', channels: 'لوقات القنوات', bots_webhooks: 'لوقات البوتات والويب هوك',
      commands: 'لوقات استخدام الأوامر', dashboard: 'لوقات لوحة التحكم'
    };

    function showToast(msg) {
      const box = document.getElementById('toastBox');
      box.innerText = msg;
      box.style.display = 'block';
      clearTimeout(window._toastTimer);
      window._toastTimer = setTimeout(() => { box.style.display = 'none'; }, 3200);
    }

    function toggleSidebar() {
      document.getElementById('sidebar').classList.toggle('open');
    }

    function showTab(name, btn) {
      document.querySelectorAll('.section').forEach(s => s.classList.remove('active'));
      document.querySelectorAll('.nav-btn').forEach(b => b.classList.remove('active'));
      const target = document.getElementById('tab-' + name);
      if (target) target.classList.add('active');
      if (btn) btn.classList.add('active');
      document.getElementById('sidebar').classList.remove('open');
    }

    async function loadGuildData() {
      const gid = document.getElementById('guildSelect').value;
      if (!gid) {
        showToast('لا توجد سيرفرات متاحة للإدارة على هذا الحساب.');
        return;
      }
      const res = await fetch('/api/guild/' + gid);
      const data = await res.json();
      if (data.error) {
        showToast('تعذر تحميل بيانات السيرفر: ' + data.error);
        return;
      }

      currentCfg = data.config || {};
      const ana = data.analytics || {};

      const badge = document.getElementById('botStatusBadge');
      badge.innerText = data.bot_in_guild ? '● البوت متصل بالسيرفر' : '○ البوت غير مضاف لهذا السيرفر';

      document.getElementById('st-members').innerText = data.member_count || 0;
      document.getElementById('st-tickets').innerText = `${ana.tickets_open || 0} / ${ana.tickets_total || 0}`;
      document.getElementById('st-apps').innerText = ana.apps_total || 0;
      document.getElementById('st-promos').innerText = ana.promotions_total || 0;
      document.getElementById('st-warns').innerText = ana.warns_total || 0;
      document.getElementById('st-msgs').innerText = ana.messages_total || 0;

      document.getElementById('cfg-prefix').value = currentCfg.prefix || '!';
      document.getElementById('cfg-color').value = currentCfg.embed_color || '#2B2D31';
      document.getElementById('cfg-footer').value = currentCfg.embed_footer || '';
      document.getElementById('cfg-thumb').value = currentCfg.embed_thumbnail || '';

      const sec = currentCfg.security || {};
      document.getElementById('sec-enabled').checked = !!sec.enabled;
      document.getElementById('sec-ch').checked = !!sec.anti_channel_nuke;
      document.getElementById('sec-role').checked = !!sec.anti_role_nuke;
      document.getElementById('sec-bot').checked = !!sec.anti_bot_webhook;
      document.getElementById('sec-spam').checked = !!sec.anti_spam;
      document.getElementById('sec-punish').value = sec.punishment || 'strip_roles';
      document.getElementById('sec-limit').value = sec.max_actions_window || 3;
      document.getElementById('sec-banned-words').value = (sec.banned_words || []).join(', ');
      document.getElementById('sec-wl-users').value = (sec.whitelist_users || []).join(', ');

      const ch = currentCfg.channels || {};
      const rl = currentCfg.roles || {};
      document.getElementById('t-cat').value = ch.ticket_category_id || '';
      document.getElementById('t-welcome').value = (currentCfg.tickets || {}).welcome_message || '';
      document.getElementById('app-review-ch').value = ch.apply_review_channel_id || '';
      document.getElementById('app-result-ch').value = ch.apply_result_channel_id || '';

      const nick = currentCfg.nickname_system || {};
      document.getElementById('nick-enabled').checked = !!nick.enabled;
      document.getElementById('nick-tag').value = nick.tag || 'NX';
      document.getElementById('nick-format').value = nick.format || '{tag} | {name}';
      document.getElementById('nick-ch').value = ch.nickname_channel_id || '';
      document.getElementById('nick-role').value = rl.nickname_role_id || '';

      const promo = currentCfg.promotions || {};
      document.getElementById('pts-ticket').value = promo.points_per_ticket ?? 2;
      document.getElementById('pts-apply').value = promo.points_per_apply ?? 2;
      document.getElementById('pts-warn').value = promo.points_per_warn ?? 1;

      const comm = currentCfg.community || {};
      document.getElementById('comm-welcome-en').checked = !!comm.welcome_enabled;
      document.getElementById('comm-lvl-en').checked = !!comm.levels_enabled;
      document.getElementById('comm-welcome-ch').value = ch.welcome_channel_id || '';
      document.getElementById('comm-xp-rate').value = comm.xp_per_message ?? 15;
      document.getElementById('comm-welcome-msg').value = comm.welcome_message || '';

      document.getElementById('logsInputsGrid').innerHTML = logKeys.map(k => `
        <div class="field-block">
          <label>${logLabelsAr[k] || k}</label>
          <input id="log-${k}" value="${(currentCfg.logs || {})[k] || ''}" placeholder="Channel ID" />
        </div>
      `).join('');

      const customMap = (currentCfg.commands_control || {}).custom_commands || {};
      const customNames = Object.keys(customMap);
      document.getElementById('customCmdsPreview').innerText = customNames.length
        ? 'الأوامر المخصصة: ' + customNames.map(x => '!' + x).join('، ')
        : 'لا توجد أوامر مخصصة حالياً';

      renderCommandsList();

      document.getElementById('recentLogsBox').innerHTML = (ana.recent_logs || []).map(l => `
        <div class="log-item">
          <strong>[${l.category}]</strong> ${l.action}
          ${l.details ? `<div style="color:var(--muted); margin-top:2px;">${l.details}</div>` : ''}
        </div>
      `).join('') || '<div style="color:var(--muted); font-size:13px;">لا توجد عمليات مسجلة بعد.</div>';

      document.getElementById('topMembersBox').innerHTML = (ana.top_members || []).map((m, i) => `
        <div class="switch-row"><span>#${i + 1} • مستخدم <code>${m.user_id}</code></span><span class="tag">Lv.${m.level} • ${m.xp} XP</span></div>
      `).join('') || 'لا توجد بيانات تفاعل بعد.';

      document.getElementById('topStaffBox').innerHTML = (ana.top_staff || []).map((s, i) => `
        <div class="switch-row"><span>#${i + 1} • إداري <code>${s.user_id}</code></span><span class="tag">${s.staff_points} نقطة • ${s.tickets_closed} تذكرة</span></div>
      `).join('') || 'لا توجد بيانات إدارية بعد.';

      const ctx = document.getElementById('activityChart').getContext('2d');
      if (chartInst) chartInst.destroy();
      chartInst = new Chart(ctx, {
        type: 'bar',
        data: {
          labels: ['التذاكر', 'التقديمات', 'الترقيات', 'التحذيرات'],
          datasets: [{
            label: 'العدد الفعلي',
            data: [ana.tickets_total || 0, ana.apps_total || 0, ana.promotions_total || 0, ana.warns_total || 0],
            backgroundColor: ['#71717a', '#a1a1aa', '#e4e4e7', '#ef4444'],
            borderRadius: 8
          }]
        },
        options: {
          plugins: { legend: { display: false } },
          scales: {
            x: { ticks: { color: '#d4d4d8' }, grid: { color: 'rgba(255,255,255,0.05)' } },
            y: { ticks: { color: '#9ca3af' }, grid: { color: 'rgba(255,255,255,0.05)' } }
          }
        }
      });
    }

    function renderCommandsList() {
      const q = (document.getElementById('cmdSearchInput').value || '').trim().toLowerCase();
      const cat = document.getElementById('cmdCatFilter').value;
      const disabled = ((currentCfg.commands_control || {}).disabled_commands) || [];

      const filtered = allCommands.filter(c => {
        const matchCat = cat === 'all' || c[1] === cat;
        const matchQ = !q || c[0].toLowerCase().includes(q) || c[2].toLowerCase().includes(q);
        return matchCat && matchQ;
      });

      document.getElementById('commandsListBox').innerHTML = filtered.map(c => {
        const isOn = !disabled.includes(c[0]);
        return `
          <div class="switch-row">
            <div>
              <strong>!${c[0]}</strong> <span class="tag">${c[1]}</span>
              <div style="font-size:12px; color:var(--muted); margin-top:2px;">${c[2]}</div>
            </div>
            <input type="checkbox" ${isOn ? 'checked' : ''} onchange="toggleCommandState('${c[0]}', this.checked)" />
          </div>
        `;
      }).join('') || '<div style="color:var(--muted); padding:12px;">لا توجد أوامر مطابقة للبحث.</div>';
    }

    function toggleCommandState(cmd, enabled) {
      currentCfg.commands_control = currentCfg.commands_control || {};
      let dis = currentCfg.commands_control.disabled_commands || [];
      if (enabled) dis = dis.filter(x => x !== cmd);
      else if (!dis.includes(cmd)) dis.push(cmd);
      currentCfg.commands_control.disabled_commands = dis;
    }

    function addCustomCmd() {
      const name = (document.getElementById('customCmdName').value || '').trim().toLowerCase();
      const reply = (document.getElementById('customCmdReply').value || '').trim();
      if (!name || !reply) {
        showToast('أدخل اسم الأمر والرد أولاً.');
        return;
      }
      currentCfg.commands_control = currentCfg.commands_control || {};
      currentCfg.commands_control.custom_commands = currentCfg.commands_control.custom_commands || {};
      currentCfg.commands_control.custom_commands[name] = reply;
      document.getElementById('customCmdName').value = '';
      document.getElementById('customCmdReply').value = '';
      saveCurrentConfig();
    }

    async function saveCurrentConfig() {
      const gid = document.getElementById('guildSelect').value;
      if (!gid) return;

      currentCfg.prefix = (document.getElementById('cfg-prefix').value || '!').trim() || '!';
      currentCfg.embed_color = (document.getElementById('cfg-color').value || '#2B2D31').trim() || '#2B2D31';
      currentCfg.embed_footer = (document.getElementById('cfg-footer').value || '').trim();
      currentCfg.embed_thumbnail = (document.getElementById('cfg-thumb').value || '').trim();

      currentCfg.security = currentCfg.security || {};
      currentCfg.security.enabled = document.getElementById('sec-enabled').checked;
      currentCfg.security.anti_channel_nuke = document.getElementById('sec-ch').checked;
      currentCfg.security.anti_role_nuke = document.getElementById('sec-role').checked;
      currentCfg.security.anti_bot_webhook = document.getElementById('sec-bot').checked;
      currentCfg.security.anti_spam = document.getElementById('sec-spam').checked;
      currentCfg.security.punishment = document.getElementById('sec-punish').value;
      currentCfg.security.max_actions_window = parseInt(document.getElementById('sec-limit').value || '3', 10);
      currentCfg.security.banned_words = (document.getElementById('sec-banned-words').value || '')
        .split(',').map(s => s.trim()).filter(Boolean);
      currentCfg.security.whitelist_users = (document.getElementById('sec-wl-users').value || '')
        .split(',').map(s => s.trim()).filter(Boolean);

      currentCfg.channels = currentCfg.channels || {};
      currentCfg.channels.ticket_category_id = (document.getElementById('t-cat').value || '').trim();
      currentCfg.channels.apply_review_channel_id = (document.getElementById('app-review-ch').value || '').trim();
      currentCfg.channels.apply_result_channel_id = (document.getElementById('app-result-ch').value || '').trim();
      currentCfg.channels.nickname_channel_id = (document.getElementById('nick-ch').value || '').trim();
      currentCfg.channels.welcome_channel_id = (document.getElementById('comm-welcome-ch').value || '').trim();

      currentCfg.roles = currentCfg.roles || {};
      currentCfg.roles.nickname_role_id = (document.getElementById('nick-role').value || '').trim();

      currentCfg.tickets = currentCfg.tickets || {};
      currentCfg.tickets.welcome_message = document.getElementById('t-welcome').value;

      currentCfg.nickname_system = currentCfg.nickname_system || {};
      currentCfg.nickname_system.enabled = document.getElementById('nick-enabled').checked;
      currentCfg.nickname_system.tag = (document.getElementById('nick-tag').value || 'NX').trim();
      currentCfg.nickname_system.format = (document.getElementById('nick-format').value || '{tag} | {name}').trim();

      currentCfg.promotions = currentCfg.promotions || {};
      currentCfg.promotions.points_per_ticket = parseInt(document.getElementById('pts-ticket').value || '2', 10);
      currentCfg.promotions.points_per_apply = parseInt(document.getElementById('pts-apply').value || '2', 10);
      currentCfg.promotions.points_per_warn = parseInt(document.getElementById('pts-warn').value || '1', 10);

      currentCfg.community = currentCfg.community || {};
      currentCfg.community.welcome_enabled = document.getElementById('comm-welcome-en').checked;
      currentCfg.community.levels_enabled = document.getElementById('comm-lvl-en').checked;
      currentCfg.community.xp_per_message = parseInt(document.getElementById('comm-xp-rate').value || '15', 10);
      currentCfg.community.welcome_message = document.getElementById('comm-welcome-msg').value;

      currentCfg.logs = currentCfg.logs || {};
      logKeys.forEach(k => {
        const el = document.getElementById('log-' + k);
        if (el) currentCfg.logs[k] = el.value.trim();
      });

      const res = await fetch('/api/guild/' + gid, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(currentCfg)
      });
      const out = await res.json();
      if (out.ok) {
        showToast('تم حفظ جميع الإعدادات وربطها بالبوت بنجاح.');
        loadGuildData();
      } else {
        showToast('حدث خطأ أثناء الحفظ: ' + (out.error || ''));
      }
    }

    window.onload = loadGuildData;
  </script>
</body>
</html>
"""

@app.route("/")
def index():
    if "user" not in session:
        oauth_url = (
            f"https://discord.com/oauth2/authorize?client_id={(DISCORD_CLIENT_ID or '').strip()}"
            f"&redirect_uri={(DISCORD_REDIRECT_URI or '').strip()}&response_type=code&scope=identify%20guilds"
        )
        return render_template_string(LOGIN_HTML, oauth_url=oauth_url, logo_svg=NEXO_LOGO_SVG)

    manageable = [
        g for g in session.get("guilds", [])
        if g.get("owner") or (int(g.get("permissions", 0)) & 0x8) or (int(g.get("permissions", 0)) & 0x20)
    ]
    return render_template_string(
        DASHBOARD_HTML,
        user=session["user"],
        guilds=manageable,
        total_commands=len(COMMAND_DEFINITIONS),
        commands_list=[[c[0], c[1], c[2]] for c in COMMAND_DEFINITIONS],
        logo_svg=NEXO_LOGO_SVG
    )

@app.route("/callback")
def oauth_callback():
    code = request.args.get("code")
    if not code:
        return "لم يتم استلام رمز code من Discord. تأكد من إعداد OAuth2 Redirects.", 400

    token_resp = requests.post(
        f"{DISCORD_API}/oauth2/token",
        data={
            "client_id": (DISCORD_CLIENT_ID or "").strip(),
            "client_secret": (DISCORD_CLIENT_SECRET or "").strip(),
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": (DISCORD_REDIRECT_URI or "").strip(),
        },
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=10
    )

    try:
        token_res = token_resp.json()
    except Exception:
        return f"رد غير متوقع من Discord ({token_resp.status_code}): {token_resp.text}", 500

    access_token = token_res.get("access_token")
    if not access_token:
        return f"فشل تبادل الرمز مع Discord: {token_res}", 400

    headers = {"Authorization": f"Bearer {access_token}"}
    user_info = requests.get(f"{DISCORD_API}/users/@me", headers=headers, timeout=10).json()
    guilds_info = requests.get(f"{DISCORD_API}/users/@me/guilds", headers=headers, timeout=10).json()

    if not isinstance(user_info, dict) or "id" not in user_info:
        return f"تعذر جلب بيانات المستخدم من Discord: {user_info}", 400

    compact_guilds = [
        {
            "id": str(g.get("id")),
            "name": str(g.get("name", "")),
            "owner": bool(g.get("owner", False)),
            "permissions": int(g.get("permissions", 0)),
        }
        for g in (guilds_info if isinstance(guilds_info, list) else [])
    ]

    compact_user = {
        "id": str(user_info.get("id", "")),
        "username": str(user_info.get("username", "")),
    }

    session.permanent = True
    session["user"] = compact_user
    session["guilds"] = compact_guilds
    return redirect("/")

@app.route("/logout")
def logout():
    session.clear()
    return redirect("/")

@app.route("/api/guild/<guild_id>", methods=["GET", "POST"])
def api_guild(guild_id: str):
    allowed, status = _user_can_manage_guild(guild_id)
    if not allowed:
        return jsonify({"error": status}), 403

    if request.method == "POST":
        payload = request.get_json(silent=True) or {}
        save_guild_config(guild_id, payload)
        log_event(guild_id, "dashboard", "تحديث إعدادات السيرفر من لوحة التحكم", "", str(session["user"]["id"]))
        return jsonify({"ok": True})

    guild_obj = bot_instance.get_guild(int(guild_id)) if bot_instance and guild_id.isdigit() else None
    g_name = guild_obj.name if guild_obj else "Server"
    cfg = get_guild_config(guild_id, g_name)
    analytics = get_dashboard_analytics(guild_id)

    return jsonify({
        "config": cfg,
        "analytics": analytics,
        "bot_in_guild": bool(guild_obj),
        "member_count": guild_obj.member_count if guild_obj else 0
    })

def run_web_server():
    init_db()
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)

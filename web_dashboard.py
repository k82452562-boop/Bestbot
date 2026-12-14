import os
import requests
from flask import Flask, jsonify, redirect, render_template_string, request, session

from commands_catalog import COMMAND_DEFINITIONS
from database import get_dashboard_analytics, get_guild_config, init_db, log_event, save_guild_config

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "nexo-system-enterprise-secret-2026")

DISCORD_CLIENT_ID = os.getenv("DISCORD_CLIENT_ID", "")
DISCORD_CLIENT_SECRET = os.getenv("DISCORD_CLIENT_SECRET", "")
DISCORD_REDIRECT_URI = os.getenv("DISCORD_REDIRECT_URI", "http://localhost:8080/callback")
DISCORD_API = "https://discord.com/api/v10"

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
      --bg-dark: #09090b;
      --bg-panel: #121216;
      --bg-card: #18181d;
      --bg-hover: #222229;
      --border: #2b2b34;
      --text-main: #f4f4f6;
      --text-muted: #9ca3af;
      --accent: #e4e4e7;
      --accent-soft: rgba(228, 228, 231, 0.12);
      --success: #22c55e;
      --danger: #ef4444;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; font-family: 'Segoe UI', Tahoma, sans-serif; }
    body {
      background: linear-gradient(135deg, #09090b 0%, #141419 50%, #09090b 100%);
      color: var(--text-main);
      min-height: 100vh;
      display: flex;
    }
    .sidebar {
      width: 270px;
      background: var(--bg-panel);
      border-left: 1px solid var(--border);
      display: flex;
      flex-direction: column;
      padding: 20px 14px;
      position: sticky;
      top: 0;
      height: 100vh;
      overflow-y: auto;
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 12px;
      padding: 10px 12px 20px;
      border-bottom: 1px solid var(--border);
      margin-bottom: 16px;
    }
    .brand-logo {
      width: 40px; height: 40px; border-radius: 10px;
      background: linear-gradient(135deg, #52525b, #18181b);
      border: 1px solid #71717a;
      display: grid; place-items: center; font-weight: 900; letter-spacing: 1px;
    }
    .brand h1 { font-size: 16px; letter-spacing: 1.5px; }
    .brand span { font-size: 11px; color: var(--text-muted); display: block; }
    .nav-btn {
      background: transparent; border: none; color: var(--text-muted);
      padding: 11px 14px; border-radius: 10px; text-align: right;
      cursor: pointer; font-size: 14px; margin-bottom: 4px;
      transition: all 0.2s ease; display: flex; align-items: center; gap: 10px;
    }
    .nav-btn:hover, .nav-btn.active {
      background: var(--bg-hover); color: var(--text-main); border: 1px solid var(--border);
    }
    .main { flex: 1; padding: 24px; max-width: 1400px; margin: 0 auto; width: 100%; }
    .topbar {
      display: flex; justify-content: space-between; align-items: center;
      flex-wrap: wrap; gap: 12px; margin-bottom: 24px;
      background: var(--bg-panel); padding: 14px 20px; border-radius: 14px; border: 1px solid var(--border);
    }
    select, input, textarea {
      background: var(--bg-dark); color: var(--text-main); border: 1px solid var(--border);
      padding: 10px 12px; border-radius: 8px; width: 100%; margin-top: 6px;
    }
    .btn {
      background: linear-gradient(135deg, #3f3f46, #18181b);
      color: #fff; border: 1px solid #52525b; padding: 10px 18px;
      border-radius: 8px; cursor: pointer; font-weight: 600; transition: 0.2s;
    }
    .btn:hover { background: #52525b; }
    .grid-4 { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 16px; margin-bottom: 20px; }
    .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 18px; }
    .card {
      background: var(--bg-card); border: 1px solid var(--border);
      border-radius: 14px; padding: 18px;
    }
    .stat-val { font-size: 26px; font-weight: 800; margin-top: 6px; }
    .stat-lbl { font-size: 13px; color: var(--text-muted); }
    .section { display: none; }
    .section.active { display: block; }
    .toggle-row {
      display: flex; justify-content: space-between; align-items: center;
      padding: 10px 0; border-bottom: 1px solid var(--border);
    }
    .badge { padding: 3px 9px; border-radius: 999px; font-size: 12px; background: var(--accent-soft); }
    @media (max-width: 860px) {
      body { flex-direction: column; }
      .sidebar { width: 100%; height: auto; position: static; flex-direction: row; flex-wrap: wrap; }
      .nav-btn { flex: 1 1 45%; }
    }
  </style>
</head>
<body>
  <aside class="sidebar">
    <div class="brand">
      <div class="brand-logo">NX</div>
      <div>
        <h1>NEXO SYSTEM</h1>
        <span>Enterprise Control Panel</span>
      </div>
    </div>
    <button class="nav-btn active" onclick="showTab('overview', this)">📊 لوحة الإحصائيات</button>
    <button class="nav-btn" onclick="showTab('commands', this)">⚡ الأوامر والصلاحيات (220+)</button>
    <button class="nav-btn" onclick="showTab('security', this)">🛡️ نظام الحماية Security</button>
    <button class="nav-btn" onclick="showTab('tickets', this)">🎫 نظام التذاكر</button>
    <button class="nav-btn" onclick="showTab('applications', this)">📝 نظام التقديمات</button>
    <button class="nav-btn" onclick="showTab('nicknames', this)">🪪 تغيير أسماء الأعضاء</button>
    <button class="nav-btn" onclick="showTab('promotions', this)">🎖️ الإدارة والترقيات</button>
    <button class="nav-btn" onclick="showTab('logs', this)">📜 نظام اللوقات (14 قسم)</button>
    <button class="nav-btn" onclick="showTab('community', this)">🎉 المجتمع والفعاليات</button>
    <button class="nav-btn" onclick="showTab('customization', this)">🎨 تخصيص البوت</button>
    <button class="nav-btn" onclick="showTab('docs', this)">📘 دليل الشرح والتعريف</button>
  </aside>

  <main class="main">
    <div class="topbar">
      <div>
        <strong>مرحباً، {{ user['username'] }}</strong>
        <span class="badge" id="botStatusBadge">جاري التحقق من اتصال البوت...</span>
      </div>
      <div style="display:flex; gap:10px; align-items:center;">
        <select id="guildSelect" style="width:240px; margin:0;" onchange="loadGuildData()">
          {% for g in guilds %}
          <option value="{{ g['id'] }}">{{ g['name'] }}</option>
          {% endfor %}
        </select>
        <button class="btn" onclick="saveCurrentConfig()">حفظ التغييرات</button>
        <a href="/logout" class="btn" style="text-decoration:none;">خروج</a>
      </div>
    </div>

    <!-- 1. الإحصائيات -->
    <div id="tab-overview" class="section active">
      <div class="grid-4">
        <div class="card"><div class="stat-lbl">أعضاء السيرفر</div><div class="stat-val" id="st-members">0</div></div>
        <div class="card"><div class="stat-lbl">التذاكر (مفتوحة / الكل)</div><div class="stat-val" id="st-tickets">0</div></div>
        <div class="card"><div class="stat-lbl">التقديمات المسجلة</div><div class="stat-val" id="st-apps">0</div></div>
        <div class="card"><div class="stat-lbl">التحذيرات والعقوبات</div><div class="stat-val" id="st-warns">0</div></div>
        <div class="card"><div class="stat-lbl">الترقيات المنفذة</div><div class="stat-val" id="st-promos">0</div></div>
        <div class="card"><div class="stat-lbl">معدل التفاعل (الرسائل)</div><div class="stat-val" id="st-msgs">0</div></div>
      </div>
      <div class="grid-2">
        <div class="card">
          <h3>مؤشر النشاط والتفاعل</h3>
          <canvas id="activityChart" height="140"></canvas>
        </div>
        <div class="card">
          <h3>آخر العمليات والتعديلات</h3>
          <div id="recentLogsList" style="margin-top:12px; font-size:13px; color:var(--text-muted);"></div>
        </div>
      </div>
    </div>

    <!-- 2. الأوامر -->
    <div id="tab-commands" class="section">
      <div class="card">
        <h3>إدارة أوامر NEXO SYSTEM ({{ total_commands }} أمر فعلي)</h3>
        <p style="color:var(--text-muted); margin:8px 0 14px;">يمكنك تفعيل أو إيقاف أي أمر، أو إضافة أمر مخصص للسيرفر.</p>
        <div class="grid-2" style="margin-bottom:16px;">
          <div>
            <label>اسم الأمر المخصص الجديد</label>
            <input id="customCmdName" placeholder="مثال: قوانين" />
          </div>
          <div>
            <label>رد الأمر المخصص</label>
            <input id="customCmdReply" placeholder="اكتب النص الذي سيرسله البوت" />
          </div>
        </div>
        <button class="btn" onclick="addCustomCmd()">إضافة أمر مخصص</button>
        <div id="commandsGrid" style="margin-top:18px; max-height:420px; overflow-y:auto;"></div>
      </div>
    </div>

    <!-- 3. الحماية -->
    <div id="tab-security" class="section">
      <div class="card">
        <h3>نظام الحماية المتقدم — NEXO SECURITY</h3>
        <div class="toggle-row"><span>تفعيل الحماية الشاملة</span><input type="checkbox" id="sec-enabled" style="width:auto;" /></div>
        <div class="toggle-row"><span>حماية القنوات من الحذف والإنشاء الجماعي</span><input type="checkbox" id="sec-ch" style="width:auto;" /></div>
        <div class="toggle-row"><span>حماية الرتب والصلاحيات الحساسة</span><input type="checkbox" id="sec-role" style="width:auto;" /></div>
        <div class="toggle-row"><span>مراقبة البوتات والويب هوك</span><input type="checkbox" id="sec-bot" style="width:auto;" /></div>
        <div class="toggle-row"><span>مكافحة السبام والروابط والمنشن الجماعي</span><input type="checkbox" id="sec-spam" style="width:auto;" /></div>
        <div class="grid-2" style="margin-top:14px;">
          <div>
            <label>الإجراء التلقائي عند المخالفة</label>
            <select id="sec-punish">
              <option value="strip_roles">سحب الرتب الحساسة فوراً</option>
              <option value="timeout">إسكات مؤقت (Timeout)</option>
              <option value="kick">طرد المخالف (Kick)</option>
              <option value="ban">حظر المخالف (Ban)</option>
            </select>
          </div>
          <div>
            <label>الحد الأقصى للعمليات خلال 12 ثانية</label>
            <input type="number" id="sec-limit" value="3" />
          </div>
        </div>
      </div>
    </div>

    <!-- 4. التذاكر -->
    <div id="tab-tickets" class="section">
      <div class="card">
        <h3>إعدادات نظام التذاكر</h3>
        <label>رسالة الترحيب داخل التذكرة</label>
        <textarea id="t-welcome" rows="3"></textarea>
        <label style="margin-top:12px; display:block;">معرف كاتجوري التذاكر (Category ID)</label>
        <input id="t-cat" />
      </div>
    </div>

    <!-- 5. التقديمات -->
    <div id="tab-applications" class="section">
      <div class="card">
        <h3>نظام التقديمات</h3>
        <label>روم استقبال الطلبات (Channel ID)</label>
        <input id="app-review-ch" />
        <label style="margin-top:10px; display:block;">روم نتائج القبول والرفض (Channel ID)</label>
        <input id="app-result-ch" />
      </div>
    </div>

    <!-- 6. تغيير الأسماء -->
    <div id="tab-nicknames" class="section">
      <div class="card">
        <h3>نظام تغيير أسماء الأعضاء التلقائي</h3>
        <div class="toggle-row"><span>تفعيل النظام</span><input type="checkbox" id="nick-enabled" style="width:auto;" /></div>
        <div class="grid-2" style="margin-top:12px;">
          <div><label>شعار السيرفر (Tag)</label><input id="nick-tag" placeholder="NX" /></div>
          <div><label>صيغة الاسم</label><input id="nick-format" placeholder="{tag} | {name}" /></div>
          <div><label>روم تغيير الأسماء (Channel ID)</label><input id="nick-ch" /></div>
          <div><label>رتبة ما بعد الاعتماد (Role ID)</label><input id="nick-role" /></div>
        </div>
      </div>
    </div>

    <!-- 7. الإدارة والترقيات -->
    <div id="tab-promotions" class="section">
      <div class="card">
        <h3>نظام النقاط والترقيات</h3>
        <div class="grid-2">
          <div><label>نقاط استلام التذكرة</label><input type="number" id="pts-ticket" /></div>
          <div><label>نقاط قبول التقديم</label><input type="number" id="pts-apply" /></div>
          <div><label>نقاط التحذير</label><input type="number" id="pts-warn" /></div>
        </div>
      </div>
    </div>

    <!-- 8. اللوقات -->
    <div id="tab-logs" class="section">
      <div class="card">
        <h3>تخصيص رومات اللوقات (Channel IDs)</h3>
        <div class="grid-2" id="logsInputsGrid"></div>
      </div>
    </div>

    <!-- 9. المجتمع -->
    <div id="tab-community" class="section">
      <div class="card">
        <h3>أنظمة المجتمع والترحيب والمستويات</h3>
        <div class="toggle-row"><span>تفعيل رسالة الترحيب</span><input type="checkbox" id="comm-welcome-en" style="width:auto;" /></div>
        <label>رسالة الترحيب</label>
        <input id="comm-welcome-msg" />
        <div class="toggle-row" style="margin-top:10px;"><span>تفعيل نظام المستويات والخبرة (XP)</span><input type="checkbox" id="comm-lvl-en" style="width:auto;" /></div>
        <label>روم الترحيب (Channel ID)</label>
        <input id="comm-welcome-ch" />
      </div>
    </div>

    <!-- 10. تخصيص البوت -->
    <div id="tab-customization" class="section">
      <div class="card">
        <h3>تخصيص هوية NEXO SYSTEM داخل السيرفر</h3>
        <div class="grid-2">
          <div><label>بادئة الأوامر (Prefix)</label><input id="cfg-prefix" /></div>
          <div><label>لون الإمبيدات (Hex)</label><input id="cfg-color" placeholder="#2B2D31" /></div>
          <div><label>توقيع الإمبيدات (Footer)</label><input id="cfg-footer" /></div>
          <div><label>رابط الصورة المصغرة (Thumbnail URL)</label><input id="cfg-thumb" /></div>
        </div>
      </div>
    </div>

    <!-- 11. الشرح -->
    <div id="tab-docs" class="section">
      <div class="card">
        <h3>دليل استخدام منصة NEXO SYSTEM</h3>
        <p style="line-height:1.9; color:var(--text-muted); margin-top:10px;">
          1. <strong>اختيار السيرفر:</strong> اختر السيرفر من القائمة العلوية؛ كل سيرفر يمتلك قاعدة إعدادات وسجلات مستقلة تماماً.<br/>
          2. <strong>إدارة الأوامر:</strong> من تبويب الأوامر يمكنك تفعيل أو إيقاف أي من الـ 220+ أمر أو إضافة أوامر مخصصة.<br/>
          3. <strong>الحماية والأمان:</strong> فعّل وحدات مكافحة التخريب والسبام وحدد الإجراء الفوري (سحب الرتب، إسكات، طرد، حظر).<br/>
          4. <strong>التذاكر والتقديمات:</strong> استخدم أمر <code>!ticketpanel</code> لنشر لوحة التذاكر داخل السيرفر، وسيتم حفظ جميع السجلات تلقائياً.<br/>
          5. <strong>تغيير الأسماء:</strong> حدد روم تغيير الأسماء والصيغة والشعار، وسيقوم البوت بتنسيق الاسم ومنح الرتبة تلقائياً.
        </p>
      </div>
    </div>
  </main>

  <script>
    let currentCfg = {};
    let chartInst = null;
    const allCommands = {{ commands_list | tojson }};

    function showTab(name, btn) {
      document.querySelectorAll('.section').forEach(s => s.classList.remove('active'));
      document.querySelectorAll('.nav-btn').forEach(b => b.classList.remove('active'));
      document.getElementById('tab-' + name).classList.add('active');
      btn.classList.add('active');
    }

    async function loadGuildData() {
      const gid = document.getElementById('guildSelect').value;
      if (!gid) return;
      const res = await fetch('/api/guild/' + gid);
      const data = await res.json();
      if (data.error) return alert(data.error);

      currentCfg = data.config;
      const ana = data.analytics;

      document.getElementById('botStatusBadge').innerText = data.bot_in_guild ? 'البوت متصل داخل السيرفر' : 'البوت غير مضاف لهذا السيرفر';
      document.getElementById('st-members').innerText = data.member_count || 0;
      document.getElementById('st-tickets').innerText = `${ana.tickets_open} / ${ana.tickets_total}`;
      document.getElementById('st-apps').innerText = ana.apps_total;
      document.getElementById('st-warns').innerText = ana.warns_total;
      document.getElementById('st-promos').innerText = ana.promotions_total;
      document.getElementById('st-msgs').innerText = ana.messages_total;

      // تعبئة الحقول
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

      document.getElementById('t-welcome').value = (currentCfg.tickets || {}).welcome_message || '';
      document.getElementById('t-cat').value = (currentCfg.channels || {}).ticket_category_id || '';
      document.getElementById('app-review-ch').value = (currentCfg.channels || {}).apply_review_channel_id || '';
      document.getElementById('app-result-ch').value = (currentCfg.channels || {}).apply_result_channel_id || '';

      const nick = currentCfg.nickname_system || {};
      document.getElementById('nick-enabled').checked = !!nick.enabled;
      document.getElementById('nick-tag').value = nick.tag || 'NX';
      document.getElementById('nick-format').value = nick.format || '{tag} | {name}';
      document.getElementById('nick-ch').value = (currentCfg.channels || {}).nickname_channel_id || '';
      document.getElementById('nick-role').value = (currentCfg.roles || {}).nickname_role_id || '';

      const promo = currentCfg.promotions || {};
      document.getElementById('pts-ticket').value = promo.points_per_ticket || 2;
      document.getElementById('pts-apply').value = promo.points_per_apply || 2;
      document.getElementById('pts-warn').value = promo.points_per_warn || 1;

      const comm = currentCfg.community || {};
      document.getElementById('comm-welcome-en').checked = !!comm.welcome_enabled;
      document.getElementById('comm-welcome-msg').value = comm.welcome_message || '';
      document.getElementById('comm-lvl-en').checked = !!comm.levels_enabled;
      document.getElementById('comm-welcome-ch').value = (currentCfg.channels || {}).welcome_channel_id || '';

      // اللوقات
      const logKeys = ['general','admin','security','tickets','applications','promotions','penalties','messages','members','roles','channels','bots_webhooks','commands','dashboard'];
      const logsGrid = document.getElementById('logsInputsGrid');
      logsGrid.innerHTML = logKeys.map(k => `
        <div><label>لوق ${k}</label><input id="log-${k}" value="${(currentCfg.logs || {})[k] || ''}" placeholder="Channel ID" /></div>
      `).join('');

      // الأوامر
      const disabled = (currentCfg.commands_control || {}).disabled_commands || [];
      document.getElementById('commandsGrid').innerHTML = allCommands.map(c => `
        <div class="toggle-row">
          <div><strong>!${c[0]}</strong> <span class="badge">${c[1]}</span> — <span style="color:var(--text-muted);font-size:12px;">${c[2]}</span></div>
          <input type="checkbox" ${disabled.includes(c[0]) ? '' : 'checked'} onchange="toggleCommandState('${c[0]}', this.checked)" style="width:auto;" />
        </div>
      `).join('');

      // السجلات الأخيرة
      document.getElementById('recentLogsList').innerHTML = (ana.recent_logs || []).map(l =>
        `<div style="padding:6px 0; border-bottom:1px solid var(--border);">[${l.category}] ${l.action} — ${l.details || ''}</div>`
      ).join('') || 'لا توجد عمليات مسجلة بعد.';

      // الرسم البياني
      const ctx = document.getElementById('activityChart').getContext('2d');
      if (chartInst) chartInst.destroy();
      chartInst = new Chart(ctx, {
        type: 'bar',
        data: {
          labels: ['التذاكر', 'التقديمات', 'الترقيات', 'التحذيرات'],
          datasets: [{
            label: 'إحصائيات السيرفر الفعلية',
            data: [ana.tickets_total, ana.apps_total, ana.promotions_total, ana.warns_total],
            backgroundColor: ['#52525b', '#71717a', '#a1a1aa', '#ef4444']
          }]
        },
        options: { plugins: { legend: { display: false } } }
      });
    }

    function toggleCommandState(cmd, enabled) {
      currentCfg.commands_control = currentCfg.commands_control || {};
      let dis = currentCfg.commands_control.disabled_commands || [];
      if (enabled) dis = dis.filter(x => x !== cmd);
      else if (!dis.includes(cmd)) dis.push(cmd);
      currentCfg.commands_control.disabled_commands = dis;
    }

    function addCustomCmd() {
      const name = document.getElementById('customCmdName').value.trim().toLowerCase();
      const reply = document.getElementById('customCmdReply').value.trim();
      if (!name || !reply) return alert('أدخل اسم الأمر والرد.');
      currentCfg.commands_control = currentCfg.commands_control || {};
      currentCfg.commands_control.custom_commands = currentCfg.commands_control.custom_commands || {};
      currentCfg.commands_control.custom_commands[name] = reply;
      saveCurrentConfig();
    }

    async function saveCurrentConfig() {
      const gid = document.getElementById('guildSelect').value;
      currentCfg.prefix = document.getElementById('cfg-prefix').value.trim() || '!';
      currentCfg.embed_color = document.getElementById('cfg-color').value.trim() || '#2B2D31';
      currentCfg.embed_footer = document.getElementById('cfg-footer').value.trim();
      currentCfg.embed_thumbnail = document.getElementById('cfg-thumb').value.trim();

      currentCfg.security = currentCfg.security || {};
      currentCfg.security.enabled = document.getElementById('sec-enabled').checked;
      currentCfg.security.anti_channel_nuke = document.getElementById('sec-ch').checked;
      currentCfg.security.anti_role_nuke = document.getElementById('sec-role').checked;
      currentCfg.security.anti_bot_webhook = document.getElementById('sec-bot').checked;
      currentCfg.security.anti_spam = document.getElementById('sec-spam').checked;
      currentCfg.security.punishment = document.getElementById('sec-punish').value;
      currentCfg.security.max_actions_window = parseInt(document.getElementById('sec-limit').value || '3');

      currentCfg.tickets = currentCfg.tickets || {};
      currentCfg.tickets.welcome_message = document.getElementById('t-welcome').value;
      currentCfg.channels = currentCfg.channels || {};
      currentCfg.channels.ticket_category_id = document.getElementById('t-cat').value.trim();
      currentCfg.channels.apply_review_channel_id = document.getElementById('app-review-ch').value.trim();
      currentCfg.channels.apply_result_channel_id = document.getElementById('app-result-ch').value.trim();
      currentCfg.channels.nickname_channel_id = document.getElementById('nick-ch').value.trim();
      currentCfg.channels.welcome_channel_id = document.getElementById('comm-welcome-ch').value.trim();

      currentCfg.roles = currentCfg.roles || {};
      currentCfg.roles.nickname_role_id = document.getElementById('nick-role').value.trim();

      currentCfg.nickname_system = currentCfg.nickname_system || {};
      currentCfg.nickname_system.enabled = document.getElementById('nick-enabled').checked;
      currentCfg.nickname_system.tag = document.getElementById('nick-tag').value.trim();
      currentCfg.nickname_system.format = document.getElementById('nick-format').value.trim();

      currentCfg.promotions = currentCfg.promotions || {};
      currentCfg.promotions.points_per_ticket = parseInt(document.getElementById('pts-ticket').value || '2');
      currentCfg.promotions.points_per_apply = parseInt(document.getElementById('pts-apply').value || '2');
      currentCfg.promotions.points_per_warn = parseInt(document.getElementById('pts-warn').value || '1');

      currentCfg.community = currentCfg.community || {};
      currentCfg.community.welcome_enabled = document.getElementById('comm-welcome-en').checked;
      currentCfg.community.welcome_message = document.getElementById('comm-welcome-msg').value;
      currentCfg.community.levels_enabled = document.getElementById('comm-lvl-en').checked;

      const logKeys = ['general','admin','security','tickets','applications','promotions','penalties','messages','members','roles','channels','bots_webhooks','commands','dashboard'];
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
      alert(out.ok ? 'تم حفظ الإعدادات وربطها بالبوت بنجاح.' : out.error);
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
            f"https://discord.com/oauth2/authorize?client_id={DISCORD_CLIENT_ID}"
            f"&redirect_uri={DISCORD_REDIRECT_URI}&response_type=code&scope=identify%20guilds"
        )
        return f"""
        <html lang="ar" dir="rtl"><body style="background:#09090b;color:#f4f4f6;font-family:sans-serif;display:grid;place-items:center;height:100vh;">
        <div style="background:#141419;padding:40px;border-radius:16px;border:1px solid #2b2b34;text-align:center;max-width:420px;">
          <h1 style="letter-spacing:2px;">NEXO SYSTEM</h1>
          <p style="color:#9ca3af;margin:14px 0 24px;">منصة إدارة وحماية وتطوير سيرفرات Discord المتكاملة</p>
          <a href="{oauth_url}" style="background:#27272a;color:#fff;padding:12px 24px;border-radius:10px;text-decoration:none;border:1px solid #52525b;font-weight:bold;">تسجيل الدخول عبر Discord</a>
        </div></body></html>
        """

    manageable = [
        g for g in session.get("guilds", [])
        if g.get("owner") or (int(g.get("permissions", 0)) & 0x8) or (int(g.get("permissions", 0)) & 0x20)
    ]
    return render_template_string(
        DASHBOARD_HTML,
        user=session["user"],
        guilds=manageable,
        total_commands=len(COMMAND_DEFINITIONS),
        commands_list=[[c[0], c[1], c[2]] for c in COMMAND_DEFINITIONS]
    )

@app.route("/callback")
def oauth_callback():
    code = request.args.get("code")
    if not code:
        return redirect("/")
    token_res = requests.post(
        f"{DISCORD_API}/oauth2/token",
        data={
            "client_id": DISCORD_CLIENT_ID,
            "client_secret": DISCORD_CLIENT_SECRET,
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": DISCORD_REDIRECT_URI,
        },
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=10
    ).json()

    access_token = token_res.get("access_token")
    if not access_token:
        return redirect("/")

    headers = {"Authorization": f"Bearer {access_token}"}
    user_info = requests.get(f"{DISCORD_API}/users/@me", headers=headers, timeout=10).json()
    guilds_info = requests.get(f"{DISCORD_API}/users/@me/guilds", headers=headers, timeout=10).json()

    session["user"] = user_info
    session["guilds"] = guilds_info if isinstance(guilds_info, list) else []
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

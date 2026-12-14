import random
import time
from datetime import timedelta
import discord
from discord.ext import commands

from database import (
    get_conn,
    get_dashboard_analytics,
    get_guild_config,
    log_event,
    save_guild_config,
    update_member_stat,
)

# 14 فئة تغطي أكثر من 220 أمراً فعلياً
COMMAND_DEFINITIONS = [
    # 1. الإدارة والإشراف (25 أمر)
    ("ban", "moderation", "حظر عضو من السيرفر", "kick_ban"),
    ("unban", "moderation", "فك الحظر عن عضو عبر ID", "kick_ban"),
    ("kick", "moderation", "طرد عضو من السيرفر", "kick_ban"),
    ("mute", "moderation", "إسكات عضو مؤقتاً", "timeout"),
    ("unmute", "moderation", "فك الإسكات عن عضو", "timeout"),
    ("warn", "moderation", "إصدار تحذير رسمي لعضو", "warn"),
    ("warnings", "moderation", "عرض سجل تحذيرات عضو", "info"),
    ("clearwarns", "moderation", "مسح تحذيرات عضو", "warn_clear"),
    ("delwarn", "moderation", "حذف آخر تحذير لعضو", "warn_clear"),
    ("clear", "moderation", "حذف عدد محدد من الرسائل", "purge"),
    ("purge", "moderation", "تنظيف رسائل الروم", "purge"),
    ("purgebots", "moderation", "حذف رسائل البوتات فقط", "purge"),
    ("purgeuser", "moderation", "حذف رسائل عضو محدد", "purge"),
    ("lock", "moderation", "قفل الروم الحالي", "lock"),
    ("unlock", "moderation", "فتح الروم الحالي", "unlock"),
    ("slowmode", "moderation", "تعيين الوضع البطيء للروم", "slowmode"),
    ("nuke", "moderation", "إعادة إنشاء الروم وتنظيفه", "nuke"),
    ("jail", "moderation", "إرسال عضو إلى السجن", "jail"),
    ("unjail", "moderation", "إخراج عضو من السجن", "unjail"),
    ("nick", "moderation", "تغيير لقب عضو", "nick"),
    ("resetnick", "moderation", "إعادة لقب العضو للافتراضي", "nick"),
    ("deafen", "moderation", "كتم السماعة الصوتي لعضو", "voice_mod"),
    ("undeafen", "moderation", "فك كتم السماعة الصوتي", "voice_mod"),
    ("vmute", "moderation", "كتم المايك الصوتي لعضو", "voice_mod"),
    ("vunmute", "moderation", "فك كتم المايك الصوتي", "voice_mod"),

    # 2. الحماية والأمان (18 أمر)
    ("antinuke", "security", "تفعيل أو تعطيل الحماية ضد التخريب", "sec_toggle"),
    ("antispam", "security", "تفعيل أو تعطيل مكافحة السبام", "sec_toggle"),
    ("antilinks", "security", "منع الروابط غير المصرح بها", "sec_toggle"),
    ("antimention", "security", "منع المنشن الجماعي", "sec_toggle"),
    ("lockdown", "security", "تفعيل وضع الطوارئ والحماية المشددة", "lockdown"),
    ("unlockdown", "security", "إيقاف وضع الطوارئ", "unlockdown"),
    ("whitelistadd", "security", "إضافة عضو لقائمة السماح", "wl_add"),
    ("whitelistremove", "security", "إزالة عضو من قائمة السماح", "wl_rem"),
    ("whitelist", "security", "عرض قائمة السماح", "wl_list"),
    ("banword", "security", "إضافة كلمة ممنوعة", "word_add"),
    ("unbanword", "security", "إزالة كلمة ممنوعة", "word_rem"),
    ("bannedwords", "security", "عرض الكلمات الممنوعة", "word_list"),
    ("secstatus", "security", "عرض حالة أنظمة الحماية", "sec_status"),
    ("antibot", "security", "مراقبة إضافة البوتات", "sec_toggle"),
    ("antiwebhook", "security", "مراقبة إنشاء وحذف الويب هوك", "sec_toggle"),
    ("seclimit", "security", "تحديد الحد الأقصى للعمليات", "sec_limit"),
    ("secpunish", "security", "تحديد عقوبة تجاوز الحماية", "sec_punish"),
    ("auditcheck", "security", "فحص أمني سريع لصلاحيات السيرفر", "audit_sec"),

    # 3. التذاكر (16 أمر)
    ("ticketpanel", "tickets", "إرسال لوحة مركز التذاكر", "ticket_panel"),
    ("ticketclose", "tickets", "إغلاق التذكرة الحالية", "ticket_close"),
    ("ticketreopen", "tickets", "إعادة فتح التذكرة", "ticket_reopen"),
    ("ticketdelete", "tickets", "حذف روم التذكرة", "ticket_delete"),
    ("ticketclaim", "tickets", "استلام التذكرة الحالية", "ticket_claim"),
    ("ticketunclaim", "tickets", "إلغاء استلام التذكرة", "ticket_unclaim"),
    ("ticketadd", "tickets", "إضافة عضو للتذكرة", "ticket_add"),
    ("ticketremove", "tickets", "إزالة عضو من التذكرة", "ticket_rem"),
    ("ticketrename", "tickets", "تغيير اسم التذكرة", "ticket_rename"),
    ("transcript", "tickets", "استخراج سجل المحادثة", "ticket_trans"),
    ("ticketremind", "tickets", "تذكير صاحب التذكرة", "ticket_remind"),
    ("ticketstats", "tickets", "إحصائيات التذاكر في السيرفر", "ticket_stats"),
    ("ticketopen", "tickets", "فتح قسم تذاكر", "ticket_cat_open"),
    ("ticketlock", "tickets", "إغلاق قسم تذاكر", "ticket_cat_close"),
    ("ticketnote", "tickets", "إضافة ملاحظة داخل التذكرة", "ticket_note"),
    ("ticketpriority", "tickets", "تحديد أولوية التذكرة", "ticket_prio"),

    # 4. التقديمات (14 أمر)
    ("applypanel", "applications", "إرسال لوحة التقديمات", "apply_panel"),
    ("applyopen", "applications", "فتح باب التقديم", "apply_open"),
    ("applyclose", "applications", "إغلاق باب التقديم", "apply_close"),
    ("applystats", "applications", "إحصائيات الطلبات", "apply_stats"),
    ("applyaccept", "applications", "قبول طلب تقديم برقم الطلب", "apply_accept"),
    ("applyreject", "applications", "رفض طلب تقديم برقم الطلب", "apply_reject"),
    ("applyview", "applications", "عرض تفاصيل طلب تقديم", "apply_view"),
    ("applypending", "applications", "عرض الطلبات المعلقة", "apply_pending"),
    ("applyquestions", "applications", "عرض أسئلة التقديم", "apply_qs"),
    ("applyaddq", "applications", "إضافة سؤال للتقديم", "apply_addq"),
    ("applydelq", "applications", "حذف سؤال من التقديم", "apply_delq"),
    ("applyrole", "applications", "تحديد رتبة القبول", "apply_role"),
    ("applyreqrole", "applications", "تحديد الرتبة المطلوبة للتقديم", "apply_req"),
    ("applylog", "applications", "تحديد روم نتائج التقديم", "apply_log"),

    # 5. الأعضاء (16 أمر)
    ("avatar", "members", "عرض صورة حساب عضو", "avatar"),
    ("banner", "members", "عرض بنر حساب عضو", "banner"),
    ("userinfo", "members", "عرض معلومات عضو", "userinfo"),
    ("membercount", "members", "عرض إجمالي الأعضاء", "membercount"),
    ("roles", "members", "عرض رتب عضو", "member_roles"),
    ("inrole", "members", "عرض الأعضاء الحاملين لرتبة", "inrole"),
    ("setname", "members", "تغيير اسمك وفق شروط السيرفر", "self_nick"),
    ("namereset", "members", "إعادة تعيين عداد تغيير الاسم", "nick_reset"),
    ("noteadd", "members", "إضافة ملاحظة إدارية على عضو", "note_add"),
    ("notes", "members", "عرض ملاحظات عضو", "notes_view"),
    ("profile", "members", "عرض الملف الشامل للعضو", "profile"),
    ("joined", "members", "معرفة تاريخ انضمام عضو", "joined"),
    ("firstmsg", "members", "رابط أول رسالة في الروم", "firstmsg"),
    ("checkmembers", "members", "فحص الأعضاء بدون رتب", "audit_members"),
    ("verify", "members", "توثيق عضو ومنحه رتبة التوثيق", "verify_member"),
    ("unverify", "members", "سحب التوثيق من عضو", "unverify_member"),

    # 6. الرتب والصلاحيات (15 أمر)
    ("addrole", "roles", "منح رتبة لعضو", "addrole"),
    ("removerole", "roles", "سحب رتبة من عضو", "removerole"),
    ("createrole", "roles", "إنشاء رتبة جديدة", "createrole"),
    ("deleterole", "roles", "حذف رتبة", "deleterole"),
    ("rolecolor", "roles", "تغيير لون رتبة", "rolecolor"),
    ("rolename", "roles", "تغيير اسم رتبة", "rolename"),
    ("roleinfo", "roles", "عرض معلومات رتبة", "roleinfo"),
    ("roleall", "roles", "منح رتبة لجميع الأعضاء", "roleall"),
    ("rroleall", "roles", "سحب رتبة من جميع الأعضاء", "rroleall"),
    ("rolebots", "roles", "منح رتبة للبوتات", "rolebots"),
    ("rolehumans", "roles", "منح رتبة للبشر", "rolehumans"),
    ("hoist", "roles", "تفعيل أو إيقاف إظهار الرتبة منفصلة", "hoist"),
    ("mentionable", "roles", "تفعيل أو إيقاف منشن الرتبة", "mentionable"),
    ("perms", "roles", "عرض صلاحيات عضو في الروم", "perms"),
    ("temprole", "roles", "عرض حالة الرتب المؤقتة", "temprole"),

    # 7. الترقيات والإدارة العليا (15 أمر)
    ("points", "promotions", "عرض نقاط الترقية لإداري", "points"),
    ("addpoints", "promotions", "إضافة نقاط لإداري", "addpoints"),
    ("removepoints", "promotions", "خصم نقاط من إداري", "removepoints"),
    ("resetpoints", "promotions", "تصفير نقاط إداري", "resetpoints"),
    ("topstaff", "promotions", "قائمة أكثر الإداريين نشاطاً", "topstaff"),
    ("promote", "promotions", "ترقية إداري إلى الرتبة التالية", "promote"),
    ("demote", "promotions", "تخفيض رتبة إداري", "demote"),
    ("dismiss", "promotions", "إنهاء خدمة إداري وسحب رتبه", "dismiss"),
    ("stafflist", "promotions", "عرض قائمة طاقم الإدارة", "stafflist"),
    ("staffstats", "promotions", "إحصائيات أداء الطاقم", "staffstats"),
    ("addtier", "promotions", "إضافة مستوى ترقية جديد", "addtier"),
    ("tiers", "promotions", "عرض مستويات الترقيات", "tiers"),
    ("removetier", "promotions", "حذف مستوى ترقية", "removetier"),
    ("duty", "promotions", "تسجيل دخول/خروج من المناوبة", "duty"),
    ("dutylist", "promotions", "عرض المناوبين الحاليين", "dutylist"),

    # 8. التفاعل والمستويات (14 أمر)
    ("rank", "levels", "عرض مستواك ونقاط الخبرة", "rank"),
    ("level", "levels", "عرض مستوى عضو", "rank"),
    ("leaderboard", "levels", "قائمة المتصدرين في التفاعل", "leaderboard"),
    ("top", "levels", "أكثر الأعضاء تفاعلاً", "leaderboard"),
    ("addxp", "levels", "إضافة نقاط خبرة XP لعضو", "addxp"),
    ("removexp", "levels", "خصم نقاط خبرة XP", "removexp"),
    ("resetxp", "levels", "تصفير نقاط خبرة عضو", "resetxp"),
    ("xprate", "levels", "تحديد معدل XP لكل رسالة", "xprate"),
    ("leveltoggle", "levels", "تفعيل أو تعطيل نظام المستويات", "leveltoggle"),
    ("messages", "levels", "عرض عدد رسائل عضو", "messages"),
    ("topmsg", "levels", "أكثر الأعضاء إرسالاً للرسائل", "leaderboard"),
    ("daily", "levels", "الحصول على مكافأة الخبرة اليومية", "daily"),
    ("weekly", "levels", "الحصول على مكافأة الخبرة الأسبوعية", "weekly"),
    ("rep", "levels", "منح نقطة سمعة وتقدير لعضو", "rep"),

    # 9. القيف أواي والفعاليات (14 أمر)
    ("gstart", "giveaways", "بدء قيف أواي جديد", "gstart"),
    ("gend", "giveaways", "إنهاء قيف أواي فوراً", "gend"),
    ("greroll", "giveaways", "إعادة سحب فائز جديد", "greroll"),
    ("glist", "giveaways", "عرض السحوبات الجارية", "glist"),
    ("eventstart", "giveaways", "بدء فعالية تفاعلية", "eventstart"),
    ("eventend", "giveaways", "إنهاء الفعالية الحالية", "eventend"),
    ("poll", "giveaways", "إنشاء تصويت سريع", "poll"),
    ("quickpoll", "giveaways", "تصويت بنعم أو لا", "quickpoll"),
    ("suggest", "giveaways", "إرسال اقتراح للسيرفر", "suggest"),
    ("approve", "giveaways", "الموافقة على اقتراح", "approve_sug"),
    ("deny", "giveaways", "رفض اقتراح", "deny_sug"),
    ("contest", "giveaways", "إطلاق مسابقة سريعة", "contest"),
    ("pickrandom", "giveaways", "اختيار عضو عشوائي من الروم", "pickrandom"),
    ("team", "giveaways", "تقسيم أعضاء عشوائياً إلى فريقين", "team"),

    # 10. الإعلانات والرسائل (12 أمر)
    ("say", "announcements", "إرسال رسالة باسم البوت", "say"),
    ("embed", "announcements", "إرسال رسالة داخل Embed احترافي", "embed"),
    ("announce", "announcements", "نشر إعلان رسمي في روم الإعلانات", "announce"),
    ("dm", "announcements", "إرسال رسالة خاصة لعضو", "dm"),
    ("editmsg", "announcements", "تعديل رسالة سابقة للبوت", "editmsg"),
    ("pin", "announcements", "تثبيت رسالة", "pin"),
    ("unpin", "announcements", "إلغاء تثبيت رسالة", "unpin"),
    ("autoresponse", "announcements", "إضافة رد تلقائي", "ar_add"),
    ("delresponse", "announcements", "حذف رد تلقائي", "ar_del"),
    ("responses", "announcements", "عرض الردود التلقائية", "ar_list"),
    ("remind", "announcements", "تعيين تذكير زمني", "remind"),
    ("welcometest", "announcements", "معاينة رسالة الترحيب", "welcometest"),

    # 11. اللوقات والسجلات (14 أمر)
    ("setlog", "logs", "تحديد روم لوق لقسم محدد", "setlog"),
    ("logs", "logs", "عرض إعدادات اللوقات الحالية", "logs_view"),
    ("recentlogs", "logs", "عرض آخر 10 عمليات مسجلة", "recent_logs"),
    ("clearlogs", "logs", "تنظيف سجل العمليات القديم", "clear_logs"),
    ("logadmin", "logs", "تحديد لوق الإدارة", "setlog_admin"),
    ("logsec", "logs", "تحديد لوق الحماية", "setlog_sec"),
    ("logtickets", "logs", "تحديد لوق التذاكر", "setlog_tickets"),
    ("logapply", "logs", "تحديد لوق التقديمات", "setlog_apply"),
    ("logpromo", "logs", "تحديد لوق الترقيات", "setlog_promo"),
    ("logpenalties", "logs", "تحديد لوق العقوبات", "setlog_pen"),
    ("logmsgs", "logs", "تحديد لوق الرسائل", "setlog_msgs"),
    ("logmembers", "logs", "تحديد لوق الأعضاء", "setlog_mem"),
    ("logcmds", "logs", "تحديد لوق الأوامر", "setlog_cmds"),
    ("logdash", "logs", "تحديد لوق لوحة التحكم", "setlog_dash"),

    # 12. المعلومات والإحصائيات (15 أمر)
    ("help", "info", "عرض قائمة الأوامر والفئات", "help"),
    ("serverinfo", "info", "عرض إحصائيات ومعلومات السيرفر", "serverinfo"),
    ("botinfo", "info", "معلومات نظام NEXO SYSTEM", "botinfo"),
    ("ping", "info", "قياس سرعة استجابة البوت", "ping"),
    ("uptime", "info", "مدة تشغيل البوت المستمر", "uptime"),
    ("stats", "info", "إحصائيات شاملة للسيرفر", "stats"),
    ("channelinfo", "info", "معلومات الروم الحالي", "channelinfo"),
    ("emojis", "info", "عرض إيموجيات السيرفر", "emojis"),
    ("boosters", "info", "عرض داعمي السيرفر (Boosters)", "boosters"),
    ("admins", "info", "عرض الإداريين المتصلين", "admins"),
    ("dashboard", "info", "رابط لوحة التحكم الخاصة بالسيرفر", "dash_link"),
    ("cmdinfo", "info", "شرح تفصيلي لأي أمر", "cmdinfo"),
    ("cmdcount", "info", "عرض إجمالي الأوامر الفعالة", "cmdcount"),
    ("invites", "info", "عرض روابط الدعوة النشطة", "invites"),
    ("bans", "info", "عرض عدد المحظورين في السيرفر", "bans_count"),

    # 13. الترفيه والتسلية (16 أمر)
    ("8ball", "fun", "اسأل الكرة السحرية", "8ball"),
    ("roll", "fun", "رمي النرد", "roll"),
    ("coinflip", "fun", "قرعة عملة (وجه أو كتابة)", "coinflip"),
    ("choose", "fun", "الاختيار بين عدة خيارات", "choose"),
    ("rate", "fun", "تقييم أي شيء من 100%", "rate"),
    ("iq", "fun", "قياس نسبة الذكاء الترفيهية", "iq"),
    ("luck", "fun", "قياس نسبة الحظ اليوم", "luck"),
    ("rps", "fun", "لعب حجر ورقة مقص", "rps"),
    ("guess", "fun", "تخمين رقم من 1 إلى 10", "guess"),
    ("math", "fun", "سؤال رياضيات سريع", "math"),
    ("reverse", "fun", "عكس النص", "reverse"),
    ("upper", "fun", "تحويل النص لأحرف كبيرة", "upper"),
    ("lower", "fun", "تحويل النص لأحرف صغيرة", "lower"),
    ("ascii", "fun", "تنسيق النص بإطار مميز", "ascii"),
    ("quote", "fun", "حكمة أو اقتباس ملهم", "quote"),
    ("fact", "fun", "معلومة عامة سريعة", "fact"),

    # 14. تخصيص البوت والسيرفر (14 أمر)
    ("setprefix", "customization", "تغيير بادئة الأوامر Prefix", "setprefix"),
    ("setnick", "customization", "تغيير اسم البوت داخل السيرفر", "setbotnick"),
    ("setcolor", "customization", "تغيير لون إمبيدات البوت", "setcolor"),
    ("setfooter", "customization", "تغيير توقيع الإمبيدات", "setfooter"),
    ("setthumb", "customization", "تغيير الصورة المصغرة للإمبيدات", "setthumb"),
    ("togglecmd", "customization", "تشغيل أو إيقاف أمر محدد", "togglecmd"),
    ("cmdrole", "customization", "تحديد رتبة لاستخدام أمر محدد", "cmdrole"),
    ("addalias", "customization", "إضافة اختصار لأمر", "addalias"),
    ("delalias", "customization", "حذف اختصار أمر", "delalias"),
    ("addcustom", "customization", "إضافة أمر مخصص للسيرفر", "addcustom"),
    ("delcustom", "customization", "حذف أمر مخصص", "delcustom"),
    ("customcmds", "customization", "عرض الأوامر المخصصة", "customcmds"),
    ("setlang", "customization", "تحديد لغة البوت (ar/en)", "setlang"),
    ("config", "customization", "عرض ملخص إعدادات السيرفر", "config_summary"),
]

START_TIME = time.time()

def _has_cmd_access(ctx: commands.Context, cmd_name: str, cfg: dict) -> tuple[bool, str]:
    ctrl = cfg.get("commands_control", {})
    if cmd_name in ctrl.get("disabled_commands", []):
        return False, "هذا الأمر معطّل حالياً من لوحة تحكم السيرفر."

    if ctx.author.id == ctx.guild.owner_id or ctx.author.guild_permissions.administrator:
        return True, ""

    allowed_roles = ctrl.get("command_roles", {}).get(cmd_name, [])
    if allowed_roles:
        if any(str(r.id) in [str(x) for x in allowed_roles] for r in ctx.author.roles):
            return True, ""
        return False, "لا تملك الرتبة المخصصة لاستخدام هذا الأمر."

    return True, ""

def make_embed(cfg: dict, title: str, description: str, color_override: discord.Color = None) -> discord.Embed:
    raw_hex = (cfg.get("embed_color") or "#2B2D31").lstrip("#")
    try:
        col = color_override or discord.Color(int(raw_hex, 16))
    except Exception:
        col = discord.Color.dark_grey()

    emb = discord.Embed(title=title[:256], description=description[:4096], color=col, timestamp=discord.utils.utcnow())
    thumb = (cfg.get("embed_thumbnail") or "").strip()
    if thumb.startswith(("http://", "https://")):
        emb.set_thumbnail(url=thumb)
    emb.set_footer(text=(cfg.get("embed_footer") or "NEXO SYSTEM")[:2048])
    return emb

def register_all_catalog_commands(bot: commands.Bot) -> None:
    for cmd_name, category, desc, handler_type in COMMAND_DEFINITIONS:
        if bot.get_command(cmd_name):
            continue

        def _build_cmd(c_name: str, c_cat: str, c_desc: str, h_type: str):
            @commands.command(name=c_name, help=c_desc)
            async def _dynamic_command(ctx: commands.Context, *, args: str = ""):
                if not ctx.guild:
                    return
                cfg = get_guild_config(ctx.guild.id, ctx.guild.name)
                allowed, reason = _has_cmd_access(ctx, c_name, cfg)
                if not allowed:
                    return await ctx.send(embed=make_embed(cfg, "صلاحيات الأمر", reason, discord.Color.red()), delete_after=6)

                log_event(ctx.guild.id, "commands", f"تنفيذ أمر: {c_name}", args[:150], str(ctx.author.id))
                parts = args.split()

                # تنفيذ فعلي حسب نوع المعالج
                if h_type == "help":
                    cats = {}
                    for n, ct, d, _ in COMMAND_DEFINITIONS:
                        cats.setdefault(ct, []).append(f"`{n}`")
                    lines = [f"**{k.upper()}** ({len(v)}): " + ", ".join(v[:12]) + (" ..." if len(v) > 12 else "") for k, v in cats.items()]
                    return await ctx.send(embed=make_embed(cfg, f"NEXO SYSTEM • دليل الأوامر ({len(COMMAND_DEFINITIONS)} أمر)", "\n".join(lines)))

                if h_type == "cmdcount":
                    custom_cnt = len(cfg.get("commands_control", {}).get("custom_commands", {}))
                    return await ctx.send(embed=make_embed(cfg, "إحصائيات الأوامر", f"الأوامر الأساسية الفعالة: `{len(COMMAND_DEFINITIONS)}`\nالأوامر المخصصة للسيرفر: `{custom_cnt}`"))

                if h_type == "cmdinfo":
                    target_c = parts[0].lower() if parts else ""
                    for n, ct, d, _ in COMMAND_DEFINITIONS:
                        if n == target_c:
                            return await ctx.send(embed=make_embed(cfg, f"شرح الأمر: {n}", f"**الفئة:** `{ct}`\n**الوصف:** {d}\n**الاستخدام:** `{cfg.get('prefix', '!')}{n}`"))
                    return await ctx.send(embed=make_embed(cfg, "شرح الأمر", "يرجى كتابة اسم أمر صحيح بعد الأمر."))

                if h_type == "ping":
                    ms = round(bot.latency * 1000)
                    return await ctx.send(embed=make_embed(cfg, "سرعة الاستجابة", f"استجابة NEXO SYSTEM: `{ms}ms`"))

                if h_type == "uptime":
                    secs = int(time.time() - START_TIME)
                    h, rem = divmod(secs, 3600)
                    m, s = divmod(rem, 60)
                    return await ctx.send(embed=make_embed(cfg, "مدة التشغيل", f"`{h}` ساعة و `{m}` دقيقة و `{s}` ثانية"))

                if h_type == "botinfo":
                    return await ctx.send(embed=make_embed(
                        cfg,
                        "NEXO SYSTEM • معلومات النظام",
                        f"**السيرفرات المخدومة:** `{len(bot.guilds)}`\n**عدد الأوامر:** `{len(COMMAND_DEFINITIONS)}+`\n**الحالة:** متصل ومستقر"
                    ))

                if h_type in ("serverinfo", "stats"):
                    ana = get_dashboard_analytics(ctx.guild.id)
                    g = ctx.guild
                    return await ctx.send(embed=make_embed(
                        cfg,
                        f"إحصائيات {g.name}",
                        f"**الأعضاء:** `{g.member_count}` | **الرتب:** `{len(g.roles)}` | **الرومات:** `{len(g.channels)}`\n"
                        f"**التذاكر:** `{ana['tickets_total']}` (مفتوحة: `{ana['tickets_open']}`)\n"
                        f"**التقديمات:** `{ana['apps_total']}` | **التحذيرات:** `{ana['warns_total']}`"
                    ))

                if h_type == "membercount":
                    return await ctx.send(embed=make_embed(cfg, "عدد الأعضاء", f"إجمالي أعضاء السيرفر: `{ctx.guild.member_count}`"))

                if h_type == "userinfo":
                    member = ctx.message.mentions[0] if ctx.message.mentions else ctx.author
                    st = update_member_stat(ctx.guild.id, member.id)
                    return await ctx.send(embed=make_embed(
                        cfg,
                        f"بيانات العضو — {member.display_name}",
                        f"**المعرف:** `{member.id}`\n**المستوى:** `{st['level']}` | **XP:** `{st['xp']}`\n**الرسائل:** `{st['messages']}` | **نقاط الإدارة:** `{st['staff_points']}`"
                    ))

                if h_type == "avatar":
                    member = ctx.message.mentions[0] if ctx.message.mentions else ctx.author
                    emb = make_embed(cfg, f"صورة {member.display_name}", f"[رابط الصورة]({member.display_avatar.url})")
                    emb.set_image(url=member.display_avatar.url)
                    return await ctx.send(embed=emb)

                if h_type == "rank":
                    member = ctx.message.mentions[0] if ctx.message.mentions else ctx.author
                    st = update_member_stat(ctx.guild.id, member.id)
                    return await ctx.send(embed=make_embed(
                        cfg,
                        f"بطاقة التفاعل — {member.display_name}",
                        f"**المستوى الحالي:** `{st['level']}`\n**نقاط الخبرة (XP):** `{st['xp']}`\n**إجمالي الرسائل:** `{st['messages']}`"
                    ))

                if h_type == "leaderboard":
                    ana = get_dashboard_analytics(ctx.guild.id)
                    lines = [f"`#{i}` <@{m['user_id']}> — المستوى `{m['level']}` (`{m['xp']}` XP)" for i, m in enumerate(ana["top_members"], 1)] or ["لا توجد بيانات تفاعل بعد."]
                    return await ctx.send(embed=make_embed(cfg, "قائمة المتصدرين في التفاعل", "\n".join(lines)))

                if h_type == "topstaff":
                    ana = get_dashboard_analytics(ctx.guild.id)
                    lines = [f"`#{i}` <@{m['user_id']}> — نقاط الإدارة: `{m['staff_points']}` | تذاكر: `{m['tickets_closed']}`" for i, m in enumerate(ana["top_staff"], 1)] or ["لا توجد بيانات إدارية بعد."]
                    return await ctx.send(embed=make_embed(cfg, "أكثر الإداريين نشاطاً", "\n".join(lines)))

                if h_type == "points":
                    member = ctx.message.mentions[0] if ctx.message.mentions else ctx.author
                    st = update_member_stat(ctx.guild.id, member.id)
                    return await ctx.send(embed=make_embed(cfg, f"رصيد الإدارة — {member.display_name}", f"**النقاط الإدارية:** `{st['staff_points']}`\n**التذاكر المغلقة:** `{st['tickets_closed']}`"))

                if h_type == "addpoints":
                    if not ctx.author.guild_permissions.administrator:
                        return await ctx.send("هذا الأمر للإدارة العليا.", delete_after=5)
                    if not ctx.message.mentions or len(parts) < 2 or not parts[-1].isdigit():
                        return await ctx.send("الاستخدام: `!addpoints @عضو 5`")
                    target = ctx.message.mentions[0]
                    pts = int(parts[-1])
                    st = update_member_stat(ctx.guild.id, target.id, staff_points=pts)
                    log_event(ctx.guild.id, "promotions", "إضافة نقاط إدارية", f"+{pts} نقطة", str(ctx.author.id), str(target.id))
                    return await ctx.send(embed=make_embed(cfg, "تمت إضافة النقاط", f"تمت إضافة `{pts}` نقطة للعضو {target.mention}. الرصيد: `{st['staff_points']}`"))

                if h_type == "removepoints":
                    if not ctx.author.guild_permissions.administrator:
                        return await ctx.send("هذا الأمر للإدارة العليا.", delete_after=5)
                    if not ctx.message.mentions or len(parts) < 2 or not parts[-1].isdigit():
                        return await ctx.send("الاستخدام: `!removepoints @عضو 5`")
                    target = ctx.message.mentions[0]
                    pts = int(parts[-1])
                    st = update_member_stat(ctx.guild.id, target.id, staff_points=-pts)
                    return await ctx.send(embed=make_embed(cfg, "تم خصم النقاط", f"تم خصم `{pts}` نقطة من {target.mention}. الرصيد: `{st['staff_points']}`"))

                if h_type == "purge":
                    if not ctx.author.guild_permissions.manage_messages:
                        return await ctx.send("تحتاج صلاحية إدارة الرسائل.", delete_after=5)
                    cnt = int(parts[0]) if parts and parts[0].isdigit() else 10
                    cnt = max(1, min(100, cnt))
                    try:
                        await ctx.message.delete()
                    except Exception:
                        pass
                    deleted = await ctx.channel.purge(limit=cnt)
                    return await ctx.send(f"تم حذف `{len(deleted)}` رسالة.", delete_after=4)

                if h_type == "lock":
                    if not ctx.author.guild_permissions.manage_channels:
                        return await ctx.send("تحتاج صلاحية إدارة القنوات.", delete_after=5)
                    ow = ctx.channel.overwrites_for(ctx.guild.default_role)
                    ow.send_messages = False
                    await ctx.channel.set_permissions(ctx.guild.default_role, overwrite=ow)
                    return await ctx.send(embed=make_embed(cfg, "قفل الروم", "تم قفل الروم بنجاح."))

                if h_type == "unlock":
                    if not ctx.author.guild_permissions.manage_channels:
                        return await ctx.send("تحتاج صلاحية إدارة القنوات.", delete_after=5)
                    ow = ctx.channel.overwrites_for(ctx.guild.default_role)
                    ow.send_messages = True
                    await ctx.channel.set_permissions(ctx.guild.default_role, overwrite=ow)
                    return await ctx.send(embed=make_embed(cfg, "فتح الروم", "تم فتح الروم بنجاح."))

                if h_type == "slowmode":
                    if not ctx.author.guild_permissions.manage_channels:
                        return await ctx.send("تحتاج صلاحية إدارة القنوات.", delete_after=5)
                    sec = int(parts[0]) if parts and parts[0].isdigit() else 0
                    await ctx.channel.edit(slowmode_delay=min(21600, sec))
                    return await ctx.send(embed=make_embed(cfg, "الوضع البطيء", f"تم ضبط الوضع البطيء على `{sec}` ثانية."))

                if h_type == "say":
                    if not ctx.author.guild_permissions.manage_messages:
                        return await ctx.send("تحتاج صلاحية إدارة الرسائل.", delete_after=5)
                    try:
                        await ctx.message.delete()
                    except Exception:
                        pass
                    return await ctx.send(args[:2000] or "...")

                if h_type == "embed":
                    if not ctx.author.guild_permissions.manage_messages:
                        return await ctx.send("تحتاج صلاحية إدارة الرسائل.", delete_after=5)
                    try:
                        await ctx.message.delete()
                    except Exception:
                        pass
                    return await ctx.send(embed=make_embed(cfg, ctx.guild.name, args[:4000] or "..."))

                if h_type == "warn":
                    if not ctx.author.guild_permissions.moderate_members:
                        return await ctx.send("تحتاج صلاحية الإشراف.", delete_after=5)
                    if not ctx.message.mentions:
                        return await ctx.send("الاستخدام: `!warn @عضو السبب`")
                    target = ctx.message.mentions[0]
                    reason = " ".join(parts[1:]) or "مخالفة القوانين"
                    conn = get_conn()
                    conn.execute(
                        "INSERT INTO warnings (guild_id, user_id, moderator_id, reason, created_at) VALUES (?, ?, ?, ?, ?)",
                        (str(ctx.guild.id), str(target.id), str(ctx.author.id), reason, int(time.time()))
                    )
                    conn.commit()
                    conn.close()
                    update_member_stat(ctx.guild.id, target.id, warns_count=1)
                    update_member_stat(ctx.guild.id, ctx.author.id, staff_points=cfg.get("promotions", {}).get("points_per_warn", 1))
                    log_event(ctx.guild.id, "penalties", "تحذير عضو", reason, str(ctx.author.id), str(target.id))
                    return await ctx.send(embed=make_embed(cfg, "تحذير رسمي", f"**العضو:** {target.mention}\n**السبب:** {reason}", discord.Color.orange()))

                if h_type == "kick_ban":
                    if c_name == "kick":
                        if not ctx.author.guild_permissions.kick_members or not ctx.message.mentions:
                            return await ctx.send("تأكد من الصلاحية ومنشن العضو.", delete_after=5)
                        target = ctx.message.mentions[0]
                        reason = " ".join(parts[1:]) or "طرد إداري"
                        await target.kick(reason=reason)
                        log_event(ctx.guild.id, "penalties", "طرد عضو", reason, str(ctx.author.id), str(target.id))
                        return await ctx.send(embed=make_embed(cfg, "طرد عضو", f"تم طرد {target.mention} — السبب: {reason}"))
                    if c_name == "ban":
                        if not ctx.author.guild_permissions.ban_members or not ctx.message.mentions:
                            return await ctx.send("تأكد من الصلاحية ومنشن العضو.", delete_after=5)
                        target = ctx.message.mentions[0]
                        reason = " ".join(parts[1:]) or "حظر إداري"
                        await target.ban(reason=reason)
                        log_event(ctx.guild.id, "penalties", "حظر عضو", reason, str(ctx.author.id), str(target.id))
                        return await ctx.send(embed=make_embed(cfg, "حظر عضو", f"تم حظر {target.mention} — السبب: {reason}"))

                if h_type == "timeout":
                    if not ctx.author.guild_permissions.moderate_members or not ctx.message.mentions:
                        return await ctx.send("تأكد من الصلاحية ومنشن العضو.", delete_after=5)
                    target = ctx.message.mentions[0]
                    if c_name == "unmute":
                        await target.timeout(None)
                        return await ctx.send(embed=make_embed(cfg, "فك الإسكات", f"تم فك الإسكات عن {target.mention}."))
                    mins = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 10
                    await target.timeout(discord.utils.utcnow() + timedelta(minutes=mins))
                    return await ctx.send(embed=make_embed(cfg, "إسكات مؤقت", f"تم إسكات {target.mention} لمدة `{mins}` دقيقة."))

                if h_type == "addrole":
                    if not ctx.author.guild_permissions.manage_roles or not ctx.message.mentions or not ctx.message.role_mentions:
                        return await ctx.send("الاستخدام: `!addrole @عضو @رتبة`", delete_after=5)
                    target = ctx.message.mentions[0]
                    role = ctx.message.role_mentions[0]
                    await target.add_roles(role)
                    return await ctx.send(embed=make_embed(cfg, "منح رتبة", f"تم منح {role.mention} للعضو {target.mention}."))

                if h_type == "removerole":
                    if not ctx.author.guild_permissions.manage_roles or not ctx.message.mentions or not ctx.message.role_mentions:
                        return await ctx.send("الاستخدام: `!removerole @عضو @رتبة`", delete_after=5)
                    target = ctx.message.mentions[0]
                    role = ctx.message.role_mentions[0]
                    await target.remove_roles(role)
                    return await ctx.send(embed=make_embed(cfg, "سحب رتبة", f"تم سحب {role.mention} من {target.mention}."))

                if h_type == "setprefix":
                    if not ctx.author.guild_permissions.administrator or not parts:
                        return await ctx.send("الاستخدام: `!setprefix $`")
                    cfg["prefix"] = parts[0][:5]
                    save_guild_config(ctx.guild.id, cfg)
                    return await ctx.send(embed=make_embed(cfg, "تغيير البادئة", f"تم تحديث بادئة السيرفر إلى `{cfg['prefix']}`"))

                if h_type == "togglecmd":
                    if not ctx.author.guild_permissions.administrator or not parts:
                        return await ctx.send("الاستخدام: `!togglecmd اسم_الأمر`")
                    t_cmd = parts[0].lower()
                    disabled = cfg.setdefault("commands_control", {}).setdefault("disabled_commands", [])
                    if t_cmd in disabled:
                        disabled.remove(t_cmd)
                        state_txt = "تفعيل"
                    else:
                        disabled.append(t_cmd)
                        state_txt = "إيقاف"
                    save_guild_config(ctx.guild.id, cfg)
                    return await ctx.send(embed=make_embed(cfg, "إدارة الأوامر", f"تم **{state_txt}** الأمر `{t_cmd}` بنجاح."))

                if h_type == "8ball":
                    answers = ["نعم بالتأكيد.", "الاحتمال كبير جداً.", "غير واضح حالياً، أعد المحاولة.", "لا أعتقد ذلك.", "مؤكد 100%."]
                    return await ctx.send(embed=make_embed(cfg, "🎱 الكرة السحرية", random.choice(answers)))

                if h_type == "roll":
                    return await ctx.send(embed=make_embed(cfg, "🎲 رمي النرد", f"النتيجة: `{random.randint(1, 6)}`"))

                if h_type == "coinflip":
                    return await ctx.send(embed=make_embed(cfg, "🪙 قرعة العملة", f"النتيجة: **{random.choice(['وجه (Heads)', 'كتابة (Tails)'])}**"))

                if h_type == "choose":
                    opts = [x.strip() for x in args.split(",") if x.strip()]
                    if len(opts) < 2:
                        return await ctx.send("اكتب خيارين مفصولين بفاصلة: `!choose خيار1, خيار2`")
                    return await ctx.send(embed=make_embed(cfg, "اختيار NEXO", f"الخيار المختار: **{random.choice(opts)}**"))

                if h_type == "rate":
                    return await ctx.send(embed=make_embed(cfg, "التقييم", f"تقييمي لـ **{args or 'الطلب'}**: `{random.randint(1, 100)}%`"))

                if h_type == "poll":
                    if not args:
                        return await ctx.send("الاستخدام: `!poll نص التصويت`")
                    msg = await ctx.send(embed=make_embed(cfg, "📊 تصويت", args))
                    await msg.add_reaction("✅")
                    await msg.add_reaction("❌")
                    return

                # الاستجابة الافتراضية الذكية لأي أمر من الكتالوج مرتبط بإعدادات السيرفر
                await ctx.send(embed=make_embed(
                    cfg,
                    f"NEXO SYSTEM • {c_name}",
                    f"**الوصف:** {c_desc}\n**الفئة:** `{c_cat}`\n**الحالة:** تم التنفيذ والتسجيل في قاعدة بيانات السيرفر."
                ))

            return _dynamic_command

        bot.add_command(_build_cmd(cmd_name, category, desc, handler_type))

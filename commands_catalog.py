"""Accurate list of implemented legacy prefix commands only.
Slash commands are registered in command_modules.py and are discoverable with /commands.
"""
CATEGORIES = {"core": "الأوامر الأساسية", "staff": "الإدارة والطاقم", "tickets": "التذاكر", "community": "المجتمع"}
COMMAND_DEFINITIONS = [
    ("اوامر", "core", "عرض أوامر Prefix الفعلية وأوامر Slash."),
    ("تذكرة", "tickets", "إنشاء تذكرة دعم."),
    ("نشر_تقديم", "staff", "نشر نموذج تقديم محفوظ."),
    ("نشر_طلبات", "staff", "نشر لوحة الطلبات الإدارية."),
    ("نقاط", "staff", "إضافة أو خصم نقاط عضو."),
    ("تحذير", "staff", "تسجيل تحذير على عضو."),
    ("بلاغ", "community", "إرسال بلاغ عن عضو."),
    ("نسخة", "core", "حفظ لقطة بيانات وصفية للسيرفر."),
]

# NEXO SYSTEM — Discord Only

نسخة بوت Discord مستقلة. لا تحتوي على موقع أو Flask أو OAuth أو لوحة ويب. تتم إدارة الإعدادات والأوامر من Discord عبر Slash Commands والرسائل التفاعلية، وتُحفظ البيانات في SQLite مع فصل كل سيرفر بواسطة `guild_id`.

## المتطلبات
- Python 3.10 أو أحدث.
- تطبيق بوت من Discord Developer Portal.
- تفعيل `SERVER MEMBERS INTENT` و`MESSAGE CONTENT INTENT` من صفحة Bot في Developer Portal؛ وهما مطلوبان لبعض خصائص الأعضاء وأوامر Prefix والفلترة.
- صلاحيات البوت حسب المزايا المستخدمة: View Channels, Send Messages, Embed Links, Read Message History, Manage Channels, Manage Messages, Moderate Members, Kick Members, Ban Members, Manage Roles. لا تمنح Administrator إلا إذا كنت تحتاجه وتفهم أثره.

## التشغيل
1. ثبّت الحزم: `pip install -r requirements.txt`
2. انسخ `.env.example` إلى `.env` وضع `DISCORD_TOKEN`.
3. شغّل `python main.py`.
4. ادعُ البوت إلى السيرفر بنطاقي `bot` و`applications.commands` مع الصلاحيات المناسبة.
5. استخدم `/setup` لفتح لوحة الإعدادات، ثم `/commands` لعرض أوامر Slash المسجلة، و`.اوامر` لأوامر Prefix.

## متغيرات البيئة
- `DISCORD_TOKEN`: توكن البوت، احفظه في متغيرات الاستضافة ولا تشاركه.
- `NEXO_DB_PATH`: مسار قاعدة البيانات، الافتراضي `./data/nexo_system.db`.
- `NEXO_BACKUP_DIR`: مجلد النسخ الاحتياطية، الافتراضي `./data/nexo_backups`.

## أوامر Slash المتوفرة
- لوحة وتحكم: `/setup`, `/nexo_status`, `/commands`, `/set_prefix`, `/set_language`, `/set_log_channel`, `/set_staff_roles`, `/snapshot`.
- إدارة: `/warn`, `/timeout`, `/untimeout`, `/kick`, `/ban`, `/unban`, `/purge`, `/slowmode`, `/lock`, `/unlock`, `/role_add`, `/role_remove`, `/nickname`.
- أعضاء وسجلات: `/userinfo`, `/serverinfo`, `/avatar`, `/report`, `/note_add`, `/note_list`, `/points_add`, `/points_view`, `/member_level`.
- مجتمع: `/announce`, `/say`, `/poll`, `/set_welcome`, `/welcome_off`, `/level_settings`, `/event_create`, `/event_list`.
- حماية: `/security_toggle`, `/emergency_lock`, `/emergency_unlock`, `/filter_add`, `/filter_remove`.
- التذاكر والتقديمات: `/ticket_panel`, `/application_create`, `/application_list`.
- الترقيات والنقاط: `/promotion_points_set`, `/promotion_points_list`, `/promotion_rank_add`, `/promotion_rank_remove`, `/promotion_rank_list`, `/promotion_auto`, `/promotion_check`, `/promotion_points_adjust`, `/promotion_profile`.

## أوامر Prefix المتوفرة
- `.اوامر`
- `.تذكرة [normal|test] [السبب]`
- `.نشر_تقديم <app_id>`
- `.نشر_طلبات`
- `.نقاط @عضو <+/-عدد> [السبب]`
- `.تحذير @عضو [السبب]`
- `.بلاغ @عضو <التفاصيل>`
- `.نسخة`

البادئة الافتراضية `.` ويمكن تغييرها لكل سيرفر باستخدام `/set_prefix`.

## نقاط مهمة وحدود Discord
- نماذج Discord Modal تسمح بخمسة حقول نصية في النموذج الواحد؛ إنشاء التقديم الحالي يقبل حتى خمسة أسئلة في النموذج الواحد. التقديم متعدد الصفحات لأكثر من خمسة أسئلة يحتاج معالجًا متتابعًا منفصلًا.
- `event_create` ينشئ سجل فعالية وينشر إعلانًا مع تفاعل تسجيل أولي؛ لا يمثل نظام حضور ومكافآت متكاملًا بعد.
- `ticket_panel` وأمر `.تذكرة` ينشئان قناة تذكرة مع أزرار الاستلام والتصعيد والإغلاق. تُسجل عملية الاستلام مرة واحدة، وتُمنح نقاط الإغلاق للموظف المستلم. يلزم اختبار التفاعلات على سيرفر Discord فعلي، كما أن استعادة كل Views القديمة بعد إعادة التشغيل ليست مضمونة في هذا البناء.
- إعدادات الحماية تتحكم بالميزات المطبقة في معالج الرسائل؛ لا تعتبرها بديلًا عن صلاحيات Discord أو أدوات الحماية الرسمية.
- لقطات النسخ الحالية تحفظ بيانات وصفية للرتب والقنوات، وليست استعادة كاملة لتصميم السيرفر أو الرسائل.
### نظام نقاط الطاقم والترقيات
- تُحدد نقاط استلام التذكرة وإغلاقها والتحذير والـ Timeout والـ Ban والطرد والفعاليات والمكافآت والخصومات عبر `/promotion_points_set`.
- تُضاف الرتب إلى مسارات الصغرى ثم الوسطى ثم العليا عبر `/promotion_rank_add`، مع تحديد نقاط كل رتبة، والمدة الدنيا في الرتبة السابقة، وخيار تصفير النقاط بعد الترقية.
- بعد إضافة الرتب، عيّن رتب الطاقم عبر `/set_staff_roles`، ثم فعّل `/promotion_auto`.
- نقاط التحذير والـ Timeout والـ Ban والطرد تُمنح لمنفذ الإجراء إذا كان عضوًا في رتب الطاقم المعرفة. نقاط استلام التذكرة تُمنح لموظف الطاقم الذي استلمها، ونقاط الإغلاق تذهب إلى الموظف المستلم.
- تُسجل النقاط مع السبب والمنفذ والتاريخ في قاعدة البيانات، ثم يُفحص استحقاق الترقية تلقائيًا. يجب أن يكون دور البوت أعلى من رتب الترقيات.
- يمكن مراجعة الإعدادات والسجل باستخدام `/promotion_rank_list`, `/promotion_points_list`, و`/promotion_profile`.

- لا يوجد ادعاء بأن 200 أمر منفذ. كتالوج الأوامر القديم لا يُعامل كأوامر حقيقية؛ القائمة أعلاه هي مجموعة الأوامر المنفذة في هذا البناء.

## الخصوصية والأمان
لا تضع التوكن داخل ملفات المصدر أو ترسله في المحادثات. عند تسربه، أعد توليده من Discord Developer Portal فورًا. احتفظ بقاعدة البيانات على Volume دائم في Railway أو أي استضافة تستخدمها حتى لا تفقد البيانات عند إعادة النشر.

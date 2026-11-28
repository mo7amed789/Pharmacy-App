## v6.39: شعار التطبيق (Brand mark)

العلامة التجارية `pharmacy-logo-P-transparent.png` (حرف P ثلاثي الأبعاد بلون
تركوازي على خلفية شفافة) صارت شعار التطبيق في كل مكان.

### الملفات
- `assets/pharmacy-logo-P-transparent.png`: الأصل (933×1127، خلفية شفافة).
- `assets/app-icon.png` (512), `assets/app-icon-256.png`: نسخ مربّعة شفافة (تُقصّ على الرسم فقط).
- `assets/app.ico`: أيقونة ويندوز بسبعة أحجام (16, 24, 32, 48, 64, 128, 256) بصيغة PNG-compressed ICO.
- `icon-192.png`, `icon-512.png`: أيقونات PWA (الشعار على مربّع تركوازي داكن بحواف مستديرة) — تُستخدم في شاشة الموبايل الرئيسية وفي `/favicon.ico`.
- `tools/make_app_icons.py`: يولّد الملفات الثلاثة من اللوجو الأصلي (يقصّ الفراغ الأبيض حول الرسم ويضع هوامش متساوية). أعد تشغيله بعد أي تغيير في اللوجو:
  `.venv\Scripts\python.exe tools\make_app_icons.py`

### الربط في الكود
- `ui_theme.app_icon()` / `ui_theme.app_icon_path()`: تحميل الأيقونة مرة واحدة مع رجوع آمن (لا يرفع استثناء إن غاب الملف).
- `main.py`: `qapp.setWindowIcon(...)` بعد إنشاء `QApplication` — فتشمل الأيقونة كل النوافذ والحوارات، ونافذة سطح المكتب/شريط المهام.
- `ui_login.py`: أيقونة نافذة الدخول (أول نافذة تظهر).
- `PharmacyEnterprise.spec`: `icon='assets/app.ico'` وحزمة `assets` داخل الملف التنفيذي.

### اختصار سطح المكتب
`C:\Users\mohamed\Desktop\Pharmacy Enterprise.lnk` يشير إلى `pythonw.exe availability_launcher.py`
في مجلد المشروع مع أيقونة `assets/app.ico`. حذف هذا الاختصار لا يؤثر على التطبيق.

### الويب (خادم الموبايل)
`/favicon.ico` كان يردّ 204 فارغ؛ صار يقدّم `icon-192.png` (نفس أيقونة PWA)، مع الرجوع إلى 204 إن غاب الملف.

تم التحقق: `QIcon('assets/app.ico')` يقرأ الأحجام السبعة، و`System.Drawing.Icon`
في ويندوز يحمّل الأيقونة 32×32، والأيقونة تظهر على نافذة الدخول والنافذة الرئيسية،
والخادم يردّ `/favicon.ico` بـ 200 `image/png` (17,276 بايت) و`/icon-512.png` بـ 200.

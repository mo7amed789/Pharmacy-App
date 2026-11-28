## v6.39: شعار التطبيق (Brand mark)

العلامة التجارية من `Desktop\logo-mark-white.png` (حرف P ثلاثي الأبعاد بلون
تركوازي وهلال ذهبي) صارت شعار التطبيق.

### الملفات
- `assets/logo-mark-white.png`, `assets/logo-mark-dark.png`: الأصل (1200×1200).
- `assets/app-icon.png` (512), `assets/app-icon-256.png`: نسخ مربّعة بخلفية شفافة.
- `assets/app.ico`: أيقونة ويندوز بسبعة أحجام (16, 24, 32, 48, 64, 128, 256) بصيغة PNG-compressed ICO.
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

تم التحقق: `QIcon('assets/app.ico')` يقرأ الأحجام السبعة، و`System.Drawing.Icon`
في ويندوز يحمّل الأيقونة 32×32، والأيقونة تظهر على نافذة الدخول والنافذة الرئيسية.

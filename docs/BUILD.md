# بناء نسخة التوزيع (EXE + مثبّت)

البرنامج يُوزَّع كحزمة **مستقلة تماماً**: داخلها Python 3.11 و Qt/PySide6 وكل
المكتبات، فلا يحتاج جهاز العميل إلى تثبيت Python أو أي حزمة.

## 1) بناء الحزمة

```bat
.venv\Scripts\python.exe -m pip install pyinstaller
.venv\Scripts\python.exe -m PyInstaller packaging\PharmacyEnterprise.spec --noconfirm --distpath dist --workpath build\pyinstaller
```

الناتج: `dist\PharmacyEnterprise\` (فيه `PharmacyEnterprise.exe`).

- **onedir** لا onefile: البرنامج يكتب `pharmacy.db` و`backups\` و`receipts\` بجوار
  الملف التنفيذي، وonefile كان سيفك ضغط 300 ميجابايت من Qt في كل تشغيل.
- لا تُضمَّن `supabase_config.json` ولا `remote_monitor.json` (بيانات دخول حقيقية
  خاصة بكل جهاز)، ولا `pharmacy.db` المطوّر: التثبيت الجديد ينشئ قاعدة فارغة.
- الأيقونة `assets\app.ico`، والبيانات (mobile.html, sw.js, manifest.json,
  zxing.min.js, icon-192/512.png, owner_monitor.html, assets\) تُحزَّم مع البرنامج.

## 2) بناء المثبّت

```bat
"C:\Program Files (x86)\Inno Setup 6\ISCC.exe" packaging\installer\pharmacy_enterprise.iss
```

الناتج: `dist\installers\PharmacyEnterprise-Setup-<version>.exe`.

- تثبيت **لكل مستخدم** في `%LOCALAPPDATA%\Pharmacy Enterprise` بدون صلاحيات مدير،
  لأن قاعدة البيانات يجب أن تكون قابلة للكتابة.
- اختصارات: قائمة ابدأ + سطح المكتب (اختياري) + «التشغيل مع Windows» (اختياري).
- **إلغاء التثبيت لا يحذف** قاعدة البيانات ولا النسخ الاحتياطية ولا الفواتير؛
  يحذف ملفات البرنامج فقط.

## 3) التحقق بعد البناء

1. شغّل `dist\PharmacyEnterprise\PharmacyEnterprise.exe` → يجب أن يُنشئ
   `pharmacy.db` ويظهر `app start: database ok` في `startup.log`.
2. ثبّت الملف `Setup.exe` بصمت في مجلد تجريبي:

```bat
PharmacyEnterprise-Setup-6.40.exe /SILENT /DIR="%TEMP%\pe_test" /LOG="%TEMP%\pe.log"
```

3. أول تشغيل بيعمل الحسابات بكلمات سر عشوائية — مفيش admin123 ولا cashier123. رسالة «كلمات السر الأولى» بتعرض admin و cashier وأزرار نسخ، ومبتتقفلش غير لما تأكد إنك كتبتهم. أول دخول بيطلب تغيير كلمة المرور.
   ضاعت كلمة سر المدير؟ `python reset_admin_password.py` جانب البرنامج: بياخد نسخة احتياطية، بيدي المدير كلمة سر جديدة، وكل حسابات الموظفين والورديات والفواتير زي ما هي، وأول دخول بيطلب تغييرها.
   لو الحسابات نفسها بايظة (مش كلمة السر بس): `python reset_admin.py` — إعادة ضبط كاملة في معاملة واحدة، بتمسح كل حسابات الموظفين وتعمل admin و cashier جداد. جرّب الدخول، وبعدها ألغِ التثبيت.

## حدود معروفة

- الملفات غير موقّعة بشهادة Code Signing، فيظهر تحذير SmartScreen عند أول تشغيل.
- الطباعة الحرارية تحتاج تعريف الطابعة على الجهاز (البرنامج لا يثبّت تعريفات).
- الموبايل/الويب يعمل على نفس شبكة الجهاز ويتطلب سماح جدار الحماية للمنفذ.

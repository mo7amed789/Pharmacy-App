## v6.40: ملخّص التنبؤ أوضح

البطاقات الأربع الأولى… ملخّص التنبؤ صار جدولاً: عنوان عربي يمين وقيمة يسار، كل دواء على سطر مستقل بعدّاده. [التفاصيل](docs/changelog/README_AR_V6.40.md).

## v6.39: شعار التطبيق

الشعار (`assets/app.ico`) صار أيقونة النوافذ وشريط المهام، مع اختصار على سطح المكتب. لتوليد الأيقونة من صورة الشعار: `.venv\Scripts\python.exe tools\make_app_icons.py`. [التفاصيل](docs/changelog/README_AR_V6.39.md).

## v6.38: إصلاح تخطيط RTL

شاشة الدخول أوسع وبلا سطر الإصدار والقيمة تُكتب من اليسار، أعمدة جدول البحث بحد أدنى للعرض مع تمرير أفقي بدل القص، البطاقات: العنوان يمين والرقم يسار، والإشعار في منتصف أعلى النافذة. [التفاصيل](docs/changelog/README_AR_V6.38.md).

## v6.37: السعر كامل داخل الجداول

العملة انتقلت إلى عنوان العمود والخلية تحمل الرقم كاملاً، والأعمدة الرقمية لا تُضغط تحت حاجة محتواها، وأي قيمة طويلة تظهر كاملة في tooltip. [التفاصيل](docs/changelog/README_AR_V6.37.md).

## v6.36: بحث فوري وتنظيف جدول التنبؤ

فهرس البحث (٥٥ ألف صنف) يُبنى في الخلفية بدل خيط الواجهة، والبحث صار ٣–٣٥ مللي بدل ٦٠–١٦٧٠، وحُذفت ١٣٩٤٢ صفاً ميتاً من `forecast_cache` بعد نسخة احتياطية. [التفاصيل](docs/changelog/README_AR_V6.36.md).

## v6.35: إصلاح التهنيج

توقّف دوران ودجات مؤقّت الـ٣ ثوانٍ، وحُذفت ١٠ آلاف كتابة قاعدة بيانات بلا قارئ (كانت تحجز قفل الكتابة أمام الواجهة)، وخُفّف البناء المسبق للتبويبات. أُضيف مراقب يكتب حالة الخيط في startup.log عند أي تجمّد. [التفاصيل](docs/changelog/README_AR_V6.35.md).

## v6.34: رسالة واحدة عند تبديل المظهر

لم يبقَ إشعار مكرر بعد تبديل المظهر أو تطبيق التخصيص، ولم يتغيّر شكل الشريط ولا مضمون الرسالة. [التفاصيل](docs/changelog/README_AR_V6.34.md).

## v6.33: تبديل المظهر أسرع خمس مرات

تنسيق واحد كسول بدل اثنين، وتنسيق الصفحة المعروضة بدل النافذة كلها، ولا إعادة بناء لجداول غير مرئية. التبديل: ٢.٥ ثانية ← ٠.٥ ثانية. [التفاصيل](docs/changelog/README_AR_V6.33.md).

## v6.32: قائمة النواقص تغطي الكتالوج كله

حُذف حد الـ ١٠٠٠٠ صنف من `low_stock()`، فبطاقة النواقص ونافذة القائمة تعرضان الرقم الحقيقي (٥٥٣٩٥ بدل ٩٩٨٨) بدون بطء، وصفحة مراقبة المالك صارت dir="rtl". [التفاصيل](docs/changelog/README_AR_V6.32.md).

## v6.31: تنقل أسرع بين التبويبات

التبويبات تُبنى بعد أول رسم، والتنبؤ الذكي يُحسب في الخيط الخلفي، والحركة تُلغى عند التنقل السريع (متوسط النقلة ١٨٩ ← ٢٧ مللي). لا تغيير في البيانات أو الصلاحيات. [التفاصيل](docs/changelog/README_AR_V6.31.md).

## v6.30: مصادر الكتالوج وترخيصه

إظهار المصدر وترخيص ODbL 1.0 في إعدادات المزامنة وبحث الموبايل. لا إدراج أو تعديل بيانات في هذه النسخة. [التفاصيل](docs/changelog/README_AR_V6.30.md).

## v6.29: تنبيه تحديثات تلقائي

فحص خلفي عند التشغيل وكل ساعة، مع تحميل وتثبيت باختيار المدير أو تأجيل التنبيه 24 ساعة. لا تثبيت تلقائي. [التفاصيل والاختبارات](docs/changelog/README_AR_V6.29.md).

# Pharmacy Enterprise — نظام إدارة صيدلية

Offline-first pharmacy management app for Windows, Arabic-first UI, in Egyptian pounds (EGP).
Built with Python standard library only (Tkinter + SQLite) — no pip packages, no venv.

**Version: v6.15**

## Features

- POS by barcode (box / strip / pill), FEFO stock deduction, alternatives
- Inventory with batches, expiry dates, low-stock and near-expiry alerts
- Purchases, suppliers and supplier debts; purchase returns
- Customers, credit sales and credit limits, loyalty
- Cash, shifts and expenses, shift reconciliation
- Reports (sales, profit, best sellers, stock value, shortages, expiry)
- Mobile companion page over local Wi-Fi / hotspot (phone creates invoices, PC prints them)
  - Camera barcode scan, auto flash, auto-PIN via QR scan, remember-this-device
  - HTTPS on port 8443 (self-signed cert, generated on first start)
- AI stock forecasting (local, offline, no API key)
- Invoice editing before printing and later, with staged deletion (approve to apply)
- Per-drug discount, pharmacy barcode labels (real EAN-13), supplier search by ID
- Users and permissions, backup and restore

## Install (Windows)

1. Install Python 3.11+ from python.org (check "Add python.exe to PATH" — or use the `py` launcher).
2. Download / clone this repository into a new folder, e.g. `C:\Users\mohamed\Desktop\pharmacy-enterprise`.
3. Run `run.bat` **as administrator** the first time.
4. First start creates the two accounts with **random passwords** — there is no built-in default. A large dialog titled «كلمات السر الأولى» shows `admin` and `cashier` with their passwords and a copy button; it stays on screen until you tick "I wrote them down", and it shows again on the next start if you close it without confirming. First login forces a password change for each account.
   Lost them? Close the program and run `python reset_admin_password.py` in the program folder: it backs up `pharmacy.db`, gives the admin account a new random password, prints it, and keeps every other account, role, shift and invoice exactly as it was. A change is forced at the next login. If the accounts themselves are broken (not just the password), `python reset_admin.py` is the last resort: it does a full first-run reset in one transaction, which removes **every staff account** and recreates `admin` and `cashier` — then re-add staff in Settings → «➕ مستخدم جديد».
5. Enter your real data in order: pharmacy name in Settings → drugs (or import CSV, see `drugs_template.csv`) → suppliers → credit customers → opening stock via a purchase invoice (batch + expiry + quantity) → test sale + print + backup + phone test.

This is an **empty install**: 0 drugs, 0 sales, 0 customers. No real pharmacy data is shipped.

## Security notes

- Never commit `pharmacy.db`, `backups/`, `certs/`, `*.pem`, `*.log` or `DEFAULT_LOGINS.txt` — they are in `.gitignore` for a reason. Your live database stays on your own PC only.
- The mobile PIN is stored in the local database and shown only to the admin on the PC. The QR code contains it — do not share a QR screenshot outside the pharmacy, and regenerate the PIN if it leaks.
- There are no default passwords. The first-run passwords are shown once, are never written to a log, and must be changed on first login. If they are lost, `python reset_admin_password.py` issues a new admin password on the machine itself (nothing is recoverable remotely, and nothing is stored in plain text). `python reset_admin.py` is a full first-run reset that removes all staff accounts; use it only when the accounts themselves are broken.

## Cloud sync (Supabase) — v6.11

The app can now sync its product catalog with a Supabase cloud database
(the same one the Egyptian drugs/cosmetics catalogs live in):

- **Automatic push:** any product added or edited in the app is upserted to
  the cloud in the background (best effort — offline just records the error
  in Settings and never blocks a sale). The cloud key is
  `(catalog, trade_en, strength)`, so re-syncing never duplicates rows.
- **Pull:** Settings → ☁️ المزامنة السحابية → «سحب الكتالوج من السحابة»
  downloads all cloud products and updates local prices without duplicates
  (same merge logic as CSV import). Stock, batches, sales and users stay
  local — the cloud stores catalog/price data only.
- **Push all:** «رفع كل الأصناف المحلية للسحابة» uploads every local
  product in batches, preserving each row's catalog (drug vs cosmetic).

### Setup (one time, per PC)

1. Copy `supabase_config.example.json` to `supabase_config.json` next to
   `main.py` and fill in your project URL and publishable API key
   (Supabase dashboard → Project Settings → API Keys).
   Environment variables `SUPABASE_URL` / `SUPABASE_KEY` work too and take
   priority. `supabase_config.json` is git-ignored — never commit the key.
2. Restart the app. The Settings → ☁️ section shows sync status and the
   last error if the PC was offline.

Files: `supabase_client.py` (stdlib-only PostgREST client),
`cloud_sync.py` (mapping + push/pull), `tests/test_cloud_sync.py`
(local tests plus a live API round-trip that runs when the env vars are set).

## Auto-update from GitHub — v6.12

The installed app can update itself when new code lands on `main`:

- On every startup it quietly checks the repo's latest commit (public repo,
  no key needed). A banner appears only when an update exists.
- Settings → 🔄 تحديثات البرنامج: "check now", "download & install", and a
  status line (installed version, last check, last error).
- Installs overlay code files only. The local database, `supabase_config.json`,
  backups, certs, receipts and logs are never touched; every replaced file is
  backed up under `backups/code_update_*/` and a mid-update failure rolls
  everything back and shows a clear Arabic error. Restart the app after
  installing.

Files: `updater.py`, Settings section in `main.py`, `tests/test_updater.py`.

## Background automation & audit log — v6.13

Quiet background jobs, on top of cloud sync:

- **Auto catalog sync**: when Supabase sync is configured, the catalog pulls
  every 24 hours in the background, silently. Failures never interrupt anyone:
  they retry after one hour and are recorded in the audit log and in
  Settings → 🤖 المهام التلقائية.
- **Auto backup**: a verified database backup lands in `backups/` every
  24 hours (`*_auto.db`), keeping the newest 10 only.
- **Audit log**: everything of note (sales, returns, drug edits, purchases,
  logins, backups, syncs, app updates) is recorded, capped at the newest
  5,000 events so the log never grows. Settings → سجل التدقيق offers free-text
  search, action and user filters, and a count.

Files: `automation.py`, `DB.audit_query/audit_actions/audit_count` in
`database.py`, Settings sections in `main.py`, `tests/test_automation.py`.

## Startup speed — v6.14

- **Lazy tabs**: only the dashboard builds at startup; the other nine
  tabs build on first open (same order, indices and shortcuts). Their
  data loads (inventory list, reports, cash, audit log) no longer sit
  on the opening path at all.
- **AI forecast off the UI thread**: the «طلبات حرجة» card computes in
  the background (measured 1.28s on a 55,240-product catalog, now 0 on
  the UI thread), cached for 10 minutes.
- **Startup backup threaded**: the daily backup copy no longer sits
  between login and first paint.

Files: `main.py` (`_ensure_tab`, `_kick_dash_ai`, refresh guards),
`tests/test_lazy_tabs.py`.

## Futuristic UI — v6.15

Visual overhaul, no behavior change:

- Deep night-drive **dark theme is now the default** (light theme also
  refreshed); the 🌙/☀️ toggle still switches instantly.
- Modern accent family: cyan (default), electric blue, emerald, and a
  new violet — Settings → 🎨 التخصيص.
- Flatter, roomier buttons and tabs, 36px table rows, slim themed
  scrollbars, and plain Text/Listbox widgets (audit log etc.) now
  follow the palette automatically.
- Login screen follows the saved theme.

Everything stays centralized in `ui_theme.py`.
`tests/test_theme.py`: 8 structural tests.

## Full Arabic guide

See `README_AR.md` (and `README_AR_V6.9.md` for the latest changes).

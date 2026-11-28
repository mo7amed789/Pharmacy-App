## v6.34: رسالة واحدة عند تبديل المظهر

عند تبديل المظهر كانت تظهر نفس الرسالة مرتين، ولون التخصيص كان يظهر بعدهما رسالة ثالثة.

### السبب

- `apply_theme_now` تنادي `show_banner(..., "success")` فتُطلق إشعار InfoBar.
- ثم ينادي `_refresh_after_theme` بعد الرسم مباشرةً `show_banner(self.banner.text(), ...)` لإعادة تلوين شريط الحالة — و`_banner_kind` أصبح `"success"` فانطلق إشعار ثانٍ بنفس النص.
- `apply_customization` تنادي `apply_theme_now` (إشعار المظهر) ثم تُطلق إشعار «تم تطبيق التخصيص» — إشعاران لضغطة واحدة.

### الإصلاح

- `show_banner(text, kind="info", toast=True)`: الوسيط الجديد `toast=False` يعيد تلوين الشريط بدون إشعار، ويستخدمه `_refresh_after_theme`.
- `apply_theme_now(..., notify=True)`: `apply_customization` تمرّر `notify=False` وتُبقي رسالتها الواحدة.

### التحقق

| الإجراء | الإشعارات قبل | بعد |
| --- | --- | --- |
| تطبيق المظهر | ٢ (نفس النص) | ١ |
| زر المظهر السريع | ٢ | ١ |
| تطبيق التخصيص | ٢ (نصّان) | ١ |

- `tests/test_theme_apply.py`: اختبار جديد يقفل هذا السلوك (`toast=False` في `_refresh_after_theme` و`notify=False` في التخصيص).
- `tests/run_all.py`: كل المجموعات ناجحة.

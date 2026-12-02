# -*- coding: utf-8 -*-
"""v7.32: شاشة فشل تحديثها بتقول كده — بدل `except Exception: pass`.

من v7.12 لحد v7.31 كان كل تحديث لشاشة بيتلف في `except Exception: pass`، فأي
خطأ (زي NameError في اسم قديم) كان بيخلي أرقام الشاشة تفضل زي ما هي من غير أي
أثر — لا على الشاشة ولا في error.log. الدالة دي بتعمل التلاتة مع بعض:

  * بتكتب التفاصيل الكاملة في error.log مرة واحدة لكل شاشة في الجلسة،
  * بتكتب سطر على الشاشة نفسها فيه كود،
  * ومابتلمسش أي رقم — الشاشة بتفضل شغالة بآخر قيم صح.

مفيش أي حساب أو استعلام هنا. مجرد تسجيل وعرض.
"""
import traceback  # noqa: F401  (الاستيراد بيسخّن نفس الوحدة اللي errors بيستخدمها)


def screen_failed(widget, exc, screen_name, caption=None, prefix="تعذّر تحديث الشاشة"):
    """يسجّل فشل تحديث شاشة ويظهره عليها. بيرجع الكود اللي ظهر.

    widget: الكائن اللي فيه الشاشة (self).
    screen_name: اسم واضح زي "ui_tabs_ops.reports_refresh".
    caption: اسم الخاصية اللي بيتكتب فيها السطر (مثلاً "lbl_rep") أو None.
    """
    code = "----"
    try:
        import errors as _errors
        code, _sentence = _errors.friendly(exc, screen_name)
    except Exception:
        pass

    logged = getattr(widget, "_screen_failed_logged", None)
    if logged is None:
        logged = set()
        try:
            widget._screen_failed_logged = logged
        except Exception:
            logged = None
    if logged is not None and screen_name not in logged:
        logged.add(screen_name)
        try:
            import errors as _errors
            _errors.log_exception(exc, context=screen_name, code=code)
        except Exception:
            pass

    if caption:
        try:
            lbl = getattr(widget, caption, None)
            if lbl is not None:
                lbl.setText("%s — التفاصيل في error.log  •  كود %s" % (prefix, code))
        except Exception:
            pass
    return code

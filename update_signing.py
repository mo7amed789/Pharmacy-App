# -*- coding: utf-8 -*-
"""v6.83 — توقيع التحديثات (Ed25519) — مكتبة بايثون القياسية بس.

ليه الملف ده موجود: قبل كده البرنامج كان بينزّل zip من GitHub ويثبّته
من غير أي تحقّق. توكن GitHub مسروق أو شهادة CA مخترقة = تنفيذ كود على
جهاز الصيدلية. دلوقتي المانيفست بيتوقّع بمفتاح خاص (عند صاحب الصيدلية
بس)، والبرنامج بيتحقّق بالمفتاح العام المدمج.

مفيش مكتبات خارجية: Ed25519 مكتوب هنا (نفس المرجع RFC 8032).
التحقّق بس هو اللي بيشتغل جوه البرنامج؛ التوقيع بيتم من سكربت
tools/sign_update.py على جهاز صاحب الصيدلية.
"""
import hashlib

P = 2 ** 255 - 19
D = -121665 * pow(121666, P - 2, P) % P
I = pow(2, (P - 1) // 4, P)
L = 2 ** 252 + 27742317777372353535851937790883648493


def _sha512(b):
    return hashlib.sha512(b).digest()


def _xrecover(y):
    xx = (y * y - 1) * pow(D * y * y + 1, P - 2, P)
    x = pow(xx, (P + 3) // 8, P)
    if (x * x - xx) % P != 0:
        x = (x * I) % P
    if x % 2 != 0:
        x = P - x
    return x


_BY = 4 * pow(5, P - 2, P) % P
_B = (_xrecover(_BY) % P, _BY % P)


def _add(a, b):
    x1, y1 = a
    x2, y2 = b
    t = D * x1 * x2 * y1 * y2 % P
    x3 = (x1 * y2 + x2 * y1) * pow(1 + t, P - 2, P)
    y3 = (y1 * y2 + x1 * x2) * pow(1 - t, P - 2, P)
    return (x3 % P, y3 % P)


def _mul(point, e):
    result = (0, 1)
    addend = point
    while e > 0:
        if e & 1:
            result = _add(result, addend)
        addend = _add(addend, addend)
        e >>= 1
    return result


def _encode(point):
    x, y = point
    bits = [(y >> i) & 1 for i in range(255)] + [x & 1]
    return bytes(sum(bits[i * 8 + j] << j for j in range(8)) for i in range(32))


def _decode_int(s):
    return int.from_bytes(s, "little")


def _decode_point(s):
    if len(s) != 32:
        raise ValueError("نقطة غير صالحة")
    y = _decode_int(s) & ((1 << 255) - 1)
    x = _xrecover(y)
    if (x & 1) != (_decode_int(s) >> 255):
        x = P - x
    if (-x * x + y * y - 1 - D * x * x * y * y) % P != 0:
        raise ValueError("نقطة غير صالحة")
    return (x, y)


def public_key(seed):
    """المفتاح العام (32 بايت) من المفتاح الخاص (seed 32 بايت)."""
    if len(seed) != 32:
        raise ValueError("المفتاح الخاص لازم 32 بايت")
    h = _sha512(seed)
    a = _decode_int(h[:32])
    a &= (1 << 254) - 8
    a |= 1 << 254
    return _encode(_mul(_B, a))


def sign(seed, message):
    """توقيع Ed25519 (64 بايت) لأي رسالة بايتات."""
    if len(seed) != 32:
        raise ValueError("المفتاح الخاص لازم 32 بايت")
    h = _sha512(seed)
    a = _decode_int(h[:32])
    a &= (1 << 254) - 8
    a |= 1 << 254
    pub = _encode(_mul(_B, a))
    r = _decode_int(_sha512(h[32:] + message)) % L
    big_r = _encode(_mul(_B, r))
    s = (r + _decode_int(_sha512(big_r + pub + message)) * a) % L
    return big_r + s.to_bytes(32, "little")


def verify(public, message, signature):
    """True لو التوقيع صح. مبيرفعش استثناء أبداً."""
    try:
        public = bytes(public)
        signature = bytes(signature)
        if len(public) != 32 or len(signature) != 64:
            return False
        big_r = _decode_point(signature[:32])
        a = _decode_point(public)
        s = _decode_int(signature[32:])
        if s >= L:
            return False
        h = _decode_int(_sha512(signature[:32] + public + bytes(message)))
        return _encode(_mul(_B, s)) == _encode(_add(big_r, _mul(a, h)))
    except Exception:
        return False

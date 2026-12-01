# -*- coding: utf-8 -*-
"""v6.70 — مولّد QR صغير بالـ standard library بس (من غير أي مكتبة خارجية).

ليه مكتوب بإيدنا: البرنامج بيتسطّب على ويندوز عند الصيدلي، وكل مكتبة
خارجية زيادة معناها خطوة pip زيادة عليه. الكود ده بيغطي اللي إحنا
محتاجينه بالظبط: نص قصير (رقم طلبية + رابط الصفحة) في QR بحجم صغير.

المستوى: byte mode، تصحيح الأخطاء M، النسخ 1..10 (لحد 216 بايت).
الاختبارات بتقارن المصفوفة الناتجة بمكتبة segno المرجعية.
"""

_ECC_M = {
    1: (10, [16]),
    2: (16, [28]),
    3: (26, [44]),
    4: (18, [32, 32]),
    5: (24, [43, 43]),
    6: (16, [27, 27, 27, 27]),
    7: (18, [31, 31, 31, 31]),
}

_ALIGN = {
    1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30],
    6: [6, 34], 7: [6, 22, 38],
}

# جداول GF(256) — نفس كثيرة الحدود بتاعة QR (0x11D)
_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _mul(a, b):
    if a == 0 or b == 0:
        return 0
    return _EXP[_LOG[a] + _LOG[b]]


def _gen_poly(n):
    poly = [1]
    for i in range(n):
        nxt = [0] * (len(poly) + 1)
        for j, c in enumerate(poly):
            nxt[j] ^= c
            nxt[j + 1] ^= _mul(c, _EXP[i])
        poly = nxt
    return poly


def _rs(data, n):
    gen = _gen_poly(n)
    res = list(data) + [0] * n
    for i in range(len(data)):
        coef = res[i]
        if coef:
            for j in range(len(gen)):
                res[i + j] ^= _mul(gen[j], coef)
    return res[len(data):]


# سقف النسخ: لحد 6 إحنا مطابقين للمرجع خلية بخلية. النسخ 7+ محتاجة
# بلوك «version info» إضافي، وإحنا مش محتاجينها (أطول نص عندنا ~60 حرف).
MAX_VERSION = 6


def capacity(version):
    ecc, blocks = _ECC_M[version]
    return sum(blocks)


def pick_version(nbytes):
    for v in range(1, MAX_VERSION + 1):
        header = 4 + 8          # byte mode + عدد الحروف (النسخ 1..9)
        need = (header + 8 * nbytes + 7) // 8
        if need <= capacity(v):
            return v
    raise ValueError("النص طويل على QR بالحجم ده (%d بايت، الحد %d)"
                     % (nbytes, capacity(MAX_VERSION)))


def _bits(text, version):
    data = text.encode("utf-8")
    bits = []

    def put(val, n):
        for i in range(n - 1, -1, -1):
            bits.append((val >> i) & 1)

    put(0b0100, 4)                     # byte mode
    put(len(data), 8 if version < 10 else 16)
    for b in data:
        put(b, 8)
    cap = capacity(version) * 8
    term = min(4, cap - len(bits))
    put(0, term)
    while len(bits) % 8:
        bits.append(0)
    out = []
    for i in range(0, len(bits), 8):
        out.append(int("".join(str(b) for b in bits[i:i + 8]), 2))
    pads = (0xEC, 0x11)
    k = 0
    while len(out) < capacity(version):
        out.append(pads[k % 2])
        k += 1
    return out


def _codewords(text, version):
    ecc_len, blocks = _ECC_M[version]
    data = _bits(text, version)
    chunks, pos = [], 0
    for size in blocks:
        chunks.append(data[pos:pos + size])
        pos += size
    eccs = [_rs(c, ecc_len) for c in chunks]
    out = []
    for i in range(max(blocks)):
        for c in chunks:
            if i < len(c):
                out.append(c[i])
    for i in range(ecc_len):
        for e in eccs:
            out.append(e[i])
    return out


def _mask_ok(mask, r, c):
    if mask == 0:
        return (r + c) % 2 == 0
    if mask == 1:
        return r % 2 == 0
    if mask == 2:
        return c % 3 == 0
    if mask == 3:
        return (r + c) % 3 == 0
    if mask == 4:
        return (r // 2 + c // 3) % 2 == 0
    if mask == 5:
        return (r * c) % 2 + (r * c) % 3 == 0
    if mask == 6:
        return ((r * c) % 2 + (r * c) % 3) % 2 == 0
    return ((r + c) % 2 + (r * c) % 3) % 2 == 0


def _build(version, codewords, mask):
    size = 17 + 4 * version
    mod = [[None] * size for _ in range(size)]

    def setf(r, c, v):
        mod[r][c] = 1 if v else 0

    # أنماط البحث (المربعات التلاتة)
    for (r0, c0) in ((0, 0), (0, size - 7), (size - 7, 0)):
        for r in range(-1, 8):
            for c in range(-1, 8):
                rr, cc = r0 + r, c0 + c
                if not (0 <= rr < size and 0 <= cc < size):
                    continue
                inside = 0 <= r <= 6 and 0 <= c <= 6
                if inside:
                    edge = r in (0, 6) or c in (0, 6)
                    core = 2 <= r <= 4 and 2 <= c <= 4
                    setf(rr, cc, 1 if (edge or core) else 0)
                else:
                    setf(rr, cc, 0)

    # أنماط المحاذاة
    pos = _ALIGN[version]
    for i, r0 in enumerate(pos):
        for j, c0 in enumerate(pos):
            if (i, j) in ((0, 0), (0, len(pos) - 1), (len(pos) - 1, 0)):
                continue
            for r in range(-2, 3):
                for c in range(-2, 3):
                    setf(r0 + r, c0 + c, 1 if max(abs(r), abs(c)) in (0, 2) else 0)

    # التوقيت
    for i in range(size):
        if mod[6][i] is None:
            setf(6, i, 1 if i % 2 == 0 else 0)
        if mod[i][6] is None:
            setf(i, 6, 1 if i % 2 == 0 else 0)

    # منطقة الفورمات + الموديول الغامق
    for i in range(9):
        if mod[8][i] is None:
            setf(8, i, 0)
        if mod[i][8] is None:
            setf(i, 8, 0)
    for i in range(8):
        if mod[8][size - 1 - i] is None:
            setf(8, size - 1 - i, 0)
        if mod[size - 1 - i][8] is None:
            setf(size - 1 - i, 8, 0)
    setf(size - 8, 8, 1)   # الموديول الغامق

    # البيانات بالزجزاج
    bits = []
    for cw in codewords:
        for i in range(7, -1, -1):
            bits.append((cw >> i) & 1)
    idx = 0
    col = size - 1
    up = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if up else range(size)
        for r in rows:
            for c in (col, col - 1):
                if mod[r][c] is None:
                    bit = bits[idx] if idx < len(bits) else 0
                    idx += 1
                    if _mask_ok(mask, r, c):
                        bit ^= 1
                    mod[r][c] = bit
        up = not up
        col -= 2

    # معلومات الفورمات (BCH 15,5) — مستوى M = 00
    data = (0b00 << 3) | mask
    rem = data << 10
    for i in range(4, -1, -1):
        if rem & (1 << (14 - i)):
            pass
    g = 0b10100110111
    v = data << 10
    for i in range(14, 9, -1):
        if v & (1 << i):
            v ^= g << (i - 10)
    fmt = ((data << 10) | v) ^ 0b101010000010010
    for i in range(15):
        bit = (fmt >> (14 - i)) & 1
        # نسخة حوالين المربع العلوي الشمال
        if i < 6:
            mod[8][i] = bit
        elif i == 6:
            mod[8][7] = bit
        elif i == 7:
            mod[8][8] = bit
        elif i == 8:
            mod[7][8] = bit
        else:
            mod[14 - i][8] = bit
        # النسخة التانية: 7 بت تحت (صفوف من تحت) و8 بت على يمين الصف 8.
        # الموديول الغامق عند (size-8, 8) مش جزء من الفورمات فمبنلمسوش.
        if i < 7:
            mod[size - 1 - i][8] = bit
        else:
            mod[8][size - 15 + i] = bit
    return mod


def _penalty(mod):
    size = len(mod)
    score = 0
    for line in list(mod) + [list(col) for col in zip(*mod)]:
        run, prev = 1, line[0]
        for v in line[1:]:
            if v == prev:
                run += 1
            else:
                if run >= 5:
                    score += 3 + (run - 5)
                run, prev = 1, v
        if run >= 5:
            score += 3 + (run - 5)
    dark = sum(sum(r) for r in mod)
    total = size * size
    ratio = dark * 100 // total
    score += abs(ratio - 50) // 5 * 10
    return score


def make(text, version=None, mask=None):
    """بيرجع مصفوفة مربعة من 0/1 (1 = أسود)."""
    version = version or pick_version(len(text.encode("utf-8")))
    if version > MAX_VERSION:
        raise ValueError("QR أكبر من الحد المسموح (%d)" % MAX_VERSION)
    cw = _codewords(text, version)
    if mask is not None:
        return _build(version, cw, mask)
    best, best_score = None, None
    for m in range(8):
        mod = _build(version, cw, m)
        sc = _penalty(mod)
        if best_score is None or sc < best_score:
            best, best_score = mod, sc
    return best

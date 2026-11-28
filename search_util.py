# -*- coding: utf-8 -*-

"""Offline product search helpers: Arabic/English normalization and typo tolerance.
Pure functions, no database access. Used by database.search\_drugs."""
import heapq
import re
import unicodedata

\_AR\_MAP = str.maketrans({
    "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا",
    "ى": "ي", "ئ": "ي", "ؤ": "و", "ة": "ه",
    "ک": "ك", "ی": "ي",
})
\_TASHKEEL = re.compile("\[\\u064b-\\u065f\\u0670\\u0640\]")     # harakat, dagger alef, tatweel
\_AR\_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
\_SPLIT = re.compile(r"\[^0-9a-z\\u0600-\\u06ff\]+")

def normalize(text):
    """Lowercase, strip accents/tashkeel/tatweel, unify alef/yeh/teh-marbuta forms, Arabic digits to ASCII."""
    t = str(text or "")
    if t.isascii():
        return t.lower()
    t = unicodedata.normalize("NFKD", t).lower()
    t = "".join(ch for ch in t if not (unicodedata.combining(ch) and ord(ch) &lt; 0x300 + 0x70))
    t = \_TASHKEEL.sub("", t).translate(\_AR\_MAP).translate(\_AR\_DIGITS)
    return t

def \_words\_normalized(text):
    return \[w for w in \_SPLIT.split(text) if w\]

def words(text):
    return \_words\_normalized(normalize(text))

def compact(text):
    return "".join(words(text))

def max\_typos(n):
    """Allowed edit distance for a word of length n: none for very short words (avoids noise)."""
    return 0 if n &lt;= 3 else (1 if n &lt;= 6 else 2)

def edit\_distance(a, b, limit):  
    """Damerau-Levenshtein (adjacent swap = 1) bounded by limit; returns limit+1 when exceeded."""  
    if a == b:  
        return 0  
    la, lb = len(a), len(b)  
    over = limit + 1  
    gap = abs(la - lb)  
    if not limit or gap &gt; limit:  
        return over  
    if gap == limit:  
        # Every edit must make up the length difference. No substitution  
        # or swap can help, so only check for a subsequence.  
        short, long = (a, b) if la &lt; lb else (b, a)  
        chars = iter(long)  
        return limit if all(ch in chars for ch in short) else over  
    # Outside this diagonal band, the length difference alone already  
    # costs more than limit. Keep three rows for adjacent transpositions.  
    prev2 = \[over\] \* (lb + 2)  
    prev = list(range(lb + 1)) + \[over\]  
    cur = prev2.copy()  
    for i, ch in enumerate(a, 1):  
        lo = max(1, i - limit)  
        hi = min(lb, i + limit)  
        cur\[lo - 1\] = i if lo == 1 else over  
        cur\[hi + 1\] = over  
        best = cur\[lo - 1\]  
        for j in range(lo, hi + 1):  
            v = min(prev\[j\] + 1, cur\[j - 1\] + 1, prev\[j - 1\] + (ch != b\[j - 1\]))  
            if i &gt; 1 and j &gt; 1 and ch == b\[j - 2\] and a\[i - 2\] == b\[j - 1\]:  
                v = min(v, prev2\[j - 2\] + 1)  
            cur\[j\] = v  
            if v &lt; best:  
                best = v  
        if best &gt; limit:  
            return over  
        prev2, prev, cur = prev, cur, prev2  
    return min(prev\[lb\], over)

class Index:  
    """In-memory index of normalized names. Build once, query many times."""

```
def __init__(self, rows=None):
    # rows: iterable of (id, trade_en, trade_ar, scientific, company)
    self.ids, self.names, self.compacts, self.full = [], [], [], []
    self.vocab = {}          # word -> set(row index), from trade names only
    self._by_len = {}
    self._by_init = {}
    self._by_last = {}
    self._near = {}
    self._result_cache = {}
    self._ready = False
    if rows:
        self.add_rows(rows)
        self.finish()

def add_rows(self, rows):
    """Add rows to the index (v6.36: lets the builder work in chunks)."""
    for (rid, en, ar, sci, comp) in rows:
        i = len(self.ids)
        en, ar = normalize(en), normalize(ar)
        nm = en + " | " + ar
        tokens = _words_normalized(en) + _words_normalized(ar)
        name_compact = "".join(tokens)
        self.ids.append(rid)
        self.names.append(nm)
        self.compacts.append(name_compact)
        self.full.append(name_compact + compact(sci) + compact(comp))
        for w in set(tokens):
            self.vocab.setdefault(w, set()).add(i)

def finish(self):
    """Build the lookup buckets once all rows are in."""
    # v6.36: bucket the vocabulary by length and by first/last letter.
    # The typo path used to run edit_distance against every word in the
    # catalog (~50k) for each token — half a second per misspelled query.
    self._by_len = {}
    self._by_init = {}
    self._by_last = {}
    for w in self.vocab:
        self._by_len.setdefault(len(w), []).append(w)
        if w:
            self._by_init.setdefault(w[0], []).append(w)
            self._by_last.setdefault(w[-1], []).append(w)
    self._near = {}
    self._result_cache = {}
    self._ready = True
    return self

def _near_words(self, tok):
    """Vocabulary words within the typo limit of tok (cached per token)."""
    hit = self._near.get(tok)
    if hit is not None:
        return hit
    lim = max_typos(len(tok))
    if not lim:
        return [(tok, 0)] if tok in self.vocab else []
    out = []
    # candidate words only: same length window, and either the same first
    # letter or (for wider typo budgets) the same last letter.
    cands = set()
    for ln in range(max(1, len(tok) - lim), len(tok) + lim + 1):
        cands.update(self._by_len.get(ln, ()))
    if cands and len(cands) > 2000:
        firsts = self._by_init.get(tok[0], ()) if tok else ()
        lasts = self._by_last.get(tok[-1], ()) if tok else ()
        filtered = set(firsts) | set(lasts)
        narrowed = cands & filtered if filtered else cands
        if narrowed:
            cands = narrowed
    for w in cands:
        if not w:
            continue
        if lim < 2 and w[0] != tok[0] and w[-1] != tok[-1]:
            continue
        d = edit_distance(tok, w, lim)
        if d <= lim:
            out.append((w, d))
    if len(self._near) > 500:
        self._near.clear()
    self._near[tok] = out
    return out

def search(self, query, limit=100):
    """Return row ids, best first: exact/prefix, then contains, then all words, then typo-tolerant."""
    # v6.36: the same query is re-run constantly (typing, then deleting a
    # letter). The index is immutable, so cache the id list per query.
    cache_key = (normalize(query).strip(), int(limit))
    hit = self._result_cache.get(cache_key)
    if hit is not None:
        return list(hit)
    result = self._search_normalized(cache_key[0], limit)
    if len(self._result_cache) > 256:
        self._result_cache.clear()
    self._result_cache[cache_key] = list(result)
    return result

def _search(self, query, limit=100):
    qn = normalize(query).strip()
    return self._search_normalized(qn, limit)

def _search_normalized(self, qn, limit):
    toks = _words_normalized(qn)
    if not toks:
        return []
    qc = "".join(toks)
    scored = {}

    def put(i, tier, d=0):
        cur = scored.get(i)
        if cur is None or (tier, d) < cur:
            scored[i] = (tier, d)

    for i, (nm, c, full) in enumerate(zip(self.names, self.compacts, self.full)):
        if c.startswith(qc) or nm.startswith(qn):
            scored[i] = (0, 0)
        elif qc in c:
            scored[i] = (1, 0)
        elif qc in full:
            scored[i] = (2, 0)
    if len(toks) > 1:    # every word present as a substring, any order
        for i, c in enumerate(self.full):
            if i not in scored and all(t in c for t in toks):
                put(i, 2)
    if len(scored) < limit:
        # typo tolerance: every query word must match a name word within the allowed distance
        cands = None
        dist = {}
        for t in toks:
            m = {}
            for w, d in self._near_words(t):
                for i in self.vocab[w]:
                    if i not in m or d < m[i]:
                        m[i] = d
            # also a query word glued to or split from neighbours: handled by compact matching above
            if cands is None:
                cands = set(m)
            else:
                cands &= set(m)
            for i, d in m.items():
                dist[i] = dist.get(i, 0) + d
            if not cands:
                break
        if not cands and len(toks) > 1:
            # words run together or split differently ("lightvel" vs "light vel"): typo-compare the compact form
            lim = max_typos(len(qc))
            if lim:
                for i, c in enumerate(self.compacts):
                    if abs(len(c) - len(qc)) > 20:
                        continue
                    head = c[:len(qc) + lim]
                    if edit_distance(qc, head, lim) <= lim:
                        put(i, 3, 1)
        for i in cands or ():
            if i not in scored:
                put(i, 3, dist[i])
        if not scored and len(toks) == 1 and len(qc) > 3:
            # v6.36: last-ditch scan compared the query against the head of
            # every one of the ~55k compacts (~2s on a misspelled query, a
            # frozen window while typing). Bound it: skip rows whose length
            # cannot match, stop at `budget` comparisons or when we have
            # enough hits, and stop early once results are found.
            lim = max_typos(len(qc))
            budget = 4000
            tries = 0
            for i, c in enumerate(self.compacts):
                if not c or abs(len(c) - len(qc)) > (lim * 3 + 4):
                    continue
                if lim < 2 and c[0] != qc[0]:
                    continue
                tries += 1
                head = c[:len(qc) + lim]
                if edit_distance(qc, head, lim) <= lim:
                    put(i, 3, 1)
                    if len(scored) >= limit:
                        break
                if tries >= budget:
                    break
    def rank(i):
        tier, distance = scored[i]
        return tier, distance, self.names[i]

    # For broad matches, keep only the best few rows instead of sorting
    # the entire matching catalog. nsmallest preserves tie order.
    if 0 < limit < len(scored) // 4:
        order = heapq.nsmallest(limit, scored, key=rank)
    else:
        order = sorted(scored, key=rank)[:limit]
    return [self.ids[i] for
```
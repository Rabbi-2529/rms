"""Bangla / English for reports built on the server (Excel files and report emails).

Uses the web app's dictionary (apps/web/static/web/i18n/<lang>.json), so a text translated for the
screen is translated the same way in the Excel file and the email. Same rules as i18n.js:
exact text first, then "{0}" patterns, then dates (month and weekday names).
"""
import copy
import json
import re
from functools import lru_cache

from django.conf import settings

DICT_DIR = settings.BASE_DIR / "apps" / "web" / "static" / "web" / "i18n"
LANGUAGES = ("en", "bn")

_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December"]
_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
_BN_MONTHS = ["জানুয়ারি", "ফেব্রুয়ারি", "মার্চ", "এপ্রিল", "মে", "জুন", "জুলাই", "আগস্ট", "সেপ্টেম্বর", "অক্টোবর",
              "নভেম্বর", "ডিসেম্বর"]
_BN_MONTHS_SHORT = ["জানু", "ফেব্রু", "মার্চ", "এপ্রিল", "মে", "জুন", "জুলাই", "আগস্ট", "সেপ্টে", "অক্টো", "নভে", "ডিসে"]
_BN_DAYS = ["সোমবার", "মঙ্গলবার", "বুধবার", "বৃহস্পতিবার", "শুক্রবার", "শনিবার", "রবিবার"]
_BN_DAYS_SHORT = ["সোম", "মঙ্গল", "বুধ", "বৃহঃ", "শুক্র", "শনি", "রবি"]
_DATE_WORDS = {}
for i, m in enumerate(_MONTHS):
    _DATE_WORDS[m], _DATE_WORDS[m[:3]] = _BN_MONTHS[i], _BN_MONTHS_SHORT[i]
for i, d in enumerate(_DAYS):
    _DATE_WORDS[d], _DATE_WORDS[d[:3]] = _BN_DAYS[i], _BN_DAYS_SHORT[i]
_SEP = r"[\d\s.,:/–\-·()]*"
_DATE_TEXT = re.compile(rf"^{_SEP}(?:(?:{'|'.join(_DATE_WORDS)})\.?{_SEP})+$")
_NUMERIC = re.compile(r"^[\d\s.,:%+\-–—/()#×৳$]*$")
_TRAIL = re.compile(r"^(.*?)(\s*[:*…?.!·]+)$", re.S)


def _split_outside(s, sep):
    """Split on sep, but not inside brackets."""
    parts, depth, start, i = [], 0, 0, 0
    while i < len(s):
        c = s[i]
        if c == "(":
            depth += 1
        elif c == ")":
            depth = max(0, depth - 1)
        elif depth == 0 and s.startswith(sep, i):
            parts.append(s[start:i])
            start = i + len(sep)
            i += len(sep)
            continue
        i += 1
    parts.append(s[start:])
    return parts


class Translator:
    def __init__(self, lang):
        self.lang = lang if lang in LANGUAGES else "en"
        self.texts, self.raw, self.patterns = {}, {}, []
        if self.lang == "en":
            return
        path = DICT_DIR / f"{self.lang}.json"
        if not path.exists():
            return
        data = json.loads(path.read_text(encoding="utf-8"))
        self.texts = data.get("texts", {})
        self.raw = data.get("patterns", {})
        for en, out in data.get("patterns", {}).items():
            parts = re.split(r"\{(\d+)\}", en)
            literal = [p for i, p in enumerate(parts) if i % 2 == 0]
            longest = max(literal, key=len)
            if len(longest.strip()) < 2:
                continue
            rx = "".join(re.escape(p) if i % 2 == 0 else "(.+?)" for i, p in enumerate(parts))
            order = [int(p) for i, p in enumerate(parts) if i % 2]
            self.patterns.append((re.compile(f"^{rx}$", re.S), order, out, longest))
        self.patterns.sort(key=lambda p: -len(p[3]))

    def _lookup(self, s):
        if s in self.texts:
            return self.texts[s]
        m = _TRAIL.match(s)
        if m and m.group(1):
            r = self._lookup(m.group(1))
            if r is not None:
                return r + m.group(2)
        if _NUMERIC.match(s):
            return s
        for rx, order, out, longest in self.patterns:
            if longest not in s:
                continue
            hit = rx.match(s)
            if hit:
                for i, n in enumerate(order):
                    out = out.replace("{%d}" % n, self(hit.group(i + 1)), 1)
                return out
        if _DATE_TEXT.match(s):
            return re.sub(r"[A-Za-z]+", lambda w: _DATE_WORDS.get(w.group(), w.group()), s)
        # "Owner · Demo Kitchen", "Rent, Cash in hand": translate the pieces
        lead = re.match(r"^([·•–—+]\s*)(.+)$", s, re.S)
        if lead:
            rest = self(lead.group(2))
            return None if rest == lead.group(2) else lead.group(1) + rest
        for sep in (" · ", ", ", " – "):
            if sep in s:
                parts = _split_outside(s, sep)
                out = [self(p) for p in parts]
                if len(parts) > 1 and out != parts:
                    return sep.join(out)
        return None

    def __call__(self, s):
        if self.lang == "en" or not isinstance(s, str) or not re.search(r"[A-Za-z]", s):
            return s
        m = re.match(r"^(\s*)(.*?)(\s*)$", s, re.S)
        core = re.sub(r"\s+", " ", m.group(2))
        out = self._lookup(core)
        return s if out is None or out == core else m.group(1) + out + m.group(3)

    def fmt(self, english, *args):
        """Translate a "{0}" pattern written in code, then fill it in."""
        out = english if self.lang == "en" else self.texts.get(english) or self.raw.get(english) or english
        for i, a in enumerate(args):
            out = out.replace("{%d}" % i, str(a))
        return out


@lru_cache(maxsize=4)
def translator(lang):
    return Translator(lang)


def translate_report(report, lang):
    """A copy of a built report with its labels in `lang` (numbers and names stay as they are)."""
    tr = translator(lang)
    if tr.lang == "en":
        return report
    rep = copy.deepcopy(report)
    rep["lang"] = tr.lang
    for k in ("title", "label", "group", "period", "branch_name"):
        if isinstance(rep.get(k), str):
            rep[k] = tr(rep[k])
    rep["notes"] = [tr(n) for n in rep.get("notes", [])]
    for s in rep.get("summary", []):
        s["label"] = tr(s["label"])
        if s.get("kind") == "text":
            s["value"] = tr(s["value"])
        if s.get("hint"):
            s["hint"] = tr(s["hint"])
    for c in rep.get("charts", []):
        c["title"] = tr(c["title"])
        c["labels"] = [tr(x) for x in c.get("labels", [])]
        for se in c.get("series", []):
            se["name"] = tr(se["name"])
    for t in rep.get("tables", []):
        t["title"] = tr(t["title"])
        if t.get("note"):
            t["note"] = tr(t["note"])
        text_cols = [c["key"] for c in t["columns"] if c.get("kind", "text") == "text"]
        for c in t["columns"]:
            c["label"] = tr(c["label"])
        for row in list(t.get("rows", [])) + ([t["totals"]] if t.get("totals") else []):
            for k in text_cols:
                if isinstance(row.get(k), str):
                    row[k] = tr(row[k])
    return rep

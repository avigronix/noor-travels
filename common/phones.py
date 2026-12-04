"""Mobile numbers with a country code (India and the Gulf countries the customers live and work in).

Stored form – backwards compatible with every number saved so far:
  India  → the 10-digit number      e.g. 9876543210
  abroad → country code + number    e.g. 966503129567  (+966 50 312 9567)
wa_link() already treats a 10-digit number as Indian and uses any longer number as given.
"""
import re

# code, label, allowed national-number lengths
COUNTRY_CODES = [
    ("91", "India", (10,)), ("966", "Saudi", (9,)), ("971", "UAE", (9,)), ("965", "Kuwait", (8,)),
    ("974", "Qatar", (8,)), ("968", "Oman", (8,)), ("973", "Bahrain", (8,)), ("977", "Nepal", (10,)),
    ("880", "Bangladesh", (10,)),
]
_LEN = {c: n for c, _l, n in COUNTRY_CODES}
_NAME = {c: l for c, l, _n in COUNTRY_CODES}


def join_mobile(cc, number, required=True):
    """Country code + typed number → (stored number, error or None). Accepts '+966 050 312 9567',
    '966503129567', '0503129567' … for Saudi; an Indian number must be 10 digits starting 6–9."""
    cc = cc if cc in _LEN else "91"
    d = re.sub(r"\D", "", number or "")
    if not d:
        return "", ("Enter the mobile number." if required else None)
    if d.startswith(cc) and len(d) - len(cc) in _LEN[cc]:
        d = d[len(cc):]                     # the country code was typed into the number box as well
    d = d.lstrip("0")                       # trunk prefix, e.g. Saudi 05x → 5x
    if cc == "91":
        return d, (None if re.fullmatch(r"[6-9]\d{9}", d) else "Enter a 10-digit Indian mobile number.")
    ok = len(d) in _LEN[cc]
    return cc + d, (None if ok else f"A {_NAME[cc]} mobile number has {' or '.join(map(str, _LEN[cc]))} digits after +{cc}.")


def split_mobile(stored):
    """Stored number → (country code, national number) for the form."""
    d = re.sub(r"\D", "", stored or "")
    if len(d) == 10 or not d:
        return "91", d
    for cc, _l, lengths in sorted(COUNTRY_CODES, key=lambda c: -len(c[0])):
        if d.startswith(cc) and len(d) - len(cc) in lengths:
            return cc, d[len(cc):]
    return "91", d


def show_mobile(stored):
    """'9876543210' → '+91 98765 43210', '966503129567' → '+966 503129567' (for screens and prints)."""
    cc, n = split_mobile(stored)
    if not n:
        return ""
    return f"+91 {n[:5]} {n[5:]}" if cc == "91" and len(n) == 10 else f"+{cc} {n}"

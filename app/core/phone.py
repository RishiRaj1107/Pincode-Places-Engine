"""Provider-independent phone normalisation. Every provider returns phones in its own style;
the app converts them once, here, so exports look the same whichever provider is used."""
import re
from typing import Optional

_NON_DIGIT = re.compile(r"\D")


def normalize_phone(raw: Optional[str], default_cc: str = "91") -> Optional[str]:
    """Return an E.164 string such as '+919876543210', or None if it cannot be trusted."""
    if not raw:
        return None
    s = raw.strip()
    digits = _NON_DIGIT.sub("", s)
    international = s.startswith("+") or digits.startswith("00")
    if digits.startswith("00"):
        digits = digits[2:]
    if international:
        if digits.startswith(default_cc):
            national = digits[len(default_cc):]
        else:
            return "+" + digits if 8 <= len(digits) <= 15 else None
    else:
        national = digits[1:] if digits.startswith("0") else digits
        if default_cc == "91" and len(national) == 12 and national.startswith("91"):
            national = national[2:]
    if default_cc == "91" and len(national) != 10:
        return None
    if not 6 <= len(national) <= 13:
        return None
    return "+" + default_cc + national


def format_international(e164: Optional[str]) -> str:
    """Readable form: '+91 98765 43210' for Indian mobiles, '+91 5224001234' for landlines."""
    if not e164:
        return ""
    if e164.startswith("+91") and len(e164) == 13:
        n = e164[3:]
        return f"+91 {n[:5]} {n[5:]}" if n[0] in "6789" else f"+91 {n}"
    return e164

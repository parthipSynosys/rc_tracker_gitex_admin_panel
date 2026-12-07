"""Player identity helpers: phone normalisation/masking and name validation/display."""
from __future__ import annotations

import re
import unicodedata

import phonenumbers
from phonenumbers import NumberParseException, PhoneNumberFormat

NAME_MIN = 1
NAME_MAX = 40
PHONE_MIN_DIGITS = 4
PHONE_MAX_DIGITS = 15


class InvalidPhone(ValueError):
    pass


class InvalidName(ValueError):
    pass


def normalize_phone(raw: str, region: str = "AE") -> str:
    """Return E.164 (e.g. +971501234567) or raise InvalidPhone.

    "050 123 4567", "+971501234567", "971501234567" and "00971501234567" are the
    same number when region is AE.
    """
    if raw is None:
        raise InvalidPhone("empty")
    s = unicodedata.normalize("NFKC", str(raw)).strip()
    digits = re.sub(r"\D", "", s)
    if len(digits) < PHONE_MIN_DIGITS or len(digits) > PHONE_MAX_DIGITS:
        raise InvalidPhone(f"phone needs {PHONE_MIN_DIGITS}-{PHONE_MAX_DIGITS} digits")

    # Real numbers are normalised to E.164 so different spellings are the same player.
    candidates = [(s, region)]
    if not s.startswith("+") and not s.startswith("00"):
        # Country code typed without "+", e.g. 971501234567
        candidates.append(("+" + digits, None))
    for text, reg in candidates:
        try:
            num = phonenumbers.parse(text, reg)
        except NumberParseException:
            continue
        if phonenumbers.is_valid_number(num):
            return phonenumbers.format_number(num, PhoneNumberFormat.E164)
    # No strict validation: anything else is accepted as typed (digits only).
    return ("+" + digits) if s.startswith("+") else digits


def mask_phone(e164: str | None) -> str:
    """'+971501234567' -> '+971 •• ••• 4567'. Never reveals more than the last 4 digits."""
    if not e164:
        return "—"
    try:
        num = phonenumbers.parse(e164, None)
        cc = str(num.country_code)
    except NumberParseException:
        cc = ""
    last4 = e164[-4:]
    return f"+{cc} •• ••• {last4}" if cc else f"•• ••• {last4}"


def clean_name(raw: str) -> str:
    if raw is None:
        raise InvalidName("empty")
    s = unicodedata.normalize("NFC", str(raw))
    s = re.sub(r"\s+", " ", s).strip()
    s = "".join(ch for ch in s if unicodedata.category(ch)[0] != "C")  # drop control chars
    if len(s) < NAME_MIN or len(s) > NAME_MAX:
        raise InvalidName(f"name must be {NAME_MIN}-{NAME_MAX} characters")
    return s


def display_name(name: str | None) -> str:
    """'aisha khan' -> 'Aisha K.'; single word -> 'Aisha'."""
    if not name:
        return "Player"
    parts = [p for p in name.split(" ") if p]
    if not parts:
        return "Player"
    first = parts[0]
    first = first[:1].upper() + first[1:]
    if len(parts) == 1:
        return first[:20]
    last_initial = next((c for c in parts[-1] if c.isalpha()), "")
    return f"{first[:20]} {last_initial.upper()}." if last_initial else first[:20]

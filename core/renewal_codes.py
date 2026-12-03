"""
Renewal codes (the same method as the Press Management System).

The master login types the new expiry date and the client's Installation ID; the app turns them into
a code such as ``K7QMA-2XF4R-...``. The client's administrator pastes the code in App Settings >
Subscription (or in the renewal pop-up) and the expiry date is updated.

* The code is encrypted and signed with RENEWAL_SECRET from the .env file. That value must be the
  same on every system (the one that makes the codes and the clients'). Without it, codes can't be
  made or used.
* A code only works on the system whose Installation ID it was made for, can't be edited by hand
  (any change makes it invalid), and can be used only once.

Layout: 21 bytes, written as 34 base32 letters/digits in groups of five.

    nonce (6) | encrypted [version 1 byte, expiry day 2, issue day 2] (5) | tag (10)

The 5 data bytes are XOR-ed with HMAC-SHA256(enc_key, nonce); the tag is
HMAC-SHA256(mac_key, version + nonce + encrypted data + Installation ID) (encrypt-then-MAC).
Both keys are derived from RENEWAL_SECRET (with this app's own labels, so a code made for the
Plantation app never works in another product and the other way round).
"""

import base64
import datetime as dt
import hashlib
import hmac
import re
import secrets

from django.conf import settings

from .i18n import N_

EPOCH = dt.date(2000, 1, 1)
VERSION = 1
NONCE, DATA, TAG = 6, 5, 10
CODE_LEN = 34  # base32 letters for 21 bytes
INSTALL_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # no I, L, O, U: easy to read out on the phone
LABEL = b"pms-renewal"


class CodeError(Exception):
    """The message is an English text for ui() (with {install_id} filled in by the caller)."""


# ---------------------------------------------------------------------------- Installation ID
def new_install_id():
    raw = "".join(secrets.choice(INSTALL_ALPHABET) for _ in range(10))
    return f"{raw[:5]}-{raw[5:]}"


def clean_install_id(text):
    """'k7qma 2xf4r' -> 'K7QMA-2XF4R' (None if it isn't an Installation ID)."""
    raw = re.sub(r"[^0-9A-Z]", "", str(text or "").upper())
    raw = raw.replace("O", "0").replace("I", "1").replace("L", "1")
    if len(raw) != 10 or any(c not in INSTALL_ALPHABET for c in raw):
        return None
    return f"{raw[:5]}-{raw[5:]}"


# ---------------------------------------------------------------------------- keys
def secret():
    value = (getattr(settings, "RENEWAL_SECRET", "") or "").strip()
    return value if len(value) >= 16 else ""


def ready():
    """True when RENEWAL_SECRET is set (codes can be made and used)."""
    return bool(secret())


NOT_READY = N_(
    "Renewal codes are not set up on this system: add RENEWAL_SECRET to the .env file "
    "(the same value as on the system that makes the codes) and restart the app."
)


def _keys():
    value = secret()
    if not value:
        raise CodeError(NOT_READY)
    base = value.encode()
    return (
        hmac.new(base, LABEL + b"|enc", hashlib.sha256).digest(),
        hmac.new(base, LABEL + b"|mac", hashlib.sha256).digest(),
    )


def _tag(mac_key, nonce, data, install_id):
    message = bytes([VERSION]) + nonce + data + install_id.replace("-", "").encode()
    return hmac.new(mac_key, message, hashlib.sha256).digest()[:TAG]


def _xor(data, enc_key, nonce):
    stream = hmac.new(enc_key, nonce, hashlib.sha256).digest()
    return bytes(a ^ b for a, b in zip(data, stream, strict=False))


def _day(value):
    days = (value - EPOCH).days
    if not 0 <= days <= 0xFFFF:
        raise CodeError(N_("Choose a date between 2000 and 2179."))
    return days


# ---------------------------------------------------------------------------- dates typed by the master
def parse_input_date(text):
    """09/12/2029, 09-12-2029 or 09.12.2029 (day/month/year), or 2029-12-09 (the calendar's value)."""
    text = str(text or "").strip()
    match = re.fullmatch(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", text)
    try:
        if match:
            return dt.date(int(match.group(3)), int(match.group(2)), int(match.group(1)))
        match = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", text)
        if match:
            return dt.date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None
    return None


# ---------------------------------------------------------------------------- make / read
def clean_code(text):
    """Letters of a pasted code, without spaces / dashes (common look-alikes fixed)."""
    raw = re.sub(r"[^A-Z0-9]", "", str(text or "").upper())
    return raw.replace("0", "O").replace("1", "I").replace("8", "B")


def make_code(install_id, expires, issued):
    """The renewal code that sets `expires` on the system with this Installation ID."""
    install_id = clean_install_id(install_id)
    if not install_id:
        raise CodeError(N_("Enter the client's Installation ID (10 letters and digits, like K7QMA-2XF4R)."))
    enc_key, mac_key = _keys()
    nonce = secrets.token_bytes(NONCE)
    plain = bytes([VERSION]) + _day(expires).to_bytes(2, "big") + _day(issued).to_bytes(2, "big")
    data = _xor(plain, enc_key, nonce)
    raw = nonce + data + _tag(mac_key, nonce, data, install_id)
    letters = base64.b32encode(raw).decode().rstrip("=")
    return "-".join(letters[i : i + 5] for i in range(0, len(letters), 5))


def read_code(code, install_id):
    """Check a pasted code for this system. Returns (expiry date, issue date, code without dashes)."""
    letters = clean_code(code)
    bad = N_("This doesn't look like a renewal code. Paste the whole code you received.")
    if len(letters) != CODE_LEN:
        raise CodeError(bad)
    try:
        raw = base64.b32decode(letters + "=" * (-len(letters) % 8))
    except (ValueError, TypeError) as exc:
        raise CodeError(bad) from exc
    enc_key, mac_key = _keys()
    nonce, data, tag = raw[:NONCE], raw[NONCE : NONCE + DATA], raw[NONCE + DATA :]
    if not hmac.compare_digest(tag, _tag(mac_key, nonce, data, install_id)):
        raise CodeError(
            N_(
                "This renewal code is not valid for this system. Check that it was made for "
                "Installation ID {install_id} and that it was copied completely."
            )
        )
    plain = _xor(data, enc_key, nonce)
    if plain[0] != VERSION:
        raise CodeError(N_("This renewal code was made by a different version of the app."))
    expires = EPOCH + dt.timedelta(days=int.from_bytes(plain[1:3], "big"))
    issued = EPOCH + dt.timedelta(days=int.from_bytes(plain[3:5], "big"))
    # the same code always gives the same text here, so "already used" can't be dodged by retyping it
    canonical = base64.b32encode(raw).decode().rstrip("=")
    return expires, issued, canonical

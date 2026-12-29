"""Time-based one-time passwords (RFC 6238: SHA-1, 6 digits, 30 seconds), as authenticator apps
expect them, and single-use recovery codes."""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote, urlencode

STEP = 30
DIGITS = 6
ISSUER = "NAC Console"


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def code_at(secret: str, step: int) -> str:
    key = base64.b32decode(secret)
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    at = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[at : at + 4])[0] & 0x7FFFFFFF
    return str(number % 10**DIGITS).zfill(DIGITS)


def matching_step(secret: str, code: str, after: int = 0, now: float | None = None) -> int | None:
    """The step a code belongs to, one step of clock difference allowed. A step up to ``after``
    was used already: a code that somebody looked at must not work a second time."""
    current = int((time.time() if now is None else now) // STEP)
    found = None
    for step in (current - 1, current, current + 1):
        if hmac.compare_digest(code_at(secret, step), code) and step > after:
            found = step
    return found


def provisioning_uri(secret: str, username: str) -> str:
    label = quote(f"{ISSUER}:{username}")
    query = urlencode({"secret": secret, "issuer": ISSUER}, quote_via=quote)
    return f"otpauth://totp/{label}?{query}"


def new_recovery_codes(count: int = 8) -> list[str]:
    raw = (secrets.token_hex(5) for _ in range(count))
    return [f"{r[:5]}-{r[5:]}" for r in raw]


def clean_code(code: str) -> str:
    return "".join(code.split()).lower()

"""Passwords, tokens, secrets at rest, and log masking."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
from datetime import UTC, datetime, timedelta

import jwt
from cryptography.fernet import Fernet

from .config import get_settings

_SCRYPT = {"n": 2**14, "r": 8, "p": 1}


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, dklen=32, **_SCRYPT)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt_hex, digest_hex = stored.split("$")
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex), dklen=32, **_SCRYPT)
    return hmac.compare_digest(digest.hex(), digest_hex)


def issue_token(username: str, role: str) -> str:
    s = get_settings()
    payload = {
        "sub": username,
        "role": role,
        "exp": datetime.now(UTC) + timedelta(minutes=s.token_ttl_minutes),
    }
    return jwt.encode(payload, s.secret_key, algorithm="HS256")


def read_token(token: str) -> dict:
    return jwt.decode(token, get_settings().secret_key, algorithms=["HS256"])


def _fernet() -> Fernet:
    key = hashlib.sha256(("box:" + get_settings().secret_key).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def seal(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode()).decode() if plaintext else ""


def unseal(ciphertext: str) -> str:
    return _fernet().decrypt(ciphertext.encode()).decode() if ciphertext else ""


_ASSIGNMENT = re.compile(
    r"(?i)\b(api_?key|secret_?key|secretkey|apikey|password|sessionkey|signature)(\"?\s*[=:]\s*\"?)([^\s\"&,]+)"
)


def mask(text: str, secrets: tuple[str, ...] = ()) -> str:
    """Scrub a log line before it is stored or streamed.

    Two layers: exact replacement of the secrets known to be in play for this
    job, then a pattern for anything shaped like a credential assignment, in
    case a provider error echoes a request back.
    """
    for secret in secrets:
        if secret and len(secret) >= 6:
            text = text.replace(secret, "***")
    return _ASSIGNMENT.sub(lambda m: f"{m.group(1)}{m.group(2)}***", text)

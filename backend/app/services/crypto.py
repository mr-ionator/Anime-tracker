"""Encryption of third-party tokens at rest, plus password and session-token hashing."""

import base64
import hashlib
import logging
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from cryptography.fernet import Fernet, InvalidToken

from app.config import get_settings

log = logging.getLogger(__name__)
_hasher = PasswordHasher()
_fernet: Fernet | None = None


def _get_fernet() -> Fernet:
    global _fernet
    if _fernet is None:
        key = get_settings().encryption_key
        if not key:
            if get_settings().environment == "production":
                raise RuntimeError("ENCRYPTION_KEY must be set in production")
            # Dev fallback: derive a stable key so local data survives restarts. Never use in production.
            log.warning("ENCRYPTION_KEY not set; using an insecure development key")
            key = base64.urlsafe_b64encode(hashlib.sha256(b"anime-tracker-dev-key").digest()).decode()
        _fernet = Fernet(key.encode())
    return _fernet


def encrypt(value: str) -> str:
    return _get_fernet().encrypt(value.encode()).decode()


def decrypt(value: str) -> str:
    try:
        return _get_fernet().decrypt(value.encode()).decode()
    except InvalidToken as exc:  # key rotated or corrupted
        raise ValueError("Could not decrypt stored token") from exc


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    if not password_hash:
        return False
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def new_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()

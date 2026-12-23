"""凭据、JWT 与 Provider 密钥加密。"""

from __future__ import annotations

import base64
import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from cryptography.fernet import Fernet, InvalidToken

from .config import settings
from .errors import error

_hasher = PasswordHasher()


def _fernet() -> Fernet:
    digest = hashlib.sha256(settings.picko_secret_key.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(raw: str) -> str:
    return _fernet().encrypt(raw.encode("utf-8")).decode("utf-8")


def decrypt_secret(cipher: str) -> str:
    try:
        return _fernet().decrypt(cipher.encode("utf-8")).decode("utf-8")
    except InvalidToken:
        raise error("CONFLICT", "凭证无法解密，请重新录入", "CREDENTIAL-DECRYPT") from None


def hash_password(password: str) -> str:
    if len(password) < 8:
        raise error("VALIDATION_FAILED", "口令长度至少 8 位", "PASSWORD-TOO-SHORT")
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except VerifyMismatchError:
        return False


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def issue_access_token(user_id: uuid.UUID, scopes: list[str] | None = None) -> tuple[str, datetime]:
    expires_at = datetime.now(UTC) + timedelta(seconds=settings.picko_access_token_ttl_seconds)
    payload = {
        "sub": str(user_id),
        "scopes": scopes or ["picko:user"],
        "jti": str(uuid.uuid4()),
        "iat": int(datetime.now(UTC).timestamp()),
        "exp": int(expires_at.timestamp()),
        "iss": "dsh-rh/picko",
    }
    return jwt.encode(payload, settings.picko_jwt_secret, algorithm="HS256"), expires_at


def decode_access_token(raw: str) -> dict:
    try:
        return jwt.decode(raw, settings.picko_jwt_secret, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise error("UNAUTHENTICATED", "访问令牌已过期", "TOKEN-EXPIRED") from None
    except jwt.PyJWTError:
        raise error("UNAUTHENTICATED", "访问令牌无效", "TOKEN-INVALID") from None


def new_refresh_token() -> str:
    return secrets.token_urlsafe(48)

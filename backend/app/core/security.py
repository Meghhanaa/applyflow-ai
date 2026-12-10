from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings


def hash_password(password: str) -> str:
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:
        return False


def create_access_token(user_id: str, email: str, role: str = "candidate") -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "email": email,
        "role": role,
        "iat": now,
        "exp": now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.JWT_ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any] | None:
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=[settings.JWT_ALGORITHM])
    except jwt.PyJWTError:
        return None


class FieldEncryptor:
    """Encrypts and decrypts sensitive PII and credentials at rest using Fernet (AES-128-CBC + HMAC-SHA256)."""

    def __init__(self, key: str | None = None):
        raw_key = (key or settings.encryption_key).encode("utf-8")
        self._fernet = Fernet(raw_key)

    def encrypt_str(self, plaintext: str | None) -> str | None:
        if plaintext is None or plaintext == "":
            return None
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")

    def decrypt_str(self, ciphertext: str | None) -> str | None:
        if not ciphertext:
            return None
        try:
            return self._fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
        except InvalidToken:
            return None

    def encrypt_json(self, data: dict[str, Any] | list[Any] | None) -> str | None:
        if data is None:
            return None
        return self.encrypt_str(json.dumps(data, ensure_ascii=False))

    def decrypt_json(self, ciphertext: str | None, default: Any = None) -> Any:
        if not ciphertext:
            return {} if default is None else default
        raw = self.decrypt_str(ciphertext)
        if not raw:
            return {} if default is None else default
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {} if default is None else default


encryptor = FieldEncryptor()


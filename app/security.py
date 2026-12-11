"""Хешування паролів (bcrypt) та JWT."""
import re
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

from .config import settings

ALGORITHM = "HS256"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def hash_password(password: str) -> str:
    # bcrypt враховує лише перші 72 байти; довжину паролю обмежено валідацією
    return bcrypt.hashpw(password.encode()[:72], bcrypt.gensalt()).decode()


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode()[:72], password_hash.encode())
    except ValueError:
        return False


def validate_password(password: str) -> str | None:
    """Повертає текст помилки або None, якщо пароль припустимий."""
    if not 8 <= len(password) <= 64:
        return "Пароль має містити від 8 до 64 символів."
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        return "Пароль має містити хоча б одну літеру та одну цифру."
    return None


def validate_email(email: str) -> bool:
    return len(email) <= 255 and bool(EMAIL_RE.match(email))


def create_access_token(user_id: int) -> str:
    exp = datetime.now(timezone.utc) + timedelta(minutes=settings.access_token_minutes)
    return jwt.encode({"sub": str(user_id), "exp": exp}, settings.secret_key, algorithm=ALGORITHM)


def decode_access_token(token: str) -> int | None:
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM])
        return int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None

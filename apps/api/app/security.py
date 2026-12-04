"""Self-hosted auth (DECISIONS D-007): Argon2id password hashing, HS256 JWT, httpOnly cookie + CSRF."""

from __future__ import annotations

import hmac
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, Request, Response
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.errors import AppError
from app.models import User

ACCESS_COOKIE = "sm_access"
CSRF_COOKIE = "sm_csrf"
CSRF_HEADER = "x-csrf-token"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
_JWT_ALG = "HS256"
_hasher = PasswordHasher()
# Pre-computed hash used to equalise timing when the email does not exist.
_DUMMY_HASH = _hasher.hash("timing-equaliser-password")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def burn_password_check(password: str) -> None:
    verify_password(_DUMMY_HASH, password)


def create_access_token(user_id: uuid.UUID) -> tuple[str, datetime]:
    s = get_settings()
    exp = datetime.now(UTC) + timedelta(minutes=s.access_token_ttl_minutes)
    payload = {"sub": str(user_id), "exp": exp, "iat": datetime.now(UTC), "typ": "access"}
    return jwt.encode(payload, s.jwt_secret, algorithm=_JWT_ALG), exp


def decode_access_token(token: str) -> uuid.UUID:
    try:
        payload = jwt.decode(
            token, get_settings().jwt_secret, algorithms=[_JWT_ALG], options={"require": ["exp", "sub"]}
        )
        if payload.get("typ") != "access":
            raise AppError(401, "UNAUTHENTICATED", "Invalid token")
        return uuid.UUID(payload["sub"])
    except (jwt.PyJWTError, ValueError):
        raise AppError(401, "UNAUTHENTICATED", "Invalid or expired token") from None


def set_auth_cookies(response: Response, token: str, expires: datetime) -> None:
    s = get_settings()
    max_age = int((expires - datetime.now(UTC)).total_seconds())
    response.set_cookie(
        ACCESS_COOKIE, token, max_age=max_age, httponly=True, secure=s.cookie_secure, samesite="lax", path="/"
    )
    response.set_cookie(
        CSRF_COOKIE,
        secrets.token_urlsafe(32),
        max_age=max_age,
        httponly=False,
        secure=s.cookie_secure,
        samesite="lax",
        path="/",
    )


def clear_auth_cookies(response: Response) -> None:
    response.delete_cookie(ACCESS_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        user_id = decode_access_token(auth[7:].strip())
    else:
        token = request.cookies.get(ACCESS_COOKIE)
        if not token:
            raise AppError(401, "UNAUTHENTICATED", "Authentication required")
        user_id = decode_access_token(token)
        if request.method not in SAFE_METHODS:
            cookie_csrf = request.cookies.get(CSRF_COOKIE, "")
            header_csrf = request.headers.get(CSRF_HEADER, "")
            if not cookie_csrf or not hmac.compare_digest(cookie_csrf, header_csrf):
                raise AppError(403, "CSRF_FAILED", "Missing or invalid CSRF token")
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise AppError(401, "UNAUTHENTICATED", "User not found or inactive")
    return user

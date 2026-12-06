"""Autentikasi & RBAC (superadmin, admin, analyst) berbasis stdlib Python:
- Password hashing: PBKDF2-HMAC-SHA256 + salt acak 16-byte
- Session token: HMAC-SHA256 signed base64url payload dengan masa berlaku 24 jam
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from datetime import datetime, timezone

from fastapi import HTTPException, Request

from .models import User

VALID_ROLES = ("superadmin", "admin", "analyst")
TOKEN_TTL_SECONDS = int(os.environ.get("AUTH_TOKEN_TTL_S", str(24 * 3600)))
_SECRET = os.environ.get("OSINT_AUTH_SECRET", "osint-dashboard-local-secret-v1-change-in-prod").encode("utf-8")

DEFAULT_USERS = [
    ("superadmin", "Super Administrator", "SuperAdmin#2026", "superadmin"),
    ("admin", "Administrator Operasional", "Admin#2026", "admin"),
    ("analyst", "Analis OSINT", "Analyst#2026", "analyst"),
]


def hash_password(password: str, salt: bytes | None = None) -> str:
    s = salt or secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), s, 120_000)
    return f"pbkdf2_sha256${base64.urlsafe_b64encode(s).decode()}${base64.urlsafe_b64encode(dk).decode()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        alg, s_b64, dk_b64 = stored_hash.split("$", 2)
        if alg != "pbkdf2_sha256":
            return False
        salt = base64.urlsafe_b64decode(s_b64.encode())
        expected = base64.urlsafe_b64decode(dk_b64.encode())
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120_000)
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def _b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64u_dec(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def create_token(user: User) -> str:
    payload = {
        "uid": user.id,
        "sub": user.username,
        "role": user.role,
        "exp": int(time.time()) + TOKEN_TTL_SECONDS,
    }
    raw = _b64u(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = _b64u(hmac.new(_SECRET, raw.encode("ascii"), hashlib.sha256).digest())
    return f"{raw}.{sig}"


def decode_token(token: str) -> dict | None:
    try:
        raw, sig = token.split(".", 1)
        expected = _b64u(hmac.new(_SECRET, raw.encode("ascii"), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(_b64u_dec(raw).decode("utf-8"))
        if payload.get("exp", 0) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


def seed_default_users(session) -> int:
    """Buat akun default (superadmin, admin, analyst) bila tabel users masih kosong."""
    if session.query(User).count() > 0:
        return 0
    for username, full_name, pwd, role in DEFAULT_USERS:
        session.add(User(
            username=username,
            full_name=full_name,
            password_hash=hash_password(pwd),
            role=role,
            active=1,
            created_at=datetime.now(timezone.utc),
        ))
    session.commit()
    return len(DEFAULT_USERS)


def extract_bearer(request: Request) -> str | None:
    auth = request.headers.get("authorization") or ""
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return None


def get_current_user(request: Request, session) -> User | None:
    token = extract_bearer(request)
    if not token:
        return None
    payload = decode_token(token)
    if not payload:
        return None
    user = session.get(User, payload.get("uid"))
    if user is None or not user.active:
        return None
    return user


def require_roles(request: Request, session, allowed_roles: tuple[str, ...]) -> User | None:
    """Enforce RBAC bila AUTH_ENFORCE=1 (default aktif di produksi; bisa 0 saat test non-auth)."""
    if os.environ.get("AUTH_ENFORCE", "1") != "1":
        return None
    user = get_current_user(request, session)
    if user is None:
        raise HTTPException(401, "Sesi login diperlukan atau sudah berakhir")
    if user.role not in allowed_roles:
        raise HTTPException(403, f"Akses ditolak: fitur ini memerlukan role {' / '.join(allowed_roles)}")
    return user


def user_to_dict(u: User) -> dict:
    return {
        "id": u.id,
        "username": u.username,
        "full_name": u.full_name,
        "role": u.role,
        "active": bool(u.active),
        "created_at": u.created_at.isoformat() if u.created_at else None,
        "last_login": u.last_login.isoformat() if u.last_login else None,
    }

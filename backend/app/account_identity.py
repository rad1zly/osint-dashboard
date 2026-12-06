"""Resolve labels from source fields while keeping platform IDs as stable lookup keys."""
from sqlalchemy import or_


def readable_name(value: str | None) -> str | None:
    value = value.strip() if isinstance(value, str) else ""
    return value if any(char.isalpha() for char in value) else None


def account_identity(handle: str | None, display_name: str | None) -> dict:
    public_handle = readable_name(handle)
    label = public_handle or readable_name(display_name)
    return {"label": label or "Nama akun belum tersedia", "public_handle": public_handle, "has_name": bool(label)}


def has_readable_identity(session, *columns):
    pattern = "[[:alpha:]]" if session.bind.dialect.name == "postgresql" else r"[^\W\d_]"
    return or_(*(column.regexp_match(pattern) for column in columns))

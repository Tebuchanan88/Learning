"""One place for the time, so tests can move it."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

_offset = timedelta(0)


def utcnow() -> datetime:
    return datetime.now(timezone.utc) + _offset


def now() -> str:
    """UTC timestamp as sortable text, millisecond precision."""
    t = utcnow()
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def today() -> date:
    return utcnow().date()


def parse(ts: str) -> datetime:
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)


def advance(**kwargs) -> None:
    """Tests only: move the clock forward."""
    global _offset
    _offset += timedelta(**kwargs)


def reset() -> None:
    global _offset
    _offset = timedelta(0)


def is_iso_date(value: str) -> bool:
    try:
        return date.fromisoformat(value).isoformat() == value
    except (TypeError, ValueError):
        return False


def plain_date(value: str) -> str:
    """'2026-12-24' or a timestamp -> '24 Dec 2026'. Unknown input is returned as it is."""
    try:
        d = date.fromisoformat(value[:10])
    except (TypeError, ValueError):
        return value or ""
    return f"{d.day} {d.strftime('%b %Y')}"

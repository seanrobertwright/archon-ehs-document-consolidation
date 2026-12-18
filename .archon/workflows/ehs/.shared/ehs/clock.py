"""The single date and time helper for the engine.

Every timestamp the engine writes is UTC RFC 3339. Content dates found inside
documents are wall-clock calendar dates with no zone; they are kept as
``YYYY-MM-DD`` digits and never converted through local time. No other module
parses or formats dates.
"""

from __future__ import annotations

import os
import re
from datetime import date, datetime, timezone
from email.utils import format_datetime, parsedate_to_datetime

_FIXED = os.environ.get("EHS_FIXED_NOW")  # tests pin the clock for determinism

_ISO_DATE = re.compile(r"\b(19[89]\d|20[0-4]\d)-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])\b")
_US_DATE = re.compile(r"\b(0?[1-9]|1[0-2])/(0?[1-9]|[12]\d|3[01])/(19[89]\d|20[0-4]\d)\b")


def now_utc() -> datetime:
    if _FIXED:
        return parse_utc(_FIXED)
    return datetime.now(timezone.utc).replace(microsecond=0)


def now_iso() -> str:
    return to_iso(now_utc())


def to_iso(value: datetime) -> str:
    if value.tzinfo is None:
        raise ValueError("refusing a naive datetime; every engine timestamp is UTC")
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_utc(text: str) -> datetime:
    """Parse an RFC 3339 instant. A string without a zone is rejected."""
    cleaned = text.strip().replace("Z", "+00:00")
    value = datetime.fromisoformat(cleaned)
    if value.tzinfo is None:
        raise ValueError(f"timestamp has no zone: {text!r}")
    return value.astimezone(timezone.utc)


def from_epoch(seconds: float) -> str:
    """File-system timestamps are epoch seconds, so they are unambiguous UTC."""
    return to_iso(datetime.fromtimestamp(seconds, tz=timezone.utc))


_FILETIME_EPOCH_OFFSET = 11_644_473_600  # seconds from 1601-01-01 to 1970-01-01


def filetime_header(value: int) -> str | None:
    """An Outlook FILETIME (100 ns ticks since 1601, always UTC) as an RFC 2822 Date header.

    Returns None for zero, the "no date" sentinel, or a value outside 1980-2100.
    """
    if value <= 0 or value >= 0x7FFFFFFFFFFFFFFF:
        return None
    seconds = value / 10_000_000 - _FILETIME_EPOCH_OFFSET
    if not (315_532_800 <= seconds <= 4_102_444_800):
        return None
    return format_datetime(datetime.fromtimestamp(int(seconds), tz=timezone.utc))


def email_date(header: str | None) -> str | None:
    """Return the calendar date an email header states, in the sender's own zone.

    A header without a zone is treated as UTC wall-clock digits.
    """
    if not header:
        return None
    try:
        value = parsedate_to_datetime(header)
    except (TypeError, ValueError, IndexError):
        return None
    if value is None:
        return None
    return value.date().isoformat()


def content_dates(text: str) -> list[str]:
    """Calendar dates written inside document text, as YYYY-MM-DD digits."""
    found: list[str] = []
    for match in _ISO_DATE.finditer(text):
        found.append(match.group(0))
    for match in _US_DATE.finditer(text):
        month, day, year = (int(match.group(i)) for i in (1, 2, 3))
        try:
            found.append(date(year, month, day).isoformat())
        except ValueError:
            continue
    return found


def year_of(calendar_date: str | None) -> str | None:
    if not calendar_date:
        return None
    return calendar_date[:4] if re.fullmatch(r"\d{4}-\d{2}-\d{2}", calendar_date) else None


def is_stale(stale_after: str | None) -> bool | None:
    """True when stale, False when fresh, None when the value is malformed."""
    if not stale_after:
        return False
    try:
        return now_utc() >= parse_utc(stale_after)
    except ValueError:
        return None

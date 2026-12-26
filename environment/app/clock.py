# SPDX-License-Identifier: MIT
"""Deterministic UTC virtual clock for offline clearing and testing."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta

DEFAULT_CLOCK_ISO = "2026-03-01T00:00:00+00:00"


def parse_utc(raw: datetime | str) -> datetime:
    """Parse an ISO-8601 timestamp or aware datetime into UTC."""
    if isinstance(raw, datetime):
        if raw.tzinfo is None:
            raise ValueError("Naive datetime is prohibited; supply timezone-aware UTC timestamp")
        return raw.astimezone(UTC)
    if isinstance(raw, str):
        text = raw.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            raise ValueError(f"Naive ISO-8601 timestamp is prohibited: {raw!r}")
        return dt.astimezone(UTC)
    raise TypeError(f"Unsupported timestamp type: {type(raw).__name__}")


class VirtualClock:
    """Deterministic monotonic UTC clock decoupled from host wall-clock time."""

    def __init__(self, initial: datetime | str | None = None) -> None:
        source = (
            initial
            if initial is not None
            else os.environ.get("CLEARING_CLOCK_ISO", DEFAULT_CLOCK_ISO)
        )
        self._current = parse_utc(source)

    def now(self) -> datetime:
        return self._current

    def advance_days(self, days: int) -> datetime:
        if days < 0:
            raise ValueError("VirtualClock cannot move backwards via advance_days")
        self._current = self._current + timedelta(days=days)
        return self._current

    def advance_hours(self, hours: int) -> datetime:
        if hours < 0:
            raise ValueError("VirtualClock cannot move backwards via advance_hours")
        self._current = self._current + timedelta(hours=hours)
        return self._current

    def set(self, target: datetime | str, *, allow_rewind: bool = False) -> datetime:
        parsed = parse_utc(target)
        if not allow_rewind and parsed < self._current:
            raise ValueError(
                f"Clock rewind rejected: {parsed.isoformat()} < {self._current.isoformat()}"
            )
        self._current = parsed
        return self._current

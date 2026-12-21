"""Utilidades pequenas compartidas por los chequeos."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from fnmatch import fnmatchcase
from typing import Iterable


def as_utc(value: datetime) -> datetime:
    """Convierte a UTC con zona horaria (si viene sin zona, se asume UTC)."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def fmt_date(value: datetime) -> str:
    return as_utc(value).strftime("%Y-%m-%d")


def fmt_datetime(value: datetime) -> str:
    return as_utc(value).strftime("%Y-%m-%d %H:%M UTC")


def format_duration(delta: timedelta) -> str:
    """'2 d 3 h', '3 h 20 min' o '15 min'."""
    total_minutes = max(int(delta.total_seconds() // 60), 0)
    days, rest = divmod(total_minutes, 1440)
    hours, minutes = divmod(rest, 60)
    if days:
        return f"{days} d {hours} h"
    if hours:
        return f"{hours} h {minutes} min"
    return f"{minutes} min"


def days_until(target: datetime, now: datetime) -> int:
    """Dias enteros (hacia abajo) hasta `target`; negativo si ya paso."""
    seconds = (as_utc(target) - as_utc(now)).total_seconds()
    return int(seconds // 86400)


def truncate(text: str, limit: int = 170) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def matches_any(name: str, patterns: Iterable[str]) -> bool:
    """Coincidencia glob (sensible a mayusculas) contra una lista de patrones."""
    return any(fnmatchcase(name, p) for p in patterns)


def passes_filter(name: str, include: Iterable[str], exclude: Iterable[str]) -> bool:
    include = list(include) or ["*"]
    return matches_any(name, include) and not matches_any(name, exclude)

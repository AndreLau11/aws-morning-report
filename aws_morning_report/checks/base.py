"""Piezas comunes de los chequeos."""

from __future__ import annotations

from typing import Callable, TypeVar

from ..models import Finding, Level
from ..util import truncate

T = TypeVar("T")


def attempt(
    findings: list[Finding],
    label: str,
    fn: Callable[[], T],
    soft: bool = False,
) -> T | None:
    """Ejecuta `fn`; si falla deja un hallazgo 'no verificable' y sigue con el resto.

    - normal: amarillo (no sabemos si esta bien, hay que mirarlo).
    - soft (regiones extra): verde informativo, para no ensuciar el semaforo.
    """
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001 - un chequeo nunca debe tumbar al resto
        level = Level.GREEN if soft else Level.YELLOW
        findings.append(Finding(level, f"no verificable ({label}): {truncate(f'{type(exc).__name__}: {exc}')}", label))
        return None

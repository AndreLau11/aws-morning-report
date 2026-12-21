"""Registro de chequeos. Para agregar uno: crear el modulo con NAME, TITLE, DEFAULTS y run(), y registrarlo aqui."""

from __future__ import annotations

from types import ModuleType

from . import alarms, asg, backup, certs

REGISTRY: dict[str, ModuleType] = {m.NAME: m for m in (asg, alarms, backup, certs)}

__all__ = ["REGISTRY"]

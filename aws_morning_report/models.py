"""Modelos de datos: niveles de semaforo, hallazgos y resultados."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Iterable


class Level(str, Enum):
    """Nivel de semaforo. GRAY = sin datos (sin sesion / credenciales vencidas)."""

    GREEN = "green"
    YELLOW = "yellow"
    RED = "red"
    GRAY = "gray"

    @property
    def emoji(self) -> str:
        return _EMOJI[self]

    @property
    def rank(self) -> int:
        return _RANK[self]


_EMOJI = {
    Level.GREEN: "\U0001F7E2",
    Level.YELLOW: "\U0001F7E1",
    Level.RED: "\U0001F534",
    Level.GRAY: "⚪",
}
_RANK = {Level.GRAY: -1, Level.GREEN: 0, Level.YELLOW: 1, Level.RED: 2}


def worst(levels: Iterable[Level]) -> Level:
    """El peor nivel (rojo > amarillo > verde). Ignora gris; vacio -> verde."""
    result = Level.GREEN
    for level in levels:
        if level is Level.GRAY:
            continue
        if level.rank > result.rank:
            result = level
    return result


@dataclass(frozen=True)
class Finding:
    """Una observacion concreta: un recurso con su nivel y un texto legible."""

    level: Level
    message: str
    resource: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"level": self.level.value, "resource": self.resource, "message": self.message}


@dataclass
class CheckResult:
    """Resultado de un chequeo para un entorno."""

    name: str
    title: str
    summary: str = ""
    findings: list[Finding] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def level(self) -> Level:
        return worst(f.level for f in self.findings)

    def problems(self) -> list[Finding]:
        """Hallazgos que no son verdes, del mas grave al menos grave."""
        bad = [f for f in self.findings if f.level in (Level.RED, Level.YELLOW)]
        return sorted(bad, key=lambda f: -f.level.rank)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "title": self.title,
            "level": self.level.value,
            "summary": self.summary,
            "meta": self.meta,
            "findings": [f.to_dict() for f in self.findings],
        }


@dataclass
class EnvReport:
    """Resultado de un entorno: sesion + chequeos."""

    name: str
    region: str = ""
    account: str = ""
    error: str = ""  # no vacio => sin sesion / sin credenciales (nivel GRAY)
    checks: list[CheckResult] = field(default_factory=list)
    seconds: float = 0.0

    @property
    def level(self) -> Level:
        if self.error:
            return Level.GRAY
        return worst(c.level for c in self.checks)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "level": self.level.value,
            "region": self.region,
            "account": self.account,
            "error": self.error,
            "seconds": round(self.seconds, 1),
            "checks": [c.to_dict() for c in self.checks],
        }


@dataclass
class Report:
    """Resultado completo de una corrida."""

    generated_at: datetime
    envs: list[EnvReport] = field(default_factory=list)

    @property
    def level(self) -> Level:
        return worst(e.level for e in self.envs)

    @property
    def exit_code(self) -> int:
        """1 si hay algun rojo; 2 si no hay rojo pero algun entorno quedo sin datos; 0 en otro caso."""
        if any(e.level is Level.RED for e in self.envs):
            return 1
        if any(e.level is Level.GRAY for e in self.envs):
            return 2
        return 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "generated_at": self.generated_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "overall": self.level.value,
            "exit_code": self.exit_code,
            "environments": [e.to_dict() for e in self.envs],
        }

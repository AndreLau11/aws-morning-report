"""Carga y validacion de la configuracion (YAML)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

DEFAULT_CHECKS = ["asg", "alarms", "backup", "certs"]


class ConfigError(ValueError):
    """Configuracion invalida o ilegible."""


@dataclass
class EnvConfig:
    """Un entorno a revisar: un perfil/cuenta y una o mas regiones."""

    name: str
    profile: str | None = None
    region: str = "us-east-1"
    extra_regions: list[str] = field(default_factory=list)
    checks: list[str] = field(default_factory=lambda: list(DEFAULT_CHECKS))
    overrides: dict[str, dict[str, Any]] = field(default_factory=dict)  # opciones por chequeo

    @property
    def regions(self) -> list[str]:
        seen: list[str] = []
        for r in [self.region, *self.extra_regions]:
            if r and r not in seen:
                seen.append(r)
        return seen

    def options_for(self, check: str, defaults: dict[str, Any]) -> dict[str, Any]:
        """Opciones del chequeo: defaults del modulo < `defaults:` globales < las del entorno."""
        merged = dict(defaults)
        merged.update(self.overrides.get(check, {}))
        return merged


@dataclass
class Config:
    environments: list[EnvConfig]
    workers: int = 4
    max_findings: int = 10  # lineas de detalle por chequeo en el Markdown (el JSON las trae todas)

    def select(self, names: list[str] | None) -> list[EnvConfig]:
        """Filtra por nombre de entorno; error si alguno no existe."""
        if not names:
            return list(self.environments)
        known = {e.name: e for e in self.environments}
        missing = [n for n in names if n not in known]
        if missing:
            raise ConfigError(
                "entorno(s) no definido(s): " + ", ".join(missing) + " (definidos: " + ", ".join(known) + ")"
            )
        return [known[n] for n in names]


def _as_list(value: Any, where: str) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return list(value)
    raise ConfigError(f"{where}: se esperaba una lista de textos")


def parse_config(data: Any, known_checks: list[str] | None = None) -> Config:
    """Convierte el dict leido del YAML en `Config`, validando lo basico."""
    if not isinstance(data, dict):
        raise ConfigError("el archivo de configuracion debe ser un mapa YAML")
    envs_raw = data.get("environments")
    if not isinstance(envs_raw, dict) or not envs_raw:
        raise ConfigError("falta la seccion 'environments' (al menos un entorno)")

    defaults = data.get("defaults") or {}
    if not isinstance(defaults, dict):
        raise ConfigError("'defaults' debe ser un mapa")
    check_names = known_checks if known_checks is not None else DEFAULT_CHECKS

    def check_opts(raw: dict[str, Any], where: str) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for name in check_names:
            if name in raw:
                if not isinstance(raw[name], dict):
                    raise ConfigError(f"{where}.{name}: debe ser un mapa de opciones")
                out[name] = dict(raw[name])
        return out

    default_opts = check_opts(defaults, "defaults")
    envs: list[EnvConfig] = []
    for name, raw in envs_raw.items():
        raw = raw or {}
        if not isinstance(raw, dict):
            raise ConfigError(f"environments.{name}: debe ser un mapa")
        checks = _as_list(raw.get("checks", defaults.get("checks", DEFAULT_CHECKS)), f"environments.{name}.checks")
        unknown = [c for c in checks if c not in check_names]
        if unknown:
            raise ConfigError(f"environments.{name}: chequeo(s) desconocido(s): {', '.join(unknown)}")
        overrides: dict[str, dict[str, Any]] = {k: dict(v) for k, v in default_opts.items()}
        for check, opts in check_opts(raw, f"environments.{name}").items():
            overrides.setdefault(check, {}).update(opts)
        profile = raw.get("profile", defaults.get("profile"))
        envs.append(
            EnvConfig(
                name=str(name),
                profile=str(profile) if profile else None,
                region=str(raw.get("region", defaults.get("region", "us-east-1"))),
                extra_regions=_as_list(raw.get("extra_regions", defaults.get("extra_regions")), f"environments.{name}.extra_regions"),
                checks=checks,
                overrides=overrides,
            )
        )

    report_cfg = data.get("report") or {}
    try:
        workers = int(data.get("workers", 4))
        max_findings = int(report_cfg.get("max_findings", 10))
    except (TypeError, ValueError) as exc:
        raise ConfigError("'workers' y 'report.max_findings' deben ser numeros") from exc
    return Config(environments=envs, workers=max(workers, 1), max_findings=max(max_findings, 1))


def load_config(path: str | Path, known_checks: list[str] | None = None) -> Config:
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError(f"no se pudo leer {path}: {exc}") from exc
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"YAML invalido en {path}: {exc}") from exc
    return parse_config(data, known_checks)

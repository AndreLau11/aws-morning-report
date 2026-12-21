"""Orquesta la corrida: un entorno por hilo, cada chequeo aislado de los demas."""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Callable

from .checks import REGISTRY
from .checks.base import attempt
from .config import Config, EnvConfig
from .models import CheckResult, EnvReport, Finding, Report
from .session import Context, SessionUnavailable, open_context
from .util import truncate

ContextFactory = Callable[[EnvConfig], Context]


def run_env(env: EnvConfig, now: datetime, factory: ContextFactory = open_context) -> EnvReport:
    """Revisa un entorno. Si no hay sesion lo marca en gris y no ejecuta chequeos."""
    started = time.monotonic()
    report = EnvReport(name=env.name, region=env.region)
    try:
        ctx = factory(env)
    except SessionUnavailable as exc:
        report.error = str(exc)
        report.seconds = time.monotonic() - started
        return report
    report.account = ctx.account

    for name in env.checks:
        module = REGISTRY[name]
        opts = env.options_for(name, module.DEFAULTS)
        findings: list[Finding] = []
        result = attempt(findings, module.TITLE, lambda m=module, o=opts: m.run(ctx, o, now))
        if result is None:  # el chequeo entero fallo (no solo una llamada)
            result = CheckResult(name, module.TITLE, "no verificable", findings)
        report.checks.append(result)
    report.seconds = time.monotonic() - started
    return report


def run_all(
    config: Config,
    env_names: list[str] | None = None,
    now: datetime | None = None,
    factory: ContextFactory = open_context,
) -> Report:
    """Corre todos los entornos (o los indicados) en paralelo y devuelve el reporte, en orden de config."""
    now = now or datetime.now(timezone.utc)
    envs = config.select(env_names)
    with ThreadPoolExecutor(max_workers=min(config.workers, max(len(envs), 1))) as pool:
        futures = [pool.submit(_safe_run_env, e, now, factory) for e in envs]
        reports = [f.result() for f in futures]
    return Report(generated_at=now, envs=reports)


def _safe_run_env(env: EnvConfig, now: datetime, factory: ContextFactory) -> EnvReport:
    try:
        return run_env(env, now, factory)
    except Exception as exc:  # noqa: BLE001 - un entorno roto no debe tumbar al resto
        return EnvReport(name=env.name, region=env.region, error=truncate(f"error inesperado: {type(exc).__name__}: {exc}"))

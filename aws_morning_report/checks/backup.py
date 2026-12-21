"""AWS Backup: antiguedad del ultimo respaldo por recurso y jobs recientes fallidos.

Fuente: `list_protected_resources` (campo LastBackupTime) y `list_backup_jobs`.

Reglas:
- ultimo respaldo mas viejo que `max_age_hours`       -> amarillo
- ultimo respaldo mas viejo que `critical_age_hours`  -> rojo
- recurso protegido sin ningun respaldo                -> amarillo
- job FAILED/EXPIRED/ABORTED/PARTIAL/... en las ultimas `failed_jobs_hours` horas (y el
  ultimo job del recurso es ese) -> amarillo; si ademas el respaldo esta atrasado -> rojo
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from ..models import CheckResult, Finding, Level
from ..session import Context
from ..util import as_utc, fmt_datetime, passes_filter
from .base import attempt

NAME = "backup"
TITLE = "AWS Backup"

BAD_JOB_STATES = {"FAILED", "EXPIRED", "ABORTED", "PARTIAL", "COMPLETED_WITH_ISSUES"}

DEFAULTS: dict[str, Any] = {
    "max_age_hours": 26,
    "critical_age_hours": 72,
    "failed_jobs_hours": 24,
    "include": ["*"],  # patrones glob sobre el nombre del recurso
    "exclude": [],
    "resource_types": [],  # p. ej. ["EC2", "RDS", "DynamoDB"]; vacio = todos
}


def _name_of(resource: dict[str, Any]) -> str:
    name = resource.get("ResourceName")
    if name:
        return str(name)
    arn = str(resource.get("ResourceArn", "?"))
    return arn.replace(":", "/").split("/")[-1]


def _protected(client: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for page in client.get_paginator("list_protected_resources").paginate():
        out.extend(page.get("Results", []))
    return out


def _recent_jobs(client: Any, since: datetime) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for page in client.get_paginator("list_backup_jobs").paginate(ByCreatedAfter=since):
        out.extend(page.get("BackupJobs", []))
    return out


def failed_by_resource(jobs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Por recurso, su ultimo job si ese ultimo job fue malo (un exito posterior lo 'cura'). Pura."""
    latest: dict[str, dict[str, Any]] = {}
    for job in jobs:
        arn = job.get("ResourceArn")
        if not arn:
            continue
        if arn not in latest or as_utc(job["CreationDate"]) > as_utc(latest[arn]["CreationDate"]):
            latest[arn] = job
    return {arn: job for arn, job in latest.items() if job.get("State") in BAD_JOB_STATES}


def evaluate_resource(
    name: str,
    rtype: str,
    last_backup: datetime | None,
    now: datetime,
    max_age_h: float,
    critical_age_h: float,
    failed_job: dict[str, Any] | None = None,
) -> Finding:
    """Nivel de un recurso protegido. Pura."""
    label = f"{rtype} {name}".strip()
    if last_backup is None:
        level = Level.YELLOW
        text = f"{label}: sin ningun punto de recuperacion"
        stale = True
    else:
        age_h = (as_utc(now) - as_utc(last_backup)).total_seconds() / 3600
        level = Level.GREEN
        stale = age_h > max_age_h
        if age_h > critical_age_h:
            level = Level.RED
        elif stale:
            level = Level.YELLOW
        text = f"{label}: ultimo respaldo hace {age_h:.0f} h ({fmt_datetime(last_backup)})"
    if failed_job is not None:
        text += f"; job {failed_job.get('State')} ({fmt_datetime(failed_job['CreationDate'])})"
        message = failed_job.get("StatusMessage")
        if message:
            text += f" - {str(message)[:90]}"
        if stale:
            level = Level.RED
        elif level is Level.GREEN:
            level = Level.YELLOW
    return Finding(level, text, name)


def run(ctx: Context, opts: dict[str, Any], now: datetime) -> CheckResult:
    findings: list[Finding] = []
    revisados = 0
    atrasados = 0
    fallidos = 0
    since = as_utc(now) - timedelta(hours=float(opts["failed_jobs_hours"]))
    types = {t.upper() for t in opts["resource_types"]}

    for region in ctx.regions:
        soft = region != ctx.region
        client = ctx.client("backup", region)
        protected = attempt(findings, f"respaldos {region}", lambda c=client: _protected(c), soft=soft)
        jobs = attempt(findings, f"jobs {region}", lambda c=client: _recent_jobs(c, since), soft=soft)
        bad = failed_by_resource(jobs or [])
        seen_arns: set[str] = set()

        for res in protected or []:
            arn = str(res.get("ResourceArn", ""))
            rtype = str(res.get("ResourceType", ""))
            name = _name_of(res)
            if types and rtype.upper() not in types:
                continue
            if not passes_filter(name, opts["include"], opts["exclude"]):
                continue
            seen_arns.add(arn)
            revisados += 1
            finding = evaluate_resource(
                name, rtype, res.get("LastBackupTime"), now,
                float(opts["max_age_hours"]), float(opts["critical_age_hours"]), bad.get(arn),
            )
            if soft and finding.level is not Level.GREEN:
                finding = Finding(finding.level, finding.message + f" [{region}]", finding.resource)
            findings.append(finding)
            if finding.level is not Level.GREEN:
                atrasados += 1

        # jobs fallidos de recursos que ya no figuran como protegidos (o nunca tuvieron exito)
        for arn, job in bad.items():
            if arn in seen_arns:
                continue
            name = _name_of(job)
            rtype = str(job.get("ResourceType", ""))
            if (types and rtype.upper() not in types) or not passes_filter(name, opts["include"], opts["exclude"]):
                continue
            fallidos += 1
            text = f"job {job.get('State')}: {rtype} {name} ({fmt_datetime(job['CreationDate'])})"
            if job.get("StatusMessage"):
                text += f" - {str(job['StatusMessage'])[:90]}"
            if soft:
                text += f" [{region}]"
            findings.append(Finding(Level.YELLOW, text, name))

    summary = f"{revisados} recursos revisados, {atrasados} con problemas"
    if fallidos:
        summary += f"; {fallidos} job(s) fallido(s) sin recurso protegido"
    return CheckResult(NAME, TITLE, summary, findings, {"resources": revisados, "with_problems": atrasados})

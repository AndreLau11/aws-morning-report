"""Alarmas de CloudWatch en estado ALARM.

- Cada alarma en ALARM es amarilla; si su nombre coincide con `critical`, roja.
- Las alarmas que coinciden con `ignore` (p. ej. las de scale-in de Target Tracking) no
  cuentan para el semaforo; se informa cuantas se ignoraron.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from ..models import CheckResult, Finding, Level
from ..session import Context
from ..util import as_utc, fmt_datetime, format_duration, matches_any
from .base import attempt

NAME = "alarms"
TITLE = "Alarmas CloudWatch"

# Alarmas automaticas de Target Tracking que se disparan en operacion normal (scale-in).
DEFAULT_IGNORE = [
    "TargetTracking-*-AlarmLow-*",
    "TargetTracking-*-ProvisionedCapacityHigh*",
    "TargetTracking-*-ProvisionedCapacityLow*",
]

DEFAULTS: dict[str, Any] = {
    "ignore": DEFAULT_IGNORE,  # patrones glob; ojo: si lo defines, reemplaza esta lista
    "critical": [],  # patrones glob: una alarma que coincida se reporta en rojo
}


def _alarms_in_alarm(client: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    paginator = client.get_paginator("describe_alarms")
    for page in paginator.paginate(StateValue="ALARM", AlarmTypes=["MetricAlarm", "CompositeAlarm"]):
        found.extend(page.get("MetricAlarms", []))
        found.extend(page.get("CompositeAlarms", []))
    return found


def run(ctx: Context, opts: dict[str, Any], now: datetime) -> CheckResult:
    findings: list[Finding] = []
    ignored = 0
    counted = 0
    for region in ctx.regions:
        soft = region != ctx.region
        client = ctx.client("cloudwatch", region)
        alarms = attempt(findings, f"alarmas {region}", lambda c=client: _alarms_in_alarm(c), soft=soft)
        for alarm in alarms or []:
            name = alarm["AlarmName"]
            if matches_any(name, opts["ignore"]):
                ignored += 1
                continue
            counted += 1
            since = alarm.get("StateUpdatedTimestamp")
            text = f"{name} en ALARM"
            if since is not None:
                text += f" desde {fmt_datetime(since)} (hace {format_duration(as_utc(now) - as_utc(since))})"
            if soft:
                text += f" [{region}]"
            level = Level.RED if matches_any(name, opts["critical"]) else Level.YELLOW
            findings.append(Finding(level, text, name))
    summary = f"{counted} en ALARM (ignoradas: {ignored})"
    return CheckResult(NAME, TITLE, summary, findings, {"in_alarm": counted, "ignored": ignored})

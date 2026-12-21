"""Auto Scaling Groups: instancias InService vs deseadas y salud de los target groups.

Reglas (heredadas del script original, generalizadas):
- ASG con 0 instancias InService y capacidad deseada > 0  -> rojo
- ASG con menos InService que las deseadas                 -> amarillo
- Target group sin ningun target healthy (y con unhealthy) -> rojo
- Target group con targets unhealthy                       -> amarillo
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from ..models import CheckResult, Finding, Level
from ..session import Context
from ..util import passes_filter
from .base import attempt

NAME = "asg"
TITLE = "ASG / Target groups"
DEFAULTS: dict[str, Any] = {
    "include": ["*"],  # patrones glob sobre el nombre del ASG
    "exclude": [],
    "check_target_health": True,
}


def evaluate_group(
    name: str,
    group: dict[str, Any],
    target_health: dict[str, list[dict[str, str]]] | None = None,
) -> Finding:
    """Evalua un ASG (dict de `describe_auto_scaling_groups`) y su salud de TG. Funcion pura.

    `target_health`: {arn_tg: [{"id": ..., "state": ..., "reason": ...}, ...]}
    """
    instances = group.get("Instances", [])
    in_service = sum(1 for i in instances if i.get("LifecycleState") == "InService")
    standby = sum(1 for i in instances if str(i.get("LifecycleState", "")).startswith("Standby"))
    desired = int(group.get("DesiredCapacity", 0))

    level = Level.GREEN
    if in_service < desired:
        level = Level.RED if in_service == 0 else Level.YELLOW
    text = f"{name} {in_service}/{desired} InService"
    if standby:
        text += f", {standby} Standby"

    if target_health:
        healthy = sum(1 for t in _flat(target_health) if t["state"] == "healthy")
        unhealthy = [t for t in _flat(target_health) if t["state"] == "unhealthy"]
        text += f", TG {healthy} healthy"
        if unhealthy:
            sample = "; ".join(f"{t['id']} {t['reason']}".strip() for t in unhealthy[:3])
            text += f", {len(unhealthy)} unhealthy ({sample})"
            if healthy == 0:
                level = Level.RED
            elif level is Level.GREEN:
                level = Level.YELLOW
    return Finding(level, text, name)


def _flat(target_health: dict[str, list[dict[str, str]]]) -> list[dict[str, str]]:
    return [t for targets in target_health.values() for t in targets]


def _groups(client: Any) -> list[dict[str, Any]]:
    groups: list[dict[str, Any]] = []
    for page in client.get_paginator("describe_auto_scaling_groups").paginate():
        groups.extend(page["AutoScalingGroups"])
    return groups


def _health_of(elb: Any, tg_arn: str) -> list[dict[str, str]]:
    resp = elb.describe_target_health(TargetGroupArn=tg_arn)
    out = []
    for d in resp.get("TargetHealthDescriptions", []):
        health = d.get("TargetHealth", {})
        out.append(
            {
                "id": str(d.get("Target", {}).get("Id", "?")),
                "state": str(health.get("State", "")),
                "reason": str(health.get("Reason", "")),
            }
        )
    return out


def run(ctx: Context, opts: dict[str, Any], now: datetime) -> CheckResult:
    findings: list[Finding] = []
    asg_client = ctx.client("autoscaling")
    groups = attempt(findings, "ASG", lambda: _groups(asg_client))

    if groups is not None:
        selected = [g for g in groups if passes_filter(g["AutoScalingGroupName"], opts["include"], opts["exclude"])]
        elb = ctx.client("elbv2") if opts["check_target_health"] else None
        evaluated: list[Finding] = []
        for g in selected:
            name = g["AutoScalingGroupName"]
            health: dict[str, list[dict[str, str]]] = {}
            if elb is not None:
                for arn in g.get("TargetGroupARNs", []):
                    got = attempt(findings, f"salud TG de {name}", lambda arn=arn: _health_of(elb, arn))
                    if got is not None:
                        health[arn] = got
            finding = evaluate_group(name, g, health)
            findings.append(finding)
            evaluated.append(finding)
        bad = sum(1 for f in evaluated if f.level is not Level.GREEN)
        summary = f"{len(selected)} ASG revisados, {bad} con problemas" if selected else "sin ASG que revisar"
    else:
        summary = "no verificable"
    return CheckResult(NAME, TITLE, summary, findings, {"groups": len(groups or [])})

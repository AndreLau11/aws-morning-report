"""Salida: Markdown (compatible con Obsidian) y JSON."""

from __future__ import annotations

import json
from datetime import timezone

from .models import EnvReport, Report

LEGEND = (
    "\U0001F7E2 todo en orden · \U0001F7E1 revisar hoy · \U0001F534 actuar ya · "
    "⚪ sin datos (sin sesion o credenciales vencidas)"
)


def _stamp(report: Report) -> str:
    return report.generated_at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _check_titles(report: Report) -> list[tuple[str, str]]:
    seen: dict[str, str] = {}
    for env in report.envs:
        for check in env.checks:
            seen.setdefault(check.name, check.title)
    return list(seen.items())


def _next_expiry(env: EnvReport) -> str:
    for check in env.checks:
        nxt = check.meta.get("next_expiry")
        if nxt:
            return f"{nxt['date']} ({nxt['days']} d)"
    return "-"


def to_markdown(report: Report, max_findings: int = 10) -> str:
    titles = _check_titles(report)
    lines: list[str] = []
    lines += ["---", "tipo: reporte", f"fecha: {report.generated_at.astimezone(timezone.utc):%Y-%m-%d}", "---", ""]
    lines += [f"# Reporte matutino - {_stamp(report)}", ""]
    lines += [f"Estado general: {report.level.emoji} · solo lectura · {len(report.envs)} entorno(s)", ""]

    header = ["Entorno", "Estado"] + [t for _, t in titles] + ["Prox. vencimiento"]
    lines.append("## Resumen")
    lines.append("")
    lines.append("| " + " | ".join(header) + " |")
    lines.append("|" + "---|" * len(header))
    for env in report.envs:
        by_name = {c.name: c for c in env.checks}
        cells = [env.name, env.level.emoji]
        for name, _ in titles:
            check = by_name.get(name)
            cells.append(check.level.emoji if check else ("⚪" if env.error else "-"))
        cells.append(_next_expiry(env))
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")

    for env in report.envs:
        lines += _env_section(env, max_findings)

    lines += ["## Leyenda", "", LEGEND, ""]
    return "\n".join(lines).rstrip() + "\n"


def _env_section(env: EnvReport, max_findings: int) -> list[str]:
    lines = [f"## {env.level.emoji} {env.name}", ""]
    if env.error:
        lines += [f"**Sin sesion:** {env.error}", "", "Se omite este entorno; el resto del reporte no se ve afectado.", ""]
        return lines
    meta = [p for p in (f"cuenta {env.account}" if env.account else "", f"region {env.region}", f"{env.seconds:.1f} s") if p]
    lines += [" · ".join(meta), ""]
    for check in env.checks:
        lines.append(f"- {check.level.emoji} **{check.title}** - {check.summary}")
        problems = check.problems()
        for finding in problems[:max_findings]:
            lines.append(f"    - {finding.level.emoji} {finding.message}")
        if len(problems) > max_findings:
            lines.append(f"    - (+{len(problems) - max_findings} mas, ver --format json)")
    lines.append("")
    return lines


def to_json(report: Report) -> str:
    return json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n"


def render(report: Report, fmt: str, max_findings: int = 10) -> str:
    if fmt == "json":
        return to_json(report)
    if fmt == "md":
        return to_markdown(report, max_findings)
    raise ValueError(f"formato desconocido: {fmt}")

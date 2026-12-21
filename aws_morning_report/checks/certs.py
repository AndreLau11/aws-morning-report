"""Certificados: ACM, IAM server certificates, certificados de listeners y handshake TLS opcional.

Reglas (heredadas del script original, generalizadas):
- vencido y en uso                       -> rojo
- vence en <= `critical_days` y en uso   -> rojo (si no esta en uso: amarillo)
- vence en < `warn_days`                 -> amarillo
- ACM con estado distinto de ISSUED      -> rojo si esta en uso; amarillo si PENDING_VALIDATION
- certificado vencido y sin uso          -> verde (solo informativo)

"En uso" = ACM lo reporta en InUseBy o algun listener HTTPS/TLS de un balanceador lo referencia.
"""

from __future__ import annotations

import socket
import ssl
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from ..models import CheckResult, Finding, Level
from ..session import Context
from ..util import days_until, fmt_date, passes_filter
from .base import attempt

NAME = "certs"
TITLE = "Certificados"

DEFAULTS: dict[str, Any] = {
    "warn_days": 30,
    "critical_days": 7,
    "include": ["*"],  # patrones glob sobre el dominio / nombre del certificado
    "exclude": [],
    "listeners": True,  # leer listeners de ALB/NLB para saber que certificados estan en uso
    "iam": True,  # revisar IAM server certificates
    "tls_hosts": [],  # ["www.example.com", "api.example.com:8443"]: handshake TLS de solo lectura
    "tls_timeout": 4,
    "tls_max_hosts": 40,
}

_KEY_TYPES = ["RSA_1024", "RSA_2048", "RSA_3072", "RSA_4096", "EC_prime256v1", "EC_secp384r1", "EC_secp521r1"]


def cert_level(days: int, in_use: bool, warn_days: int, critical_days: int) -> Level:
    """Nivel segun dias restantes y uso. Funcion pura."""
    if days < 0:
        return Level.RED if in_use else Level.GREEN
    if days <= critical_days:
        return Level.RED if in_use else Level.YELLOW
    if days < warn_days:
        return Level.YELLOW
    return Level.GREEN


def acm_level(status: str, days: int | None, in_use: bool, warn_days: int, critical_days: int) -> Level:
    """Nivel de un certificado ACM considerando su estado. Funcion pura."""
    if status != "ISSUED":
        if in_use:
            return Level.RED
        return Level.YELLOW if status == "PENDING_VALIDATION" else Level.GREEN
    if days is None:
        return Level.GREEN
    return cert_level(days, in_use, warn_days, critical_days)


@dataclass
class TlsInfo:
    not_after: datetime
    subject: str


def parse_host(entry: str) -> tuple[str, int]:
    host, _, port = entry.strip().partition(":")
    return host, int(port) if port else 443


def probe_tls(host: str, port: int = 443, timeout: float = 4.0) -> TlsInfo:
    """Handshake TLS de solo lectura: lee la fecha del certificado presentado (sin validar la cadena)."""
    from cryptography import x509
    from cryptography.x509.oid import NameOID

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    with socket.create_connection((host, port), timeout=timeout) as raw:
        with context.wrap_socket(raw, server_hostname=host) as tls:
            der = tls.getpeercert(binary_form=True)
    cert = x509.load_der_x509_certificate(der)
    not_after = getattr(cert, "not_valid_after_utc", None)
    if not_after is None:  # cryptography < 42
        not_after = cert.not_valid_after.replace(tzinfo=timezone.utc)
    cn = cert.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
    return TlsInfo(not_after=not_after, subject=str(cn[0].value) if cn else "?")


def _listener_certs(client: Any) -> dict[str, str]:
    """{arn_certificado: 'balanceador:puerto'} para listeners HTTPS/TLS."""
    found: dict[str, str] = {}
    for page in client.get_paginator("describe_load_balancers").paginate():
        for lb in page["LoadBalancers"]:
            if lb.get("Type") not in ("application", "network"):
                continue
            for lpage in client.get_paginator("describe_listeners").paginate(LoadBalancerArn=lb["LoadBalancerArn"]):
                for listener in lpage["Listeners"]:
                    if listener.get("Protocol") not in ("HTTPS", "TLS"):
                        continue
                    resp = client.describe_listener_certificates(ListenerArn=listener["ListenerArn"])
                    for cert in resp.get("Certificates", []):
                        found[cert["CertificateArn"]] = f"{lb['LoadBalancerName']}:{listener['Port']}"
    return found


def _acm_details(client: Any) -> list[dict[str, Any]]:
    """Detalle (describe_certificate) de todos los certificados ACM de la region."""
    arns: list[str] = []
    paginator = client.get_paginator("list_certificates")
    for page in paginator.paginate(Includes={"keyTypes": _KEY_TYPES}):
        arns.extend(c["CertificateArn"] for c in page["CertificateSummaryList"])
    return [client.describe_certificate(CertificateArn=arn)["Certificate"] for arn in arns]


def _iam_certs(client: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for page in client.get_paginator("list_server_certificates").paginate():
        out.extend(page["ServerCertificateMetadataList"])
    return out


class _Tracker:
    """Guarda el proximo vencimiento entre los certificados en uso."""

    def __init__(self, now: datetime):
        self.now = now
        self.best: tuple[datetime, str] | None = None

    def offer(self, not_after: datetime, label: str) -> None:
        if days_until(not_after, self.now) < 0:
            return
        if self.best is None or not_after < self.best[0]:
            self.best = (not_after, label)

    def meta(self) -> dict[str, Any] | None:
        if self.best is None:
            return None
        return {"date": fmt_date(self.best[0]), "days": days_until(self.best[0], self.now), "name": self.best[1]}


def run(ctx: Context, opts: dict[str, Any], now: datetime) -> CheckResult:
    warn, crit = int(opts["warn_days"]), int(opts["critical_days"])
    findings: list[Finding] = []
    tracker = _Tracker(now)
    n_acm = n_iam = n_tls = n_tls_fail = 0
    in_use_by_listener: dict[str, str] = {}

    if opts["listeners"]:
        for region in ctx.regions:
            elb = ctx.client("elbv2", region)
            got = attempt(findings, f"listeners {region}", lambda c=elb: _listener_certs(c), soft=region != ctx.region)
            in_use_by_listener.update(got or {})

    for region in ctx.regions:
        soft = region != ctx.region
        acm = ctx.client("acm", region)
        details = attempt(findings, f"ACM {region}", lambda c=acm: _acm_details(c), soft=soft) or []
        for cert in details:
            domain = str(cert.get("DomainName", "?"))
            if not passes_filter(domain, opts["include"], opts["exclude"]):
                continue
            n_acm += 1
            arn = cert["CertificateArn"]
            status = str(cert.get("Status", ""))
            used_by = [str(u).replace(":", "/").split("/")[-1] for u in cert.get("InUseBy", [])]
            if arn in in_use_by_listener:
                used_by.append(in_use_by_listener[arn])
            in_use = bool(used_by)
            not_after = cert.get("NotAfter")
            days = days_until(not_after, now) if not_after is not None else None
            level = acm_level(status, days, in_use, warn, crit)
            text = f"ACM {domain} [{status}]"
            if not_after is not None:
                text += f" vence {fmt_date(not_after)} (en {days} d)"
            text += f" - uso: {', '.join(sorted(set(used_by)))}" if in_use else " - sin uso"
            if soft:
                text += f" [{region}]"
            findings.append(Finding(level, text, domain))
            if not_after is not None and status == "ISSUED" and in_use:
                tracker.offer(not_after, f"ACM {domain}")

    if opts["iam"]:
        iam = ctx.client("iam")
        for cert in attempt(findings, "IAM", lambda: _iam_certs(iam)) or []:
            name = str(cert.get("ServerCertificateName", "?"))
            if not passes_filter(name, opts["include"], opts["exclude"]):
                continue
            n_iam += 1
            expiration = cert["Expiration"]
            days = days_until(expiration, now)
            uses = in_use_by_listener.get(str(cert.get("Arn")))
            level = cert_level(days, uses is not None, warn, crit)
            text = f"IAM {name} vence {fmt_date(expiration)} (en {days} d)" + (f" - uso: {uses}" if uses else " - sin uso")
            findings.append(Finding(level, text, name))
            if uses:
                tracker.offer(expiration, f"IAM {name}")

    hosts = list(opts["tls_hosts"])
    limit = int(opts["tls_max_hosts"])
    for entry in hosts[:limit]:
        host, port = parse_host(entry)
        try:
            info = probe_tls(host, port, float(opts["tls_timeout"]))
        except Exception as exc:  # noqa: BLE001 - un host caido no debe romper el chequeo
            n_tls_fail += 1
            findings.append(Finding(Level.GREEN, f"TLS {host}:{port} sin handshake: {type(exc).__name__}", f"{host}:{port}"))
            continue
        n_tls += 1
        days = days_until(info.not_after, now)
        level = cert_level(days, True, warn, crit)
        findings.append(
            Finding(level, f"TLS {host}:{port} presenta {info.subject} vence {fmt_date(info.not_after)} (en {days} d)", f"{host}:{port}")
        )
        tracker.offer(info.not_after, f"TLS {info.subject} ({host})")
    if len(hosts) > limit:
        findings.append(Finding(Level.GREEN, f"TLS: se probaron {limit} de {len(hosts)} hosts (sube tls_max_hosts)", "tls"))

    summary = f"ACM {n_acm}, IAM {n_iam}, listeners {len(in_use_by_listener)}, TLS {n_tls}/{n_tls + n_tls_fail}"
    nxt = tracker.meta()
    meta: dict[str, Any] = {"acm": n_acm, "iam": n_iam, "listeners": len(in_use_by_listener), "tls_ok": n_tls}
    if nxt:
        meta["next_expiry"] = nxt
        summary += f"; proximo vence {nxt['date']} ({nxt['days']} d) {nxt['name']}"
    return CheckResult(NAME, TITLE, summary, findings, meta)

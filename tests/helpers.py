"""Ayudas de prueba: cuenta ficticia, ARNs sinteticos, certificados autofirmados y clientes simulados."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import boto3
from botocore.stub import Stubber
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from aws_morning_report.session import Context, ReadOnlyClient

ACCOUNT = "123456789012"
NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)


def make_arn(service: str, resource: str, region: str = "us-east-1", account: str = ACCOUNT) -> str:
    """ARN sintetico (se construye por partes para no repetirlo literal en el codigo)."""
    return ":".join(["arn", "aws", service, region, account, resource])


def moto_ctx(*regions: str) -> Context:
    """Contexto real de boto3; las llamadas las intercepta moto (hay que estar dentro de mock_aws)."""
    regions = regions or ("us-east-1",)
    return Context(boto3.Session(region_name=regions[0]), regions[0], list(regions), ACCOUNT)


class FakeContext:
    """Contexto con clientes ya preparados (por ejemplo, con Stubber). Mantiene la envoltura de solo lectura."""

    def __init__(self, clients: dict[str, Any], regions: tuple[str, ...] = ("us-east-1",)):
        self._clients = clients
        self.region = regions[0]
        self.regions = list(regions)
        self.account = ACCOUNT

    def client(self, service: str, region: str | None = None) -> ReadOnlyClient:
        return ReadOnlyClient(self._clients[service])


def stubbed(service: str, calls: list[tuple[str, dict[str, Any]]], region: str = "us-east-1") -> tuple[Any, Stubber]:
    """Cliente boto3 con respuestas enlatadas, sin red. `calls` = [(operacion, respuesta), ...] en orden."""
    client = boto3.client(
        service, region_name=region, aws_access_key_id="testing", aws_secret_access_key="testing"
    )
    stub = Stubber(client)
    for operation, response in calls:
        stub.add_response(operation, response)
    stub.activate()
    return client, stub


def make_cert(days_valid: float, common_name: str = "example.com") -> tuple[bytes, bytes]:
    """Certificado autofirmado (PEM, clave PEM) que vence dentro de `days_valid` dias desde ahora."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])
    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=days_valid))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(common_name)]), critical=False)
        .sign(key, hashes.SHA256())
    )
    return (
        cert.public_bytes(serialization.Encoding.PEM),
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        ),
    )

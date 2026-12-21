"""Garantias de solo lectura: ni el codigo del paquete ni una corrida completa escriben en AWS."""

import re
from datetime import datetime, timezone
from pathlib import Path

from moto import mock_aws

from aws_morning_report.config import EnvConfig
from aws_morning_report.runner import run_env
from helpers import moto_ctx

PACKAGE = Path(__file__).resolve().parent.parent / "aws_morning_report"
# (?<!socket) evita el falso positivo de socket.create_connection en el handshake TLS
WRITE_CALL = re.compile(
    r"(?<!socket)\.(create|delete|put|update|modify|terminate|start|stop|attach|detach|register|deregister|"
    r"set|send|publish|invoke|reboot|revoke|authorize|tag|untag|enable|disable)_\w+\("
)


def test_el_codigo_no_llama_operaciones_de_escritura():
    offenders = []
    for path in PACKAGE.rglob("*.py"):
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if WRITE_CALL.search(line):
                offenders.append(f"{path.name}:{n}: {line.strip()}")
    assert offenders == []


@mock_aws
def test_corrida_completa_no_intenta_escribir():
    env = EnvConfig(name="prod-east", extra_regions=["us-west-2"], checks=["asg", "alarms", "backup", "certs"])
    report = run_env(env, datetime.now(timezone.utc), lambda e: moto_ctx("us-east-1", "us-west-2"))
    messages = [f.message for c in report.checks for f in c.findings]
    assert not any("solo lectura" in m or "operacion no permitida" in m for m in messages)

"""Deteccion de 'sin sesion / credenciales vencidas'. Ningun caso llega a la red."""

import pytest
from botocore.exceptions import ClientError, UnauthorizedSSOTokenError
from moto import mock_aws

from aws_morning_report import session
from aws_morning_report.config import EnvConfig
from aws_morning_report.session import ReadOnlyClient, ReadOnlyViolation, SessionUnavailable, open_context


def test_perfil_inexistente():
    with pytest.raises(SessionUnavailable, match="no existe"):
        open_context(EnvConfig(name="prod-east", profile="perfil-que-no-existe"))


def test_sin_credenciales(monkeypatch):
    for var in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        monkeypatch.delenv(var)
    with pytest.raises(SessionUnavailable, match="sin credenciales"):
        open_context(EnvConfig(name="prod-east"))


def test_token_vencido_en_sts(monkeypatch):
    def expired(sess, region):
        raise ClientError({"Error": {"Code": "ExpiredToken", "Message": "The security token is expired"}}, "GetCallerIdentity")

    monkeypatch.setattr(session, "_identity", expired)
    with pytest.raises(SessionUnavailable, match="ExpiredToken"):
        open_context(EnvConfig(name="prod-east"))


def test_sso_vencido(monkeypatch):
    def sso(sess, region):
        raise UnauthorizedSSOTokenError()

    monkeypatch.setattr(session, "_identity", sso)
    with pytest.raises(SessionUnavailable, match="UnauthorizedSSOTokenError"):
        open_context(EnvConfig(name="prod-east"))


@mock_aws
def test_sesion_valida_devuelve_cuenta():
    ctx = open_context(EnvConfig(name="prod-east", region="us-east-1", extra_regions=["us-west-2"]))
    assert ctx.account == "123456789012"
    assert ctx.regions == ["us-east-1", "us-west-2"]


@mock_aws
def test_cliente_de_solo_lectura():
    ctx = open_context(EnvConfig(name="prod-east"))
    cw = ctx.client("cloudwatch")
    assert cw.describe_alarms()["MetricAlarms"] == []
    with pytest.raises(ReadOnlyViolation):
        cw.put_metric_alarm  # noqa: B018 - basta con acceder al atributo
    with pytest.raises(ReadOnlyViolation):
        ctx.client("ec2").terminate_instances  # noqa: B018


@pytest.mark.parametrize("name", ["create_bucket", "delete_alarms", "put_metric_data", "update_x", "start_backup_job", "terminate_instances"])
def test_readonly_rechaza_escrituras(name):
    with pytest.raises(ReadOnlyViolation):
        getattr(ReadOnlyClient(object()), name)

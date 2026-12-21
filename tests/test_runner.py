from datetime import datetime, timezone
from types import SimpleNamespace

import boto3
from moto import mock_aws

from aws_morning_report.checks import REGISTRY
from aws_morning_report.config import Config, EnvConfig
from aws_morning_report.models import Level
from aws_morning_report.runner import run_all, run_env
from aws_morning_report.session import SessionUnavailable
from helpers import moto_ctx


def _alarm_in_alarm(name):
    cw = boto3.client("cloudwatch", region_name="us-east-1")
    cw.put_metric_alarm(
        AlarmName=name, MetricName="CPUUtilization", Namespace="AWS/EC2", Statistic="Average",
        Period=60, EvaluationPeriods=1, Threshold=80.0, ComparisonOperator="GreaterThanThreshold",
    )
    cw.set_alarm_state(AlarmName=name, StateValue="ALARM", StateReason="prueba")


def factory_with_missing(missing_name):
    def factory(env):
        if env.name == missing_name:
            raise SessionUnavailable("sin credenciales (inicia sesion: aws sso login --profile example-staging)")
        return moto_ctx()

    return factory


@mock_aws
def test_entorno_sin_sesion_es_gris_y_no_rompe_a_los_demas():
    _alarm_in_alarm("web-cpu-high")
    config = Config(
        environments=[
            EnvConfig(name="prod-east", checks=["alarms"]),
            EnvConfig(name="staging", checks=["alarms"]),
        ]
    )
    report = run_all(config, factory=factory_with_missing("staging"))
    by_name = {e.name: e for e in report.envs}
    assert by_name["staging"].level is Level.GRAY
    assert by_name["staging"].checks == []
    assert "sin credenciales" in by_name["staging"].error
    assert by_name["prod-east"].level is Level.YELLOW
    assert report.level is Level.YELLOW
    assert report.exit_code == 2  # sin rojo, pero un entorno quedo sin datos


@mock_aws
def test_todo_verde_sale_con_cero():
    config = Config(environments=[EnvConfig(name="prod-east", checks=["alarms"])])
    report = run_all(config, factory=lambda env: moto_ctx())
    assert report.level is Level.GREEN
    assert report.exit_code == 0
    assert report.envs[0].account == "123456789012"


@mock_aws
def test_un_rojo_sale_con_uno():
    _alarm_in_alarm("orders-queue-depth")
    env = EnvConfig(name="prod-east", checks=["alarms"], overrides={"alarms": {"critical": ["orders-*"]}})
    report = run_all(Config(environments=[env]), factory=lambda e: moto_ctx())
    assert report.envs[0].level is Level.RED
    assert report.exit_code == 1


@mock_aws
def test_un_chequeo_que_explota_no_tumba_a_los_demas(monkeypatch):
    def boom(ctx, opts, now):
        raise RuntimeError("fallo inesperado")

    monkeypatch.setitem(REGISTRY, "boom", SimpleNamespace(NAME="boom", TITLE="Chequeo roto", DEFAULTS={}, run=boom))
    env = EnvConfig(name="prod-east", checks=["boom", "alarms"])
    result = run_env(env, datetime.now(timezone.utc), lambda e: moto_ctx())
    assert [c.name for c in result.checks] == ["boom", "alarms"]
    assert result.checks[0].level is Level.YELLOW
    assert "no verificable" in result.checks[0].findings[0].message
    assert result.checks[1].level is Level.GREEN


def test_error_inesperado_al_abrir_sesion_deja_el_entorno_en_gris():
    def factory(env):
        raise RuntimeError("algo raro")

    report = run_all(Config(environments=[EnvConfig(name="prod-east")]), factory=factory)
    assert report.envs[0].level is Level.GRAY
    assert "error inesperado" in report.envs[0].error


def test_orden_de_entornos_sigue_la_configuracion():
    def factory(env):
        raise SessionUnavailable("sin sesion")

    names = ["prod-east", "prod-west", "staging"]
    report = run_all(Config(environments=[EnvConfig(name=n) for n in names]), factory=factory)
    assert [e.name for e in report.envs] == names

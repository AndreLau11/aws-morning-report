from datetime import datetime, timezone

import boto3
from moto import mock_aws

from aws_morning_report.checks import alarms
from aws_morning_report.models import Level
from helpers import moto_ctx

OPTS = dict(alarms.DEFAULTS)


def _alarm(name, state, region="us-east-1"):
    cw = boto3.client("cloudwatch", region_name=region)
    cw.put_metric_alarm(
        AlarmName=name, MetricName="CPUUtilization", Namespace="AWS/EC2", Statistic="Average",
        Period=60, EvaluationPeriods=1, Threshold=80.0, ComparisonOperator="GreaterThanThreshold",
    )
    if state == "ALARM":
        cw.set_alarm_state(AlarmName=name, StateValue="ALARM", StateReason="prueba")


def _now():
    return datetime.now(timezone.utc)


@mock_aws
def test_sin_alarmas_es_verde():
    _alarm("web-cpu-high", "OK")
    result = alarms.run(moto_ctx(), OPTS, _now())
    assert result.level is Level.GREEN
    assert result.summary == "0 en ALARM (ignoradas: 0)"


@mock_aws
def test_alarma_en_alarm_es_amarilla():
    _alarm("web-cpu-high", "ALARM")
    result = alarms.run(moto_ctx(), OPTS, _now())
    assert result.level is Level.YELLOW
    assert "web-cpu-high en ALARM desde" in result.findings[0].message


@mock_aws
def test_alarma_critica_es_roja():
    _alarm("orders-queue-depth", "ALARM")
    result = alarms.run(moto_ctx(), {**OPTS, "critical": ["orders-*"]}, _now())
    assert result.level is Level.RED


@mock_aws
def test_alarmas_ignoradas_no_cuentan():
    _alarm("TargetTracking-web-asg-AlarmLow-123", "ALARM")
    result = alarms.run(moto_ctx(), OPTS, _now())
    assert result.level is Level.GREEN
    assert result.summary == "0 en ALARM (ignoradas: 1)"


@mock_aws
def test_regiones_extra_se_revisan_y_se_etiquetan():
    _alarm("batch-failed", "ALARM", region="us-west-2")
    result = alarms.run(moto_ctx("us-east-1", "us-west-2"), OPTS, _now())
    assert result.level is Level.YELLOW
    assert result.findings[0].message.endswith("[us-west-2]")

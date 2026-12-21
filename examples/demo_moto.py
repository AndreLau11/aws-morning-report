"""Demo sin tocar AWS: levanta una cuenta falsa con moto y genera el reporte de muestra.

    pip install -e ".[dev]"
    python examples/demo_moto.py > examples/sample-report.md

Todos los datos son inventados. AWS Backup se simula con respuestas enlatadas (Stubber).
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import boto3
from botocore.stub import Stubber
from moto import mock_aws

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aws_morning_report.config import Config, EnvConfig  # noqa: E402
from aws_morning_report.report import to_markdown  # noqa: E402
from aws_morning_report.runner import run_all  # noqa: E402
from aws_morning_report.session import Context, ReadOnlyClient, SessionUnavailable  # noqa: E402

ACCOUNT = "123456789012"


class DemoContext(Context):
    """Contexto de moto, salvo AWS Backup (respuestas enlatadas) para mostrar un caso rojo."""

    def __init__(self, backup_age_hours: float):
        super().__init__(boto3.Session(region_name="us-east-1"), "us-east-1", ["us-east-1"], ACCOUNT)
        self.backup_age_hours = backup_age_hours

    def client(self, service: str, region: str | None = None):
        if service != "backup":
            return super().client(service, region)
        client = boto3.client("backup", region_name="us-east-1")
        stub = Stubber(client)
        last = datetime.now(timezone.utc) - timedelta(hours=self.backup_age_hours)
        arn = ":".join(["arn", "aws", "rds", "us-east-1", ACCOUNT, "db:orders-db"])
        stub.add_response("list_protected_resources", {"Results": [
            {"ResourceArn": arn, "ResourceType": "RDS", "ResourceName": "orders-db", "LastBackupTime": last},
        ]})
        stub.add_response("list_backup_jobs", {"BackupJobs": []})
        stub.activate()
        return ReadOnlyClient(client)


def seed() -> None:
    asg = boto3.client("autoscaling", region_name="us-east-1")
    asg.create_launch_configuration(LaunchConfigurationName="web-lc", ImageId="ami-12c6146b", InstanceType="t2.micro")
    for name, desired in (("web-asg", 3), ("worker-asg", 2)):
        asg.create_auto_scaling_group(
            AutoScalingGroupName=name, LaunchConfigurationName="web-lc", MinSize=0, MaxSize=6,
            DesiredCapacity=desired, AvailabilityZones=["us-east-1a"],
        )
    cw = boto3.client("cloudwatch", region_name="us-east-1")
    for name in ("web-cpu-high", "orders-queue-depth"):
        cw.put_metric_alarm(
            AlarmName=name, MetricName="CPUUtilization", Namespace="AWS/EC2", Statistic="Average",
            Period=60, EvaluationPeriods=1, Threshold=80.0, ComparisonOperator="GreaterThanThreshold",
        )
        cw.set_alarm_state(AlarmName=name, StateValue="ALARM", StateReason="demo")


def main() -> None:
    now = datetime.now(timezone.utc)

    def factory(env: EnvConfig) -> Context:
        if env.name == "staging":
            raise SessionUnavailable("sin credenciales (inicia sesion: aws sso login --profile example-staging)")
        return DemoContext(backup_age_hours=80 if env.name == "prod-east" else 3)

    with mock_aws():
        seed()
        config = Config(
            environments=[
                EnvConfig(name="prod-east", checks=["asg", "alarms", "backup"], overrides={"alarms": {"critical": ["orders-*"]}}),
                EnvConfig(name="prod-west", checks=["asg", "backup"]),
                EnvConfig(name="staging"),
            ]
        )
        report = run_all(config, now=now, factory=factory)
    sys.stdout.buffer.write(to_markdown(report).encode("utf-8"))


if __name__ == "__main__":
    main()

import boto3
from moto import mock_aws

from aws_morning_report.checks import asg
from aws_morning_report.models import Level
from helpers import NOW, moto_ctx

OPTS = dict(asg.DEFAULTS)


def group(desired, states):
    return {"DesiredCapacity": desired, "Instances": [{"LifecycleState": s} for s in states]}


def tg(*states):
    return {"tg-1": [{"id": f"i-{n}", "state": s, "reason": "Target.Timeout" if s == "unhealthy" else ""} for n, s in enumerate(states)]}


# --- reglas puras -------------------------------------------------------------

def test_verde_cuando_todas_las_instancias_estan_in_service():
    f = asg.evaluate_group("web-asg", group(2, ["InService", "InService"]))
    assert f.level is Level.GREEN
    assert "2/2 InService" in f.message


def test_amarillo_cuando_faltan_instancias():
    assert asg.evaluate_group("web-asg", group(3, ["InService", "InService", "Pending"])).level is Level.YELLOW


def test_rojo_cuando_no_hay_ninguna_in_service():
    assert asg.evaluate_group("web-asg", group(2, ["Pending", "Pending"])).level is Level.RED


def test_capacidad_deseada_cero_es_verde():
    assert asg.evaluate_group("idle-asg", group(0, [])).level is Level.GREEN


def test_standby_se_informa():
    f = asg.evaluate_group("web-asg", group(2, ["InService", "InService", "Standby"]))
    assert "1 Standby" in f.message


def test_target_group_con_unhealthy_es_amarillo():
    f = asg.evaluate_group("web-asg", group(2, ["InService", "InService"]), tg("healthy", "unhealthy"))
    assert f.level is Level.YELLOW
    assert "1 unhealthy" in f.message


def test_target_group_sin_ningun_healthy_es_rojo():
    f = asg.evaluate_group("web-asg", group(2, ["InService", "InService"]), tg("unhealthy", "unhealthy"))
    assert f.level is Level.RED


# --- integracion con moto ----------------------------------------------------------

def _create_asg(name, desired):
    client = boto3.client("autoscaling", region_name="us-east-1")
    client.create_launch_configuration(LaunchConfigurationName=f"{name}-lc", ImageId="ami-12c6146b", InstanceType="t2.micro")
    client.create_auto_scaling_group(
        AutoScalingGroupName=name,
        LaunchConfigurationName=f"{name}-lc",
        MinSize=0,
        MaxSize=5,
        DesiredCapacity=desired,
        AvailabilityZones=["us-east-1a"],
    )


@mock_aws
def test_moto_asg_sano_es_verde():
    _create_asg("web-asg", 2)
    result = asg.run(moto_ctx(), OPTS, NOW)
    assert result.level is Level.GREEN
    assert any("web-asg 2/2 InService" in f.message for f in result.findings)
    assert "1 ASG revisados" in result.summary


@mock_aws
def test_moto_filtros_include_y_exclude():
    _create_asg("web-asg", 1)
    _create_asg("batch-asg", 1)
    result = asg.run(moto_ctx(), {**OPTS, "include": ["web-*"]}, NOW)
    assert [f.resource for f in result.findings] == ["web-asg"]
    result = asg.run(moto_ctx(), {**OPTS, "exclude": ["batch-*"]}, NOW)
    assert [f.resource for f in result.findings] == ["web-asg"]


@mock_aws
def test_moto_sin_asg_es_verde():
    result = asg.run(moto_ctx(), OPTS, NOW)
    assert result.level is Level.GREEN
    assert result.summary == "sin ASG que revisar"


@mock_aws
def test_moto_asg_con_target_group_se_evalua():
    ec2 = boto3.client("ec2", region_name="us-east-1")
    vpc_id = ec2.describe_vpcs()["Vpcs"][0]["VpcId"]  # moto trae una VPC por defecto
    elb = boto3.client("elbv2", region_name="us-east-1")
    tg_arn = elb.create_target_group(Name="web-tg", Protocol="HTTP", Port=80, VpcId=vpc_id)["TargetGroups"][0]["TargetGroupArn"]
    client = boto3.client("autoscaling", region_name="us-east-1")
    client.create_launch_configuration(LaunchConfigurationName="web-lc", ImageId="ami-12c6146b", InstanceType="t2.micro")
    client.create_auto_scaling_group(
        AutoScalingGroupName="web-asg", LaunchConfigurationName="web-lc", MinSize=0, MaxSize=3,
        DesiredCapacity=1, AvailabilityZones=["us-east-1a"], TargetGroupARNs=[tg_arn],
    )
    result = asg.run(moto_ctx(), OPTS, NOW)
    assert result.level is Level.GREEN
    assert not any("no verificable" in f.message for f in result.findings)

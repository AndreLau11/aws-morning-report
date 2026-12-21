import socket
import ssl
import threading
from datetime import datetime, timedelta, timezone

import boto3
import pytest
from botocore.stub import Stubber
from moto import mock_aws

from aws_morning_report.checks import certs
from aws_morning_report.models import Level
from helpers import FakeContext, make_arn, make_cert, moto_ctx, stubbed

OPTS = dict(certs.DEFAULTS)


def real_now():
    return datetime.now(timezone.utc)


# --- reglas puras -------------------------------------------------------------

@pytest.mark.parametrize(
    "days,in_use,expected",
    [
        (-3, True, Level.RED),
        (-3, False, Level.GREEN),
        (5, True, Level.RED),
        (5, False, Level.YELLOW),
        (7, True, Level.RED),
        (20, True, Level.YELLOW),
        (20, False, Level.YELLOW),
        (30, True, Level.GREEN),
        (200, True, Level.GREEN),
    ],
)
def test_cert_level(days, in_use, expected):
    assert certs.cert_level(days, in_use, warn_days=30, critical_days=7) is expected


@pytest.mark.parametrize(
    "status,days,in_use,expected",
    [
        ("ISSUED", 100, True, Level.GREEN),
        ("ISSUED", 3, True, Level.RED),
        ("FAILED", None, True, Level.RED),
        ("PENDING_VALIDATION", None, False, Level.YELLOW),
        ("EXPIRED", None, False, Level.GREEN),
        ("VALIDATION_TIMED_OUT", None, False, Level.GREEN),
    ],
)
def test_acm_level(status, days, in_use, expected):
    assert certs.acm_level(status, days, in_use, 30, 7) is expected


def test_parse_host():
    assert certs.parse_host("www.example.com") == ("www.example.com", 443)
    assert certs.parse_host("api.example.com:8443") == ("api.example.com", 8443)


# --- ACM con moto ---------------------------------------------------------------

def _import(days, domain):
    pem, key = make_cert(days, domain)
    return boto3.client("acm", region_name="us-east-1").import_certificate(Certificate=pem, PrivateKey=key)["CertificateArn"]


@mock_aws
def test_moto_certificado_lejano_es_verde():
    _import(200, "www.example.com")
    result = certs.run(moto_ctx(), OPTS, real_now())
    assert result.level is Level.GREEN
    assert "ACM 1" in result.summary


@mock_aws
def test_moto_certificado_que_vence_pronto_es_amarillo():
    _import(20, "api.example.com")
    result = certs.run(moto_ctx(), OPTS, real_now())
    assert result.level is Level.YELLOW
    assert "api.example.com" in result.findings[0].message


@mock_aws
def test_moto_umbral_configurable():
    _import(20, "api.example.com")
    assert certs.run(moto_ctx(), {**OPTS, "warn_days": 10}, real_now()).level is Level.GREEN


@mock_aws
def test_moto_filtro_exclude():
    _import(3, "old.example.com")
    result = certs.run(moto_ctx(), {**OPTS, "exclude": ["old.*"]}, real_now())
    assert result.level is Level.GREEN
    assert "ACM 0" in result.summary


@mock_aws
def test_moto_certificado_en_uso_por_listener_y_por_vencer_es_rojo():
    cert_arn = _import(3, "shop.example.com")
    ec2 = boto3.client("ec2", region_name="us-east-1")
    vpc_id = ec2.describe_vpcs()["Vpcs"][0]["VpcId"]
    subnets = [s["SubnetId"] for s in ec2.describe_subnets()["Subnets"]][:2]
    sg = ec2.describe_security_groups()["SecurityGroups"][0]["GroupId"]
    elb = boto3.client("elbv2", region_name="us-east-1")
    lb = elb.create_load_balancer(Name="web-alb", Subnets=subnets, SecurityGroups=[sg], Type="application")["LoadBalancers"][0]
    tg = elb.create_target_group(Name="web-tg", Protocol="HTTP", Port=80, VpcId=vpc_id)["TargetGroups"][0]
    elb.create_listener(
        LoadBalancerArn=lb["LoadBalancerArn"], Protocol="HTTPS", Port=443,
        Certificates=[{"CertificateArn": cert_arn}],
        DefaultActions=[{"Type": "forward", "TargetGroupArn": tg["TargetGroupArn"]}],
    )
    result = certs.run(moto_ctx(), OPTS, real_now())
    assert result.level is Level.RED
    assert "web-alb:443" in result.findings[0].message
    assert result.meta["next_expiry"]["name"] == "ACM shop.example.com"


# --- ACM / IAM / listeners con Stubber (casos que moto no modela bien) ----------------------

def _empty_clients(**overrides):
    base = {
        "acm": [("list_certificates", {"CertificateSummaryList": []})],
        "elbv2": [("describe_load_balancers", {"LoadBalancers": []})],
        "iam": [("list_server_certificates", {"ServerCertificateMetadataList": []})],
    }
    base.update(overrides)
    clients, stubs = {}, []
    for service, calls in base.items():
        clients[service], stub = stubbed(service, calls)
        stubs.append(stub)
    return clients, stubs


def test_stub_acm_en_uso_y_vencido_es_rojo():
    arn = make_arn("acm", "certificate/abc", account="123456789012")
    expired = real_now() - timedelta(days=2)
    clients, stubs = _empty_clients(
        acm=[
            ("list_certificates", {"CertificateSummaryList": [{"CertificateArn": arn, "DomainName": "shop.example.com"}]}),
            ("describe_certificate", {"Certificate": {
                "CertificateArn": arn, "DomainName": "shop.example.com", "Status": "ISSUED", "NotAfter": expired,
                "InUseBy": [make_arn("elasticloadbalancing", "loadbalancer/app/web-alb/1")],
            }}),
        ]
    )
    result = certs.run(FakeContext(clients), OPTS, real_now())
    assert result.level is Level.RED
    assert "shop.example.com" in result.findings[0].message
    assert "uso:" in result.findings[0].message


def test_stub_acm_fallido_y_en_uso_es_rojo_y_pendiente_es_amarillo():
    a1, a2 = make_arn("acm", "certificate/one"), make_arn("acm", "certificate/two")
    clients, _ = _empty_clients(
        acm=[
            ("list_certificates", {"CertificateSummaryList": [
                {"CertificateArn": a1, "DomainName": "a.example.com"},
                {"CertificateArn": a2, "DomainName": "b.example.com"},
            ]}),
            ("describe_certificate", {"Certificate": {"CertificateArn": a1, "DomainName": "a.example.com", "Status": "FAILED", "InUseBy": ["x/y"]}}),
            ("describe_certificate", {"Certificate": {"CertificateArn": a2, "DomainName": "b.example.com", "Status": "PENDING_VALIDATION"}}),
        ]
    )
    result = certs.run(FakeContext(clients), OPTS, real_now())
    levels = {f.resource: f.level for f in result.findings}
    assert levels == {"a.example.com": Level.RED, "b.example.com": Level.YELLOW}


def test_stub_iam_por_vencer_sin_uso_es_amarillo():
    clients, _ = _empty_clients(
        iam=[("list_server_certificates", {"ServerCertificateMetadataList": [{
            "Path": "/", "ServerCertificateName": "legacy-cert", "ServerCertificateId": "ASCAEXAMPLE00000001",
            "Arn": make_arn("iam", "server-certificate/legacy-cert", region=""),
            "Expiration": real_now() + timedelta(days=5),
        }]})]
    )
    result = certs.run(FakeContext(clients), OPTS, real_now())
    assert result.level is Level.YELLOW
    assert "IAM legacy-cert" in result.findings[0].message


def test_stub_iam_deshabilitado_no_se_consulta():
    clients, _ = _empty_clients()
    result = certs.run(FakeContext(clients), {**OPTS, "iam": False}, real_now())
    assert result.level is Level.GREEN
    assert "IAM 0" in result.summary


def test_un_servicio_sin_permiso_es_amarillo_no_verificable():
    clients, _ = _empty_clients()
    denied = boto3.client("acm", region_name="us-east-1")
    stub = Stubber(denied)
    stub.add_client_error("list_certificates", service_error_code="AccessDeniedException", http_status_code=400)
    stub.activate()
    clients["acm"] = denied
    result = certs.run(FakeContext(clients), OPTS, real_now())
    assert result.level is Level.YELLOW
    assert "no verificable (ACM us-east-1)" in result.findings[0].message


# --- TLS ----------------------------------------------------------------------------

@pytest.mark.enable_socket
def test_probe_tls_lee_la_fecha_del_certificado(tmp_path):
    pem, key = make_cert(10, "localhost")
    (tmp_path / "cert.pem").write_bytes(pem)
    (tmp_path / "key.pem").write_bytes(key)
    server_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_ctx.load_cert_chain(tmp_path / "cert.pem", tmp_path / "key.pem")
    listener = socket.create_server(("localhost", 0))
    listener.settimeout(10)
    port = listener.getsockname()[1]

    def serve():
        try:
            conn, _ = listener.accept()
            with server_ctx.wrap_socket(conn, server_side=True):
                pass
        except OSError:
            pass
        finally:
            listener.close()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    info = certs.probe_tls("localhost", port, timeout=5)
    thread.join(timeout=5)
    assert info.subject == "localhost"
    remaining = info.not_after - datetime.now(timezone.utc)
    assert timedelta(days=8) < remaining < timedelta(days=11)


def test_tls_hosts_con_certificado_por_vencer_y_host_caido(monkeypatch):
    def fake_probe(host, port, timeout):
        if host == "down.example.com":
            raise TimeoutError("sin respuesta")
        return certs.TlsInfo(not_after=real_now() + timedelta(days=4), subject=host)

    monkeypatch.setattr(certs, "probe_tls", fake_probe)
    clients, _ = _empty_clients()
    opts = {**OPTS, "tls_hosts": ["www.example.com", "down.example.com:8443"]}
    result = certs.run(FakeContext(clients), opts, real_now())
    by_resource = {f.resource: f for f in result.findings}
    assert by_resource["www.example.com:443"].level is Level.RED
    assert by_resource["down.example.com:8443"].level is Level.GREEN  # sin handshake: informativo
    assert "TLS 1/2" in result.summary

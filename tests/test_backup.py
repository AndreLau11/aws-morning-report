"""AWS Backup se prueba con botocore Stubber (respuestas enlatadas, sin red): la cobertura de moto
para esta API es parcial, y asi las reglas de antiguedad quedan deterministas."""

from datetime import timedelta

from aws_morning_report.checks import backup
from aws_morning_report.models import Level
from helpers import NOW, FakeContext, make_arn, stubbed

OPTS = dict(backup.DEFAULTS)


def hours_ago(h):
    return NOW - timedelta(hours=h)


def resource(name, last_hours=None, rtype="EC2"):
    r = {"ResourceArn": make_arn("ec2", f"instance/{name}"), "ResourceType": rtype, "ResourceName": name}
    if last_hours is not None:
        r["LastBackupTime"] = hours_ago(last_hours)
    return r


def job(name, state, created_hours_ago=2, message="", rtype="EC2"):
    j = {
        "BackupJobId": f"job-{name}-{state}-{created_hours_ago}",
        "State": state,
        "ResourceArn": make_arn("ec2", f"instance/{name}"),
        "ResourceName": name,
        "ResourceType": rtype,
        "CreationDate": hours_ago(created_hours_ago),
    }
    if message:
        j["StatusMessage"] = message
    return j


def run(resources, jobs=(), **opts):
    client, stub = stubbed(
        "backup",
        [
            ("list_protected_resources", {"Results": list(resources)}),
            ("list_backup_jobs", {"BackupJobs": list(jobs)}),
        ],
    )
    result = backup.run(FakeContext({"backup": client}), {**OPTS, **opts}, NOW)
    stub.assert_no_pending_responses()
    return result


# --- reglas puras -------------------------------------------------------------

def test_failed_by_resource_un_exito_posterior_lo_cura():
    jobs = [job("web-1", "FAILED", 10), job("web-1", "COMPLETED", 2)]
    assert backup.failed_by_resource(jobs) == {}


def test_failed_by_resource_el_ultimo_fallo_queda():
    jobs = [job("web-1", "COMPLETED", 10), job("web-1", "FAILED", 2)]
    assert list(backup.failed_by_resource(jobs)) == [make_arn("ec2", "instance/web-1")]


# --- chequeo completo ------------------------------------------------------------------

def test_respaldo_reciente_es_verde():
    result = run([resource("web-1", 2)])
    assert result.level is Level.GREEN
    assert result.summary == "1 recursos revisados, 0 con problemas"


def test_respaldo_atrasado_es_amarillo():
    result = run([resource("web-1", 30)])
    assert result.level is Level.YELLOW
    assert "ultimo respaldo hace 30 h" in result.findings[0].message


def test_respaldo_muy_atrasado_es_rojo():
    assert run([resource("web-1", 80)]).level is Level.RED


def test_recurso_sin_ningun_punto_es_amarillo():
    result = run([resource("web-1")])
    assert result.level is Level.YELLOW
    assert "sin ningun punto de recuperacion" in result.findings[0].message


def test_job_fallido_con_respaldo_fresco_es_amarillo():
    result = run([resource("web-1", 3)], [job("web-1", "FAILED", 2, "sin espacio")])
    assert result.level is Level.YELLOW
    assert "job FAILED" in result.findings[0].message
    assert "sin espacio" in result.findings[0].message


def test_job_fallido_con_respaldo_atrasado_es_rojo():
    assert run([resource("web-1", 40)], [job("web-1", "FAILED", 2)]).level is Level.RED


def test_job_fallido_de_recurso_no_protegido_es_amarillo():
    result = run([], [job("old-db", "EXPIRED", 5, rtype="RDS")])
    assert result.level is Level.YELLOW
    assert "old-db" in result.findings[0].message
    assert "sin recurso protegido" in result.summary


def test_filtro_por_tipo_de_recurso():
    result = run([resource("web-1", 80), resource("orders-db", 1, rtype="RDS")], resource_types=["rds"])
    assert result.level is Level.GREEN
    assert len(result.findings) == 1


def test_filtro_exclude_por_nombre():
    assert run([resource("scratch-1", 100), resource("web-1", 1)], exclude=["scratch-*"]).level is Level.GREEN


def test_umbrales_configurables():
    assert run([resource("web-1", 30)], max_age_hours=48).level is Level.GREEN
    assert run([resource("web-1", 30)], max_age_hours=12, critical_age_hours=24).level is Level.RED


def test_sin_nombre_usa_el_final_del_arn():
    r = resource("web-1", 1)
    del r["ResourceName"]
    assert backup._name_of(r) == "web-1"

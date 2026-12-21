import json

import pytest
from moto import mock_aws

from aws_morning_report.cli import main
from aws_morning_report.models import CheckResult, EnvReport, Finding, Level, Report
from aws_morning_report.report import to_json, to_markdown
from helpers import NOW


def sample_report():
    ok = EnvReport(
        name="prod-east", region="us-east-1", account="123456789012", seconds=3.2,
        checks=[
            CheckResult("asg", "ASG / Target groups", "2 ASG revisados, 0 con problemas", [Finding(Level.GREEN, "web-asg 2/2 InService", "web-asg")]),
            CheckResult(
                "certs", "Certificados", "ACM 2",
                [Finding(Level.RED, "ACM shop.example.com vence 2026-12-24 (en 3 d)", "shop.example.com")],
                {"next_expiry": {"date": "2026-12-24", "days": 3, "name": "ACM shop.example.com"}},
            ),
        ],
    )
    gray = EnvReport(name="staging", region="us-east-1", error="sin credenciales (inicia sesion: aws sso login --profile example-staging)")
    return Report(generated_at=NOW, envs=[ok, gray])


def test_markdown_tiene_semaforo_resumen_y_detalle():
    md = to_markdown(sample_report())
    assert md.startswith("---\ntipo: reporte\nfecha: 2026-12-21\n---")
    assert "# Reporte matutino - 2026-12-21 12:00 UTC" in md
    assert "| Entorno | Estado | ASG / Target groups | Certificados | Prox. vencimiento |" in md
    assert "| prod-east | \U0001F534 | \U0001F7E2 | \U0001F534 | 2026-12-24 (3 d) |" in md
    assert "| staging | ⚪ | ⚪ | ⚪ | - |" in md
    assert "## \U0001F534 prod-east" in md
    assert "    - \U0001F534 ACM shop.example.com vence 2026-12-24 (en 3 d)" in md
    assert "## ⚪ staging" in md
    assert "**Sin sesion:** sin credenciales" in md
    # lo verde no se detalla
    assert "web-asg 2/2 InService" not in md


def test_markdown_recorta_el_detalle():
    findings = [Finding(Level.YELLOW, f"alarma-{n} en ALARM", f"alarma-{n}") for n in range(5)]
    env = EnvReport(name="prod-east", checks=[CheckResult("alarms", "Alarmas CloudWatch", "5 en ALARM", findings)])
    md = to_markdown(Report(NOW, [env]), max_findings=2)
    assert "(+3 mas, ver --format json)" in md
    assert "alarma-4" not in md


def test_json_es_valido_y_completo():
    data = json.loads(to_json(sample_report()))
    assert data["generated_at"] == "2026-12-21T12:00:00Z"
    assert data["overall"] == "red"
    assert data["exit_code"] == 1
    assert [e["level"] for e in data["environments"]] == ["red", "gray"]
    certs = data["environments"][0]["checks"][1]
    assert certs["findings"][0]["level"] == "red"
    assert data["environments"][1]["error"].startswith("sin credenciales")


def test_nivel_y_codigos_de_salida():
    assert Report(NOW, []).exit_code == 0
    only_gray = Report(NOW, [EnvReport(name="a", error="x")])
    assert only_gray.exit_code == 2
    yellow = EnvReport(name="a", checks=[CheckResult("c", "C", "", [Finding(Level.YELLOW, "m")])])
    assert Report(NOW, [yellow]).exit_code == 0  # amarillo no rompe la salida


# --- CLI ----------------------------------------------------------------------------------

def write_config(tmp_path, body):
    path = tmp_path / "config.yaml"
    path.write_text(body, encoding="utf-8")
    return str(path)


def test_cli_entorno_sin_perfil_sale_gris_con_codigo_2(tmp_path):
    cfg = write_config(
        tmp_path,
        "environments:\n  prod-east:\n    profile: perfil-que-no-existe\n    region: us-east-1\n",
    )
    out = tmp_path / "salida.json"
    code = main(["--config", cfg, "--format", "json", "--out", str(out)])
    assert code == 2
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["environments"][0]["level"] == "gray"
    assert "no existe" in data["environments"][0]["error"]


@mock_aws
def test_cli_con_moto_escribe_markdown(tmp_path):
    cfg = write_config(
        tmp_path,
        "environments:\n  prod-east:\n    region: us-east-1\n    checks: [alarms]\n  staging:\n    region: us-east-1\n    checks: [alarms]\n",
    )
    out = tmp_path / "reporte.md"
    code = main(["--config", cfg, "--out", str(out)])
    assert code == 0
    md = out.read_text(encoding="utf-8")
    assert "## \U0001F7E2 prod-east" in md
    assert "cuenta 123456789012" in md


@mock_aws
def test_cli_filtra_por_entorno(tmp_path):
    cfg = write_config(
        tmp_path,
        "environments:\n  prod-east:\n    checks: [alarms]\n  staging:\n    checks: [alarms]\n",
    )
    out = tmp_path / "r.json"
    assert main(["--config", cfg, "--env", "staging", "--format", "json", "--out", str(out)]) == 0
    assert [e["name"] for e in json.loads(out.read_text(encoding="utf-8"))["environments"]] == ["staging"]


def test_cli_entorno_inexistente_es_error_de_config(tmp_path, capsys):
    cfg = write_config(tmp_path, "environments:\n  prod-east: {}\n")
    assert main(["--config", cfg, "--env", "nope"]) == 3
    assert "nope" in capsys.readouterr().err


def test_cli_config_inexistente(tmp_path, capsys):
    assert main(["--config", str(tmp_path / "no-existe.yaml")]) == 3
    assert "no se pudo leer" in capsys.readouterr().err


def test_cli_imprime_en_consola_sin_out(tmp_path, capsys):
    cfg = write_config(tmp_path, "environments:\n  prod-east:\n    profile: perfil-que-no-existe\n")
    code = main(["--config", cfg])
    assert code == 2
    assert "Sin sesion" in capsys.readouterr().out


@pytest.mark.parametrize("fmt", ["md", "json"])
def test_render_rechaza_formato_desconocido(fmt):
    from aws_morning_report.report import render

    assert render(sample_report(), fmt)
    with pytest.raises(ValueError):
        render(sample_report(), "xml")

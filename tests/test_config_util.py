from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from aws_morning_report.checks import REGISTRY
from aws_morning_report.config import ConfigError, load_config, parse_config
from aws_morning_report.models import Level, worst
from aws_morning_report.util import days_until, format_duration, passes_filter, truncate

ROOT = Path(__file__).resolve().parent.parent


def test_config_example_es_valida_y_tiene_tres_entornos():
    cfg = load_config(ROOT / "config.example.yaml", list(REGISTRY))
    assert [e.name for e in cfg.environments] == ["prod-east", "prod-west", "staging"]
    west = cfg.select(["prod-west"])[0]
    assert west.regions == ["us-west-2", "us-east-1"]
    assert cfg.select(["staging"])[0].checks == ["asg", "alarms"]


def test_opciones_se_fusionan_modulo_defaults_entorno():
    cfg = parse_config(
        {
            "defaults": {"backup": {"max_age_hours": 40, "critical_age_hours": 90}},
            "environments": {"a": {"backup": {"max_age_hours": 12}}, "b": {}},
        }
    )
    base = {"max_age_hours": 26, "critical_age_hours": 72, "otro": 1}
    assert cfg.select(["a"])[0].options_for("backup", base) == {"max_age_hours": 12, "critical_age_hours": 90, "otro": 1}
    assert cfg.select(["b"])[0].options_for("backup", base)["max_age_hours"] == 40


@pytest.mark.parametrize(
    "data,msg",
    [
        ([], "mapa YAML"),
        ({}, "environments"),
        ({"environments": {}}, "environments"),
        ({"environments": {"a": "texto"}}, "debe ser un mapa"),
        ({"environments": {"a": {"checks": ["nada"]}}}, "desconocido"),
        ({"environments": {"a": {"checks": 3}}}, "lista de textos"),
        ({"environments": {"a": {"certs": "x"}}}, "mapa de opciones"),
        ({"environments": {"a": {}}, "workers": "muchos"}, "numeros"),
    ],
)
def test_config_invalida(data, msg):
    with pytest.raises(ConfigError, match=msg):
        parse_config(data)


def test_select_entorno_desconocido():
    cfg = parse_config({"environments": {"a": {}}})
    with pytest.raises(ConfigError, match="no definido"):
        cfg.select(["b"])


def test_yaml_invalido(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("environments: [", encoding="utf-8")
    with pytest.raises(ConfigError, match="YAML invalido"):
        load_config(p)


def test_worst_ignora_gris_y_vacio_es_verde():
    assert worst([]) is Level.GREEN
    assert worst([Level.GRAY, Level.GREEN]) is Level.GREEN
    assert worst([Level.GREEN, Level.RED, Level.YELLOW]) is Level.RED


def test_format_duration():
    assert format_duration(timedelta(minutes=15)) == "15 min"
    assert format_duration(timedelta(hours=3, minutes=20)) == "3 h 20 min"
    assert format_duration(timedelta(days=2, hours=3)) == "2 d 3 h"
    assert format_duration(timedelta(minutes=-5)) == "0 min"


def test_days_until():
    now = datetime(2026, 12, 21, tzinfo=timezone.utc)
    assert days_until(now + timedelta(days=10, hours=3), now) == 10
    assert days_until(now - timedelta(hours=1), now) == -1


def test_passes_filter_y_truncate():
    assert passes_filter("web-asg", ["web-*"], ["*-old"])
    assert not passes_filter("web-old", ["web-*"], ["*-old"])
    assert passes_filter("x", [], [])
    assert len(truncate("a" * 500, 50)) == 50

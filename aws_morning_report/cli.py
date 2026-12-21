"""Linea de comandos: python -m aws_morning_report --config config.yaml"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .checks import REGISTRY
from .config import ConfigError, load_config
from .report import render
from .runner import run_all


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="aws-morning-report",
        description="Semaforo matutino de salud multi-cuenta AWS (solo lectura).",
    )
    p.add_argument("--config", default="config.yaml", help="archivo YAML (default: config.yaml)")
    p.add_argument("--env", action="append", metavar="NOMBRE", help="solo este entorno (repetible)")
    p.add_argument("--format", choices=("md", "json"), default="md", help="formato de salida (default: md)")
    p.add_argument("--out", metavar="ARCHIVO", help="escribe la salida en este archivo en vez de la consola")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        config = load_config(args.config, list(REGISTRY))
        report = run_all(config, args.env)
    except ConfigError as exc:
        print(f"error de configuracion: {exc}", file=sys.stderr)
        return 3

    text = render(report, args.format, config.max_findings)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"reporte escrito en {args.out}", file=sys.stderr)
    else:
        sys.stdout.buffer.write(text.encode("utf-8"))  # evita errores de codificacion con emojis en Windows
        sys.stdout.flush()
    return report.exit_code


if __name__ == "__main__":
    sys.exit(main())

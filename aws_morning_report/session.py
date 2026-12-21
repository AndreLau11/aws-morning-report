"""Sesion por entorno: perfil, credenciales validas y cliente de solo lectura."""

from __future__ import annotations

from typing import Any

import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import BotoCoreError, ClientError, ProfileNotFound

from .config import EnvConfig
from .util import truncate

_BOTO_CONFIG = BotoConfig(
    retries={"max_attempts": 5, "mode": "standard"},
    connect_timeout=5,
    read_timeout=30,
    user_agent_extra="aws-morning-report",
)

# Prefijos de operaciones permitidas: lectura pura.
READ_ONLY_PREFIXES = ("describe_", "list_", "get_")
_ALWAYS_OK = {"can_paginate", "get_paginator", "get_waiter", "meta", "exceptions"}


class SessionUnavailable(Exception):
    """El entorno no tiene sesion utilizable (sin perfil, sin credenciales, token vencido...)."""


class ReadOnlyViolation(RuntimeError):
    """Se intento una operacion que no es de lectura."""


class ReadOnlyClient:
    """Envuelve un cliente boto3 y rechaza todo lo que no sea describe_/list_/get_.

    Es una defensa en profundidad: aunque un chequeo tuviera un error, no puede escribir.
    """

    def __init__(self, client: Any):
        self._client = client

    def __getattr__(self, name: str) -> Any:
        if name in _ALWAYS_OK or name.startswith(READ_ONLY_PREFIXES):
            return getattr(self._client, name)
        raise ReadOnlyViolation(f"operacion no permitida (solo lectura): {name}")


class Context:
    """Lo que recibe cada chequeo: clientes de solo lectura por servicio y region."""

    def __init__(self, session: boto3.Session, region: str, regions: list[str], account: str = ""):
        self.session = session
        self.region = region
        self.regions = regions or [region]
        self.account = account

    def client(self, service: str, region: str | None = None) -> ReadOnlyClient:
        return ReadOnlyClient(self.session.client(service, region_name=region or self.region, config=_BOTO_CONFIG))


def _identity(session: boto3.Session, region: str) -> str:
    """Llama a STS y devuelve el numero de cuenta. Es la prueba de que las credenciales sirven."""
    sts = session.client("sts", region_name=region, config=_BOTO_CONFIG)
    return str(sts.get_caller_identity()["Account"])


def open_context(env: EnvConfig) -> Context:
    """Abre la sesion del entorno o lanza `SessionUnavailable` con un motivo claro."""
    try:
        session = boto3.Session(profile_name=env.profile, region_name=env.region)
    except ProfileNotFound:
        raise SessionUnavailable(f"el perfil '{env.profile}' no existe en la configuracion local de AWS") from None
    except BotoCoreError as exc:
        raise SessionUnavailable(truncate(f"no se pudo crear la sesion: {exc}")) from None

    try:
        if session.get_credentials() is None:
            hint = f" (inicia sesion: aws sso login --profile {env.profile})" if env.profile else ""
            raise SessionUnavailable("sin credenciales" + hint)
        account = _identity(session, env.region)
    except SessionUnavailable:
        raise
    except ProfileNotFound:
        raise SessionUnavailable(f"el perfil '{env.profile}' no existe en la configuracion local de AWS") from None
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "ClientError")
        raise SessionUnavailable(f"credenciales rechazadas por STS ({code}): sesion vencida o invalida") from None
    except BotoCoreError as exc:
        # SSOTokenLoadError, UnauthorizedSSOTokenError, NoCredentialsError, EndpointConnectionError...
        raise SessionUnavailable(truncate(f"{type(exc).__name__}: {exc}")) from None
    return Context(session, env.region, env.regions, account)

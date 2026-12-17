"""The schema registry block: calls to a Confluent-compatible Schema Registry, with its
login, TLS and errors. avrodecode, kafkatail and schemaregistry carry it.

A carrier imports ``base64``, ``urllib.error``, ``urllib.parse`` and ``urllib.request``, and
names its settings ``<PREFIX>_URL``, ``_USER``, ``_PASSWORD``, ``_CA`` and ``_VERIFY``.
"""

from __future__ import annotations

import base64
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from kit_util import (
    EXIT_FAILED,
    EXIT_REFUSED,
    Env,
    UtilError,
    bad_input,
    json,
    network_hint,
    re,
    ssl,
    tls_context,
)

# --- schema registry block: begin (from template/blocks/schema_registry.py; do not edit) ---
# The block's rows for the carrier's ERRORS table: ERRORS = (..., *REGISTRY_ERRORS). A carrier
# lists its own row first for a code whose hint should name its settings.
REGISTRY_ERRORS = (
    ("LOGIN_FAILED", 3, "The registry refused the login.", "Check the registry user and password."),
    ("DENIED", 3, "The login may not read the schema.", "Ask for read access to its subject."),
    ("UNREACHABLE", 1, "The registry did not answer.",
     "Check the registry URL, and whether a firewall, proxy or VPN blocks it."),
    ("NO_SCHEMA_ID", 2, "The registry has no schema with this id.",
     "Is this the registry the producer used?"),
    ("REGISTRY_ERROR", 1, "The registry answered with an error.", "Check its health."),
    ("FILE_NOT_FOUND", 2, "The registry's CA file does not exist.",
     "Check the path in the registry's CA setting."),
)  # fmt: skip


class RegistryError(Exception):
    """A registry answer other than 2xx, 401 and 403: its HTTP status and error_code."""

    def __init__(self, status: int, code: int, message: str) -> None:
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


@dataclass
class Registry:
    url: str
    auth: tuple[str, str] | None
    ca: Path | None
    verify: bool
    timeout: float
    prefix: str  # of its settings, for the hints: AVRODECODE_REGISTRY


def registry_from(env: Env, timeout: float, prefix: str) -> Registry | None:
    """The registry ``<prefix>_URL`` names, with ``_USER``, ``_PASSWORD``, ``_CA`` and
    ``_VERIFY``; None when the URL is empty."""
    url = env.text(f"{prefix}_URL")
    if not url:
        return None
    if not re.match(r"https?://", url, re.IGNORECASE):
        raise bad_input("BAD_SETTING", f"{prefix}_URL must start with http:// or https://.")
    user = env.get(f"{prefix}_USER")
    password = env.secret(f"{prefix}_PASSWORD")
    if bool(user) != bool(password):
        raise bad_input("MISSING_SETTING", f"Set both {prefix}_USER and {prefix}_PASSWORD.")
    auth = (user, password) if user and password else None
    ca = env.path(f"{prefix}_CA", must_exist=True)
    verify = env.boolean(f"{prefix}_VERIFY", True)
    return Registry(url.rstrip("/"), auth, ca, verify, timeout, prefix)


def open_url(request: urllib.request.Request, timeout: float, context: ssl.SSLContext) -> Any:
    return urllib.request.urlopen(request, timeout=timeout, context=context)  # noqa: S310


def call(registry: Registry, method: str, path: str, body: Any = None) -> Any:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(registry.url + path, data=data, method=method)
    request.add_header("Accept", "application/vnd.schemaregistry.v1+json, application/json")
    if data is not None:
        request.add_header("Content-Type", "application/vnd.schemaregistry.v1+json")
    if registry.auth:
        token = base64.b64encode(":".join(registry.auth).encode("utf-8")).decode("ascii")
        request.add_header("Authorization", f"Basic {token}")
    context = tls_context(str(registry.ca) if registry.ca else None, registry.verify)
    try:
        with open_url(request, registry.timeout, context) as response:
            return json.loads(response.read().decode("utf-8") or "null")
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise UtilError("LOGIN_FAILED" if exc.code == 401 else "DENIED", EXIT_REFUSED,
                            f"The registry answered {exc.code}.",
                            f"Check {registry.prefix}_USER and {registry.prefix}_PASSWORD.",
                            ) from None  # fmt: skip
        try:
            detail = json.loads(exc.read().decode("utf-8"))
        except ValueError:
            detail = {}
        detail = detail if isinstance(detail, dict) else {}
        raise RegistryError(exc.code, int(detail.get("error_code") or exc.code),
                            str(detail.get("message") or exc.reason)) from None  # fmt: skip
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        raise UtilError("UNREACHABLE", EXIT_FAILED, f"The registry did not answer ({reason}).",
                        network_hint(f"{registry.prefix}_URL")) from None  # fmt: skip


def schema_by_id(registry: Registry, schema_id: int) -> tuple[str, Any]:
    """The schema with ``schema_id`` and its type (AVRO, JSON or PROTOBUF); Avro and JSON
    schemas come parsed, Protobuf as its text."""
    try:
        answer = call(registry, "GET", f"/schemas/ids/{schema_id}")
    except RegistryError as exc:
        if exc.status == 404:
            raise bad_input("NO_SCHEMA_ID", f"The registry has no schema id {schema_id}.",
                            "Is this the registry the producer used?") from None  # fmt: skip
        raise UtilError("REGISTRY_ERROR", EXIT_FAILED,
                        f"The registry answered {exc.status}: {exc.message}") from None  # fmt: skip
    kind = str(answer.get("schemaType") or "AVRO").upper()
    text = str(answer.get("schema", ""))
    return kind, (json.loads(text) if kind in ("AVRO", "JSON") else text)


def segment(text: str) -> str:
    return urllib.parse.quote(text, safe="")


# --- schema registry block: end ---

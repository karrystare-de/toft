"""The kafka block: the confluent-kafka settings for one cluster, read from the carrier's own
<NAME>_BOOTSTRAP, _SECURITY, _MECHANISM, _USER, _PASSWORD, _CA, _VERIFY, _CLIENT_CERT,
_CLIENT_KEY and _CLIENT_KEY_PASSWORD; the rules that turn a broker's error into a code; and the
admin client. The Kafka utilities carry it.

A carrier imports importlib for it.
"""

from __future__ import annotations

import importlib
from typing import Any

from kit_util import EXIT_FAILED, EXIT_REFUSED, SCRIPT_NAME, Env, bad_input, need, network_hint

# --- kafka block: begin (from template/blocks/kafka.py; do not edit) ---
KAFKA_PREFIX = SCRIPT_NAME.upper()  # of the carrier's settings: KAFKATAIL_BOOTSTRAP, ...
SECURITY = ("plaintext", "ssl", "sasl_plaintext", "sasl_ssl")
MECHANISMS = ("plain", "scram-sha-256", "scram-sha-512")

KAFKA_RULES = (
    (r"SASL authentication|Authentication failed|_AUTHENTICATION|SSL handshake",
     "LOGIN_FAILED", EXIT_REFUSED, "The broker refused the login",
     f"Check {KAFKA_PREFIX}_USER, {KAFKA_PREFIX}_PASSWORD, {KAFKA_PREFIX}_MECHANISM and "
     f"{KAFKA_PREFIX}_SECURITY."),
    (r"AUTHORIZATION_FAILED|not authorized", "DENIED", EXIT_REFUSED,
     "The login may not do this", "Ask for the ACLs the README lists."),
    (r"_TRANSPORT|_ALL_BROKERS_DOWN|Timed out|_TIMED_OUT|_RESOLVE|Failed to resolve",
     "CANNOT_CONNECT", EXIT_FAILED, "No broker answered",
     network_hint(f"{KAFKA_PREFIX}_BOOTSTRAP", f"{KAFKA_PREFIX}_SECURITY")),
)  # fmt: skip
# The block's rows for the carrier's ERRORS table: ERRORS = (..., *KAFKA_ERRORS).
KAFKA_ERRORS = tuple(
    (code, exit_code, f"{meaning}.", hint) for _, code, exit_code, meaning, hint in KAFKA_RULES
)


def kafka_config(env: Env, timeout: float) -> dict[str, Any]:
    """The client settings every Kafka client of the carrier starts from."""
    p = KAFKA_PREFIX
    env.require(f"{p}_BOOTSTRAP")
    user = env.get(f"{p}_USER")
    security = env.choice(f"{p}_SECURITY", SECURITY, "sasl_ssl" if user else "plaintext")
    mechanism = env.choice(f"{p}_MECHANISM", MECHANISMS, "plain")
    config: dict[str, Any] = {
        "bootstrap.servers": env.text(f"{p}_BOOTSTRAP"),
        "security.protocol": security.upper(),
        "client.id": f"toft-kit-{SCRIPT_NAME}",
        "socket.timeout.ms": int(timeout * 1000),
    }
    if security.startswith("sasl"):
        env.require(f"{p}_USER", f"{p}_PASSWORD")
        config |= {
            "sasl.mechanism": mechanism.upper(),
            "sasl.username": user,
            "sasl.password": env.secret(f"{p}_PASSWORD"),
        }
    elif user:
        raise bad_input(
            "BAD_SETTING",
            f"{p}_USER is set but {p}_SECURITY={security} has no login.",
            f"Set {p}_SECURITY to sasl_ssl or sasl_plaintext, or empty {p}_USER.",
        )
    if security in ("ssl", "sasl_ssl"):
        ca = env.path(f"{p}_CA", must_exist=True)
        cert = env.path(f"{p}_CLIENT_CERT", must_exist=True)
        key = env.path(f"{p}_CLIENT_KEY", must_exist=True)
        if ca:
            config["ssl.ca.location"] = str(ca)
        if bool(cert) != bool(key):
            raise bad_input("MISSING_SETTING", f"Set both {p}_CLIENT_CERT and {p}_CLIENT_KEY.")
        if cert and key:
            config |= {"ssl.certificate.location": str(cert), "ssl.key.location": str(key)}
            password = env.secret(f"{p}_CLIENT_KEY_PASSWORD")
            if password:
                config["ssl.key.password"] = password
        if not env.boolean(f"{p}_VERIFY", True):
            config |= {
                "enable.ssl.certificate.verification": False,
                "ssl.endpoint.identification.algorithm": "none",
            }
    return config


def kafka_admin() -> Any:
    """confluent_kafka.admin (a submodule the package does not import on its own)."""
    need("confluent_kafka")
    return importlib.import_module("confluent_kafka.admin")


def wait(future: Any, timeout: float) -> Any:
    """A confluent_kafka future's result; its KafkaException carries the broker's error name."""
    return future.result(timeout=timeout)


# --- kafka block: end ---

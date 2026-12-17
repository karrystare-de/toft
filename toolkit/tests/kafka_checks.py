"""What a broker says when it refuses, for the utilities that carry the kafka block
(template/blocks/kafka.py). Each text echoes the password, which must never show.

Each utility's tests name the codes they try, so the kit contract sees them:

    @pytest.mark.parametrize("code", ["LOGIN_FAILED", "DENIED", "CANNOT_CONNECT",
                                      "BAD_CLIENT_CERT", "FILE_NOT_FOUND"])
    def test_refusals_by_the_broker(code, monkeypatch, capsys):
        kafka_refusal_case(module, "make_admin", code, monkeypatch, capsys, argv=["orders"])
"""

from __future__ import annotations

import json
from typing import Any

from tool_harness import run_util

PASSWORD = "kafka-" + "Pw7"
SAYS = {
    "LOGIN_FAILED": ('KafkaError{code=_AUTHENTICATION,val=-169,str="SASL authentication error: '
                     f'Authentication failed (password {PASSWORD})"}}', 3),
    "DENIED": ('KafkaError{code=TOPIC_AUTHORIZATION_FAILED,val=29,str="Broker: Topic '
               f'authorization failed for kit:{PASSWORD}"}}', 3),
    "CANNOT_CONNECT": ('KafkaError{code=_TRANSPORT,val=-195,str="Failed to get metadata: '
                       f'Local: Broker transport failure ({PASSWORD})"}}', 1),
    "BAD_CLIENT_CERT": ('KafkaError{code=_INVALID_ARG,val=-186,str="Failed to create admin '
                        "client: ssl.key.location failed: error:0A080009:SSL routines::PEM lib "
                        f'({PASSWORD})"}}', 2),
}  # fmt: skip


class BrokerError(Exception):
    """Stands in for confluent_kafka.KafkaException: the rules read only its text."""


def kafka_refusal_case(
    module: Any,
    factory: str,
    code: str,
    monkeypatch: Any,
    capsys: Any,
    argv: list[str] | tuple[str, ...] = (),
    **env: str,
) -> None:
    """Run ``module`` with a SASL login while its client ``factory`` (make_admin,
    make_consumer, make_producer) fails as a broker does with ``code``; FILE_NOT_FOUND names
    a CA file that is not there, and no client is made."""
    prefix = module.SCRIPT_NAME.upper()
    settings = {f"{prefix}_BOOTSTRAP": "b:9092", f"{prefix}_USER": "kit",
                f"{prefix}_PASSWORD": PASSWORD, **env}  # fmt: skip
    if code == "FILE_NOT_FOUND":
        said, exit_code = "", 2
        settings |= {f"{prefix}_SECURITY": "sasl_ssl", f"{prefix}_CA": "no-such-ca.pem"}
    else:
        said, exit_code = SAYS[code]

    def refuse(config: dict[str, Any]) -> Any:
        if not said:
            raise AssertionError("no client may be made")
        raise BrokerError(said)

    monkeypatch.setattr(module, factory, refuse)
    got, data, err = run_util(module, list(argv), settings, capsys)
    assert (got, data["error"]["code"]) == (exit_code, code), data
    assert PASSWORD not in json.dumps(data) + err


class SilentRefusal:
    """A client as librdkafka gives one on a refused login: each call says only that no broker
    answered, and the reason reaches the client's error_cb when it polls."""

    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config

    def poll(self, timeout: float | None = None) -> int:
        kafka = __import__("confluent_kafka")
        self.config["error_cb"](kafka.KafkaError(
            kafka.KafkaError._AUTHENTICATION,
            f"SASL authentication error: Authentication failed (password {PASSWORD})"))  # fmt: skip
        return 0

    def __getattr__(self, name: str) -> Any:
        def call(*args: Any, **kwargs: Any) -> Any:
            kafka = __import__("confluent_kafka")
            raise kafka.KafkaException(kafka.KafkaError(
                kafka.KafkaError._TRANSPORT, "Failed to get metadata: Local: Broker transport "
                "failure"))  # fmt: skip

        return call


def silent_refusal_case(
    module: Any,
    factory: str,
    monkeypatch: Any,
    capsys: Any,
    argv: list[str] | tuple[str, ...] = (),
    **env: str,
) -> None:
    """A wrong password that the broker answers only through error_cb is LOGIN_FAILED, not
    CANNOT_CONNECT, and the password never shows."""
    monkeypatch.setattr(module, factory, SilentRefusal)
    prefix = module.SCRIPT_NAME.upper()
    settings = {f"{prefix}_BOOTSTRAP": "b:9092", f"{prefix}_USER": "kit",
                f"{prefix}_PASSWORD": PASSWORD, **env}  # fmt: skip
    got, data, err = run_util(module, list(argv), settings, capsys)
    assert (got, data["error"]["code"]) == (3, "LOGIN_FAILED"), data
    assert PASSWORD not in json.dumps(data) + err

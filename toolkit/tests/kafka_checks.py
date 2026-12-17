"""What a broker says when it refuses, for the utilities that carry the kafka block
(template/blocks/kafka.py). Each text echoes the password, which must never show.

Each utility's tests name the codes they try, so the kit contract sees them:

    @pytest.mark.parametrize("code", ["LOGIN_FAILED", "DENIED", "CANNOT_CONNECT"])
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
    make_consumer, make_producer) fails as a broker does with ``code``."""
    said, exit_code = SAYS[code]

    def refuse(config: dict[str, Any]) -> Any:
        raise BrokerError(said)

    monkeypatch.setattr(module, factory, refuse)
    prefix = module.SCRIPT_NAME.upper()
    settings = {f"{prefix}_BOOTSTRAP": "b:9092", f"{prefix}_USER": "kit",
                f"{prefix}_PASSWORD": PASSWORD, **env}  # fmt: skip
    got, data, err = run_util(module, list(argv), settings, capsys)
    assert (got, data["error"]["code"]) == (exit_code, code), data
    assert PASSWORD not in json.dumps(data) + err

"""A fake Schema Registry for the utilities that carry the schema registry block
(template/blocks/schema_registry.py): it stands in for the kit util's ``open_url``.

``answers`` maps a full URL to what the registry gives back: a dict (the JSON answer), an int
(that HTTP status, with a registry error body), an exception (raised as the network would), or
nothing (404, "Schema not found"). The calls made come back as (url, headers) pairs:

    seen = fake_registry(monkeypatch, module, {"http://reg:8081/schemas/ids/7": {...}})
"""

from __future__ import annotations

import io
import json
import urllib.error
from typing import Any


class Answer(io.BytesIO):
    def __enter__(self) -> Answer:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False


def fake_registry(monkeypatch: Any, module: Any, answers: dict[str, Any]) -> list[tuple]:
    seen: list[tuple] = []

    def fake(request: Any, timeout: float, context: Any) -> Answer:
        seen.append((request.full_url, dict(request.headers)))
        answer = answers.get(request.full_url)
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, int):
            body = io.BytesIO(b'{"error_code": 50001, "message": "Store error"}')
            raise urllib.error.HTTPError(request.full_url, answer, "err", {}, body)
        if answer is None:
            body = io.BytesIO(b'{"error_code": 40403, "message": "Schema not found"}')
            raise urllib.error.HTTPError(request.full_url, 404, "nf", {}, body)
        return Answer(json.dumps(answer).encode())

    monkeypatch.setattr(module, "open_url", fake)
    return seen

"""What the tests of the pipeline operations give them. It imports nothing of toft's, so a process a
test starts takes it as it is."""

from __future__ import annotations

from typing import Any


def document(name: str = "orders", expr: str = "amount > 1", **fields: Any) -> dict[str, Any]:
    """A pipeline as a caller gives it to be saved: read a table, keep some rows."""
    steps = [
        {"id": "read", "op": "fake_read", "args": {"table": "raw.orders"}},
        {"id": "big", "op": "fake_keep", "inputs": ["read"], "args": {"expr": expr}},
    ]
    return {"schema_version": 1, "name": name, "steps": steps, **fields}

"""A cursor's two messages. Main asks the worker that holds an open cursor for its next batch
(`BatchRequest`), and the worker answers with each batch (`BatchMessage`), until the source
runs out or main closes it; the final `RuntimeResult` comes after.

They carry no schema version: they pass only between main and the worker that already read
the ticket, whose version matched main's. A request carries a size or `close` and nothing
else, so it can never grant anything: children, answers and deferred writes are still only
the ticket's."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, ClassVar

from toft.contracts._wire import WireContract, json_value
from toft.contracts.schema import field_of, invalid_contract


@dataclass(frozen=True)
class BatchRequest(WireContract):
    """The next batch of up to `size` rows (None: the cursor's own size), or `close` it."""

    WHERE: ClassVar[str] = "batch request"

    size: int | None = None
    close: bool = False

    def __post_init__(self) -> None:
        if self.size is not None and self.close:
            raise ValueError("a batch request carries a size or close, never both")

    def to_dict(self) -> dict[str, Any]:
        return {"size": self.size, "close": self.close}

    @classmethod
    def from_dict(cls, data: Any, where: str = WHERE) -> BatchRequest:
        """Read a request. Anything else its data holds is dropped: a request grants nothing."""
        size = field_of(data, "size", int | None, where, None)
        close = field_of(data, "close", bool, where, False)
        if size is not None and close:
            raise invalid_contract(where, "holds both `size` and `close`")
        return cls(size, close)


@dataclass(frozen=True)
class BatchMessage(WireContract):
    """One batch: how many `rows` it holds, the Arrow file in the job's temp scope that holds
    them (None when there are none), whether the source ran out with it (`done`), and with the
    first one what the call can `report` by then (`FetchHandler.reports_at_once`)."""

    WHERE: ClassVar[str] = "batch message"

    rows: int
    value_file: str | None
    done: bool
    report: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "report", MappingProxyType(dict(self.report)))

    def to_dict(self) -> dict[str, Any]:
        said = {"report": json_value(self.report)} if self.report else {}
        return {"rows": self.rows, "value_file": self.value_file, "done": self.done, **said}

    @classmethod
    def from_dict(cls, data: Any, where: str = WHERE) -> BatchMessage:
        return cls(
            field_of(data, "rows", int, where),
            field_of(data, "value_file", str | None, where, None),
            field_of(data, "done", bool, where),
            field_of(data, "report", Mapping, where, {}),
        )

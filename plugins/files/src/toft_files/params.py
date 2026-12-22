"""Params of the files operations (light: no reader)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from toft.core.classification import Classification
from toft.dispatch import (
    CsvOptions,
    ExcelOptions,
    FileSource,
    FileTarget,
    JsonOptions,
    ParquetOptions,
    XmlOptions,
)
from toft.dispatch.files import FileFormat


@dataclass(frozen=True, kw_only=True)
class SourceParams(FileSource):
    """What the fetch verbs read: a file or a pattern (orders_*.csv) in a scope, or one file
    outside toft (outside=), which is copied into the call's temp scope first."""

    classification: Classification | None = field(
        default=None,
        metadata={
            "help": "The rows' level from the calling operation, when it knows a stricter one "
            "than the file's place (a shortcut reading its own download in its temp scope).",
            "internal": True,  # set by the calling operation, never a person
        },
    )


def _options(what: str, example: str) -> Any:
    return field(default_factory=dict, metadata={"help": f"{what}, as JSON, e.g. {example}."})


@dataclass(frozen=True, kw_only=True)
class WriteParams(FileTarget):
    """Where files.write puts the call's value, and as what."""

    to_name: str = field(  # required: a value has no name of its own to take
        metadata={"help": "The file's name, e.g. orders.parquet; may use {date}, {time}, {run_id}."}
    )
    format: FileFormat = field(
        default="parquet",
        metadata={"help": "What to write (default: parquet); to_name's extension must agree."},
    )
    csv: CsvOptions | dict[str, Any] = _options(
        "CSV options (delimiter, header, encoding, and null_values: the first is written for a "
        "null)",
        '{"delimiter": ";", "encoding": "utf-8-sig"}',
    )
    parquet: ParquetOptions | dict[str, Any] = _options(
        "Parquet options (compression, default zstd)", '{"compression": "snappy"}'
    )
    # --json-opts on the CLI, where --json is the global flag
    json: JsonOptions | dict[str, Any] = _options(
        "JSON options (records: where the list goes in the document)", '{"records": "data.items"}'
    )
    xml: XmlOptions | dict[str, Any] = _options(
        "XML options (records: the elements down to a record, default rows/row)",
        '{"records": "orders/order"}',
    )
    excel: ExcelOptions | dict[str, Any] = _options(
        "Excel options (sheet: its name)", '{"sheet": "Orders"}'
    )
    allow_classification: Classification | None = field(
        default=None, metadata={"help": "Write data up to this level into a laxer scope, once."}
    )

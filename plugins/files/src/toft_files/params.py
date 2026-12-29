"""Params of the files operations (light: no reader)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from toft.core.classification import Classification
from toft.core.params import Params
from toft.dispatch import (
    CsvOptions,
    ExcelOptions,
    FileSource,
    FileTarget,
    JsonOptions,
    ParquetOptions,
    XmlOptions,
)
from toft.dispatch.files import IF_EXISTS_FIELD, FileFormat, IfExists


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
    level_from: str | None = field(
        default=None,
        metadata={
            "help": "What sets `classification`, in a few words, for a refused write's hint "
            "(profile erp). A shortcut's own download only.",
            "internal": True,
        },
    )


def _options(what: str, example: str) -> Any:
    return field(default_factory=dict, metadata={"help": f"{what}, as JSON, e.g. {example}."})


SCOPE = {"help": "The storage scope.", "positional": True, "complete": "scope"}


@dataclass(frozen=True, kw_only=True)
class OneFileParams(Params):
    """One file of a scope, for an operation that takes it whatever its format: no pattern,
    no file outside toft and no options, which `SourceParams` has."""

    scope: str = field(metadata=SCOPE)
    dir: str = field(
        default="", metadata={"help": "The folder inside the scope.", "complete": "scope_path"}
    )
    name: str = field(
        metadata={
            "help": "The file name, or DIR/NAME.",
            "positional": True,
            "complete": "file",  # the scope's files, by their paths in it (or in `dir`)
        }
    )

    def source(self) -> SourceParams:
        """The file as a read's source, which `sources` finds and refuses as a read does."""
        return SourceParams(scope=self.scope, dir=self.dir, name=self.name)


@dataclass(frozen=True, kw_only=True)
class ShowParams(OneFileParams):
    """The one file files.show looks at."""


@dataclass(frozen=True, kw_only=True)
class UnpackParams(OneFileParams):
    """The archive files.unpack reads, and where its members go."""

    name: str = field(
        metadata={
            "help": "The archive (.zip, .tar, .tgz, .tar.gz, ...), or DIR/NAME.",
            "positional": True,
            "complete": "file",
        }
    )
    to_scope: str = field(
        metadata={"help": "The storage scope to unpack into.", "complete": "scope"}
    )
    to_dir: str = field(
        default="",
        metadata={
            "help": "The folder inside it, made if missing; may use {date}, {time} and {run_id}."
        },
    )
    if_exists: IfExists = field(default="fail", metadata=IF_EXISTS_FIELD)
    dry_run: bool = field(
        default=False, metadata={"help": "List what would be written or skipped; write nothing."}
    )
    allow_classification: Classification | None = field(
        default=None,
        metadata={"help": "Write the members up to this classification into a laxer scope, once."},
    )


@dataclass(frozen=True, kw_only=True)
class PackParams(FileTarget):
    """What files.pack puts in its zip (on the CLI `SCOPE DIR NAME...`) and where the zip goes:
    `FileTarget`, whose `to_name` is the archive's."""

    scope: str = field(metadata={**SCOPE, "help": "The storage scope holding the files."})
    dir: str = field(
        default="",
        metadata={
            "help": "The folder inside the scope that holds them; it comes before the names, "
            "and . is the scope's top folder (toft files pack raw . a.csv).",
            "positional": True,
            "complete": "scope_path",
        },
    )
    names: tuple[str, ...] = field(
        metadata={
            "help": "Files, folders (packed with everything in them) or patterns (*.csv) in "
            "the folder.",
            "positional": True,
            "complete": "dir_entry",
        }
    )
    to_name: str | None = field(
        default=None,
        metadata={
            "help": "The zip's name, ending in .zip; may use {date}, {time} and {run_id} "
            "(default: the folder's name, or the scope's, with .zip)."
        },
    )
    allow_classification: Classification | None = field(
        default=None,
        metadata={"help": "Write the zip up to this classification into a laxer scope, once."},
    )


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
        default=None,
        metadata={"help": "Write data up to this classification into a laxer scope, once."},
    )

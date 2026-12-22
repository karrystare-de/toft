"""The files module's operations: `files.fetch_one`, `fetch_many` and `fetch_all` over files
(light: each format's reader is imported when a call reads it).

Main plans a read: it checks the params, finds the file (the scope's level and kind come
with `storage.path`) and refuses a lake's files or a missing file before a runtime starts.
The runtime finds the same file from the ticket's answers and reads it.
"""

from __future__ import annotations

import dataclasses
import importlib
from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from toft.contracts import Issue
from toft.core.checkout import feature_text
from toft.core.classification import Classification
from toft.core.config import Config, field_default
from toft.core.scoped_paths import ScopedPath
from toft.dispatch import FetchHandler, HandlerContext
from toft.dispatch.downloads import kept_file
from toft.dispatch.fetch import Ask, Asking
from toft.dispatch.files import validate_outside
from toft.dispatch.wire import to_json
from toft_files import reading, sources
from toft_files.params import SourceParams
from toft_files.sources import Found

if TYPE_CHECKING:
    import pyarrow as pa

    from toft.dispatch import Planner

# each format's reader: the module under types/ and its function
READERS = {
    "csv": ("csv", "read"),
    "json": ("json", "read"),
    "jsonl": ("json", "read_lines"),
    "parquet": ("parquet", "read"),
    "xlsx": ("excel", "read"),
    "xml": ("xml", "read"),
}


def reader(fmt: str) -> Callable[..., reading.Tagged]:
    """The reader of format `fmt`, imported now: only a runtime reading one needs it."""
    package, function = READERS[fmt]
    return getattr(importlib.import_module(f"toft_files.types.{package}.reader"), function)


class Locating(Asking):
    """`sources.Locator` where the read runs: its own child dispatch (in a job, answered from
    the ticket, the path too)."""

    def where(self, scope: str, relative: str) -> tuple[Mapping[str, Any], ScopedPath]:
        found = self._context.dispatch("storage.path", scope=scope, relative=relative)
        return found.report, found.value


class Planning:
    """`sources.Locator` while planning: `planner.ask`, and `planner.path` for the path."""

    def __init__(self, planner: Planner) -> None:
        self._planner = planner

    def __call__(self, operation: str, /, **params: Any) -> Mapping[str, Any]:
        return self._planner.ask(operation, **params)

    def where(self, scope: str, relative: str) -> tuple[Mapping[str, Any], ScopedPath]:
        report = self._planner.ask("storage.path", scope=scope, relative=relative)
        return report, self._planner.path(scope, relative)


class Read(FetchHandler):
    """Rows of a file in a storage scope, of every file a pattern matches in one folder
    (orders_*.csv, read in name order as one table), or of one file outside toft (outside=,
    copied into the call's temp scope first). CSV, JSON, JSON Lines, Parquet, Excel or XML,
    by the extension or `format`. The rows are as strict as the files' place: a file's
    scope's; an outside file's are internal. A lake's files are refused: read its tables
    with dataset."""

    module = "files"
    source_cls = SourceParams
    history_keys = ("format", "input_count")  # scalars: history drops a list (`inputs`)

    def __init__(self) -> None:
        super().__init__()
        self._found: Found | None = None  # what the call reads, once found
        self._options: Config | None = None
        self._warnings: list[Issue] = []  # what the reader met without stopping

    @classmethod
    def plan(cls, params: SourceParams, planner: Planner) -> None:
        sources.validate(params)
        if params.outside is not None:
            validate_outside(params.outside)  # where it is, before what it holds
            fmt = params.source_format()  # before anything is copied
        elif planner.is_call_scope(params.scope):  # a shortcut's: its download is yet to run
            fmt = params.source_format()
        else:
            sources.refuse_level_from(params)
            fmt = sources.in_scope(params, Planning(planner)).format
        sources.options(params, fmt)
        feature = sources.FEATURES.get(fmt)
        if feature is not None:  # the packages that read it, which a runtime installs then
            planner.feature(feature_text(cls.module, [feature]))
        super().plan(params, planner)

    @classmethod
    def stage_source(cls, params: SourceParams, planner: Planner) -> None:
        """An outside file is copied into the call's temp scope, once the call's checks (its
        `to=` write's too) have passed: a refused call asks nothing and copies nothing."""
        if params.outside is not None:
            planner.stage(params.outside)

    def batches(self, params: SourceParams, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        self._found, self._warnings = None, []
        if params.outside is not None:
            found = sources.staged(params, self.request)
        elif (kept := kept_file(self.request, params.scope, params.name)) is not None:
            found = sources.downloaded(params, kept)
        else:
            found = sources.in_scope(params, Locating(context))
        self._found, self._options = found, sources.options(params, found.format)
        self._warnings.extend(found.warnings)
        tagged = reader(found.format)(
            found.inputs, self._options, context.config, self._warnings.append
        )
        yield from reading.rows(tagged, found.inputs, params.columns, params.add_file_column)

    def source_report(self) -> Mapping[str, Any]:
        if self._found is None:
            return {}
        report: dict[str, Any] = {
            "inputs": [item.report() for item in self._found.inputs],
            "input_count": len(self._found.inputs),
            "format": self._found.format,
        }
        changed = _changed(self._options)
        if changed:
            report["options"] = changed
        return report

    def source_warnings(self) -> Sequence[Issue]:
        return tuple(self._warnings)

    def source_label(self, params: SourceParams) -> str:
        """The file read (its path in the scope, or the outside file's name), or every file
        a pattern matches."""
        if self._found is None:
            return super().source_label(params)
        if self._found.pattern:
            return f"every file {sources.relative(params)} matches"
        return self._found.inputs[0].label

    def no_records_fix(self, params: SourceParams) -> str:
        return (
            "Nothing to do if the export was empty today; otherwise check the file and its "
            "records option."
        )

    def source_classification(self, params: SourceParams) -> Classification | None:
        return None if self._found is None else self._found.level

    @classmethod
    def planned_classification(cls, params: SourceParams, ask: Ask) -> Classification:
        return sources.level(params, ask)

    @classmethod
    def classification_origin(cls, params: SourceParams, ask: Ask) -> str:
        return sources.origin(params, ask)


def _changed(options: Config | None) -> dict[str, Any]:
    """The options given that differ from their defaults, as JSON; one without a default
    (XML's `records`) always."""
    if options is None:
        return {}
    return {
        f.name: to_json(getattr(options, f.name), f"the option {f.name}")
        for f in dataclasses.fields(options)
        if getattr(options, f.name) != field_default(f)
    }


HANDLERS = Read.verbs()

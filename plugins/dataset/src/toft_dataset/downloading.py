"""`dataset.download`: a lake table's rows, or a query's over the lakes, as a file in a scope.

It reads what the fetch verbs read (`handlers.source_of`) and, as they do, in main: no runtime is
started (ADR 0004). The rows go to a file in the call's own temp scope as they come, which storage
then moves into place whole. The file has the level of the lake: a laxer scope refuses it before a
row is read. Messages name the table and its columns, never a value.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from toft.core.config import Config
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch import Handler, Outcome, Request
from toft.dispatch.calls import own_temp
from toft.dispatch.files import (
    CsvOptions,
    ParquetOptions,
    check_folder,
    download_row,
    fill_dir_template,
    onto_disk,
    own_name,
    path_in_folder,
    refuse_other_format,
)
from toft.dispatch.row_files import RowFormat, row_format
from toft_dataset.handlers import DatasetHandler, Locating, source_of
from toft_dataset.params import DownloadParams

_BLOCKS: Mapping[str, type[CsvOptions] | type[ParquetOptions]] = {
    "csv": CsvOptions,
    "parquet": ParquetOptions,
}
QUERY = "query"  # what a file of a query's rows came from, in the call's `files` rows


class Download(DatasetHandler):
    """Write every row of a lake table, or of one SELECT over the lakes, to a file in a scope.

    Parquet or CSV: `toft dataset download sales.orders --to-scope work --to-name
    orders_{date}.parquet`. `alias.table@N` writes version N, and `sql` the rows of a query, as
    the fetch verbs read them. The rows go to the file as they come, so a table larger than the
    memory can be written. The file is as strict as its lake (a query's as the strictest lake it
    can see): a scope that holds less refuses it unless `allow_classification` allows it, once.
    What storage refuses, or `if_exists` skips, reads no row. `dry_run=True` says where the file
    would go, and reads and writes nothing."""

    name = "dataset.download"
    params_cls = DownloadParams
    safety_tier = "S1"
    history_keys = ("table", "version", "format", "rows", "dry_run")

    def on_handle(self, request: Request) -> Outcome:
        p: DownloadParams = request.params
        now = datetime.now().astimezone()
        name = own_name(p.to_name, run_id=request.run_id, now=now, example=f"orders.{p.format}")
        refuse_other_format(p.to_name, p.format, writes=tuple(_BLOCKS))
        folder = fill_dir_template(p.to_dir, run_id=request.run_id, now=now)
        check_folder(folder, "to_dir")
        fmt = _format(p)
        source, ask = source_of(p), Locating(self.context)
        level = source.planned_level(ask)
        source.plan(ask)  # a table that is not there is said before anything is made
        path = path_in_folder(folder, name)
        target = {
            "scope": p.to_scope,
            "path": path,
            "if_exists": p.if_exists,
            "allow_classification": p.allow_classification,
        }
        # storage's own refusals first: a write it refuses reads no row
        found = self._stored(dry_run=True, classification=level, **target)
        said = p.table or QUERY
        report: dict[str, Any] = {"format": p.format, "dry_run": p.dry_run}
        if p.dry_run:
            place = {"to_scope": found["scope"], "to_dir": folder, "to_name": name}
            return Outcome(
                report={**report, "would_write": [{"source": said, **place}]}, classification=level
            )
        if found["action"] == "would_skip":  # what is there stays: nothing to make
            return Outcome(
                report={**report, "files": [_row(said, {**found, "action": "skipped"})]},
                classification=level,
            )
        with own_temp(self.context, request, purpose="download") as temp:
            staged = temp.folder / name
            with onto_disk(staged) as sink:
                rows = fmt.write(source.batches(self.context, request), sink)
            level = source.level or level  # the lake's as its rows were read
            whole = str(staged.os_path_to_read())
            done = self._stored(staged=whole, classification=level, source_name=said, **target)
        report |= {**source.report(), "rows": rows, "files": [_row(said, done)]}
        if "classification_override" in done:
            report["classification_override"] = done["classification_override"]
        return Outcome(
            report=report,
            warnings=(*source.warnings(), *temp.left),
            metrics={"rows": rows},
            classification=level,
        )

    def _stored(self, **params: Any) -> Mapping[str, Any]:
        return self.context.dispatch("storage.write_file", **params).report


def _row(source: str, done: Mapping[str, Any]) -> dict[str, Any]:
    size, sha256 = done.get("size", 0), done.get("sha256")
    path = str(done["rel_path"])
    return download_row(
        source, done["scope"], path, size=size, sha256=sha256, action=done["action"]
    )


def _format(p: DownloadParams) -> RowFormat:
    """The format with the call's options; INVALID_PARAMS for options of the other one."""
    blocks: dict[str, Config] = {}
    for name, cls in _BLOCKS.items():
        given = getattr(p, name)
        blocks[name] = given if isinstance(given, cls) else cls.from_dict(given)
        if name != p.format and blocks[name] != cls():
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                f"`{name}` options do not apply to a {p.format} file",
                f"Drop `{name}`, or pass format={name!r}.",
            )
    options = blocks[p.format]
    options.validate_for_writing()  # type: ignore[attr-defined]
    return row_format(p.format, options)


HANDLERS: tuple[type[Handler], ...] = (Download,)

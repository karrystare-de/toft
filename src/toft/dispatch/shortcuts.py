"""A fetch that reads a remote file: two flows in one call.

`transfer.fetch_all(profile="sftp1", dir="out", name="orders.csv")` is planned and run as what
it stands for: a child `transfer.download` into the call's own temp scope, then a child
`files.fetch_all` of the file there. Each step is a run of its own under the call's, and the
file goes with the temp scope when the fetch is done (a cursor's: when it closes).

A module only names its download. Its `FetchHandler` gives a `RemoteFile` from
`remote_file(params)`, and its source params mix in `ReadOptions` (`format`, `columns`,
`csv={...}`, ...), which go to the files operation as given:

    class TransferFetch(FetchHandler):
        source_cls = FetchParams  # its own params and ReadOptions

        @classmethod
        def remote_file(cls, params):
            return RemoteFile(
                download="transfer.download",
                source={"profile": params.profile, "dir": params.dir, "name": params.name},
                name=params.name,
                options=params,
            )

Both children are planned in main, so what main can know is refused before anything is
downloaded: whatever the download refuses, a file whose format nothing says
(FORMAT_REQUIRED), options of another format, `to=`'s write, and a missing files plugin
(NEEDS_FILES). The rows' level is the source's (`planned_classification`), and the limits are
the calling module's own (its config's `max_rows` and `fetch_size`), never the files
module's. The download operation writes through `toft.dispatch.downloads.Delivery`, which
knows a shortcut's target and refuses a second file (MULTIPLE_FILES).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from toft.core.classification import Classification
from toft.core.errors import ErrorCategory, HandlerError
from toft.dispatch.files import ReadOptions, safe_name

if TYPE_CHECKING:
    from toft.contracts import ExecutionResult
    from toft.dispatch.handler import HandlerContext
    from toft.dispatch.planner import Planner

READ_MODULE = "files"
# what a `to_name` or a file's name reads as a placeholder or a pattern: no remote name does
_SPECIAL = re.compile(r"[{}\[\]]")


@dataclass(frozen=True, kw_only=True)
class RemoteFile:
    """The one file a fetch downloads, then reads: the module's `download` operation, that
    operation's own params naming the file (`source`; never its target), what the file is
    kept as in the call's temp scope (`name`: the remote file's own, made safe here; its
    extension says the format when `options.format` does not) and how it is read
    (`options`: the call's own params). A call that shares its rows as a file (`to_parquet`) keeps
    the download under that file's name too, `s1.response.csv`."""

    download: str
    source: Mapping[str, Any] = field(repr=False)  # what was asked for: it can hold a value
    name: str
    options: ReadOptions = field(repr=False)


@dataclass(frozen=True, kw_only=True)
class Calls:
    """A shortcut's two child calls, the same in the plan and in the job, so the ones that run
    are the ones granted. `verb` is the fetch verb, the same for the read; `limits` the verb's
    own params, as the calling module's config fills them; `scope` the call's temp scope."""

    file: RemoteFile
    scope: str
    verb: str
    limits: Mapping[str, Any]
    classification: Classification | None
    level_from: str | None

    @property
    def read(self) -> str:
        return f"{READ_MODULE}.{self.verb}"

    def download_params(self) -> dict[str, Any]:
        return {**self.file.source, "to_scope": self.scope, "to_name": self._kept_as()}

    def read_params(self) -> dict[str, Any]:
        return {
            "scope": self.scope,
            "name": self._kept_as(),
            **self.file.options.read_options(),
            "classification": self.classification,
            "level_from": self.level_from,
            **self.limits,
        }

    def plan(self, planner: Planner) -> None:
        """Plan both children: the download first, so what it refuses is said first."""
        if not planner.has_operation(self.read):
            raise _needs_files(self.file.download)
        params = self.read_params()
        planner.child(self.file.download, **self.download_params())
        planner.child(self.read, **params)

    def run(self, context: HandlerContext) -> tuple[ExecutionResult, ExecutionResult]:
        """Run them in the job: the download's result, then the read's (its value the rows,
        or for fetch_many the file's open cursor)."""
        got = context.dispatch(self.file.download, **self.download_params())
        return got, context.dispatch(self.read, **self.read_params())

    def _kept_as(self) -> str:
        name, shared = self.file.name, self.limits.get("to_parquet")
        if shared is not None:  # its caller may make several such calls in the one temp scope
            name = f"{shared.removesuffix('.parquet')}.{safe_name(name)}"
        return _SPECIAL.sub("_", safe_name(name))


def _needs_files(download: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "NEEDS_FILES",
        "reading a remote file's rows needs the files plugin",
        f"No installed plugin provides {READ_MODULE}.fetch_all, so the file can't be read "
        f"here. Main installs it with its `main` extra (uv sync --extra main); without it, "
        f"{download} still writes the file into a scope.",
    )

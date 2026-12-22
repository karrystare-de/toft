"""The transfer operations (light: the driver is imported in the job alone).

`download` brings the files a name or a pattern matches into a scope; `fetch_*` reads one as
rows, a shortcut (`toft.dispatch.shortcuts`): a child `transfer.download` into the call's own
temp scope, then a child `files.fetch_*`. `list` says what a folder holds, and `probe` is what
`toft vault test NAME` reaches.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from toft.contracts import Issue, Status
from toft.core.classification import Classification
from toft.core.errors import HandlerError, add_hint, did_you_mean
from toft.core.shell import word
from toft.dispatch import (
    Delivery,
    FetchHandler,
    Handler,
    HandlerContext,
    Outcome,
    RemoteFile,
    Request,
    connector_schema_handler,
)
from toft.dispatch.downloads import fixed_name, source_name, would_write
from toft.dispatch.fetch import Ask
from toft.dispatch.files import is_pattern, planned_name
from toft.dispatch.profiles import level_from, level_of
from toft_transfer import errors
from toft_transfer.configs import TransferConfig
from toft_transfer.engines import RESOLVE, connected, job_profile, planned_profile
from toft_transfer.params import DownloadParams, ListParams, ProbeParams, RemoteParams, SourceParams
from toft_transfer.paths import validate_dir, validate_name
from toft_transfer.remote import Remote
from toft_transfer.server import Entry

if TYPE_CHECKING:
    import pyarrow as pa

    from toft.dispatch import Planner

MODULE_NAME = "transfer"
DOWNLOAD = "transfer.download"
SHOWN_ROWS = 1_000  # of a folder's names in a report; `matched` counts them all
SHOWN_ERRORS = 20  # of the files that failed
# after one of these no other file can come
_LAST = frozenset({"SFTP_TIMEOUT", "SFTP_BROKEN", "DISK_FULL", "TOO_MUCH_DATA"})


class Probe(Handler):
    """Test a profile: compare the server's key, log in, and open the folder it starts in.

    `toft vault test NAME` runs it for a profile on sftp. A profile that does not say which key
    is the server's (its `fingerprint` setting) is HOST_KEY_UNKNOWN, and shows the key the
    server presents: no login is sent before the key is known."""

    name = "transfer.probe"
    module = MODULE_NAME
    params_cls = ProbeParams
    safety_tier = "S0"
    runs_in = "runtime"
    history_keys = ("platform", "ok", "server", "host_key")

    @classmethod
    def plan(cls, params: ProbeParams, planner: Planner) -> None:
        planned_profile(params.profile, planner, probe=True)

    def on_handle(self, request: Request) -> Outcome:
        profile = job_profile(request.params.profile, self.context)
        with connected(profile, self.context) as job:
            report = {
                "platform": "sftp",
                "ok": True,
                "server": profile.settings.address,
                "host_key": f"{job.host_key.kind} {job.host_key.fingerprint}",
                "login": job.login,
                "folder": errors.shown(job.remote.home()),
            }
        return Outcome(report=report)


class List(Handler):
    """List a folder on the server: its files, with their size and time, and its folders.

    `name` keeps the ones it is or matches (`orders_*.csv`, in the names' own case). Links,
    devices and pipes are never read, so they are named in a warning. A report, not data: no
    file is opened."""

    name = "transfer.list"
    module = MODULE_NAME
    params_cls = ListParams
    safety_tier = "S0"
    runs_in = "runtime"
    history_keys = ("profile", "matched")
    tables = {"files": {"name": str, "bytes": int, "modified": str}}

    @classmethod
    def plan(cls, params: ListParams, planner: Planner) -> None:
        planned_profile(params.profile, planner)
        validate_dir(params.dir)
        if params.name is not None:
            validate_name(params.name)

    def on_handle(self, request: Request) -> Outcome:
        p: ListParams = request.params
        profile = job_profile(p.profile, self.context)
        with connected(profile, self.context) as job:
            found, held = job.remote.listing(p.dir, p.name)
        warnings = [*_left_out(profile.name, found.others)]
        if p.name is not None and not found.files and not found.folders:
            warnings.append(_nothing_matches(p.name, held))
        if max(len(found.files), len(found.folders)) > SHOWN_ROWS:
            warnings.append(
                Issue(
                    "LIST_SHORTENED",
                    f"the first {SHOWN_ROWS:_} names are shown, of {len(found.files):_} file(s) "
                    f"and {len(found.folders):_} folder(s)",
                    "Keep the ones you want with a pattern: --name 'orders_*.csv'.",
                )
            )
        report = {
            "profile": p.profile,
            "dir": p.dir,
            "matched": len(found.files),
            "files": [_row(e) for e in found.files[:SHOWN_ROWS]],
            "folders": [errors.shown(e.name) for e in found.folders[:SHOWN_ROWS]],
        }
        return Outcome(report=report, warnings=tuple(warnings))


class Download(Handler):
    """Download the files `name` is or matches into a scope.

    Each file is read into the call's temp scope, its size compared with what the server says,
    and moved into place by storage, which checks the scope's classification and `if_exists`.
    It is named as on the server, made safe, or by `to_name` ({name}, {stem}, {ext}, {date}).
    One file that can't be read does not stop the others: the call is then partial, and names
    it. `dry_run` asks the server nothing."""

    name = DOWNLOAD
    module = MODULE_NAME
    params_cls = DownloadParams
    safety_tier = "S1"
    runs_in = "runtime"
    history_keys = ("profile", "matched", "downloaded", "bytes", "dry_run")

    @classmethod
    def plan(cls, params: DownloadParams, planner: Planner) -> None:
        dry_run = params.dry_run or planner.call_dry_run
        profile = planned_profile(params.profile, planner, dry_run=dry_run)
        _validate(params)
        planner.download_targets(
            params,
            classification=profile.level,
            sources=_known_names(params),
            level_from=level_from(params.profile),
        )

    def on_handle(self, request: Request) -> Outcome:
        p: DownloadParams = request.params
        if p.dry_run:
            return _would_download(request)
        profile = job_profile(p.profile, self.context)
        delivery = Delivery(self.context, request, classification=profile.level)
        with connected(profile, self.context) as job:
            found = job.remote.files(p.dir, p.name)
            delivery.refuse_many([errors.shown(e.name) for e in found.files])
            done = _Downloading(self.context, request, job.remote, delivery)
            done.take(found.files)
        report = {
            "profile": p.profile,
            "dir": p.dir,
            "matched": len(found.files),
            "downloaded": done.files,
            "bytes": done.bytes,
            "skipped": done.skipped,
            "dry_run": False,
        }
        return Outcome(
            done.status(),
            report,
            warnings=tuple(_left_out(profile.name, found.others)),
            errors=done.issues(),
            metrics={"bytes": done.bytes, "files": done.files},
            classification=profile.level,
        )


class _Downloading:
    """The files of one download, one after another."""

    def __init__(
        self, context: HandlerContext, request: Request, remote: Remote, delivery: Delivery
    ) -> None:
        assert isinstance(context.config, TransferConfig)
        self._limits, self._request = context.config, request
        self._remote, self._delivery = remote, delivery
        self._failed: list[HandlerError] = []
        self.files, self.bytes = 0, 0
        self.skipped: list[str] = []

    def take(self, entries: Sequence[Entry]) -> None:
        """Download `entries`. What can be known of them all is refused before the first byte:
        two of one name, the ones already in the scope, and too many or too much of the rest."""
        limits, profile = self._limits, self._remote.profile
        alone = len(entries) == 1
        named: list[tuple[Entry, str]] = []
        for entry in entries:
            try:
                named.append((entry, self._name(entry)))
            except HandlerError as exc:
                self._keep(exc, alone)
        there = self._delivery.already_there([name for _, name in named])
        self.skipped = sorted(there)
        wanted = [(entry, name) for entry, name in named if name not in there]
        if len(wanted) > limits.max_files:
            raise errors.too_many_files(profile, len(wanted), limits.max_files)
        said = sum(entry.size or 0 for entry, _ in wanted)
        if said > limits.max_download_bytes:
            raise errors.too_much_data(profile, said, limits.max_download_bytes)
        for entry, name in wanted:
            try:
                self._one(entry, name)
            except HandlerError as exc:
                self._keep(exc, alone)
                if exc.code in _LAST:
                    left = len(wanted) - self.files
                    more = (
                        f"{self.files} file(s) came and {left} did not: with --if-exists skip "
                        "(if_exists='skip') the same call brings only the rest."
                    )
                    add_hint(exc, more)
                    break

    def _name(self, entry: Entry) -> str:
        """What the server calls the file, made safe; INVALID_NAME, naming it, when neither
        that nor `to_name` can be a file's here."""
        try:
            name = source_name(self._request.params, entry.name)
            planned_name(self._request.params, self._request, name)
        except HandlerError as exc:
            said = f"`{errors.shown(entry.name)}` on the server: {exc.message}"
            raise HandlerError(exc.category, exc.code, said, exc.hint) from None
        return name

    def _one(self, entry: Entry, name: str) -> None:
        staged = self._delivery.staging()
        room = self._limits.max_download_bytes - self.bytes
        with staged.open("wb") as sink:  # nothing is kept of a file that fails
            size = self._remote.read(self._request.params.dir, entry.name, sink, room)
        self._delivery.put(staged, name)
        self.files, self.bytes = self.files + 1, self.bytes + size

    def _keep(self, exc: HandlerError, alone: bool) -> None:
        """The call goes on without the file, unless it is the only one."""
        if alone:
            raise exc
        self._failed.append(exc)

    def status(self) -> Status:
        if not self._failed:
            return Status.SUCCESS
        return Status.PARTIAL if self.files or self.skipped else Status.FAILED

    def issues(self) -> tuple[Issue, ...]:
        shown = [Issue.from_error(exc) for exc in self._failed[:SHOWN_ERRORS]]
        last = self._failed[-1:]
        if (rest := len(self._failed) - len(shown)) > 0:
            shown[-1] = Issue.from_error(last[0])  # what stopped the call, if anything did
            shown.append(
                Issue("MORE_FILES_FAILED", f"{rest} more file(s) failed", "Fix these first.")
            )
        return tuple(shown)


class SftpFetch(FetchHandler):
    """Read one file on the server as rows: CSV, JSON, JSON Lines, Parquet, Excel or XML, by
    its extension or `format`.

    The file is downloaded into the call's own temp scope, read there with the options
    `files.fetch_*` takes, and gone when the fetch is done. A pattern may match one file only
    (MULTIPLE_FILES). The rows carry the profile's classification."""

    module = MODULE_NAME
    source_cls = SourceParams

    @classmethod
    def remote_file(cls, params: SourceParams) -> RemoteFile:
        source = {"profile": params.profile, "dir": params.dir, "name": params.name}
        return RemoteFile(download=DOWNLOAD, source=source, name=params.name, options=params)

    def batches(self, params: SourceParams, context: HandlerContext) -> Iterator[pa.RecordBatch]:
        raise AssertionError("a remote file is read by files.fetch_*")

    @classmethod
    def planned_classification(cls, params: Any, ask: Ask) -> Classification:
        return level_of(ask(RESOLVE, name=params.profile))

    @classmethod
    def classification_origin(cls, params: Any, ask: Ask) -> str:
        return level_from(params.profile)


def _validate(params: RemoteParams) -> None:
    validate_dir(params.dir)
    validate_name(params.name)


def _known_names(params: DownloadParams) -> tuple[str, ...]:
    """The files the plan can name: the one asked for, or the one `to_name` fixes. A
    pattern's are known in the job (`Delivery.already_there`)."""
    if not is_pattern(params.name):
        return (source_name(params, params.name),)
    return ("file",) if fixed_name(params) else ()


def _would_download(request: Request) -> Outcome:
    """A dry run: main tested the profile, the scope and the folder, and nothing is asked of
    the server, whose files a pattern matches are then not known."""
    p: DownloadParams = request.params
    known = None if is_pattern(p.name) else source_name(p, p.name)
    warnings: list[Issue] = []
    if known is None:
        see = f"toft transfer list {word(p.profile)}" + (f" {word(p.dir)}" if p.dir else "")
        warnings.append(
            Issue(
                "FILES_NOT_KNOWN",
                "which files `name` matches is known only to the server, and a dry run asks it "
                "nothing",
                f"See them: {see} --name {word(p.name)}",
            )
        )
    report = {
        "profile": p.profile,
        "dir": p.dir,
        "dry_run": True,
        "would_write": would_write(request, [known]),
    }
    return Outcome(report=report, warnings=tuple(warnings))


def _row(entry: Entry) -> dict[str, Any]:
    return {
        "name": errors.shown(entry.name),
        "bytes": entry.size,
        "modified": _time(entry.modified),
    }


def _time(seconds: int | None) -> str | None:
    """`2026-12-22T09:30:00Z`; None for a time no calendar has."""
    if seconds is None:
        return None
    try:
        return datetime.fromtimestamp(seconds, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (OverflowError, OSError, ValueError):
        return None


def _left_out(profile: str, others: Sequence[Entry]) -> Iterator[Issue]:
    if others:
        yield Issue(
            "LINKS_LEFT_OUT",
            f"profile {profile!r}: {len(others)} link(s), device(s) or pipe(s) are left out: "
            f"{errors.listed([e.name for e in others])}",
            "Links are not followed: name the file a link leads to.",
        )


def _nothing_matches(name: str, held: Sequence[Entry]) -> Issue:
    near = did_you_mean(name, [errors.shown(e.name) for e in held])
    fix = f"{near} The folder holds {len(held)} name(s); names keep their case.".strip()
    return Issue("NOTHING_MATCHES", f"nothing in the folder is or matches `{name}`", fix)


HANDLERS: tuple[type[Handler], ...] = (
    Probe,
    List,
    Download,
    *SftpFetch.verbs(),
    connector_schema_handler(MODULE_NAME),
)

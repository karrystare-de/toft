"""The transfer operations (light: the driver is imported in the job alone).

`download` brings the files a name or a pattern matches into a scope; `fetch_*` reads one as
rows, a shortcut (`toft.dispatch.shortcuts`): a child `transfer.download` into the call's own
temp scope, then a child `files.fetch_*`. `list` says what a folder holds, and `probe` is what
`toft vault test NAME` reaches.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING, Any

from toft.contracts import Issue
from toft.core.classification import Classification
from toft.core.shell import word
from toft.dispatch import (
    Delivery,
    FetchHandler,
    Handler,
    Outcome,
    RemoteFile,
    Request,
    connector_schema_handler,
    profiles,
)
from toft.dispatch.downloads import (
    Downloading,
    fixed_name,
    listed,
    shown,
    source_name,
    would_download,
)
from toft.dispatch.fetch import Ask
from toft.dispatch.files import is_pattern
from toft.dispatch.profiles import RESOLVE, job_profile, level_from, level_of
from toft_transfer import errors
from toft_transfer.configs import MODULE, TransferConfig
from toft_transfer.engines import connected, planned_profile, read_profile
from toft_transfer.params import DownloadParams, ListParams, ProbeParams, RemoteParams, SourceParams
from toft_transfer.paths import on_server, validate_dir, validate_name
from toft_transfer.server import Entry

if TYPE_CHECKING:
    from toft.dispatch import Planner

DOWNLOAD = "transfer.download"
SHOWN_ROWS = 1_000  # of a folder's names in a report; `matched` counts them all
# the probe's reading of a profile: a `fingerprint` that can't be a key's is as none
PROBED = partial(read_profile, probing=True)


class Probe(Handler):
    """Test a profile: compare the server's key, log in, and open the folder it starts in.

    `toft vault test NAME` runs it for a profile on sftp. A profile that does not say which key
    is the server's (its `fingerprint` setting: none, or none that a key has) is
    HOST_KEY_UNKNOWN, and shows the key the server presents: no login is sent before the key is
    known."""

    name = "transfer.probe"
    module = MODULE
    params_cls = ProbeParams
    safety_tier = "S0"
    runs_in = "runtime"
    history_keys = ("platform", "ok", "server", "host_key")

    @classmethod
    def plan(cls, params: ProbeParams, planner: Planner) -> None:
        profiles.planned_profile(params.profile, planner, PROBED)

    def on_handle(self, request: Request) -> Outcome:
        profile = job_profile(request.params.profile, self.context, PROBED)
        with connected(profile, self.context) as job:
            report = {
                "platform": "sftp",
                "ok": True,
                "server": profile.settings.address,
                "host_key": f"{job.host_key.kind} {job.host_key.fingerprint}",
                "login": job.login,
                "folder": shown(job.remote.home()),
            }
        return Outcome(report=report)


class List(Handler):
    """List a folder on the server: its files, with their size and time, and its folders.

    `name` keeps the ones it is or matches (`orders_*.csv`, in the names' own case). Links,
    devices and pipes are never read, so they are named in a warning. A report, not data: no
    file is opened."""

    name = "transfer.list"
    module = MODULE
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
        profile = job_profile(p.profile, self.context, read_profile)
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
            "folders": [shown(e.name) for e in found.folders[:SHOWN_ROWS]],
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
    module = MODULE
    params_cls = DownloadParams
    safety_tier = "S1"
    runs_in = "runtime"
    history_keys = ("profile", "matched", "bytes", "dry_run")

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
        profile = job_profile(p.profile, self.context, read_profile)
        delivery = Delivery(self.context, request, classification=profile.level)
        config = self.context.config
        assert isinstance(config, TransferConfig)
        done = Downloading(
            delivery,
            profile=profile.name,
            max_files=config.max_files,
            max_bytes=config.max_download_bytes,
            last=("SFTP_TIMEOUT", "SFTP_BROKEN"),
        )
        with connected(profile, self.context) as job:
            found = job.remote.files(p.dir, p.name)
            delivery.refuse_many([e.name for e in found.files])
            done.take(found.files, lambda e, sink, room: job.remote.read(p.dir, e.name, sink, room))
        report = {"profile": p.profile, "dir": p.dir}
        return done.outcome(report, profile.level, tuple(_left_out(profile.name, found.others)))


class SftpFetch(FetchHandler):
    """Read one file on the server as rows: CSV, JSON, JSON Lines, Parquet, Excel or XML, by
    its extension or `format`.

    The file is downloaded into the call's own temp scope, read there with the options
    `files.fetch_*` takes, and gone when the fetch is done. A pattern may match one file only
    (MULTIPLE_FILES). The rows carry the profile's classification."""

    module = MODULE
    source_cls = SourceParams

    @classmethod
    def remote_file(cls, params: SourceParams) -> RemoteFile:
        source = {"profile": params.profile, "dir": params.dir, "name": params.name}
        return RemoteFile(
            download=DOWNLOAD, source=source, name=on_server(params.name), options=params
        )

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
        return (source_name(params, on_server(params.name)),)
    return ("file",) if fixed_name(params) else ()


def _would_download(request: Request) -> Outcome:
    """A dry run: main tested the profile, the scope and the folder, and nothing is asked of
    the server, whose files a pattern matches are then not known."""
    p: DownloadParams = request.params
    if not is_pattern(p.name):
        return would_download(request, [on_server(p.name)], "the server")
    see = f"toft transfer list {word(p.profile)}" + (f" {word(p.dir)}" if p.dir else "")
    unknown = Issue(
        "FILES_NOT_KNOWN",
        "which files `name` matches is known only to the server, and a dry run asks it nothing",
        f"See them: {see} --name {word(p.name)}",
    )
    return replace(would_download(request, [None], "the server"), warnings=(unknown,))


def _row(entry: Entry) -> dict[str, Any]:
    return {
        "name": shown(entry.name),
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
            f"with profile {profile!r}, {len(others)} link(s), device(s) or pipe(s) are left out: "
            f"{listed([e.name for e in others])}",
            "Links are not followed: name the file a link leads to.",
        )


def _nothing_matches(name: str, held: Sequence[Entry]) -> Issue:
    near = errors.close_name(name, [shown(e.name) for e in held])
    fix = f"{near} The folder holds {len(held)} name(s); names keep their case.".strip()
    return Issue("NOTHING_MATCHES", f"nothing in the folder is or matches `{name}`", fix)


HANDLERS: tuple[type[Handler], ...] = (
    Probe,
    List,
    Download,
    *SftpFetch.verbs(),
    connector_schema_handler(MODULE),
)

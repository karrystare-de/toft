"""Where a kit's files go: written into the call's temp scope, then moved into the scope the
call names, by storage.

The kit gets paths in one folder of the temp scope, `out/`, and nothing else to write to. What
it leaves there once it is done is what it wrote: each a regular file under a name every system
takes, no two of them one file, and nothing beside the folder. All of that is tested before the
first file moves. In main storage moves them in one call (`storage.write_files`), after it
tested the scope, its level and every name before the kit ran; a job asks main to move each
(a deferred `storage.write_file`), which its plan was granted.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import PurePath
from typing import TYPE_CHECKING, Any

from toft.contracts import Issue
from toft.core.classification import Classification
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import WINDOWS_NAME_RULE
from toft.core.paths import has_streams
from toft.core.redact import redact
from toft.core.scoped_paths import ScopedPath, hard_link_refused, unservable
from toft.dispatch.downloads import Delivery, refuse_existing, refuse_shared_names
from toft.dispatch.files import (
    check_folder,
    download_row,
    fill_dir_template,
    path_in_folder,
    safe_name,
    split_dir_name,
    target_name,
)
from toft_toolkit.inputs import Where
from toft_toolkit.params import Shape

if TYPE_CHECKING:
    from toft.dispatch import HandlerContext, Planner, Request

MAX_FILES = 10_000  # the most one call moves into a scope: as many as an archive may unpack
OUT = "out"
INTO_LAKE = (
    "Write into a folder scope, then load the file into a table: toft files fetch-all SCOPE "
    "PATH --to ALIAS.TABLE."
)


@dataclass(frozen=True)
class Target:
    """Where a call's files go (`params`: a `DownloadInto`'s fields), its folder filled in with
    the call's run id and time, and the files' level."""

    params: Any
    level: Classification
    folder: str
    when: Mapping[str, Any]

    @classmethod
    def of(cls, params: Any, level: Classification, when: Mapping[str, Any]) -> Target | None:
        """The target `params` name; None for a kit that writes nothing, or a call that names no
        scope. INVALID_PARAMS for the rest of a target without one."""
        if getattr(params, "to_scope", None) is None:
            given = [n for n in ("to_dir", "to_name") if getattr(params, n, None)]
            if given:
                raise HandlerError(
                    ErrorCategory.INVALID_INPUT,
                    "INVALID_PARAMS",
                    f"`{given[0]}` says where a file goes, and `to_scope` names no scope",
                    "Give to_scope too: the storage scope to write into.",
                )
            return None
        folder = fill_dir_template(params.to_dir, **when)
        check_folder(folder, "to_dir")
        return cls(params, level, folder, when)

    def path(self, name: str) -> str:
        return path_in_folder(self.folder, name)

    def label(self, name: str = "") -> str:
        """`SCOPE:DIR/NAME`, as a report says it; the folder itself without a name."""
        return f"{self.params.to_scope}:{self.path(name) if name else self.folder}"

    def name_of(self, written: str) -> str:
        """What a file the kit named itself is called in the scope: `to_name` filled in from its
        name, else its own. A folder the kit made in its own stays."""
        folder, name = split_dir_name(written)
        return path_in_folder(folder, target_name(self.params, name, **self.when))


def when_of(request: Request) -> dict[str, Any]:
    """The run id and the one time a call's names are filled in with: a job's plan's."""
    if request.planned is not None:
        return {"run_id": request.planned.run_id, "now": request.planned.at}
    return {"run_id": request.run_id, "now": datetime.now().astimezone()}


@dataclass(frozen=True)
class Outputs:
    """What the kit is told to write: its own fields (`values`), the names they fix (`known`),
    and whether they are the names the call gave (`named`), or the kit's own."""

    values: Mapping[str, Any]
    known: tuple[str, ...] = ()
    named: bool = False


def outputs_of(
    shape: Shape,
    params: Any,
    given: Mapping[str, Any],
    out: PurePath,
    target: Target | None,
    source: str,
) -> Outputs:
    """The kit's output fields, every one in folder `out`: nothing it would work out for itself
    (a file next to its input) leaves it. `given` are the fields it has already, and `source`
    is the name `to_name`'s placeholders take. The call's `to_name` names the file the kit must
    be told; without one a file has the name the kit gives it, made safe, and a kit that can
    write into a folder gets the folder."""
    values = dict(given)
    known: list[str] = []
    file, folder = shape.file, shape.folder
    to_name = params.to_name if target is not None else None
    named = file is not None and to_name is not None

    def by_hand(item: Any) -> str:
        return safe_name(PurePath(item.by_hand(values)).name)

    if folder is not None:
        must = folder.required or folder.by_hand is not None  # it has no default to be left at
        if must or (target is not None and not named):
            values[folder.field] = out
    if file is not None:
        if named:
            assert target is not None
            known.append(target_name(params, source, **target.when))
        elif file.by_hand is not None:
            known.append(by_hand(file))
        elif file.required:  # a kit that can also write a folder, told of none
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "INVALID_PARAMS",
                "`to_name` names no file, and the kit needs one",
                "Give to_name, e.g. to_name='{stem}.csv'.",
            )
        if known:
            values[file.field] = out / known[0]
    for item in shape.outputs:
        if item.folder or item is file or item.by_hand is None:
            continue
        known.append(by_hand(item))
        values[item.field] = out / known[-1]
    own = {o.field: values[o.field] for o in shape.outputs if o.field in values}
    return Outputs(own, tuple(known) if target is not None else (), named)


class Work:
    """The folder of the call's temp scope a kit works in: `out`, where it writes."""

    def __init__(self, temp: ScopedPath, run_id: str) -> None:
        self.folder = temp / f"kit-{run_id}"
        self.out = self.folder / OUT
        self.out.mkdir(parents=True)

    def written(self, kit: str, secrets: Sequence[str] = ()) -> list[str]:
        """The files the kit left in `out`, by their names in it. `Refused` for anything
        storage would not take, a name that holds one of `secrets`, and what was written beside
        the folder."""
        beside = [p.name for p in self.folder.iterdir() if p.name != OUT]
        if beside:
            raise Refused(kit, f"wrote {len(beside)} file(s) outside the folder it was given")
        found: list[str] = []
        _collect(kit, self.out, "", found, secrets)
        return sorted(found)


def _collect(
    kit: str, folder: ScopedPath, under: str, found: list[str], secrets: Sequence[str]
) -> None:
    """Add each file in `folder` (`under` its name in the kit's own) to `found`."""
    for path in folder.iterdir():
        name = path_in_folder(under, path.name)
        why = _problem(path, secrets)
        if why is not None:
            raise Refused(kit, f"file {len(found) + 1} it wrote {why}", name)
        if path.is_dir():
            _collect(kit, path, name, found, secrets)
        else:
            found.append(name)
        if len(found) > MAX_FILES:
            raise Refused(kit, f"it wrote more than {MAX_FILES:_} files")


def _problem(path: ScopedPath, secrets: Sequence[str]) -> str | None:
    """Why storage would not take what the kit wrote at `path`, or None when it would."""
    why = unservable(path.name)
    if why is not None:
        return f"has a name that {why}"
    if secrets and redact(path.name, secrets) != redact(path.name):
        return "has a secret of the profile in its name"
    if path.is_link():
        return "is a link"
    if has_streams(path.os_path_itself()):
        return "was given a name with a `:`, which Windows takes for a part of another file"
    if path.is_dir():
        return None
    if not path.is_file():
        return "is no regular file"
    if hard_link_refused(path.stat(), None):
        return "is a hard link: another file changes with it"
    return None


class Refused(HandlerError):
    """KIT_OUTPUT_REFUSED: storage would not take what a kit wrote, so none of it is moved. The
    message says a file by its place, as its name may come from the data and run history keeps
    a message; `file` is the name, for the report."""

    def __init__(self, kit: str, why: str, file: str | None = None) -> None:
        see = "" if file is None else " Its name is in the report, under `file`."
        super().__init__(
            ErrorCategory.INVALID_INPUT,
            "KIT_OUTPUT_REFUSED",
            f"kit {kit}: {why}, so none of its files was kept",
            f"A kit's files are regular files with plain names ({WINDOWS_NAME_RULE}): change "
            "what names them (a param, or the data they are named after), or fix the kit's "
            f"script.{see}",
        )
        self.file = file


# -- testing the target before the kit runs ---------------------------------------------------


def plan_target(target: Target, known: Sequence[str], planner: Planner, level_from: str) -> None:
    """Refuse now what storage would refuse once the kit has run: the scope, its level, and a
    file already there, as far as names are known; and grant the job its writes."""
    planner.mark_names(target.folder)
    where = planner.ask("storage.path", scope=target.params.to_scope, relative=target.folder)
    _refuse_lake(where)
    planner.download_targets(
        target.params, classification=target.level, names=known, level_from=level_from
    )


def try_target(target: Target, known: Sequence[str], context: HandlerContext) -> None:
    """`plan_target` for a kit that runs in main: storage tests its own write of the files."""
    p = target.params
    context.mark_names(target.folder, *map(target.path, known))
    _refuse_lake(context.dispatch("storage.path", scope=p.to_scope, relative=target.folder).report)
    _write_files(target, known, context, dry_run=True)


def _refuse_lake(answer: Mapping[str, Any]) -> None:
    if answer["kind"] == "lake":
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "LAKE_FILES_REFUSED",
            f"{answer['scope']} is a lake: its files are the versions of its tables, which only "
            "dataset writes",
            INTO_LAKE,
        )


def _write_files(target: Target, names: Sequence[str], context: HandlerContext, **more: Any) -> Any:
    p = target.params
    return context.dispatch(
        "storage.write_files",
        scope=p.to_scope,
        dir=target.folder,
        names=list(names),
        if_exists=p.if_exists,
        classification=target.level,
        allow_classification=p.allow_classification,
        **more,
    )


# -- moving the files into place --------------------------------------------------------------


@dataclass
class Moved:
    """What became of the kit's files: each one's name in the scope (`names`, by the name the
    kit gave it), a row for each main moved here, and what stopped the rest."""

    names: Mapping[str, str] = field(default_factory=dict)
    rows: list[dict[str, Any]] = field(default_factory=list)
    errors: tuple[Issue, ...] = ()


def move(
    target: Target, outputs: Outputs, work: Work, written: Sequence[str], context: HandlerContext,
    where: Where, request: Request,
) -> Moved:  # fmt: skip
    """Move every file the kit `written` into place, all of them tested first: no two of one
    name, and none there already unless `if_exists` says what to do with it."""
    job = request.planned is not None
    names = {n: n if outputs.named else target.name_of(n) for n in written}
    if outputs.named or not job:  # a name only a job's kit knew is told as far as it can be
        context.mark_names(*map(target.path, names.values()))
    refuse_shared_names(list(names.values()), list(names), [split_dir_name(n)[1] for n in names])
    if not names:
        return Moved()
    if job:
        return _defer(target, work, names, context, where, request)
    return _move(target, work, names, context)


def _defer(
    target: Target, work: Work, names: Mapping[str, str], context: HandlerContext, where: Where,
    request: Request,
) -> Moved:  # fmt: skip
    """Ask main for one `storage.write_file` each; it adds their rows to the call's report. Each
    file waits for it under a name that owes nothing to the kit's (`Delivery.staging`): a value of
    the call may stand in that one."""
    p = target.params
    if p.if_exists == "fail":  # a name only the kit knew
        _, folder = where(p.to_scope, target.folder)
        refuse_existing(p.to_scope, [target.path(n) for n in names.values()
                                     if (folder / n).lexists()])  # fmt: skip
    delivery = Delivery(context, request, classification=target.level)
    for own, name in names.items():
        staged = delivery.staging()
        staged.replace_from((work.out / own).os_path_to_read())
        context.dispatch(
            "storage.write_file",
            scope=p.to_scope,
            path=target.path(name),
            staged=str(staged.os_path_to_read()),
            if_exists=p.if_exists,
            classification=target.level,
            allow_classification=p.allow_classification,
            source_name=own,
        )
    return Moved(names)


def _move(target: Target, work: Work, names: Mapping[str, str], context: HandlerContext) -> Moved:
    """One `storage.write_files` for them all, from a folder where each has its final name."""
    folder = work.out
    if any(own != name for own, name in names.items()):
        folder = work.folder / "named"
        for own, name in names.items():
            place = folder / name
            place.parent.mkdir(parents=True, exist_ok=True)
            place.replace_from((work.out / own).os_path_to_read())
    sizes = {target.path(name): (folder / name).stat().st_size for name in names.values()}
    own_names = {target.path(name): own for own, name in names.items()}
    done = _write_files(target, list(names.values()), context, staged=str(folder.os_path_to_read()))
    rows = [
        download_row(own_names.get(path), target.params.to_scope, path,
                     size=sizes.get(path, 0), sha256=None, action=action)
        for action, paths in (("written", done.report["written"]),
                              ("skipped", done.report["skipped"]))
        for path in paths
    ]  # fmt: skip
    return Moved(names, rows, done.errors)


def known_names(target: Target, outputs: Outputs) -> list[str]:
    """What the files known before the kit runs are called in the scope."""
    return [n if outputs.named else target.name_of(n) for n in outputs.known]


def would_write(target: Target, outputs: Outputs) -> list[dict[str, Any]]:
    """A dry run's `would_write`: a row for each name known before the kit runs; one with no
    name when only the kit knows them."""
    return [
        {"to_scope": target.params.to_scope, "to_dir": target.folder, "to_name": name}
        for name in known_names(target, outputs) or [None]
    ]

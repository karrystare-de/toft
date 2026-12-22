"""files.unpack: a zip's or tar's members into a scope, in main, through storage (light: the
standard library). What an archive may hold is `archives`' to say; storage's
`storage.write_files` tests every target before the first write and moves the members into
place in one call."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from contextlib import ExitStack
from datetime import datetime
from typing import Any

from toft.contracts import Issue, Status
from toft.core.classification import Classification
from toft.core.errors import HandlerError
from toft.core.shell import word
from toft.dispatch import Handler, Outcome, Request
from toft.dispatch.calls import own_temp
from toft.dispatch.files import check_folder, fill_dir_template
from toft_files import archives, sources
from toft_files.archives import Member
from toft_files.handlers import Locating
from toft_files.params import SourceParams, UnpackParams
from toft_files.sources import Input

# why unpack refuses a lake as its target, and what to do instead
INTO_LAKE = (
    "its files are the versions of its tables, which only dataset writes",
    "Unpack into a folder scope, then load a file into a table: toft files fetch-all SCOPE "
    "PATH --to ALIAS.TABLE.",
)
# storage.write_files' FILE_EXISTS in unpack's words: a member keeps its path, so it can't
# take a free name, and a folder in its place takes no --if-exists
EXISTS_HINT = "Pass --if-exists overwrite or skip, or unpack into an empty folder with --to-dir."
FOLDER_HINT = (
    "A member can't replace a folder: move the folder out of the way, or unpack into an empty "
    "folder with --to-dir."
)
CHILD_RUN = " (child run "  # how the hint of a child's error names the run


class Unpack(Handler):
    """Unpack a zip or tar archive into a scope; refuses links, unsafe paths, bombs and lakes.

    `toft files unpack raw in/batch.zip --to-scope work --to-dir 2026`. A `.zip`, `.tar`,
    `.tgz`, `.tar.gz`, `.tbz`, `.tbz2`, `.tar.bz2`, `.txz` or `.tar.xz` file; each member keeps
    its path under `to_dir`. Archives come from outside toft, so everything that can fail does
    before the first write: the listing (no link, device or FIFO; no path that is absolute,
    names a drive, holds `..` or a backslash; no name Windows refuses; no two members that are
    one file where case does not matter; at most 10,000 members; no bomb; at most
    `FilesConfig.max_unpack_bytes` declared; a tar that ends as a tar), then storage's test of
    every target (the scope and its level, `if_exists`), then every member copied into a temp
    scope (its bytes counted against its header). Then storage moves them into place in one
    call; a failure there is PARTIAL, listing what was `written`. A lake is refused, as the
    source and as the target. Empty folders are not made, and an archive inside is written as
    it is. The members take the archive's level: `allow_classification` lets them into a laxer
    scope, once. `dry_run=True` lists what would be written or skipped, and copies nothing out.
    """

    name = "files.unpack"
    module = "files"
    params_cls = UnpackParams
    safety_tier = "S1"
    history_keys = (
        "scope",
        "path",
        "to_scope",
        "member_count",
        "bytes",
        "classification",
        "dry_run",
    )

    def on_handle(self, request: Request) -> Outcome:
        p: UnpackParams = request.params
        source = SourceParams(scope=p.scope, dir=p.dir, name=p.name)
        source.check()  # a name that is empty, or holds a folder
        if archives.kind_of(p.name) is None:
            raise archives.not_an_archive(sources.relative(source))
        folder = fill_dir_template(p.to_dir, run_id=request.run_id, now=datetime.now().astimezone())
        check_folder(folder, "to_dir")
        # what storage says of the target and the source, before the archive is read
        locator = Locating(self.context)
        sources.refuse_lake(locator("storage.path", scope=p.to_scope, relative=folder), INTO_LAKE)
        item, level = sources.one_file(source, locator, "unpack reads")
        call = _Call(p, folder, item, level)
        with ExitStack() as temps:
            with archives.opened(item, archives.MAX_MEMBERS) as archive:
                members = archive.members(self.context.config.max_unpack_bytes)
                if not members:
                    return call.empty()
                tested = self._write_files(call, members, dry_run=True)
                # storage's word on each member, in the order given
                actions = zip(members, tested["actions"].values(), strict=True)
                writes = [m for m, action in actions if action != "would_skip"]
                if p.dry_run or not writes:  # or every member is there already
                    tested["bytes"] = sum(m.size for m in writes)
                    return call.outcome(members, tested)
                temp = temps.enter_context(own_temp(self.context, request))
                archive.extract(writes, temp.folder)
            # the archive is closed: a member may replace it (if_exists="overwrite")
            staged = str(temp.folder.os_path_to_read())
            done = self._write_files(call, writes, staged=staged)
        done["skipped"] = [*tested["skipped"], *done["skipped"]]  # a file came meanwhile
        outcome = call.outcome(members, done)
        return dataclasses.replace(outcome, warnings=(*outcome.warnings, *temp.left))

    def _write_files(self, call: _Call, members: Sequence[Member], **more: Any) -> dict[str, Any]:
        """storage.write_files of `members` into the target: its report, with the `errors` of
        one that stopped part way, or its error raised (nothing was written), FILE_EXISTS in
        unpack's words."""
        p = call.params
        try:
            result = self.context.dispatch(
                "storage.write_files",
                scope=p.to_scope,
                dir=call.folder,
                names=[m.path for m in members],
                if_exists=p.if_exists,
                allow_classification=p.allow_classification,
                classification=call.level,
                **more,
            )
        except HandlerError as exc:
            raise _in_unpack_words(exc) from None
        return {**result.report, "errors": result.errors}


HANDLERS: tuple[type[Handler], ...] = (Unpack,)


@dataclasses.dataclass(frozen=True)
class _Call:
    """One unpack: its params, the target folder, the archive, and the members' level."""

    params: UnpackParams
    folder: str
    item: Input
    level: Classification

    def outcome(self, members: Sequence[Member], done: Mapping[str, Any]) -> Outcome:
        """Where the archive is (`scope`, `path`) and went (`to_scope`), how many files it
        holds (`member_count`), the paths `written` and `skipped` in `to_scope` (or that would
        be, in a dry run), the bytes written, and the members' level with the override storage
        recorded. `done` with errors is PARTIAL: what was written stays, listed."""
        p = self.params
        report: dict[str, Any] = {
            "scope": p.scope,
            "path": self.item.label,
            "to_scope": p.to_scope,
            "written": list(done["written"]),
            "skipped": list(done["skipped"]),
            "member_count": len(members),
            "bytes": done["bytes"],
            "classification": self.level,
        }
        if done.get("classification_override") is not None:
            report["classification_override"] = done["classification_override"]
        if p.dry_run:
            report["dry_run"] = True
        errors = tuple(done.get("errors", ()))
        status = Status.PARTIAL if errors else Status.SUCCESS
        return Outcome(status, report=report, errors=errors, classification=self.level)

    def empty(self) -> Outcome:
        """An archive with no file in it: no error, but said."""
        warning = Issue(
            "ARCHIVE_EMPTY",
            "the archive holds no files; nothing was written",
            f"See what it lists: toft files show {word(self.params.scope)} {word(self.item.label)}",
        )
        nothing = self.outcome((), {"written": (), "skipped": (), "bytes": 0})
        return dataclasses.replace(nothing, warnings=(warning,))


def _in_unpack_words(exc: HandlerError) -> HandlerError:
    """`exc`, storage.write_files' error, with FILE_EXISTS's hint in unpack's flags (the child
    run it names kept)."""
    if exc.code == "FILE_EXISTS":
        _, named, run = (exc.hint or "").rpartition(CHILD_RUN)
        hint = FOLDER_HINT if exc.message.endswith("as a folder") else EXISTS_HINT
        exc.hint = f"{hint}{named}{run}" if named else hint
    return exc

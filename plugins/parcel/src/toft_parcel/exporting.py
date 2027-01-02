"""`parcel.export`: some things, with all they need, in one file in a folder of the owner's.

Everything that can be refused is refused first. Then it is written beside its place, under a name
that says it is half (`.RUN.toft-part`), and gets its own only when it is whole and on the disk: so
no parcel is ever there half, and nothing that was there is written over. What a process that died
left is known by the level's catalog (`ParcelCatalog.exports`), and that it died by the lock that
each export holds: `parcel.doctor` clears it."""

from __future__ import annotations

import os
import shutil
import threading
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from datetime import date
from typing import Any

from toft.contracts import Issue
from toft.core import locks
from toft.core.ages import now, stamp
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.level_copy import disk_full, is_full
from toft.core.names import name_problem
from toft.core.packages import toft_version
from toft.core.personal import personal_part
from toft.core.scoped_paths import OutsidePath, ScopedPath
from toft.core.sizes import Progress
from toft.dispatch import Outcome, Request
from toft.dispatch.files import safe_name
from toft_parcel.base import ParcelHandler
from toft_parcel.catalog import ParcelCatalog
from toft_parcel.gathering import Gathered, Gathering, Going, and_more, batches
from toft_parcel.params import LEAST, ExportParams
from toft_parcel.planning import GOING, LEFT_OUT
from toft_parcel.sealed import sealing_into
from toft_parcel.zipped import Head, ParcelWriter

LOCKS = ("parcels", "exports")  # the folder of the locks that say which exports run
PART = ".{}.toft-part"  # a parcel that isn't whole yet, by its run
SPARE = 32 * 2**20  # bytes of room beside a parcel's own
LONGEST = 180  # bytes of a file's name, with its date and its ending
ALONE = "parcel"  # what a file is called that says nothing of what is in it
OUT_AT_ONCE = 100  # things a module gives in one call
THE_PARCEL = ("the parcel", "the folder that it goes to")
NOT_LOOKED_THROUGH = Issue(
    "NOT_LOOKED_THROUGH",
    "nobody looked through the texts in this parcel for passwords and for names that are yours "
    "alone",
    "Read what is in it before you send it: toft parcel look FILE names each thing.",
)


class Export(ParcelHandler):
    """Write things of the level, with all that they need, into one file in a folder of yours.

    With a password the file is encrypted: toft keeps the password nowhere, and without it nobody
    opens the parcel again, you neither. Without one it is a zip that anyone can look into. The
    things stay here as they are. In another toft: toft parcel take FILE."""

    name = "parcel.export"
    params_cls = ExportParams
    safety_tier = "S1"
    full_help = True
    history_keys = ("for_whom", "sealed", "count", "bytes", "dry_run")
    tables = {"things": GOING, "left_out": LEFT_OUT}

    def on_handle(self, request: Request[ExportParams]) -> Outcome:
        p = request.params
        refuse_short(p.password)
        refuse_no_folder(p.to)
        refuse_name(p.name)
        gathered = self.gathered(p)
        sealed = p.password is not None
        names = file_names(p.name or called(gathered, sealed), self.context.called_at.date(),
                           sealed=sealed)  # fmt: skip
        name = next(name for name in names if not (p.to / name).lexists())
        report = {
            "file": str(p.to / name), "for_whom": p.for_whom, "sealed": sealed,
            "dry_run": p.dry_run, **gathered.said(),
        }  # fmt: skip
        warnings = gathered.warnings()
        if p.for_whom == "someone":
            warnings += (NOT_LOOKED_THROUGH,)
        if p.dry_run:
            return Outcome(report=report, warnings=warnings)
        if free_at(p.to) < gathered.bytes + SPARE:
            raise disk_full(*THE_PARCEL)
        self._stopped = threading.Event()
        self._progress = Progress(gathered.bytes, verbs=("writing", "wrote"))
        with self.context.waits_for(self._stopped.set), self._staged(request, p.to) as part:
            self._written(part, self._head(gathered, p), gathered, p)
            name = self._placed(p.to, part, name, names)
        self._progress.finish()
        bytes_ = (p.to / name).stat().st_size
        report |= {"file": str(p.to / name), "file_bytes": bytes_}
        return Outcome(report=report, warnings=warnings, metrics={"bytes": bytes_})

    def gathered(self, p: ExportParams) -> Gathered:
        """What goes in. PARCEL_CANT_HOLD when something that was asked for can't."""
        gathered = Gathering(self.context, self.carried).gather(p.things)
        cant = [f"{one.name} {one.why}" for one in gathered.left_out if one.asked]
        if cant:
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "PARCEL_CANT_HOLD",
                f"not everything that you asked for can go: {and_more(cant)}",
                "Leave it out, or bring it back first. toft parcel plan says it of each.",
            )
        return gathered

    def _head(self, gathered: Gathered, p: ExportParams) -> Head:
        types = {one.need.type for one in gathered.going}
        mine = p.for_whom == "me"
        return Head(
            parcel=new_id(),
            made_by=toft_version(),
            made_at=stamp(now()),
            for_someone=not mine,
            level=self.context.tenant.name if mine else None,
            schemas={type_: self.carried[type_].schema for type_ in sorted(types)},
            things=[one.line for one in gathered.going],
        )

    # -- the file ------------------------------------------------------------------------------

    @contextmanager
    def _staged(self, request: Request, folder: OutsidePath) -> Iterator[OutsidePath]:
        """The place of the half parcel, and nothing left of it once the block is done."""
        tenant, run = self.context.tenant, request.run_id
        part = folder / PART.format(run)
        held = locks.LockFolder.of(tenant, *LOCKS).take_use(run.lower())
        if held is None:
            raise not_written("its lock can't be taken")
        try:
            with ParcelCatalog.for_tenant(tenant) as catalog:
                catalog.begin_export(run, folder.absolute, part.name)
            try:
                yield part
            except OSError as exc:  # its text may name more than the file
                if is_full(exc):
                    raise disk_full(*THE_PARCEL) from None
                raise not_written(type(exc).__name__) from None
            finally:
                part.unlink(missing_ok=True)
                with ParcelCatalog.for_tenant(tenant) as catalog:
                    catalog.end_export(run)
        finally:
            locks.drop(*held)

    def _written(self, part: OutsidePath, head: Head, gathered: Gathered, p: ExportParams) -> None:
        """Write the whole parcel, down to the disk."""
        with part.parent.held() as folder, folder.create(part.name) as raw:
            sealing = nullcontext(raw) if p.password is None else sealing_into(raw, p.password)
            with sealing as out, ParcelWriter(out, head, self._wrote) as writer:
                self._things(writer, gathered, for_someone=head.for_someone)
                writer.end(self._links(gathered))
            raw.flush()
            os.fsync(raw.fileno())

    def _things(self, writer: ParcelWriter, gathered: Gathered, *, for_someone: bool) -> None:
        for operation, some in self._calls(gathered):
            ids = [one.ref for one in some]
            given = self.context.dispatch(operation, ids=ids, for_someone=for_someone).value
            things = {thing.id: thing for thing in given}
            for one in some:
                if one.ref not in things:
                    raise changed_meanwhile()
                writer.thing(one.line, things[one.ref])

    def _calls(self, gathered: Gathered) -> Iterator[tuple[str, list[Going]]]:
        """The things in their order, in runs that one module gives in one call."""
        run: list[Going] = []
        for one in gathered.going:
            if run and self.carried[run[0].need.type].out != self.carried[one.need.type].out:
                yield from self._cut(run)
                run = []
            run.append(one)
        yield from self._cut(run)

    def _cut(self, run: list[Going]) -> Iterator[tuple[str, list[Going]]]:
        for some in batches(run, OUT_AT_ONCE):
            yield self.carried[some[0].need.type].out, some

    def _links(self, gathered: Gathered) -> list[dict[str, Any]]:
        """Each link between two things that are in it."""
        there = [one.ref for one in gathered.going]
        found = []
        for ids in batches(there):
            said = self.context.read("artifacts.linked", ids=ids, direction="out").report["links"]
            found += [
                {
                    "source": link["of"], "type": link["type"], "target": link["id"],
                    "revision": link["revision"], "created_at": link["created_at"],
                    "written_by": link["written_by"],
                }
                for link in said
                if link["id"] in there and personal_part(link["of"]) is None
            ]  # fmt: skip
        return found

    def _wrote(self, count: int) -> None:
        """Called between two pieces: here a Cancel is heard."""
        if self._stopped.is_set():
            raise KeyboardInterrupt
        left = self._progress.total - self._progress.done
        self._progress.add(min(count, max(left, 0)))

    @staticmethod
    def _placed(folder: OutsidePath, part: OutsidePath, name: str, more: Iterator[str]) -> str:
        """Give the whole parcel its name, or the next one when another program took that."""
        with folder.held() as held:
            while True:
                try:
                    held.move_in(part.os_path_to_write(), name, new=True)
                except FileExistsError:
                    name = next(more)
                else:
                    return name


# -- how it is called --------------------------------------------------------------------------


def called(gathered: Gathered, sealed: bool) -> str:
    """The NAME of a file that got none. Anyone can read it, so one with a password says nothing."""
    asked = [one.need.name for one in gathered.going if one.needed_by is None]
    if sealed or len(asked) != 1:
        return ALONE
    short = asked[0].encode()[:LONGEST].decode(errors="ignore")
    return safe_name(short.replace("/", "_").replace("\\", "_"))


def file_names(name: str, day: date, *, sealed: bool) -> Iterator[str]:
    """NAME-DATE.toft.zip, NAME-DATE (2).toft.zip, and on."""
    ending = ".toft" if sealed else ".toft.zip"
    number = 1
    while True:
        more = f"-{day.isoformat()}{'' if number == 1 else f' ({number})'}{ending}"
        room = LONGEST - len(more.encode())
        yield name.encode()[:room].decode(errors="ignore").rstrip(" .") + more
        number += 1


# -- what is refused ---------------------------------------------------------------------------


def refuse_short(password: str | None) -> None:
    if password is not None and len(password) < LEAST:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "PASSWORD_TOO_SHORT",
            f"a parcel's password has at least {LEAST} characters",
            "The file may lie anywhere, for as long as anyone likes: take four words that don't "
            "belong together. Without a password anyone can read it: leave --password out.",
        )


def refuse_no_folder(folder: OutsidePath) -> None:
    if folder.is_dir():
        return
    if folder.exists():
        code, what = "NOT_A_FOLDER", "`to` is a file"
    else:
        code, what = "FOLDER_NOT_FOUND", "`to` names no folder"
    raise HandlerError(
        ErrorCategory.NOT_FOUND, code, what, "Give a folder that is there, such as --to ."
    )


def refuse_name(name: str | None) -> None:
    if name is None:
        return
    why = name_problem(name)
    if why is not None and "reserved" not in why:  # the date after it makes it none
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_NAME",
            f"`name` {why}",
            "Give a plain name without an ending: toft adds the date and .toft.",
        )


def free_at(folder: OutsidePath | ScopedPath) -> int:
    return shutil.disk_usage(folder.os_path_to_read()).free


def not_written(why: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.RESOURCE,
        "PARCEL_NOT_WRITTEN",
        f"the parcel can't be written to its folder ({why})",
        "Choose a folder that you can write to, on a drive that stays there: --to FOLDER. Nothing "
        "of the parcel is left.",
    )


def changed_meanwhile() -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "CHANGED_MEANWHILE",
        "something that goes into the parcel was deleted as it was written",
        "Make the parcel again: nothing of this one is left.",
    )


HANDLERS = (Export,)

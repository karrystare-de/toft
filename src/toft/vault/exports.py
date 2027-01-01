"""`vault export` and `vault import`: the active profiles with their secrets, in a file encrypted
with a passphrase (`portable`), and back.

- Export writes a new file atomically (`OutsidePath.open("wb")`: staged beside it at mode
  0600, then moved into place), never over a file and never inside a git worktree: an export
  holds secrets, and git holds source only. Each refusal comes before any secret is read. A
  child call without `path` (backup) gets the encrypted bytes as the call's value, which no
  run keeps; a top-level call must name a file.
- Import reads a file, or a module's bytes given as the call's value (the export's bytes,
  as export gives them: never a param, so never recorded). It checks every profile before it
  writes any. A profile whose platform no plugin provides, or whose values the vault would
  refuse, is refused on its own and the rest import (PARTIAL). A name that exists is a
  conflict: without `on_conflict` nothing is written. Each profile goes in through
  `vault.add`'s own path (row, secret, artifact, undone together), so an import never leaves
  half a profile. `dry_run` writes nothing at all.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import Any, Literal

from toft.contracts import Issue, Status
from toft.core import ages
from toft.core.ages import stamp, time_of
from toft.core.descriptions import refuse_secret
from toft.core.errors import ErrorCategory, HandlerError, add_hint
from toft.core.params import Params
from toft.core.scoped_paths import Outside, OutsidePath
from toft.dispatch import Outcome, Request
from toft.vault import portable, profiles
from toft.vault.catalog import ProfileRow, VaultCatalog
from toft.vault.handlers import VaultHandler

_PASSPHRASE_HELP = "The passphrase it is encrypted with (- types it hidden); never kept."


@dataclass(frozen=True, kw_only=True)
class ExportParams(Params):
    # path first: a terminal asks for the file, then the passphrase (twice: a typo would seal
    # the export with a passphrase nobody knows)
    path: OutsidePath | None = field(
        default=None,
        metadata={
            "help": "A new file to write, outside any git worktree, e.g. ~/vault.tftvault.",
            "ask": True,
            "outside": Outside(write=True),
        },
    )
    passphrase: str = field(metadata={"help": _PASSPHRASE_HELP, "secret": True, "confirm": True})


class Export(VaultHandler):
    """Export the active profiles, with their secrets, to a new file encrypted with a passphrase."""

    name = "vault.export"
    params_cls = ExportParams
    safety_tier = "S1"
    history_keys = ("path", "profiles")

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        _check_passphrase(p.passphrase)
        if p.path is None and request.caller is None:  # only a module can use the bytes
            raise HandlerError(
                ErrorCategory.INVALID_INPUT,
                "EXPORT_PATH_REQUIRED",
                "an export needs a file to write",
                "Name a new file: toft vault export --path FILE (in Python: path=...).",
            )
        if p.path is not None:
            check_new_file(p.path)  # refused before any secret is read
        with VaultCatalog.for_tenant(self.tenant) as cat:
            entries = [self.entry(row) for row in cat.all()]
        plaintext = portable.document(entries, exported_at=stamp(ages.now()))
        blob = portable.seal(plaintext, p.passphrase)
        if p.path is not None:
            write_new(p.path, blob)
        needs = [e.name for e in entries if e.needs_secret]
        report = {
            "path": None if p.path is None else str(p.path),
            "profiles": len(entries),
            "needs_secret": needs,
        }
        return Outcome(
            report=report,
            warnings=needs_secret(needs, "were exported"),
            metrics={"profiles": len(entries)},
            # the encrypted export, for a child (backup): the Dispatcher never records it
            value=blob if p.path is None else None,
        )

    def entry(self, row: ProfileRow) -> portable.Entry:
        """A profile as exported: with its secret, or marked as needing one when its store
        entry is gone."""
        secret = self.read_secret(row) if row.has_secret else None
        return portable.Entry(
            **vars(row.profile()),
            id=row.id,
            secret=secret,
            needs_secret=row.has_secret and secret is None,
        )


def _check_passphrase(passphrase: str) -> None:
    if passphrase == "":
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "a passphrase cannot be empty",
            "Give one: --passphrase - (typed hidden; in Python, the parameter `passphrase`).",
        )


def needs_secret(names: Sequence[str], what: str) -> tuple[Issue, ...]:
    """NEEDS_SECRET: profiles that need their secret set again, with the command for each."""
    if not names:
        return ()
    fixes = "; ".join(profiles.set_secret(n) for n in names[:3])
    return (
        Issue(
            "NEEDS_SECRET",
            f"{len(names)} profile(s) {what} without the secret they need: {', '.join(names)}",
            f"Set the secret of each: {fixes}" + (" (and so on)" if len(names) > 3 else ""),
        ),
    )


# -- files -------------------------------------------------------------------------------------


def check_new_file(path: OutsidePath) -> None:
    """A new export file: not inside a git worktree, not there yet, in a folder that exists.
    Errors name the param, never the path."""
    if path.in_git_worktree():
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "PATH_IN_SOURCE_TREE",
            "`path` is inside a git worktree",
            "Export outside source control, e.g. --path ~/vault.tftvault: an export holds "
            "your secrets, and git holds source only.",
        )
    if path.exists():
        raise _exists()
    if not path.holder_exists():
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "FOLDER_NOT_FOUND",
            "the folder that would hold `path` does not exist",
            "Create it first, or name a file in a folder that exists.",
        )


def write_new(path: OutsidePath, data: bytes) -> None:
    """Write `data` to the new file `path`: staged beside it (readable by its owner only on
    POSIX), then moved into place, so a reader never sees half of it. A file made there in
    between is never replaced (the stage is dropped). A folder that refuses either step is
    EXPORT_NOT_WRITTEN, and the stage is removed."""
    try:
        with path.open("wb") as fh:
            fh.write(data)
            if path.exists():  # made since the check: leaving the block drops the stage
                raise _exists()
    except OSError as exc:  # its text may name more than the file: its type only
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "EXPORT_NOT_WRITTEN",
            f"could not write `path` ({type(exc).__name__})",
            "Choose a folder you can write to: a file another program holds open, a synced "
            "or protected folder can refuse it.",
        ) from None


def _exists() -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "FILE_EXISTS",
        "`path` names a file that exists",
        "Export to a new file: --path NEW_FILE (an export never replaces a file).",
    )


# -- import ------------------------------------------------------------------------------------

OnConflict = Literal["skip", "rename", "replace"]


@dataclass(frozen=True, kw_only=True)
class ImportParams(Params):
    path: OutsidePath | None = field(
        default=None,
        metadata={
            "help": "The export file: from toft vault export, or main's old metadata-only export.",
            "ask": True,
        },
    )
    passphrase: str | None = field(
        default=None,
        metadata={
            "help": "The passphrase it was exported with (- types it hidden); main's old "
            "metadata-only export needs none.",
            "secret": True,
            "ask": True,
        },
    )
    on_conflict: OnConflict | None = field(
        default=None,
        metadata={
            "help": "For a profile whose name is taken: skip it, rename it (NAME-2) or replace "
            "the one here (archived). Default: import nothing and list them.",
            "asks_first": {
                "replace": "Each profile here whose name is taken is archived, and its secret is "
                "deleted from the OS keyring."
            },
        },
    )
    dry_run: bool = field(
        default=False,
        metadata={"help": "Show what would be added, renamed, replaced, skipped and refused."},
    )


class _Action(StrEnum):
    """What the import does with one profile of the file."""

    ADD = "add"
    RENAME = "rename"  # to the step's `name`
    REPLACE = "replace"  # the one here is archived
    SKIP = "skip"
    CONFLICT = "conflict"  # a dry run without `on_conflict`: what it would refuse


_WRITES = (_Action.ADD, _Action.RENAME, _Action.REPLACE)


@dataclass(frozen=True)
class _Step:
    """What the import does with one profile of the file. `carries`: a replace whose entry
    needs a secret it lacks keeps the secret of the profile it replaces."""

    entry: portable.Entry
    action: _Action
    name: str
    carries: bool = False


@dataclass(frozen=True, kw_only=True)
class _Imported:
    """What an import did (or, in a dry run, would do), for its report. `notes`: the warnings
    of the profiles it replaced."""

    doc: portable.Document
    path: str | None
    dry_run: bool
    steps: list[_Step]
    conflicts: list[str]
    refused: dict[str, HandlerError]
    artifacts: list[str] = field(default_factory=list)
    notes: list[Issue] = field(default_factory=list)


class Import(VaultHandler):
    """Import profiles, with their secrets, from a file vault export wrote."""

    name = "vault.import"
    params_cls = ImportParams
    safety_tier = "S1"
    history_keys = ("path", "dry_run")

    def on_handle(self, request: Request) -> Outcome:
        p = request.params
        blob = _source(p.path, request.value, request.caller)
        if p.passphrase is not None:
            _check_passphrase(p.passphrase)
        doc = portable.read(blob, p.passphrase)
        for e in doc.entries:  # what the file holds is this call's to redact
            if e.secret:
                self.context.mark_secret(e.secret)
        refused = dict(doc.refused)  # a profile the file itself can't give
        ready: list[portable.Entry] = []
        for entry in doc.entries:  # every profile is checked before any is written
            try:
                ready.append(self.check(entry))
            except HandlerError as exc:
                refused[entry.name] = exc
        with VaultCatalog.for_tenant(self.tenant) as cat:
            taken = {n.lower() for n in cat.names()}  # names are compared without case
            conflicts = [e.name for e in ready if e.name.lower() in taken]
            if conflicts and p.on_conflict is None and not p.dry_run:
                raise _conflict(conflicts, "nothing was imported")
            steps = [self.carrying(cat, s) for s in _plan(ready, taken, p.on_conflict, refused)]
            odd = {s.name: self.odd(s) for s in steps if s.action in _WRITES}
            imported = _Imported(
                doc=doc,
                path=None if p.path is None else str(p.path),
                dry_run=p.dry_run,
                steps=steps,
                conflicts=conflicts,
                refused=refused,
            )
            if not p.dry_run:
                self.apply(cat, imported)
            written = (s for s in imported.steps if s.action in _WRITES)
            imported.notes.extend(one for s in written for one in odd[s.name])
        return _outcome(imported)

    def check(self, entry: portable.Entry) -> portable.Entry:
        """`entry` as the vault would add it (its environment and settings checked), or the
        error that refuses it: `vault.add`'s checks (`check_new`), after an import's own
        (an old export's archived profile). A setting that its platform has not, or that can be
        no number where it says that it is one, is no reason to leave the profile and its secret
        behind (`odd_settings`)."""
        if entry.archived:
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "PROFILE_ARCHIVED",
                f"profile {entry.name!r} was archived when it was exported",
                "An archived profile is not imported; to use it, add it again: toft vault "
                f"add {entry.name} --platform {entry.platform}",
            )
        profiles.check_profile_name(entry.name)
        refuse_secret(
            entry.environment or "",
            "tag",
            f'Where it came from, take its tag away: toft vault edit {entry.name} --tag "". Then '
            "export it again.",
        )
        checked, _ = self.check_new(
            entry,
            secret=entry.secret,
            # no `vault edit`: this one is not here, and one of its name would be another
            empty_secret_hint="Export it again with its secret, or add it here by itself: toft "
            f"vault add {entry.name} --platform {entry.platform} --secret -",
            known=False,
        )
        return checked

    def odd(self, step: _Step) -> list[Issue]:
        """What is odd of the settings that `step` brings in (`odd_settings`), said of the name it
        has here: the file's may be the name of another profile, which its command would change."""
        told = self.odd_settings(step.name, step.entry.platform, step.entry.settings)
        return [
            replace(one, message=f"profile {step.name} needs a look: {one.message}") for one in told
        ]

    def carrying(self, cat: VaultCatalog, step: _Step) -> _Step:
        """`step`, marked `carries` when it replaces a profile that has a secret with an entry
        that needs one and has none: the new profile keeps the working secret. An entry that
        has no secret on purpose (no `needs_secret`) replaces it with none."""
        e = step.entry
        if step.action is not _Action.REPLACE or e.secret is not None or not e.needs_secret:
            return step
        old = cat.active(step.name)
        return replace(step, carries=old is not None and old.has_secret)

    def apply(self, cat: VaultCatalog, imported: _Imported) -> None:
        """Write each step's profile through `vault.add`'s path. A profile that fails is
        undone and refused; the others stay. `imported` then holds the steps done, the new
        artifacts and the warnings of the replaced profiles."""
        done: list[_Step] = []
        for step in imported.steps:
            if step.action is _Action.SKIP:
                done.append(step)
                continue
            try:
                written, artifact_id, warnings = self.write(cat, step)
            except HandlerError as exc:
                imported.refused[step.entry.name] = exc
                continue
            imported.artifacts.append(artifact_id)
            imported.notes.extend(warnings)
            done.append(written)
        imported.steps[:] = done

    def write(self, cat: VaultCatalog, step: _Step) -> tuple[_Step, str, tuple[Issue, ...]]:
        """Add one profile; for `replace`, archive the one here first, bring it back if the
        new one fails, and delete its secret once the new one is in (as `vault.archive`
        does), after carrying it over (`carries`). Returns the step as done, the new
        artifact and any warning."""
        e = step.entry
        row = self.new_row(
            replace(e.profile(), name=step.name),
            # one that needs a secret keeps saying so: vault.secret gives SECRET_UNAVAILABLE
            # with the fix, and vault doctor lists it, until it is set
            has_secret=e.secret is not None or e.needs_secret,
        )
        old = cat.active(step.name) if step.action is _Action.REPLACE else None
        if old is None:
            return step, self.insert(cat, row, e.secret), ()
        secret = e.secret
        if step.carries:  # read first: a store that can't read refuses this step unchanged
            secret = self.read_secret(old)
            if secret is None:  # its entry is gone too: the new one still needs a secret
                step = replace(step, carries=False)
        when = profiles.timestamp()
        cat.update(old.id, archived_at=time_of(when), updated_at=when)
        archived = False
        try:
            if old.artifact_id is not None:  # first: the new artifact takes its name
                self.context.dispatch("artifacts.set_status", id=old.artifact_id, status="archived")
                archived = True
            artifact_id = self.insert(cat, row, secret)
        except BaseException as exc:  # Ctrl-C too: the old profile is active again
            cat.update(old.id, archived_at=None, updated_at=old.updated_at)
            if archived:
                self.reactivate(old, exc)
            raise
        return step, artifact_id, self.delete_secret(old)

    def reactivate(self, row: ProfileRow, exc: BaseException) -> None:
        """Make an artifact active again after a failed replace; when that fails too, the
        error says how."""
        got = self.context.dispatch(
            "artifacts.set_status", check=False, id=row.artifact_id, status="active"
        )
        if not got.ok:
            add_hint(
                exc,
                f"Profile {row.name}'s artifact {row.artifact_id} is still archived; make it "
                f"active: toft artifacts set_status {row.artifact_id} active",
            )


def _source(path: OutsidePath | None, value: Any, caller: str | None) -> bytes:
    """The export to read: a file (refused unread when larger than an export can be) or a
    module's bytes, given as the call's value (backup's; a person names a file). Exactly
    one."""
    if value is not None:
        if caller is None:
            raise _one_source("only a module passes an export's bytes")
        if path is not None:
            raise _one_source("give the file (path) or the export's bytes (a module's), not both")
        if not isinstance(value, bytes):
            raise _one_source(f"the call's value is {type(value).__name__}, not an export's bytes")
        return value
    if path is None:
        raise _one_source("give the export to import")
    try:
        if not path.is_file():
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "FILE_NOT_FOUND",
                "`path` names no file",
                "Check the path: toft vault import --path FILE, a file toft vault export wrote.",
            )
        portable.check_size(path.stat().st_size)
        with path.open("rb") as fh:
            return bytes(fh.read(portable.MAX_IMPORT_BYTES + 1))  # it may have grown since
    except OSError as exc:  # its text may name more than the file: its type only
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "IMPORT_NOT_READ",
            f"could not read `path` ({type(exc).__name__})",
            "Check that you can read the file: a file another program holds open, a synced "
            "or protected folder can refuse it; copy it to a folder you can read, and import "
            "that copy.",
        ) from None


def _one_source(message: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "INVALID_PARAMS",
        message,
        "Name the file: toft vault import --path FILE (in Python: path=...).",
    )


def _plan(
    ready: list[portable.Entry],
    taken: set[str],
    on_conflict: OnConflict | None,
    refused: dict[str, HandlerError],
) -> list[_Step]:
    """What to do with each checked profile. A rename takes the first free `<name>-N`, free
    of the profiles here, of the file's and of the other renames. `taken` holds the names
    here in lower case: names are compared without case."""
    used = taken | {e.name.lower() for e in ready}
    steps: list[_Step] = []
    for e in ready:
        if e.name.lower() not in taken:
            steps.append(_Step(e, _Action.ADD, e.name))
        elif on_conflict == "rename":
            new = _free_name(e.name, used)
            try:
                profiles.check_profile_name(new)
            except HandlerError as exc:  # NAME-2 is longer than a name may be
                refused[e.name] = exc
                continue
            used.add(new.lower())
            steps.append(_Step(e, _Action.RENAME, new))
        else:
            steps.append(_Step(e, _Action(on_conflict or _Action.CONFLICT), e.name))
    return steps


def _free_name(name: str, used: set[str]) -> str:
    n = 2
    while f"{name}-{n}".lower() in used:
        n += 1
    return f"{name}-{n}"


def _conflict(names: Sequence[str], what: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "PROFILE_EXISTS",
        f"{len(names)} profile(s) in the file exist here already: {', '.join(names)}; {what}",
        "Choose what to do with them: --on-conflict skip|rename|replace (skip keeps the one "
        "here, rename imports it as NAME-2, replace archives the one here). --dry-run shows "
        "the plan first.",
    )


def _outcome(imported: _Imported) -> Outcome:
    """The import's report: what each profile became, in the file's order."""
    steps, doc = imported.steps, imported.doc
    by = {a: [s for s in steps if s.action is a] for a in (*_WRITES, _Action.SKIP)}
    unresolved = [s.name for s in steps if s.action is _Action.CONFLICT]
    written = [s for s in steps if s.action in _WRITES]
    needs = [
        s.name for s in written if s.entry.needs_secret and s.entry.secret is None and not s.carries
    ]
    refusals = sorted(imported.refused.items(), key=lambda kv: doc.names.index(kv[0]))
    report = {
        "path": imported.path,
        "dry_run": imported.dry_run,
        "schema_version": doc.schema_version,
        "encrypted": doc.encrypted,
        "added": [s.name for s in by[_Action.ADD]],
        "renamed": [{"from": s.entry.name, "to": s.name} for s in by[_Action.RENAME]],
        "replaced": [s.name for s in by[_Action.REPLACE]],
        "skipped": [s.name for s in by[_Action.SKIP]],
        "refused": [{"name": n, "code": exc.code} for n, exc in refusals],
        "needs_secret": needs,
        "conflicts": imported.conflicts,
    }
    dry_run = imported.dry_run
    verb = "would not be imported" if dry_run else "was not imported"
    issues = [
        *(Issue(exc.code, f"profile {n!r} {verb}: {exc.message}", exc.hint) for n, exc in refusals),
        *needs_secret(needs, "would be imported" if dry_run else "were imported"),
        *imported.notes,
    ]
    if unresolved:
        e = _conflict(unresolved, "without --on-conflict, an import writes none of the file")
        issues.append(Issue(e.code, e.message, e.hint))
    partial = bool(refusals or unresolved)
    metrics = {str(k): len(v) for k, v in by.items()} | {"refused": len(refusals)}
    return Outcome(
        Status.PARTIAL if partial else Status.SUCCESS,
        report=report,
        warnings=tuple(issues),
        metrics=metrics,
        artifacts=tuple(imported.artifacts),
    )


HANDLERS = (Export, Import)

"""What a runtime leaves behind in storage, and the package store's gc (the design, "Settled
when it was built (Task 16a)"): when its owner trashes a runtime scope (`storage.trash`),
`forget` drops it from store.toml's users and deletes the logs env_test kept for it;
`gc_store` (`storage.env_gc_store`, which `runtimes gc` calls) deletes the wheels no runtime
uses once their last fetch is old enough.

Ported from debox 1291f13: src/debox/storage/envgc.py. store.toml's users change only through
`wheels.record_users`, and the index every install reads (`index.html`) is written again
whenever gc drops a record."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.paths import shown_home
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext
from toft.storage import scopes, temp_folders, wheels
from toft.storage.catalog import StorageCatalog
from toft.storage.envs import WRITER
from toft.storage.envuv import short

UNUSED = "no runtime uses it"
UNRECORDED = "not in store.toml"


def forget(
    cat: StorageCatalog, tenant: TenantContext, gone: str, *, dry_run: bool
) -> tuple[dict[str, Any], list[Issue]]:
    """What trashing runtime scope `gone` also drops (storage.trash, for its owner): its place
    among store.toml's users, and the logs env_test kept for it in `temp/envs/`. It runs after
    the scope went to the trash (a dry run: instead), so what fails here is a warning: the
    runtime is gone either way. Returns how many wheels named it as a user, and the logs'
    names."""
    warnings: list[Issue] = []
    named = 0
    store_row = cat.scope(scopes.STORE)
    if store_row is not None and store_row.kind == "store":
        try:  # found as the env operations find it: never through a link out of the tenant
            store = scopes.scoped(tenant, store_row, writable=True, runtime_writer=WRITER)
            named = _drop_user(store, gone, dry_run)
        except HandlerError as exc:
            warnings.append(_users_left(gone, exc.code, exc.message, exc.hint))
        except OSError as exc:  # Windows: a reader has store.toml open; a full disk
            why = f"store.toml could not be written ({type(exc).__name__})"
            warnings.append(_users_left(gone, "", why, None))
    cleared = []
    for log in _test_logs(cat, tenant, gone):
        try:
            if not dry_run:
                log.unlink(missing_ok=True)
            cleared.append(log.name)
        except OSError as exc:  # Windows: open in an editor
            where = shown_home(Path(log.os_path_to_read()))
            warnings.append(
                Issue(
                    "TEST_LOG_LEFT",
                    f"{where} could not be deleted ({type(exc).__name__})",
                    "Close the program that has it open, then delete it by hand; nothing "
                    "else reads it.",
                )
            )
    return {"store_wheels": named, "test_logs": cleared}, warnings


def _drop_user(store: ScopedPath, gone: str, dry_run: bool) -> int:
    """How many store.toml wheels name runtime `gone` as a user; they stop naming it (under
    the store's lock) unless this is a dry run."""
    if dry_run:
        records = wheels.read_store(store / wheels.STORE_TOML)
        return sum(1 for w in records.values() if gone in w.users)
    with wheels.store_lock(store):
        before = wheels.read_store(store / wheels.STORE_TOML)
        wheels.record_users(store, gone, lambda n, w: False if gone in w.users else None)
    return sum(1 for w in before.values() if gone in w.users)


def _users_left(gone: str, code: str, why: str, hint: str | None) -> Issue:
    """STORE_USERS_STALE: runtime `gone` is in the trash, but store.toml still names it,
    because of `why` (a HandlerError's `code` and `hint`, if it was one)."""
    busy = code == "STORE_BUSY"
    said = "another toft process holds the package store" if busy else why
    return Issue(
        "STORE_USERS_STALE",
        f"runtime {short(gone)} is in the trash, but store.toml still names it as a user of "
        f"its wheels: {said}",
        "Nothing to fix now: gc (toft runtimes gc) counts only the runtimes that exist, so "
        "it still deletes the wheels no other runtime uses."
        + (f" To fix store.toml: {hint}" if hint and not busy else ""),
    )


def _test_logs(cat: StorageCatalog, tenant: TenantContext, gone: str) -> list[ScopedPath]:
    """The env_test logs of runtime scope `gone`: `test-<runtime>-<plugin>.log`. Runtime and
    plugin names may hold a `-`, so a log that may be a longer runtime's (runtime dev, and
    dev-x exists: `test-dev-x-echo.log`) is left alone."""
    folder = temp_folders.folder(tenant, temp_folders.ENVS)
    if folder is None:
        return []
    name = short(gone)
    others = [short(r.name) for r in cat.scopes("runtime") if r.name != gone]
    longer = [o for o in others if o.startswith(f"{name}-")]
    found = [
        log
        for log in folder.iterdir()
        if log.name.startswith(f"test-{name}-")
        and log.name.endswith(".log")
        and not any(log.name.startswith(f"test-{o}-") for o in longer)
    ]
    return sorted(found, key=lambda p: p.name)


# -- the store's gc ---------------------------------------------------------------------------


def gc_store(
    store: ScopedPath,
    live: Collection[str],
    *,
    dry_run: bool,
    gone: Sequence[str],
    keep_days: int,
    now: datetime,
) -> tuple[dict[str, Any], list[Issue]]:
    """storage.env_gc_store's work on package store `store`: the wheels no runtime in `live`
    uses (a dry run may count those in `gone` as removed already) and that were fetched
    `keep_days` or more days ago are listed, or deleted under the store's lock with their
    records. The younger ones are kept, and listed with why. A wheel with no recorded fetch
    time counts as fetched now, and a real run records now for it, so it ages from then. A
    wheel that can't be deleted keeps its record, with a warning."""
    warnings: list[Issue] = []
    if dry_run or not store.is_dir():  # one deleted by hand holds nothing, and is made when needed
        _, unused = _unused(store, set(live) - set(gone), now)
        doomed, kept = _split(unused, keep_days)
        return _gc_report(doomed, kept, keep_days, dry_run=dry_run), warnings
    with wheels.store_lock(store):
        records, unused = _unused(store, set(live), now)
        doomed, kept = _split(unused, keep_days)
        removed = []
        for u in doomed:
            try:
                (store / wheels.WHEELS / u.wheel).unlink(missing_ok=True)
            except OSError as exc:  # Windows: a uv or pip run has it open
                warnings.append(_wheel_left(u.wheel, exc))
                continue
            removed.append(u)
        _write(store, records, {u.wheel for u in removed}, kept, now)
    return _gc_report(removed, kept, keep_days, dry_run=False), warnings


def _write(
    store: ScopedPath,
    records: dict[str, wheels.StoreWheel],
    deleted: set[str],
    kept: Sequence[_Unused],
    now: datetime,
) -> None:
    """store.toml without the `deleted` wheels, now recorded as the fetch time of each `kept`
    one that had none, and the index without them, when anything changed. Run it under the
    store's lock."""
    untimed = {u.wheel for u in kept if u.recorded and not u.timed}  # ages from now on
    stamp = now.isoformat(timespec="seconds")
    updated = {
        n: replace(w, fetched_at=stamp) if n in untimed else w
        for n, w in records.items()
        if n not in deleted
    }
    if updated == records:
        return
    (store / wheels.STORE_TOML).write_text(wheels.store_text(updated))
    # every install checks the store and writes its index first; this one only stops listing
    # what is gone, so the page never names a wheel that is not there
    folder = store / wheels.WHEELS
    wheels.write_index(store, {n: w for n, w in updated.items() if (folder / n).is_file()})


@dataclass(frozen=True)
class _Unused:
    """A wheel no runtime uses: its file name and size, how long ago it was fetched (for a
    file store.toml does not record: written), and whether that time is known."""

    wheel: str
    size: int
    age: timedelta
    recorded: bool = True
    timed: bool = True

    def keep(self, keep_days: int) -> bool:
        return self.age < timedelta(days=keep_days)

    def item(self, keep_days: int) -> dict[str, Any]:
        """What the report says about it: why it goes, or why it stays."""
        why = UNUSED if self.recorded else UNRECORDED
        when = ("fetched " if self.recorded else "written ") + f"{_days(self.age.days)} ago"
        if not self.timed:
            when = "no fetch time was recorded: it counts as fetched now"
        if self.keep(keep_days):
            reason = f"{why}, but {when} (kept {_days(keep_days)})"
        else:
            reason = f"{why}, {when}"
        age = self.age.days
        return {"wheel": self.wheel, "bytes": self.size, "age_days": age, "reason": reason}


def _unused(
    store: ScopedPath, live: set[str], now: datetime
) -> tuple[dict[str, wheels.StoreWheel], list[_Unused]]:
    """store.toml's records, and the wheels no runtime in `live` uses. A record's age counts
    from its fetch time (none recorded: now); a wheel file store.toml does not record (a fetch
    that died) from its file's time."""
    records = wheels.read_store(store / wheels.STORE_TOML)
    found = [
        _Unused(n, w.size, _since(w.fetched_at, now), timed=w.fetched_at is not None)
        for n, w in sorted(records.items())
        if not live & set(w.users)
    ]
    folder = store / wheels.WHEELS
    for path in sorted(folder.iterdir(), key=lambda p: p.name) if folder.is_dir() else []:
        if path.name not in records and wheels.WHEEL.fullmatch(path.name) and path.is_file():
            info = path.stat()
            age = _ago(now, datetime.fromtimestamp(info.st_mtime, UTC))
            found.append(_Unused(path.name, info.st_size, age, recorded=False))
    return records, found


def _since(at: str | None, now: datetime) -> timedelta:
    """How long ago store.toml's time `at` was; no time counts as now."""
    if at is None:
        return timedelta(0)
    then = datetime.fromisoformat(at)
    return _ago(now, then if then.tzinfo else then.replace(tzinfo=UTC))


def _ago(now: datetime, then: datetime) -> timedelta:
    return max(now - then, timedelta(0))  # a clock that went back: no negative age


def _split(unused: list[_Unused], keep_days: int) -> tuple[list[_Unused], list[_Unused]]:
    """The unused wheels that go (fetched `keep_days` or more days ago) and those kept."""
    return [u for u in unused if not u.keep(keep_days)], [u for u in unused if u.keep(keep_days)]


def _days(count: int) -> str:
    return f"{count} day" if count == 1 else f"{count} days"


def _gc_report(
    gone: list[_Unused], kept: list[_Unused], keep_days: int, *, dry_run: bool
) -> dict[str, Any]:
    report: dict[str, Any] = {"store": scopes.STORE, "dry_run": dry_run, "keep_days": keep_days}
    report["wheels"] = [u.item(keep_days) for u in gone]
    report["kept"] = [u.item(keep_days) for u in kept]
    report["bytes"] = sum(u.size for u in gone)
    return report if dry_run else {**report, "removed": len(gone)}


def _wheel_left(name: str, exc: OSError) -> Issue:
    return Issue(
        "WHEEL_NOT_REMOVED",
        f"{name} in the package store could not be deleted ({type(exc).__name__}), so "
        "store.toml keeps it",
        "Close the program that has it open (a uv or pip run), then run gc again: toft runtimes gc",
    )

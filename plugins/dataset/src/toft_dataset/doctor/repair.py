"""What `repair=True` does about the findings: each finding's own `fix`, unless its lake is held
back (light: no driver)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft_dataset.doctor.lakes import Finding, ReadLake, Trash

REPAIR = "toft dataset doctor --repair"
LEFT = "left as it is"  # what a repair says of what came back, or changed, meanwhile
GONE_FOR_GOOD = "Its lake is gone for good (not in the trash):"
# a lake's folder findings that hold back its repairs, and what their hints say to do first
_FOLDER_HELD = {
    "LAKE_FOLDER_MISSING": "is missing (LAKE_FOLDER_MISSING): put it back first.",
    "LAKE_UNREADABLE": "can't be read whole (LAKE_UNREADABLE): let toft read it first.",
}


def held_lakes(lakes: Sequence[ReadLake], found: Sequence[Finding], trash: Trash) -> dict[str, str]:
    """The lakes whose findings are not repaired, by scope id, each with why: a folder that
    is missing (moved away, it may come back with its tables) or can't be read (what is in
    it is not known), or a lake in the trash (its restore brings them back)."""
    alias = {lake.lake_id: lake.alias for lake in lakes}
    held = {
        lake_id: f"The folder of lake {alias[lake_id]} {_FOLDER_HELD[f.issue.code]}"
        for f in found
        if f.issue.code in _FOLDER_HELD
        for lake_id in f.lakes or ()
    }
    for lake_id in {i for f in found if f.fix is not None for i in f.lakes or ()} - set(alias):
        away = trash.lake(lake_id)
        if away is not None:
            held[lake_id] = away.why()
    return held


def without_repair(f: Finding, held: Mapping[str, str]) -> Finding:
    """The finding without its repair when it is of a lake `held_lakes` holds: nothing of that
    lake is changed until it is back."""
    why = [held[i] for i in sorted(f.lakes or ()) if i in held]
    if f.fix is None or not why:
        return f
    return Finding(Issue(f.issue.code, f.issue.message, leaves(" ".join(why))), f.lakes, f.what)


def leaves(why: str) -> str:
    return f"{why} Until then the repair leaves this."


def repair(found: Sequence[Finding]) -> tuple[list[dict[str, str]], list[Issue]]:
    """Repair each finding: what was done, and the findings that are left."""
    done: list[dict[str, str]] = []
    left: list[Issue] = []
    for f in found:
        did = _repaired(f)
        if isinstance(did, Issue):
            left.append(did)
        else:
            done.append(did)
    return done, left


def _repaired(f: Finding) -> dict[str, str] | Issue:
    """What the repair did, or the finding again when it has none (a folder, a contract),
    or REPAIR_FAILED (its code only) when it failed."""
    if f.fix is None:
        return f.issue
    try:
        done = f.fix()
    except HandlerError as exc:
        return Issue(
            "REPAIR_FAILED",
            f"{f.issue.code} of {f.what} was not repaired ({exc.code})",
            exc.hint or f.issue.hint,
        )
    return {"code": f.issue.code, "what": f.what, "done": done}

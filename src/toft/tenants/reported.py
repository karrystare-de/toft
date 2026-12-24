"""What a call of promote says: its report, and why nothing is copied yet."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Iterator
from itertools import islice
from typing import Any

from toft.contracts import Issue
from toft.tenants.copies import FOUND, Copy, is_credential
from toft.tenants.scan import MOST_FINDINGS, STAND_IN, Finding, FindingKind
from toft.tenants.written import KINDS, counted

THINGS = {"thing": str, "to": str, "findings": int, "problem": str, "copy": str, "id": str}
FINDINGS = {
    "thing": str,
    "part": str,
    "line": int,
    "kind": str,
    "matched": str,
    "around": str,
}
NOTES = {"thing": str, "note": str}


def report(going: list[Copy], copied: int, *, texts: bool) -> dict[str, Any]:
    live = [one for one in going if not one.changes.out]
    types = Counter(one.kind.type for one in live)
    kinds: Counter[FindingKind] = Counter()
    for scanned in (s for one in live for s in one.scanned.values()):
        kinds.update(scanned.counts)
    said: dict[str, Any] = {
        "picked": _listed(counted(n, type_, KINDS[type_].many) for type_, n in types.items()),
        "found": _listed(counted(kinds[k], *FOUND[k]) for k in FindingKind if kinds[k]),
        "open": sum(one.open for one in live),
        "copied": copied,
        "things": [
            {
                "thing": one.label,
                "to": one.name,
                "findings": one.findings,
                "problem": next(iter(one.problems), None),
                "copy": one.made,
                "id": one.id,
            }
            for one in live
        ],
        "findings": [
            {
                "thing": one.label,
                "part": part,
                "line": found.line,
                "kind": found.kind.value,
                "matched": found.shown,
                "around": found.around,
            }
            for one, part, found in _first(live)
        ],
        "notes": [
            {"thing": one.label, "note": note}
            for one in live
            for note in (*one.problems, *one.notes)
        ],
    }
    if texts:
        said["copies"] = _copies(going)
    return said


def not_yet(live: list[Copy]) -> tuple[Issue, ...]:
    """Why nothing is copied: what is open, or changed since the owner looked."""
    if not live:
        return (
            Issue(
                "NOTHING_TO_PROMOTE",
                "every thing is left out, so there is nothing to copy",
                "Take one along again: pass it without `leave_out`.",
            ),
        )
    if found := [one for one in live if one.open]:
        findings = sum(one.findings for one in found)
        names = sum(one.name_problem is not None for one in found)
        broken = sum(one.problem is not None for one in found)
        said = [
            *([counted(findings, "finding")] if findings else []),
            *([f"{counted(names, 'name')} to change"] if names else []),
            *([counted(broken, "copy that can't be made", "copies that can't be made")]
              if broken else []),
        ]  # fmt: skip
        covered = next((f.shown for _, _, f in _first(found) if is_credential(f)), None)
        covered = f"; for a credential --replace '{covered}={STAND_IN}'" if covered else ""
        return (
            Issue(
                "PROMOTE_FINDINGS_OPEN",
                f"nothing is copied: {', '.join(said)} in {len(found)} of "
                f"{counted(len(live), 'thing')}",
                "Edit the copy, or drop the thing. See what was found: the same call without "
                f"confirm. Then put something else in every copy (--replace OLD=NEW{covered}), "
                "give one another name (--rename THING=NAME), or leave the thing out of the call.",
            ),
        )
    if any(one.changes.seen not in (None, one.seen) for one in live):
        return (
            Issue(
                "PROMOTE_CHANGED",
                "nothing is copied: something changed since you looked at it",
                "Look again, without confirm: what you confirm is what you have seen.",
            ),
        )
    return ()


def _listed(said: Iterable[str]) -> str:
    return ", ".join(said) or "nothing"


def _first(going: list[Copy]) -> Iterator[tuple[Copy, str, Finding]]:
    """What was found in the copies, the first ones of very many."""
    every = (
        (one, part, found)
        for one in going
        for part, scanned in one.scanned.items()
        for found in scanned.findings
    )
    return islice(every, MOST_FINDINGS)


def _copies(going: list[Copy]) -> dict[str, Any]:
    """Each copy by its original's id, as `copies` takes it back, with all that is told of it:
    those left out too. The places of a finding are in the text of its part."""
    found: dict[str, list[dict[str, Any]]] = {}
    for one, part, one_found in _first(going):
        told = {"part": part, "kind": one_found.kind.value, "line": one_found.line}
        places = {k: getattr(one_found, k) for k in ("start", "end", "first", "last")}
        found.setdefault(one.id, []).append(told | places)
    return {
        one.id: {
            "type": one.kind.type,
            "kind": one.thing.kind if one.thing is not None else None,
            "original": one.shown,
            "name": one.name,
            "name_problem": one.name_problem,
            "problem": one.problem,
            "leave_out": one.changes.out,
            "seen": one.seen,
            "count": one.findings,
            "findings": found.get(one.id, []),
            "notes": list(one.notes),
            "parts": dict(one.texts),
        }
        for one in going
    }

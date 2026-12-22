"""What changed between two revisions of a pipeline, step by step.

It compares the documents' JSON as it is stored, not the documents read from it, so a field a
newer toft added shows too, and `1`, `1.0` and `"1"` are three values. Two different texts
always differ here in something. Steps are matched by their id: a step no one named is called
by its place, so one put in the middle renames, and changes, each such step after it."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from toft.contracts import canonical
from toft_pipeline.ops import NAME


@dataclass(frozen=True)
class Change:
    """One thing that changed: in which step (None: in the pipeline itself), what it is
    (`op`, `inputs`, `args.expr`, or `step` for a whole step), and its JSON before and after
    (None: it was not there, or is gone)."""

    step: str | None
    what: str
    before: str | None
    after: str | None


def changes(before: Mapping[str, Any], after: Mapping[str, Any]) -> tuple[Change, ...]:
    """What changed from one stored document to another: the pipeline's own fields, the order
    of its steps, then each step in the order it had, and the new ones."""
    one, other = _by_id(before), _by_id(after)
    found = [*_fields(None, _without(before, "steps"), _without(after, "steps"))]
    was, now = [i for i in one if i in other], [i for i in other if i in one]
    if was != now:
        found.append(Change(None, "the order of steps", canonical([*one]), canonical([*other])))
    for id_, step in one.items():
        if id_ in other:
            found += _fields(id_, step, other[id_])
        else:
            found.append(Change(id_, "step", canonical(step), None))
    found += [Change(i, "step", None, canonical(s)) for i, s in other.items() if i not in one]
    return tuple(found)


def _by_id(data: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    return {step["id"]: _without(step, "id") for step in data["steps"]}


def _without(data: Mapping[str, Any], key: str) -> dict[str, Any]:
    return {k: v for k, v in data.items() if k != key}


def _fields(
    step: str | None, before: Mapping[str, Any], after: Mapping[str, Any], where: str = ""
) -> Iterator[Change]:
    """The fields that differ, each named by its path (`args.columns.total`): into an object
    both have, but not into a list, which is one value."""
    for key in sorted(before.keys() | after.keys()):
        path = where + (key if NAME.fullmatch(key) else canonical(key))
        if key in before and key in after:
            was, now = before[key], after[key]
            if isinstance(was, Mapping) and isinstance(now, Mapping):
                yield from _fields(step, was, now, f"{path}.")
                continue
        texts = [canonical(data[key]) if key in data else None for data in (before, after)]
        if texts[0] != texts[1]:
            yield Change(step, path, *texts)

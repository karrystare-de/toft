"""What changed between two revisions of a pipeline, step by step.

It compares the documents' JSON as it is stored, not the documents read from it, so a field a
newer toft added shows too, and `1`, `1.0` and `"1"` are three values. A step that has a name is
matched by it. One that has none is called by its place (`s3`), which another step put in before it
changes, so it is matched by what it does: the same op with the same args, in the order they come,
then what is between those by its op, or by its place."""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from difflib import SequenceMatcher
from typing import Any

from toft.contracts import canonical
from toft_pipeline.ops import NAME

_NO_NAME = re.compile(r"s\d+")  # the id of a step that no one named (`document.PipelineDocument`)
_MOST_PAIRS = 4_000_000  # of steps to look at: beyond it they are matched by their places


@dataclass(frozen=True)
class Change:
    """One thing that changed: in which step (None: in the pipeline itself), what it is
    (`op`, `inputs`, `args.expr`, or `step` for a whole step), and its JSON before and after
    (None: it was not there, or is gone). `step` is its id as it is now; `was` is the one it had,
    when that is another. The inputs before are said by the ids their steps have now."""

    step: str | None
    what: str
    before: str | None
    after: str | None
    was: str | None = None


type _Steps = dict[str, dict[str, Any]]


def changes(before: Mapping[str, Any], after: Mapping[str, Any]) -> tuple[Change, ...]:
    """What changed from one stored document's JSON to another's, each step with its id: the
    pipeline's own fields, the order of its steps, then each step in the order it had, and
    the new ones."""
    one, other = _by_id(before), _by_id(after)
    now = _matched(one, other)
    found = [*_fields(None, _without(before, "steps"), _without(after, "steps"))]
    places = {id_: place for place, id_ in enumerate(other)}
    order = [places[now[id_]] for id_ in one if id_ in now]
    if order != sorted(order):
        found.append(Change(None, "the order of steps", canonical([*one]), canonical([*other])))
    for id_, step in one.items():
        if id_ in now:
            said = [_said(taken, now, other) for taken in step["inputs"]]
            found += [
                change if now[id_] == id_ else replace(change, was=id_)
                for change in _fields(now[id_], {**step, "inputs": said}, other[now[id_]])
            ]
        else:
            found.append(Change(id_, "step", canonical(step), None))
    kept = set(now.values())
    found += [Change(i, "step", None, canonical(s)) for i, s in other.items() if i not in kept]
    return tuple(found)


def _said(id_: str, now: Mapping[str, str], other: _Steps) -> str:
    """A step that another took, by the id it has now. One that is gone keeps its own, which says so
    when a new step has it."""
    gone = f"{id_} (gone)" if id_ in other else id_
    return now.get(id_, gone)


def _matched(one: _Steps, other: _Steps) -> dict[str, str]:
    """Which step of `other` each of `one` is, by their ids; none for one that is gone."""
    same = {id_: id_ for id_ in one if id_ in other and not _NO_NAME.fullmatch(id_)}
    was, now = ([id_ for id_ in steps if _NO_NAME.fullmatch(id_)] for steps in (one, other))

    def by_all(steps: _Steps) -> dict[str, str]:
        return {id_: canonical(_without(step, "inputs")) for id_, step in steps.items()}

    texts = by_all({i: one[i] for i in was}), by_all({i: other[i] for i in now})
    ops = {i: one[i].get("op") for i in was}, {i: other[i].get("op") for i in now}
    return same | dict(_in_line(was, now, [texts, ops]))


def _in_line(
    was: Sequence[str], now: Sequence[str], keys: Sequence[tuple[Mapping[str, Any], ...]]
) -> Iterator[tuple[str, str]]:
    """The steps of `was` and `now` that are one, in their order: those alike by the first of
    `keys`, and between them those alike by the next. What is left between two is one when as many
    are left on both sides."""
    if not keys:
        if len(was) == len(now):
            yield from zip(was, now, strict=True)
        return
    (first, second), *rest = keys
    start = _alike([first[i] for i in was], [second[i] for i in now])
    yield from zip(was[:start], now[:start], strict=True)
    was, now = was[start:], now[start:]
    end = _alike([first[i] for i in reversed(was)], [second[i] for i in reversed(now)])
    yield from zip(was[len(was) - end :], now[len(now) - end :], strict=True)
    was, now = was[: len(was) - end], now[: len(now) - end]
    if len(was) * len(now) > _MOST_PAIRS:
        yield from zip(was, now, strict=False)
        return
    alike = SequenceMatcher(None, [first[i] for i in was], [second[i] for i in now], autojunk=False)
    for tag, a, b, c, d in alike.get_opcodes():
        if tag == "equal":
            yield from zip(was[a:b], now[c:d], strict=True)
        elif tag == "replace":
            yield from _in_line(was[a:b], now[c:d], rest)


def _alike(one: Sequence[Any], other: Sequence[Any]) -> int:
    """How many of the first are the same in both."""
    pairs = enumerate(zip(one, other, strict=False))
    return next((n for n, (a, b) in pairs if a != b), min(len(one), len(other)))


def _by_id(data: Mapping[str, Any]) -> _Steps:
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

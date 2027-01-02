"""What goes into a parcel: the things that were asked for, and what each of them needs, until
nothing new comes. And what they are only linked to, one step away, which is offered and never put
in by itself.

Each module says what its things need (`Carried.needs`): this has the order alone. A thing stands
after what it needs, so that it finds that when it is taken in."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from toft.contracts import Issue
from toft.core.ids import is_id
from toft.core.personal import PREFIX, own_part, personal_part
from toft.dispatch import HandlerContext
from toft.dispatch.carried import Carried, Need, Ref
from toft_parcel.base import a_thing, invalid, sized
from toft_parcel.zipped import Line, line_of

AT_ONCE = 500  # things that a module is asked of in one call
SHOWN = 3  # names in a sentence


@dataclass(frozen=True, kw_only=True)
class Going:
    """A thing that goes into the parcel. `needed_by`: the one it came along with, None for one
    that was asked for."""

    need: Need
    needed_by: str | None

    @property
    def ref(self) -> str:
        return self.need.id

    @property
    def line(self) -> Line:
        one = self.need
        return line_of(one.id, one.type, one.name, one.kind, one.bytes)

    def said(self) -> dict[str, Any]:
        one = self.need
        personal = personal_part(one.id) is not None
        return {
            "type": one.type,
            "id": one.id,
            "name": f"{PREFIX}{one.name}" if personal else one.name,
            "kind": one.kind,
            **sized(one.bytes),
            "why": "asked" if self.needed_by is None else "needed",
            "needed_by": self.needed_by,
            "personal": personal,
        }


@dataclass(frozen=True)
class LeftOut:
    """One that doesn't go, and `why`, as a sentence goes on after its name."""

    type: str
    id: str
    name: str
    why: str
    asked: bool

    def said(self) -> dict[str, Any]:
        return {"type": self.type, "id": self.id, "name": self.name, "why": self.why}


@dataclass
class Gathered:
    going: list[Going] = field(default_factory=list)
    left_out: list[LeftOut] = field(default_factory=list)

    @property
    def bytes(self) -> int:
        return sum(one.need.bytes for one in self.going)

    def said(self) -> dict[str, Any]:
        return {
            "things": [one.said() for one in self.going],
            "count": len(self.going),
            **sized(self.bytes),
            "left_out": [one.said() for one in self.left_out],
        }

    def warnings(self) -> tuple[Issue, ...]:
        if not self.left_out:
            return ()
        many = len(self.left_out)
        named = and_more([f"{one.name} ({one.why})" for one in self.left_out])
        what = "a thing stays" if many == 1 else f"{many} things stay"
        return (
            Issue(
                "LEFT_OUT",
                f"{what} out of the parcel: {named}",
                "What shows or uses it arrives without it. Bring it back or mend it, then make the "
                "parcel again: toft parcel plan says what is in one.",
            ),
        )


def and_more(names: Sequence[str]) -> str:
    left = len(names) - SHOWN
    return "; ".join(names[:SHOWN]) + (f"; and {left} more" if left > 0 else "")


class Gathering:
    def __init__(self, context: HandlerContext, carried: Mapping[str, Carried]) -> None:
        self.context, self.carried = context, carried
        self._needs: dict[str, Need | LeftOut] = {}

    def gather(self, given: Sequence[str]) -> Gathered:
        asked = self._asked(given)
        self._ask_for([Ref(one["type"], one["id"], one["name"]) for one in asked], asked=True)
        found, placed = Gathered(), set[str]()
        names = {one["id"] for one in asked}
        for one in asked:
            for ref, needed_by in self._in_order(one["id"]):
                if own_part(ref) in placed:
                    continue
                placed.add(own_part(ref))
                need = self._needs[ref]
                if isinstance(need, LeftOut):
                    self.context.mark_secret(need.name)  # a title is the owner's, and not kept
                    found.left_out.append(need)
                else:
                    found.going.append(
                        Going(need=need, needed_by=None if ref in names else needed_by)
                    )
        return found

    def linked(self, gathered: Gathered) -> list[dict[str, Any]]:
        """What the things that were asked for are linked with, and that isn't in it: each once."""
        names = {one.ref: one.need.name for one in gathered.going if one.needed_by is None}
        there = {one.ref for one in gathered.going} | {one.id for one in gathered.left_out}
        found: dict[str, dict[str, Any]] = {}
        for ids in batches(list(names)):
            said = self.context.read("artifacts.linked", ids=ids).report["links"]
            for link in said:
                ref = link["id"]
                if ref in there or link["end_type"] not in self.carried:
                    continue
                found.setdefault(ref, {
                    "type": link["end_type"], "id": ref, "name": link["name"],
                    "kind": link["kind"], "link": link["type"], "of": names[link["of"]],
                })  # fmt: skip
        return sorted(found.values(), key=lambda one: (one["type"], one["name"].casefold()))

    # -- what was asked for --------------------------------------------------------------------

    def _asked(self, given: Sequence[str]) -> list[dict[str, Any]]:
        """Each thing that was named, once."""
        given = [one.strip() for one in given]
        if not given:
            raise invalid(
                "a parcel needs something to hold: `things` is empty",
                "Name each by its id or its name: toft artifacts find",
            )
        ids = [one for one in given if is_id(own_part(one))]
        known = {}
        for some in batches(ids):
            said = self.context.read("artifacts.named", ids=some).report["artifacts"]
            known |= {one: line for one, line in zip(some, said, strict=True) if line["type"]}
        found = {}
        for one in given:
            # one that is not there is refused by the read, which says what is close to it
            line = known.get(one) or self.context.read("artifacts.get", id=one).report
            found.setdefault(line["id"], {key: line[key] for key in ("id", "type", "name")})
        return list(found.values())

    # -- what they need ------------------------------------------------------------------------

    def _ask_for(self, refs: Sequence[Ref], *, asked: bool) -> None:
        """Ask of each what it needs, and then of those, until nothing new comes."""
        while refs:
            new = {ref.id: ref for ref in refs if ref.id not in self._needs}
            by_operation: dict[str, list[str]] = {}
            for ref in new.values():
                how = self.carried.get(ref.type)
                if how is None:
                    why = f"is {a_thing(ref.type)}, which no parcel holds yet"
                    self._needs[ref.id] = LeftOut(ref.type, ref.id, ref.name, why, asked)
                else:
                    by_operation.setdefault(how.needs, []).append(ref.id)
            came: list[Need] = []
            for operation, ids in by_operation.items():
                for some in batches(ids):
                    said = self.context.read(operation, ids=some).report["things"]
                    came += [need_of(one) for one in said]
            for need in came:
                left = LeftOut(need.type, need.id, need.name, need.why_not or "", asked)
                self._needs[need.id] = need if need.why_not is None else left
            for ref in new.values():  # its module doesn't know it
                gone = LeftOut(ref.type, ref.id, ref.name, "is not there any more", asked)
                self._needs.setdefault(ref.id, gone)
            refs = [ref for need in came if need.why_not is None for ref in need.needs]
            asked = False

    def _in_order(self, first: str) -> Iterator[tuple[str, str | None]]:
        """The thing and all it needs, each after what it needs itself, with the name of the one
        that needs it. Two that need each other come in the order in which they are met."""
        met, path = {first}, [(first, None, self._needed(first))]
        while path:
            ref, needed_by, left = path[-1]
            one = next((need for need in left if need.id not in met), None)
            if one is None:
                path.pop()
                yield ref, needed_by
            else:
                met.add(one.id)
                path.append((one.id, self._needs[ref].name, self._needed(one.id)))

    def _needed(self, ref: str) -> Iterator[Ref]:
        need = self._needs[ref]
        return iter(() if isinstance(need, LeftOut) else need.needs)


def need_of(said: Mapping[str, Any]) -> Need:
    return replace(Need(**said), needs=[Ref(**one) for one in said["needs"]])


def batches[T](given: Sequence[T], size: int = AT_ONCE) -> Iterator[list[T]]:
    for start in range(0, len(given), size):
        yield list(given[start : start + size])

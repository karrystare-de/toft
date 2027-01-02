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
NOT_LOOKED_THROUGH = Issue(
    "NOT_LOOKED_THROUGH",
    "nobody looked through the texts in this parcel for passwords and for names that are yours "
    "alone, and a document goes with every version that it ever had",
    "Read them before you send it, the earlier ones too. All of a document are listed by toft docs "
    "versions DOC, and one is shown by toft docs show DOC --from-version N.",
)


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
            "without": one.without,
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
    """What goes, and what doesn't. `for_someone`: into a parcel for somebody else."""

    for_someone: bool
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
        """What the plan says of it, and the export too."""
        said = self._left_out() if self.left_out else ()
        parts = [f"{one.need.name} ({one.need.without})" for one in self.going if one.need.without]
        if parts:
            said += (_part_left_out(parts),)
        return (*said, NOT_LOOKED_THROUGH) if self.for_someone and self.going else said

    def _left_out(self) -> tuple[Issue, ...]:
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


def _part_left_out(parts: Sequence[str]) -> Issue:
    return Issue(
        "PART_LEFT_OUT",
        f"what is yours alone stays out of a parcel for someone else: {and_more(parts)}",
        "Should they have it too: save it, and make the parcel again.",
    )


def and_more(names: Sequence[str]) -> str:
    left = len(names) - SHOWN
    return "; ".join(names[:SHOWN]) + (f"; and {left} more" if left > 0 else "")


class Gathering:
    def __init__(
        self, context: HandlerContext, carried: Mapping[str, Carried], *, for_someone: bool
    ) -> None:
        self.context, self.carried, self.for_someone = context, carried, for_someone
        self._needs: dict[str, Need | LeftOut] = {}

    def gather(self, given: Sequence[str]) -> Gathered:
        asked = self._asked(given)
        self._ask_for([Ref(one["type"], one["id"], one["name"]) for one in asked], asked=True)
        found, placed = Gathered(self.for_someone), dict[str, str]()
        names, met = {one["id"] for one in asked}, set[str]()
        for one in asked:
            for ref, needed_by in self._in_order(one["id"]):
                if ref in met:
                    continue
                met.add(ref)
                need = self._needs[ref]
                if isinstance(need, Need):
                    first = placed.setdefault(own_part(ref), ref)
                    if first != ref:
                        need = second(need, asked=ref in names)
                if isinstance(need, LeftOut):
                    self.context.mark_secret(need.name)  # a title is the owner's, and not kept
                    found.left_out.append(need)
                else:
                    if need.without is not None:  # as its warning names it
                        self.context.mark_secret(need.name)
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
                    said = self.context.read(
                        operation, ids=some, for_someone=self.for_someone
                    ).report["things"]
                    came += [need_of(one) for one in said]
            for need in came:
                left = left_out(need, need.why_not or "", asked=asked)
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


def left_out(need: Need, why: str, *, asked: bool) -> LeftOut:
    personal = personal_part(need.id) is not None
    name = f"{PREFIX}{need.name}" if personal else need.name
    return LeftOut(need.type, need.id, name, why, asked)


def second(need: Need, *, asked: bool) -> LeftOut:
    """One of personal's with the id of one of the tenant's, which was taken into both; or the other
    way round."""
    other = "personal's" if personal_part(need.id) is None else "this tenant's"
    why = f"has the id of {other}, which goes along, and a parcel holds one of an id"
    return left_out(need, why, asked=asked)


def need_of(said: Mapping[str, Any]) -> Need:
    return replace(Need(**said), needs=[Ref(**one) for one in said["needs"]])


def batches[T](given: Sequence[T], size: int = AT_ONCE) -> Iterator[list[T]]:
    for start in range(0, len(given), size):
        yield list(given[start : start + size])

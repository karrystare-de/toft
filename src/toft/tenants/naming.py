"""Names in personal: which are taken, and what the names in a copy mean once it is there."""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterable, Mapping

from toft.core.mentions import readings
from toft.core.names import same_name_key
from toft.core.personal import PERSONAL, PREFIX, personal_part
from toft.dispatch import HandlerContext
from toft.dispatch.given_names import GivenName
from toft.tenants.copies import Copy
from toft.tenants.links import in_personal
from toft.tenants.picked import Line, bare_word_for

_LINKS_SHOWN = 10  # in a note

type Theirs = Mapping[str, Mapping[str, str]]  # personal's names: by type, by what makes two one


def names_of(lines: Iterable[Line]) -> Theirs:
    """The names of personal's active artifacts."""
    theirs: dict[str, dict[str, str]] = {}
    for line in lines:
        name = personal_part(line["name"]) or line["name"]
        theirs.setdefault(line["type"], {})[same_name_key(name)] = name
    return theirs


def look_at_names(live: list[Copy], theirs: Theirs) -> None:
    """Say of each copy whether it needs another name. What else personal refuses of a name, it
    says itself (`toft.tenants.making.ask`)."""
    given = Counter((one.kind.type, same_name_key(one.name)) for one in live)
    for one in live:
        one.name_problem = one.name_problem or _bad_name(one, given, theirs)


def _bad_name(one: Copy, given: Counter[tuple[str, str]], theirs: Theirs) -> str | None:
    if not one.name:
        return "It needs a name."
    what, key = one.kind.type, same_name_key(one.name)
    if key in theirs.get(what, {}):
        return f"Personal has a {what} of this name already. Give the copy another one."
    if given[(what, key)] > 1:
        return "Two of what you picked would have this name. Give one another."
    return None


def note_named(context: HandlerContext, one: Copy, live: list[Copy], theirs: Theirs) -> None:
    """Say of each thing the copy names whether personal has one."""
    if one.thing is None or one.problem is not None:
        return
    for named in one.kind.names(context, one.thing, one.texts):
        if not named.name.startswith(PREFIX):
            one.notes.append(_note_of(named, live, theirs))


def note_links(context: HandlerContext, live: list[Copy]) -> None:
    """Say which `[[links]]` of the copies will name nothing in personal."""
    links = {one.id: one.kind.links(one.texts) for one in live}
    asked = {id_: list(map(in_personal, names)) for id_, names in links.items() if names}
    if not asked:
        return
    said = context.read("artifacts.mentioned", texts=asked).report["texts"]
    means = {one["id"]: one["means"] for one in said}
    come: dict[str, set[str]] = {}
    for one in live:
        come.setdefault(same_name_key(one.name), set()).add(one.kind.type)
    for one in live:
        gone = [
            f"[[{target}]]"
            for target in links[one.id]
            if means.get(one.id, {}).get(in_personal(target)) is None and not _comes(target, come)
        ]
        if gone:
            which = "this link names" if len(gone) == 1 else "these links name"
            more = f" and {len(gone) - _LINKS_SHOWN:,} more" if len(gone) > _LINKS_SHOWN else ""
            shown = ", ".join(gone[:_LINKS_SHOWN])
            one.notes.append(f"Personal has nothing that {which}: {shown}{more}.")


def _comes(target: str, come: Mapping[str, Collection[str]]) -> bool:
    """Whether a link names one of the copies (`come`: the types there are, by name)."""
    return any(
        one.type is None or one.type in types
        for one in readings(target)
        if (types := come.get(same_name_key(one.name)))
    )


def _note_of(named: GivenName, live: list[Copy], theirs: Theirs) -> str:
    what, key = bare_word_for(named.type), same_name_key(named.name)
    said = f"It names the {what} {named.written}"
    for one in live:
        if one.kind.type == named.type and same_name_key(one.line["name"]) == key:
            if same_name_key(one.name) == key:
                return f"{said}, which comes along."
            return f"{said}, which comes along as {one.name}: change the name in this copy too."
    if named.type == "profile":
        return (
            f"{said}. Profiles never go along: add one of the name you give it to personal's "
            f"vault (toft --tenant {PERSONAL} vault add)."
        )
    if key in theirs.get(named.type, {}):
        return f"{said}, which stays. Personal has one of that name, and the copy will use it."
    if named.made:
        lake = named.name.partition(".")[0]
        return (
            f"{said}, which stays. The copy's first run makes one in personal's lake {lake}. If "
            f"there is no such lake, make that first: toft --tenant {PERSONAL} storage create "
            f"{lake} --kind lake."
        )
    return (
        f"{said}, which stays. Personal has none of that name, so the copy won't run until it has."
    )

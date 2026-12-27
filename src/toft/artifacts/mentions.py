"""The `mentions` links of the texts modules keep: what each `[[name]]` names
(`artifacts.mentioned`), the links kept in step with it (`artifacts.mention`), and which texts
name an artifact (`artifacts.mentioning`). All are hidden: a document's module runs them, with the
links it found in its text (`toft.core.mentions.Mention.link`).

**What a name names.** The longest start of the target that is an artifact's name, or, after a
type (`query:orders`), one of that type's: also of one put away, or the links to `C# notes` would
be `C`'s once it is archived. Of several with that name: an active artifact before one put away, a
document before any other type, then the one made first, so one made later takes nobody's links.
`![[name]]` shows a file, and only the library has those: so what it names is a library file that
has the name, or had it, also one that is put away, before anything else.
A plain name is one of the text's own level; from a tenant, `personal:` names one of personal's,
and a text of personal's names personal's only.

**A name that was given up.** An artifact that was renamed is still named by what it was called,
until another has that name: a text that says the old name keeps its link. A library file's name
is the last one's that took it, and no other's (`instead_of` of `artifacts.register`): what a text
shows never turns to another file as that one is put away, or deleted for good.

**The links.** `written_by` says whose a link is. A text's module adds the links its names lack
and drops those of its own that no name asks for; one of anybody else to the same artifact counts
as there, and is never dropped. No name is kept in run history, nor in a message."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace

from toft.artifacts import fields
from toft.artifacts.base import ArtifactsHandler, Report, owned
from toft.artifacts.catalog import MAIN, ArtifactCatalog, ArtifactRow, Called, LinkRow, now
from toft.artifacts.fields import name_key
from toft.artifacts.levels import Found, Levels
from toft.artifacts.reads import NAMED_MAX, Read, line
from toft.core.ids import new_id
from toft.core.mentions import Reading, readings, shows
from toft.core.params import Params
from toft.core.personal import PREFIX, personal_part, refuse_change
from toft.dispatch import Request

MENTIONS = "mentions"
DOCUMENT = "document"  # the type whose names come before those of every other
SHOWN = "library_file"  # but for what a text shows: these come first
NEW = "NEW"  # the id of one that is only thought of (`as_new`)


@dataclass(frozen=True, kw_only=True)
class TextsParams(Params):
    texts: dict[str, list[str]] = field(
        metadata={
            "help": "The artifact of each text, by its id, and the text's links, as it has "
            "them: the target of each [[target]], and the whole of each ![[target]].",
            "unrecorded": True,
        }
    )


@dataclass(frozen=True, kw_only=True)
class MentionedParams(TextsParams):
    as_if: dict[str, str] | None = field(
        default=None,
        metadata={
            "help": "Answer as if this artifact of the level (its id) had this name already.",
            "unrecorded": True,
        },
    )
    as_new: dict[str, str] | None = field(
        default=None,
        metadata={
            "help": f"Answer as if the level had a new artifact of this type with this name: its "
            f"id is {NEW}.",
            "unrecorded": True,
        },
    )
    alike: bool = field(
        default=False,
        metadata={
            "help": "Say beside what each link names the other active artifacts of its type that "
            "have that name (`alike`, their ids in the order they were made)."
        },
    )


@dataclass(frozen=True)
class Text:
    """A text: its artifact, the links it has that mention, and what its own links name (None:
    nothing; `unread`: one may name what can't be read now)."""

    found: Found
    links: list[LinkRow]
    means: Mapping[str, tuple[Found, Reading] | None]
    unread: bool
    alike: Mapping[str, list[str]]  # what else of its type has the name that a link names

    @property
    def lacks(self) -> list[str]:
        """What its names ask for and no link has, anybody's."""
        there = {link.target for link in self.links}
        return [ref for ref in self.named if ref not in there]

    @property
    def extra(self) -> list[LinkRow]:
        """The links its module wrote for a name it doesn't have (any more)."""
        named = self.named
        return [
            link
            for link in self.links
            if link.written_by == self.found.row.module
            and link.target not in named
            and not (self.unread and link.target.startswith(PREFIX))
        ]

    @property
    def named(self) -> dict[str, None]:
        """The artifacts its names name, as a link of its level keeps them, but for its own."""
        its = [means[0] for means in self.means.values() if means is not None]
        # personal's own links name personal's by their bare ids
        refs = [one.row.id if self.found.personal else one.ref for one in its]
        return {ref: None for ref in refs if ref != self.found.row.id}


def texts_of(
    levels: Levels,
    given: Mapping[str, Sequence[str]],
    as_if: Mapping[str, str] | None = None,
    as_new: Mapping[str, str] | None = None,
) -> Iterator[Text]:
    """Each text there is an artifact of, with what its links name."""
    rows: list[tuple[Found, Sequence[str]]] = []
    for id_, says in given.items():
        found = levels.find(id_)
        if found is not None:
            rows.append((found, says))
    asked = {(link, found.personal): list(readings(link)) for found, says in rows for link in says}
    names = Names(levels, asked, as_if or {}, as_new or {})
    links: dict[str, list[LinkRow]] = {}
    for personal in {found.personal for found, _ in rows}:
        ids = [found.row.id for found, _ in rows if found.personal == personal]
        cat = levels.personal() if personal else levels.own
        assert cat is not None  # its row was read from it
        for link in cat.links_of_type(MENTIONS, ids):
            links.setdefault(link.source_id, []).append(link)
    for found, says in rows:
        means = {link: names.means(asked[link, found.personal], found.personal, shown=shows(link))
                 for link in says}  # fmt: skip
        yield Text(
            found,
            links.get(found.row.id, []),
            means,
            unread=levels.left_out is not None,
            alike={link: names.alike(*its) for link, its in means.items() if its is not None},
        )


class Names:
    """The artifacts that have, or had, the names some readings ask for."""

    def __init__(
        self,
        levels: Levels,
        asked: Mapping[tuple[str, bool], Sequence[Reading]],
        as_if: Mapping[str, str],
        as_new: Mapping[str, str],
    ) -> None:
        self.from_tenant = levels.from_tenant
        keys: dict[bool, set[str]] = {}
        for (_, personal), each in asked.items():
            for reading in each:
                at = self.at_personal(reading, personal)
                keys.setdefault(at, set()).add(name_key(reading.name))
        self.called: dict[bool, dict[str, list[Called]]] = {}
        for at, wanted in keys.items():
            cat: ArtifactCatalog | None = levels.personal() if at else levels.own
            called = cat.called(wanted) if cat is not None else {}
            self.called[at] = {key: kept(key, each) for key, each in called.items()}
        for id_, name in as_if.items():
            found = levels.find(id_)
            if found is not None and not found.personal:
                self.renamed(found.row, name_key(name))
        for type_, name in as_new.items():
            self.renamed(new_row(type_, name), name_key(name))

    def renamed(self, row: ArtifactRow, key: str) -> None:
        """Read the names of the level as if `row` had the one with this key."""
        called = self.called.get(False, {})
        for each in called.values():  # the name it has is one it had, then
            each[:] = [replace(one, had=True) if one.row.id == row.id else one for one in each]
        has = [
            one
            for one in called.get(key, ())
            if one.row.id != row.id and not one.row.type == row.type == SHOWN
        ]
        made = [one for one in has if not one.had] + [Called(row, had=False)]
        made.sort(key=lambda one: (one.row.created_at, one.row.id))
        called[key] = made + [one for one in has if one.had]

    def at_personal(self, reading: Reading, personal: bool) -> bool:
        """Whether it names one of personal's, read from a tenant."""
        return self.from_tenant and (reading.personal or personal)

    def means(
        self, each: Sequence[Reading], personal: bool, *, shown: bool = False
    ) -> tuple[Found, Reading] | None:
        """What a link that can be read so names, or shows when `shown`."""
        for reading in each:  # the longest name first
            at = self.at_personal(reading, personal)
            called = self.called.get(at, {}).get(name_key(reading.name), [])
            its = [one for one in called if reading.type in (None, one.row.type)]
            if its:
                one = min(its, key=shown_rank if shown else named_rank)
                return Found(one.row, personal=at), reading
        return None

    def alike(self, found: Found, reading: Reading) -> list[str]:
        """The other active artifacts of its type that have the name by which `found` is named:
        none when it only had that name once, or is put away."""
        called = self.called.get(found.personal, {}).get(name_key(reading.name), [])
        its = [one.row for one in called if rank_of(one) == 0 and one.row.type == found.row.type]
        if found.row.id not in [row.id for row in its]:
            return []
        return [Found(row, personal=found.personal).ref for row in its if row.id != found.row.id]


def kept(key: str, each: list[Called]) -> list[Called]:
    """`each`, without the library files that gave the name up to another (`take_name` of the
    catalog): each of those has it, and is one that had it too."""
    gave_up = {
        one.row.id for one in each if one.had and one.row.type == SHOWN and one.row.name_key == key
    }
    return [one for one in each if one.row.id not in gave_up]


def new_row(type_: str, name: str) -> ArtifactRow:
    """A new artifact that has only a type and a name, as `as_new` asks."""
    return ArtifactRow(
        id=NEW, type=type_, kind=None, module="", name=name, name_key=name_key(name), made_in=MAIN,
        description=None, tags=(), classification=None, status="active", superseded_by=None,
        archived_because=None, stage=None, prior_stage=None, unsorted=False, shared_name=False,
        created_at=now(), updated_at=now(),
    )  # fmt: skip


def named_rank(one: Called) -> tuple[int, bool]:
    return rank_of(one), one.row.type != DOCUMENT


def shown_rank(one: Called) -> tuple[bool, int, bool]:
    return one.row.type != SHOWN, *named_rank(one)


def rank_of(one: Called) -> int:
    """How near an artifact is to a name: it has it and is active, has it and is put away, is in
    the trash with it, or had it once (in the same order)."""
    row = one.row
    away = 0 if row.status == "active" else 2 if row.archived_because == "gone" else 1
    return away + (3 if one.had else 0)


class Mentioned(Read):
    """Say what the [[links]] of texts name, and whether the texts' links are in step with them
    (modules only)."""

    name = "artifacts.mentioned"
    params_cls = MentionedParams
    hidden = True
    recorded = False

    def run(self, levels: Levels, p: MentionedParams, r: Request) -> Report:
        return {
            "texts": [
                {
                    "id": text.found.ref,
                    "in_step": not (text.lacks or text.extra),
                    "means": {
                        target: said(means, text.alike.get(target) if p.alike else None)
                        for target, means in text.means.items()
                    },
                }
                for text in texts_of(levels, p.texts, p.as_if, p.as_new)
            ]
        }


def said(means: tuple[Found, Reading] | None, alike: list[str] | None = None) -> Report | None:
    if means is None:
        return None
    found, reading = means
    its = {
        **found.shown(),
        "gone": found.row.archived_because == "gone",  # in the trash, or dropped
        "heading": reading.heading,
        "start": reading.start,
        "end": reading.end,
    }
    return its if alike is None else its | {"alike": alike}


@dataclass(frozen=True, kw_only=True)
class MentioningParams(Params):
    ids: list[str] = field(metadata={"help": f"Artifact ids, at most {NAMED_MAX:,} at once."})


class Mentioning(Read):
    """Say which artifacts' texts mention each of these, by the links their modules wrote
    (modules only). From a tenant, one of personal's may be named by both levels' texts."""

    name = "artifacts.mentioning"
    params_cls = MentioningParams
    hidden = True
    recorded = False

    def run(self, levels: Levels, p: MentioningParams, r: Request) -> Report:
        if len(p.ids) > NAMED_MAX:
            raise fields.invalid(
                f"`ids` holds {len(p.ids):,} ids", f"Pass at most {NAMED_MAX:,} at once."
            )
        found: dict[str, list[Report]] = {ref: [] for ref in p.ids}
        own: dict[str, list[str]] = {}  # what a link of the level says, and the ids given for it
        theirs: dict[str, list[str]] = {}  # and one of personal's own, from a tenant
        for ref in found:
            at = levels.where(ref)
            own.setdefault(ref if at.personal else at.key, []).append(ref)
            if at.personal:
                theirs.setdefault(at.key, []).append(ref)
        for cat, targets, personal in (
            (levels.own, own, False),
            (levels.personal() if theirs else None, theirs, True),
        ):
            for link in cat.links_at((), targets) if cat is not None else ():
                source = cat.artifact(link.source_id) if link.type == MENTIONS else None
                if source is None or source.module != link.written_by:
                    continue
                for ref in targets[link.target]:
                    found[ref].append(
                        {**line(Found(source, personal=personal)), "kind": source.kind}
                    )
        return {"mentioning": found}


class Mention(ArtifactsHandler):
    """Keep the mentions links of texts in step with their [[links]] (their module only)."""

    name = "artifacts.mention"
    params_cls = TextsParams
    hidden = True
    history_keys = ("added", "removed")

    def run(self, levels: Levels, p: TextsParams, r: Request) -> Report:
        cat = self.catalog(levels)
        added = removed = 0
        for id_ in p.texts:
            refuse_change(personal_part(id_) is not None and levels.from_tenant, self.name)
        with cat.transaction():
            for text in texts_of(levels, p.texts):
                owned(text.found.row, r.caller)
                for link in text.extra:
                    cat.drop_link(link.id)
                    removed += 1
                for ref in text.lacks:
                    row = LinkRow(new_id(), text.found.row.id, MENTIONS, ref, now(), str(r.caller))
                    cat.add_link(row)
                    added += 1
        return {"added": added, "removed": removed}


HANDLERS = (Mentioned, Mentioning, Mention)

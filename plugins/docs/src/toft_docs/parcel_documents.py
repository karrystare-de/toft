"""A document in a parcel.

**Its document** has all that the docs catalog keeps of it but the texts: its versions with their
times, its fields, the day whose log it is, a design's checklist and baseline. The texts are one
file beside it, `texts.jsonl`: a line for each version, as JSON, and one for the draft. So a
document with a thousand versions is written and read one text at a time. A draft is the owner's
alone: it is in a parcel for them, and in none for someone else.

**What comes along** is each library file that its text shows (`![[...]]`), as it is now and as its
last version has it. Of a design's template its name comes along: one of the level's own is a thing
of its own.

**It is taken in** as one is made (`toft_docs.making`): its artifact first, and its texts last with
all the rest, in one transaction. One that has a text has all of it."""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import date
from itertools import islice
from typing import Any

from toft.core.mentions import shows
from toft.core.personal import own_part, personal_part
from toft.dispatch.carried import (
    Came,
    Carry,
    Fields,
    Need,
    Ref,
    Thing,
    as_the_parcel_has_it,
    gone_meanwhile,
    not_as_it_should,
    whole,
)
from toft_docs.catalog import DesignRow, DocsCatalog, LineRow, VersionRow, names_in, size
from toft_docs.design_lines import LINE_MAX, LINES_MAX, TOPIC_MAX
from toft_docs.design_templates import DESIGN
from toft_docs.documents import Documents
from toft_docs.kinds import KINDS, NOTE, STAGE, Kind
from toft_docs.library_params import LIBRARY_FILE
from toft_docs.params import DOCUMENT
from toft_docs.parcel_things import (
    About,
    Carrier,
    Coming,
    about_of,
    read_about,
    title_of,
)
from toft_docs.templates import TEMPLATES
from toft_docs.titles import give
from toft_docs.writing import checked_name, checked_text, too_large

TEXTS = "texts.jsonl"
MOST_FIELDS, FIELD_MAX = 100, 200  # of a document's own: how many, and the characters of each
_EVERY = 2**31  # versions
MOST_VERSIONS = 50_000  # of one that is carried: a parcel takes 16 MiB of what one says of itself
_ESCAPED = 6  # bytes of JSON for one of a text, at most: a control character is \u0001


@dataclass(frozen=True, kw_only=True)
class ComingDocument(Coming):
    """A document that came. Its texts are in its file, and proved as they are read."""

    edit: int
    fields: Mapping[str, str]
    own_fields: Mapping[str, str]
    still_right: str | None
    day: str | None
    answered: bool
    versions: Sequence[VersionRow]
    draft_at: str | None
    design: DesignRow | None
    lines: Sequence[LineRow]
    last_line: int  # the highest number that a line of its checklist ever had

    def says(self) -> dict[str, Any]:
        """Not how often somebody changed it: one whose draft was dropped is the same as before."""
        said = super().says()
        del said["edit"]
        return said


class DocumentCarrier(Carrier[ComingDocument]):
    def __init__(self, documents: Documents, most: int) -> None:
        """`most`: bytes of a text."""
        super().__init__(documents)
        self.most = most

    def catalog(self, ref: str) -> closing[DocsCatalog]:
        found = self.documents.catalog(personal=personal_part(ref) is not None)
        if found is None:
            raise gone_meanwhile()
        return closing(found)

    # -- out -----------------------------------------------------------------------------------

    def need(self, ref: str, about: About, *, for_someone: bool) -> Need:
        row = self.documents.row(own_part(ref), personal=personal_part(ref) is not None)
        whole = Need(type=DOCUMENT, id=ref, name=about["name"], kind=about["kind"])
        if row is None:
            return _not(whole, "has no text: making it stopped halfway")
        if row.trashed_at is not None:
            return _not(whole, "is in the trash")
        with self.catalog(ref) as cat:
            sizes = [version.bytes for version in cat.versions(row.id, _EVERY)]
            now, last = cat.current(row.id), cat.last_text(row.id)
        if len(sizes) > MOST_VERSIONS:
            return _not(whole, f"has more than {MOST_VERSIONS:,} versions, which no parcel holds")
        stays = for_someone and row.draft_at is not None
        texts = {last or "", now.text if now is not None and not stays else ""}
        return Need(
            type=DOCUMENT, id=ref, name=whole.name, kind=whole.kind, bytes=sum(sizes),
            needs=self._shown(ref, texts), without="its draft" if stays else None,
        )  # fmt: skip

    def _shown(self, ref: str, texts: Iterable[str]) -> list[Ref]:
        """The library files that it shows, each once."""
        links = {link for text in texts for link in names_in(text).targets if shows(link)}
        if not links:
            return []
        said = self.context.read("artifacts.mentioned", texts={ref: sorted(links)}).report["texts"]
        means = [its for one in said for its in one["means"].values() if its is not None]
        files = {its["id"]: its["name"] for its in means if its["type"] == LIBRARY_FILE}
        return [Ref(LIBRARY_FILE, id_, name) for id_, name in sorted(files.items())]

    def out(self, ref: str, about: About, *, for_someone: bool) -> Thing[Carry]:
        id_ = own_part(ref)
        with self.catalog(ref) as cat:
            now = cat.current(id_)
            if now is None:
                raise gone_meanwhile()
            versions = cat.versions(id_, _EVERY)[::-1]
            draft = None if now.row.draft_at is None or for_someone else now.text
            design = cat.designs([id_]).get(id_)
            right = None if for_someone else cat.said_still_right().get(id_)
            day = cat.day_of(id_)
            log = None if day is None else cat.log_of(day)
            document = {
                **about_of(about, for_someone=for_someone),
                "edit": now.row.edit,
                "fields": dict(now.row.fields),
                "own_fields": cat.own_fields(id_, about["kind"]),
                "still_right": right,
                "day": day,
                "answered": log is not None and bool(log.answered),
                "versions": [asdict(version) for version in versions],
                "draft": None if draft is None
                else {"saved_at": now.row.draft_at, "bytes": size(draft)},
                "design": None if design is None else _design(cat, design),
            }  # fmt: skip
        last = [] if draft is None else [draft]

        def parts() -> Iterator[bytes]:
            with self.catalog(ref) as cat:
                for version in versions:
                    text = cat.text(id_, version.version)
                    if text is None:
                        raise gone_meanwhile()
                    yield _line(text)
            yield from map(_line, last)

        bytes_ = sum(version.bytes for version in versions) + sum(map(size, last))
        return Thing(DOCUMENT, ref, about["name"], document, {TEXTS: Carry(parts, bytes_)})

    # -- in ------------------------------------------------------------------------------------

    def read(self, came: Thing[Came], name: str | None) -> ComingDocument:
        said = Fields(came.document)
        title = title_of(said, name)
        self.documents.unsaid(title)
        kind = KINDS.get(said.text("kind"))
        if kind is None:
            raise not_as_it_should("`kind` is no kind of document")
        day = said.maybe_text("day", most=10)
        if day is not None and not _is_day(day):
            raise not_as_it_should("`day` is no day")
        # of a document of any kind: a log that its owner made a note is that day's log still
        if day is not None and self._has_log(day, came.id):
            day, kind = None, KINDS[NOTE]  # that day has a log of its own here
        versions = [_version(one) for one in said.each("versions")]
        numbers = [version.version for version in versions]
        if not numbers or numbers != sorted(set(numbers)):
            raise not_as_it_should("`versions` are not in their order")
        draft, design = said.within("draft"), said.within("design")
        return ComingDocument(
            type=came.type, id=came.id, title=title, files=came.files,
            about=read_about(said, title, kind.name, staged=kind.field(STAGE) is not None),
            edit=said.count("edit"),
            fields=_words(said, "fields"),
            own_fields=_words(said, "own_fields"),
            still_right=said.maybe_moment("still_right"),
            day=day,
            answered=said.yes("answered") and day is not None,
            versions=versions,
            draft_at=None if draft is None else draft.moment("saved_at"),
            design=None if design is None else _design_row(design, came.id, kind, numbers),
            lines=[] if design is None else _lines(design),
            last_line=0 if design is None else design.count("last_line", least=0),
        )  # fmt: skip

    def _has_log(self, day: str, id_: str) -> bool:
        catalog = self.documents.catalog()
        if catalog is None:
            return False
        with catalog:
            log = catalog.log_of(day)
        return log is not None and log.document_id != id_

    def has_row(self, id_: str) -> bool:
        return self.documents.row(id_) is not None

    def trashed_at(self, id_: str) -> str | None:
        row = self.documents.row(id_)
        return None if row is None else row.trashed_at

    def taken(self, title: str, id_: str) -> bool:
        named = self.documents.with_title(title)
        return any(one["id"] != id_ and one["status"] == "active" for one in named)

    def prove_new(self, coming: ComingDocument) -> None:
        if max(version.bytes for version in coming.versions) > self.most:
            raise too_large(self.most)

    def take(self, coming: ComingDocument) -> None:
        if not coming.archived:
            give(self.documents, coming.title)
        self.context.dispatch("artifacts.take_in", type=DOCUMENT, id=coming.id, **coming.about)
        texts = self.texts(coming)
        with closing(texts), self.documents.to_write() as cat, cat.transaction():
            kept = zip(coming.versions, texts, strict=False)  # the draft's is left in `texts`
            cat.take_in(coming.id, kept, fields=coming.fields, edit=coming.edit)
            for draft in islice(texts, 1):
                assert coming.draft_at is not None  # `texts` gives no more than there should be
                cat.put_draft(coming.id, draft, coming.draft_at)
            self._rest(cat, coming)

    @staticmethod
    def _rest(cat: DocsCatalog, coming: ComingDocument) -> None:
        cat.set_own_fields(coming.id, coming.about["kind"], coming.own_fields)
        if coming.still_right is not None:
            cat.say_still_right(coming.id, coming.still_right)
        if coming.day is not None:
            cat.set_log(coming.day, coming.id)
            cat.set_answered(coming.id, coming.answered)
        if (design := coming.design) is not None:
            cat.begin_design(coming.id, design.template, coming.lines, design.template_version)
            cat.set_baseline(coming.id, design.baseline, design.baseline_at)
            cat.count_to(coming.id, coming.last_line)

    def texts(self, coming: ComingDocument) -> Iterator[str]:
        """The text of each version in turn and then the draft's, each proved as it is read: as
        many as there should be, and no more."""
        file = coming.files.get(TEXTS)
        if file is None:
            raise not_as_it_should("its texts are missing")
        sizes: list[int | None] = [version.bytes for version in coming.versions]
        if coming.draft_at is not None:
            sizes.append(None)
        longest = _ESCAPED * self.most + len('""\n')
        with file.path.open("rb") as lines:
            for its in sizes:
                line = lines.readline(longest + 1)
                text = checked_text(_text_of(line if len(line) <= longest else b""), self.most)
                if its not in (None, size(text)):
                    raise not_as_it_should("a text of it is not as long as its version says")
                yield text
            if lines.read(1):
                raise not_as_it_should("it has more texts than versions")

    def bring_back(self, id_: str, name: str | None) -> None:
        self.context.dispatch("docs.restore", doc=id_, as_=name)

    def to_trash(self, id_: str) -> None:
        self.context.dispatch("docs.delete", doc=id_)

    def delete(self, id_: str) -> None:
        with self.documents.to_write() as cat:
            cat.untake(id_)


def _not(need: Need, why: str) -> Need:
    return Need(type=need.type, id=need.id, name=need.name, kind=need.kind, why_not=why)


def _line(text: str) -> bytes:
    return json.dumps(text, ensure_ascii=False).encode() + b"\n"


def _text_of(line: bytes) -> str:
    try:  # anything but a text isn't read: lists in a list take twenty times what they are
        text = json.loads(line) if line.startswith(b'"') else None
    except ValueError:
        text = None
    if not isinstance(text, str) or not whole(text):
        raise not_as_it_should("a text of it is missing, or can't be read")
    return text


def _is_day(text: str) -> bool:
    try:
        return date.fromisoformat(text).isoformat() == text
    except ValueError:
        return False


def _version(said: Fields) -> VersionRow:
    name = said.maybe_text("name")
    if name is not None:
        with as_the_parcel_has_it("versions"):
            name = checked_name(name)
    return VersionRow(
        version=said.count("version"),
        name=name,
        saved_at=said.moment("saved_at"),
        bytes=said.number("bytes"),
        added=said.number("added"),
        removed=said.number("removed"),
    )


def _words(said: Fields, name: str) -> dict[str, str]:
    """A document's fields of its own: what an older toft, or a template that is not here, gave one
    is kept (`toft_docs.own_fields`), and no more of them than anybody has."""
    found = said.texts_by_name(name)
    longest = max((len(word) for pair in found.items() for word in pair), default=0)
    if len(found) > MOST_FIELDS or longest > FIELD_MAX:
        raise not_as_it_should(f"`{name}` holds more than a document has")
    return found


# -- a design ----------------------------------------------------------------------------------


def _design(cat: DocsCatalog, design: DesignRow) -> dict[str, Any]:
    return {
        "template": design.template,
        "template_version": design.template_version,
        "baseline": design.baseline,
        "baseline_at": design.baseline_at,
        "last_line": cat.last_number(design.document_id),
        "lines": [asdict(line) for line in cat.design_lines(design.document_id)],
    }


def _design_row(said: Fields, id_: str, kind: Kind, versions: Sequence[int]) -> DesignRow:
    template, at = said.text("template"), said.maybe_moment("baseline_at")
    if kind.name != DESIGN or TEMPLATES.get(template) is None:
        raise not_as_it_should("`design` is of no design, or of no template that toft has")
    baseline = said.maybe_count("baseline")
    if baseline not in (None, *versions) or (baseline is None) != (at is None):
        raise not_as_it_should("`baseline` is none of its versions")
    return DesignRow(
        document_id=id_,
        template=template,
        template_version=said.maybe_count("template_version"),
        baseline=baseline,
        baseline_at=at,
    )


def _lines(said: Fields) -> list[LineRow]:
    lines = [
        LineRow(
            line=one.count("line"),
            topic=one.text("topic", most=TOPIC_MAX),
            text=one.text("text", most=LINE_MAX),
            own=one.yes("own"),
            ticked_at=one.maybe_moment("ticked_at"),
        )
        for one in said.each("lines")
    ]
    if len(lines) > LINES_MAX or len({one.line for one in lines}) < len(lines):
        raise not_as_it_should("`lines` is no checklist")
    return lines

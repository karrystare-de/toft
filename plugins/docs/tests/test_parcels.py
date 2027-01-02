"""What the docs module says of a document and a library file for a parcel, and how it takes one in
(`toft_docs.parcels`): from one tenant's catalog into another's, as the parcel plugin asks it."""

from __future__ import annotations

import hashlib
import io
import tracemalloc
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import timedelta
from typing import Any

import pytest

import toft_docs
from toft.contracts import ExecutionResult
from toft.core.config import ModuleConfig
from toft.core.errors import HandlerError
from toft.core.ids import new_id
from toft.core.params import Params
from toft.dispatch import Handler, ModuleSpec, Outcome, Request
from toft.dispatch.calls import own_temp
from toft.dispatch.carried import Came, Thing
from toft.session import Session
from toft.testing import inline_session
from toft_docs import clock
from toft_docs.catalog import DocsCatalog
from toft_docs.library import Shelf

from .conftest import ok

PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 40


@dataclass(frozen=True, kw_only=True)
class AskParams(Params):
    op: str = field(metadata={"help": "Operation."})
    args: dict[str, Any] = field(default_factory=dict, metadata={"help": "", "unrecorded": True})


class Ask(Handler):
    """Ask docs as the parcel plugin does: with things whose files wait in a temp scope."""

    name, module, params_cls, safety_tier = "asker.ask", "asker", AskParams, "S1"

    def on_handle(self, request: Request[AskParams]) -> Outcome:
        p = request.params
        with own_temp(self.context, request) as temp:
            given = request.value and [self.staged(one, temp.folder) for one in request.value]
            done = self.context.dispatch(p.op, value=given, **p.args)
        return Outcome(report=done.report, value=done.value, warnings=done.warnings)

    @staticmethod
    def staged(thing: Thing[bytes], folder: Any) -> Thing[Came]:
        files = {}
        for name, data in thing.files.items():
            path = folder / new_id()
            path.write_bytes(data)
            files[name] = Came(path, len(data), hashlib.sha256(data).hexdigest())
        return replace(thing, files=files)


ASKER = ModuleSpec("asker", ModuleConfig, (Ask,))


@pytest.fixture
def here() -> Iterator[Session]:
    with inline_session("here", modules=(toft_docs.MODULE, ASKER)) as session:
        yield session


@pytest.fixture
def there(here) -> Iterator[Session]:
    with inline_session("there", modules=(toft_docs.MODULE, ASKER)) as session:
        yield session


def ask(s: Session, op: str, value: Any = None, **args: Any) -> ExecutionResult:
    return s.dispatch("asker.ask", value=value, op=op, args=args)


def out(s: Session, *ids: str, for_someone: bool = False) -> list[Thing[bytes]]:
    given = ask(s, "docs.out", ids=list(ids), for_someone=for_someone).raise_for_error().value
    return [
        replace(one, files={name: b"".join(file.parts()) for name, file in one.files.items()})
        for one in given
    ]


def take(s: Session, things: list[Thing[bytes]], **args: Any) -> dict[str, str]:
    """What became of each, by its name."""
    said = ok(ask(s, "docs.take", things, **args))["things"]
    return {one["name"]: one["comes"] for one in said}


def refused(result: ExecutionResult) -> str:
    assert not result.ok and result.errors[0].hint
    return result.errors[0].code


def new(s: Session, title: str, text: str, **args: Any) -> str:
    return str(ok(s.dispatch("docs.new", title=title, text=text, **args))["id"])


def picture(s: Session, tmp_path, name: str = "logo.png", data: bytes = PNG, **args: Any) -> str:
    (tmp_path / name).write_bytes(data)
    done = s.dispatch("docs.library_add", file=tmp_path / name, **args).raise_for_error()
    return str(done.report["id"])


def changed(thing: Thing[bytes], **fields: Any) -> Thing[bytes]:
    return replace(thing, document={**thing.document, **fields})


@pytest.fixture
def filled(here, tmp_path) -> tuple[str, str]:
    """A document with three versions, a draft and a picture, and the picture."""
    logo = picture(here, tmp_path, source="Ana's laptop", tags=["brand"])
    doc = new(here, "Kafka naming", "## Notes\n\nOne.\n", tags=["kafka/names"])
    for number, text in enumerate(("Two. \u00fc\u2028\n", "![[logo.png]]\r\n\tThree."), 2):
        ok(here.dispatch("docs.save", doc=doc, text=text, name=f"number {number}"))
    ok(here.dispatch("docs.draft", id=doc, text="![[logo.png]]\nA draft.\n", base=3))
    return doc, logo


def test_it_says_what_comes_along_and_how_large_it_is(here, filled):
    doc, logo = filled

    said = {
        one["id"]: one for one in ok(ask(here, "docs.needs", ids=[doc, logo, new_id()]))["things"]
    }

    assert set(said) == {doc, logo}
    assert said[doc]["needs"] == [{"type": "library_file", "id": logo, "name": "logo.png"}]
    assert said[logo]["bytes"] == len(PNG) and not said[logo]["needs"]
    assert said[doc]["bytes"] > 20 and said[doc]["why_not"] is None


def test_what_is_in_the_trash_or_has_no_file_can_t_be_carried(here, filled):
    doc, logo = filled
    ok(here.dispatch("docs.delete", doc=doc))
    (file,) = here.context.root.rglob("logo.png")
    file.unlink()

    said = {one["id"]: one for one in ok(ask(here, "docs.needs", ids=[doc, logo]))["things"]}

    assert said[doc]["why_not"] == "is in the trash"
    assert "lost its file" in said[logo]["why_not"]


def test_a_document_comes_out_of_it_as_it_went_in(here, there, filled):
    """Every version, its draft, its times and its picture, byte for byte."""
    doc, logo = filled
    things = out(here, logo, doc)

    assert take(there, things) == {"logo.png": "new", "Kafka naming": "new"}

    assert out(there, logo, doc) == things
    for version in (1, 2, 3):
        both = [ok(s.dispatch("docs.show", doc=doc, from_version=version)) for s in (here, there)]
        assert both[0]["text"] == both[1]["text"]
        assert both[0]["updated_at"] == both[1]["updated_at"]
    now = ok(there.dispatch("docs.show", doc="kafka naming"))
    assert now["text"] == "![[logo.png]]\nA draft.\n"
    (stored,) = there.context.root.rglob("logo.png")
    assert stored.read_bytes() == PNG
    links = ok(there.dispatch("artifacts.related", id=doc))["links"]
    assert [(one["type"], one["id"]) for one in links] == [("mentions", logo)]
    assert ok(there.dispatch("docs.search", text="Three"))["documents"][0]["id"] == doc
    assert ok(there.dispatch("docs.doctor"))["findings"] == []


def test_a_design_keeps_its_checklist_its_baseline_and_its_stage(here, there):
    doc = str(ok(here.dispatch("docs.new", title="Load", kind="design"))["id"])
    lines = ok(here.dispatch("docs.design_show", doc=doc))["checklist"]
    ok(here.dispatch("docs.design_tick", doc=doc, line=lines[0]["line"]))
    added = ok(here.dispatch("docs.design_add_line", doc=doc, text="Ask Bo"))["line"]
    ok(here.dispatch("docs.design_remove_line", doc=doc, line=added))
    ok(here.dispatch("docs.design_baseline", doc=doc))
    here.dispatch("artifacts.set_stage", id=doc, stage="building").raise_for_error()

    things = out(here, doc)
    take(there, things)

    assert out(there, doc) == things
    again = ok(there.dispatch("docs.design_add_line", doc=doc, text="Ask Bo"))["line"]
    assert again == added + 1  # no line gets a number that another one had


def test_a_day_s_log_is_that_day_s_there_too_unless_it_has_one(here, there, on):
    log = str(ok(here.dispatch("docs.daily"))["id"])
    things = out(here, log)
    take(there, things)
    assert ok(there.dispatch("docs.daily"))["id"] == log
    with inline_session("third", modules=(toft_docs.MODULE, ASKER)) as third:
        mine = str(ok(third.dispatch("docs.daily"))["id"])
        (name,) = take(third, things, dry_run=True)
        assert take(third, things, names={log: f"{name} there"}) == {f"{name} there": "new"}
        assert ok(third.dispatch("docs.daily"))["id"] == mine
        assert ok(third.dispatch("docs.show", doc=log))["kind"] == "note"
        assert take(third, things) == {
            f"{name} there": "here"
        }  # as a note, which it is for good here


def test_a_log_that_its_owner_made_a_note_is_that_day_s_log_there_too(here, there, on):
    """So a `day` of a note is nothing that toft never wrote."""
    log = str(ok(here.dispatch("docs.daily"))["id"])
    ok(here.dispatch("docs.set_kind", doc=log, kind="note"))
    things = out(here, log)
    take(there, things)
    assert out(there, log) == things and ok(there.dispatch("docs.daily"))["id"] == log


def test_one_with_more_versions_than_a_parcel_holds_is_said_before_it_is_made(
    here, filled, monkeypatch
):
    monkeypatch.setattr("toft_docs.parcel_documents.MOST_VERSIONS", 2)
    (said,) = ok(ask(here, "docs.needs", ids=[filled[0]]))["things"]
    assert said["why_not"] == "has more than 2 versions, which no parcel holds"


def test_for_someone_else_what_is_the_owner_s_alone_stays_out(here, filled):
    doc, logo = filled
    ok(here.dispatch("docs.still_right", thing=doc))

    mine, theirs = out(here, doc, logo), out(here, doc, logo, for_someone=True)

    assert mine[1].document["source"] == "Ana's laptop"
    assert "Ana" not in repr(theirs)
    assert mine[0].document["still_right"] and theirs[0].document["still_right"] is None


def test_for_someone_else_a_draft_stays_out_and_what_it_alone_shows(here, there, filled, tmp_path):
    doc, logo = filled
    typed = picture(here, tmp_path, "typed.png", PNG + b"typed")
    at = ok(here.dispatch("docs.save", doc=doc, text="Saved."))["edit"]
    at = ok(here.dispatch("docs.draft", id=doc, text="![[typed.png]] MARKER", base=at))["edit"]

    asked = {"ids": [doc, logo]}
    (mine, file), (theirs, _) = (
        ok(ask(here, "docs.needs", **asked, for_someone=whose))["things"] for whose in (False, True)
    )
    assert ([one["id"] for one in mine["needs"]], mine["without"]) == ([typed], None)
    assert (theirs["needs"], theirs["without"]) == ([], "its draft") and file["without"] is None

    (kept,), (given,) = out(here, doc), out(here, doc, for_someone=True)
    assert b"MARKER" in kept.files["texts.jsonl"]
    assert b"MARKER" not in given.files["texts.jsonl"] and given.document["draft"] is None
    assert given.files["texts.jsonl"].count(b"\n") == len(given.document["versions"])

    # it is the same one all the same: here, where the draft is another by now, and there, a second
    # time
    ok(here.dispatch("docs.draft", id=doc, text="More of it", base=at))
    for level, comes in ((here, "here"), (there, "new"), (there, "here")):
        assert take(level, [given], for_someone=True) == {"Kafka naming": comes}
    assert ok(there.dispatch("docs.show", doc=doc))["text"] == "Saved."
    assert ok(here.dispatch("docs.show", doc=doc))["text"] == "More of it"


def test_the_same_one_a_second_time_changes_nothing(here, there, filled):
    things = out(here, *reversed(filled))
    take(there, things)
    before = _rows(there)

    assert take(there, things) == {"logo.png": "here", "Kafka naming": "here"}
    assert _rows(there) == before


def _rows(s: Session) -> dict[str, list[tuple[Any, ...]]]:
    """All that docs keeps of the level, but the index that is made of it."""
    with DocsCatalog.for_tenant(s.context) as cat:
        tables = ("documents", "versions", "drafts", "mentions", "library_files", "own_fields")
        return {
            table: [tuple(row) for row in cat.query(f"SELECT * FROM {table}")] for table in tables
        }


def test_what_a_newer_toft_says_more_of_one_is_left_and_makes_it_no_other_one(here, there, filled):
    doc, logo = filled
    design = str(ok(here.dispatch("docs.new", title="Load", kind="design"))["id"])
    things = [_more(one) for one in out(here, logo, doc, design)]

    assert set(take(there, things).values()) == {"new"}
    assert set(take(there, things).values()) == {"here"}
    assert out(there, logo, doc, design) == out(here, logo, doc, design)


def _more(thing: Thing[bytes]) -> Thing[bytes]:
    """It, as a toft writes it that knows more: a field beside those of each part of it."""
    said = {name: value for name, value in thing.document.items()}
    for name, value in said.items():
        if name in ("versions", "draft"):
            parts = value if isinstance(value, list) else [value]
            more = [None if one is None else {**one, "mood": "good"} for one in parts]
            said[name] = more if isinstance(value, list) else more[0]
    if said.get("design"):
        lines = [{**one, "mood": "good"} for one in said["design"]["lines"]]
        said["design"] = {**said["design"], "lines": lines, "mood": "good"}
    return replace(thing, document={**said, "mood": {"of": "good"}})


def test_one_that_was_changed_here_stays_as_it_is(here, there, filled):
    doc, logo = filled
    things = out(here, logo, doc)
    take(there, things)
    ok(there.dispatch("docs.save", doc=doc, text="Mine.\n"))

    assert take(there, things) == {"logo.png": "here", "Kafka naming": "other"}
    assert ok(there.dispatch("docs.show", doc=doc))["text"] == "Mine.\n"


def test_one_that_is_in_the_trash_here_comes_out_of_it(here, there, filled, monkeypatch):
    doc, logo = filled
    things = out(here, logo, doc)
    take(there, things)
    ok(there.dispatch("docs.delete", doc=doc))
    ok(there.dispatch("docs.library_delete", file=logo))

    assert take(there, things, dry_run=True) == {"logo.png": "back", "Kafka naming": "back"}
    assert take(there, things) == {"logo.png": "back", "Kafka naming": "back"}
    assert take(there, things) == {"logo.png": "here", "Kafka naming": "here"}

    ok(there.dispatch("docs.delete", doc=doc))
    later = clock.now() + timedelta(days=31)
    monkeypatch.setattr(clock, "now", lambda: later)
    assert take(there, things[1:]) == {"Kafka naming": "other"}  # nobody can bring it back now


def test_a_title_that_another_one_has_is_said_and_another_one_can_be_given(
    here, there, filled, tmp_path
):
    doc, logo = filled
    things = out(here, logo, doc)
    mine = new(there, "KAFKA NAMING", "Mine.")
    picture(there, tmp_path, "logo.png", PNG + b"another")

    assert set(take(there, things, dry_run=True).values()) == {"taken"}
    assert refused(ask(there, "docs.take", things)) == "NAME_TAKEN"
    names = {doc: "Kafka names", logo: "their logo"}
    assert take(there, things, names=names) == {"their logo": "new", "Kafka names": "new"}
    assert ok(there.dispatch("docs.show", doc=mine))["text"] == "Mine."
    assert take(there, things) == {"their logo": "here", "Kafka names": "here"}  # as it is here


def test_one_in_the_trash_whose_title_another_one_got_comes_back_under_another(
    here, there, filled, tmp_path
):
    doc, logo = filled
    things = out(here, logo, doc)
    take(there, things)
    ok(there.dispatch("docs.delete", doc=doc))
    ok(there.dispatch("docs.library_delete", file=logo))
    new(there, "Kafka naming", "Mine.")
    other = picture(there, tmp_path, "logo.png", PNG + b"another")  # as logo (2).png
    ok(there.dispatch("docs.library_rename", file=other, to="logo.png", take_over=True))

    assert set(take(there, things, dry_run=True).values()) == {"taken"}
    names = {doc: "Kafka names", logo: "their logo"}
    back = {"their logo": "back", "Kafka names": "back"}
    assert take(there, things, names=names, dry_run=True) == back
    assert take(there, things, names=names) == back
    assert ok(there.dispatch("docs.show", doc=doc))["title"] == "Kafka names"
    assert ok(there.dispatch("docs.library_show", file=logo))["title"] == "their logo"


def test_one_that_was_renamed_here_comes_back_as_it_was_called_here(here, there, filled):
    doc, _ = filled
    things = out(here, doc)
    take(there, things)
    ok(there.dispatch("docs.rename", doc=doc, to="Topics"))
    ok(there.dispatch("docs.delete", doc=doc))

    assert take(there, things) == {"Topics": "back"}
    assert ok(there.dispatch("docs.show", doc=doc))["title"] == "Topics"


def test_an_archived_one_takes_no_title(here, there, filled):
    doc, _ = filled
    ok(here.dispatch("docs.archive", doc=doc))
    things = out(here, doc)
    new(there, "Kafka naming", "Mine.")

    assert take(there, things) == {"Kafka naming": "new"}
    assert out(there, doc) == things


def came_as(s: Session, things: list[Thing[bytes]]) -> dict[str, str]:
    """What tells each as it came from a changed one, as a take is told before it begins."""
    said = ok(ask(s, "docs.take", things, dry_run=True))["things"]
    return {one["id"]: one["digest"] for one in said}


def test_what_a_take_brought_goes_back_into_the_trash_or_for_good(here, there, filled):
    doc, logo = filled
    things = out(here, logo, doc)
    came = came_as(there, things)
    take(there, things)

    ok(ask(there, "docs.back", ids=[doc, logo, new_id()]))
    assert refused(there.dispatch("docs.show", doc="Kafka naming")) == "DOCUMENT_TRASHED"
    assert ok(there.dispatch("docs.restore", doc=doc))["version"] == 3
    ok(there.dispatch("docs.library_restore", file=logo))

    ok(ask(there, "docs.back", ids=[doc, logo], as_came=came))
    ok(ask(there, "docs.back", ids=[doc, logo], as_came=came))  # nothing is left to do
    assert out(there, doc, logo) == []
    assert list(there.context.root.rglob("logo.png")) == []
    assert ok(there.dispatch("docs.search", text="Three"))["documents"] == []
    assert ok(there.dispatch("docs.doctor"))["findings"] == []
    assert take(there, things) == {"logo.png": "new", "Kafka naming": "new"}


def test_one_that_has_lost_its_file_here_is_another_and_can_be_taken_back(here, there, filled):
    _, logo = filled
    things = out(here, logo)
    came = came_as(there, things)
    take(there, things)
    (path,) = there.context.root.rglob("logo.png")
    path.unlink()

    assert take(there, things) == {"logo.png": "other"}
    ok(ask(there, "docs.back", ids=[logo], as_came=came))
    assert ok(there.dispatch("docs.library_show", file=logo))["status"] == "trashed"


def test_a_file_that_can_t_be_deleted_is_said_and_goes_the_next_time(
    here, there, filled, monkeypatch
):
    _, logo = filled
    things = out(here, logo)
    came = came_as(there, things)
    take(there, things)
    with monkeypatch.context() as held:
        held.setattr(Shelf, "remove", lambda *_: "it is in use")
        kept = ask(there, "docs.back", ids=[logo], as_came=came)
        assert refused(kept) == "LIBRARY_FILE_KEPT" and "logo" not in kept.errors[0].message

    ok(ask(there, "docs.back", ids=[logo], as_came=came))
    assert list(there.context.root.rglob("logo.png")) == []
    assert take(there, things) == {"logo.png": "new"}


def test_what_its_owner_changed_since_is_never_deleted_for_good(here, there, filled):
    """A take that ended half way is cleared later: what was worked on meanwhile is the owner's."""
    doc, logo = filled
    things = out(here, logo, doc)
    came = came_as(there, things)
    take(there, things)
    ok(there.dispatch("docs.save", doc=doc, text="Mine.\n"))
    ok(there.dispatch("docs.library_set_source", file=logo, source="Ana"))

    ok(ask(there, "docs.back", ids=[doc, logo], as_came=came))

    assert refused(there.dispatch("docs.show", doc="Kafka naming")) == "DOCUMENT_TRASHED"
    ok(there.dispatch("docs.restore", doc=doc))
    assert ok(there.dispatch("docs.show", doc=doc))["text"] == "Mine.\n"
    ok(there.dispatch("docs.library_restore", file=logo))


def test_a_name_that_it_came_under_is_no_change_and_one_that_its_owner_gave_is(here, there, filled):
    doc, logo = filled
    things = out(here, logo, doc)
    names = {logo: "their logo"}
    said = ok(ask(there, "docs.take", things, dry_run=True, names=names))["things"]
    came = {one["id"]: one["digest"] for one in said}
    take(there, things, names=names)
    ok(there.dispatch("docs.rename", doc=doc, to="Kafka names"))

    ok(ask(there, "docs.back", ids=[doc, logo], as_came=came))

    assert [one.id for one in out(there, doc, logo)] == [doc]
    ok(there.dispatch("docs.restore", doc=doc))


VERSION = {"version": 1, "name": None, "saved_at": "2026-12-01T09:00:00.000+00:00",
           "bytes": 2, "added": 0, "removed": 0}  # fmt: skip


@pytest.mark.parametrize(
    "fields",
    [
        {"kind": "spell"},
        {"kind": None},
        {"stage": "done"},
        {"created_at": "yesterday"},
        {"versions": []},
        {"versions": [VERSION, VERSION]},
        {"versions": [VERSION | {"version": 2}, VERSION]},
        {"versions": [VERSION | {"version": 0}]},
        {"versions": [VERSION | {"name": "a\x1b[31m"}]},
        {"versions": [VERSION | {"bytes": 1}]},
        {"versions": [VERSION | {"version": 2**31}]},  # the next save would be one more
        {"edit": 0},
        {"edit": 2**31},
        {"day": "2026-02-30"},
        {"fields": {"status": 1}},
        {"own_fields": {"a" * 201: "b"}},
        {"own_fields": {f"f{n}": "b" for n in range(101)}},
        {"design": {"template": "design", "last_line": 0, "lines": []}},
        {"name": "@last"},
        {"name": "a\nb"},
        {"draft": {"saved_at": "2026-12-01T09:00:00.000+00:00"}},
    ],
    ids=repr,
)
def test_a_document_that_toft_never_wrote_so_is_refused_whole(here, there, fields):
    doc = new(here, "Short", "Hi")
    (thing,) = out(here, doc)

    code = refused(ask(there, "docs.take", [changed(thing, **fields)]))

    assert code == "PARCEL_THING_INVALID"
    ok(ask(there, "docs.back", ids=[doc], as_came={doc: "as it came"}))  # as the parcel plugin does
    assert out(there, doc) == []


@pytest.mark.parametrize(
    "texts",
    [b"", b"Hi\n", b'"Hi"\n"more"\n', b"[1]\n", b'"Ho!"\n', b'"\\ud800"\n', b'"Hi"\n\n', b"\xff\n"],
    ids=repr,
)
def test_texts_that_are_not_its_versions_are_refused(here, there, texts):
    doc = new(here, "Short", "Hi")
    (thing,) = out(here, doc)

    code = refused(ask(there, "docs.take", [replace(thing, files={"texts.jsonl": texts})]))

    assert code == "PARCEL_THING_INVALID"
    assert there.dispatch("docs.search", text="Hi").report["documents"] == []


def test_a_time_is_kept_as_every_other_one_is(here, there):
    """So that times compare as text: another way to write one would stand in a wrong place."""
    (thing,) = out(here, new(here, "Short", "Hi"))
    take(there, [changed(thing, created_at="2026-W50-1T00:00:00+00:00")])
    got = ok(there.dispatch("artifacts.get", id=thing.id))
    assert got["created_at"] == "2026-12-07T00:00:00.000+00:00"


def test_a_text_longer_than_this_toft_takes_is_said_by_the_dry_run_too(here, there):
    (thing,) = out(here, new(here, "Long", "x" * 2000))
    with inline_session("small", modules=(toft_docs.MODULE, ASKER),
                        docs=toft_docs.DocsConfig(max_text_bytes=1000)) as small:  # fmt: skip
        for more in ({"dry_run": True}, {}):
            assert refused(ask(small, "docs.take", [thing], **more)) == "TEXT_TOO_LARGE"


def test_a_line_that_is_no_text_is_refused_before_it_takes_memory(here, there):
    """A million lists in the place of a text are 3 MB that take 60 in Python."""
    (thing,) = out(here, new(here, "Short", "Hi"))
    crowd = b"[" + b"[]," * 1_000_000 + b"[]]\n"
    tracemalloc.start()
    try:
        code = refused(ask(there, "docs.take", [replace(thing, files={"texts.jsonl": crowd})]))
        most = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert code == "PARCEL_THING_INVALID" and most < 30 * 2**20, most


def test_a_file_s_type_is_told_by_its_bytes_and_never_by_what_came(here, there, tmp_path):
    page = b"<html><script>alert(1)</script></html>"
    id_ = picture(here, tmp_path, "page.html", page)
    (thing,) = out(here, id_)
    lies = changed(thing, kind="image", file="page.png", media="image/png")

    take(there, [lies])

    assert ok(there.dispatch("docs.library_show", file=id_))["kind"] == "text"


@pytest.mark.parametrize("name", ["password=Xk3marker9QzT", "a\nb"], ids=repr)
def test_a_file_with_a_title_that_no_artifact_may_have_is_refused_by_the_dry_run_too(
    here, there, tmp_path, name
):
    (thing,) = out(here, picture(here, tmp_path))

    for dry_run in (True, False):
        done = ask(there, "docs.take", [changed(thing, name=name)], dry_run=dry_run)
        assert refused(done) == "PARCEL_THING_INVALID" and "marker" not in str(done.errors)


def test_a_file_s_name_from_elsewhere_leaves_the_library_s_folder_nowhere(here, there, tmp_path):
    (thing,) = out(here, picture(here, tmp_path))

    take(there, [changed(thing, file="..\\..\\evil/CON.png")])

    (stored,) = [p for p in there.context.root.rglob("*") if p.is_file() and thing.id in str(p)]
    assert stored.parent.name == thing.id and stored.read_bytes() == PNG


def test_many_versions_are_read_one_at_a_time(here):
    """So a document of any size takes the memory of its longest text."""
    doc = new(here, "Long", "x" * 1_000_000)
    for letter in "abc":
        ok(here.dispatch("docs.save", doc=doc, text=letter * 1_000_000))
    (thing,) = ask(here, "docs.out", ids=[doc]).raise_for_error().value

    (file,) = thing.files.values()
    parts = [len(part) for part in file.parts()]
    assert parts == [1_000_003] * 4 and file.bytes == 4_000_000
    assert len(io.BytesIO(b"".join(file.parts())).readlines()) == 4  # and again from its start


def test_one_that_is_deleted_as_it_is_written_ends_the_parcel(here, filled):
    doc, _ = filled
    (thing,) = ask(here, "docs.out", ids=[doc]).raise_for_error().value
    ok(ask(here, "docs.back", ids=[doc], as_came=came_as(here, out(here, doc))))

    with pytest.raises(HandlerError) as caught:
        list(thing.files["texts.jsonl"].parts())
    assert caught.value.code == "CHANGED_MEANWHILE"

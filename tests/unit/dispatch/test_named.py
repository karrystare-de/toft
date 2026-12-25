"""What a plugin keeps by name (`toft.dispatch.named`): its artifacts found at the call's level
and at personal's, a name that is none refused with the plugin's own code and what may have
been meant, and the artifact of a save found, or registered when there is none. `box` is a test
module that keeps `note`s so. Then what the pipeline and the query plugin share of it: how a name
is refused, and the number a new revision takes."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pytest

from toft.artifacts.catalog import ArtifactCatalog
from toft.artifacts.owners import Register, Rename
from toft.contracts import ExecutionResult
from toft.core.config import ModuleConfig
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.ids import new_id
from toft.core.params import Params
from toft.core.personal import level_name
from toft.dispatch import Handler, ModuleSpec, Outcome, Request
from toft.dispatch.named import NamedArtifacts, ranges
from toft.testing import act_before, failed, inline_session, ok
from toft_pipeline.catalog import PipelineCatalog
from toft_pipeline.document import PipelineDocument
from toft_query.catalog import QueryCatalog, QueryRow, digest


@dataclass(frozen=True, kw_only=True)
class BoxParams(Params):
    act: str
    name: str = ""
    to: str = ""
    text: str | None = None
    theirs: str | None = None
    quiet: bool = False


class Box(Handler):
    name = "box.do"
    module = "box"
    safety_tier = "S1"
    params_cls = BoxParams

    def on_handle(self, request: Request[BoxParams]) -> Outcome:
        p = request.params
        notes = NamedArtifacts(
            self.context, "note", "NOTE_NOT_FOUND", "toft box list",
            quiet=p.quiet, personal_listing=p.theirs,
        )  # fmt: skip
        if p.act == "register":
            made = self.context.dispatch(
                "artifacts.register", type="note", name=p.name, description=p.text
            )
            return Outcome(report={"id": made.report["id"]})
        if p.act in ("every", "personal"):
            found, warnings = notes.every(personal=p.act == "personal")
            return Outcome(report={"names": [n.name.shown for n in found]}, warnings=warnings)
        name = level_name(p.name, "the note's name", from_tenant=notes.from_tenant)
        if p.act in ("save", "fail"):
            with notes.for_save(name, p.text) as one:
                if p.act == "fail":
                    raise HandlerError(ErrorCategory.RESOURCE, "FULL", "no space", "Free some.")
            return Outcome(report={"id": one.id, "description": one.description})
        if p.act == "rename":
            to = level_name(p.to, "the note's name", from_tenant=notes.from_tenant)
            return Outcome(report={"id": notes.rename(name, to).id})
        if p.act == "active":
            one = notes.active(name)
            return Outcome(report={"id": None if one is None else one.id})
        one = notes.found(name)
        if p.act == "describe":
            return Outcome(report={"id": one.id}, warnings=notes.describe(one, p.text))
        said = {"id": one.id, "shown_id": one.shown_id, "status": one.status, "where": one.where}
        said |= {"name": one.name.shown, "description": one.description, "tags": list(one.tags)}
        return Outcome(report=said)


BOX = ModuleSpec("box", ModuleConfig, (Box,), artifact_types=("note",))


@pytest.fixture
def s():
    with inline_session(modules=(BOX,)) as session:
        yield session


@pytest.fixture
def personal(s):
    with inline_session("personal", modules=(BOX,)) as session:
        yield session


def test_personal_s_catalog_from_an_older_toft_is_said_and_no_name_is_missing(
    s, personal, monkeypatch
):
    """Its names can't be read: a name looked for there is not "not found"."""
    do(personal, "register", "orders")
    do(s, "register", "mine")
    newer = (*ArtifactCatalog.MIGRATIONS, "CREATE TABLE later (id TEXT) STRICT")
    monkeypatch.setattr(ArtifactCatalog, "MIGRATIONS", newer)
    do(s, "describe", "mine", "brought up to date by a write")
    for act in ("found", "active"):
        res = s.dispatch("box.do", act=act, name="personal:orders")
        assert "toft --tenant personal" in (failed(res, "CATALOG_OUTDATED").hint or "")
    res = ok(s.dispatch("box.do", act="personal"))
    assert (res.report["names"], [w.code for w in res.warnings]) == ([], ["CATALOG_OUTDATED"])
    assert do(s, "found", "mine")["name"] == "mine"


def do(s, act: str, name: str = "", text: str | None = None) -> dict[str, Any]:
    return dict(ok(s.dispatch("box.do", act=act, name=name, text=text)).report)


def refusal(result: ExecutionResult) -> tuple[str, str]:
    issue = failed(result, "NOTE_NOT_FOUND")
    return issue.message, issue.hint or ""


def test_one_is_found_by_its_name_with_what_the_owner_says_of_it(s):
    id_ = do(s, "register", "orders", "weekly")["id"]
    ok(s.dispatch("artifacts.tag", id=id_, tags=["a", "b/c"]))
    assert do(s, "found", "orders") == {
        "id": id_, "shown_id": id_, "status": "active", "where": "`orders`",
        "name": "orders", "description": "weekly", "tags": ["a", "b/c"],
    }  # fmt: skip
    do(s, "describe", "orders", "")
    assert do(s, "found", "orders")["description"] is None
    assert do(s, "every") == {"names": ["orders"]} and do(s, "active", "nope") == {"id": None}


def test_a_save_registers_the_name_when_there_is_none_and_then_finds_it(s):
    made = do(s, "save", "orders", "weekly")
    assert made == {"id": do(s, "found", "orders")["id"], "description": "weekly"}
    assert do(s, "save", "orders", "daily") == made  # for the save to describe, or not
    assert do(s, "every") == {"names": ["orders"]}


def test_a_first_save_that_fails_leaves_the_name_and_says_so(s):
    error = failed(s.dispatch("box.do", act="fail", name="orders"), "FULL")
    id_ = do(s, "found", "orders")["id"]
    left = f"The note `orders` is registered all the same, as artifact {id_}"
    assert error.hint == f"Free some. {left}: saving it again completes it."
    assert do(s, "save", "orders")["id"] == id_
    assert failed(s.dispatch("box.do", act="fail", name="orders"), "FULL").hint == "Free some."


def test_a_save_is_refused_personal_s_name_from_a_tenant(s, personal):
    """Whether it is there or not: neither is changed, and none is made in the tenant."""
    do(personal, "save", "orders")
    for name in ("personal:orders", "personal:new"):
        error = failed(s.dispatch("box.do", act="save", name=name), "PERSONAL_READ_ONLY")
        assert "box.save could change it" in error.message
    assert do(s, "every") == {"names": []} and do(personal, "every") == {"names": ["orders"]}


def around_register(
    monkeypatch, before: Callable[[], Any], after: Callable[[], Any] = lambda: None, times: int = 1
) -> None:
    """The next `times` a save, which found no such name, is about to register it, `before` runs
    first, and `after` runs once it did, or was refused."""
    real, left = Register.on_handle, [times]

    def on_handle(self: Register, request: Request) -> Outcome:
        if not left[0]:
            return real(self, request)
        left[0] -= 1
        times_left, left[0] = left[0], 0  # what `before` registers is not a save's
        before()
        try:
            return real(self, request)
        finally:
            after()
            left[0] = times_left

    monkeypatch.setattr(Register, "on_handle", on_handle)


def test_a_name_another_save_took_before_it_was_registered_is_that_one(s, monkeypatch):
    with inline_session(modules=(BOX,)) as other:
        ids: list[str] = []
        around_register(monkeypatch, lambda: ids.append(do(other, "register", "orders")["id"]))
        assert do(s, "save", "orders", "weekly") == {"id": ids[0], "description": None}
    assert do(s, "every") == {"names": ["orders"]}


def test_a_name_taken_and_let_go_again_meanwhile_is_registered(s, monkeypatch):
    with inline_session(modules=(BOX,)) as other:
        ids: list[str] = []

        def take() -> None:
            ids.append(do(other, "register", "orders")["id"])

        def let_go() -> None:
            ok(other.dispatch("artifacts.set_status", id=ids[-1], status="archived"))

        around_register(monkeypatch, take, let_go)
        made = do(s, "save", "orders")["id"]
        assert len(ids) == 1 and made != ids[0]
        assert do(s, "found", "orders")["id"] == made
        ok(s.dispatch("artifacts.set_status", id=made, status="archived"))
        # someone else's every time: it ends all the same, and says that the name is taken
        around_register(monkeypatch, take, let_go, times=100)
        failed(s.dispatch("box.do", act="save", name="orders"), "ARTIFACT_EXISTS")
        assert 2 < len(ids) < 100


def rename(s, name: str, to: str) -> ExecutionResult:
    return s.dispatch("box.do", act="rename", name=name, to=to)


def test_a_rename_gives_the_active_one_another_name(s, personal):
    id_ = do(s, "register", "orders")["id"]
    assert ok(rename(s, "orders", "sales")).report["id"] == id_
    assert do(s, "found", "sales")["id"] == id_
    refusal(rename(s, "orders", "customers"))
    failed(rename(s, "sales", "personal:sales"), "PERSONAL_READ_ONLY")
    do(personal, "register", "theirs")
    failed(rename(s, "personal:theirs", "mine"), "PERSONAL_READ_ONLY")
    do(s, "register", "taken")
    failed(rename(s, "sales", "taken"), "ARTIFACT_EXISTS")


def test_of_two_renames_from_one_name_at_once_the_second_finds_none(s, monkeypatch):
    do(s, "register", "orders")
    with inline_session(modules=(BOX,)) as other:
        act_before(
            monkeypatch, Rename, "on_handle", lambda: ok(rename(other, "orders", "customers"))
        )
        message, hint = refusal(rename(s, "orders", "sales"))
    assert message == "there is no note `orders` here" and hint.endswith("toft box list")
    assert do(s, "every") == {"names": ["customers"]}


def test_a_rename_finds_the_one_that_got_the_name_meanwhile(s, monkeypatch):
    """As if it had come after both of the others."""
    first = do(s, "register", "orders")["id"]
    ids: list[str] = []
    with inline_session(modules=(BOX,)) as other:

        def renamed_and_made_again() -> None:
            ok(rename(other, "orders", "customers"))
            ids.append(do(other, "register", "orders")["id"])

        act_before(monkeypatch, Rename, "on_handle", renamed_and_made_again)
        assert ok(rename(s, "orders", "sales")).report["id"] == ids[0]
    assert do(s, "found", "customers")["id"] == first
    assert do(s, "found", "sales")["id"] == ids[0]


def test_personal_s_are_found_with_the_prefix_and_named_so(s, personal):
    id_ = do(personal, "register", "orders")["id"]
    theirs = do(s, "found", "personal:orders")
    assert (theirs["id"], theirs["shown_id"]) == (id_, f"personal:{id_}")
    assert (theirs["name"], theirs["where"]) == (
        "personal:orders",
        "`orders` in a personal session",
    )
    assert do(s, "personal") == {"names": ["personal:orders"]} and do(s, "every") == {"names": []}
    assert do(personal, "found", "personal:orders")["name"] == "orders"  # its own prefix


def test_a_name_that_is_none_is_refused_with_the_closest(s, personal):
    do(s, "register", "orders")
    do(personal, "register", "customers")
    message, hint = refusal(s.dispatch("box.do", act="found", name="order"))
    assert message == "there is no note `order` here"
    assert hint == "Did you mean `orders`? List them: toft box list"
    message, hint = refusal(s.dispatch("box.do", act="found", name="customers"))
    assert "Did you mean `personal:customers`?" in hint
    message, hint = refusal(s.dispatch("box.do", act="found", name="personal:customer"))
    assert "in personal" in message and "Did you mean `personal:customers`?" in hint
    message, hint = refusal(personal.dispatch("box.do", act="found", name="orders"))
    assert hint == "List them: toft box list"  # personal reads no tenant


def test_a_listing_of_personal_s_own_is_named_for_one_of_personal_s_alone(s, personal):
    """For a plugin whose listing gives the call's own level only."""

    def hint(session, name: str) -> str:
        res = session.dispatch("box.do", act="found", name=name, theirs="toft box list --theirs")
        return refusal(res)[1]

    assert hint(s, "personal:orders") == "List them: toft box list --theirs"
    assert hint(s, "orders") == "List them: toft box list"
    assert hint(personal, "personal:orders") == "List them: toft box list"  # its own level


def test_one_archived_or_superseded_says_what_became_of_it(s):
    old, new = do(s, "register", "old")["id"], do(s, "register", "new")["id"]
    ok(s.dispatch("artifacts.set_status", id=old, status="archived"))
    message, hint = refusal(s.dispatch("box.do", act="found", name="old"))
    assert message == "the note `old` is archived"
    assert hint == f"Make it active again: toft artifacts set_status {old} active"
    ok(s.dispatch("artifacts.set_status", id=old, status="active"))
    ok(s.dispatch("artifacts.link", source=new, type="supersedes", target=old))
    message, hint = refusal(s.dispatch("box.do", act="found", name="old"))
    assert "is superseded" in message and f"toft artifacts get {old} shows" in hint


def more_like(s, id_: str, count: int, *, named: bool, **changes: Any) -> list[str]:
    """`count` more notes in the level's catalog, straight there: as `id_` is but for `changes`,
    and each with a name of its own when `named`; their ids."""
    with ArtifactCatalog.for_tenant(s.context) as catalog, catalog.transaction():
        row = catalog.artifact(id_)
        assert row is not None
        ids = [new_id() for _ in range(count)]
        for n, new in enumerate(ids):
            name = f"{row.name}_{n}" if named else row.name
            catalog.add(replace(row, id=new, name=name, name_key=name, **changes))
    return ids


ARCHIVED = {"status": "archived", "archived_because": "chosen", "stage": None}


def test_of_the_archived_ones_of_a_name_the_one_changed_last_is_named(s):
    """Whichever was made last: it is the one its owner put away last."""
    id_ = do(s, "register", "orders")["id"]
    later, sooner = "2099-01-02T00:00:00.000+00:00", "2099-01-01T00:00:00.000+00:00"
    (last,) = more_like(s, id_, 1, named=False, **ARCHIVED, updated_at=later)
    more_like(s, id_, 1, named=False, **ARCHIVED, updated_at=sooner)
    ok(s.dispatch("artifacts.set_status", id=id_, status="archived"))
    hint = refusal(s.dispatch("box.do", act="found", name="orders"))[1]
    assert hint == f"Make it active again: toft artifacts set_status {last} active"


def test_every_one_is_found_however_many_there_are(s):
    """More than a listing for a person shows: the active one of a name that 150 archived ones,
    changed after it, had, and each of 151 names."""
    id_ = do(s, "register", "orders")["id"]
    more_like(s, id_, 150, named=False, **ARCHIVED, updated_at="2099-01-01T00:00:00.000+00:00")
    assert do(s, "found", "orders")["id"] == do(s, "active", "orders")["id"] == id_
    more_like(s, id_, 150, named=True)
    names = {"orders", *(f"orders_{n}" for n in range(150))}
    assert set(do(s, "every")["names"]) == names


@pytest.mark.parametrize(("quiet", "left"), [(False, 1), (True, 0)])
def test_finding_leaves_its_run_unless_it_is_quiet(s, quiet, left):
    do(s, "register", "orders")

    def finds() -> int:
        kept = ok(s.dispatch("runs.list", all=True, limit=1000)).report["runs"]
        return sum(run["operation"] == "artifacts.find" for run in kept)

    for act in ("found", "active", "every"):
        before = finds()
        ok(s.dispatch("box.do", act=act, name="orders", quiet=quiet))
        assert finds() - before == left


@pytest.mark.parametrize(
    "numbers, said", [([], ""), ([1], "1"), ([1, 2, 3, 5, 7, 8], "1-3, 5, 7-8")]
)
def test_numbers_are_said_as_ranges(numbers, said):
    assert ranges(numbers) == said


# -- the plugins that keep things so are refused alike -------------------------------------------


def save(s, kind: str, name: str) -> str:
    """A saved pipeline or query `name`; its artifact's id."""
    step = {"id": "read", "op": "lake", "args": {"table": "raw.orders"}}
    given: dict[str, Any] = {
        "pipeline": {"document": {"schema_version": 1, "name": name, "steps": [step]}},
        "query": {"name": name, "sql": "SELECT 1", "engine": "oracle"},
    }[kind]
    return str(ok(s.dispatch(f"{kind}.save", **given)).report["id"])


@pytest.mark.parametrize(
    ("kind", "lists", "lists_personal"),
    [
        (
            "pipeline",
            "toft artifacts find --type pipeline",
            "toft artifacts find --type pipeline --name personal:",
        ),
        ("query", "toft query list", "toft query list"),
    ],
)
def test_pipelines_and_queries_are_refused_alike(s, personal, kind, lists, lists_personal):
    """But for their noun, their code and the command that lists them."""

    def said(session, name: str) -> tuple[str, str]:
        res = session.dispatch(f"{kind}.show", name=name)
        issue = failed(res, f"{kind.upper()}_NOT_FOUND")
        return issue.message, issue.hint or ""

    active = "Make it active again: toft artifacts set_status"
    theirs = "toft --tenant personal artifacts"
    other = {"pipeline": "query", "query": "pipeline"}[kind]
    save(s, other, "orders")  # a name is one of its own type's alone
    assert said(s, "orders") == (f"there is no {kind} `orders` here", f"List them: {lists}")
    old, new = save(s, kind, "orders"), save(s, kind, "orders_v2")
    rates, kept = save(personal, kind, "rates"), save(personal, kind, "kept")
    assert said(s, "orderz") == (
        f"there is no {kind} `orderz` here", f"Did you mean `orders`? List them: {lists}",
    )  # fmt: skip
    assert said(s, "rates") == (
        f"there is no {kind} `rates` here", f"Did you mean `personal:rates`? List them: {lists}",
    )  # fmt: skip
    assert said(s, "personal:ratez") == (
        f"there is no {kind} `personal:ratez` in personal",
        f"Did you mean `personal:rates`? List them: {lists_personal}",
    )
    ok(s.dispatch("artifacts.set_status", id=old, status="archived"))
    assert said(s, "orders") == (f"the {kind} `orders` is archived", f"{active} {old} active")
    ok(s.dispatch("artifacts.set_status", id=old, status="active"))
    ok(s.dispatch("artifacts.set_status", id=old, status="superseded", superseded_by=new))
    assert said(s, "orders") == (
        f"the {kind} `orders` is superseded",
        f"toft artifacts get {old} shows what replaced it. {active} {old} active",
    )
    more = {"status": "superseded", "superseded_by": kept}
    ok(personal.dispatch("artifacts.set_status", id=rates, **more))
    assert said(s, "personal:rates") == (
        f"the {kind} `personal:rates` is superseded",
        f"{theirs} get {rates} shows what replaced it. "
        f"Make it active again: {theirs} set_status {rates} active",
    )


# -- the number a new revision takes, with each plugin's own tables ---------------------------


def saved_pipelines(path: Path, id_: str, revs: int) -> None:
    """A pipeline with revisions 1 to `revs`, each with a run."""
    with PipelineCatalog(path) as catalog, catalog.transaction():
        for n in range(1, revs + 1):
            step = {"id": "read", "op": "lake", "args": {"table": f"raw.t{n}"}}
            document = {"schema_version": 1, "name": id_, "steps": [step]}
            catalog.keep(id_, PipelineDocument.from_dict(document))
            catalog.start_run(f"{id_}-{n}", id_, n)


def saved_queries(path: Path, id_: str, revs: int) -> None:
    """A query with revisions 1 to `revs`."""
    with QueryCatalog(path) as catalog, catalog.transaction():
        for n in range(1, revs + 1):
            row, sql = QueryRow(id=id_, engine="oracle", latest=n), f"SELECT {n}".encode()
            catalog.keep(row, sha256=digest(sql), sql=sql)


KEPT = {"pipeline": (PipelineCatalog, saved_pipelines), "query": (QueryCatalog, saved_queries)}
# what makes each place a plugin's catalog tells a number in tell of `a`'s revision 1 alone
FORGET = {
    "pipeline": {
        "latest": "UPDATE pipelines SET latest = 1 WHERE id = 'a'",
        "revisions": "DELETE FROM revisions WHERE pipeline_id = 'a' AND rev > 1",
        "runs": "DELETE FROM runs WHERE pipeline_id = 'a' AND rev > 1",
    },
    "query": {
        "latest": "UPDATE queries SET latest = 1 WHERE id = 'a'",
        "revisions": "DELETE FROM revisions WHERE query_id = 'a' AND rev > 1",
    },
}


@pytest.mark.parametrize(
    ("kind", "left", "number"),
    [
        ("pipeline", "latest", 4), ("pipeline", "revisions", 4), ("pipeline", "runs", 4),
        ("pipeline", None, 2), ("query", "latest", 4), ("query", "revisions", 4),
        ("query", None, 2),
    ],
)  # fmt: skip
def test_a_lost_revision_s_number_never_comes_to_mean_another_text(tmp_path, kind, left, number):
    """Whatever alone still tells of `a`'s revision 3 (`left`), the next one is no revision 3.
    `b` has had more, and that says nothing of `a`."""
    catalog, keep = KEPT[kind]
    path = tmp_path / "catalog.sqlite"
    keep(path, "a", 3), keep(path, "b", 5)
    with closing(sqlite3.connect(path)) as con, con:  # by hand, as something outside toft would
        for told, forget in FORGET[kind].items():
            if told != left:
                assert con.execute(forget).rowcount > 0
    with catalog(path) as found:
        numbers = [found.next_rev(id_) for id_ in ("a", "b", "never saved")]
    assert numbers == [number, 6, 1]


@pytest.mark.parametrize("kind", FORGET)
def test_a_number_below_1_says_nothing_of_the_next(tmp_path, kind):
    """One a hand wrote, with SQLite's own CHECKs off."""
    catalog, keep = KEPT[kind]
    path = tmp_path / "catalog.sqlite"
    keep(path, "a", 1)
    with closing(sqlite3.connect(path)) as con, con:
        con.execute("PRAGMA ignore_check_constraints = ON")
        for forget in FORGET[kind].values():
            con.execute(forget.replace("= 1 ", "= -4 ").replace("rev > 1", "rev > 0"))
    with catalog(path) as found:
        assert found.next_rev("a") == 1

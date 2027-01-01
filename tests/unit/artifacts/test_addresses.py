"""The address of a page that is kept (`toft.artifacts.addresses`): what it is of, and that it holds
nothing that somebody typed."""

from __future__ import annotations

from urllib.parse import quote

import pytest

from toft.artifacts.addresses import FILTERS, THINGS, Names
from toft.artifacts.catalog import ArtifactCatalog
from toft.core.ids import new_id
from toft.session import Session

from .conftest import MARKER, catalog_bytes, err, ok, reg
from .lists import document, kept, menu, recent, s_catalog, views, visit

# -- the page of one thing -------------------------------------------------------------------------

ODD = "Rück (1) + 100% of a?b=c&d#e"
# by its address: the types of artifact that it is of, and how the address has one: by its id, or
# by its name, in which `{}` is what the address has
OF: dict[str, tuple[tuple[str, ...], str | None]] = {
    "artifacts": (("note", "query"), None),
    "design": (("document",), None),
    "documents": (("document",), None),
    "initiatives": (("initiative",), None),
    "lakes": (("lake_table",), "{}"),
    "library": (("library_file",), None),
    "pipelines": (("pipeline",), "{}"),
    "presets": (("preset",), "{}"),
    "projects": (("project",), "{}"),
    "queries": (("query",), "{}"),
    "runtimes": (("runtime",), "{}"),
    "schedule": (("schedule_entry",), None),
    "storage/scopes": (("scope", "lake", "project"), "{}"),
    "tasks": (("task",), None),
    "templates": (("template",), "{} template"),
    "vault": (("profile",), "{}"),
}
NO_ARTIFACT = {"commands", "daily", "review", "runs", "tenants"}


def made(s: Session, name: str, type_: str) -> str:
    """An artifact of whatever type there is, as its module makes one."""
    id_ = reg(s, name, type_="note")
    with ArtifactCatalog(s_catalog()) as cat:
        cat.execute("UPDATE artifacts SET type = ? WHERE id = ?", (type_, id_))
    return id_


@pytest.mark.parametrize(("at", "type_"), [(at, t) for at, (types, _) in OF.items() for t in types])
def test_the_page_of_each_kind_of_thing_is_kept_as_its_artifact(s, at, type_):
    named = OF[at][1]
    name = ODD if named is None else named.format(ODD)
    if at != "artifacts":  # which is the page of any: another with that name is not taken for it
        made(s, name, "report")
    id_ = made(s, name, type_)
    page = f"{at}/{id_ if named is None else quote(ODD, safe='')}"
    said = visit(s, page, "what its page says")
    assert (said["id"], said["type"], said["name"]) == (id_, type_, name)
    ok(s.dispatch("artifacts.set_status", id=id_, status="archived"))
    if named is None:  # an id is its alone
        assert visit(s, page)["id"] == id_
    else:  # the name is free for another: it is no page of that one any more
        err(s.dispatch("artifacts.visit", page=page), "PAGE_NOT_FOUND")
        newer = made(s, name, type_)
        assert visit(s, page)["id"] == newer


def test_each_kind_of_page_is_among_these():
    assert set(OF) | NO_ARTIFACT == set(THINGS)
    assert not set(OF) & NO_ARTIFACT


@pytest.mark.parametrize("at", [at for at, (_, named) in OF.items() if at != "artifacts"])
def test_the_page_of_one_kind_is_of_no_other(s, at):
    other = made(s, ODD, "echo")
    for name in (other, quote(ODD, safe="")):
        err(s.dispatch("artifacts.visit", page=f"{at}/{name}"), "PAGE_NOT_FOUND")


# -- the filters of a list -------------------------------------------------------------------------

TYPED = ("select * from cards where iban='DE8937'", "C:/Users/me/private", "hunter2")
EACH = [(at, name) for at, names in FILTERS.items() for name in names]
IDS = [" ".join(one) for one in EACH]


@pytest.mark.parametrize("typed", TYPED)
@pytest.mark.parametrize(("at", "name"), EACH, ids=IDS)
def test_a_filter_with_a_value_that_somebody_typed_is_not_kept_and_its_page_is(s, at, name, typed):
    page = {"page": f"{at}?{name}={quote(typed)}", "title": f"A list: {name} {typed}"}
    assert ok(s.dispatch("artifacts.visit", **page))["page"] == at
    assert ok(s.dispatch("artifacts.views", action="pin", **page))["page"] == at
    both = ok(s.read("artifacts.pages", by_day=True))
    for one in (*both["pins"], *both["recent"]):
        assert (one["page"], one["name"], one["type"]) == (at, "A list", "screen")


@pytest.fixture
def there(s) -> dict[Names, str]:
    """One of each that a filter can name, in the level."""
    ok(s.dispatch("storage.create", scope="work/q3", kind="project"))  # a run of storage's, in main
    doc = document(s, "Plan", kind="Design")
    ok(s.dispatch("artifacts.tag", id=doc, tags=["Area/North"]))
    ok(
        s.dispatch("artifacts.set_status", id=doc, status="archived")
    )  # what is so can be picked too
    return {
        Names.TAG: "area", Names.TYPE: "document", Names.KIND: "design", Names.PROJECT: "work/q3",
        Names.INITIATIVE: made(s, "Billing", "initiative"), Names.ARTIFACT: doc,
        Names.DOCTOR: "storage", Names.MOMENT: "2026-12-01", Names.MODULE: "storage",
        Names.ENVIRONMENT: "-", Names.RUNTIME: "main",
    }  # fmt: skip


@pytest.mark.parametrize(("at", "name"), EACH, ids=IDS)
def test_a_filter_is_kept_with_each_value_that_can_be_picked(s, there, at, name):
    values = [there[one] if isinstance(one, Names) else one for one in FILTERS[at][name]]
    for value in (*values, ",".join(values)):
        assert visit(s, f"{at}?{name}={quote(value, safe='')}")["page"].split("?") == [
            at, f"{name}={quote(value, safe='')}",
        ]  # fmt: skip


def test_of_what_is_picked_the_rest_stays_when_one_was_typed(s, there):
    typed = quote(TYPED[0])
    page = f"runs?status=failed,{typed}&module={typed}&opened_by=cli"
    said = visit(s, page, f"Runs and jobs: Status failed, {TYPED[0]} · Module {TYPED[0]}")
    assert said["page"] == "runs?status=failed&opened_by=cli"
    assert said["name"] == "Runs and jobs: status failed · opened_by cli"


def test_what_was_typed_does_not_come_back_with_what_was_forgotten(s, there):
    """A row that the console keeps for its Undo is held to what a page that is opened is."""
    visit(s, "runs?status=failed", "Runs and jobs: Status failed")
    (row,) = ok(s.read("artifacts.visits"))["visits"]
    views(s, action="forget")
    rows = [row, *({**row, "page": f"runs?status={quote(typed)}"} for typed in TYPED)]
    ok(s.dispatch("artifacts.visit_again", visits=rows))
    assert recent(s, by_day=True) == ["runs?status=failed"]


def test_an_id_is_that_of_a_thing_there_is_and_no_name_is_one(s, there):
    doc, billing = there[Names.ARTIFACT], there[Names.INITIATIVE]
    for page in ("runs?artifact=Plan", f"runs?artifact={new_id()}", f"runs?artifact={doc[:10]}"):
        assert visit(s, page)["page"] == "runs"
    for page in ("tasks?initiative=Billing", f"tasks?initiative={doc}"):
        assert visit(s, page)["page"] == "tasks"
    assert visit(s, f"tasks?initiative={billing}")["page"] == f"tasks?initiative={billing}"


def test_what_only_personal_has_can_be_picked_from_a_tenant(home):
    with Session("personal") as me:
        mine = reg(me, "n", tags=["mine alone"], kind="my kind")
    with Session("acme") as s:
        for page in ("queries?tag=mine%20alone", "knowledge?kind=my%20kind",
                     f"runs?artifact=personal%3A{mine}"):  # fmt: skip
            assert visit(s, page)["page"] == page


# -- how it is written, and where it is not --------------------------------------------------------


@pytest.mark.parametrize(
    "page",
    [
        f"runs?text={MARKER}",
        f"runs?status=failed&where={MARKER}",
        f"runs/{'0' * 26}?{MARKER}=1",
        f"lakes/sales.orders?tab=rows&where={MARKER}",
        f"artifacts?text={MARKER}",
        f"search?text={MARKER}",
        f"schedule?when={MARKER}",
        f"{MARKER}",
        f"runs#{MARKER}",
        f"daily/{MARKER}",
        f"review/{MARKER}",
        f"runs/{MARKER}",
        f"runs?status={'x' * 3000}{MARKER}",
        f"runs?status=a%0A{MARKER}",
        "",
        "documents",
        "tasks/",
    ],
)
def test_an_address_with_what_is_not_kept_is_refused_and_is_in_no_file(s, home, page):
    for call in ("artifacts.visit", "artifacts.views"):
        more = {"action": "pin"} if call == "artifacts.views" else {}
        refused = s.dispatch(call, page=page, title="x", **more)
        assert refused.errors[0].code in ("INVALID_PARAMS", "PAGE_NOT_FOUND"), page
        assert refused.errors[0].hint
        assert MARKER not in str(refused)
    assert menu(s) == {"pins": [], "recent": [], "opened": 0}
    s.close()
    for name in ("artifacts", "runs"):
        assert MARKER.encode() not in catalog_bytes(home, name=name)


def test_a_secret_is_refused_in_a_name_and_in_a_title_and_left_out_of_a_filter(s, home):
    assert visit(s, f"queries?tag=password%3D{MARKER}", f"Q: Tag {MARKER}")["page"] == "queries"
    for given in (
        {"page": "runs", "title": f"password={MARKER}"},
        {"page": f"lakes/password%3D{MARKER}", "title": "x"},
    ):
        err(s.dispatch("artifacts.visit", **given), "SECRET_IN_TEXT")
        refused = s.dispatch("artifacts.views", action="pin", **given)
        err(refused, "SECRET_IN_TEXT")
        assert MARKER not in str(refused)
    s.close()
    for name in ("artifacts", "runs"):
        assert MARKER.encode() not in catalog_bytes(home, name=name)


def test_an_address_is_kept_in_one_way_however_it_is_written(s):
    reg(s, "n", tags=["a b/c"])
    assert visit(s, "queries?tag=a%20b%2Fc", "Q")["page"] == "queries?tag=a%20b%2Fc"
    assert visit(s, "queries?tag=a+b/c", "Q")["page"] == "queries?tag=a%20b%2Fc"
    visit(s, "runs?opened_by=cli&status=failed", "R")
    visit(s, "runs?status=failed&opened_by=cli&runtime=", "R")
    assert recent(s) == ["runs?status=failed&opened_by=cli", "queries?tag=a%20b%2Fc"]


def test_run_history_has_no_address_and_no_title_of_a_page(s, home):
    made(s, "n", "query")
    with ArtifactCatalog(s_catalog()) as cat:  # a tag that no run was given
        cat.execute("UPDATE artifacts SET tags = '[\"whose-tag\"]'")
    views(s, action="pin", page="queries?tag=whose-tag", title="whose title")
    visit(s, "queries?tag=whose-tag", "whose title")
    rows = kept(s)
    views(s, action="forget")
    ok(s.dispatch("artifacts.visit_again", visits=rows))
    s.close()
    history = catalog_bytes(home, name="runs")
    assert not [word for word in (b"whose-tag", b"whose title") if word in history]


@pytest.mark.parametrize("page", ["commands/hunter2", "storage/scopes/hunter2", "queries/hunter2",
                                  "lakes/hunter.two", "lakes/personal:a.b"])  # fmt: skip
def test_what_its_module_does_not_know_is_not_kept_whatever_its_page_calls_itself(s, page):
    err(s.dispatch("artifacts.visit", page=page, title="A page"), "PAGE_NOT_FOUND")
    err(s.dispatch("artifacts.views", action="pin", page=page, title="A page"), "PAGE_NOT_FOUND")

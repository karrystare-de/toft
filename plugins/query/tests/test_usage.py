"""How each saved query is used: what it runs on, its last run and how that went, how often it ran
lately, whether it is pinned, and who uses it. `query.list` says all but the last of each query,
`query.show` and the page's `query.overview` all of it. What a pipeline runs of one is in the
pipeline plugin's tests."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import pytest

import toft_docs
import toft_work
from toft.core import ages
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.dispatch import Handler, ModuleSpec, Outcome, Request
from toft.session import JUPYTERLAB_NOTEBOOK, Session
from toft.testing import add_profile, clock_at, inline_session

from .conftest import MODULES, ok, refused, save

ALL = (*MODULES, toft_docs.MODULE, toft_work.MODULE)
USED = ("profile", "environment", "pinned", "runs_30d", "runs", "used_by")


@pytest.fixture
def s() -> Iterator[Session]:
    with inline_session(modules=ALL) as session:
        yield session


@dataclass(frozen=True, kw_only=True)
class WriteParams(Params):
    path: str


def fetch(s: Session, name: str = "orders", **params: Any) -> Any:
    given = {"profile": "local", "binds": {"region": "EU"}, **params}
    return s.dispatch("query.fetch_all", name=name, **given)


def listed(s: Session, name: str = "orders", **params: Any) -> dict[str, Any]:
    (line,) = (q for q in ok(s.read("query.list", **params))["queries"] if q["name"] == name)
    return dict(line)


def shown(s: Session, name: str = "orders") -> dict[str, Any]:
    return dict(ok(s.read("query.show", name=name)))


def users(s: Session, name: str = "orders") -> list[tuple[str, str, str]]:
    return [(one["kind"], one["name"], one["how"]) for one in shown(s, name)["used_by"]]


# -- its runs --------------------------------------------------------------------------------------


def test_a_query_that_never_ran_says_so(s):
    save(s)
    line = listed(s)
    assert line["runs_30d"] == 0 and line["pinned"] is False
    told = {key: value for key, value in line.items() if key.startswith("last_")}
    assert set(told.values()) == {None} and line["runs_on"] is None
    assert (shown(s)["runs"], shown(s)["used_by"]) == ([], [])


def test_the_last_run_says_when_where_and_how_it_went(s, local):
    save(s)
    fetch(s)
    with s.query.fetch_many(
        name="orders", profile="local", binds={"region": "EU"}, size=2
    ) as cursor:
        cursor.fetch_all()
    line, (last, before) = listed(s), shown(s)["runs"]
    assert (line["runs_on"], line["environment"], line["runs_30d"]) == ("local", None, 2)
    assert (line["last_status"], line["last_rows"], line["last_code"]) == ("success", 3, None)
    assert line["last_from"] == last["opened_by"] == "script" and last["opener"] is None
    for key, its in {"started_at": "last_run_at", "seconds": "last_seconds"}.items():
        assert last[key] == line[its] is not None
    assert last["run_id"] == line["last_run"] > before["run_id"] and before["rows"] == 3
    assert "profile" not in last


def test_a_run_that_was_refused_is_its_last_one_with_why(s, local):
    save(s)
    fetch(s)
    assert not fetch(s, profile="nothing").ok
    line = listed(s)
    assert (line["last_status"], line["last_code"]) == ("failed", "PROFILE_NOT_FOUND")
    assert (line["last_rows"], line["runs_30d"]) == (None, 2)
    # where it runs is what its page was given last, or else what its last run was
    assert (line["runs_on"], line["environment"]) == ("nothing", None)
    add_profile(s, "live", "sqlite", settings={"path": "live.db"}, environment="production")
    ok(s.dispatch("query.remember", of=line["id"], profile="live"))
    assert (listed(s)["runs_on"], listed(s)["environment"]) == ("live", "production")


def test_a_run_of_another_query_that_had_the_name_is_none_of_its(s, local):
    """A refused run keeps the name alone, which was another query's then."""
    first = save(s)["id"]
    assert not fetch(s, profile="nothing").ok
    ok(s.dispatch("artifacts.set_status", id=first, status="archived"))
    save(s)
    assert (listed(s)["runs_30d"], listed(s)["last_run"]) == (0, None)
    assert not fetch(s, profile="nothing").ok
    assert listed(s)["runs_30d"] == 1


def test_the_runs_stay_with_the_query_that_is_renamed(s, local):
    save(s)
    fetch(s)
    ok(s.dispatch("query.rename", name="orders", to="late"))
    save(s)
    assert listed(s, "late")["runs_30d"] == 1 and listed(s)["runs_30d"] == 0


def test_only_the_last_30_days_are_counted_and_only_the_last_five_runs_are_told(s, local):
    save(s)
    fetch(s)
    with clock_at(ages.now() + timedelta(days=31)):
        assert (listed(s)["runs_30d"], listed(s)["last_status"]) == (0, "success")
    for _ in range(5):
        fetch(s)
    told = shown(s)
    assert told["runs_30d"] == 6 and len(told["runs"]) == 5
    assert [run["run_id"] for run in told["runs"]] == sorted(
        (run["run_id"] for run in told["runs"]), reverse=True
    )


def test_a_query_over_the_lakes_runs_on_no_profile(s, local):
    save(s, "lakes", "SELECT 1 AS n", engine="lakes")
    refused(fetch(s, "lakes", binds={}), "ENGINE_MISMATCH")
    line = listed(s, "lakes")
    assert (line["engine"], line["runs_on"], line["environment"]) == ("lakes", "the lakes", None)


def test_a_clean_up_of_run_history_leaves_the_five_runs_that_are_shown(s, local):
    save(s), save(s, "other")
    for name in ("orders", "other"):
        for _ in range(7):
            fetch(s, name)
    was = {name: shown(s, name)["runs"] for name in ("orders", "other")}
    with clock_at(ages.now() + timedelta(days=200)):
        removed = ok(s.dispatch("runs.gc"))["removed"]
        assert removed >= 4
        assert {name: shown(s, name)["runs"] for name in was} == was
        assert len(was["orders"]) == 5 and listed(s)["runs_30d"] == 0


# -- pinned, and who uses it -----------------------------------------------------------------------


def test_a_pinned_query_says_so(s):
    made = save(s)
    save(s, "other")
    ok(s.dispatch("artifacts.views", action="pin", id=made["id"]))
    assert listed(s)["pinned"] is shown(s)["pinned"] is True
    assert listed(s, "other")["pinned"] is False


def test_personal_s_query_can_be_pinned_in_the_tenant(s):
    with inline_session("personal", modules=ALL) as personal:
        made = save(personal)
        save(personal, "other")
        ok(s.dispatch("artifacts.views", action="pin", id=f"personal:{made['id']}"))
        assert listed(personal)["pinned"] is False  # each level has its own pins
    name = "personal:orders"
    assert listed(s, name)["pinned"] is shown(s, name)["pinned"] is True
    assert listed(s, "personal:other")["pinned"] is False
    every = ok(s.read("query.overview"))["queries"]
    assert [one["pinned"] for one in every] == [True, False]
    assert {listed(s, name)[key] for key in ("runs_on", "runs_30d", "last_run")} == {None}


def test_who_uses_it_is_told_by_kind_name_and_id(s, local):
    made = save(s)
    save(s, "other")
    ok(s.dispatch(
        "runs.preset_save", name="each-morning", operation="query.fetch_all",
        params={"name": "orders", "profile": "local", "max_rows": 9},
    ))  # fmt: skip
    doc = ok(s.dispatch("docs.new", title="Returns", text="see [[query:orders]]"))["id"]
    task = ok(s.dispatch("work.create", title="Ask why", due="2027-03-01"))["id"]
    done = ok(s.dispatch("work.create", title="Ask who"))["id"]
    for source in (task, done):
        ok(s.dispatch("artifacts.link", source=source, type="related_to", target=made["id"]))
    ok(s.dispatch("work.set_status", tasks=[done], status="done"))
    used = {one["kind"]: one for one in shown(s)["used_by"]}
    assert sorted(used) == ["document", "preset", "task"] and len(shown(s)["used_by"]) == 3
    assert used["document"] == {
        "kind": "document", "name": "Returns", "how": "mentions it", "id": doc,
    }  # fmt: skip
    assert used["preset"]["name"] == "each-morning" and used["preset"]["how"] == "runs it"
    assert used["preset"]["id"]
    assert used["task"] == {
        "kind": "task", "name": "Ask why", "how": "related to it", "status": "open",
        "due": "2027-03-01", "id": task,
    }  # fmt: skip
    assert users(s, "other") == []
    ok(s.dispatch("artifacts.set_status", id=used["preset"]["id"], status="archived"))
    assert "preset" not in {kind for kind, *_ in users(s)}


def test_a_notebook_that_ran_it_uses_it(s, local, monkeypatch):
    save(s)
    with monkeypatch.context() as patch:
        patch.setenv(JUPYTERLAB_NOTEBOOK, "D:/work/late.ipynb")
        with inline_session(modules=ALL) as notebook:
            fetch(notebook), fetch(notebook)
    fetch(s)
    assert users(s) == [("notebook", "late.ipynb", "ran it 2 times")]
    (run, *_) = [run for run in shown(s)["runs"] if run["opened_by"] == "notebook"]
    assert run["opener"] == "late.ipynb"


def test_a_notebook_whose_run_was_refused_is_told_beside_the_one_that_got_rows(
    s, local, monkeypatch
):
    """History knows the one by the query's name alone, and the other by its id."""
    save(s)
    for notebook, binds in (("rows", {"region": "EU"}), ("refused", {}), ("rows", {})):
        with monkeypatch.context() as patch:
            patch.setenv(JUPYTERLAB_NOTEBOOK, f"D:/work/{notebook}.ipynb")
            with inline_session(modules=ALL) as at:
                at.dispatch("query.fetch_one", name="orders", profile="local", binds=binds)
    assert sorted(users(s)) == [
        ("notebook", "refused.ipynb", "ran it once"),
        ("notebook", "rows.ipynb", "ran it 2 times"),
    ]


class Write(Handler):
    """Write a notebook into the tenant's folder, as another module does."""

    name = "maker.write"
    module = "maker"
    safety_tier = "S1"
    params_cls = WriteParams

    def on_handle(self, request: Request[WriteParams]) -> Outcome:
        made = self.context.dispatch("notebook.write", path=request.params.path, cells=[])
        return Outcome(report=dict(made.report))


def test_a_notebook_is_told_by_where_it_is_and_not_by_its_file_s_name_alone(s, local, monkeypatch):
    save(s)
    maker = ModuleSpec("maker", ModuleConfig, (Write,))
    with inline_session(modules=(*ALL, maker)) as made:
        paths = {
            name: made.dispatch("maker.write", path=name).raise_for_error().report["path"]
            for name in ("q3/orders.ipynb", "q4/orders.ipynb", "late.ipynb")
        }
    ids = {
        one["name"]: one["id"] for one in ok(s.read("artifacts.find", type="notebook"))["artifacts"]
    }
    for path in (paths["q3/orders.ipynb"], paths["q4/orders.ipynb"], "D:/elsewhere/p/late.ipynb",
                 paths["q3/orders.ipynb"]):  # fmt: skip
        with monkeypatch.context() as patch:
            patch.setenv(JUPYTERLAB_NOTEBOOK, path)
            with inline_session(modules=ALL) as notebook:
                fetch(notebook)
    told = [(one["name"], one["id"], one["times"]) for one in shown(s)["used_by"]]
    assert sorted(told, key=str) == [
        ("late.ipynb", None, 1),  # not toft's own of that name
        ("q3/orders.ipynb", ids["q3/orders.ipynb"], 2),
        ("q4/orders.ipynb", ids["q4/orders.ipynb"], 1),
    ]
    assert "elsewhere" not in str(shown(s))


def test_what_links_to_it_is_told_once_and_neither_what_was_archived_nor_another_query(s, local):
    made, other = save(s), save(s, "other")
    kept, gone = (ok(s.dispatch("docs.new", title=title))["id"] for title in ("Kept", "Gone"))
    preset = ok(s.dispatch("runs.preset_save", name="each", operation="query.fetch_all",
                           params={"name": "orders", "profile": "local"}))  # fmt: skip
    for source in (kept, gone, other["id"], preset["id"]):
        for type_ in ("related_to", "mentions"):
            ok(s.dispatch("artifacts.link", source=source, type=type_, target=made["id"]))
    ok(s.dispatch("docs.archive", doc=gone))
    told = [(one["kind"], one["name"]) for one in shown(s)["used_by"]]
    assert sorted(told) == [("document", "Kept"), ("preset", "each")]


# -- the levels, and what is asked for less --------------------------------------------------------


def test_a_tenant_can_tell_nothing_of_one_of_personal_s(s, local):
    with inline_session("personal", modules=ALL) as personal:
        save(personal)
        add_profile(personal, "local", "sqlite", settings={"path": "nowhere.db"})
        fetch(personal)
        assert listed(personal)["runs_30d"] == 1
    save(s, "own")
    told = {**listed(s, "personal:orders")}
    assert {told[key] for key in ("runs_30d", "last_status", "runs_on")} == {None}
    its = {key: shown(s, "personal:orders")[key] for key in USED}
    assert its == dict.fromkeys(USED) | {"pinned": False, "used_by": []}


def test_who_links_to_one_of_personal_s_in_the_tenant_uses_it(s):
    """It runs in personal alone; what the tenant wrote of it is there all the same."""
    with inline_session("personal", modules=ALL) as personal:
        made = save(personal)
        theirs = ok(personal.dispatch("docs.new", title="Theirs", text="[[query:orders]]"))["id"]
        ask = ok(personal.dispatch("work.create", title="Ask them"))["id"]
        ok(personal.dispatch("artifacts.link", source=ask, type="related_to", target=made["id"]))
        assert len(shown(personal)["used_by"]) == 2
    id_ = f"personal:{made['id']}"
    doc = ok(s.dispatch("docs.new", title="Ours"))["id"]
    task = ok(s.dispatch("work.create", title="Ask us", due="2027-03-01"))["id"]
    for source in (doc, task):
        ok(s.dispatch("artifacts.link", source=source, type="related_to", target=id_))
    used = {one["id"]: one for one in shown(s, "personal:orders")["used_by"]}
    related = ok(s.read("artifacts.related", id=id_))["links"]
    assert used.keys() == {link["id"] for link in related if link["direction"] == "<-"}
    assert {doc, task} <= used.keys() <= {doc, task, f"personal:{theirs}", f"personal:{ask}"}
    assert (used[task]["status"], used[task]["due"]) == ("open", "2027-03-01")
    every = {one["name"]: one for one in ok(s.read("query.overview"))["queries"]}
    assert every["personal:orders"]["used_by"] == shown(s, "personal:orders")["used_by"]


def test_a_brief_answer_asks_no_other_module(s, local, monkeypatch):
    save(s)
    fetch(s)
    brief = listed(s, brief=True)
    assert list(brief) == ["name", "engine", "rev", "description", "tags", "updated", "id"]
    one = ok(s.read("query.show", name="orders", brief=True))
    assert "values" not in one and not {*USED} & set(one)


def test_what_another_module_can_t_tell_is_a_warning_and_never_none(s, local, monkeypatch):
    from toft.runs.ran import Ran

    save(s)

    def fails(self, *_: Any) -> Any:
        raise OSError("the disk")

    monkeypatch.setattr(Ran, "on_handle", fails)
    result = s.read("query.list")
    assert result.ok and [q["name"] for q in result.report["queries"]] == ["orders"]
    assert any("How the queries ran is not known" in w.message for w in result.warnings)

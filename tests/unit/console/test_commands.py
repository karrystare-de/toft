"""Every operation as a form (ticket 47, criterion 3): which ones a page offers, the fields they
have, what keeps a call from starting, and a call that is started: once, in a session of its
own, with its run and its answer to ask for."""

from __future__ import annotations

import gc
import json
import re
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from types import FunctionType, ModuleType, TracebackType
from typing import Any

import pytest

from toft.cli.flags import flag
from toft.console import starts
from toft.console.screens import commands
from toft.console.screens.fields import choices_of, error_said, kind_of
from toft.console.server import Limits
from toft.contracts import Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import MAX_NESTING, cli_value, describe, problems_in
from toft.core.tenant import toft_home
from toft.dispatch import OperationInfo
from toft.session import Session, operations
from toft.testing import MemorySecrets, make_tenants
from toft.vault.configs import VaultConfig

from ..conftest import opens
from .conftest import (
    START_S,
    Browser,
    FakeSession,
    Setup,
    failed,
    kept_under,
    over_own_sessions,
    result,
)

ACME = "/api/levels/acme/"
MARKER = "Zq7-plum-orchard-9931"
LISTED = [
    o for o in operations()
    if not (o.hidden or o.child_only) and o.needs_tenant and commands.why_not(o) is None
]  # fmt: skip
OFFERED = [o for o in LISTED if opens(o.handler)]


# what a form does not say: how a command line or code gives a value
NO_FORM = re.compile(r"--|`|\bflag|Pass |Set |parameter|\bstr\b|Mapping|tuple")


def until[T](find: Callable[[], T | None], stands: Callable[[], object] = str) -> T:
    """What `find` finds, asked again until it does; where it `stands` when it never did."""
    by = time.monotonic() + START_S
    while (found := find()) is None:
        assert time.monotonic() < by, f"it did not come: {stands()}"
        time.sleep(0.02)
    return found


def begin(
    browser: Browser, operation: str, once: str = "k1", confirmed: Any = None, /, **params: Any
):
    body = {"params": params, "once": once, "confirmed": confirmed}
    return browser.post(f"{ACME}commands/{operation}/start", body)


def ended(browser: Browser, started_id: str) -> dict[str, Any]:
    """The answer of a started call, once it has ended."""

    def ask() -> dict[str, Any] | None:
        said = browser.get(f"{ACME}started/{started_id}").json()
        assert "error" not in said, said
        return said if said["ended"] else None

    return until(ask)


def ran(up: Setup, operation: str) -> list[dict[str, Any]]:
    return [params for _, name, params in up.calls if name == operation]


# -- which operations -----------------------------------------------------------------------------


def test_a_page_offers_each_operation_a_person_may_run_but_those_that_give_rows(start):
    listed = start().browser.get(f"{ACME}commands").json()["operations"]
    assert [o["name"] for o in listed] == sorted(o.name for o in LISTED)
    by_name = {o["name"]: o for o in listed}
    assert by_name["db.download"]["in"] == "runtime"
    assert by_name["pipeline.run"]["in"] == "either"  # main, or a job: its document says which
    assert "archived" not in by_name["storage.gc"]["help"] and by_name["storage.gc"]["tier"] == "S1"
    for left_out in ("db.fetch_all", "files.fetch_many", "dataset.write", "storage.entries",
                     "docs.edit", "vault.secret", "sessions.open", "tenant.create"):  # fmt: skip
        assert left_out not in by_name


@pytest.mark.parametrize(
    ("operation", "code", "says"),
    [
        ("db.fetch_all", "OPERATION_NOT_OFFERED", "s.db.fetch_all(...)"),
        ("db.fetch_many", "OPERATION_NOT_OFFERED", "toft db fetch_many"),
        ("dataset.write", "OPERATION_NOT_OFFERED", "s.dataset.write('sales.orders', value="),
        ("storage.write_file", "OPERATION_NOT_OFFERED", "toft storage copy_in"),
        ("docs.edit", "OPERATION_NOT_OFFERED", "Run it in a terminal: toft docs edit"),
        ("artifacts.fnd", "UNKNOWN_OPERATION", "artifacts.find"),
        ("vault.secret", "UNKNOWN_OPERATION", "toft --help"),
        ("artifacts.register", "UNKNOWN_OPERATION", "toft --help"),
        ("sessions.cancel_job", "UNKNOWN_OPERATION", "toft --help"),
        ("tenant.archive", "UNKNOWN_OPERATION", "toft --help"),
    ],
)
def test_one_a_page_does_not_offer_is_refused_by_the_server_too(start, operation, code, says):
    up = start()
    replies = [
        up.browser.get(f"{ACME}commands/{operation}"),
        up.browser.get(f"{ACME}commands/{operation}/names?field=id"),
        begin(up.browser, operation),
    ]
    for reply in replies:
        assert reply.error["code"] == code and says in reply.error["hint"]
    assert up.calls == []


def test_the_list_reads_no_form(start, monkeypatch):
    """A kit's params are in its script, and there are 183: only the one that is opened loads."""

    def refuse(info: OperationInfo) -> Any:
        raise AssertionError(f"the params of {info.name} were read")

    monkeypatch.setattr(OperationInfo, "params_cls", property(refuse))
    names = {o["name"] for o in start().browser.get(f"{ACME}commands").json()["operations"]}
    assert "toolkit.csvdoctor" in names


def test_a_kit_that_is_not_ready_says_so_where_its_form_would_be(start):
    up = start()
    for info in (o for o in LISTED if o not in OFFERED):
        for reply in (
            up.browser.get(f"{ACME}commands/{info.name}"),
            begin(up.browser, info.name),
        ):
            assert reply.error["code"] == "KIT_NOT_READY"
            assert reply.error["hint"].startswith("Run it standalone: uv run ")
    assert up.calls == []


# -- its form -------------------------------------------------------------------------------------


@pytest.mark.parametrize("info", OFFERED, ids=lambda o: o.name)
def test_a_form_has_the_fields_and_defaults_the_cli_has(start, info: OperationInfo):
    form = start().browser.get(f"{ACME}commands/{info.name}").json()
    assert (form["name"], form["help"], form["tier"]) == (info.name, info.help, info.safety_tier)
    fields = describe(info.params_cls)
    assert [f["name"] for f in form["fields"]] == [f.name for f in fields]
    for shown, f in zip(form["fields"], fields, strict=True):
        assert shown["kind"] in ("text", "choice", "flag", "list", "pairs")
        assert (shown["required"], shown["secret"], shown["help"]) == (f.required, f.secret, f.help)
        assert shown["asked"] or not (f.required or f.ask)
        assert shown["flag"] == flag(f)  # `--kind`, or `SCOPE` for a positional one
        # giving a default is giving nothing: it is read as the default itself
        if shown["default"] is not None and shown["kind"] in ("text", "choice"):
            assert cli_value(shown["default"], f.type) == f.default


def test_a_form_says_how_the_command_line_takes_its_positional_params(start):
    def usage(operation: str) -> str:
        return start().browser.get(f"{ACME}commands/{operation}").json()["usage"]

    assert usage("storage.show") == "toft storage show SCOPE"
    assert usage("artifacts.link") == "toft artifacts link SOURCE TYPE TARGET"
    assert usage("storage.command") == "toft storage command SCOPE [-- ARGS ...]"
    assert usage("storage.trash") == "toft storage trash SCOPE [PATH]"
    assert usage("storage.gc") == "toft storage gc"


def test_a_field_is_typed_as_it_is_read(start):
    def fields(operation: str) -> dict[str, dict[str, Any]]:
        form = start().browser.get(f"{ACME}commands/{operation}").json()
        return {f["name"]: f for f in form["fields"]}

    find = fields("artifacts.find")
    assert find["limit"]["kind"] == "text" and find["limit"]["default"] == "100"
    assert find["exact"]["kind"] == "flag" and find["exact"]["default"] == "no"
    assert find["unsorted"]["kind"] == "choice" and find["unsorted"]["choices"] == ["yes", "no"]
    assert find["tags"]["kind"] == "list" and find["type"]["names"]
    assert "researching" in find["stage"]["choices"] and find["stage"]["default"] is None
    download = fields("db.download")
    assert download["binds"]["kind"] == "pairs" and download["csv"]["kind"] == "text"
    assert download["to_name"]["asked"] and not download["to_name"]["required"]
    add = fields("vault.add")
    assert add["secret"]["secret"] and add["secret"]["asked"]
    assert fields("vault.export")["passphrase"]["confirm"]
    run = fields("storage.run")
    assert run["task"]["names"] and run["task"]["names_need"] == ["scope"]


def test_a_field_says_which_flags_stand_in_for_it(start):
    """While one is on, a form puts the field away, as a terminal does not ask for it. A dry run is
    none of them here: it has a button, and tries a passphrase that is typed."""

    def stood_in(operation: str) -> dict[str, list[str]]:
        form = start().browser.get(f"{ACME}commands/{operation}").json()
        return {f["name"]: f["stood_in_by"] for f in form["fields"] if f["stood_in_by"]}

    assert stood_in("backup.restore") == {"passphrase": ["without_secrets"]}
    assert stood_in("backup.create") == {}
    assert stood_in("inbox.capture") == {}  # a file does, which is no flag: both are shown


def test_a_field_offers_the_names_the_shell_completes(real):
    with Session("acme") as s:
        for scope in ("raw/orders", "raw/stock", "ledger"):
            s.dispatch("storage.create", scope=scope, kind="folder").raise_for_error()
        before = len(s.dispatch("runs.list", limit=100).report["runs"])

        def names(operation: str, **query: str) -> list[str]:
            text = "&".join(f"{k}={v}" for k, v in query.items())
            return real.get(f"{ACME}commands/{operation}/names?{text}").json()["names"]

        assert names("storage.trash", field="scope", typed="ra") == ["raw/orders", "raw/stock"]
        assert names("storage.trash", field="scope", typed="ORDER") == ["raw/orders"]
        starts_first = ["raw/orders", "raw/stock", "ledger"]
        assert names("storage.trash", field="scope", typed="r") == starts_first
        assert names("storage.trash", field="scope", typed="ord%C3%A9rs+ra") == ["raw/orders"]
        assert names("artifacts.tag", field="id", typed="edg") == ["ledger"]
        assert names("artifacts.tag", field="id") == ["ledger", "raw/stock", "raw/orders"]
        assert "artifacts.find" in names("runtimes.explain", field="operation", typed="artifacts.")
        assert names("storage.run", field="task") == []  # a project's tasks need the project
        assert len(s.dispatch("runs.list", limit=100).report["runs"]) == before
    no_field = real.get(f"{ACME}commands/vault.add/names?field=secret")
    assert no_field.error["code"] == "INVALID_REQUEST"


# -- what keeps it from starting -------------------------------------------------------------------


def test_each_wrong_or_missing_value_is_said_on_its_field_and_nothing_runs(start, capsys):
    up = start()
    said = begin(up.browser, "artifacts.find", limit="many", stage="buildng").json()
    assert said["started"] is None
    problems = {p["field"]: p for p in said["problems"]}
    assert problems.keys() == {"limit", "stage"}
    assert problems["limit"] == {
        "field": "limit", "message": "This is not a whole number",
        "hint": "Type a whole number, such as 100.",
    }  # fmt: skip
    assert "building" in problems["stage"]["hint"]
    missing = begin(up.browser, "artifacts.link", source="a").json()["problems"]
    assert {p["field"]: p["message"] for p in missing} == dict.fromkeys(
        ("type", "target"), "This is required"
    )
    assert up.calls == [] and [s.level for s in up.opened] == ["acme"]


def test_a_param_the_form_does_not_have_is_an_older_pages(start):
    up = start()
    reply = begin(up.browser, "artifacts.find", sise="1")
    assert reply.error["code"] == "INVALID_REQUEST" and "Reload" in reply.error["hint"]
    assert up.calls == []


@pytest.mark.parametrize("value", [7, None, {"a": 1}, ["a", 1], [["a"]]])
def test_what_no_form_can_hold_is_refused(start, value):
    up = start()
    reply = begin(up.browser, "artifacts.find", tags=value)
    assert reply.error["code"] == "INVALID_REQUEST" and up.calls == []


@pytest.mark.parametrize("info", OFFERED, ids=lambda o: o.name)
def test_a_form_never_speaks_of_flags_or_of_code(start, info: OperationInfo):
    """What is wrong with a value is said in a form's words, whatever the field takes."""
    up = start()
    fields = describe(info.params_cls)
    deep = "[" * (MAX_NESTING + 1) + "]" * (MAX_NESTING + 1)
    bad = [f.name for f in fields if not f.required]
    said = []
    for value in ("{", "\x00?", deep, True, ["a=b", "c"]):
        given = dict.fromkeys(bad, value)
        reply = begin(up.browser, info.name, **given).json()
        # what an operation checks of its own (a package's name) is said in its own words
        assert "problems" in reply or reply["error"]["code"] == "INVALID_PARAMS", reply
        said += reply.get("problems", [])
    assert {f.name for f in fields if f.required} <= {p["field"] for p in said}
    for problem in said:
        words = f"{problem['message']}. {problem['hint']}"
        assert not NO_FORM.search(words), words
        assert problem["message"] and problem["hint"].endswith(".")


@pytest.mark.parametrize("info", OFFERED, ids=lambda o: o.name)
def test_a_field_offers_every_value_its_param_takes(info: OperationInfo):
    """One to pick from has a param that takes nothing else, and each of its values is one; any
    other is typed."""
    for f in describe(info.params_cls):

        def wrong(typed: Any, name: str = f.name) -> bool:
            problems = problems_in(info.params_cls, {name: typed}, from_cli=True)
            return any(p.field == name for p in problems)

        kind, choices = kind_of(f), choices_of(f)
        if kind == "flag":
            choices = ["yes", "no"]
        assert not [each for each in choices if wrong(each)], f.name
        if kind in ("flag", "choice"):
            assert wrong("some other text"), f"{f.name} takes more than its {kind} offers"


@pytest.mark.parametrize(
    ("typed", "kept"),
    [
        ({"data": ["hello"]}, "hello"),
        ({"data": ["yes"]}, "yes"),
        ({"data": ["007"]}, "007"),
        ({"data": ["a", "b"]}, ["a", "b"]),
        ({"data": ['{"704": "VND"}'], "json_value": "yes"}, {"704": "VND"}),
        ({"data": ["12"], "json_value": "yes"}, 12),
    ],
)
def test_a_value_of_any_json_is_typed_and_read_as_the_command_line_reads_it(typed, kept):
    make_tenants("acme")
    with over_own_sessions() as browser:
        form = browser.get(f"{ACME}commands/lookups.set").json()
        (field,) = (f for f in form["fields"] if f["name"] == "data")
        assert field["kind"] == "list" and field["choices"] == []
        asks = begin(browser, "lookups.set", name="greeting", **typed).json()["asks"]
        said = begin(browser, "lookups.set", "k1", asks, name="greeting", **typed).json()
        assert ended(browser, said["started"])["status"] == "success"
    with Session("acme") as s:
        assert s.dispatch("lookups.get", name="greeting").report["value"] == kept


def test_a_value_is_read_as_the_command_lines_words(start):
    up = start()
    said = begin(
        up.browser, "artifacts.find", limit="5", exact="yes", name="x", tags=["a", "b/c"]
    ).json()
    assert said["problems"] == [] and ended(up.browser, said["started"])["status"] == "success"
    (given,) = ran(up, "artifacts.find")
    assert given == {"limit": "5", "exact": "yes", "name": "x", "tags": ["a", "b/c"]}


@pytest.mark.parametrize(
    ("operation", "typed", "read"),
    [
        ("storage.mark", {"purpose": "''", "classification": "''"},
         {"purpose": "", "classification": ""}),
        ("vault.edit", {"tag": '""'}, {"tag": ""}),
        ("vault.edit", {"tag": "it's ''"}, {"tag": "it's ''"}),
        ("vault.edit", {"settings": ["host=''", "user=a''"]},
         {"settings": ["host=", "user=a''"]}),
        ("vault.edit", {"secret": "''"}, {"secret": "''"}),  # a secret is what was typed
        ("artifacts.tag", {"tags": ["''", "a"]}, {"tags": ["", "a"]}),
        # an example with a shell's quotes around it, as help and READMEs show one
        ("vault.edit", {"settings": ["'{\"host\": \"db1\"}'"]}, {"settings": ['{"host": "db1"}']}),
        ("vault.edit", {"settings": ['"{\\"host\\": \\"db1\\"}"']},
         {"settings": ['{"host": "db1"}']}),
        ("artifacts.tag", {"tags": ["'[\"a\", \"b\"]'"]}, {"tags": ['["a", "b"]']}),
        ("db.download", {"csv": "'{\"delimiter\": \";\"}'"}, {"csv": '{"delimiter": ";"}'}),
        ("storage.mark", {"purpose": "'[a]'"}, {"purpose": "'[a]'"}),  # a text takes no JSON
    ],
)  # fmt: skip
def test_what_is_typed_is_read_as_the_shell_reads_it(start, operation, typed, read):
    """Two quote marks are an empty text, and quotes around JSON are the shell's."""
    up = start()
    info = next(o for o in operations() if o.name == operation)
    needed = {f.name: "x" for f in describe(info.params_cls) if f.required} | typed
    said = begin(up.browser, operation, "k1", None, **needed).json()
    said = begin(up.browser, operation, "k1", said["asks"], **needed).json()
    assert said["problems"] == [], said
    ended(up.browser, said["started"])
    (given,) = ran(up, operation)
    assert {name: given[name] for name in typed} == read


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"params": {}},
        {"params": [], "once": "k"},
        {"params": {}, "once": ""},
        {"params": {}, "once": 7},
        {"params": {}, "once": "k" * 65},
    ],
)
def test_a_start_without_its_params_and_its_key_is_refused(start, body):
    up = start()
    reply = up.browser.post(f"{ACME}commands/artifacts.types/start", body)
    assert reply.error["code"] == "INVALID_REQUEST" and up.calls == []


@pytest.mark.parametrize(
    ("operation", "does"),
    [
        ("runs.list", "reads"),
        ("storage.open", "keeps"),  # S0: it starts VS Code
        ("artifacts.views", "changes"),  # S0
        ("artifacts.doctor", "changes"),
        ("storage.create", "changes"),
        ("notebook.stop", "loses"),  # S0, and the kernels' memory is gone
        ("dataset.annotate", "loses"),
        ("storage.command", "loses"),
    ],
)
def test_a_form_says_what_the_operation_does_not_its_tier(start, operation, does):
    assert start().browser.get(f"{ACME}commands/{operation}").json()["does"] == does


@pytest.mark.parametrize(
    ("operation", "params", "says"),
    [
        ("storage.gc", {}, ["deleted for good"]),
        ("files.pack", {"scope": "a", "names": ["b"], "to_scope": "c", "if_exists": "overwrite"},
         ["is replaced"]),
        ("artifacts.views", {"action": "delete", "name": "v"}, ["saved view is deleted"]),
        ("artifacts.views", {"action": "save", "name": "v"}, ["is replaced"]),
        ("dataset.annotate", {"table": "a.b", "note": ""}, ["is replaced"]),
        ("vault.archive", {"name": "erp"}, ["its secret is deleted"]),
    ],
)  # fmt: skip
def test_what_deletes_or_replaces_asks_first_with_what_it_does(start, operation, params, says):
    up = start()
    first = begin(up.browser, operation, **params).json()
    assert first["started"] is None and first["problems"] == []
    assert len(first["asks"]) == len(says)
    for sentence, part in zip(first["asks"], says, strict=True):
        assert part in sentence
    # what was confirmed is what this call does: another sentence, or none, is asked again
    assert begin(up.browser, operation, "k1", ["Something else."], **params).json() == first
    assert begin(up.browser, operation, "k1", True, **params).json() == first
    assert {how for how, *_ in up.calls} <= {"read"}  # a profile's environment
    said = begin(up.browser, operation, "k1", first["asks"], **params).json()
    ended(up.browser, said["started"])
    assert len(ran(up, operation)) == 1


@pytest.mark.parametrize(
    ("operation", "params", "says"),
    [
        ("storage.command", {"scope": "p", "args": ["x"]}, "can't take back"),
        ("runtimes.remove", {"name": "etl"}, "goes to the trash"),
    ],
)
def test_one_of_tier_s2_asks_twice(start, operation, params, says):
    up = start()
    first = begin(up.browser, operation, **params).json()
    assert len(first["asks"]) == 1 and says in first["asks"][0]
    second = begin(up.browser, operation, "k1", first["asks"], **params).json()
    assert second["started"] is None and up.calls == []
    assert second["asks"][0] == first["asks"][0]  # what it does is still in sight
    assert len(second["asks"]) == 2 and "asks twice" in second["asks"][1]
    # a second yes alone is none: the first question comes first
    alone = begin(up.browser, operation, "k1", second["asks"][1:], **params).json()
    assert alone == first and up.calls == []
    said = begin(up.browser, operation, "k1", second["asks"], **params).json()
    ended(up.browser, said["started"])
    assert len(ran(up, operation)) == 1


def test_a_dry_run_and_what_can_be_undone_ask_nothing(start):
    up = start()
    assert begin(up.browser, "storage.gc", "a", dry_run="yes").json()["started"]
    assert begin(up.browser, "runtimes.remove", "c", name="etl", dry_run="yes").json()["started"]
    assert begin(up.browser, "artifacts.tag", "b", id="x", tags=["y"]).json()["started"]


# -- a started call -------------------------------------------------------------------------------


def test_a_double_click_starts_it_once(start):
    up = start()
    together = threading.Barrier(4, timeout=START_S)

    def click() -> str:
        together.wait()
        return begin(up.browser, "storage.create", "k1", scope="raw").json()["started"]

    with ThreadPoolExecutor(4) as pool:
        ids = {f.result() for f in [pool.submit(click) for _ in range(4)]}
    ended(up.browser, ids.pop())
    assert ids == set() and len(ran(up, "storage.create")) == 1
    again = begin(up.browser, "storage.create", "k2", scope="raw").json()["started"]
    ended(up.browser, again)
    assert len(ran(up, "storage.create")) == 2


def test_the_same_key_in_another_level_is_another_call(start):
    up = start()
    body = {"params": {}, "once": "k1"}
    acme = up.browser.post(f"{ACME}commands/artifacts.types/start", body).json()["started"]
    beta = up.browser.post("/api/levels/beta/commands/artifacts.types/start", body)
    assert acme != beta.json()["started"]
    # and no page of another level is told of it
    gone = up.browser.get(f"/api/levels/beta/started/{acme}")
    assert gone.error["code"] == "STARTED_NOT_FOUND" and "Runs and jobs" in gone.error["hint"]


@pytest.fixture
def slow() -> Iterator[tuple[threading.Event, threading.Event, Callable[..., Any]]]:
    """An operation's answer that waits: (it runs, let it end, the answer)."""
    runs, go = threading.Event(), threading.Event()

    def answer(session, **params):
        runs.set()
        assert go.wait(START_S)
        return {"made": "raw"}

    yield runs, go, answer
    go.set()


def test_a_long_call_holds_up_nothing_else_of_its_level(start, slow):
    runs, go, answer = slow
    listed = {"runs": [{"run_id": "R1"}]}
    up = start({"storage.create": answer, "runs.list": listed}, limits=Limits(busy_s=5))
    started = begin(up.browser, "storage.create", scope="raw").json()["started"]
    assert runs.wait(START_S)
    assert up.browser.get(f"{ACME}sessions").status == 200  # while it runs
    said = up.browser.get(f"{ACME}started/{started}").json()
    assert (said["ended"], said["run_id"]) == (False, "R1")
    own = next(s for s in up.opened if ("dispatch", "storage.create", {"scope": "raw"}) in s.calls)
    asked = [p for _, name, p in up.opened[0].calls if name == "runs.list"]
    assert own is not up.opened[0] and asked[-1] == {"session": own.token, "limit": 1}
    go.set()
    assert ended(up.browser, started)["report"] == {"made": "raw"}
    until(lambda: own.closed or None)  # and its session closes


def test_a_call_that_ends_while_its_run_is_looked_up_is_said_in_one_state(start, slow):
    """It said "succeeded" and "is running" at once, as the run is found after a slow read."""
    runs, go, answer = slow
    looks = []

    def found(_, /, **params):
        looks.append(params)
        go.set()  # the call ends meanwhile
        until(lambda: up.console.starts.of("acme", started).ended or None)
        return {"runs": [{"run_id": "R1"}]}

    up = start({"storage.create": answer, "runs.list": found}, limits=Limits(busy_s=5))
    started = begin(up.browser, "storage.create", scope="raw").json()["started"]
    assert runs.wait(START_S)
    said = up.browser.get(f"{ACME}started/{started}").json()
    assert (said["ended"], said["status"], said["run_id"]) == (True, "success", "R1")
    # and its run is found once: another look waits for no read of the level's
    assert up.browser.get(f"{ACME}started/{started}").json() == said
    assert len(looks) == 1


@pytest.fixture
def ends_unseen(start, slow) -> Callable[..., dict[str, Any]]:
    """What a page is told of a call that ends while history is read: that read's answer is
    `first`, from before the call was in it, and each later one's is `then`."""
    runs, go, answer = slow

    def asked(first: Any, then: Any) -> dict[str, Any]:
        def listed(_, /, **params):
            if go.is_set():
                return then
            go.set()
            until(lambda: up.console.starts.of("acme", started).ended or None)
            return first

        up = start({"storage.create": answer, "runs.list": listed}, limits=Limits(busy_s=5))
        started = begin(up.browser, "storage.create", scope="raw").json()["started"]
        assert runs.wait(START_S)
        return up.browser.get(f"{ACME}started/{started}").json()

    return asked


def test_a_call_that_ends_before_history_said_its_run_says_it_all_the_same(ends_unseen):
    """It said that it ended, with no run: a page asks no more then, so it had no way to the run."""
    said = ends_unseen({"runs": []}, {"runs": [{"run_id": "R1"}]})
    assert (said["ended"], said["status"], said["run_id"]) == (True, "success", "R1")


def test_history_that_can_not_be_read_as_a_call_ends_is_said_once(ends_unseen):
    unread = failed("runs.list", "CATALOG_OUTDATED", ErrorCategory.CONFLICT)
    said = ends_unseen(unread, unread)
    assert (said["ended"], said["status"], said["run_id"]) == (True, "success", None)
    assert [w["code"] for w in said["warnings"]] == ["CATALOG_OUTDATED"]


@pytest.mark.parametrize(("screen", "key"), [("lakes", "version"), ("pipelines", "rev")])
def test_a_screens_own_answer_of_a_call_that_ends_meanwhile_is_in_one_state(
    start, slow, monkeypatch, screen, key
):
    """It said that the call runs, with all that it had found."""
    runs, go, answer = slow
    up = start({"storage.create": lambda *a, **given: answer(*a, **given) and {key: 7}})
    started = begin(up.browser, "storage.create", scope="raw").json()["started"]
    assert runs.wait(START_S)
    of, asked = up.console.starts.of, []

    def ends_after_the_first(level: str, started_id: str) -> starts.Started:
        asked.append(started_id)
        if len(asked) > 1:
            go.set()
            until(lambda: of(level, started_id).ended or None)
        return of(level, started_id)

    with monkeypatch.context() as patch:
        patch.setattr(up.console.starts, "of", ends_after_the_first)
        said = up.browser.get(f"{ACME}{screen}/answer/{started}").json()
    assert (said["ended"], said[key]) == (False, None)
    go.set()
    ended(up.browser, started)
    said = up.browser.get(f"{ACME}{screen}/answer/{started}").json()
    assert (said["ended"], said["status"], said[key]) == (True, "success", 7)


def test_the_console_stops_with_a_call_that_runs(start, slow):
    runs, _, answer = slow
    up = start({"storage.create": answer}, limits=Limits(close_s=0.2))
    begin(up.browser, "storage.create", scope="raw")
    assert runs.wait(START_S)
    up.stop()
    assert all(s.closed for s in up.opened)


def test_only_so_many_run_at_once(start, slow, monkeypatch):
    monkeypatch.setattr(starts, "AT_ONCE", 2)
    _, go, answer = slow
    up = start({"storage.create": answer})
    first = [begin(up.browser, "storage.create", k, scope="raw").json()["started"] for k in "ab"]
    refused = begin(up.browser, "storage.create", "c", scope="raw")
    assert refused.error["code"] == "TOO_MANY_STARTED" and refused.status == 500
    go.set()
    for one in first:
        ended(up.browser, one)
    until(lambda: begin(up.browser, "storage.create", "c", scope="raw").json().get("started"))


def test_a_session_that_does_not_open_is_said_and_the_next_start_tries_again(start):
    opened: list[FakeSession] = []

    def open_session(level: str) -> FakeSession:
        if len(opened) == 1:
            opened.append(FakeSession(level, {}))
            raise HandlerError(ErrorCategory.CONFLICT, "TENANT_LOCKED", "held", "Unset it.")
        opened.append(FakeSession(level, {}))
        return opened[-1]

    up = start(open_session=open_session)
    begun = begin(up.browser, "artifacts.types").json()
    said = ended(up.browser, begun["started"])
    assert (said["status"], said["report"], said["run_id"]) == ("failed", {}, None)
    (error,) = said["errors"]
    assert error == {
        "code": "TENANT_LOCKED", "message": "held", "hint": "Unset it.", "field": None
    }  # fmt: skip
    again = begin(up.browser, "artifacts.types", "k2").json()["started"]
    assert ended(up.browser, again)["status"] == "success"


def test_a_call_that_failed_is_kept_as_its_code_and_words_alone(start):
    """An exception keeps the frames it went through, and those the call's params."""

    def broken(session, **params):
        raise RuntimeError(MARKER)

    up = start({"vault.export": broken})
    begun = begin(up.browser, "vault.export", passphrase=MARKER, path="x").json()
    for _ in range(3):
        said = ended(up.browser, begun["started"])
    assert said["errors"][0]["code"] == "INTERNAL_ERROR"
    assert "RuntimeError" in said["errors"][0]["message"] and MARKER not in json.dumps(said)
    kept = up.console.starts.of("acme", begun["started"])
    assert not [o for o in reachable(kept) if isinstance(o, BaseException | TracebackType)]
    assert MARKER not in repr(vars(kept))


def reachable(one: object) -> list[object]:
    """All that `one` keeps in memory, but for modules, classes and functions."""
    found, seen, todo = [], {id(one)}, [one]
    while todo:
        found.append(now := todo.pop())
        for held in gc.get_referents(now):
            if id(held) not in seen and not isinstance(held, ModuleType | type | FunctionType):
                seen.add(id(held))
                todo.append(held)
    return found


def test_a_run_that_history_cannot_say_does_not_hide_how_the_call_went(start):
    unread = failed("runs.list", "CATALOG_OUTDATED", ErrorCategory.CONFLICT)
    up = start({"runs.list": unread, "artifacts.types": {"types": []}})
    said = ended(up.browser, begin(up.browser, "artifacts.types").json()["started"])
    assert (said["status"], said["run_id"]) == ("success", None)
    assert [w["code"] for w in said["warnings"]] == ["CATALOG_OUTDATED"]


@pytest.fixture
def closes() -> Iterator[tuple[threading.Event, Callable[[str], FakeSession], list[FakeSession]]]:
    """Sessions whose closing waits: (let it end, how one is opened, those opened)."""
    go, opened = threading.Event(), []

    class Slow(FakeSession):
        def close(self) -> None:
            assert go.wait(START_S)
            super().close()

    def open_session(level: str) -> FakeSession:
        opened.append(Slow(level, {}) if opened else FakeSession(level, {}))
        return opened[-1]

    yield go, open_session, opened
    go.set()


def test_a_call_counts_until_its_session_is_closed(start, closes, monkeypatch):
    monkeypatch.setattr(starts, "AT_ONCE", 1)
    go, open_session, _ = closes
    up = start(open_session=open_session)
    ended(up.browser, begin(up.browser, "artifacts.types", "a").json()["started"])
    refused = begin(up.browser, "artifacts.types", "b")
    assert refused.error["code"] == "TOO_MANY_STARTED"
    go.set()
    until(lambda: begin(up.browser, "artifacts.types", "b").json().get("started"))


def test_the_console_waits_for_a_session_that_closes(start, closes):
    go, open_session, opened = closes
    up = start(open_session=open_session)
    ended(up.browser, begin(up.browser, "artifacts.types").json()["started"])
    threading.Timer(0.2, go.set).start()
    up.stop()
    assert [s.closed for s in opened] == [True, True]


def test_the_answers_of_the_last_calls_are_kept_and_no_more(start, monkeypatch):
    monkeypatch.setattr(starts, "ENDED_KEPT", 2)
    up = start()
    ids = []
    for key in "abcd":
        ids.append(begin(up.browser, "artifacts.types", key).json()["started"])
        ended(up.browser, ids[-1])
    codes = [
        up.browser.get(f"{ACME}started/{one}").json().get("error", {}).get("code") for one in ids
    ]
    assert codes == ["STARTED_NOT_FOUND", None, None, None]  # the one before the last start's too
    # its key is let go of with it: the same press again would be another call
    assert begin(up.browser, "artifacts.types", "d").json()["started"] == ids[-1]


def test_a_refusal_goes_to_the_field_that_mends_it_by_its_code_alone(start):
    invalid = ErrorCategory.INVALID_INPUT
    up = start({
        "vault.add": failed("vault.add", "SECRET_IN_SETTINGS", invalid, "a setting is a secret"),
        "storage.show": failed("storage.show", "INVALID_PARAMS", invalid, "`scope` is not one"),
    })  # fmt: skip

    def error(operation: str, **params: Any) -> dict[str, Any]:
        said = begin(up.browser, operation, operation, **params).json()
        (one,) = ended(up.browser, said["started"])["errors"]
        return one

    secret = error("vault.add", name="a", platform="oracle")
    assert (secret["field"], secret["hint"]) == ("secret", "Type it here: it is not shown.")
    other = error("storage.show", scope="a")  # no guess from its words
    assert (other["field"], other["hint"]) == (None, "Do this.")
    fetch = next(o for o in operations() if o.name == "files.fetch_all")
    format_ = error_said(
        Issue("FORMAT_REQUIRED", "x.bin says no format"), describe(fetch.params_cls)
    )
    assert format_["field"] == "format" and format_["hint"].startswith("Pick one: ")
    for param, field in (("format", "format"), ("no_field_of_it", None)):  # the error says which
        issue = Issue("INVALID_PARAMS", "no such file", "Look again.", param=param)
        said = error_said(issue, describe(fetch.params_cls))
        assert (said["field"], said["hint"]) == (field, "Look again.")


def test_a_long_report_is_cut_and_one_too_large_is_left_out(start):
    rows = [{"n": n} for n in range(500)]
    up = start({"artifacts.types": {"types": rows}, "artifacts.recent": {"text": "x" * 600_000}})
    one = ended(up.browser, begin(up.browser, "artifacts.types").json()["started"])
    assert len(one["report"]["types"]) == 200 and one["cut"] == {"types": 500}
    two = ended(up.browser, begin(up.browser, "artifacts.recent", "k2").json()["started"])
    assert two["report"] is None


def test_a_reports_text_that_looks_like_a_secret_is_hidden(start):
    up = start({"storage.run": {"output": [f"password={MARKER}"], "more": {"a": f"pwd={MARKER}"}}})
    started = begin(up.browser, "storage.run", scope="p", task="t").json()["started"]
    assert MARKER not in json.dumps(ended(up.browser, started))


def test_a_row_that_breaks_a_rule_has_its_secret_hidden_before_it_is_cut(start):
    """A piece of a token is not known by its shape, so a cell that is cut in one would show it."""
    token = "ghp_" + "a1B2" * 9
    row = {"id": 1, "note": "x" * 279 + " " + token}
    rule = {"rule": "1:unique", "type": "unique", "passed": False, "violations": 1, "sample": [row]}
    up = start({"artifacts.types": {"verdicts": [rule]}, "artifacts.recent": {"verdicts": 3}})
    said = ended(up.browser, begin(up.browser, "artifacts.types").json()["started"])
    ((number, note),) = said["broken"][0]["sample"]["rows"]
    assert number == "1" and note == "x" * 279 + " <redacted>"
    other = ended(up.browser, begin(up.browser, "artifacts.recent", "k2").json()["started"])
    assert other["broken"] == [] and other["report"] == {"verdicts": 3}


# -- over toft's own sessions ----------------------------------------------------------------------


def test_a_started_call_is_a_recorded_run_that_history_shows(real):
    started = begin(real, "storage.create", scope="raw", kind="folder").json()["started"]
    said = ended(real, started)
    assert said["status"] == "success" and said["report"]["name"] == "raw"
    run = real.get(f"{ACME}runs/{said['run_id']}").json()
    assert (run["operation"], run["opened_by"]) == ("storage.create", "console")
    refused = ended(real, begin(real, "storage.show", "k2", scope="rwa").json()["started"])
    assert "raw" in refused["errors"][0]["hint"]  # the close name, as the CLI says it
    # an operation that history leaves out has no run to open
    assert ended(real, begin(real, "runs.list", "k3").json()["started"])["run_id"] is None


def test_a_secret_typed_in_a_form_is_in_no_answer_and_no_file(acme_and_beta, capfd):
    secrets = MemorySecrets()
    configs = {"vault": VaultConfig(secret_store=secrets)}
    with over_own_sessions(
        open_session=lambda level: Session(level, configs=configs, opened_by="console")
    ) as browser:
        params = {"name": "erp", "platform": "postgres", "secret": MARKER,
                  "settings": ["host=db1", "database=x", "user=u"]}  # fmt: skip
        wrong = begin(browser, "vault.add", **{**params, "classification": MARKER})
        assert wrong.json()["problems"]
        first = begin(browser, "vault.add", **params)
        said = ended(browser, first.json()["started"])
        assert said["status"] == "success", said["errors"]
        again = begin(browser, "vault.add", "k2", **params)  # refused: the name is taken
        taken = ended(browser, again.json()["started"])
        assert taken["status"] == "failed"
        shown = [
            browser.get(f"{ACME}{path}").text
            for path in ("commands/vault.add", "runs", f"runs/{said['run_id']}",
                         f"runs/{taken['run_id']}", f"runs/{said['run_id']}/log")
        ]  # fmt: skip
    for text in (wrong.text, first.text, json.dumps(said), again.text, json.dumps(taken), *shown):
        assert MARKER not in text
    assert [*secrets.entries.values()] == [MARKER]  # it did reach the store
    out = capfd.readouterr()
    assert MARKER not in out.out + out.err
    assert MARKER.encode() not in kept_under(toft_home())


def test_a_runtime_operation_started_here_is_a_job_on_the_runs_screen(acme_and_beta, start_job):
    class Runs(Session):
        def dispatch(self, operation, /, value=None, **params):
            if operation != "db.probe":
                return super().dispatch(operation, value, **params)
            jobs.append(start_job(self))
            assert go.wait(START_S)
            return result(operation, {"ok": True})

    jobs: list[Any] = []
    go = threading.Event()
    with over_own_sessions(open_session=lambda level: Runs(level, opened_by="console")) as browser:
        try:
            started = begin(browser, "db.probe", profile="erp").json()["started"]
            run_id = until(lambda: browser.get(f"{ACME}started/{started}").json()["run_id"])
            assert run_id == until(lambda: jobs[0].run_id if jobs else None)
            listed = browser.get(f"{ACME}runs?status=running").json()["runs"]
            assert [(r["run_id"], r["runs_in"]) for r in listed] == [(run_id, "etl")]
            open_ = browser.get(f"{ACME}sessions").json()["sessions"]
            assert [s["opened_by"] for s in open_ if run_id in json.dumps(s["jobs"])] == ["console"]
            assert browser.post(f"{ACME}runs/{run_id}/cancel").status == 200
        finally:
            go.set()
        ended(browser, started)


def test_a_cancelled_call_says_so_and_the_next_one_runs(start):
    """`runs.cancel` ends the program a call waits for, and the call as Ctrl-C ends one."""
    cancelled = iter([True, False, True, False])

    def answer(session: FakeSession, **params: Any) -> dict[str, Any]:
        if next(cancelled):
            raise KeyboardInterrupt
        return {"scope": "projects/sales", "artifacts": []}

    up = start({"storage.lint": answer, "artifacts.find": answer})
    stopped = ended(up.browser, begin(up.browser, "storage.lint", scope="sales").json()["started"])
    assert stopped["status"] == "cancelled" and stopped["errors"][0]["code"] == "CALL_CANCELLED"
    (told,) = up.browser.get("/api/calls").json()["calls"]  # as the notice of its end says it
    assert (told["status"], told["error"]["code"]) == ("cancelled", "CALL_CANCELLED")
    again = begin(up.browser, "storage.lint", "k2", scope="sales").json()
    assert ended(up.browser, again["started"])["status"] == "success"
    assert up.browser.get(f"{ACME}artifacts").error["code"] == "CALL_CANCELLED"
    assert "error" not in up.browser.get(f"{ACME}artifacts").json()

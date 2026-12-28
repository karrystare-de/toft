"""The pipeline commands from the CLI: what `--var` makes of each text, a dry run's `--rows`,
`--json`, names, revisions and variables on Tab, `@last`, close names, and what a run prints."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest

from toft.core.tenant import toft_home
from toft.runtimes.configs import RuntimesConfig
from toft.testing import TenantCli, add_profile, answer_prompts, inline_session, tenant_cli

from .conftest import ok, real_session
from .running import chain, ids, orders

MARKER = "SECRET123-on-a-line"
LAKE = ("lake", {"table": "sales.orders"})


@pytest.fixture
def cli(capsys, monkeypatch) -> Iterator[TenantCli]:
    """Commands on tenant acme, which has the lake `sales` with `sales.orders` (ids 0 to 5)."""
    run = tenant_cli(capsys, monkeypatch)
    with inline_session("acme") as s:
        ok(s.dispatch("storage.create", scope="work/sales", kind="lake"))
        ok(s.dispatch("dataset.write", orders(6), table="sales.orders"))
    yield run


def save(*steps: Any, name: str = "p", tenant: str = "acme", **more: Any) -> None:
    with inline_session(tenant) as s:
        ok(s.dispatch("pipeline.save", document=chain(*steps, name=name, **more)))


def daily(name: str = "daily") -> None:
    big = ("filter", {"expr": "id >= :least"})
    save(LAKE, big, ("write", {"table": "sales.big"}), name=name, vars={"least": 3})


def report(cli: TenantCli, *argv: str) -> dict:
    code, out, err = cli("--json", *argv)
    assert code == 0, out + err
    return json.loads(out)["report"]


def refusal(cli: TenantCli, *argv: str) -> dict:
    code, out, err = cli("--json", *argv)
    assert code != 0, out
    (error,) = json.loads(out)["errors"]
    return error


def complete(cli: TenantCli, *words: str) -> list[str]:
    code, out, err = cli("_complete", "--tenant", "acme", *words)
    assert code == 0 and err == "", err
    return out.split()


def written(table: str = "sales.big") -> list[int]:
    with inline_session("acme") as s:
        return sorted(ids(s, table))


# -- each command -----------------------------------------------------------------------------


def test_every_command_works_with_json(cli):
    daily()
    document = report(cli, "pipeline", "load", "daily")["document"]
    document["steps"][1]["args"]["expr"] = "id > :least"
    kept = report(cli, "pipeline", "save", "--document", json.dumps(document))
    assert (kept["name"], kept["rev"], kept["new"]) == ("daily", 2, True)
    shown = report(cli, "pipeline", "show", "daily")
    assert shown["graph"].splitlines() == [
        "s1: lake",
        "s2: filter <- s1",
        "s3: write <- s2",
    ]
    assert shown["steps"][1]["args"] == {"expr": "id > :least"}
    assert [r["rev"] for r in shown["revisions"]] == [2, 1]
    old = report(cli, "pipeline", "show", "daily", "--rev", "1")
    assert (old["rev"], old["steps"][1]["args"]) == (1, {"expr": "id >= :least"})
    diff = report(cli, "pipeline", "diff", "daily", "1", "2")
    assert (diff["changed"], len(diff["changes"])) == (1, 1)
    ran = report(cli, "pipeline", "run", "daily", "--rev", "1")
    assert (ran["rev"], ran["writes"][0]["rows"]) == (1, 3) and written() == [3, 4, 5]
    (past,) = report(cli, "pipeline", "runs", "daily")["runs"]
    assert (past["rev"], past["status"]) == (1, "success")
    (line,) = report(cli, "pipeline", "list")["pipelines"]
    assert (line["name"], line["rev"], line["last_run"]) == ("daily", 2, past["run_id"])
    renamed = report(cli, "pipeline", "rename", "daily", "nightly")
    assert (renamed["name"], renamed["id"]) == ("nightly", line["id"])
    again = report(cli, "pipeline", "show", "nightly")
    assert [r["rev"] for r in again["revisions"]] == [2, 1]  # its revisions and runs as they were
    assert report(cli, "pipeline", "runs", "nightly")["runs"] == [past]


def test_a_name_that_is_taken_or_is_none_is_refused_with_what_to_do(cli):
    daily()
    daily("weekly")
    assert refusal(cli, "pipeline", "rename", "daily", "weekly")["code"] == "ARTIFACT_EXISTS"
    error = refusal(cli, "pipeline", "run", "dialy")
    assert error["code"] == "PIPELINE_NOT_FOUND" and "`daily`" in error["hint"]
    for command in ("show", "load", "runs"):
        assert refusal(cli, "pipeline", command, "dialy")["code"] == "PIPELINE_NOT_FOUND"
    error = refusal(cli, "pipeline", "run", "daily", "--rev", "7")
    assert error["code"] == "PIPELINE_NOT_FOUND" and "1" in error["hint"]


def test_what_a_run_prints_says_what_each_step_did_and_what_was_written(cli):
    daily()
    code, out, err = cli("pipeline", "run", "daily")
    assert code == 0, out + err
    lines = [line.split() for line in out.splitlines()]
    assert ["s2", "filter", "3"] in [line[:3] for line in lines]
    assert any("sales.big" in line and "s3" in line and "3" in line for line in lines), out
    code, out, err = cli("pipeline", "run", "daily", "--dry-run", "--rows", "2")
    assert code == 0 and "FIRST_ROWS_ONLY" in err, out + err
    assert written() == [3, 4, 5]


def test_show_and_list_print_what_a_person_reads(cli):
    daily()
    code, out, err = cli("pipeline", "show", "daily")
    assert code == 0 and "s2: filter <- s1" in out and "id >= :least" in out, out + err
    code, out, err = cli("pipeline", "list")
    assert code == 0 and "daily" in out, out + err


# -- a dry run ---------------------------------------------------------------------------------


def test_a_dry_run_reads_so_many_rows_of_each_source_and_is_kept_nowhere(cli):
    daily()
    dry = report(cli, "pipeline", "run", "daily", "--dry-run", "--rows", "2", "--var", "least=0")
    assert [step["rows"] for step in dry["steps"]] == [2, 2, 2] and dry["dry_run"] is True
    assert report(cli, "pipeline", "runs", "daily")["runs"] == []
    whole = report(cli, "pipeline", "run", "daily", "--dry-run")
    assert [step["rows"] for step in whole["steps"]] == [6, 3, 3]


def test_a_draft_dry_runs_and_saves_nothing(cli):
    draft = json.dumps(chain(LAKE, ("filter", {"expr": "id > 3"}), name="draft"))
    dry = report(cli, "pipeline", "run", "--document", draft, "--dry-run")
    assert [step["rows"] for step in dry["steps"]] == [6, 2] and dry["rev"] is None
    assert report(cli, "pipeline", "list")["pipelines"] == []


@pytest.mark.parametrize(
    ("argv", "said", "hint"),
    [
        (("--document", "{}"), "only dry runs", "p.save()"),
        (("p", "--document", "{}", "--dry-run"), "not both", "toft --tenant acme pipeline list"),
        (("p", "--rows", "5"), "`--rows` is for a dry run", "`--dry-run`"),
        (("p", "--rows", "0", "--dry-run"), "`--rows` must be 1 or more", "how many rows"),
        (("p", "--rows", "-1", "--dry-run"), "`--rows` must be 1 or more", "how many rows"),
        (("--document", "{}", "--dry-run", "--rev", "1"), "`--rev` is of a saved", "Leave out"),
    ],
)
def test_what_does_not_go_together_is_refused_before_anything_is_read(cli, argv, said, hint):
    error = refusal(cli, "pipeline", "run", *argv)
    assert error["code"] == "INVALID_PARAMS"
    assert said in error["message"] and hint in error["hint"], error


# -- --var -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("typed", "as_sql"),
    [
        ("v=12", "INTEGER 12"),
        ("v=-5", "INTEGER -5"),
        ("v=2.5", "DOUBLE 2.5"),
        ("v=007", "VARCHAR 007"),  # a number would come back as 7
        ("v=1e5", "VARCHAR 1e5"),
        ("v=true", "BOOLEAN true"),
        ('v="true"', "VARCHAR true"),
        ("v=True", "VARCHAR True"),
        ('v="a"', "VARCHAR a"),
        ("v=a", "VARCHAR a"),
        ("v=", "VARCHAR "),
        ("v=2026-03-01", "VARCHAR 2026-03-01"),
        ("v=a=b=c", "VARCHAR a=b=c"),
        ('v="[1,2]"', "VARCHAR [1,2]"),
        ("v= padded ", "VARCHAR  padded "),
    ],
)
def test_a_value_is_json_when_it_reads_as_json_and_else_text(lakes, typed, as_sql, capsys):
    """Each with the type its step's SQL gets it as, whatever the shell: what a shell takes away
    is gone before toft sees it."""
    from toft.cli import main

    sql = "SELECT typeof($v) || ' ' || $v::VARCHAR AS seen"
    ok(lakes.dispatch("pipeline.save", document=chain(("raw", {"sql": sql}), vars={"v": None})))
    argv = ["--tenant", "t", "--json", "pipeline", "run", "p", "--dry-run", "--var", typed]
    code = main(argv)
    out = capsys.readouterr().out
    assert code == 0, out
    (row,) = json.loads(out)["report"]["samples"]["s1"]
    assert row["seen"].replace("BIGINT", "INTEGER") == as_sql


def test_a_null_is_said_and_a_list_is_for_a_list_variable(cli):
    daily()
    code, out, err = cli("--json", "pipeline", "run", "daily", "--var", "least=null")
    result = json.loads(out)
    assert code == 0 and [w["code"] for w in result["warnings"]] == ["NULL_VARIABLE"]
    error = refusal(cli, "pipeline", "run", "daily", "--var", "least=[1,2]")
    assert error["code"] == "INVALID_VARIABLE" and "takes one value" in error["message"]
    assert """--var 'least="[1,2]"'""" in error["hint"]


def test_a_number_typed_with_more_than_it_needs_is_that_number(cli):
    """`daily` has a number for `least`, and its table's column is whole numbers."""
    daily()
    code, out, err = cli("--json", "pipeline", "run", "daily", "--var", "least=4.00")
    assert code == 0, out
    assert json.loads(out)["report"]["steps"][1]["rows"] == 2
    error = refusal(cli, "pipeline", "run", "daily", "--var", "least=4,00")
    assert error["code"] == "INVALID_VARIABLE" and "such as 2.5" in error["hint"]


def test_a_list_with_a_number_no_json_reads_back_says_so(cli):
    save(LAKE, ("filter", {"expr": "id in :few"}), vars={"few": [1]})
    error = refusal(cli, "pipeline", "run", "p", "--var", "few=[1,2.50]")
    assert "write 2.5 and not 2.50" in error["hint"]
    assert report(cli, "pipeline", "run", "p", "--var", 'few=["1.00","2"]')["steps"][1]["rows"] == 2


def test_the_last_of_a_name_given_twice_holds_and_one_json_object_does_too(cli):
    daily()
    argv = ("pipeline", "run", "daily", "--dry-run")
    twice = report(cli, *argv, "--var", "least=1", "--var", "least=5")
    assert twice["steps"][1]["rows"] == 1
    assert report(cli, *argv, "--var", '{"least": 4}')["steps"][1]["rows"] == 2


@pytest.mark.parametrize(
    "typed",
    [
        ("--var", f"sinse={MARKER}"),
        ("--var", f"{MARKER}=1"),
        ("--var", MARKER),
        ("--var", f"since:{MARKER}"),
        ("--var", f'{{"{MARKER}": 1}}'),
        ("--var", f'{{"since": "{MARKER}"'),
        ("--var", f"since=[{MARKER}"),
        ("--var", f'since=["{MARKER}"]'),
        ("--var", f"since={MARKER}", "--rows", "2"),
        ("--var", f"since={MARKER}", "--rev", "9"),
        ("--var", f"since={MARKER}"),
    ],
)
def test_no_way_of_typing_a_value_keeps_it_or_shows_it_but_as_the_variable_s(cli, typed):
    """A dry run that goes well shows what each variable holds, there and nowhere else."""
    save(LAKE, ("filter", {"expr": "note != :since"}), vars={"since": None})
    for dry_run in ((), ("--dry-run",)):
        for as_json in ((), ("--json",)):
            code, out, err = cli(*as_json, "pipeline", "run", "p", *typed, *dry_run)
            if dry_run and code == 0 and as_json:
                result = json.loads(out)
                (shown,) = result["report"].pop("variable_values")
                assert shown["name"] == "since" and MARKER in shown["value"]
                out = json.dumps(result)
            elif dry_run and code == 0:
                line = next(line for line in out.splitlines() if MARKER in line)
                assert "since" in line
                out = out.replace(line, "")
            assert MARKER not in out + err
    code, out, err = cli("--json", "runs", "list", "--limit", "50")
    assert code == 0 and MARKER not in out + err
    found = (p for p in toft_home().rglob("*") if p.is_file() and p.suffix != ".lock")
    assert [p for p in found if MARKER.encode() in p.read_bytes()] == []


# -- names on Tab, @last, prompts -----------------------------------------------------------------


def test_names_revisions_and_variables_complete(cli):
    daily()
    save(LAKE, name="customers")
    save(LAKE, ("filter", {"expr": "id > 1"}), name="customers")
    save(LAKE, name="shared", tenant="personal")
    names = ["customers", "daily", "personal:shared", "@last"]
    for command in ("show", "load", "run", "runs", "rename", "diff", "prepare"):
        assert complete(cli, "pipeline", command, "") == names, command
    assert complete(cli, "pipeline", "run", "da") == ["daily"]
    for command in ("run", "prepare"):
        assert complete(cli, "pipeline", command, "customers", "--rev", "") == ["1", "2"]
    assert complete(cli, "pipeline", "diff", "customers", "") == ["1", "2"]
    assert complete(cli, "pipeline", "run", "daily", "--var", "") == ["least="]
    assert complete(cli, "pipeline", "run", "daily", "--var", "le") == ["least="]
    assert complete(cli, "pipeline", "run", "gone", "--var", "") == []
    big, few = ({"name": "big"}, {"name": "few", "columns": ["id"]})
    save(LAKE, ("slice", big), {"op": "slice", "args": few, "inputs": ["s1"]}, name="customers")
    assert complete(cli, "pipeline", "run", "customers", "--var", "") == ["few="]
    assert complete(cli, "pipeline", "") == [
        "diff",
        "doctor",
        "list",
        "load",
        "new",
        "prepare",
        "rename",
        "run",
        "runs",
        "save",
        "show",
    ]


def test_the_list_says_inputs_in_a_line_for_people_and_by_name_for_a_program(cli):
    daily()
    assert cli("pipeline", "run", "daily")[0] == 0
    with inline_session("acme") as s:
        ok(s.dispatch("dataset.write", orders(1), table="sales.orders"))
    (line,) = report(cli, "pipeline", "list")["pipelines"]
    detail = line["inputs_detail"]
    assert (detail["state"], detail["last_good_rev"]) == ("newer", 1)
    ((table, at),) = [one.values() for one in detail["newer"]]
    assert table == "sales.orders" and at.endswith("+00:00")
    code, out, _ = cli("pipeline", "list")
    assert code == 0 and line["inputs"] in out and "inputs_detail" not in out and at not in out


def test_names_complete_with_no_look_at_a_table(cli, monkeypatch):
    """Tab waits for them, and a lake may be slow to look at."""
    daily()
    assert cli("pipeline", "run", "daily")[0] == 0
    looked = []

    def look(self: Any, request: Any) -> Any:
        looked.append(request.params)
        raise RuntimeError(MARKER)

    monkeypatch.setattr("toft_dataset.facts.Newest.on_handle", look)
    monkeypatch.setattr("toft_dataset.facts.Contracts.on_handle", look)
    assert complete(cli, "pipeline", "show", "") == ["daily", "@last"]
    assert looked == []
    assert cli("pipeline", "list")[0] == 0 and len(looked) == 2


def test_prepare_says_that_there_is_nothing_to_build(cli):
    daily()
    code, out, err = cli("pipeline", "prepare", "daily")
    assert code == 0 and "nothing to build" in out, out + err
    got = report(cli, "pipeline", "prepare", "@last", "--rev", "1", "--dry-run")
    assert (got["name"], got["runs_in"], got["runtime"]) == ("daily", "main", None)
    save(LAKE, name="shared", tenant="personal")
    code, out, err = cli("pipeline", "prepare", "personal:shared")
    assert code == 4 and "PERSONAL_NOT_COPIED" in out + err


def test_last_is_the_pipeline_saved_renamed_or_run_last(cli):
    daily()
    save(LAKE, name="customers")
    assert report(cli, "pipeline", "show", "@last")["name"] == "customers"
    assert report(cli, "pipeline", "run", "daily", "--dry-run")["name"] == "daily"
    assert report(cli, "pipeline", "show", "@last")["name"] == "customers"  # it made nothing
    report(cli, "pipeline", "run", "daily")
    assert report(cli, "pipeline", "run", "@last")["name"] == "daily"
    assert written() == [3, 3, 4, 4, 5, 5]
    report(cli, "pipeline", "rename", "customers", "buyers")
    assert report(cli, "pipeline", "show", "@last")["name"] == "buyers"
    # what a run wrote is the last lake table too
    assert report(cli, "dataset", "show", "@last")["table"] == "sales.big"


def test_a_missing_name_is_asked_for_in_a_terminal_with_the_known_names(cli, monkeypatch):
    daily()
    asked = answer_prompts(monkeypatch, "1")
    code, out, err = cli("pipeline", "run", "--dry-run", tty=True)
    assert code == 0 and "1) daily" in out, out + err
    assert [p.split(" ")[0] for p in asked] == ["name"]
    assert cli("pipeline", "run")[0] != 0


def test_the_operation_that_ends_a_run_is_no_command(cli):
    code, out, err = cli("pipeline", "record-run", "--run", "x", "--status", "success")
    assert code != 0 and "record" not in " ".join(complete(cli, "pipeline", ""))


# -- another day ----------------------------------------------------------------------------------


def test_a_pipeline_runs_in_another_session_with_only_what_is_saved(lakes):
    """What it needs is in the tenant: its document, its lakes and its lookups."""
    ok(lakes.dispatch("lookups.set", name="least", data=3))
    steps = (LAKE, ("filter", {"expr": "id >= lookup('least')"}), ("write", {"table": "sales.b"}))
    ok(lakes.dispatch("pipeline.save", document=chain(*steps, name="nightly")))
    lakes.close()
    offline = RuntimesConfig(auto_create=False, auto_install=False)
    with real_session(runtimes=offline) as s:
        report = ok(s.dispatch("pipeline.run", name="nightly"))
        assert report["writes"] == [{"step": "s3", "table": "sales.b", "version": 0, "rows": 3}]
        assert sorted(ids(s, "sales.b")) == [3, 4, 5]


# -- a new pipeline ---------------------------------------------------------------------------


@pytest.fixture
def source(cli, tmp_path) -> None:
    """Saved query `orders_by_day`, profile `app` and `raw`'s file `2026/rates.csv`."""
    with inline_session("acme") as s:
        ok(s.dispatch("query.save", name="orders_by_day", sql="SELECT 1", engine="sqlite"))
        add_profile(s, "app", "sqlite", settings={"path": str(tmp_path / "app.db")})
        ok(s.dispatch("storage.create", scope="raw"))
    path = toft_home() / "tenants/acme/files/raw/2026/rates.csv"
    path.parent.mkdir(parents=True)
    path.write_text("id\n1\n", encoding="utf-8")


ASKED = ("--query", "orders_by_day", "--profile", "app", "--table", "sales.orders_month")


def test_a_new_one_is_a_notebook_and_how_to_open_it(cli, source):
    code, out, err = cli("pipeline", "new", "orders_month", *ASKED)
    assert code == 0, err
    assert "toft --tenant acme notebook open orders_month.ipynb" in out
    made = report(cli, "pipeline", "new", "rates", "--scope", "raw", "--file", "2026/rates.csv",
                  "--table", "sales.rates")  # fmt: skip
    assert made["notebook"] == "rates.ipynb" and made["new_table"] is True
    assert report(cli, "pipeline", "list")["pipelines"] == []
    assert refusal(cli, "pipeline", "new", "rates", *ASKED)["code"] == "FILE_EXISTS"


def test_what_is_missing_is_asked_for_in_a_terminal(cli, source, monkeypatch):
    asked = answer_prompts(monkeypatch, "rates", "", "", "raw", "2026/rates.csv", "sales.rates")
    code, out, err = cli("pipeline", "new", tty=True)
    assert code == 0, err
    assert [one.split(" ")[0] for one in asked] == [
        "name", "query", "profile", "scope", "file", "table",
    ]  # fmt: skip
    asked = answer_prompts(monkeypatch, "days", "orders_by_day", "app", "sales.days")
    code, out, err = cli("pipeline", "new", tty=True)
    assert code == 0 and len(asked) == 4, err


def test_production_is_said_before_and_after_a_new_one_is_made(cli, source, tmp_path, monkeypatch):
    live = {"settings": {"path": str(tmp_path / "live.db")}, "environment": "prod"}
    with inline_session("acme") as s:
        add_profile(s, "erp", "sqlite", **live)
        ok(s.dispatch("storage.create", scope="vip", kind="lake", classification="restricted"))
        ok(s.dispatch("query.save", name="erp", sql="SELECT 1 AS n", engine="sqlite"))
    more = ("--query", "orders_by_day", "--profile", "erp", "--table", "vip.x")
    code, out, err = cli("pipeline", "new", "first", *more)
    assert code == 0, err
    assert "`erp` is a profile of prod" in err.splitlines()[0]  # the line of before
    assert "production: " in out.lower() and "PRODUCTION" in out + err
    code, out, err = cli("--json", "pipeline", "new", "second", *more)
    said = json.loads(out)
    assert code == 0 and "`erp` is a profile of prod" in err
    assert (said["report"]["environment"], said["report"]["production"]) == ("prod", True)
    assert [one["code"] for one in said["warnings"]][-1] == "PRODUCTION"
    # a terminal's question says it beside the name, before it is answered
    answer_prompts(monkeypatch, "third", "orders_by_day", "2", "vip.y")
    code, out, err = cli("pipeline", "new", tty=True)
    assert code == 0, err
    assert "  1) app\n" in out and "  2) erp (prod)\n" in out
    assert "  1) erp\n" in out  # a query that is called as a profile is of no environment
    assert out.index("2) erp (prod)") < out.index("third.ipynb")


def test_a_new_one_completes_what_is_there(cli, source):
    new = ("pipeline", "new", "x")
    assert complete(cli, *new, "--query", "ord") == ["orders_by_day"]
    assert complete(cli, *new, "--profile", "a") == ["app"]
    assert complete(cli, *new, "--scope", "r") == ["raw"]
    assert complete(cli, *new, "--scope", "raw", "--file", "2026/r") == ["2026/rates.csv"]
    assert complete(cli, *new, "--table", "sales.") == ["sales.orders"]
    assert "new_look" not in complete(cli, "pipeline", "new")

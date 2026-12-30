"""`toft [--tenant T] [--environment E] [--json] <module> <operation> [--field value ...]`:
commands generated from every operation's params, plain and JSON output, errors with their
hints, exit codes, and one short session per command, always closed."""

from __future__ import annotations

import builtins
import contextlib
import io
import json
import signal
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass, field
from importlib.metadata import version

import pytest

from toft import modules
from toft.cli import main
from toft.cli.render import plain
from toft.core import terminal
from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.core.tenant import toft_home
from toft.dispatch import Dispatcher, Handler, ModuleSpec, Shortcut

from .conftest import DEMO, fill_shortcut

# -- commands generated from params -------------------------------------------------------------


def test_a_command_is_generated_from_its_params(acme, run):
    code, out, err = run(
        "demo", "say", "hi", "--color", "red", "--times", "2", "--display-name", "X"
    )
    assert code == 0, err
    assert "text: hi" in out and "times: 2" in out and "tenant: acme" in out


def test_an_operation_s_help_shows_every_field_s_help(capsys):
    with pytest.raises(SystemExit) as e:
        main(["demo", "say", "--help"])
    assert e.value.code == 0
    out = " ".join(capsys.readouterr().out.split())
    assert "Echo text back." in out
    for word in ("TEXT", "Text to echo. (required)", "--color {red,blue}", "Ink color. (required)"):
        assert word in out
    assert "How often. (default: 1)" in out and "--display-name" in out and "Shown name." in out
    assert "--text" not in out  # positional
    assert "API token. (a secret; pass - to type it hidden)" in out


def test_toft_help_lists_every_group_and_operation(capsys):
    with pytest.raises(SystemExit) as e:
        main(["--help"])
    assert e.value.code == 0
    out = capsys.readouterr().out
    for word in ("tenant", "sessions", "demo", "--tenant", "--environment", "--json"):
        assert word in out
    commands = "archive, create, list, overview, promote, set_colour, set_promote_words, settings"
    assert f"tenant {commands}" in " ".join(out.split())
    with pytest.raises(SystemExit):
        main(["tenant", "--help"])
    out = " ".join(capsys.readouterr().out.split())
    assert "create Create a tenant with its folders" in out and "unarchive" in out


@dataclass(frozen=True, kw_only=True)
class ShareParams(Params):
    part: int = field(default=50, metadata={"help": "How much, in % of the rows (100% is all)."})


class Share(Handler):
    """Give 50% of the rows."""

    name = "pct.share"
    module = "pct"
    params_cls = ShareParams
    safety_tier = "S0"


def test_a_percent_sign_in_help_shows_as_typed(capsys, monkeypatch):
    """argparse fills `%(...)s` in an operation's and a field's help: a `%` there is kept,
    in the group's list and the operation's own help."""
    pct = ModuleSpec("pct", ModuleConfig, (Share,))
    monkeypatch.setattr(modules, "MODULES", (*modules.MANAGING, pct), raising=False)
    for argv, shown in (
        (["pct", "--help"], "share Give 50% of the rows."),
        (["pct", "share", "--help"], "How much, in % of the rows (100% is all). (default: 50)"),
    ):
        with pytest.raises(SystemExit) as e:
            main(argv)
        assert e.value.code == 0
        assert shown in " ".join(capsys.readouterr().out.split())


def test_a_required_positional_shows_bare_in_usage_an_optional_one_in_brackets(capsys):
    with pytest.raises(SystemExit):
        main(["demo", "say", "--help"])
    usage = " ".join(capsys.readouterr().out.split("\n\n")[0].split())
    assert " TEXT" in usage and "[TEXT]" not in usage
    with pytest.raises(SystemExit):
        main(["demo", "install", "--help"])
    usage = " ".join(capsys.readouterr().out.split("\n\n")[0].split())
    assert " NAME" in usage and "[NAME]" not in usage and "[FEATURES ...]" in usage


def test_a_command_that_runs_in_no_tenant_leaves_the_tenant_flags_out_of_its_help(capsys):
    def helped(*argv: str) -> str:
        with pytest.raises(SystemExit):
            main([*argv, "--help"])
        return capsys.readouterr().out

    out = helped("tenant", "list")
    assert "--json" in out and "--tenant" not in out and "--environment" not in out
    # promote is the one tenant command that runs in a tenant, so the group's help has them
    for argv in (["tenant"], ["tenant", "promote"], ["demo", "say"]):
        out = helped(*argv)
        assert "--tenant" in out and "--environment" in out


def test_toft_alone_prints_its_help(run):
    code, out, _ = run()
    assert code == 0 and out.startswith("usage: toft")


def test_a_dashed_name_works_as_well_as_the_operation_s_own(acme, run):
    assert run("demo", "fetch-many", "--n", "3")[1] == "n: 3\n"
    assert run("demo", "fetch_many", "--n", "3")[1] == "n: 3\n"


def test_global_flags_work_before_and_after_the_command(acme, run):
    run("tenant", "create", "beta")
    code, out, _ = run("--tenant", "beta", "demo", "say", "hi", "--color", "red", "--json")
    assert code == 0 and json.loads(out)["report"]["tenant"] == "beta"
    code, out, _ = run("demo", "say", "hi", "--color", "red", "--tenant", "beta", "--json")
    assert code == 0 and json.loads(out)["report"]["tenant"] == "beta"
    code, out, _ = run(
        "--environment", "prod", "--tenant", "acme", "demo", "say", "x", "--color", "red"
    )
    assert "environment: prod" in out


def test_hidden_and_child_only_operations_are_not_offered(acme, run, capsys):
    for op in ("peek", "helper"):
        code, _, err = run("demo", op)
        assert code == 2 and "INVALID_ARGS" in err
    code, _, err = run("sessions", "open")  # the session's own bookkeeping
    assert code == 2 and "INVALID_ARGS" in err
    with pytest.raises(SystemExit):
        main(["demo", "--help"])
    out = capsys.readouterr().out
    assert "say" in out and "peek" not in out and "helper" not in out


def test_an_operation_named_like_a_python_keyword_keeps_its_name(acme, run):
    assert run("demo", "import")[1] == "imported: yes\n"


def test_the_tenant_commands_work(run):
    code, out, err = run("tenant", "create", "acme", "--display-name", "Acme Corp")
    assert code == 0, err
    assert "name: acme" in out and "personal_created: yes" in out
    code, out, _ = run("tenant", "list")
    assert code == 0 and "acme" in out and "personal" in out
    assert run("tenant", "show", "acme")[0] == 0
    code, out, _ = run("tenant", "archive", "acme")
    assert code == 0 and "status: archived" in out
    code, out, _ = run("tenant", "unarchive", "acme")
    assert code == 0 and "status: active" in out


def test_a_tenant_command_ignores_the_tenant_and_environment_flags_and_says_so(acme, run):
    code, out, err = run("--tenant", "acme", "--environment", "prod", "tenant", "list")
    assert code == 0 and "acme" in out
    assert "warning TENANT_FLAG_IGNORED: --tenant and --environment have no effect" in err


def test_toft_tenant_holds_the_tenant_commands_to_that_tenant_and_personal(acme, run, monkeypatch):
    run("tenant", "create", "beta")
    monkeypatch.setenv("TOFT_TENANT", "acme")
    code, out, _ = run("tenant", "list", "--json")
    names = [t["name"] for t in json.loads(out)["report"]["tenants"]]
    assert code == 0 and names == ["personal", "acme"]
    assert run("tenant", "show", "acme")[0] == 0 and run("tenant", "show", "personal")[0] == 0
    for argv in (["show", "beta"], ["archive", "beta"], ["create", "gamma"], ["show", "nope"]):
        code, out, err = run("tenant", *argv)
        assert code == 4 and "error TENANT_LOCKED" in err, argv
        assert "unset TOFT_TENANT" in err and "beta" not in err.replace(argv[-1], "")
    code, _, err = run("tenant", "create", "acme")  # the tenant it names is no other
    assert code == 1 and "TENANT_EXISTS" in err


def test_tenant_required_and_not_found_say_which_tenants_there_are(acme, run):
    run("tenant", "create", "beta")
    code, _, err = run("demo", "say", "hi", "--color", "red")
    assert code == 2 and "TENANT_REQUIRED" in err and "acme" in err and "beta" in err
    code, _, err = run("--tenant", "acmee", "demo", "say", "hi", "--color", "red")
    assert code == 3 and "TENANT_NOT_FOUND" in err and "acme" in err


# -- output, errors and exit codes ----------------------------------------------------------------


def test_json_prints_the_result_contract(run):
    code, out, _ = run("--json", "tenant", "create", "acme")
    data = json.loads(out)
    assert code == 0 and data["schema_version"] == 1 and data["status"] == "success"
    assert data["operation"] == "tenant.create" and data["report"]["name"] == "acme"
    assert set(data) >= {"run_id", "warnings", "errors", "metrics", "artifacts"}
    code, out, _ = run("tenant", "list", "--json")
    names = [t["name"] for t in json.loads(out)["report"]["tenants"]]
    assert names == ["personal", "acme"]
    code, out, _ = run("--json", "tenant", "show", "acmee")
    data = json.loads(out)
    assert code == 3 and data["status"] == "failed"
    assert data["errors"][0]["code"] == "TENANT_NOT_FOUND" and "acme" in data["errors"][0]["hint"]


def test_plain_output_is_a_table_or_key_value_lines_never_a_raw_dict(acme, run):
    code, out, _ = run("demo", "rows")
    lines = out.splitlines()
    assert code == 0 and lines[0].split() == ["id", "name"] and lines[1].split() == ["0", "<n0>"]
    code, out, _ = run("tenant", "show", "acme")
    assert "name: acme" in out.splitlines() and "status: active" in out.splitlines()
    for listing in (run("tenant", "list")[1], out):
        assert "{" not in listing and "'" not in listing


def test_text_the_output_cannot_carry_is_escaped_never_a_crash(acme, monkeypatch):
    """A Windows pipe takes the locale's code page (cp1252), which has no snowman."""
    stream = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", stream)
    assert main(["demo", "say", "snow \u2603", "--color", "red"]) == 0
    stream.flush()
    assert "text: snow \\u2603" in stream.buffer.getvalue().decode("cp1252")


def test_text_of_several_lines_prints_as_indented_lines_with_escapes_still_visible(acme, run):
    """A log reads as lines; a terminal escape in one is still shown, never obeyed."""
    code, out, _ = run("demo", "say", "first\nsecond \x1b[31mred\n", "--color", "red")
    lines = out.splitlines()
    assert code == 0 and lines[:3] == ["text:", "  first", "  second \\x1b[31mred"]
    assert lines[3] == "color: red"


def test_a_reports_keys_are_escaped_as_its_values_are():
    """A key is text a plugin made: it reaches the terminal as harmlessly as a value."""
    text = plain({"k\x1b[2J": 1, "rows\x07": [{"c\x1b]0;t\x07": 1}], "none\x1b": []})
    assert "\x1b" not in text and "\x07" not in text
    assert plain({"rows\x1b": []}) == "(no rows\\x1b)"


def test_records_inside_a_value_print_as_a_table_below_its_key():
    """A contract's rules in `dataset show`, say: never one long line of JSON."""
    rules = [{"type": "unique", "columns": ["id"]}, {"type": "range", "column": "amt", "min": 0}]
    text = plain({"table": "sales.orders", "contract": {"count": 2, "rules": rules}})
    assert text.splitlines() == [
        "table: sales.orders",
        "contract:",
        "  count: 2",
        "  rules:",
        "    type    columns  column  min",
        '    unique  ["id"]   -       -',
        "    range   -        amt     0",
    ]
    assert plain({"contract": {"rules": rules[:1]}, "n": 1}).splitlines()[:3] == [
        "contract:",
        "  rules:",
        "    type    columns",
    ]
    # what says what to do next is for a person, also when it has none
    nothing = {"runs": [], "total": 0, "hint": "Every run: toft runs list"}
    assert plain({"running": nothing}).splitlines() == [
        "running:", "  runs: none", "  total: 0", "  hint: Every run: toft runs list",
    ]  # fmt: skip
    # a value with no records in it stays on one line
    assert plain({"a": {"b": 1}, "c": {"rows": []}}) == 'a: {"b":1}\nc: {"rows":[]}'


def test_a_report_that_is_one_text_prints_as_that_text():
    """`toft today --standup`, which is pasted or piped as it is printed."""
    assert plain({"text": "Done\n- Load \x1b[31mit"}) == "Done\n- Load \\x1b[31mit"
    assert plain({"text": "one line"}) == "text: one line"
    assert plain({"text": "a\nb", "not_whole": ["x"]}) == "text:\n  a\n  b\nnot_whole: x"
    assert plain({"text": "a\nb", "where": "here"}, {"text": "a\nb"}) == "a\nb"


def test_an_error_prints_its_code_message_and_hint(run):
    code, out, err = run("tenant", "show", "nope")
    assert code == 3 and out == ""
    assert err.splitlines()[0] == "error TENANT_NOT_FOUND: tenant 'nope' does not exist"
    assert err.splitlines()[1].startswith("hint: ")


@pytest.mark.parametrize(
    "kind,code",
    [("not_found", 3), ("permission", 4), ("partial", 5), ("conflict", 1), ("invalid", 2)],
)
def test_exit_codes_say_what_went_wrong(acme, run, kind, code):
    assert run("demo", "fail", kind)[0] == code


def test_a_partial_result_prints_its_report_and_its_warnings(acme, run):
    code, out, err = run("demo", "fail", "partial")
    assert code == 5 and "done: 1" in out
    assert "warning PARTIAL: demo.fail finished only partly (1 warning below)" in err
    assert "warning DEMO_SKIPPED: 1 item skipped" in err and "hint: retry it" in err


def test_warnings_go_to_stderr_with_their_hint(acme, run):
    code, _, err = run("demo", "say", "hi", "--color", "red", "--mode", "loud")
    assert code == 0 and "warning DEMO_WARN: just a warning" in err and "hint: ignore it" in err


def test_a_params_error_names_flags_not_field_names(acme, run, no_tty):
    code, _, err = run("demo", "say", "hi", "--color", "red", "--times", "x")
    assert code == 2 and "`--times`" in err
    code, out, err = run("demo", "say")
    assert code == 2 and out == ""
    lines = err.splitlines()
    assert lines[0].startswith("error INVALID_PARAMS: ") and lines[1].startswith("hint: ")
    assert "--color" in err and "TEXT" in err and "`color`" not in err


def test_json_names_flags_as_the_plain_output_does(acme, run, no_tty):
    code, out, _ = run("demo", "count", "--json")
    error = json.loads(out)["errors"][0]
    said = error["message"] + error["hint"]
    assert code == 2 and error["code"] == "INVALID_PARAMS" and "`--n`" in said
    code, out, _ = run("demo", "say", "--json")
    said = json.dumps(json.loads(out)["errors"])
    assert "--color" in said and "TEXT" in said and "`color`" not in said


def test_json_without_a_command_is_invalid_args_with_how_to_get_help(run):
    for argv in (["--json"], ["--json", "tenant"]):
        code, out, _ = run(*argv)
        error = json.loads(out)["errors"][0]
        assert code == 2 and error["code"] == "INVALID_ARGS" and "--help" in error["hint"]


def test_a_group_without_an_operation_lists_its_operations(run):
    code, _, err = run("tenant")
    assert code == 2 and "create" in err and "archive" in err


# -- unknown commands and flags ---------------------------------------------------------------


def test_an_unknown_module_or_operation_gets_did_you_mean(run):
    code, _, err = run("tenat", "list")
    assert code == 2 and "Did you mean `tenant`?" in err and err.startswith("error INVALID_ARGS")
    code, out, _ = run("--json", "tenat", "list")
    assert code == 2 and json.loads(out)["errors"][0]["category"] == "INVALID_INPUT"
    code, _, err = run("tenant", "lst")
    assert code == 2 and "Did you mean `list`?" in err


def test_a_flag_is_never_abbreviated(acme, run):
    code, _, err = run("demo", "say", "hi", "--colo", "red")
    assert code == 2 and "unknown flag `--colo`" in err and "Did you mean `--color`?" in err
    code, out, err = run("--js", "demo", "rows")
    assert code == 2 and out == "" and "unknown flag `--js`" in err  # no JSON either
    code, out, err = run("demo", "rows", "--js")
    assert code == 2 and out == "" and "unknown flag `--js`" in err


def test_json_is_the_flag_parsed_not_a_word_that_spells_it(acme, run):
    code, out, err = run("demo", "say", "--bogus", "--", "--json")
    assert code == 2 and out == "" and "unknown flag `--bogus`" in err


def test_the_version_is_said_without_reading_the_cli():
    code = (
        "import sys, toft.__main__ as m; code = m.main(['--version']);"
        "print(code, *(one for one in ('toft.cli', 'toft.modules') if one in sys.modules))"
    )
    ran = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60, check=True
    )
    assert ran.stdout.split() == ["toft", version("toft"), "0"]


def test_version_after_a_command_says_where_it_goes(acme, run):
    for argv in (["tenant", "list"], ["demo", "rows"]):
        code, _, err = run(*argv, "--version")
        assert code == 2 and "unknown flag `--version`" in err
        assert "Did you mean `--version`?" not in err and "toft --version" in err


def test_a_tenant_command_suggests_no_tenant_flag(run):
    code, _, err = run("tenant", "list", "--tenat", "x")
    assert code == 2 and "--tenant`?" not in err


def test_an_unknown_flag_gets_the_closest_valid_flag(acme, run):
    code, _, err = run("demo", "say", "hi", "--color", "red", "--display_name", "x")
    assert code == 2 and "Did you mean `--display-name`?" in err
    assert "toft demo say --help" in err


@pytest.mark.parametrize("given", [["--text", "hi"], ["--Text=hi"]])
def test_a_word_given_as_a_flag_is_told_to_go_without_one(acme, run, given):
    code, _, err = run("demo", "say", "--color", "red", *given)
    assert code == 2 and "TEXT is given without a flag. Run: toft demo say --help" in err


@pytest.mark.parametrize(
    "words",
    [
        ["install", "dev", "--pakage", "UNKNOWN-S3CRET-7"],
        ["install", "dev", "--pakage=UNKNOWN-S3CRET-7"],
        ["install", "dev", "--pakage", "-UNKNOWN-S3CRET-7"],
        ["install", "dev", "-UNKNOWN-S3CRET-7"],
        ["rows", "UNKNOWN-S3CRET-7"],
        ["install", "dev", "--dry-run=UNKNOWN-S3CRET-7"],
        ["say", "hi", "--color", "red", "--t=UNKNOWN-S3CRET-7"],  # --times, --token, --table
    ],
)
def test_nothing_typed_after_a_flag_is_echoed_only_a_flag_is_named(acme, run, words):
    for as_json in ([], ["--json"]):
        code, out, err = run("demo", *words, *as_json)
        said = out + err
        assert code == 2 and "UNKNOWN-S3CRET-7" not in said, said
        if words[2:3] in (["--pakage"], ["--pakage=UNKNOWN-S3CRET-7"]):
            assert "`--pakage`" in said and "Did you mean `--package`?" in said
        assert f"toft demo {words[0]} --help" in said
        if "--dry-run=UNKNOWN-S3CRET-7" in words:
            assert "`--dry-run` takes no value" in said


def test_bare_words_after_a_flag_say_positional_words_go_together(acme, run):
    code, out, err = run("demo", "install", "dev", "db", "--kit", "a", "UNKNOWN-S3CRET-7")
    said = out + err
    assert code == 2 and "UNKNOWN-S3CRET-7" not in said
    assert "Positional words go together, before the flags" in said
    code, out, err = run("demo", "rows", "UNKNOWN-S3CRET-7")  # it takes no word at all
    assert code == 2 and "Positional words" not in out + err and "quotes" not in out + err


def test_a_text_that_came_as_several_words_is_told_the_quotes_that_every_shell_takes(acme, run):
    """cmd.exe takes no single quotes: 'hi there' is two words there."""
    code, out, err = run("demo", "say", "'UNKNOWN-S3CRET-7", "there'", "--color", "red")
    said = out + err
    assert code == 2 and "UNKNOWN-S3CRET-7" not in said
    assert 'go in double quotes: toft demo say "' in said and "toft demo say --help" in said


# -- @last ----------------------------------------------------------------------------------------


def test_at_last_in_a_field_marked_complete_is_not_available_yet(acme, run):
    code, _, err = run("demo", "say", "hi", "--color", "red", "--table", "@last")
    assert code == 3 and "error NOT_AVAILABLE: @last is not available yet" in err
    assert "hint: Pass the table's name itself" in err
    code, _, err = run("tenant", "show", "@last")
    assert code == 3 and "NOT_AVAILABLE" in err


def test_at_last_is_resolved_through_the_hook_once_a_module_fills_it(acme, run, monkeypatch):
    newest = Shortcut({"table"}, lambda dispatch, complete: f"newest-{complete}")
    fill_shortcut(monkeypatch, "@last", newest)
    code, out, err = run("demo", "say", "@last", "--color", "red", "--table", "@last", "--json")
    report = json.loads(out)["report"]
    assert code == 0 and report["table"] == "newest-table"
    assert report["text"] == "@last"  # TEXT is no name: kept as typed


# -- one short session per command ------------------------------------------------------------


def test_each_command_opens_one_session_and_closes_it(acme, run, monkeypatch):
    made, closed = [], []
    real_init, real_close = Dispatcher.__init__, Dispatcher.close

    def init(self, *args, **kwargs):
        made.append(self)
        real_init(self, *args, **kwargs)

    def close(self):
        closed.append(self)
        return real_close(self)

    monkeypatch.setattr(Dispatcher, "__init__", init)
    monkeypatch.setattr(Dispatcher, "close", close)
    assert run("demo", "say", "hi", "--color", "red")[0] == 0
    working = [d for d in made if d.tenant is not None]
    assert len(working) == 1 and working[0] in closed
    made.clear()
    assert run("tenant", "list")[0] == 0
    assert all(d in closed for d in made)


def test_a_command_s_session_has_no_token_and_is_never_recorded(acme, run, tmp_path):
    assert run("demo", "say", "hi", "--color", "red")[0] == 0
    code, out, _ = run("sessions", "list", "--json")
    assert code == 0 and json.loads(out)["report"]["sessions"] == []
    path = tmp_path / "toft_home" / "tenants" / "acme" / "catalogs" / "sessions.sqlite"
    if path.exists():
        with closing(sqlite3.connect(path)) as con:
            assert con.execute("SELECT count(*) FROM sessions").fetchone()[0] == 0


@pytest.fixture
def interrupted(monkeypatch):
    """The demo module's `say` raises Ctrl-C while it runs; each Dispatcher's close is kept."""
    closed: list[Dispatcher] = []
    real_close = Dispatcher.close

    def close(self):
        closed.append(self)
        return real_close(self)

    monkeypatch.setattr(Dispatcher, "close", close)
    return closed


def test_history_knows_whether_anybody_saw_what_a_command_answered(acme, run, monkeypatch):
    """Whether its stdin or its stdout is a terminal says nothing of that: errors go to stderr."""
    monkeypatch.setattr(modules, "MODULES", (*modules.MANAGING, DEMO), raising=False)
    history = toft_home() / "tenants" / "acme" / "catalogs" / "runs.sqlite"

    def typed() -> list[int | None]:
        run("demo", "say", "hi", "--color", "red")
        run("tenant", "archive", "acme"), run("tenant", "unarchive", "acme")
        with closing(sqlite3.connect(history)) as con:
            return [one for (one,) in con.execute("SELECT typed FROM runs ORDER BY rowid")][-3:]

    assert typed() == [0, 0, 0]  # a pipe: cron, a build, a program that runs toft
    monkeypatch.setattr(terminal, "is_terminal", lambda stream: stream is sys.stderr)
    monkeypatch.setattr(terminal, "is_seen", lambda: True)
    monkeypatch.setattr(terminal, "_opened_by_a_task", lambda: False)
    assert typed() == [1, 1, 1]
    monkeypatch.setattr(terminal, "is_seen", lambda: False)
    assert typed() == [0, 0, 0]  # the console of a task that runs hidden


def test_ctrl_c_while_a_call_runs_closes_the_session_and_exits_130(acme, run, interrupted):
    from .conftest import Say

    def stop(self, request):
        raise KeyboardInterrupt

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Say, "on_handle", stop)
        code, _, err = run("demo", "say", "hi", "--color", "red")
    assert code == 130 and "interrupted" in err
    assert any(d.tenant is not None for d in interrupted)


def test_ctrl_c_with_json_prints_the_result_of_the_cancelled_run(acme, run, interrupted):
    from .conftest import Say

    def stop(self, request):
        raise KeyboardInterrupt

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Say, "on_handle", stop)
        code, out, err = run("demo", "say", "hi", "--color", "red", "--json")
    data = json.loads(out)
    assert code == 130 and data["status"] == "failed" and data["operation"] == "demo.say"
    error = data["errors"][0]
    assert error["code"] == "INTERRUPTED" and "Ctrl-C" in error["message"]
    assert "cancelled" in error["hint"] and data["run_id"]
    # a write may have gone through: an append that is run again adds its rows twice
    look, again = (
        error["hint"].index("toft dataset history"),
        error["hint"].index("run the command"),
    )
    assert look < again


@pytest.fixture
def pressed_as_it_ends():
    """Makes Ctrl-C come as a call's end is written: too late for that call."""
    real = Dispatcher._finished

    def pressed(self, result, *args, **kwargs):
        signal.raise_signal(signal.SIGINT)
        return real(self, result, *args, **kwargs)

    @contextlib.contextmanager
    def pressing() -> Iterator[None]:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(Dispatcher, "_finished", pressed)
            yield

    return pressing


def test_ctrl_c_that_came_too_late_for_a_call_gives_how_that_ended(acme, run, pressed_as_it_ends):
    with pressed_as_it_ends():
        code, out, err = run("demo", "say", "hi", "--color", "red", "--json")
        data = json.loads(out)
        assert code == 130 and data["status"] == "success" and data["errors"] == []
        code, out, err = run("demo", "say", "hi", "--color", "red")
    assert code == 130 and out == "" and err.strip().splitlines()[-1] == "interrupted"
    assert "Nothing ran" not in err


def test_ctrl_c_that_came_too_late_for_a_re_run_gives_how_the_call_ended_that_it_made(
    acme, run, monkeypatch, pressed_as_it_ends
):
    monkeypatch.setattr(modules, "MODULES", (*modules.MANAGING, DEMO), raising=False)
    first = json.loads(run("demo", "say", "hi", "--color", "red", "--json")[1])["run_id"]
    with pressed_as_it_ends():
        code, out, _ = run("runs", "rerun", first, "--json")
        said = json.loads(out)
        assert code == 130 and (said["operation"], said["status"]) == ("demo.say", "success")
        assert said["run_id"] != first and said["errors"] == []


@pytest.mark.parametrize(("sent", "code"), [(signal.SIGINT, 130), (signal.SIGTERM, 143)])
@pytest.mark.parametrize(
    "words",
    [
        ("demo", "say", "hi", "--color", "red"),
        ("storage", "show", "x"),
        ("runs", "rerun", "x"),  # refused before there is a call
    ],
)
def test_a_stop_after_the_answer_adds_no_second_one(
    acme, run, monkeypatch, pressed_as_it_closes, words, sent, code
):
    """A script got two JSON documents, and the second said "Nothing ran: run the command again" of
    a call that had gone through."""
    monkeypatch.setattr(modules, "MODULES", (*modules.MANAGING, DEMO), raising=False)
    pressed = pressed_as_it_closes(sent)
    ended, out, err = run(*words, "--json")
    assert pressed and ended == code
    assert json.loads(out)["status"] == ("success" if words[0] == "demo" else "failed")
    assert err.strip() == ("interrupted" if sent is signal.SIGINT else "terminated")


def test_a_second_ctrl_c_as_the_session_closes_takes_nothing_away_of_what_the_first_said(
    acme, run, pressed_as_it_ends, pressed_as_it_closes
):
    """It said "Nothing ran: run the command again", of an append whose rows may be in."""
    from .conftest import Say

    def stop(self, request):
        raise KeyboardInterrupt

    words = ("demo", "say", "hi", "--color", "red", "--json")
    pressed = pressed_as_it_closes(signal.SIGINT)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Say, "on_handle", stop)
        code, out, _ = run(*words)
    data = json.loads(out)
    assert pressed and code == 130 and data["run_id"]
    assert data["errors"][0]["code"] == "INTERRUPTED" and "cancelled" in data["errors"][0]["hint"]
    pressed.clear()
    with pressed_as_it_ends():  # too late for the call
        code, out, _ = run(*words)
    assert pressed and code == 130
    assert (json.loads(out)["status"], json.loads(out)["errors"]) == ("success", [])


def test_sigterm_while_a_call_runs_closes_the_session_and_exits_143(acme, run, interrupted):
    from .conftest import Say

    def terminate(self, request):  # what the signal does, on the main thread
        signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Say, "on_handle", terminate)
        code, _, err = run("demo", "say", "hi", "--color", "red")
        assert code == 143 and "terminated" in err
        assert any(d.tenant is not None for d in interrupted)
        code, out, _ = run("demo", "say", "hi", "--color", "red", "--json")
    error = json.loads(out)["errors"][0]
    assert code == 143 and error["code"] == "INTERRUPTED" and "SIGTERM" in error["message"]


def test_ctrl_c_at_a_prompt_closes_the_session_and_exits_130(
    acme, run, tty, monkeypatch, interrupted
):
    def ctrl_c(prompt=""):
        raise KeyboardInterrupt

    monkeypatch.setattr(builtins, "input", ctrl_c)
    code, _, err = run("demo", "say")
    assert code == 130 and "interrupted" in err
    assert any(d.tenant is not None for d in interrupted)


def test_sigterm_is_put_back_after_the_command(acme, run):
    before = signal.getsignal(signal.SIGTERM)
    run("demo", "rows")
    assert signal.getsignal(signal.SIGTERM) is before


def test_a_broken_module_is_an_error_with_its_fix_not_a_traceback(run, monkeypatch):
    from .conftest import Say

    class Twice(Say):
        name = "demo.say"  # the same operation twice

    broken = ModuleSpec("demo", ModuleConfig, (Say, Twice))
    monkeypatch.setattr(modules, "MODULES", (*modules.MANAGING, broken), raising=False)
    code, _, err = run("tenant", "list")
    assert code == 1 and "error OPERATION_EXISTS" in err and "hint: " in err


# -- toft's own commands beside the command groups ---------------------------------------------


@pytest.mark.parametrize("name", ["doctor", "completion", "console", "use"])
def test_a_plugin_named_like_a_command_of_toft_s_own_is_refused_not_a_crash(run, monkeypatch, name):
    clash = ModuleSpec(name, ModuleConfig, ())
    monkeypatch.setattr(modules, "MODULES", (*modules.MODULES, clash), raising=False)
    for argv in (["--help"], ["tenant", "list"], [name]):
        code, out, err = run(*argv)
        assert code != 0 and "error MODULE_NAME_RESERVED" in err and "Traceback" not in err
        assert f"toft {name}" in err


def test_one_table_names_toft_s_own_commands():
    from toft.cli.commands import SHORT, TOP_COMMANDS
    from toft.dispatch import CLI_COMMANDS

    assert (*(c.name for c in TOP_COMMANDS), *SHORT) == CLI_COMMANDS

"""`toft runs rerun`, `preset_save` and `preset_run` as typed: the words after the run or the
preset are the flags of the operation it calls, a terminal asks for what history dropped (a
secret hidden) and before a call that deletes something, and Tab knows it all."""

from __future__ import annotations

import json

import pytest

from toft.core import terminal
from toft.dispatch import ModuleSpec
from toft.runs import again
from toft.runs.presets import PresetRun
from toft.testing import act_before, answer_prompts, run_cli

from .conftest import catalog_bytes, ok, runs, show
from .shop import SEEN, SHOP
from .test_presets import save
from .test_rerun import DROPPED, MARK, edit, order


@pytest.fixture
def specs(specs) -> tuple[ModuleSpec, ...]:
    SEEN.clear()
    return (*specs, SHOP)


@pytest.fixture
def toft_(s, capsys, monkeypatch, specs):
    """`toft_(*words, tty=False)`: a command on acme, its exit code, stdout and stderr. What a
    terminal types hidden comes from `hidden`, in order."""
    hidden: list[str] = []

    class Read:
        def __enter__(self):
            return lambda label: (print(label, end=""), hidden.pop(0))[1]

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr("toft.cli.prompts.hidden_lines", Read)

    def run(*words: str, tty: bool = False, secrets: tuple[str, ...] = ()):
        hidden[:] = secrets
        monkeypatch.setattr(terminal.sys.stderr, "isatty", lambda: tty, raising=False)
        monkeypatch.setattr("toft.cli.prompts.is_terminal", lambda _stream: tty)
        monkeypatch.setattr(again, "interactive", lambda: tty)
        whole = words if words[0] == "_complete" else ("--tenant", "acme", *words)
        return run_cli(whole, capsys, monkeypatch, tty=tty, specs=specs)

    return run


def reported(out: str) -> dict:
    return json.loads(out)["report"]


# -- the words after the run -----------------------------------------------------------------------


def test_a_run_is_made_again_and_the_report_names_both(s, toft_):
    first = order(s, count=3)
    code, out, err = toft_("--json", "runs", "rerun", first)
    assert code == 0, err
    report = reported(out)
    assert (report["rerun_of"], report["ran"]) == (first, "shop.order")
    assert SEEN[-1][1].count == 3 and runs(s)[0]["run_id"] == report["new_run"]
    code, out, _ = toft_("runs", "rerun", "@last-run")
    assert code == 0 and report["new_run"] in out  # what it repeats


def test_the_words_after_it_are_the_operations_own(s, toft_):
    first = order(s, count=3, note="blue")
    for words in (
        ("ink", "--count", "4", "--sizes", "1", "--sizes", "2"),
        ("--params", '{"name": "ink", "count": 4, "sizes": [1, 2]}'),
    ):
        code, _, err = toft_("runs", "rerun", first, *words)
        assert code == 0, err
        p = SEEN[-1][1]
        assert (p.name, p.count, p.sizes, p.note) == ("ink", 4, (1, 2), "blue")


def test_a_word_of_the_call_has_a_flag_too(s, toft_):
    """To give the second one again, nobody has to type the first."""
    run = order(s, count=2)
    code, out, err = toft_("runs", "rerun", run, "--name", "ink", "--json")
    assert code == 0 and json.loads(out)["report"]["ordered"] == "ink", err
    code, _, err = toft_("runs", "rerun", run, "nibs", "--name", "ink")
    assert code == 2 and "`--name` is given twice" in err
    code, out, _ = toft_("_complete", "runs", "rerun", run, "--na")
    assert out.split() == ["--name"]


@pytest.mark.parametrize(
    "words",
    [
        ("proj", "--", "push", "--confirm"),
        ("--", "--confirm", "--no-confirm"),
        ("--", "x", "--args", "--params", "{}", "--tenant", "nowhere", "--json", "--", "y"),
    ],
)
def test_the_words_after_a_double_dash_are_the_tools_alone(s, toft_, words):
    """None of them is a yes, a param or a flag of toft's."""
    first = order(s, "shop.tool", args=("status",))
    SEEN.clear()
    code, _, err = toft_("runs", "rerun", first, *words)
    assert code != 0 and "CONFIRM_REQUIRED" in err and SEEN == []
    code, _, err = toft_("runs", "rerun", first, "--confirm", *words)
    assert code == 0, err
    assert SEEN[-1][1].args == words[words.index("--") + 1 :]


def test_a_preset_of_a_tool_keeps_every_word_after_the_double_dash(s, toft_):
    words = ("--", "push", "--if-exists", "overwrite", "--description", "x")
    code, _, err = toft_("runs", "preset_save", "push", "shop.tool", "proj", *words)
    assert code == 0, err
    params = ok(s.dispatch("runs.preset_show", name="push"))["params"]
    assert params["args"] == list(words[1:])


def test_words_a_tool_takes_go_after_the_double_dash(s, toft_):
    first = order(s, "shop.tool")
    code, _, err = toft_("runs", "rerun", first, "--force")
    assert code != 0 and f"toft --tenant acme runs rerun {first} NAME -- WORDS" in err


def test_a_tenant_that_is_named_last_is_in_the_hint_too(home, s, capsys, monkeypatch, specs):
    """A second preset of the name is refused, and what replaces it is typed as it stands there."""
    first = order(s, "shop.tool")
    save = ("runs", "preset_save", "pens", "shop.order", "pen", "--tenant", "acme")
    run_cli(save, capsys, monkeypatch, tty=False, specs=specs)
    for words, says in (
        (save, "preset_save --if-exists overwrite pens shop.order"),
        (("runs", "rerun", first, "--force", "--tenant", "acme"), f"rerun {first} NAME -- WORDS"),
    ):
        code, _, err = run_cli(words, capsys, monkeypatch, tty=False, specs=specs)
        assert code != 0 and f"toft --tenant acme runs {says}" in err


@pytest.mark.parametrize("words", [("--name",), ("--name", "--count", "4"), ("--params",)])
def test_a_flag_with_no_value_is_refused(s, toft_, words):
    first = order(s)
    SEEN.clear()
    code, _, err = toft_("runs", "rerun", first, *words)
    assert code == 2 and "expected one argument" in err and SEEN == []
    assert f"Run: toft runs rerun {first} --help" in err  # which lists `--name`, as it is a flag


def test_a_flag_of_toft_with_no_value_is_refused_too(s, toft_):
    code, _, err = toft_("runs", "rerun", order(s), "--environment")
    assert code == 2 and "INVALID_ARGS" in err and "expected one argument" in err


@pytest.mark.parametrize("words", [("--description", "It lists"), ("--description=It lists",)])
def test_a_flag_of_preset_save_after_the_operation_is_told_where_it_goes(s, toft_, words):
    code, _, err = toft_("runs", "preset_save", "daily", "shop.sign_in", "me", *words)
    assert code == 2 and "INVALID_ARGS" in err and "It lists" not in err
    assert "runs preset_save --description DESCRIPTION NAME OPERATION" in err


@pytest.mark.parametrize(
    "words",
    [("runs", "list", "--escaped"), ("runs", "rerun", "@last-run", "--escaped", r"one\ntwo")],
)
def test_escaped_goes_first_or_is_refused(s, toft_, words):
    order(s)
    SEEN.clear()
    for given in (words, ("--escaped", *words[:-1])):  # `toft_` puts --tenant before it
        code, _, err = toft_(*given)
        assert code == 2 and "goes first: toft --escaped" in err and SEEN == []


@pytest.mark.parametrize(
    ("words", "says"),
    [
        (("--cuont", "4"), "--count"),
        (("--nam", "ink"), "--name"),
        (("--count", "four"), "`--count`: expected int"),
        (("--inner", "x"), "--inner"),
    ],
)
def test_a_flag_it_does_not_take_is_refused_as_its_own_command_refuses_it(s, toft_, words, says):
    first = order(s)
    SEEN.clear()
    code, out, _ = toft_("--json", "runs", "rerun", first, *words)
    (error,) = json.loads(out)["errors"]
    assert code == 2 and error["code"] == "INVALID_PARAMS" and SEEN == []
    assert says in f"{error['message']} {error['hint']}"


def test_the_flags_of_toft_may_come_after_it_too(home, s, toft_, capsys, monkeypatch, specs):
    first = order(s)
    words = ("runs", "rerun", first, "--count", "7", "--tenant", "acme", "--json")
    code, out, err = run_cli(words, capsys, monkeypatch, tty=False, specs=specs)
    assert code == 0 and reported(out)["rerun_of"] == first, err
    assert SEEN[-1][1].count == 7


@pytest.mark.parametrize("words", [("--confirm",), ("--if-exists", "fail", "--confirm")])
def test_confirm_may_come_after_it(s, toft_, words):
    if len(words) == 1:
        wipe = s.dispatch("shop.of_run", run="x").run_id  # it has no `confirm` of its own
        code, _, err = toft_("runs", "rerun", wipe, *words)
        assert code == 0, err
    first = order(s, "shop.wipe")
    code, out, _ = toft_("--json", "runs", "rerun", first)
    assert code != 0 and json.loads(out)["errors"][0]["code"] == "CONFIRM_REQUIRED"
    code, _, err = toft_("runs", "rerun", first, *words)
    assert code == 0, err


def test_its_help_is_the_operations(s, toft_, capsys):
    first = order(s)
    with pytest.raises(SystemExit) as raised:
        toft_("runs", "rerun", first, "--help")
    out = " ".join(capsys.readouterr().out.split())
    assert raised.value.code == 0 and "--if-exists {fail,overwrite}" in out


def test_a_run_that_is_refused_is_refused_before_anything_is_asked(s, toft_, monkeypatch):
    asked = answer_prompts(monkeypatch)
    code, _, err = toft_("runs", "rerun", "01MAENN4PR486KWMXGZ5NGHNR0", tty=True)
    assert code != 0 and "RUN_NOT_FOUND" in err and asked == []
    code, out, _ = toft_("--json", "runs", "rerun", "nope", "--count", "2")
    assert json.loads(out)["operation"] == "runs.rerun"


# -- asked for in a terminal -----------------------------------------------------------------------


def test_a_terminal_asks_for_what_was_dropped_and_a_secret_is_typed_hidden(
    s, toft_, monkeypatch, home
):
    first = order(s, token=MARK, binds={"id": MARK}, tags=["a"], count=3)
    asked = answer_prompts(monkeypatch, "id=7", "x")
    code, out, err = toft_("runs", "rerun", first, tty=True, secrets=(MARK,))
    assert code == 0, err
    p = SEEN[-1][1]
    assert (p.token, dict(p.binds), p.tags, p.count) == (MARK, {"id": 7}, ("x",), 3)
    assert [a.split(" ")[0] for a in asked] == ["binds", "tags"]  # and no other param
    assert "[KEY=VALUE, or one JSON object for several]" in asked[0] and "KEY" not in asked[1]
    assert "run history never keeps" in out + err and MARK not in out + err
    assert MARK.encode() not in catalog_bytes(home)


def test_enter_leaves_an_optional_one_out(s, toft_, monkeypatch):
    first = order(s, tags=["a"], token=MARK)
    answer_prompts(monkeypatch, "")
    code, _, err = toft_("runs", "rerun", first, tty=True, secrets=("",))
    assert code == 0, err
    assert (SEEN[-1][1].tags, SEEN[-1][1].token) == ((), None)


def test_a_block_that_held_a_secret_is_typed_hidden_too(s, toft_, monkeypatch):
    first = order(s, login={"user": "me", "password": MARK})
    asked = answer_prompts(monkeypatch)
    typed = json.dumps({"user": "me", "password": MARK})
    code, out, err = toft_("runs", "rerun", first, tty=True, secrets=(typed,))
    assert code == 0 and asked == [] and MARK not in out + err, err
    assert SEEN[-1][1].login["password"] == MARK


def test_a_text_the_scrub_changed_is_shown_with_its_mark(s, toft_, monkeypatch):
    first = order(s, note=f"select '{MARK}'", binds={"id": MARK})
    asked = answer_prompts(monkeypatch, "select 1", "id=1")
    code, out, err = toft_("runs", "rerun", first, tty=True)
    assert code == 0 and len(asked) == 2, err
    assert "select '<redacted>'" in out + err and SEEN[-1][1].note == "select 1"


def test_what_is_given_by_a_flag_is_not_asked_for(s, toft_, monkeypatch):
    first = order(s, tags=["a"], binds={"id": 1})
    asked = answer_prompts(monkeypatch)
    code, _, err = toft_("runs", "rerun", first, "--tags", "b", "--binds", "id=2", tty=True)
    assert code == 0 and asked == [], err


def test_off_a_terminal_each_dropped_param_is_named_by_its_flag(s, toft_):
    first = order(s, **DROPPED)
    code, out, err = toft_("runs", "rerun", first)
    assert code != 0 and "MISSING_PARAMS" in err
    assert all(f"`--{name}`" in err for name in DROPPED) and MARK not in out + err


def test_a_terminal_asks_before_a_call_that_deletes(s, toft_, monkeypatch):
    first = order(s, "shop.wipe")
    SEEN.clear()
    asked = answer_prompts(monkeypatch, "n")
    code, _, err = toft_("runs", "rerun", first, tty=True)
    assert code != 0 and "Every order is deleted." in err and SEEN == [] and len(asked) <= 1


# -- presets ---------------------------------------------------------------------------------------


def test_a_preset_is_saved_with_the_operations_own_flags_and_run_with_others(s, toft_):
    words = ("--description", "Daily", "daily", "shop.order", "pens", "--count", "3")
    code, out, err = toft_("runs", "preset_save", *words)
    assert code == 0 and "daily" in out, err
    code, _, err = toft_("runs", "preset-run", "daily", "--count", "5")
    assert code == 0 and (SEEN[-1][1].name, SEEN[-1][1].count) == ("pens", 5), err
    code, out, _ = toft_("runs", "presets")
    assert code == 0 and "daily" in out and "Daily" in out and "shop.order" in out


def test_a_preset_is_run_as_it_was_seen_or_not_at_all(s, toft_):
    ok(save(s))
    seen = ok(s.dispatch("runs.preset_show", name="pens"))["saved_at"]
    call = ("pens", "--count", "2")
    code, _, err = toft_("runs", "preset_run", "--saved-at", seen.replace("20", "19", 1), *call)
    assert code != 0 and "PRESET_CHANGED" in err and SEEN == []
    code, _, err = toft_("runs", "preset_run", "--saved-at", seen, *call)
    assert code == 0 and SEEN[-1][1].count == 2, err


def test_a_preset_saved_again_while_a_terminal_asks_is_not_run(s, toft_, monkeypatch):
    """What was typed was typed for the call that asked: a secret of one is no secret of
    another."""
    ok(save(s, "in", "shop.sign_in", {"user": "me"}))
    other = {"operation": "shop.sign_in", "given": {"user": "you"}, "if_exists": "overwrite"}
    act_before(monkeypatch, PresetRun, "on_handle", lambda: ok(save(s, "in", **other)))
    code, out, err = toft_("runs", "preset_run", "in", tty=True, secrets=(MARK,))
    assert code != 0 and "PRESET_CHANGED" in err and SEEN == []
    assert MARK not in out + err


def test_a_secret_is_not_asked_for_to_save_and_is_to_run(s, toft_, monkeypatch):
    asked = answer_prompts(monkeypatch, "me")
    code, _, err = toft_("runs", "preset_save", "in", "shop.sign_in", tty=True)
    assert code == 0 and len(asked) == 1, err  # `user` only
    assert "`--password`" in err  # it says what is asked for each time
    code, out, err = toft_("runs", "preset_run", "in", tty=True, secrets=(MARK,))
    assert code == 0 and MARK not in out + err, err
    assert (SEEN[-1][1].user, SEEN[-1][1].password) == ("me", MARK)


def test_the_hint_of_a_name_that_is_taken_works_as_it_is_typed(s, toft_):
    ok(save(s))
    code, _, err = toft_("runs", "preset_save", "pens", "shop.order", "ink")
    assert code != 0 and "runs preset_save --if-exists overwrite pens shop.order" in err
    words = ("--if-exists", "overwrite", "pens", "shop.order", "ink")
    code, _, err = toft_("runs", "preset_save", *words)
    assert code == 0, err


def test_a_preset_whose_operation_is_gone_is_refused_with_its_own_flags(home, s, toft_):
    ok(save(s))
    edit(home, "UPDATE presets SET operation = 'shop.gone'")
    code, _, err = toft_("runs", "preset_run", "pens", "--count", "2")
    assert code != 0 and "UNKNOWN_OPERATION" in err


# -- Tab -------------------------------------------------------------------------------------------


def test_tab_offers_names_and_then_the_flags_and_values_of_the_call(s, toft_, monkeypatch):
    monkeypatch.setenv("TOFT_TENANT", "acme")
    ok(save(s, "daily"))
    first = order(s)

    def offered(*words: str) -> list[str]:
        code, out, err = toft_("_complete", *words)
        assert code == 0 and err == ""
        return out.split()

    assert offered("runs", "preset_run", "") == ["daily", "@last"]
    assert "--count" in offered("runs", "preset_run", "daily", "--c")
    assert offered("runs", "preset_run", "daily", "--if-exists", "") == ["fail", "overwrite"]
    assert "--count" in offered("runs", "rerun", first, "--c")
    assert "--confirm" in offered("runs", "rerun", first, "--c")
    assert "--count" in offered("runs", "rerun", "@last-run", "--c")
    assert offered("runs", "rerun", "nope", "--count") == []
    assert first in offered("runs", "rerun", "")
    tool = order(s, "shop.tool")
    assert "--confirm" in offered("runs", "rerun", tool, "--c")
    assert offered("runs", "rerun", tool, "--", "--c") == []  # the tool's own words


def test_the_new_run_shows_what_it_repeats(s, toft_):
    first = order(s)
    toft_("runs", "rerun", first)
    newest = runs(s)[0]["run_id"]
    code, out, _ = toft_("runs", "show", newest)
    assert code == 0 and first in out and show(s, newest)["rerun_of"] == first

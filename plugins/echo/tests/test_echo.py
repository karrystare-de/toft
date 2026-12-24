"""The echo test plugin: an internal plugin whose operations run in a runtime, each a fixture
for one part of a runtime call. Its calls run through `toft.testing.inline_session`."""

from __future__ import annotations

import io
import os
import sys
import tomllib
from pathlib import Path

import toft_echo
from toft.contracts import Status
from toft.core.params import describe
from toft.dispatch import Dispatcher, NullRunStore
from toft.testing import inline_session

PLUGIN = Path(__file__).parents[1]  # plugins/echo/


def test_echo_registers_and_every_operation_runs_in_a_runtime():
    d = Dispatcher(None, {}, NullRunStore())
    d.register(toft_echo.MODULE)
    (spec,) = d.modules()
    assert spec.name == "echo" and spec is toft_echo.MODULE
    handlers = {h.name: h for h in spec.handlers}
    assert sorted(handlers) == [
        "echo.ask_path",
        "echo.connector_schema",
        "echo.env",
        "echo.fetch_all",
        "echo.fetch_many",
        "echo.fetch_one",
        "echo.nested",
        "echo.probe",
        "echo.register",
        "echo.say",
        "echo.secret",
        "echo.sneak",
        "echo.stage",
        "echo.stdin",
        "echo.token",
        "echo.trip",
        "echo.trip_ended",
        "echo.wait",
    ]
    for name, h in handlers.items():
        # the vault's connector check runs in main, beside the vault, a trip's plan says that it
        # is a job, and what is told of its end is main's; the rest runs in a runtime
        in_main = ("echo.connector_schema", "echo.trip", "echo.trip_ended")
        runs_in = "main" if name in in_main else "runtime"
        assert (h.module, h.runs_in) == ("echo", runs_in)
        assert h.__doc__.splitlines()[0].endswith(".")  # a whole sentence of help
    assert list(spec.connector_configs) == ["echo"]  # the platform tests put profiles on
    text, shout = describe(handlers["echo.say"].params_cls)
    assert (text.name, text.type, text.required, text.positional) == ("text", str, True, True)
    assert (shout.name, shout.type, shout.required) == ("shout", bool, False)


def test_echo_stage_moves_a_file_or_a_folder_of_files_into_a_scope():
    with inline_session(modules=(toft_echo.MODULE,)) as s:
        s.dispatch("storage.create", scope="raw", classification="internal").raise_for_error()
        one = s.dispatch("echo.stage", to_scope="raw", to_name="a.txt", text="A")
        assert one.status is Status.SUCCESS, one.errors
        assert [f["to_name"] for f in one.report["files"]] == ["a.txt"]
        two = s.dispatch("echo.stage", to_scope="raw", to_name="b.txt", text="B", folder=True)
        assert two.status is Status.SUCCESS, two.errors
        assert two.report["effects"][0]["written"] == ["b.txt", "second.txt"]


def test_echo_say_says_the_text_back_inline():
    with inline_session(modules=(toft_echo.MODULE,)) as s:
        res = s.dispatch("echo.say", text="hi")
        assert res.status is Status.SUCCESS, res.errors
        assert dict(res.report) == {"text": "hi"}
        assert s.dispatch("echo.say").errors[0].code == "INVALID_PARAMS"


def test_echo_say_shout_prints_to_stdout_and_its_descriptor(capfd):
    """A plugin that prints, as a driver might: in a worker neither print reaches the
    channel (tests/unit/worker)."""
    with inline_session(modules=(toft_echo.MODULE,)) as s:
        assert dict(s.dispatch("echo.say", text="hi", shout=True).report) == {"text": "HI"}
    out = capfd.readouterr().out
    assert "echo: HI" in out and "echo (fd 1): HI" in out


def test_echo_env_reports_variable_names_never_values(monkeypatch):
    monkeypatch.setenv("ECHO_TEST_VARIABLE", "a-value-never-reported")
    with inline_session(modules=(toft_echo.MODULE,)) as s:
        report = s.dispatch("echo.env").report
    assert report["names"] == sorted(os.environ) and "ECHO_TEST_VARIABLE" in report["names"]
    assert "a-value-never-reported" not in str(report)


def test_echo_stdin_reports_what_reading_stdin_gives(monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))  # a worker's stdin: the null device
    with inline_session(modules=(toft_echo.MODULE,)) as s:
        assert dict(s.dispatch("echo.stdin").report) == {"input": None, "read": ""}
    monkeypatch.setattr(sys, "stdin", io.StringIO("line one\nrest"))
    with inline_session(modules=(toft_echo.MODULE,)) as s:
        assert dict(s.dispatch("echo.stdin").report) == {"input": "line one", "read": "rest"}


def test_echo_token_reports_its_length_and_history_keeps_it_redacted():
    marker = "ECHO-T0KEN-MARKER-3"
    with inline_session(modules=(toft_echo.MODULE,)) as s:
        res = s.dispatch("echo.token", token=marker)
        assert res.status is Status.SUCCESS, res.errors
        assert dict(res.report) == {"length": len(marker)}
        run = s.dispatch("runs.show", run_id=res.run_id).report
    assert run["params"] == {"token": "<redacted>"} and marker not in repr(run)
    (token,) = describe(toft_echo.handlers.Token.params_cls)
    assert token.secret and token.required


def test_echo_nested_runs_a_granted_child_and_sneak_is_not_granted():
    with inline_session(modules=(toft_echo.MODULE,)) as s:
        assert dict(s.dispatch("echo.nested", text="hi").report) == {"said": "hi"}
        (e,) = s.dispatch("echo.sneak", operation="echo.say").errors
        assert e.code == "NOT_GRANTED" and "`echo`'s plan()" in e.hint


def test_echo_rows_refuses_a_fault_it_does_not_know_as_invalid_params():
    with inline_session(modules=(toft_echo.MODULE,)) as s:
        res = s.dispatch("echo.fetch_all", n=3, fault="fial")
    assert res.errors[0].code == "INVALID_PARAMS" and "fault" in res.errors[0].message


def test_echo_is_the_internal_package_toft_echo_with_an_empty_run_extra():
    meta = tomllib.loads((PLUGIN / "pyproject.toml").read_text(encoding="utf-8"))
    assert meta["project"]["name"] == "toft-echo"
    assert meta["project"]["optional-dependencies"]["run"] == []
    assert meta["project"]["optional-dependencies"]["echo"] == []  # the `echo` platform's
    assert meta["tool"]["toft"]["internal"] is True
    assert meta["tool"]["toft"]["module"] == "echo"

"""A kit's `Config` from a vault profile: its settings by name, its secret only in the secret
fields, and never anywhere else."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

from toft.testing import add_profile, older_settings, plan_of
from toft_toolkit import script
from toft_toolkit.kits import kits_of
from toft_toolkit.params import shape_of

from .toolkit_helpers import (
    as_json,
    error,
    folder,
    history,
    left_nothing,
    log_of,
    make_kit,
    ok,
    put,
    tree,
)  # fmt: skip

FAR = ["segno>=1.6,<2"]
PLACES = pytest.mark.parametrize("needs", [[], FAR], ids=["main", "job"])
SECRET = "s3cr3t-hunter2"

SEND = """
import logging
import sys


@dataclass(frozen=True, kw_only=True)
class Config:
    host: str = "localhost"
    port: int = field(default=1, metadata={"range": (1, 99), "env": "SEND_PORT"})
    wait: float = field(default=1.0, metadata={"seconds": True})
    token: str = field(default="", metadata={"secret": True})


@dataclass(frozen=True, kw_only=True)
class Params:
    mode: str = "say"
    out: Path | None = field(default=None, metadata={"file": "output"})


ERRORS = (("NO_TOKEN", 3, "The token was refused.", "Set SEND_TOKEN in the .env."),)


def process(config, params):
    said = f"token is {config.token}"
    print(said)
    print(said, file=sys.stderr)
    logging.getLogger("kit").addHandler(handler := logging.StreamHandler())
    logging.getLogger("kit").warning(said)
    logging.getLogger("kit").removeHandler(handler)
    if params.mode == "raise":
        raise ValueError(said)
    if params.mode == "refuse":
        raise UtilError("NO_TOKEN", 3, said)
    if params.out is not None:
        params.out.write_text("sent", encoding="utf-8")
    return {"host": config.host, "port": config.port, "wait": config.wait,
            "length": len(config.token), "said_": said, "in_env": config.token in str(os.environ),
            f"key {config.token}": {config.token: [config.token]}}
"""
OWN = 'writes = true\nplatform = "send"'


def send(kits, start, needs=(), interface: str = OWN, script: str = SEND):
    make_kit(kits, "send", script, dependencies=needs, interface=interface)
    return start()


@PLACES
def test_a_kit_gets_its_settings_and_its_secret_from_a_profile(kits, start, needs, capfd):
    s = send(kits, start, needs)
    add_profile(s, "p", "send", secret=SECRET, settings={"host": "h", "port": 7, "wait": 2})

    res = ok(s.dispatch("toolkit.send", profile="p", to_scope="work", to_name="o.txt"))
    got = res.report
    assert (got["host"], got["port"], got["wait"]) == ("h", 7, 2.0)
    assert got["length"] == len(SECRET) and got["in_env"] is False
    assert SECRET not in json.dumps(res.to_dict(), default=str)
    assert got["said_"] == "token is <redacted>"
    assert got["key <redacted>"] == {"<redacted>": ["<redacted>"]}
    left_nothing(s, SECRET)
    assert log_of(s, res.run_id).count("token is <redacted>") == 3  # each way it said it
    out, err = capfd.readouterr()
    assert SECRET not in out + err
    if not needs:  # a job's worker has a stdout of its own
        assert out == "" and err.count("token is <redacted>") == 3
    assert tree(folder(s, "work")) == {"o.txt": "sent"}


@PLACES
@pytest.mark.parametrize(("mode", "code"), [("raise", "KIT_FAILED"), ("refuse", "NO_TOKEN")])
def test_a_secret_is_in_no_error_and_no_history(kits, start, needs, mode, code, capfd):
    s = send(kits, start, needs)
    add_profile(s, "p", "send", secret=SECRET)
    res = s.dispatch("toolkit.send", profile="p", mode=mode)
    e = error(res, code)
    assert SECRET not in json.dumps(res.to_dict(), default=str)
    left_nothing(s, SECRET)
    assert SECRET not in "".join(capfd.readouterr())
    if mode == "refuse":  # its fix is the .env's, which toft has not
        assert ".env" not in e.hint and res.report["said"] == "token is <redacted>"


@PLACES
def test_a_dry_run_and_a_plan_read_no_secret(kits, start, needs, monkeypatch):
    s = send(kits, start, needs)
    add_profile(s, "p", "send", secret=SECRET)
    asked = {"profile": "p", "to_scope": "work", "to_name": "o"}
    ok(s.dispatch("toolkit.send", dry_run=True, **asked))
    assert "vault.secret" not in history(s)
    if needs:
        plan = plan_of(s, "toolkit.send", dry_run=True, **asked)
        assert not any(c.operation == "vault.secret" for c in plan.children)


@PLACES
@pytest.mark.parametrize(
    ("platform", "settings", "code", "said"),
    [
        ("sqlite", {"path": "x.db"}, "NOT_A_KIT_PROFILE", "takes one on 'send'"),
        ("send", {"port": "hunter2"}, "SETTINGS_INVALID", "`port`"),
        ("send", {"port": 100}, "SETTINGS_INVALID", "`port` setting must be 1 to 99"),
        ("send", {"wait": -1}, "SETTINGS_INVALID", "`wait`"),
    ],
)
def test_a_profile_the_kit_cannot_use_is_refused(
    kits, start, needs, platform, settings, code, said
):
    s = send(kits, start, needs)
    add_profile(s, "p", platform)
    older_settings(s, "p", settings)  # `vault.add` refuses a port that is no number
    e = error(s.dispatch("toolkit.send", profile="p"), code)
    assert said in e.message and "hunter2" not in f"{e.message}{e.hint}"


def test_a_wrong_setting_is_refused_when_the_profile_is_made_and_changed(kits, start):
    s = send(kits, start, interface=OWN + '\nsettings = { port = "port_number" }')
    given = {"name": "p", "platform": "send"}
    for settings, near in (({"hots": "hunter2"}, "`host`"), ({"port_numbr": 7}, "`port_number`")):
        e = error(s.dispatch("vault.add", **given, settings=settings), "SETTINGS_INVALID")
        assert f"Did you mean {near}? Settings: host, port_number, wait." in e.hint
        assert "hunter2" not in f"{e.message}{e.hint}"
    assert ok(s.dispatch("vault.list")).report["profiles"] == []

    add_profile(s, "p", "send", settings={"host": "h", "port_number": 7})
    e = error(s.dispatch("vault.edit", name="p", settings={"hots": "x"}), "SETTINGS_INVALID")
    assert "`host`" in e.hint
    ok(s.dispatch("vault.edit", name="p", settings={"hots": None, "host": "b"}))
    assert ok(s.dispatch("toolkit.send", profile="p")).report["host"] == "b"


def test_a_setting_is_the_text_or_the_number_that_the_kit_says(kits, start):
    s = send(kits, start)
    add_profile(s, "p", "send", settings={"host": 2026, "port": "7", "wait": 2})
    kept = ok(s.dispatch("vault.show", name="p")).report["settings"]
    assert kept == {"host": "2026", "port": 7, "wait": 2}  # `wait` may be 2.5: as it was typed


def test_a_setting_the_kit_has_no_more_is_refused_at_the_call(kits, start):
    s = send(kits, start, script=SEND.replace("host:", "server:").replace(".host", ".server"))
    add_profile(s, "p", "send", settings={"server": "h"})
    file = kits / "toolkit/utils/send/send.py"
    text = file.read_text(encoding="utf-8")
    text = text.replace("server:", "host:").replace(".server", ".host")
    file.write_text(text, encoding="utf-8", newline="\n")
    script._loaded.clear()  # toft started again, with the kit as it is now
    e = error(s.dispatch("toolkit.send", profile="p"), "SETTINGS_INVALID")
    assert "`server`" in e.message
    ok(s.dispatch("vault.edit", name="p", settings={"server": None}))  # the hint's way out
    ok(s.dispatch("toolkit.send", profile="p"))


@pytest.fixture
def shown_kits(kits) -> Path:
    """A checkout toft_kit, which `toolkit.show` asks, finds kits in."""
    (kits / "toolkit" / "tools").mkdir(parents=True)
    (kits / "toolkit" / "pyproject.toml").write_text(
        '[project]\nname = "toft-kit"\n', encoding="utf-8", newline="\n"
    )
    return kits


def test_help_and_show_name_a_kits_settings_and_its_secret(shown_kits, start):
    s = send(shown_kits, start, interface=OWN + '\nsettings = { port = "port_number" }')
    (shown_kits / "toolkit/utils/send/.env").write_text("", encoding="utf-8")
    made = shape_of(kits_of(shown_kits).by_name["send"]).params_cls
    (profile,) = [f for f in dataclasses.fields(made) if f.name == "profile"]
    assert profile.metadata["help"] == (
        "The vault profile (platform send) with the kit's settings (host, port_number, wait) "
        "and its secret (token)."
    )
    shown = ok(s.dispatch("toolkit.show", name="send")).report
    assert [(x["name"], x["type"], x["default"]) for x in shown["settings"]] == [
        ("host", "str", "localhost"),
        ("port_number", "int", "1"),
        ("wait", "float", "1.0"),
    ]
    assert shown["secrets"] == ["token"]


def test_show_says_what_it_can_of_a_kit_whose_script_is_broken(shown_kits, start):
    s = send(shown_kits, start, script="1 / 0")
    (shown_kits / "toolkit/utils/send/.env").write_text("", encoding="utf-8")
    res = ok(s.dispatch("toolkit.show", name="send"))
    assert res.report["settings"] is None
    assert [w.code for w in res.warnings] == ["KIT_BROKEN"]


@PLACES
def test_the_profiles_level_goes_to_what_is_written(kits, start, needs):
    s = send(kits, start, needs)
    add_profile(s, "p", "send", classification="restricted")
    asked = {"profile": "p", "to_scope": "work", "to_name": "o"}
    e = error(s.dispatch("toolkit.send", **asked), "CLASSIFICATION_BLOCKED")
    assert not needs or "profile p, where they are read from" in e.hint  # a plan knows it
    assert ok(s.dispatch("toolkit.send", profile="p")).classification == "restricted"


STRICT = SEND.replace(
    "    token: str",
    """    def __post_init__(self):
        if self.host == "bad":
            raise UtilError("NO_TOKEN", 3, f"no host for {self.token}")
        if self.host == "worse":
            raise ValueError(self.token)

    token: str""",
)


@PLACES
@pytest.mark.parametrize(("host", "code"), [("bad", "NO_TOKEN"), ("worse", "KIT_FAILED")])
def test_what_the_kits_settings_refuse_is_the_kits_error(kits, start, needs, host, code):
    s = send(kits, start, needs, script=STRICT)
    add_profile(s, "p", "send", secret=SECRET, settings={"host": host})
    res = s.dispatch("toolkit.send", profile="p")
    error(res, code)
    if host == "bad":  # what its own error says is shown; a crash's words never are
        assert res.report["said"] == "no host for <redacted>"
    assert SECRET not in as_json(res)
    left_nothing(s, SECRET)


NEEDS = SEND.replace('token: str = field(default="", metadata', "token: str = field(metadata")
NEEDS = NEEDS.replace('host: str = "localhost"', "host: str")


@PLACES
def test_what_has_no_default_needs_a_profile(kits, start, needs):
    s = send(kits, start, needs, script=NEEDS)
    e = error(s.dispatch("toolkit.send"), "PROFILE_REQUIRED")
    assert "host, token" in e.message and "--platform send" in e.hint
    add_profile(s, "bare", "send", settings={"host": "h"})
    error(s.dispatch("toolkit.send", profile="bare"), "NO_SECRET")
    add_profile(s, "half", "send", secret="x")
    assert "`host`" in error(s.dispatch("toolkit.send", profile="half"), "SETTINGS_INVALID").message


TWO = SEND.replace(
    '    token: str = field(default="", metadata={"secret": True})',
    '    token: str = field(default="", metadata={"secret": True})\n'
    '    other: str = field(metadata={"secret": True})',
).replace('"length": len(config.token)', '"length": len(config.token), "o": len(config.other)')


@PLACES
def test_several_secret_fields_take_a_json_secret(kits, start, needs):
    s = send(kits, start, needs, script=TWO)
    both = json.dumps({"token": SECRET, "other": "0th3r-hunter2"})
    add_profile(s, "both", "send", secret=both)
    res = ok(s.dispatch("toolkit.send", profile="both"))
    assert (res.report["length"], res.report["o"]) == (len(SECRET), 13)
    assert "hunter2" not in json.dumps(res.to_dict(), default=str)
    left_nothing(s, SECRET, "0th3r-hunter2")

    ok(s.dispatch("vault.edit", name="both", secret=json.dumps({"other": "0th3r-hunter2"})))
    assert ok(s.dispatch("toolkit.send", profile="both")).report["length"] == 0


NAMED = TWO.replace(
    '        params.out.write_text("sent", encoding="utf-8")',
    """        params.out.write_text("sent", encoding="utf-8")
        (params.out.parent / f"of-{config.other}.txt").write_text("x", encoding="utf-8")""",
)


@PLACES
def test_a_file_named_after_a_secret_is_refused(kits, start, needs):
    """Its name would be in the scope, in every list of it and in the runs that read it."""
    s = send(kits, start, needs, script=NAMED)
    add_profile(s, "p", "send", secret=json.dumps({"token": "t0k3n", "other": SECRET}))
    res = s.dispatch("toolkit.send", profile="p", to_scope="work", to_name="o.txt")
    e = error(res, "KIT_OUTPUT_REFUSED")
    assert "file 2 it wrote has a secret of the profile in its name" in e.message
    assert SECRET not in as_json(res)
    assert tree(folder(s, "work")) == {}
    left_nothing(s, SECRET)


NOT_ONE_EACH = [
    (SECRET, "holds one text"),
    (json.dumps([SECRET]), "holds one text"),
    ("[" * 100_000, "holds one text"),
    (json.dumps({"token": SECRET}), "needs `other`"),
    (json.dumps({"other": 5}), "`other` is none"),
    (json.dumps({"other": "x", SECRET: "x"}), "names 1 other(s)"),
]


@PLACES
def test_a_secret_that_is_not_one_for_each_field_is_not_ready(kits, start, needs):
    s = send(kits, start, needs, script=TWO)
    for number, (secret, said) in enumerate(NOT_ONE_EACH):
        add_profile(s, f"p{number}", "send", secret=secret)
        e = error(s.dispatch("toolkit.send", profile=f"p{number}"), "KIT_NOT_READY")
        assert said in e.message
        assert "one JSON object, with a text for each of token, other" in e.hint
        assert "hunter2" not in f"{e.message}{e.hint}"
    left_nothing(s, SECRET)


def test_settings_with_other_names_are_mapped(kits, start):
    interface = 'writes = true\nplatform = "sqlite"\n[tool.kit.interface.settings]\nhost="path"'
    s = send(kits, start, interface=interface)
    add_profile(s, "p", "sqlite", settings={"path": "x.db"})
    assert ok(s.dispatch("toolkit.send", profile="p")).report["host"] == "x.db"


def test_a_kits_own_platform_is_declared_and_another_plugins_is_not(kits, start):
    make_kit(kits, "send", SEND, interface=OWN)
    make_kit(kits, "lite", SEND, interface='writes = true\nplatform = "sqlite"')
    s = start()
    ok(s.dispatch("toolkit.connector_schema", platform="send"))
    error(s.dispatch("toolkit.connector_schema", platform="sqlite"), "UNKNOWN_PLATFORM")


def test_a_kit_of_no_platform_takes_no_profile(kits, start):
    s = send(kits, start, interface="writes = true")
    put(s, "a", "a")
    assert "profile" in error(s.dispatch("toolkit.send", profile="p"), "INVALID_PARAMS").message

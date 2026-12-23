"""The answers the planner and storage rely on: `vault.resolve`, `vault.secret` and
`vault.secret_env`; hidden, child-only, kept out of run history, and each under the
environment rule (ticket 19, criteria 5 and 6)."""

from __future__ import annotations

import inspect
import json

import pytest

import toft_echo
from toft.core.errors import HandlerError
from toft.runs.catalog import RunCatalog
from toft.session import operations
from toft.testing import MemorySecrets, add_profile, inline_session
from toft.vault.configs import VaultConfig

from .conftest import SECRET, ask, failed, ok, run_rows, session

ANSWERS = [
    ("vault.resolve", {"name": "erp"}),
    ("vault.secret", {"name": "erp"}),
    ("vault.secret_env", {"names": {"ERP": "erp"}}),
]


@pytest.mark.parametrize(("op", "args"), ANSWERS)
def test_an_answer_is_child_only_and_hidden(s, op, args):
    add_profile(s, "erp", "echo", secret=SECRET)
    e = failed(s.dispatch(op, **args), "CHILD_ONLY")
    assert SECRET not in f"{e.message} {e.hint}"
    assert ok(ask(s, op, **args))  # a module may ask
    (info,) = [o for o in operations() if o.name == op]
    assert info.hidden  # not in help, the CLI or the facades


@pytest.mark.parametrize(("op", "args"), ANSWERS)
def test_an_answer_is_child_only_from_the_session_too(s, op, args):
    """A notebook reaches the session's own Dispatcher: `session_call` runs only what the
    session runs for itself, so an answer is CHILD_ONLY there as at the top level."""
    add_profile(s, "erp", "echo", secret=SECRET)
    res = s._own.session_call(op, **args)
    e = failed(res, "CHILD_ONLY")
    assert SECRET not in json.dumps(res.to_dict(), default=str) + repr(res)
    assert SECRET not in f"{e.message} {e.hint}"


@pytest.mark.parametrize(("op", "args"), ANSWERS)
def test_an_answer_keeps_no_report_key_in_run_history(s, op, args):
    """The ticket: resolve, secret and secret_env keep nothing of their report."""
    add_profile(s, "erp", "echo", secret=SECRET, settings={"host": "db1-marker"})
    ok(ask(s, op, **args))
    with RunCatalog.for_tenant(s.context) as cat:
        (row,) = cat.query("SELECT * FROM runs WHERE operation = ?", (op,))
    text = json.dumps(row, default=str)
    assert SECRET not in text and "db1-marker" not in text and "ERP_" not in text
    assert json.loads(row["result_json"]).get("report", {}) == {}


@pytest.mark.parametrize(
    ("op", "args"),
    [
        ("vault.resolve", {"name": "personal:erp"}),
        ("vault.secret", {"name": "personal:erp"}),
        ("vault.secret_env", {"names": {"ERP": "personal:erp"}}),
    ],
)
@pytest.mark.parametrize("there", [True, False])
def test_a_tenant_s_call_uses_no_profile_of_personal_s(s, op, args, there):
    """By the name's form alone, so it says nothing of what personal has."""
    if there:
        with session("personal") as mine:
            add_profile(mine, "erp", "echo", secret=SECRET)
            failed(ask(mine, op, **args), "PROFILE_NOT_FOUND")  # its own has no such name
    e = failed(ask(s, op, **args), "PERSONAL_NOT_COPIED")
    assert e.category == "PERMISSION" and "`personal:erp`" in e.message
    assert SECRET not in f"{e.message} {e.hint}"
    for command in (
        "toft vault add erp --platform PLATFORM",
        "toft --tenant personal vault export --path FILE",
        "toft vault import --path FILE --on-conflict skip",
    ):
        assert command in e.hint


def test_resolve_and_secret_answer_shapes(s):
    add_profile(s, "erp", "echo", secret=SECRET, settings={"host": "db1"}, connector={"retries": 3})
    add_profile(s, "plain", "echo")
    assert ok(ask(s, "vault.resolve", name="erp")) == {
        "platform": "echo",
        "settings": {"host": "db1"},
        "connector": {"retries": 3},
        "classification": "internal",
        "environment": None,
        "has_secret": True,  # whether it has one, for a plan to refuse one without
    }
    assert ok(ask(s, "vault.resolve", name="plain"))["has_secret"] is False
    assert ok(ask(s, "vault.secret", name="erp")) == {"secret": SECRET}
    assert ok(ask(s, "vault.secret", name="plain")) == {"secret": None}  # never had one
    failed(ask(s, "vault.secret", name="nope"), "PROFILE_NOT_FOUND")
    assert SECRET not in run_rows(s)


def test_secret_unavailable_when_the_store_lost_it():
    secrets = MemorySecrets()
    with session(secrets=secrets) as s:
        add_profile(s, "erp", "echo", secret=SECRET)
        secrets.entries.clear()  # e.g. removed with the keyring's own tool
        for res in (
            ask(s, "vault.secret", name="erp"),
            ask(s, "vault.secret_env", names={"ERP": "erp"}),
        ):
            e = failed(res, "SECRET_UNAVAILABLE")
            assert e.hint.startswith("Set it again: toft vault edit erp --secret -")


def test_secret_env_gives_names_in_the_report_and_values_in_the_value(s):
    add_profile(s, "fx", "echo", secret=SECRET, settings={"host": "db1", "port": 5, "ssl": False})
    add_profile(s, "plain", "echo", settings={"service_name": "x"})
    res = ask(s, "vault.secret_env", names={"FX": "fx", "PLAIN": "plain"})
    assert ok(res) == {"names": ["FX_HOST", "FX_PORT", "FX_SECRET", "FX_SSL", "PLAIN_SERVICE_NAME"]}
    assert res.value == {
        "FX_HOST": "db1",
        "FX_PORT": "5",
        "FX_SECRET": SECRET,
        "FX_SSL": "false",
        "PLAIN_SERVICE_NAME": "x",  # and no PLAIN_SECRET: that profile has none
    }
    assert SECRET not in run_rows(s)


def test_secret_env_refuses_a_variable_two_profiles_would_give(s):
    add_profile(s, "fx", "echo", settings={"x_user": "VAL-ONE"})
    add_profile(s, "wh", "echo", secret=SECRET, settings={"user": "VAL-TWO"})
    res = ask(s, "vault.secret_env", names={"API": "fx", "API_X": "wh"})
    e = failed(res, "SECRET_ENV_CLASH")
    assert "API_X_USER" in e.message and "'fx'" in e.message and "'wh'" in e.message
    assert "prefix" in e.hint
    text = json.dumps(res.to_dict()) + repr(res)
    assert "VAL-ONE" not in text and "VAL-TWO" not in text and SECRET not in text
    assert SECRET not in run_rows(s)


# the session's environment against the profile's tag: resolves, or refused
MATRIX = [
    (None, None, True),
    (None, "prod", False),
    ("dev", None, True),
    ("dev", "dev", True),
    ("dev", "prod", False),
    ("prod", "prod", True),
]


@pytest.mark.parametrize(("environment", "tag", "resolves"), MATRIX)
def test_environment_resolution_matrix(environment, tag, resolves):
    secrets = MemorySecrets()
    with session(secrets=secrets) as admin:
        add_profile(admin, "erp", "echo", secret=SECRET, environment=tag)
    with session(environment=environment, secrets=secrets) as s:
        assert s.context.environment == environment
        results = [
            ask(s, "vault.resolve", name="erp"),
            ask(s, "vault.secret", name="erp"),
            ask(s, "vault.secret_env", names={"ERP": "erp"}),
        ]
        for res in results:
            if resolves:
                ok(res)
                continue
            e = failed(res, "PROFILE_WRONG_ENVIRONMENT")
            assert f"--environment {tag}" in e.hint
            assert repr(tag) in e.message
            assert ("has none" in e.message) is (environment is None)
        assert ok(s.dispatch("vault.show", name="erp"))["environment"] == tag  # people see it


def test_inline_session_checks_its_environment_by_the_name_rule():
    with pytest.raises(HandlerError) as refused:
        inline_session(environment="Prod!")
    assert refused.value.code == "INVALID_NAME"


def test_inline_session_sets_the_vaults_store_one_way():
    """By the vault's config, as for toft.init(); with none, a new MemorySecrets."""
    secrets = MemorySecrets()
    with inline_session(modules=(toft_echo.MODULE,), vault=VaultConfig(secret_store=secrets)) as s:
        added = add_profile(s, "erp", "echo", secret=SECRET)
    assert secrets.entries == {("toft/t", added["id"]): SECRET}
    with inline_session(modules=(toft_echo.MODULE,)) as s:  # a store of its own: no keyring
        assert add_profile(s, "erp2", "echo", secret=SECRET)["has_secret"] is True
    assert "secrets" not in inspect.signature(inline_session).parameters

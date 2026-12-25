"""Profiles through the Dispatcher: add, edit, show, list, archive; settings and connector checks;
the profile artifact; and that a secret is never in a report, an error or a run (ticket 19,
criteria 1 to 4)."""

from __future__ import annotations

import json

import pytest

from toft.contracts import Status
from toft.testing import MemorySecrets, add_profile

from .conftest import SECRET, failed, ok, run_rows, session


def test_add_show_list_and_archive(s):
    rep = ok(
        s.dispatch(
            "vault.add",
            name="erp-dev",
            platform="echo",
            settings={"host": "db1", "port": 1521, "ssl": True},
            secret=SECRET,
            tag="dev",
            connector={"greeting": "hello"},
        )
    )
    assert (rep["name"], rep["platform"], rep["environment"]) == ("erp-dev", "echo", "dev")
    assert rep["settings"] == {"host": "db1", "port": 1521, "ssl": True}
    assert rep["connector"] == {"greeting": "hello"}
    assert rep["has_secret"] is True and rep["classification"] == "internal"
    assert rep["artifact_id"] and "note" not in rep
    assert ok(s.dispatch("vault.show", name="erp-dev")) == rep
    add_profile(s, "warehouse", "echo", environment="prod")
    listed = ok(s.dispatch("vault.list"))["profiles"]
    assert [(r["name"], r["environment"], r["classification"]) for r in listed] == [
        ("erp-dev", "dev", "internal"),
        ("warehouse", "prod", "confidential"),  # VaultConfig.classification_by_environment
    ]
    assert [r["name"] for r in ok(s.dispatch("vault.list", tag="prod"))["profiles"]] == [
        "warehouse"
    ]
    gone = ok(s.dispatch("vault.archive", name="erp-dev"))
    assert gone["name"] == "erp-dev" and gone["archived_at"]
    assert [r["name"] for r in ok(s.dispatch("vault.list"))["profiles"]] == ["warehouse"]
    e = failed(s.dispatch("vault.show", name="erp-dev"), "PROFILE_ARCHIVED")
    assert "toft vault add erp-dev --platform echo" in e.hint
    found = ok(s.dispatch("artifacts.find", type="profile", status="all"))["artifacts"]
    assert {(a["name"], a["status"]) for a in found} == {
        ("erp-dev", "archived"),
        ("warehouse", "active"),
    }


def test_an_archive_can_name_the_very_profile_it_is_for(s):
    """Who saw it before another took its name says yes to neither."""
    old = add_profile(s, "erp", "echo")["id"]
    ok(s.dispatch("vault.archive", name="erp", id=old))
    new = add_profile(s, "erp", "echo")["id"]
    e = failed(s.dispatch("vault.archive", name="erp", id=old), "PROFILE_CHANGED")
    assert "toft vault show erp" in (e.hint or "")
    assert ok(s.dispatch("vault.show", name="erp"))["id"] == new
    ok(s.dispatch("vault.archive", name="ERP", id=new))


def test_the_profile_artifact_has_the_profiles_classification(s):
    rep = add_profile(s, "erp", "echo", environment="prod")
    artifact = ok(s.dispatch("artifacts.get", id=rep["artifact_id"]))
    assert (artifact["type"], artifact["name"]) == ("profile", "erp")
    assert artifact["classification"] == "confidential"


def test_a_profile_without_a_secret_says_how_to_give_one(s):
    rep = ok(s.dispatch("vault.add", name="plain", platform="echo"))
    assert rep["has_secret"] is False
    assert "toft vault edit plain --secret -" in rep["note"]


def test_names_that_differ_only_in_case_are_one_name(s):
    """As artifacts compare names: `Erp` is taken while `erp` is active, and the error names
    the one here, with no hint that would archive it for a name it does not have."""
    add_profile(s, "erp", "echo")
    e = failed(s.dispatch("vault.add", name="Erp", platform="echo"), "PROFILE_EXISTS")
    assert "`erp`" in e.message and "`Erp`" in e.message
    assert "vault edit erp" in e.hint and "archive" not in e.hint
    assert ok(s.dispatch("vault.show", name="ERP"))["name"] == "erp"  # any case finds it
    assert [p["name"] for p in ok(s.dispatch("vault.list"))["profiles"]] == ["erp"]


def test_add_refuses_a_taken_name_and_a_bad_one(s):
    add_profile(s, "erp", "echo")
    e = failed(s.dispatch("vault.add", name="erp", platform="echo"), "PROFILE_EXISTS")
    assert "vault edit erp" in e.hint and "vault archive erp" in e.hint
    e = failed(s.dispatch("vault.add", name="no spaces", platform="echo"), "INVALID_NAME")
    assert "no spaces" not in e.message  # what was typed may be anything: never repeated
    failed(s.dispatch("vault.add", name="x", platform="echo", tag="Prod!"), "INVALID_NAME")
    e = failed(s.dispatch("vault.add", name="x", platform="echo", secret=""), "INVALID_PARAMS")
    assert "--secret" in e.hint
    e = failed(s.dispatch("vault.add", name="x", platform="echo", classification="secret"),
               "INVALID_PARAMS")  # fmt: skip
    assert "restricted" in e.hint


def test_a_name_is_free_again_after_archive_with_a_new_id():
    secrets = MemorySecrets()
    with session(secrets=secrets) as s:
        old = add_profile(s, "erp", "echo", secret="old-one")
        ok(s.dispatch("vault.archive", name="erp"))
        new = add_profile(s, "erp", "echo", secret="new-one")
    assert new["id"] != old["id"] and new["artifact_id"] != old["artifact_id"]
    # archive deleted the old entry (nothing reads an archived profile's secret); each entry
    # is keyed by its own profile's id, under the tenant's service
    assert secrets.entries == {("toft/t", new["id"]): "new-one"}


def test_unknown_profile_has_a_close_name(s):
    add_profile(s, "warehouse", "echo")
    e = failed(s.dispatch("vault.show", name="warehose"), "PROFILE_NOT_FOUND")
    assert "`warehouse`" in e.hint and "toft vault list" in e.hint


SECRET_NAMES = (
    *("password", "PWD", "passwd", "secret", "secret_key", "Secret2", "PGPASSWORD"),
    *("passphrase", "token", "access_token", "API_KEY", "apikey", "private_key", "PrivateKey"),
    *("credential", "Credentials", "client_secret", "sig", "auth"),
)


@pytest.mark.parametrize("key", SECRET_NAMES)
def test_secret_in_settings_is_refused_naming_the_key_never_the_value(s, key):
    edited = add_profile(s, "edited", "echo")["name"]
    for res in (
        s.dispatch("vault.add", name="erp", platform="echo", settings={key: SECRET}),
        s.dispatch("vault.edit", name=edited, settings={key: SECRET}),
    ):
        e = failed(res, "SECRET_IN_SETTINGS")
        assert key in e.message and "--secret" in e.hint
        assert SECRET not in json.dumps(res.to_dict()) + repr(res)
    assert SECRET not in run_rows(s)


@pytest.mark.parametrize("key", SECRET_NAMES)
def test_a_secret_name_deep_in_a_param_is_redacted_in_run_history(s, key):
    """The run is recorded though the connector check refuses it: it keeps the connector's
    names only, so no value reaches it, at any depth."""
    connector = {"options": [{"user": "reader", key: SECRET}]}
    res = s.dispatch("vault.add", name="erp", platform="echo", connector=connector)
    assert res.status is Status.FAILED
    rows = run_rows(s)
    assert SECRET not in rows and "reader" not in rows
    assert '\\"connector\\": [\\"options\\"]' in rows


def test_settings_take_scalars_and_plain_names(s):
    e = failed(
        s.dispatch("vault.add", name="x", platform="echo", settings={"hosts": ["a", "b"]}),
        "INVALID_PARAMS",
    )
    assert "hosts" in e.message
    e = failed(
        s.dispatch("vault.add", name="x", platform="echo", settings={"service-name": "a"}),
        "INVALID_PARAMS",
    )
    # a name typed wrong may be a value typed in the wrong place: never repeated
    assert "service-name" not in e.message + e.hint and "<PREFIX>_<SETTING>" in e.hint


def test_two_setting_names_differing_only_in_case_clash(s):
    e = failed(
        s.dispatch("vault.add", name="x", platform="echo", settings={"Host": "a", "host": "b"}),
        "SETTING_NAME_CLASH",
    )
    assert "`Host` and `host`" in e.message and "<PREFIX>_HOST" in e.hint
    add_profile(s, "erp", "echo", settings={"host": "a"})
    failed(s.dispatch("vault.edit", name="erp", settings={"HOST": "b"}), "SETTING_NAME_CLASH")
    rep = ok(s.dispatch("vault.edit", name="erp", settings={"host": None, "HOST": "b"}))
    assert rep["settings"] == {"HOST": "b"}  # a rename: the old name removed in the same edit


def test_connector_values_validated_via_schema_op(s):
    rep = ok(
        s.dispatch(
            "vault.add", name="good", platform="echo", connector={"greeting": "yo", "retries": 2}
        )
    )
    assert rep["connector"] == {"greeting": "yo", "retries": 2}
    res = s.dispatch("vault.add", name="bad", platform="echo", connector={"greting": "yo"})
    e = failed(res, "INVALID_CONFIG")
    assert "`greeting`" in e.hint  # the core's close name, never the key given
    assert "greting" not in f"{e.message} {e.hint}"
    res = s.dispatch("vault.add", name="bad", platform="echo", connector={"retries": "x"})
    failed(res, "INVALID_CONFIG")
    assert [r["name"] for r in ok(s.dispatch("vault.list"))["profiles"]] == ["good"]
    # the check ran as a child of vault, in the module that owns the platform
    assert '"echo.connector_schema"' in run_rows(s)
    # edit checks the merged values too
    failed(s.dispatch("vault.edit", name="good", connector={"retries": "many"}), "INVALID_CONFIG")
    rep = ok(s.dispatch("vault.edit", name="good", connector={"retries": None}))
    assert rep["connector"] == {"greeting": "yo"} and rep["changed"] == ["connector"]


def test_an_unowned_platform_names_the_owned_ones(s):
    e = failed(s.dispatch("vault.add", name="x", platform="ecco"), "PROFILE_PLATFORM_UNOWNED")
    assert "Did you mean `echo`?" in e.hint
    assert {"echo", "oracle"} <= set(e.hint.partition("Platforms here: ")[2].split(", "))
    assert "--platform" in e.hint  # how to list them: Tab completes them there
    assert "vault edit" not in e.hint  # no profile x, and edit changes no platform
    assert ok(s.dispatch("vault.list"))["profiles"] == []


def test_a_local_profile_is_refused_with_where_local_files_go(s):
    e = failed(s.dispatch("vault.add", name="drop", platform="local"), "PLATFORM_REMOVED")
    assert "toft storage copy-in SCOPE PATH" in e.hint


def test_edit_merges_settings_and_changes_the_secret():
    secrets = MemorySecrets()
    with session(secrets=secrets) as s:
        old = add_profile(s, "erp", "echo", settings={"host": "db1", "port": 1})
        rep = ok(
            s.dispatch(
                "vault.edit", name="erp", settings={"host": "db2", "port": None}, secret=SECRET
            )
        )
        assert rep["settings"] == {"host": "db2"} and rep["has_secret"] is True
        assert rep["changed"] == ["secret", "settings"]
        assert rep["id"] == old["id"] and rep["updated_at"] >= old["updated_at"]
        assert secrets.entries == {("toft/t", old["id"]): SECRET}
        e = failed(s.dispatch("vault.edit", name="erp"), "INVALID_PARAMS")
        assert "--settings host=db2" in e.hint
        e = failed(s.dispatch("vault.edit", name="erp", secret=""), "INVALID_PARAMS")
        assert "keep" in e.hint and "without one" not in e.hint  # edit can't remove one
        assert SECRET not in run_rows(s)


def test_edit_keeps_what_is_not_given(s):
    old = add_profile(
        s, "erp", "echo", settings={"host": "db1"}, connector={"retries": 2}, environment="dev"
    )
    rep = ok(s.dispatch("vault.edit", name="erp", settings={"port": 1521}))
    assert rep["settings"] == {"host": "db1", "port": 1521}
    assert (rep["connector"], rep["environment"]) == ({"retries": 2}, "dev")
    for kept in ("classification", "artifact_id", "has_secret"):
        assert rep[kept] == old[kept], kept


def test_an_edit_reports_only_what_it_changed(s):
    add_profile(s, "d1", "echo", settings={"host": "db1"})
    assert ok(s.dispatch("vault.edit", name="d1", tag=""))["changed"] == []  # untagged already
    assert ok(s.dispatch("vault.edit", name="d1", settings={"host": "db1"}))["changed"] == []
    rep = ok(s.dispatch("vault.edit", name="d1", classification="internal", settings={"p": 1}))
    assert rep["changed"] == ["settings"]  # internal it was


def test_a_new_tag_raises_the_classification_never_lowers_it(s):
    add_profile(s, "erp", "echo")
    rep = ok(s.dispatch("vault.edit", name="erp", tag="prod"))
    assert (rep["environment"], rep["classification"]) == ("prod", "confidential")
    assert rep["changed"] == ["classification", "environment"]
    artifact = ok(s.dispatch("artifacts.get", id=rep["artifact_id"]))
    assert artifact["classification"] == "confidential"
    rep = ok(s.dispatch("vault.edit", name="erp", tag="dev"))  # dev rates internal: kept
    assert (rep["environment"], rep["classification"]) == ("dev", "confidential")
    assert rep["changed"] == ["environment"]  # only what changed
    rep = ok(s.dispatch("vault.edit", name="erp", tag=""))
    assert (rep["environment"], rep["classification"]) == (None, "confidential")
    rep = ok(s.dispatch("vault.edit", name="erp", classification="internal"))
    assert rep["classification"] == "internal"
    assert ok(s.dispatch("artifacts.get", id=rep["artifact_id"]))["classification"] == "internal"


def test_a_tag_the_config_does_not_name_rates_internal(s):
    assert add_profile(s, "erp", "echo", environment="staging")["classification"] == "internal"
    assert (
        add_profile(s, "set", "echo", environment="prod", classification="restricted")[
            "classification"
        ]
        == "restricted"
    )


def test_a_failed_register_undoes_the_profile_and_its_secret():
    secrets = MemorySecrets()
    with session(secrets=secrets) as s:
        add_profile(s, "taken", "echo")
        ok(s.dispatch("vault.archive", name="taken"))
        # its artifact made active again: the next register of that name is refused
        (art,) = ok(s.dispatch("artifacts.find", type="profile", status="all"))["artifacts"]
        ok(s.dispatch("artifacts.set_status", id=art["id"], status="active"))
        res = s.dispatch("vault.add", name="taken", platform="echo", secret=SECRET)
        assert res.status is Status.FAILED and res.errors[0].hint
        assert ok(s.dispatch("vault.list"))["profiles"] == []
        assert secrets.entries == {}  # the stored secret was undone too
        found = ok(s.dispatch("artifacts.find", type="profile", status="all"))["artifacts"]
        assert [a["id"] for a in found] == [art["id"]]  # no second artifact
        assert SECRET not in json.dumps(res.to_dict()) and SECRET not in run_rows(s)


def test_last_names_the_newest_profile(s):
    add_profile(s, "first", "echo")
    add_profile(s, "second", "echo")
    assert ok(s.dispatch("vault.show", name="@last"))["name"] == "second"
    # reads touch nothing, as storage.show: @last never moves on a read
    assert ok(s.dispatch("vault.show", name="first"))["name"] == "first"
    assert ok(s.dispatch("vault.show", name="@last"))["name"] == "second"
    ok(s.dispatch("vault.edit", name="first", settings={"host": "db2"}))  # a change does
    assert ok(s.dispatch("vault.show", name="@last"))["name"] == "first"


def test_profile_secret_never_in_output_or_runs(s):
    results = [
        s.dispatch("vault.add", name="erp", platform="echo", secret=SECRET, settings={"h": 1}),
        s.dispatch("vault.show", name="erp"),
        s.dispatch("vault.list"),
        s.dispatch("vault.edit", name="erp", secret=SECRET + "-2"),
        s.dispatch("vault.add", name="erp", platform="echo", secret=SECRET),  # fails: exists
        s.dispatch("vault.add", name="x", platform="ecco", secret=SECRET),  # fails: unowned
        s.dispatch("vault.archive", name="erp"),
    ]
    for res in results:
        text = json.dumps(res.to_dict(), default=str) + repr(res)
        assert SECRET not in text
        assert all(SECRET not in f"{i.message} {i.hint}" for i in (*res.errors, *res.warnings))
    assert SECRET not in run_rows(s)


def test_a_list_of_a_level_without_profiles_makes_no_catalog(s):
    from toft.core.tenant import toft_home

    listed = s.dispatch("vault.list")
    assert ok(listed)["profiles"] == [] and listed.metrics["profiles"] == 0
    failed(s.dispatch("vault.list", tag="no such one!"), "INVALID_NAME")
    assert not list(toft_home().rglob("vault.sqlite"))

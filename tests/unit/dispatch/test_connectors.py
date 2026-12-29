"""Connector configs: the core `<module>.connector_schema` operation, who owns a platform, and
the rule that every connector field has a default."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from toft.contracts import Status
from toft.core.config import ConnectorConfig, ModuleConfig, ProfileForm, ProfileSetting
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import (
    Dispatcher,
    ModuleSpec,
    NullRunStore,
    connector_schema_handler,
    platform_owner,
)


@dataclass(frozen=True, kw_only=True)
class FakeOracle(ConnectorConfig):
    service: str = field(default="ORCL", metadata={"help": "The service name."})
    port: int = field(default=1521, metadata={"help": "The listener's port."})
    tags: tuple[str, ...] = ()

    @classmethod
    def profile_form(cls):
        return ProfileForm(
            settings=(ProfileSetting("dsn", "Where it is.", example="db1/ORCL", required=True),),
            more=(ProfileSetting("host", "Instead of dsn.", stands_for=("dsn",)),),
            secret="the password",
        )


@dataclass(frozen=True, kw_only=True)
class FakePostgres(ConnectorConfig):
    sslmode: str = "prefer"

    @classmethod
    def profile_settings(cls):
        return {"host": "The server.", "user": ""}


@dataclass(frozen=True, kw_only=True)
class FakeKey(ConnectorConfig):
    """A profile on it is only a secret."""

    @classmethod
    def profile_settings(cls):
        return {}


DB = ModuleSpec(
    "fakedb",
    ModuleConfig,
    (connector_schema_handler("fakedb"),),
    connector_configs={"key": FakeKey, "oracle": FakeOracle, "postgres": FakePostgres},
)
MAIL = ModuleSpec(
    "fakemail",
    ModuleConfig,
    (connector_schema_handler("fakemail"),),
    connector_configs={"ews": FakePostgres},
)


def dispatcher() -> Dispatcher:
    acme = TenantContext.at(toft_home(), "acme")
    (acme.root / "catalogs").mkdir(parents=True, exist_ok=True)
    d = Dispatcher(acme, {}, NullRunStore())
    for spec in (DB, MAIL):
        d.register(spec)
    return d


def schema(**params):
    with dispatcher() as d:
        return d.dispatch("fakedb.connector_schema", **params)


def test_the_operation_is_hidden_read_only_and_runs_in_main():
    with dispatcher() as d:
        (info,) = [o for o in d.operations() if o.name == "fakedb.connector_schema"]
    assert info.module == "fakedb"
    assert (info.safety_tier, info.runs_in, info.hidden) == ("S0", "main", True)
    assert info.handler.reads_only
    assert info.help


def test_it_lists_the_fields_of_a_platform():
    res = schema(platform="oracle")
    assert res.status is Status.SUCCESS, res.errors
    assert res.report["platform"] == "oracle"
    assert res.report["fields"] == [
        {"name": "service", "type": "str", "default": "ORCL", "help": "The service name."},
        {"name": "port", "type": "int", "default": 1521, "help": "The listener's port."},
        {"name": "tags", "type": "tuple[str, ...]", "default": [], "help": ""},
    ]


def test_good_values_pass_where_the_class_lives():
    res = schema(platform="oracle", values={"service": "ERP", "port": 1522, "tags": ["a"]})
    assert res.status is Status.SUCCESS, res.errors
    assert res.report["platform"] == "oracle"


@pytest.mark.parametrize(
    ("values", "says"),
    [
        ({"service": "ERP", "prot": 1}, "Did you mean `port`?"),
        ({"service": "ERP", "port": "x"}, "expected int"),
        ({"tags": "a"}, "tags"),
    ],
)
def test_bad_values_are_invalid_config_with_the_cores_hint(values, says):
    res = schema(platform="oracle", values=values)
    assert res.status is Status.FAILED
    (e,) = res.errors
    assert e.code == "INVALID_CONFIG"
    assert says in f"{e.message} {e.hint}"


def test_a_platform_may_say_the_settings_its_profiles_take():
    res = schema(platform="postgres", settings={"host": "db1"})
    assert res.status is Status.SUCCESS, res.errors
    assert res.report["settings"] == [
        {"name": "host", "help": "The server."},
        {"name": "user", "help": ""},
    ]
    said_nothing = schema(platform="oracle", settings={"anything": 1})
    assert said_nothing.status is Status.SUCCESS and "settings" not in said_nothing.report


@pytest.mark.parametrize(
    ("platform", "says"),
    [
        ("postgres", "Did you mean `host`? Settings: host, user."),
        ("key", "A profile on key takes no settings, only its secret"),
    ],
)
def test_a_setting_no_profile_of_the_platform_takes_is_refused(platform, says):
    (e,) = schema(platform=platform, settings={"hots": "hunter2"}).errors
    assert e.code == "SETTINGS_INVALID" and "`hots`" in e.message and says in e.hint
    assert "hunter2" not in f"{e.message}{e.hint}"


def test_an_unknown_platform_names_the_modules_own_with_a_close_one():
    res = schema(platform="oracel")
    (e,) = res.errors
    assert e.code == "UNKNOWN_PLATFORM" and "oracel" in e.message
    assert "Did you mean `oracle`?" in e.hint and "postgres" in e.hint


def test_the_owner_of_a_platform():
    with dispatcher() as d:
        assert platform_owner(d.modules(), "oracle", "erp").name == "fakedb"
        assert platform_owner(d.modules(), "ews", "mail").name == "fakemail"


def test_a_platform_another_module_owns_is_refused_at_register():
    """Its profiles have one plugin's settings, feature and probe: two owners would each
    refuse the other's."""
    second = ModuleSpec(
        "second",
        ModuleConfig,
        (connector_schema_handler("second"),),
        connector_configs={"fresh": FakePostgres, "ews": FakePostgres},
    )
    with dispatcher() as d:
        with pytest.raises(HandlerError) as e:
            d.register(second)
        assert e.value.code == "PLATFORM_EXISTS"
        for word in ("'second'", "'ews'", "'fakemail'"):
            assert word in e.value.message
        assert "`fakemail`" in e.value.hint and "a platform of its own" in e.value.hint
        assert [s.name for s in d.modules()] == ["fakedb", "fakemail"]  # nothing registered
        with pytest.raises(HandlerError):
            platform_owner(d.modules(), "fresh", "x")


def test_an_unowned_platform_names_the_owned_ones():
    with dispatcher() as d, pytest.raises(HandlerError) as e:
        platform_owner(d.modules(), "oracel", "erp")
    assert e.value.code == "PROFILE_PLATFORM_UNOWNED"
    assert "erp" in e.value.message and "oracel" in e.value.message
    assert "Did you mean `oracle`?" in e.value.hint
    assert "ews, key, oracle, postgres" in e.value.hint
    with pytest.raises(HandlerError) as e:
        platform_owner([], "oracle", "erp")
    assert e.value.code == "PROFILE_PLATFORM_UNOWNED" and "Platforms here" not in e.value.hint


def test_the_old_local_platform_says_where_local_files_go_unless_a_plugin_provides_it():
    with dispatcher() as d, pytest.raises(HandlerError) as e:
        platform_owner(d.modules(), "local", "drop")
    assert (e.value.code, e.value.category) == ("PLATFORM_REMOVED", ErrorCategory.UNSUPPORTED)
    assert "'drop'" in e.value.message and "toft storage copy-in SCOPE PATH" in e.value.hint
    disk = ModuleSpec("disk", ModuleConfig, (), connector_configs={"local": ConnectorConfig})
    assert platform_owner([disk], "local", "drop") is disk


@dataclass(frozen=True, kw_only=True)
class NeedsHost(ConnectorConfig):
    host: str = field(metadata={"help": "A connection detail: it belongs in settings."})
    user: str
    port: int = 1


def test_a_connector_field_without_a_default_is_refused_at_register():
    """A connector config is tuning knobs a profile may leave out; connection details go in
    the profile's settings. So every field has a default, checked when a module registers."""
    spec = ModuleSpec(
        "needy",
        ModuleConfig,
        (connector_schema_handler("needy"),),
        connector_configs={"needy": NeedsHost},
    )
    d = Dispatcher(None, {}, NullRunStore())
    with d, pytest.raises(HandlerError) as e:
        d.register(spec)
    assert e.value.code == "CONNECTOR_FIELD_WITHOUT_DEFAULT"
    assert "`host`, `user`" in e.value.message and "needy" in e.value.message
    assert "default" in e.value.hint and "settings" in e.value.hint
    assert [s.name for s in d.modules()] == []  # nothing registered


def test_a_module_with_connector_configs_and_no_connector_schema_is_refused_at_register():
    """The vault tests a profile's connector values through `<module>.connector_schema`: a
    module that provides a platform without it is refused when it registers, not at the
    first vault.add."""
    bare = ModuleSpec("bare", ModuleConfig, (), connector_configs={"bareplat": FakePostgres})
    d = Dispatcher(None, {}, NullRunStore())
    with d, pytest.raises(HandlerError) as e:
        d.register(bare)
    assert e.value.code == "CONNECTOR_SCHEMA_MISSING"
    assert "bare.connector_schema" in e.value.message and "bareplat" in e.value.message
    assert "toft.dispatch.connector_schema_handler('bare')" in e.value.hint
    assert [s.name for s in d.modules()] == []  # nothing registered


def test_a_form_asks_for_what_the_platform_says_its_profiles_take():
    # the console's forms are made from it; `profile_settings` alone refuses a setting
    form = schema(platform="oracle").report["form"]
    assert form["secret"] == "the password"
    dsn = {"name": "dsn", "help": "Where it is.", "example": "db1/ORCL", "required": True}
    host = {"name": "host", "help": "Instead of dsn.", "example": "", "required": False}
    assert form["settings"] == [dsn | {"stands_for": [], "number": False}]
    assert form["more"] == [host | {"stands_for": ["dsn"], "number": False}]


def test_a_platform_that_only_names_its_settings_has_a_form_of_them():
    form = schema(platform="postgres").report["form"]
    assert [(s["name"], s["help"]) for s in form["settings"]] == [
        ("host", "The server."),
        ("user", ""),
    ]
    assert form["secret"] == "a password, a key or a token" and form["more"] == []
    assert {s["number"] for s in form["settings"]} == {None}  # it doesn't say what each one is
    assert schema(platform="key").report["form"]["settings"] == []

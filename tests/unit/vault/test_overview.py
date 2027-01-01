"""What a page that lists profiles says of them: `vault.overview`, `vault.named_by` and
`vault.forms`. Each only reads, leaves no run, and asks the keyring nothing."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import pytest

from toft.contracts import ExecutionResult
from toft.core.config import ConnectorConfig, ModuleConfig, ProfileForm, ProfileSetting
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.tenant import toft_home
from toft.dispatch import Handler, ModuleSpec, Outcome, Request, connector_schema_handler
from toft.dispatch.profiles import NAMED_SHOWN, NamesProfile, Naming, Unread
from toft.runs.latest import LatestRuns
from toft.session import Session
from toft.testing import MemorySecrets, add_profile, clock_at, inline_session

from .conftest import SECRET, failed, ok, run_rows, session


@dataclass(frozen=True, kw_only=True)
class FileConfig(ConnectorConfig):
    """A platform whose profiles have no secret."""

    @classmethod
    def profile_form(cls):
        path = ProfileSetting("path", "Where the file is.", "C:/a.db", required=True)
        return ProfileForm(settings=(path,), secret=None)


@dataclass(frozen=True, kw_only=True)
class BadConfig(ConnectorConfig):
    """One whose probe says what is wrong."""

    tries: int = field(default=1, metadata={"help": "How often."})


@dataclass(frozen=True, kw_only=True)
class ProbeParams(Params):
    profile: str


class Probe(Handler):
    name = "filesys.probe"
    module = "filesys"
    params_cls = ProbeParams
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        raise HandlerError(ErrorCategory.EXTERNAL, "UNREACHABLE", "no answer", "Look again.")


FILES = ModuleSpec(
    "filesys",
    ModuleConfig,
    (connector_schema_handler("filesys"), Probe),
    connector_configs={"file": FileConfig, "bad": BadConfig},
)


class Keeps(NamesProfile):
    """A module that keeps things which name a profile."""

    name = "keeps.names_profile"
    module = "keeps"
    kept: tuple[Naming, ...] = ()

    def naming(self, profile: str):
        return [one for one in self.kept if profile == "erp"]


class Breaks(NamesProfile):
    name = "breaks.names_profile"
    module = "breaks"

    def naming(self, profile: str):
        raise HandlerError(ErrorCategory.UNSUPPORTED, "CATALOG_OUTDATED", "it is old", "Open it.")


def keeping(*kept: Naming) -> ModuleSpec:
    return ModuleSpec("keeps", ModuleConfig, (type("Keeps", (Keeps,), {"kept": kept}),))


def overview(s: Session) -> dict[str, dict]:
    return {one["name"]: one for one in read(s, "vault.overview")["profiles"]}


def read(s: Session, operation: str, **params) -> dict:
    result: ExecutionResult = s.read(operation, **params)
    return ok(result)


class NoKeyring(MemorySecrets):
    """A store that nothing may read."""

    def get(self, service: str, name: str) -> str | None:
        raise AssertionError("a page asked the keyring")


@pytest.fixture
def s():
    with session(modules=(FILES,)) as opened:
        yield opened


def test_each_profile_is_told_with_its_settings_and_never_its_secret(s):
    given = {"settings": {"host": "db1"}, "connector": {"greeting": "yo"}, "tag": "prod"}
    ok(s.dispatch("vault.add", name="erp", platform="echo", secret=SECRET, **given))
    one = overview(s)["erp"]
    assert one.pop("id") and one.pop("created_at") == one.pop("updated_at")
    assert one.pop("artifact_id") == ok(s.dispatch("artifacts.get", id="erp"))["id"]
    assert one == {
        "name": "erp",
        "platform": "echo",
        "environment": "prod",
        "classification": "confidential",
        "settings": {"host": "db1"},
        "lacks": [],
        "connector": {"greeting": "yo"},
        "secret": "set",
        "archived_at": None,
        "last_test": None,
        "changed": False,
    }


def test_the_artifact_of_an_archived_profile_is_made_active_by_nobody(s):
    ok(s.dispatch("vault.add", name="erp", platform="echo", secret=SECRET))
    aid = overview(s)["erp"]["artifact_id"]
    active = {"id": aid, "status": "active"}
    ok(s.dispatch("artifacts.set_status", id=aid, status="archived"))  # by hand: it is there still
    assert read(s, "artifacts.whereabouts", id=aid)["state"] == "there"
    ok(s.dispatch("artifacts.set_status", **active))
    ok(s.dispatch("vault.archive", name="erp"))
    said = {"id": aid, "state": "gone", "until": None, "restore": None}
    assert read(s, "artifacts.whereabouts", id=aid) == said
    e = failed(s.dispatch("artifacts.set_status", **active), "ARTIFACT_GONE")
    assert "gone for good" in e.message
    ok(s.dispatch("vault.add", name="erp", platform="echo", secret=SECRET))  # another of the name
    assert read(s, "artifacts.whereabouts", id=aid) == said
    assert "whereabouts" not in run_rows(s)  # what artifacts asks is no run


def test_where_a_profile_is_makes_no_vault(s):
    id_ = "01JF3ZK8Q2N4V6W8Y0A2C4E6G8"
    said = read(s, "vault.whereabouts", ids=[id_], names=["erp"])
    assert (said["ids"][id_]["state"], said["names"]["erp"]["state"]) == ("gone", "gone")
    assert not list(toft_home().rglob("vault.sqlite"))


def test_a_level_without_a_vault_has_no_profiles_and_gets_none(s):
    assert overview(s) == {}
    assert not list(toft_home().rglob("vault.sqlite"))


def test_no_read_of_a_page_asks_the_keyring_or_leaves_a_run():
    secrets = NoKeyring()
    with session(secrets=secrets, modules=(FILES,)) as s:
        add_profile(s, "erp", "echo", secret=SECRET)
        before = run_rows(s)
        read(s, "vault.overview")
        read(s, "vault.named_by", name="erp")
        read(s, "vault.forms")
        assert run_rows(s) == before


def test_what_is_known_of_a_secret(s):
    add_profile(s, "with", "echo", secret=SECRET)
    add_profile(s, "without", "echo")
    add_profile(s, "file", "file")
    add_profile(s, "old", "echo", secret=SECRET)
    add_profile(s, "old-without", "echo")
    for name in ("old", "old-without"):
        ok(s.dispatch("vault.archive", name=name))
    assert {name: one["secret"] for name, one in overview(s).items()} == {
        "with": "set",
        "without": "not_set",
        "file": "needs_none",
        "old": "deleted",
        "old-without": "not_set",
    }


def test_the_settings_that_a_platform_needs_and_a_profile_has_not():
    with session() as s:
        add_profile(s, "bare", "oracle")
        add_profile(s, "half", "oracle", settings={"dsn": "db1/ORCL", "user": ""})
        add_profile(s, "other_way", "oracle", settings={"host": "db1", "service": "ORCL"})
        add_profile(s, "done", "postgres", settings={"host": "a", "database": "b", "user": "c"})
        add_profile(s, "old", "oracle")
        ok(s.dispatch("vault.archive", name="old"))
        assert {name: one["lacks"] for name, one in overview(s).items()} == {
            "bare": ["dsn", "user"],
            "half": ["user"],
            "other_way": ["user"],  # the two stand for dsn, and for nothing else
            "done": [],
            "old": [],
        }


def test_a_history_that_cant_be_read_is_not_said_to_have_no_test(s, monkeypatch):
    add_profile(s, "erp", "echo", secret=SECRET)
    s.dispatch("vault.test", name="erp")
    assert read(s, "vault.overview")["tests_known"] is True

    def broken(self, request):
        raise HandlerError(ErrorCategory.CONFLICT, "BROKEN", "it can't be read", "Mend it.")

    monkeypatch.setattr(LatestRuns, "on_handle", broken)
    said = read(s, "vault.overview")
    assert said["tests_known"] is False and said["profiles"][0]["last_test"] is None


def test_a_secret_the_keyring_lost_is_known_from_the_last_test():
    secrets = MemorySecrets()
    with session(secrets=secrets) as s:
        add_profile(s, "erp", "echo", secret=SECRET)
        secrets.entries.clear()
        assert overview(s)["erp"]["secret"] == "set"  # nobody has asked for it yet
        assert not s.dispatch("vault.test", name="erp").ok
        one = overview(s)["erp"]
        assert (one["secret"], one["last_test"]["code"]) == ("gone", "SECRET_UNAVAILABLE")
        ok(s.dispatch("vault.edit", name="erp", secret=SECRET))
        assert overview(s)["erp"]["secret"] == "set"


def test_the_last_test_is_told_and_that_the_profile_changed_since(s):
    add_profile(s, "erp", "echo", secret=SECRET)
    s.dispatch("vault.test", name="erp")
    run = s.dispatch("vault.test", name="ERP")  # a name is one in any case
    one = overview(s)["erp"]
    assert one["last_test"]["run_id"] == run.run_id
    assert (one["last_test"]["status"], one["last_test"]["code"]) == ("success", None)
    assert one["last_test"]["started_at"] and one["last_test"]["finished_at"]
    assert one["changed"] is False
    ok(s.dispatch("vault.edit", name="erp", settings={"host": "db2"}))
    assert overview(s)["erp"]["changed"] is True
    s.dispatch("vault.test", name="erp")
    assert overview(s)["erp"]["changed"] is False


NINE = datetime(2026, 12, 1, 9, tzinfo=UTC)


@pytest.mark.parametrize("platform", ["echo", "bad"])  # a test that ends well, and one that fails
@pytest.mark.parametrize("later", [0, 3600, -3600])  # as the clock has it
def test_which_came_first_the_test_or_the_change_is_told_whatever_the_clock_says(
    s, platform, later
):
    with clock_at(NINE) as clock:
        add_profile(s, "erp", platform, secret=SECRET)
        s.dispatch("vault.test", name="erp")
        assert overview(s)["erp"]["changed"] is False
        clock.move(seconds=later)
        ok(s.dispatch("vault.edit", name="ERP", settings={"host": "db2"}))
        assert overview(s)["erp"]["changed"] is True
        clock.move(seconds=-later)
        s.dispatch("vault.test", name="erp")
        assert overview(s)["erp"]["changed"] is False


@pytest.mark.parametrize("later", [0, 3600, -3600])
def test_a_test_of_another_is_told_whatever_the_clock_says(s, later):
    with clock_at(NINE) as clock:
        add_profile(s, "erp", "echo", secret=SECRET)
        s.dispatch("vault.test", name="erp")
        ok(s.dispatch("vault.archive", name="erp"))
        clock.move(seconds=later)
        add_profile(s, "erp", "echo")
        ok(s.dispatch("vault.edit", name="erp", settings={"host": "db2"}))
        assert [one["last_test"] for one in read(s, "vault.overview")["profiles"]] == [None, None]
        clock.move(seconds=-later)
        s.dispatch("vault.test", name="erp")
        one, _ = read(s, "vault.overview")["profiles"]  # the archived one is the second
        assert one["last_test"] is not None and one["changed"] is False


@pytest.mark.parametrize("later", [0, 1])
def test_a_profile_that_an_import_put_in_its_place_has_no_test_yet(s, tmp_path, later):
    """The import's run names no profile, and the run that added the old one says nothing of it."""
    given = {"path": str(tmp_path / "v.bin"), "passphrase": "one two three four"}
    with clock_at(NINE) as clock:
        add_profile(s, "erp", "echo", secret=SECRET)
        ok(s.dispatch("vault.export", **given))
        clock.move(seconds=1)
        s.dispatch("vault.test", name="erp")
        clock.move(seconds=later)
        ok(s.dispatch("vault.import", on_conflict="replace", **given))
        new, _ = read(s, "vault.overview")["profiles"]  # the archived one is the second
    assert new["archived_at"] is None and new["last_test"] is None


def test_a_test_that_failed_is_the_last_one_with_its_code(s):
    add_profile(s, "far", "bad", secret=SECRET)
    run = s.dispatch("vault.test", name="far")
    last = overview(s)["far"]["last_test"]
    assert (last["run_id"], last["status"], last["code"]) == (run.run_id, "failed", "UNREACHABLE")


def test_the_last_test_is_the_one_that_came_in_last_though_the_clock_was_put_back(s, monkeypatch):
    add_profile(s, "far", "bad", secret=SECRET)
    with monkeypatch.context() as patched:
        ahead = datetime.now(UTC) + timedelta(hours=1)
        patched.setattr("toft.dispatch.dispatcher._now", lambda: ahead)
        s.dispatch("vault.test", name="FAR")
    run = s.dispatch("vault.test", name="far")
    assert overview(s)["far"]["last_test"]["run_id"] == run.run_id


def test_a_test_of_the_profile_that_had_the_name_before_is_not_this_ones(s):
    add_profile(s, "erp", "echo", secret=SECRET)
    s.dispatch("vault.test", name="erp")
    ok(s.dispatch("vault.archive", name="erp"))
    add_profile(s, "erp", "echo")
    found = [one for one in read(s, "vault.overview")["profiles"] if one["name"] == "erp"]
    assert [one["archived_at"] is None for one in found] == [True, False]  # the active one first
    assert [one["last_test"] for one in found] == [None, None]


def test_a_profile_whose_platform_is_gone_is_still_told():
    with session("t") as s:
        add_profile(s, "erp", "echo")
    with inline_session("t") as s:  # without the echo plugin
        assert overview(s)["erp"]["secret"] == "not_set"


# -- what names it ---------------------------------------------------------------------------------


def test_each_module_tells_what_of_its_own_names_the_profile():
    kept = (Naming("pipeline", "daily"), Naming("pipeline", "a-first"))
    with session(modules=(keeping(*kept),)) as s:
        add_profile(s, "erp", "echo")
        said = read(s, "vault.named_by", name="ERP")
        assert said["named"] == [
            {"type": "pipeline", "name": "a-first"},
            {"type": "pipeline", "name": "daily"},
        ]
        assert said["total"] == 2
        assert read(s, "vault.named_by", name="other")["total"] == 0


def test_a_dry_run_of_an_archive_says_what_would_fail_without_the_profile():
    kept = (Naming("pipeline", "daily"), Unread("pipeline", "broken"))
    with session(modules=(keeping(*kept),)) as s:
        add_profile(s, "erp", "echo", secret=SECRET)
        result = s.dispatch("vault.archive", name="ERP", dry_run=True)
        said = ok(result)
        assert (said["name"], said["platform"], said["has_secret"]) == ("erp", "echo", True)
        assert said["used_by"] == [{"type": "pipeline", "name": "daily"}] and said["dry_run"]
        assert [w.code for w in result.warnings] == ["NAMES_NOT_TOLD"]
        assert SECRET not in str(result) and ok(s.dispatch("vault.list"))["profiles"]
        other = s.dispatch("vault.archive", name="erp", id="another", dry_run=True)
        failed(other, "PROFILE_CHANGED")


def test_a_long_list_is_cut_and_says_how_many_there_are():
    kept = [Naming("preset", f"p{n:04}") for n in range(NAMED_SHOWN + 7)]
    with session(modules=(keeping(*kept),)) as s:
        said = read(s, "vault.named_by", name="erp")
        assert (len(said["named"]), said["total"]) == (NAMED_SHOWN, NAMED_SHOWN + 7)


def test_a_module_that_can_t_tell_is_named_and_hides_no_other():
    breaks = ModuleSpec("breaks", ModuleConfig, (Breaks,))
    with session(modules=(breaks, keeping(Naming("pipeline", "daily")))) as s:
        result = s.read("vault.named_by", name="erp")
        assert ok(result)["total"] == 1
        (warning,) = result.warnings
        assert warning.code == "NAMES_NOT_TOLD" and "breaks" in warning.message
        assert warning.hint == "Open it."


def test_what_can_t_be_read_is_counted_and_named_and_never_told_as_nothing():
    kept = (Naming("pipeline", "daily"), Unread("pipeline", "b"), Unread("preset", "a"))
    with session(modules=(keeping(*kept),)) as s:
        result = s.read("vault.named_by", name="erp")
        assert ok(result) == {
            "name": "erp", "named": [{"type": "pipeline", "name": "daily"}], "total": 1,
        }  # fmt: skip
        (warning,) = result.warnings
        assert warning.code == "NAMES_NOT_TOLD"
        assert warning.message == (
            "keeps has 2 that can't be read, and that may name the profile: preset a, pipeline b"
        )
        assert "before you archive the profile" in (warning.hint or "")
        assert not s.read("vault.named_by", name="other").warnings


def test_of_many_that_can_t_be_read_the_first_are_named_and_the_rest_counted():
    kept = [Unread("pipeline", f"p{n}") for n in range(8)]
    with session(modules=(keeping(*kept),)) as s:
        (warning,) = s.read("vault.named_by", name="erp").warnings
    assert warning.message.startswith("keeps has 8 that")
    assert warning.message.endswith(": pipeline p0, pipeline p1, pipeline p2 and 5 more")


# -- what a form asks ------------------------------------------------------------------------------


def test_a_form_is_told_for_each_platform_in_its_own_words(s):
    said = read(s, "vault.forms")
    by_name = {one["name"]: one for one in said["platforms"]}
    assert list(by_name) == sorted(by_name) and {"bad", "echo", "file"} <= set(by_name)
    assert by_name["file"]["form"]["secret"] is None
    assert by_name["file"]["form"]["settings"][0]["required"] is True
    assert [f["name"] for f in by_name["bad"]["fields"]] == ["tries"]
    assert by_name["bad"]["module"] == "filesys"
    assert said["classification_by_environment"]["prod"] == "confidential"


def test_settings_are_held_to_the_rule_of_an_add_before_they_show_anywhere(s):
    told = read(s, "vault.check_settings", settings={"host": "db1", "port": 5, "old": None})
    assert told == {"settings": {"host": "db1", "port": 5, "old": None}}
    refused = s.read("vault.check_settings", settings={"password": SECRET})
    assert refused.errors[0].code == "SECRET_IN_SETTINGS"
    assert SECRET not in str(refused)

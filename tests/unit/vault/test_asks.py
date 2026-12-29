"""What a new profile needs, by its platform: a terminal asks for it, says what is optional and
refuses a setting that there isn't before it asks anything (`vault.asks`); a pipe and `--json` are
asked nothing; `toft vault platforms` names the settings of each. And an import of a profile that
has such a setting, which toft once took."""

from __future__ import annotations

import getpass
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass

import pytest

from toft import modules
from toft.core.config import ConnectorConfig, ModuleConfig, ProfileForm, ProfileSetting
from toft.core.params import describe
from toft.dispatch import ModuleSpec, connector_schema_handler
from toft.testing import answer_prompts, older_settings, tenant_cli
from toft.vault.handlers import AddParams

from .conftest import PASSPHRASE, SECRET, failed, ok, run_rows, session

WORDY = "How the secret is sent: none, bearer, basic, a header of its own, or in the address."


@dataclass(frozen=True, kw_only=True)
class ShopConfig(ConnectorConfig):
    @classmethod
    def profile_settings(cls) -> Mapping[str, str]:
        return cls.profile_form().helps()

    @classmethod
    def profile_form(cls) -> ProfileForm:
        return ProfileForm(
            settings=(
                ProfileSetting("host", "The server.", "db2.example", required=True),
                ProfileSetting("user", "Who logs in.", required=True),
                ProfileSetting("port", "5432 when left out.", "5432", number=True),
            ),
            more=(
                ProfileSetting("dsn", "host:port/database, instead of host.", stands_for=("host",)),
                ProfileSetting("header_NAME", "One more header."),
                ProfileSetting("login", WORDY),
            ),
            secret="the password",
        )


@dataclass(frozen=True, kw_only=True)
class FileConfig(ConnectorConfig):
    @classmethod
    def profile_form(cls) -> ProfileForm:
        path = ProfileSetting("path", "The full path of the file.", "C:/data/app.db", required=True)
        return ProfileForm(settings=(path,), secret=None)


SHOP = ModuleSpec(
    "shop",
    ModuleConfig,
    (connector_schema_handler("shop"),),
    connector_configs={"shopdb": ShopConfig, "onefile": FileConfig},
)

type Cli = Callable[..., tuple[int, str, str]]
FULL = {"host": "db1", "user": "reader"}


@pytest.fixture
def cli(capsys, monkeypatch) -> Cli:
    monkeypatch.setattr(modules, "MODULES", (*modules.MANAGING, SHOP))
    return tenant_cli(capsys, monkeypatch, SHOP)


@pytest.fixture
def s():
    with session(modules=(SHOP,)) as opened:
        yield opened


@pytest.fixture
def hidden(monkeypatch) -> list[str]:
    asked: list[str] = []
    monkeypatch.setattr(getpass, "getpass", lambda p="": asked.append(p) or SECRET)
    return asked


def shown(cli: Cli, name: str) -> dict:
    code, out, err = cli("vault", "show", name, "--json")
    assert code == 0, out + err
    return json.loads(out)["report"]


# -- in a terminal ---------------------------------------------------------------------------------


def test_a_terminal_asks_for_what_the_platform_needs_and_says_what_is_optional(
    cli, monkeypatch, hidden
):
    asked = answer_prompts(monkeypatch, "shopdb", "db1", "sam", "6543")
    code, out, err = cli("vault", "add", "wh3", tty=True)
    assert code == 0, out + err
    assert asked[1:] == [
        "host (The server. E.g. db2.example): ",
        "user (Who logs in): ",
        "port (5432 when left out. E.g. 5432) [Enter for none]: ",
    ]
    assert hidden == ["secret (the password) [Enter for none]: "]
    assert "it may have --settings dsn=VALUE (host:port/database, instead of host)" in out
    assert "it may have --settings header_NAME=VALUE (One more header)" in out
    made = shown(cli, "wh3")
    assert made["settings"] == {"host": "db1", "user": "sam", "port": 6543}
    assert made["has_secret"] is True and SECRET not in out + err and "note" not in out


def test_what_is_given_is_not_asked_and_what_is_optional_is_not_then(cli, monkeypatch, hidden):
    given = ("--platform", "shopdb", "--settings", "dsn=db1:1/x", "--settings", "header_x=a")
    asked = answer_prompts(monkeypatch, "sam")
    assert cli("vault", "add", "wh3", *given, tty=True)[0] == 0
    assert asked == ["user (Who logs in): "]  # dsn stands for the host, and for nothing else
    asked = answer_prompts(monkeypatch, "db1", "sam")
    given = ("--platform", "shopdb", "--settings", "header_x=a")
    assert cli("vault", "add", "wh5", *given, tty=True)[0] == 0 and len(asked) == 2
    asked = answer_prompts(monkeypatch, "sam")
    given = ("--platform", "shopdb", "--settings", '{"host": "01"}')
    code, out, err = cli("vault", "add", "wh4", *given, tty=True)
    assert code == 0 and asked == ["user (Who logs in): "] and "it may have" not in out, err
    assert shown(cli, "wh4")["settings"] == {"host": "01", "user": "sam"}  # still a text


def test_what_is_typed_at_a_question_is_text_but_for_a_number_which_is_asked_for_again(
    cli, monkeypatch, hidden, capsys
):
    # a staff number is an everyday login, and nothing here is JSON as after the flag
    asked = answer_prompts(monkeypatch, "2026", "1234", '{"a": 1}', "54x", "-3", "6543")
    code, out, err = cli("vault", "add", "wh3", "--platform", "shopdb", tty=True)
    assert code == 0, out + err
    assert [q.partition(" ")[0] for q in asked] == ["host", "user", *["port"] * 4]
    assert "`port` is a whole number, 0 or more, and what was given is not; try again" in out
    assert shown(cli, "wh3")["settings"] == {"host": "2026", "user": "1234", "port": 6543}
    answer_prompts(monkeypatch, "null", '"x"')
    given = ("--platform", "shopdb", "--settings", "port=1")
    assert cli("vault", "add", "wh4", *given, tty=True)[0] == 0
    assert shown(cli, "wh4")["settings"] == {"port": 1, "host": "null", "user": '"x"'}


def test_an_answer_that_may_not_be_kept_is_asked_for_again_at_its_own_question(
    cli, monkeypatch, hidden
):
    planted = "postgres://sam:pl4nted-7Kq@db1/x"
    asked = answer_prompts(monkeypatch, "db1", planted, "sam", "")
    code, out, err = cli("vault", "add", "wh3", "--platform", "shopdb", tty=True)
    assert code == 0, out + err
    assert [q.partition(" ")[0] for q in asked] == ["host", "user", "user", "port"]
    assert "the value of `user` holds a credential" in out and "try again" in out
    assert "pl4nted-7Kq" not in out + err and len(hidden) == 1
    assert shown(cli, "wh3")["settings"] == {"host": "db1", "user": "sam"}


def test_what_was_given_stays_as_it_was_typed_when_more_is_asked_for(cli, monkeypatch, hidden):
    # a platform that names no settings: nothing else says what is a text there
    answer_prompts(monkeypatch, "D:/app.db")
    given = ("--platform", "onefile", "--settings", '{"code": "007", "n": "7", "m": 7}')
    code, out, err = cli("vault", "add", "app", *given, tty=True)
    assert code == 0, out + err
    kept = {"code": "007", "n": "7", "m": 7, "path": "D:/app.db"}
    assert shown(cli, "app")["settings"] == kept


def test_a_platform_with_no_secret_is_asked_none(cli, monkeypatch, hidden):
    asked = answer_prompts(monkeypatch, "D:/app.db")
    code, out, err = cli("vault", "add", "app", "--platform", "onefile", tty=True)
    assert code == 0, out + err
    assert len(asked) == 1 and hidden == [] and "note" not in out
    assert shown(cli, "app")["settings"] == {"path": "D:/app.db"}


@pytest.mark.parametrize(
    ("given", "code", "hint"),
    [
        (("wh3", "--platform", "shopdb", "--settings", "users=x"), "SETTINGS_INVALID", "`user`"),
        (("wh3", "--platform", "shopdb", "--settings", "port=x"), "SETTINGS_INVALID", "digits"),
        (("wh3", "--platform", "shopbd"), "PROFILE_PLATFORM_UNOWNED", "`shopdb`"),
        (("wh3", "--platform", "shopdb", "--settings", "pwd=x"), "SECRET_IN_SETTINGS", "--secret"),
        (("w 3", "--platform", "shopdb"), "INVALID_NAME", "letters"),
        (("OLD", "--platform", "shopdb"), "PROFILE_EXISTS", "old"),
        (("wh3", "--platform", "shopdb", "--settings", "host"), "INVALID_PARAMS", "KEY=VALUE"),
    ],
)
def test_what_add_refuses_is_refused_before_anything_is_asked(
    cli, monkeypatch, hidden, given, code, hint
):
    assert cli("vault", "add", "old", "--platform", "onefile")[0] == 0
    asked = answer_prompts(monkeypatch, "x", "y", "z")
    got, out, err = cli("vault", "add", *given, tty=True)
    assert got != 0 and code in err and hint in err, out + err
    assert asked == [] and hidden == []


def test_enter_leaves_one_out_and_the_answer_says_what_it_still_needs(cli, monkeypatch, hidden):
    answer_prompts(monkeypatch, "db1", "", "")
    code, out, err = cli("vault", "add", "wh3", "--platform", "shopdb", tty=True)
    assert code == 0, out + err
    assert "vault edit wh3 --settings user=VALUE" in out
    assert shown(cli, "wh3")["settings"] == {"host": "db1"}


def added(cli: Cli, name: str, *settings: str) -> str:
    """The run that added a profile, which is gone again."""
    each = [word for one in settings for word in ("--settings", one)]
    code, out, err = cli("vault", "add", name, "--platform", "shopdb", *each)
    assert code == 0, out + err
    runs = json.loads(cli("runs", "list", "--json")[1])["report"]["runs"]
    assert cli("vault", "archive", name, "--confirm")[0] == 0
    return next(one["run_id"] for one in runs if one["operation"] == "vault.add")


def test_a_profile_that_is_added_again_is_asked_each_setting_that_it_had(cli, monkeypatch, hidden):
    run = added(cli, "wh", "host=db1", "user=sam", "header_x=a")
    planted = "postgres://sam:pl4nted-7Kq@db1/x"
    asked = answer_prompts(monkeypatch, "db2", planted, "2026", "a, b=c")
    code, out, err = cli("runs", "rerun", run, tty=True)
    assert code == 0, out + err
    assert (
        asked
        == [
            "host (The server. E.g. db2.example): ",
            *["user (Who logs in): "] * 2,
            "header_x [Enter for none]: ",
        ]
        and hidden == []
    )
    assert "the value of `user` holds a credential" in out and "pl4nted-7Kq" not in out + err
    assert shown(cli, "wh")["settings"] == {"host": "db2", "user": "2026", "header_x": "a, b=c"}


def test_one_that_is_there_again_is_refused_before_a_setting_is_asked_for(cli, monkeypatch, hidden):
    run = added(cli, "wh", "host=db1", "user=sam")
    assert cli("vault", "add", "wh", "--platform", "onefile")[0] == 0
    asked = answer_prompts(monkeypatch, "db2", "sam")
    code, out, err = cli("runs", "rerun", run, tty=True)
    assert code != 0 and "PROFILE_EXISTS" in err and asked == [], out + err
    asked = answer_prompts(monkeypatch, "db2", "sam")  # under a name of its own it is asked
    code, out, err = cli("runs", "rerun", run, "wh2", tty=True)
    assert code == 0 and len(asked) == 2, out + err
    assert shown(cli, "wh2")["settings"] == {"host": "db2", "user": "sam"}


# -- a pipe, --json and a script -----------------------------------------------------------------


@pytest.mark.parametrize("tty", [True, False])
def test_json_and_a_pipe_are_asked_nothing_and_get_the_refusal(cli, monkeypatch, hidden, tty):
    asked = answer_prompts(monkeypatch)
    add = ("vault", "add", "wh3", "--platform", "shopdb")
    code, out, err = cli(*add, "--settings", "username=sam", *(["--json"] if tty else []), tty=tty)
    assert code != 0 and "Did you mean `user`?" in out + err
    code, out, err = cli(*add, "--json", tty=tty)
    assert code == 0 and asked == [] and hidden == []
    report = json.loads(out)["report"]
    assert report["lacks"] == ["host", "user"]
    assert "--settings host=VALUE --settings user=VALUE" in report["note"]


def test_a_change_refuses_a_setting_there_is_not_and_takes_one_away(s):
    ok(s.dispatch("vault.add", name="wh", platform="shopdb", settings={"dsn": "db1:1/x"}))
    error = failed(s.dispatch("vault.edit", name="wh", settings={"prot": 1}), "SETTINGS_INVALID")
    assert "`port`" in error.hint
    ok(s.dispatch("vault.edit", name="wh", settings={"header_a": "x", "gone": None}))
    failed(s.dispatch("vault.edit", name="wh", settings={"header_": "x"}), "SETTINGS_INVALID")


def test_a_setting_is_the_text_or_the_number_that_its_platform_says_however_it_was_typed(cli):
    add = ("vault", "add", "wh", "--platform", "shopdb", "--settings", "header_x=1.50")
    given = ("--settings", "user=1234", "--settings", "host=true", "--settings", 'port="0543"')
    code, out, err = cli(*add, *given)
    assert code == 0, out + err
    kept = {"header_x": "1.50", "user": "1234", "host": "true", "port": 543}
    assert shown(cli, "wh")["settings"] == kept
    given = ("--settings", "user=99", "--settings", 'port="77"', "--settings", "header_x=2.5")
    assert cli("vault", "edit", "wh", *given)[0] == 0
    kept |= {"user": "99", "port": 77, "header_x": "2.5"}
    assert shown(cli, "wh")["settings"] == kept
    assert cli("vault", "edit", "wh", "--settings", "host=null")[0] == 0  # it is taken away
    del kept["host"]
    assert shown(cli, "wh")["settings"] == kept
    given = ("--platform", "onefile", "--settings", "code=7", "--settings", "on=true")
    assert cli("vault", "add", "f", *given)[0] == 0  # it names no such setting: as it was typed
    assert shown(cli, "f")["settings"] == {"code": 7, "on": True}


@pytest.mark.parametrize("given", ["5433x", "-3", "54.75", "true", '"abc"', "", "8" * 19 + "x"])
def test_a_setting_that_is_a_number_takes_no_other_value_after_the_flag_either(cli, given):
    """`vault edit --settings port=5433x` kept it, and the next call with the profile failed."""
    add = ("vault", "add", "wh", "--platform", "shopdb", "--settings", "host=db1")
    code, out, err = cli(*add, "--settings", f"port={given}")
    assert code != 0 and "SETTINGS_INVALID: `port` is a whole number, 0 or more" in err, out
    assert "--settings port=VALUE" in err and "5432 when left out" in err
    assert not given or given.strip('"') not in out + err
    assert cli(*add, "--settings", "port=0")[0] == 0
    code, out, err = cli("vault", "edit", "wh", "--settings", f"port={given}")
    assert code != 0 and "SETTINGS_INVALID: `port` is a whole number" in err, out
    assert shown(cli, "wh")["settings"] == {"host": "db1", "port": 0}
    assert cli("vault", "edit", "wh", "--settings", "port=99999999")[0] == 0  # a test says that


def test_a_question_makes_no_run_and_keeps_nothing_typed(s):
    ok(s.dispatch("vault.add", name="wh", platform="onefile"))
    before = run_rows(s)
    given = {"platform": "shopdb", "settings": {"host": "typed-by-hand"}}
    asks = ok(s.dispatch("vault.asks", name="new", **given))["asks"]
    assert [one["name"] for one in asks["settings"]] == ["user"]
    assert run_rows(s) == before


# -- the platforms ---------------------------------------------------------------------------------


def test_platforms_names_what_each_takes_and_one_says_what_each_setting_is(cli):
    code, out, err = cli("vault", "platforms", "--json")
    assert code == 0, err
    by = {one["name"]: one for one in json.loads(out)["report"]["platforms"]}
    assert by["shopdb"]["needs"] == "host, user"
    assert by["shopdb"]["takes_too"] == "port, dsn, header_NAME, login"
    assert (by["shopdb"]["secret"], by["onefile"]["secret"]) == ("the password", None)
    code, out, err = cli("vault", "platforms", "shopdb")
    assert code == 0 and "instead of host" in out and "db2.example" in out, err
    assert WORDY in out  # what a setting may be is what one asks for: it is never cut
    for wrong, near, said in (
        ("shop", "Did you mean `shopdb`?", "no installed plugin provides a platform 'shop'"),
        ("nosuch", "Platforms here:", "no installed plugin provides a platform 'nosuch'"),
        ("local", "Local files need no profile", "toft has no platform 'local'"),
    ):
        code, out, err = cli("vault", "platforms", wrong)
        assert code != 0 and near in err
        assert f": {said}\n" in err  # the whole of it: nobody named a profile
    (settings,) = [f for f in describe(AddParams) if f.name == "settings"]
    assert "`toft vault platforms PLATFORM`" in settings.help


def test_tab_offers_the_platforms_and_the_settings_of_the_one_given(cli):
    add = ("_complete", "vault", "add", "x", "--platform")
    assert cli(*add, "")[1].split() == ["onefile", "shopdb"]
    offered = cli(*add, "shopdb", "--settings", "")[1].split()
    assert offered == ["dsn=", "header_NAME=", "host=", "login=", "port=", "user="]
    assert cli("_complete", "vault", "add", "x", "--settings", "")[1].split() == []


# -- what toft took before ------------------------------------------------------------------------


def test_an_import_takes_a_profile_with_a_setting_there_is_not_and_says_so(tmp_path, fast_kdf):
    path = tmp_path / "v.tftvault"
    with session("one", modules=(SHOP,)) as s:
        for name in ("wh", "fine"):
            given = {"platform": "shopdb", "settings": {"host": "db1", "user": "sam"}}
            ok(s.dispatch("vault.add", name=name, secret=SECRET, **given))
        older_settings(s, "wh", {"username": "sam"})
        ok(s.dispatch("vault.export", path=path, passphrase=PASSPHRASE))
    with session("two", modules=(SHOP,)) as s:
        given = {"path": path, "passphrase": PASSPHRASE}
        for dry_run in (True, False):
            done = s.dispatch("vault.import", dry_run=dry_run, **given)
            ok(done)
            (warning,) = done.warnings
            assert (
                "profile wh needs a look: `username`" in warning.message
                and "Did you mean `user`?" in (warning.hint or "")
            )
        kept = ok(s.dispatch("vault.show", name="wh"))
        assert kept["settings"] == {"username": "sam"} and kept["has_secret"]
        again = s.dispatch("vault.import", on_conflict="skip", **given)
        assert ok(again) and again.warnings == ()
        ok(s.dispatch("vault.edit", name="wh", settings={"username": None, "user": "sam"}))


@pytest.mark.parametrize("dry_run", [True, False])
@pytest.mark.parametrize(
    ("kept", "command"),
    [
        ({"username": "sam"}, "toft vault edit wh-3 --settings username=null"),
        ({"port": "abc"}, "toft vault edit wh-3 --settings port=VALUE"),
    ],
)
def test_what_an_import_says_of_a_renamed_profile_is_said_of_the_one_that_came(
    tmp_path, fast_kdf, kept, command, dry_run
):
    """It named the one that was here, and its command changed that one."""
    path = tmp_path / "v.tftvault"
    given = {"platform": "shopdb", "settings": {"host": "db1"}, "secret": SECRET}
    with session("one", modules=(SHOP,)) as s:
        ok(s.dispatch("vault.add", name="wh", **given))
        older_settings(s, "wh", kept)
        ok(s.dispatch("vault.export", path=path, passphrase=PASSPHRASE))
    with session("two", modules=(SHOP,)) as s:
        for name in ("wh", "wh-2"):
            ok(s.dispatch("vault.add", name=name, **given))
        given = {"path": path, "passphrase": PASSPHRASE, "on_conflict": "rename"}
        done = s.dispatch("vault.import", dry_run=dry_run, **given)
        assert ok(done)["renamed"] == [{"from": "wh", "to": "wh-3"}]
        (warning,) = done.warnings
        said = f"{warning.message} {warning.hint}"
        assert warning.message.startswith("profile wh-3 needs a look: ") and command in said
        assert set(re.findall(r"\bwh(?:-\d)?\b", said)) == {"wh-3"}
        # nobody chose yet what to do with it: the one of its name is the good one
        asked = s.dispatch("vault.import", path=path, passphrase=PASSPHRASE, dry_run=True)
        assert [w.code for w in asked.warnings] == ["PROFILE_EXISTS"]


def test_an_import_brings_a_setting_in_as_the_text_or_the_number_that_it_is(tmp_path, fast_kdf):
    """`add` kept whatever was typed: a login 1234 as a number, and a port of letters."""
    path = tmp_path / "v.tftvault"
    with session("one", modules=(SHOP,)) as s:
        for name, port in (("wh", "5433"), ("odd", "abc")):
            ok(s.dispatch("vault.add", name=name, platform="shopdb", secret=SECRET))
            older_settings(s, name, {"host": 2026, "user": 1234, "port": port})
        ok(s.dispatch("vault.export", path=path, passphrase=PASSPHRASE))
    with session("two", modules=(SHOP,)) as s:
        done = s.dispatch("vault.import", path=path, passphrase=PASSPHRASE)
        ok(done)
        (warning,) = done.warnings
        assert (
            warning.code == "SETTINGS_INVALID"
            and "profile odd needs a look: `port`" in warning.message
        )
        assert "toft vault edit odd --settings port=VALUE" in (warning.hint or "")
        assert "abc" not in warning.message + (warning.hint or "")
        kept = {"host": "2026", "user": "1234"}
        assert ok(s.dispatch("vault.show", name="wh"))["settings"] == {**kept, "port": 5433}
        assert ok(s.dispatch("vault.show", name="odd"))["settings"] == {**kept, "port": "abc"}
        assert [f["profile"] for f in ok(s.dispatch("vault.doctor"))["findings"]] == ["odd"]


def test_the_doctor_names_a_profile_whose_setting_is_of_the_wrong_kind(s):
    """It said "findings: none", and a call that used the profile failed."""
    ok(s.dispatch("vault.add", name="wh", platform="shopdb", secret=SECRET))
    kept = {"host": "db1", "user": 987654, "port": "5x5", "header_a": True, "zone": 7}
    older_settings(s, "wh", kept)
    done = s.dispatch("vault.doctor")
    unknown, wrong = done.report["findings"]
    assert "`zone` is no setting" in unknown["why"]
    assert (wrong["profile"], wrong["code"]) == ("wh", "SETTINGS_INVALID")
    assert "`user`, `port`, `header_a` are kept as another kind of value" in wrong["why"]
    kinds = "(`user`: a text; `port`: a whole number, 0 or more; `header_a`: a text)"
    assert f"than shopdb takes {kinds}" in wrong["why"]
    again = "--settings user=VALUE --settings port=VALUE --settings header_a=VALUE"
    assert f"toft vault edit wh {again}" in wrong["fix"]
    assert "987654" not in str(done.report) and "5x5" not in str(done.report)
    mended = {"user": 987654, "port": 5, "header_a": "true", "zone": None}
    ok(s.dispatch("vault.edit", name="wh", settings=mended))
    assert ok(s.dispatch("vault.doctor"))["found"] == 0
    ok(s.dispatch("vault.add", name="file", platform="onefile", settings={"path": 7, "n": True}))
    older_settings(s, "file", {"path": "x", "n": True})  # its platform says nothing of `n`
    assert ok(s.dispatch("vault.doctor"))["found"] == 0


def test_every_setting_that_the_platform_has_not_is_named_at_once(s, tmp_path, fast_kdf):
    """The import named one, and after it was mended the next; `vault doctor` said nothing."""
    given = {"platform": "shopdb", "secret": SECRET}
    ok(s.dispatch("vault.add", name="wh", settings={"host": "db1", "user": "sam"}, **given))
    assert ok(s.dispatch("vault.doctor"))["found"] == 0
    odd = {"host": "db1", "header_x": "1", "username": "sam", "zone": 7}
    older_settings(s, "wh", odd)
    done = s.dispatch("vault.doctor")
    (found,) = done.report["findings"]
    assert (found["profile"], found["code"]) == ("wh", "SETTINGS_INVALID")
    assert "`username`, `zone` are no settings of a profile on shopdb" in found["why"]
    fix = "toft vault edit wh --settings username=null --settings zone=null"
    assert fix in found["fix"] and "Did you mean `user`?" in found["fix"]
    assert "sam" not in str(done.report) and "7" not in found["why"] + found["fix"]
    path = tmp_path / "v.tftvault"
    ok(s.dispatch("vault.export", path=path, passphrase=PASSPHRASE))
    how = {"path": path, "passphrase": PASSPHRASE, "on_conflict": "replace"}
    (warning,) = s.dispatch("vault.import", dry_run=True, **how).warnings
    assert "`username`, `zone` are no settings" in warning.message
    assert "Did you mean `user`?" in warning.hint and fix in warning.hint
    error = failed(s.dispatch("vault.add", name="new", settings=odd, **given), "SETTINGS_INVALID")
    assert "`username`, `zone` are no settings" in error.message
    ok(s.dispatch("vault.edit", name="wh", settings={"username": None, "zone": None}))
    assert ok(s.dispatch("vault.doctor"))["found"] == 0


@pytest.mark.parametrize(
    ("name", "settings", "says"),
    [
        ("erp-prod", FULL, "name"),
        ("ERPPROD", FULL, "name"),
        ("erp", {**FULL, "host": "proddb01"}, "host"),
        ("erp", {"dsn": "10.0.0.7:1521/erp.PRODUCTION", "user": "reader"}, "dsn"),
        ("erp-prd", FULL, "name"),
        ("PRD_erp", FULL, "name"),
        ("erp", {**FULL, "host": "db1.prd01.example"}, "host"),
        ("storeprod", FULL, "name"),  # ends as `re` does, and is no `reprod`
        ("pubsub-prod", FULL, "name"),
        ("casino.prod", FULL, "name"),
    ],
)
def test_a_profile_that_says_prod_and_has_no_tag_is_told_what_the_tag_does(s, name, settings, says):
    given = {"platform": "shopdb", "settings": settings, "secret": SECRET}
    report = ok(s.dispatch("vault.add", name=name, **given))
    assert report["environment"] is None  # it is added as it was typed
    assert f"its {says} says prod, and it has no tag" in report["note"]
    assert f"toft vault edit {name} --tag prod" in report["note"]
    assert "proddb01" not in report["note"] and "10.0.0.7" not in report["note"]
    assert "note" not in ok(s.dispatch("vault.add", name="other", tag="test", **given))


@pytest.mark.parametrize(
    "name",
    ["products", "reproduce", "pre-prod", "nonprod", "not.prod", "erp", "noprod", "erp_no-prod",
     "subprod", "erp-reprod", "erp-pre-prd", "nonprd", "prdata", "erpprdx"],
)  # fmt: skip
def test_a_name_that_only_looks_so_is_told_nothing(s, name):
    given = {"platform": "shopdb", "settings": FULL, "secret": SECRET}
    assert "note" not in ok(s.dispatch("vault.add", name=name, **given))

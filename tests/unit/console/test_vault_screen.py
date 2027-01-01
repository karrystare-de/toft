"""Screen 30's server part (ticket 97): a level's profiles and what is done with one from the page,
each a recorded run; and the secret, which comes in and is in no answer, no run and no file."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest

from toft.console.screens.vault import ROUTES
from toft.core.ids import new_id
from toft.core.tenant import TenantContext, toft_home
from toft.runs.catalog import RunCatalog
from toft.session import Session, TenantCommands
from toft.testing import (
    MemoryClipboard,
    MemorySecrets,
    clock_at,
    inline_session,
    make_tenants,
)
from toft.vault.configs import VaultConfig

from ..vault.test_asks import SHOP
from .conftest import Browser, kept_under, over_own_sessions
from .test_commands import ended

ACME = "/api/levels/acme"
VAULT = f"{ACME}/vault"
SECRET = "S3CRET-CONSOLE-MARKER-77ab"


@pytest.fixture
def secrets() -> MemorySecrets:
    return MemorySecrets()


@pytest.fixture
def clipboard() -> MemoryClipboard:
    return MemoryClipboard()


@pytest.fixture
def opened(secrets, clipboard) -> Any:
    """A session with the echo plugin and one whose port is a number, whose secrets and clipboard
    are the test's."""
    import toft_echo

    vault = VaultConfig(secret_store=secrets, clipboard=clipboard)

    def make(level: str, environment: str | None = None) -> Session:
        modules = (toft_echo.MODULE, SHOP)
        return inline_session(level, modules=modules, environment=environment, vault=vault)

    return make


@pytest.fixture
def page(opened) -> Iterator[Browser]:
    make_tenants("acme")
    with over_own_sessions(opened, open_reader=opened, open_in=opened) as browser:
        yield browser


def said(reply, status: int = 200) -> Any:
    assert reply.status == status, reply.text
    return reply.json()


def refused(reply, status: int, code: str) -> dict[str, Any]:
    assert (reply.status, reply.error["code"]) == (status, code), reply.text
    return reply.error


def add(browser: Browser, name: str = "erp", **more: Any) -> dict[str, Any]:
    given = {"name": name, "platform": "echo", "settings": {"host": "db1"}, **more}
    return said(browser.post(VAULT, given))


def listed(browser: Browser) -> dict[str, dict[str, Any]]:
    return {one["name"]: one for one in said(browser.get(VAULT))["profiles"]}


def runs(browser: Browser) -> list[str]:
    found = said(browser.get(f"{ACME}/runs"))["runs"]
    return [run["operation"] for run in found]


def archive(browser: Browser, name: str = "erp", id_: str | None = None):
    """As the page asks it: of the profile that it shows."""
    shown = id_ or said(browser.get(f"{VAULT}/profile/{name}"))["profile"]["id"]
    return browser.post(f"{VAULT}/profile/{name}/archive", {"id": shown})


def start_test(browser: Browser, name: str, once: str | None = None, confirmed: Any = None):
    body = {"params": {"name": name}, "once": once or new_id(), "confirmed": confirmed}
    return said(browser.post(f"{ACME}/commands/vault.test/start", body))


# -- the profiles ----------------------------------------------------------------------------------


def test_the_list_has_each_profile_and_whether_it_has_a_secret(page):
    assert said(page.get(VAULT))["profiles"] == []
    add(page, secret=SECRET, tag="prod")
    add(page, "plain")
    found = listed(page)
    assert (found["erp"]["secret"], found["plain"]["secret"]) == ("set", "not_set")
    assert (found["erp"]["environment"], found["erp"]["classification"]) == ("prod", "confidential")
    assert found["erp"]["settings"] == {"host": "db1"}


def test_loading_the_screen_records_no_run(page):
    add(page)
    before = runs(page)
    reads = ("", "/forms", "/copied", "/count", "/profile/erp")
    for path in (*reads, *reads):
        said(page.get(f"{VAULT}{path}"))
    assert runs(page) == before == ["vault.add"]


def test_global_is_told_how_many_and_no_name(page):
    add(page, "erp-of-acme")
    reply = page.get(f"{VAULT}/count")
    assert said(reply) == {"profiles": 1, "warnings": []}


def test_the_forms_are_asked_for_in_each_platforms_words(page):
    forms = {one["name"]: one for one in said(page.get(f"{VAULT}/forms"))["platforms"]}
    assert {"echo", "oracle", "sqlite", "sftp", "http"} <= set(forms)
    assert forms["sqlite"]["form"]["secret"] is None
    assert [one["name"] for one in forms["oracle"]["form"]["settings"]] == ["dsn", "user"]


# -- one profile -----------------------------------------------------------------------------------


def test_a_page_tells_of_one_profile_its_runs_and_what_names_it(page):
    add(page)
    add(page, "erp-2")
    preset = {"name": "look", "operation": "vault.test", "params": {"name": "erp"}}
    with_it = {"params": {key: preset[key] for key in ("name", "operation")}, "once": new_id()}
    with_it["params"]["params"] = ["name=erp"]
    ended(page, said(page.post(f"{ACME}/commands/runs.preset_save/start", with_it))["started"])
    found = said(page.get(f"{VAULT}/profile/ERP"))
    assert found["profile"]["name"] == "erp"
    assert (found["named"], found["total"]) == ([{"type": "preset", "name": "look"}], 1)
    assert [run["operation"] for run in found["runs"]] == ["vault.add"]  # not erp-2's
    assert found["error"] is None
    wrong = refused(page.get(f"{VAULT}/profile/epr"), 404, "PROFILE_NOT_FOUND")
    assert "Did you mean `erp`?" in wrong["hint"]


def test_why_the_last_test_failed_is_told_as_its_run_keeps_it(page, secrets):
    add(page, secret=SECRET)
    secrets.entries.clear()
    ended(page, start_test(page, "erp")["started"])
    found = said(page.get(f"{VAULT}/profile/erp"))
    assert found["profile"]["last_test"]["code"] == found["error"]["code"] == "SECRET_UNAVAILABLE"
    assert found["error"]["hint"].startswith("Set it again: toft vault edit erp --secret -")
    assert found["profile"]["secret"] == "gone"


def test_an_archived_profile_is_reached_by_its_id_and_has_its_own_runs(page):
    old = add(page)["id"]
    assert said(archive(page))["id"] == old
    refused(page.get(f"{VAULT}/profile/erp"), 404, "PROFILE_NOT_FOUND")
    add(page)
    was, now = (said(page.get(f"{VAULT}/profile/{one}")) for one in (old, "erp"))
    assert was["profile"]["archived_at"] and was["profile"]["id"] == old
    its = was["profile"]["artifact_id"]  # which every link to it knows, and not the vault's own id
    assert said(page.get(f"{VAULT}/profile/{its}"))["profile"]["id"] == old
    assert [run["operation"] for run in was["runs"]] == ["vault.archive", "vault.add"]
    assert [run["operation"] for run in now["runs"]] == ["vault.add"]


def test_an_archive_that_took_no_millisecond_is_among_the_profile_s_runs(page):
    """Its run began when the profile was archived, as far as both times tell."""
    old = add(page)["id"]
    run_id = said(archive(page))["run_id"]
    at = said(page.get(f"{VAULT}/profile/{old}"))["profile"]["archived_at"]
    with RunCatalog.for_tenant(TenantContext.at(toft_home(), "acme")) as cat, cat.transaction():
        cat.execute("UPDATE runs SET started_at = ? WHERE id = ?", (at, run_id))
    add(page)
    was, now = (said(page.get(f"{VAULT}/profile/{one}")) for one in (old, "erp"))
    assert [run["operation"] for run in was["runs"]] == ["vault.archive", "vault.add"]
    assert [run["operation"] for run in now["runs"]] == ["vault.add"]


def test_a_profile_added_in_the_moment_the_last_one_was_archived_has_its_adding(page):
    with clock_at(datetime(2026, 12, 1, 9, tzinfo=UTC)):
        for name in ("erp", "crm", "shop", "bank"):  # as by lot one may pass
            old = add(page, name)["id"]
            archive(page, name)
            add(page, name)
            was, now = (said(page.get(f"{VAULT}/profile/{one}")) for one in (old, name))
            assert now["runs"][0]["operation"] == "vault.add"
            assert "vault.archive" in [run["operation"] for run in was["runs"]]


# -- what is done with one -------------------------------------------------------------------------


def test_an_add_gives_what_the_command_would(page):
    given = {"host": "db1", "port": "1521", "ssl": "true", "note": "a=b, c"}
    made = add(page, settings=given, tag="", classification="restricted", secret="")
    assert made.keys() == {"name", "id", "has_secret", "run_id", "runs_made", "warnings"}
    one = listed(page)["erp"]
    assert one["settings"] == {"host": "db1", "port": 1521, "ssl": True, "note": "a=b, c"}
    assert (one["environment"], one["classification"]) == (None, "restricted")
    assert one["secret"] == "not_set"


def test_an_edit_changes_what_is_given_and_keeps_the_rest(page, secrets):
    add(page, secret=SECRET, tag="dev", settings={"host": "db1", "port": "1"})
    changed = said(
        page.post(f"{VAULT}/profile/erp/edit", {"settings": {"host": "db2", "port": None}})
    )
    assert changed["changed"] == ["settings"]
    one = listed(page)["erp"]
    assert (one["settings"], one["environment"]) == ({"host": "db2"}, "dev")
    assert list(secrets.entries.values()) == [SECRET]
    said(page.post(f"{VAULT}/profile/erp/edit", {"tag": "", "secret": SECRET + "-2"}))
    assert listed(page)["erp"]["environment"] is None
    assert list(secrets.entries.values()) == [SECRET + "-2"]
    assert runs(page) == ["vault.edit", "vault.edit", "vault.add"]


@pytest.mark.parametrize("secret", ["none", "null", "-", "[]", "@last", "42", " spaced ", "a\nb"])
def test_a_secret_is_kept_just_as_it_was_typed(page, secrets, secret):
    add(page, secret=secret)
    assert list(secrets.entries.values()) == [secret]


def test_a_form_is_told_as_a_command_and_never_its_secret(page):
    def command(**given: Any) -> str:
        told = said(page.post(f"{VAULT}/command", given))["command"]
        return told.removeprefix("toft --tenant acme vault ").replace("'", "")

    add(page)
    before = runs(page)
    told = command(name="b", platform="echo", settings={"host": "a b", "port": "5"}, tag="prod")
    assert told == "add --platform echo --settings host=a b --settings port=5 --tag prod b"
    assert command(has_secret=True) == "add --secret=- --platform <platform> <name>"
    changed = command(name="erp", edits=True, settings={"port": None}, classification="public")
    assert changed == "edit --settings port=null --classification public erp"
    assert runs(page) == before
    wrong = page.post(f"{VAULT}/command", {"settings": {"password": SECRET}})
    refused(wrong, 400, "SECRET_IN_SETTINGS")
    assert SECRET not in wrong.text


def test_a_refused_add_says_why_and_keeps_nothing(page):
    add(page)
    refused(page.post(VAULT, {"name": "ERP", "platform": "echo"}), 409, "PROFILE_EXISTS")
    refused(page.post(VAULT, {"name": "a b", "platform": "echo"}), 400, "INVALID_NAME")
    refused(page.post(VAULT, {"name": "b", "platform": "ecco"}), 400, "PROFILE_PLATFORM_UNOWNED")
    in_settings = {"name": "b", "platform": "echo", "settings": {"password": SECRET}}
    reply = page.post(VAULT, in_settings)
    refused(reply, 400, "SECRET_IN_SETTINGS")
    assert SECRET not in reply.text
    assert list(listed(page)) == ["erp"]


def test_a_port_that_is_no_number_is_refused_in_the_form_as_in_a_terminal(page):
    """The form sends what stands in a field as a text, and `abc` was kept."""
    shop = {"name": "wh", "platform": "shopdb"}
    reply = page.post(VAULT, {**shop, "settings": {"port": "a1c"}})
    error = refused(reply, 400, "SETTINGS_INVALID")
    assert "`port` is a whole number" in error["message"] and "a1c" not in str(error)
    said(page.post(VAULT, {**shop, "settings": {"port": "5433", "user": "1234"}}))
    changed = page.post(f"{VAULT}/profile/wh/edit", {"settings": {"port": "-3"}})
    refused(changed, 400, "SETTINGS_INVALID")
    assert listed(page)["wh"]["settings"] == {"port": 5433, "user": "1234"}


@pytest.mark.parametrize(
    "given",
    [
        {"settings": [SECRET]},
        {"settings": {"host": {"a": SECRET}}},
        {"tag": 1},
        {"secret": [SECRET]},
    ],
)
def test_what_no_page_sends_is_refused_and_not_said(page, given):
    reply = page.post(VAULT, {"name": "erp", "platform": "echo", **given})
    refused(reply, 400, "INVALID_REQUEST")
    assert SECRET not in reply.text and listed(page) == {}


def test_archiving_deletes_the_secret_and_the_profile_is_still_listed(page, secrets):
    add(page, secret=SECRET)
    said(archive(page))
    assert secrets.entries == {}
    (one,) = said(page.get(VAULT))["profiles"]
    assert one["archived_at"] and one["secret"] == "deleted"
    assert runs(page)[0] == "vault.archive"


def test_archiving_one_is_no_change_to_undo(page):
    """Its secret is deleted: neither Ctrl+Z nor a run's page brings the profile back without it."""
    add(page, secret=SECRET)
    run = said(archive(page))["run_id"]
    assert said(page.get(f"{ACME}/changes"))["changes"] == []
    shown = said(page.get(f"{ACME}/runs/{run}"))
    children = [child["run_id"] for child in shown["children"]]
    assert children and shown["undo"] is False
    assert not any(said(page.get(f"{ACME}/runs/{child}"))["undo"] for child in children)


def test_a_page_that_is_out_of_date_archives_no_other_profile_of_that_name(page, secrets):
    """It was archived elsewhere, and another one was added under its name since."""
    old = add(page, secret=SECRET)["id"]
    said(archive(page))
    new = add(page, secret=SECRET, settings={"host": "db2"})["id"]
    told = refused(archive(page, id_=old), 409, "PROFILE_CHANGED")
    assert "another" in told["message"] and "reload the page" in told["hint"]
    refused(page.post(f"{VAULT}/profile/erp/archive", {}), 409, "PROFILE_CHANGED")
    refused(page.post(f"{VAULT}/profile/erp/archive", {"id": 5}), 400, "INVALID_REQUEST")
    assert said(page.get(f"{VAULT}/profile/erp"))["profile"]["id"] == new
    assert len(secrets.entries) == 1
    assert said(archive(page))["id"] == new


def test_an_archived_tenant_shows_its_profiles_and_changes_none(page, clipboard):
    add(page, secret=SECRET)
    with TenantCommands() as commands:
        commands.dispatch("tenant.archive", name="acme").raise_for_error()
    for path, given in (
        ("", {"name": "b", "platform": "echo"}),
        ("/profile/erp/edit", {"tag": "dev"}),
        ("/profile/erp/archive", {}),
        ("/profile/erp/copy", {}),
    ):
        refused(page.post(f"{VAULT}{path}", given), 403, "TENANT_ARCHIVED")
    assert listed(page)["erp"]["secret"] == "set" and clipboard.text is None


# -- a test ----------------------------------------------------------------------------------------


def test_a_production_profile_is_tested_after_a_yes_in_a_session_of_production(page):
    add(page, tag="prod")
    asks = start_test(page, "erp")
    assert asks["started"] is None and asks["asks"]
    began = start_test(page, "erp", confirmed=asks["asks"])
    assert ended(page, began["started"])["status"] == "success"
    (run,) = [r for r in said(page.get(f"{ACME}/runs"))["runs"] if r["operation"] == "vault.test"]
    assert run["environment"] == "prod"
    assert listed(page)["erp"]["last_test"]["status"] == "success"


# -- the secret, copied ----------------------------------------------------------------------------


def test_a_copy_is_on_the_clipboard_and_the_page_is_told_how_long(page, clipboard):
    add(page, secret=SECRET)
    done = said(page.post(f"{VAULT}/profile/erp/copy"))
    assert done.keys() == {"profile", "copy", "clears_in_s", "run_id", "runs_made", "warnings"}
    assert clipboard.text == SECRET and done["clears_in_s"] == 30
    clipboard.pass_time(12)
    now = said(page.get(f"{VAULT}/copied"))
    assert (now["copy"], now["profile"], now["state"], now["left_s"]) == (
        done["copy"], "erp", "on", 18,
    )  # fmt: skip
    clipboard.someone_copies("words")
    assert said(page.get(f"{VAULT}/copied"))["state"] == "changed"
    assert runs(page)[0] == "vault.copy"


def test_a_copy_that_nobody_can_tell_of_is_never_said_to_be_nowhere(page, clipboard):
    add(page, secret=SECRET)
    clipboard.sure = False
    told = refused(page.post(f"{VAULT}/profile/erp/copy"), 500, "CLIPBOARD_UNSURE")
    assert "can't tell" in told["message"] and "Copy something else" in told["hint"]
    now = said(page.get(f"{VAULT}/copied"))
    assert (now["profile"], now["state"], now["left_s"]) == ("erp", "unknown", 0)


def test_a_copy_that_ends_with_the_terminal_says_so(page, clipboard):
    add(page, secret=SECRET)
    clipboard.ends_with_main = True
    (warning,) = said(page.post(f"{VAULT}/profile/erp/copy"))["warnings"]
    assert warning["code"] == "COPY_ENDS_WITH_MAIN"


def test_no_other_level_is_told_of_the_copy(page):
    make_tenants("beta")
    add(page, secret=SECRET)
    said(page.post(f"{VAULT}/profile/erp/copy"))
    assert said(page.get("/api/levels/beta/vault/copied"))["profile"] is None


# -- the secret is in no answer --------------------------------------------------------------------


class Watched(Browser):
    """A browser that keeps the text of every answer."""

    def __init__(self, browser: Browser) -> None:
        self.__dict__ = browser.__dict__
        self.answers: list[str] = []

    def ask(self, method: str, target: str, body: bytes | None = None, **changed: Any):
        reply = super().ask(method, target, body, **changed)
        self.answers.append(f"{method} {target} {reply.text} {reply.headers}")
        return reply


class BreaksHalfWay:
    """A clipboard that breaks with the secret in its hand."""

    def hold(self, read, seconds):
        raise OSError(f"cannot take {read()}")


@pytest.mark.parametrize("breaks", ["", "half way", "unsure"])
def test_the_secret_is_in_no_answer_of_the_server_and_in_no_file(
    opened, secrets, clipboard, breaks, monkeypatch, caplog, capfd, tmp_path
):
    """Every request of the screen with a planted secret, also with a clipboard that fails half way
    and with a test that says what it was given."""
    caplog.set_level(logging.DEBUG)
    make_tenants("acme")
    clipboard.sure = breaks != "unsure"
    if breaks == "half way":
        monkeypatch.setattr(clipboard, "hold", BreaksHalfWay().hold)
    asked = set()
    with over_own_sessions(opened, open_reader=opened, open_in=opened) as browser:
        page = Watched(browser)
        ask = {
            ("POST", "vault"): {"name": "erp", "platform": "echo", "secret": SECRET},
            ("POST", "vault/profile/{profile}/edit"): {"secret": SECRET, "tag": "prod"},
        }
        order = sorted(ROUTES, key=lambda r: (r.path != "vault", "archive" in r.path, r.path))
        for route in sorted(order, key=lambda r: r.path == "vault" and r.method == "GET"):
            path = f"{ACME}/{route.path.replace('{profile}', 'erp')}"
            given = ask.get((route.method, route.path), {})
            if route.path.endswith("/archive"):
                given = {"id": listed(page)["erp"]["id"]}
            reply = page.get(path) if route.method == "GET" else page.post(path, given)
            failing = bool(breaks) and route.path.endswith("/copy")
            assert (reply.status == 200) is not failing, (route.path, reply.text)
            asked.add((route.method, route.path))
            if route.path == "vault" and route.method == "POST":
                add(page, "other", secret=SECRET)
                for operation, params in (
                    ("vault.add", {"name": "erp", "platform": "echo", "secret": SECRET}),
                    ("vault.edit", {"name": "erp", "secret": SECRET}),
                    ("vault.copy", {"profile": "erp"}),
                    ("vault.test", {"name": "erp"}),
                    ("vault.show", {"name": "erp"}),
                ):
                    begin(page, operation, params)
        said(page.get(f"{ACME}/runs"))
    assert asked == {(route.method, route.path) for route in ROUTES}
    assert len(page.answers) > 20
    for answer in page.answers:
        assert SECRET not in answer, answer[:200]
    printed = "".join(capfd.readouterr())
    assert SECRET not in caplog.text and SECRET not in printed
    assert SECRET.encode() not in kept_under(toft_home())
    assert SECRET.encode() not in kept_under(tmp_path)


def begin(browser: Browser, operation: str, params: dict[str, Any]) -> None:
    """Start a command from its form, confirm what it asks, and read its answer and its form."""
    address = f"{ACME}/commands/{operation}"
    said(browser.get(address))
    body = {"params": params, "once": new_id()}
    first = said(browser.post(f"{address}/start", body))
    if first["asks"]:
        first = said(browser.post(f"{address}/start", {**body, "confirmed": first["asks"]}))
    said(browser.post(f"{address}/command", {"params": params}))
    json.dumps(ended(browser, first["started"]))

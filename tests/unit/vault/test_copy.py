"""`vault.copy`: a profile's secret on the clipboard, and nowhere else. The clipboard here is
`toft.testing.MemoryClipboard`, never this machine's own (the root conftest.py refuses it)."""

from __future__ import annotations

import io
from collections.abc import Iterator
from typing import Any

import pytest

import toft_echo
from toft.core.errors import ErrorCategory, HandlerError
from toft.session import Session
from toft.testing import (
    MemoryClipboard,
    inline_commands,
    make_tenants,
    run_cli,
    tenant_command,
)
from toft.vault.clipboard import CLEAR_AFTER_S

from .conftest import (
    SECRET,
    RefusingSecrets,
    failed,
    no_leak,
    ok,
    run_rows,
    session,
    three_profiles,
    under_home,
)


@pytest.fixture
def board() -> MemoryClipboard:
    return MemoryClipboard()


@pytest.fixture
def s(board: MemoryClipboard) -> Iterator[Session]:
    with session(clipboard=board) as opened:
        three_profiles(opened)
        yield opened


def copied(s: Session) -> dict[str, Any]:
    return dict(s.read("vault.copied").raise_for_error().report)


# -- what it does -----------------------------------------------------------------------------


def test_the_secret_is_on_the_clipboard_and_nowhere_else(s: Session, board: MemoryClipboard):
    got = s.dispatch("vault.copy", profile="erp", field="secret")
    report = ok(got)
    assert board.text == SECRET
    assert (report["profile"], report["field"]) == ("erp", "secret")
    assert report["clears_in_s"] == CLEAR_AFTER_S == 30
    no_leak(got, s)
    s.close()  # its lock file can't be read before
    assert SECRET.encode() not in under_home()


def test_the_run_keeps_the_profile_and_the_field(s: Session):
    done = s.dispatch("vault.copy", profile="ERP")  # found without case, as everywhere
    ok(done)
    run = ok(s.dispatch("runs.show", run_id=done.run_id))
    assert (run["operation"], run["status"]) == ("vault.copy", "success")
    assert run["params"] == {"profile": "ERP", "field": "secret"}
    assert run["result"]["report"] == {"profile": "erp", "field": "secret"}


def test_the_field_is_the_secret_unless_said(s: Session, board: MemoryClipboard):
    ok(s.dispatch("vault.copy", profile="erp"))
    assert board.text == SECRET
    e = failed(s.dispatch("vault.copy", profile="erp", field="host"), "INVALID_PARAMS")
    assert "secret" in e.message + (e.hint or "")


def test_it_is_marked_to_stay_out_of_histories(s: Session, board: MemoryClipboard):
    ok(s.dispatch("vault.copy", profile="erp"))
    assert board.kept_from_histories


# -- how it ends ------------------------------------------------------------------------------


def test_it_is_cleared_after_thirty_seconds(s: Session, board: MemoryClipboard):
    ok(s.dispatch("vault.copy", profile="erp"))
    board.pass_time(CLEAR_AFTER_S - 1)
    assert board.text == SECRET
    assert (copied(s)["state"], copied(s)["left_s"]) == ("on", 1)
    board.pass_time(1)
    assert board.text is None
    assert (copied(s)["state"], copied(s)["left_s"]) == ("cleared", 0)


def test_what_was_copied_since_is_left_alone(s: Session, board: MemoryClipboard):
    ok(s.dispatch("vault.copy", profile="erp"))
    board.someone_copies("a shopping list")
    board.pass_time(CLEAR_AFTER_S)
    assert board.text == "a shopping list"
    assert copied(s)["state"] == "changed"


def test_a_second_copy_has_its_own_thirty_seconds(s: Session, board: MemoryClipboard):
    first = ok(s.dispatch("vault.copy", profile="erp"))["copy"]
    board.pass_time(20)
    second = ok(s.dispatch("vault.copy", profile="erp"))["copy"]
    assert first != second
    board.pass_time(20)  # 40 s after the first
    assert board.text == SECRET
    assert (copied(s)["copy"], copied(s)["left_s"]) == (second, 10)
    board.pass_time(10)
    assert board.text is None


# -- what became of the last one --------------------------------------------------------------


def test_nothing_was_copied_yet(s: Session):
    assert copied(s) == {"copy": None, "profile": None, "field": None, "state": None, "left_s": 0}


def test_copied_names_the_profile_and_never_the_secret(s: Session):
    ok(s.dispatch("vault.copy", profile="erp"))
    got = s.read("vault.copied")
    assert (got.report["profile"], got.report["field"]) == ("erp", "secret")
    no_leak(got, s)


def test_another_tenants_copy_is_not_told(board: MemoryClipboard):
    with session("one", clipboard=board) as one, session("two", clipboard=board) as two:
        three_profiles(one)
        ok(one.dispatch("vault.copy", profile="erp"))
        assert copied(one)["profile"] == "erp"
        assert copied(two)["copy"] is None


# -- what it refuses --------------------------------------------------------------------------


def test_a_profile_without_a_secret_says_how_to_give_it_one(s: Session, board: MemoryClipboard):
    board.someone_copies("mine")
    e = failed(s.dispatch("vault.copy", profile="plain"), "NO_SECRET")
    assert "toft vault edit plain --secret -" in (e.hint or "")
    assert board.text == "mine"


def test_an_unknown_profile_gets_the_close_names(s: Session):
    e = failed(s.dispatch("vault.copy", profile="erpp"), "PROFILE_NOT_FOUND")
    assert "erp" in (e.hint or "")


def test_an_archived_profile_is_refused(s: Session):
    failed(s.dispatch("vault.copy", profile="old"), "PROFILE_ARCHIVED")


def test_an_archived_tenant_is_refused(s: Session, board: MemoryClipboard):
    tenant_command("tenant.archive", name="t")
    with session(clipboard=board) as again:
        e = failed(again.dispatch("vault.copy", profile="erp"), "TENANT_ARCHIVED")
    assert "toft tenant unarchive t" in (e.hint or "")
    assert board.text is None


def test_a_secret_gone_from_the_keyring(board: MemoryClipboard):
    secrets = RefusingSecrets()
    with session(clipboard=board, secrets=secrets) as s:
        three_profiles(s)
        secrets.entries.clear()
        board.someone_copies("mine")
        e = failed(s.dispatch("vault.copy", profile="erp"), "SECRET_UNAVAILABLE")
        assert "toft vault edit erp --secret -" in (e.hint or "")
    assert board.text == "mine"


class NoClipboard(MemoryClipboard):
    """A machine nobody can paste on: a server reached over ssh."""

    def hold(self, read: Any, seconds: float) -> Any:
        raise HandlerError(
            ErrorCategory.UNSUPPORTED,
            "CLIPBOARD_UNAVAILABLE",
            "this machine has no clipboard that toft can use",
            "Run it in a terminal of your desktop.",
        )


def test_no_usable_clipboard_never_reads_the_secret():
    secrets = RefusingSecrets("get")  # reading would be KEYRING_UNAVAILABLE instead
    with session(clipboard=NoClipboard(), secrets=secrets) as s:
        three_profiles(s)
        failed(s.dispatch("vault.copy", profile="erp"), "CLIPBOARD_UNAVAILABLE")


def test_nobody_can_tell_whether_it_is_there(s: Session, board: MemoryClipboard):
    """What was asked never answered: that is said, and never that nothing is there."""
    board.sure = False
    result = s.dispatch("vault.copy", profile="erp")
    e = failed(result, "CLIPBOARD_UNSURE")
    assert "can't tell" in e.message and "Copy something else" in (e.hint or "")
    no_leak(result, s)
    run = s.read("runs.show", run_id=result.run_id).report["result"]
    assert run["errors"][0]["code"] == "CLIPBOARD_UNSURE"
    told = copied(s)
    assert (told["profile"], told["state"], told["left_s"]) == ("erp", "unknown", 0)


def test_it_warns_when_what_takes_it_off_ends_with_the_terminal(s: Session, board: MemoryClipboard):
    assert not s.dispatch("vault.copy", profile="erp").warnings
    board.ends_with_main = True
    result = s.dispatch("vault.copy", profile="erp")
    ok(result)
    (warning,) = result.warnings
    assert (
        warning.code == "COPY_ENDS_WITH_MAIN"
        and "the terminal that toft runs in" in warning.message
    )
    assert "copy something else" in (warning.hint or "")
    assert board.text == SECRET


# -- the command line -------------------------------------------------------------------------


def test_the_command_says_what_it_did_and_not_the_secret(cli: Any, board: MemoryClipboard):
    code, out, err = cli("vault", "copy", "erp")
    assert code == 0
    assert board.text == SECRET
    assert SECRET not in out + err
    assert "30 seconds" in out


def test_the_command_without_a_clipboard_prints_the_refusal_alone(cli: Any, monkeypatch):
    monkeypatch.setattr(MemoryClipboard, "hold", NoClipboard.hold)
    code, out, err = cli("vault", "copy", "erp")
    assert code != 0
    assert out == ""
    assert err.count("CLIPBOARD_UNAVAILABLE") == 1
    assert "Run it in a terminal of your desktop." in err
    assert SECRET not in err


def test_the_command_says_when_the_terminal_must_stay(cli: Any, board: MemoryClipboard):
    board.ends_with_main = True
    code, out, err = cli("vault", "copy", "erp")
    assert code == 0 and "COPY_ENDS_WITH_MAIN" in err and SECRET not in out + err


@pytest.fixture
def cli(capsys, monkeypatch, board: MemoryClipboard) -> Any:
    make_tenants("t")
    inline_commands(monkeypatch, toft_echo.MODULE, clipboard=board)

    def run(*argv: str) -> tuple[int, str, str]:
        return run_cli(("--tenant", "t", *argv), capsys, monkeypatch, tty=False)

    monkeypatch.setattr("sys.stdin", io.StringIO(SECRET))
    assert run("vault", "add", "erp", "--platform", "echo", "--secret", "-")[0] == 0
    return run


def test_runs_and_logs_never_hold_it(s: Session):
    ok(s.dispatch("vault.copy", profile="erp"))
    assert SECRET not in run_rows(s)

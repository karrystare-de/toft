"""Small helpers shared by the tool tests in tools/<name>/tests/."""

from __future__ import annotations

import json
import types
from urllib.parse import quote, quote_plus

from toft_kit.errortable import error_rows
from tool_harness import Recorder, isolate, run_json

SECRET = "s3cret#pw x"
NS = types.SimpleNamespace


def items(data, section):
    return {i["name"]: i["value"] for i in data[section]}


def steps(data):
    return {s["name"]: s["detail"] for s in data["steps"]}


def run(module, env, driver, monkeypatch, tmp_path, *argv):
    isolate(monkeypatch, module, tmp_path)
    got, data = run_json(module, env, driver, *argv)
    assert SECRET not in json.dumps(data)
    return got, data


def run_no_sleep(module, env, driver, monkeypatch, tmp_path, *argv):
    """As run, with the tool's time.sleep made instant (polling tools)."""
    monkeypatch.setattr(module.time, "sleep", lambda _s: None)
    return run(module, env, driver, monkeypatch, tmp_path, *argv)


def expect(got, data, code, exit_code):
    assert (data["error"]["code"], got) == (code, exit_code), data


def writes_nothing_case(module, env, driver, monkeypatch, tmp_path, writes, flag) -> None:
    """A default run (--all, write test off) makes none of the ``writes`` calls (names of the
    fake driver's recorded calls) and says which setting turns the write test on."""
    isolate(monkeypatch, module, tmp_path)
    code, data = run_json(module, env, driver, "--all")
    assert code == 0, data
    assert [c for c in driver.calls if c[0] in writes] == []
    assert items(data, "permissions")["write_test"] == f"skipped (set {flag}=1)"


def failed_delete_case(
    module, env, driver, monkeypatch, tmp_path, reason, *, left=None, delete_call="delete"
) -> str:
    """With the write test on and the delete refused, the check still passes; the step says
    the file stayed, and a warning names it, the ``reason`` and what to do. The file is
    ``left``, or the name the fake driver's first ``delete_call`` call got. Returns it."""
    isolate(monkeypatch, module, tmp_path)
    code, data = run_json(module, env, driver)
    assert code == 0, data
    left = left or next(c[1] for c in driver.calls if c[0] == delete_call)
    assert steps(data)["write test"] == f"wrote {left}, could not delete it"
    assert [w for w in data["warnings"] if left in w and reason in w and "by hand" in w], data
    return left


def assert_warned(data, *parts: str) -> None:
    """One warning holds every one of ``parts`` (what was left, why, what becomes of it)."""
    assert [w for w in data["warnings"] if all(p in w for p in parts)], data["warnings"]


def leaky_errors(secret: str = SECRET) -> list[str]:
    """Driver errors that echo ``secret`` inside a URL (percent-encoded, as in a URL's
    user:password@), inside a query string (form-encoded: a space is +) and inside a key=value
    connection string, as drivers do when a connection fails."""
    return [
        f"could not reach scheme://app:{quote(secret, safe='')}@db.example:1/x",
        f"retrying db.example/x?user=app&password={quote_plus(secret)}",
        f"bad connection string: Server=db.example;User Id=app;Password={secret};",
    ]


def straddling(width: int, secret: str = SECRET) -> str:
    """A server message whose cut at ``width`` characters falls inside ``secret``: a tool that
    cuts before it scrubs leaves the secret's first letters in the report."""
    return "y" * (width - 4) + secret


def assert_no_part(data, secret: str = SECRET) -> None:
    """Not even the first four letters of ``secret`` (what a cut can leave) are in ``data``."""
    text = data if isinstance(data, str) else json.dumps(data)
    assert secret[:4] not in text, text


def assert_scrubbed(data, secret: str = SECRET) -> None:
    """Neither ``secret`` nor a URL encoding of it is anywhere in ``data``."""
    text = data if isinstance(data, str) else json.dumps(data)
    for form in (secret, quote(secret, safe=""), quote_plus(secret)):
        assert form not in text, text


def rule_codes(module) -> set[str]:
    """Every code of a tool's error table."""
    return {row.code for row in error_rows(module)}


def untried_codes(module, cases) -> list[str]:
    """The codes of the tool's error table that no case ``(text, code, ...)`` tries, so a
    test can show that its cases cover every one."""
    return sorted(rule_codes(module) - {case[1] for case in cases})


def rule_case(module, env, driver, code, exit_code, monkeypatch, tmp_path):
    isolate(monkeypatch, module, tmp_path)
    got, data = run_json(module, env, driver)
    assert (data["error"]["code"], got) == (code, exit_code), data
    assert SECRET not in str(data)


def error_rule_case(module, env, driver_factory, text, code, exit_code, monkeypatch, tmp_path):
    """A driver built to fail with ``text`` must give ``code`` and ``exit_code``."""
    rule_case(module, env, driver_factory(RuntimeError(text)), code, exit_code, monkeypatch,
              tmp_path)  # fmt: skip


def leak_case(module, env, driver_factory, text, monkeypatch, tmp_path, secret: str = SECRET):
    """A driver built to fail with ``text``, which echoes ``secret`` (see leaky_errors), must
    fail without any form of the secret in the report."""
    isolate(monkeypatch, module, tmp_path)
    got, data = run_json(module, env, driver_factory(RuntimeError(text)))
    assert got != 0, data
    assert_scrubbed(data, secret)


class Auth(types.SimpleNamespace):
    def __init__(self):
        super().__init__(
            BasicAuthentication=lambda u, p: ("basic", u),
            JWTAuthentication=lambda token: ("jwt",),
            CertificateAuthentication=lambda c, k: ("cert", c, k),
        )


def engine_driver(**kw):
    """A Trino or Presto driver: DB-API calls recorded, auth classes as tuples."""
    return types.SimpleNamespace(dbapi=Recorder(**kw), auth=Auth())

"""Shared cases for the utilities that carry the database block (template/blocks/database.py):
charsetcheck, dbspace, ddldump, explain, grantdiff, invalidobjects, loadtable and others.

Each utility's tests name the codes they try, so the kit contract sees them:

    @pytest.mark.parametrize("code", ["MISSING_SETTING", "BAD_URL", "FILE_NOT_FOUND",
                                      "LOGIN_FAILED", "NO_TABLE", "UNREACHABLE"])
    def test_database_refusals(code, monkeypatch, capsys):
        db_refusal_case(module, code, monkeypatch, capsys)
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

from tool_checks import SECRET, assert_scrubbed
from tool_harness import run_util

# What the drivers say, as the block's rules read it; each text echoes the password.
DRIVER_SAYS = {
    "LOGIN_FAILED": (f"ORA-01017: invalid username/password; logon denied (password={SECRET})",),
    "UNREACHABLE": (
        f"connection refused: postgresql://app:{quote(SECRET, safe='')}@db.example/x",
        # pymssql 2.4: "does not exist" must not make it NO_TABLE.
        "(20009, b'DB-Lib error message 20009, severity 9:\\nUnable to connect: TDS server is "
        f"unavailable or does not exist (db.example)\\n') {SECRET}",
    ),
    "NO_TABLE": (f'relation "orders" does not exist (connecting with password {SECRET})',),
}
EXITS = {"MISSING_SETTING": 2, "BAD_URL": 2, "FILE_NOT_FOUND": 2, "LOGIN_FAILED": 3,
         "NO_TABLE": 2, "UNREACHABLE": 1}  # fmt: skip


def db_refusal_case(
    module: Any,
    code: str,
    monkeypatch: Any,
    capsys: Any,
    argv: tuple[str, ...] = (),
    keys: tuple[str, str] | None = None,
    **env: str,
) -> dict[str, Any]:
    """Run ``module`` so that it stops with ``code``: no URL, a URL it cannot read, a SQLite
    file that is not there, or a driver that refuses the login, cannot see a table or does not
    answer; for MISSING_SETTING also an Oracle login with no password. ``keys`` are the
    settings that hold the URL and the password (<SCRIPT>_URL and <SCRIPT>_PASSWORD unless
    given); every stop but NO_TABLE names one of them in its hint. The password never shows.
    Returns the last report."""
    prefix = module.SCRIPT_NAME.upper()
    url_key, password_key = keys or (f"{prefix}_URL", f"{prefix}_PASSWORD")
    environ = {url_key: "postgresql://app@db.example:5432/shop", password_key: SECRET, **env}
    runs = [environ]
    if code == "MISSING_SETTING":
        environ.pop(url_key)
        oracle = {**environ, url_key: "oracle://app@db.example:1521/svc"}
        runs.append({k: v for k, v in oracle.items() if k != password_key})
    elif code == "BAD_URL":
        environ[url_key] = f"nosql://app:{quote(SECRET, safe='')}@db.example/shop"
    elif code == "FILE_NOT_FOUND":
        environ[url_key] = "sqlite:///no-such-file.db"
    said: list[str] = []
    if code in DRIVER_SAYS:
        said = list(DRIVER_SAYS[code])
        runs = [environ] * len(said)

        def refuse(target: Any, timeout: float, *rest: Any) -> Any:
            if target.keys[0] != url_key:  # another database of the carrier opens as usual
                return real_connect(target, timeout, *rest)
            raise RuntimeError(said.pop(0))

        real_connect = module.db_connect
        monkeypatch.setattr(module, "db_connect", refuse)
    for settings in runs:
        got, data, err = run_util(module, list(argv), dict(settings), capsys)
        assert (data["error"]["code"], got) == (code, EXITS[code]), data
        assert_scrubbed(json.dumps(data) + err)
        if code != "NO_TABLE":
            hint = data["error"]["hint"]
            assert url_key in hint or password_key in hint, (url_key, hint)
    return data

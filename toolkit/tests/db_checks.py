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
    module: Any, code: str, monkeypatch: Any, capsys: Any, argv: tuple[str, ...] = (), **env: str
) -> dict[str, Any]:
    """Run ``module`` so that it stops with ``code``: no URL, a URL it cannot read, a SQLite
    file that is not there, or a driver that refuses the login, cannot see a table or does not
    answer; for MISSING_SETTING also an Oracle login with no password. The password never
    shows. Returns the last report."""
    prefix = module.SCRIPT_NAME.upper()
    environ = {f"{prefix}_URL": "postgresql://app@db.example:5432/shop",
               f"{prefix}_PASSWORD": SECRET, **env}  # fmt: skip
    runs = [environ]
    if code == "MISSING_SETTING":
        environ.pop(f"{prefix}_URL")
        oracle = {**environ, f"{prefix}_URL": "oracle://app@db.example:1521/svc"}
        runs.append({k: v for k, v in oracle.items() if k != f"{prefix}_PASSWORD"})
    elif code == "BAD_URL":
        environ[f"{prefix}_URL"] = f"nosql://app:{quote(SECRET, safe='')}@db.example/shop"
    elif code == "FILE_NOT_FOUND":
        environ[f"{prefix}_URL"] = "sqlite:///no-such-file.db"
    said: list[str] = []
    if code in DRIVER_SAYS:
        said = list(DRIVER_SAYS[code])
        runs = [environ] * len(said)

        def refuse(target: Any, timeout: float, *_: Any) -> Any:
            raise RuntimeError(said.pop(0))

        monkeypatch.setattr(module, "db_connect", refuse)
    for settings in runs:
        got, data, err = run_util(module, list(argv), dict(settings), capsys)
        assert (data["error"]["code"], got) == (code, EXITS[code]), data
        assert_scrubbed(json.dumps(data) + err)
    return data

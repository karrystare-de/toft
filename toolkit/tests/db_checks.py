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

# What each driver says, as the block's rules read it; each text echoes the password.
DRIVER_SAYS = {
    "LOGIN_FAILED": f"ORA-01017: invalid username/password; logon denied (password={SECRET})",
    "UNREACHABLE": f"connection refused: postgresql://app:{quote(SECRET, safe='')}@db.example/x",
    "NO_TABLE": f'relation "orders" does not exist (connecting with password {SECRET})',
}
EXITS = {"MISSING_SETTING": 2, "BAD_URL": 2, "FILE_NOT_FOUND": 2, "LOGIN_FAILED": 3,
         "NO_TABLE": 2, "UNREACHABLE": 1}  # fmt: skip


def db_refusal_case(
    module: Any, code: str, monkeypatch: Any, capsys: Any, argv: tuple[str, ...] = (), **env: str
) -> dict[str, Any]:
    """Run ``module`` so that it stops with ``code``: no URL, a URL it cannot read, a SQLite
    file that is not there, or a driver that refuses the login, cannot see a table or does not
    answer. The password never shows. Returns the report."""
    prefix = module.SCRIPT_NAME.upper()
    environ = {f"{prefix}_URL": "postgresql://app@db.example:5432/shop",
               f"{prefix}_PASSWORD": SECRET, **env}  # fmt: skip
    if code == "MISSING_SETTING":
        environ.pop(f"{prefix}_URL")
    elif code == "BAD_URL":
        environ[f"{prefix}_URL"] = f"nosql://app:{quote(SECRET, safe='')}@db.example/shop"
    elif code == "FILE_NOT_FOUND":
        environ[f"{prefix}_URL"] = "sqlite:///no-such-file.db"
    else:

        def refuse(target: Any, timeout: float, *_: Any) -> Any:
            raise RuntimeError(DRIVER_SAYS[code])

        monkeypatch.setattr(module, "connect", refuse)
    got, data, err = run_util(module, list(argv), environ, capsys)
    assert (data["error"]["code"], got) == (code, EXITS[code]), data
    assert_scrubbed(json.dumps(data) + err)
    return data

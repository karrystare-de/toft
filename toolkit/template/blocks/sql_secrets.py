"""The sql secrets block: SQL text with its passwords hidden (IDENTIFIED BY, PASSWORD =,
pwd= in a connection string), for showing a statement someone ran. The utilities that print
SQL carry it (sessiontop, sqlrun).

A carrier imports nothing more for it.
"""

from __future__ import annotations

from kit_util import re

# --- sql secrets block: begin (from template/blocks/sql_secrets.py; do not edit) ---
SQL_SECRETS = (
    re.compile(r"(IDENTIFIED\s+BY\s+)(\"[^\"]*\"|'[^']*'|\S+)", re.IGNORECASE),
    re.compile(r"(PASSWORD\s*(?:=|\s)\s*)(\"[^\"]*\"|'[^']*'|[^\s;,]+)", re.IGNORECASE),
    re.compile(r"((?:pwd|password)\s*=\s*)([^;\s,']+)", re.IGNORECASE),
)


def hide_sql_secrets(sql: str | None) -> str:
    """The statement on one line, each password in it shown as ***."""
    text = " ".join(str(sql or "").split())
    for pattern in SQL_SECRETS:
        text = pattern.sub(lambda m: m.group(1) + "***", text)
    return text


# --- sql secrets block: end ---

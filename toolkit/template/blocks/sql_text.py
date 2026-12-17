"""The SQL text block: SQL files read and parsed with sqlglot, which knows the dialects. The
SQL text utilities carry it (sqlformat, sqltranslate).

Each function names where its value came from: the flag when one was given (--dialect), else
the carrier's setting (SQLFORMAT_DIALECT), so a stop says which one to fix; ``chosen`` tells
which. ``sql_text_errors`` builds the carrier's ERRORS rows naming the settings.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from kit_util import EXIT_INPUT, SCRIPT_NAME, Env, bad_input, need, read_utf8

# --- sql text block: begin (from template/blocks/sql_text.py; do not edit) ---


def sql_text_errors(
    files: str, dialects: str, read: str = ""
) -> tuple[tuple[str, int, str, str], ...]:
    """The block's rows for the carrier's ERRORS table, naming the settings that hold the SQL
    files, the dialects and (when it differs) the dialect the SQL is read in:
    ERRORS = (..., *sql_text_errors("SQLFORMAT_FILES", "SQLFORMAT_DIALECT"))."""
    return (
        ("FILE_NOT_FOUND", EXIT_INPUT, "A SQL file does not exist.", f"Check the path in {files}."),
        ("NOT_UTF8", EXIT_INPUT, "A SQL file is not UTF-8.",
         "Save it as UTF-8 (in Notepad: Save as, Encoding: UTF-8)."),
        ("BAD_DIALECT", EXIT_INPUT, "Unknown dialect.",
         f"Set {dialects} to one the message lists."),
        ("BAD_SQL", EXIT_INPUT, "A statement cannot be parsed.",
         f"The message has the line and column; fix it, or set the right {read or dialects}."),
    )  # fmt: skip


# Every code the block can stop with; a carrier lists them through sql_text_errors(...).
SQL_TEXT_ERRORS = sql_text_errors(f"{SCRIPT_NAME.upper()}_FILE", f"{SCRIPT_NAME.upper()}_DIALECT")


def chosen(given: str | None, flag: str, env: Env, setting: str) -> tuple[str, str]:
    """The value ``flag`` gave, else ``setting``'s, and the one it came from:
    ("cobol", "--dialect") or ("oracle", "SQLFORMAT_DIALECT")."""
    return (given, flag) if given else (env.text(setting), setting)


def dialect_names() -> list[str]:
    return sorted(name for name in need("sqlglot").Dialect.classes if name)


def check_dialect(name: str, source: str) -> str:
    """``name``, read from ``source``, when sqlglot knows it (or it is empty: generic SQL)."""
    if name and name not in dialect_names():
        raise bad_input("BAD_DIALECT", f"Unknown dialect {name!r} in {source}.",
                        f"Use one of these in {source}: {', '.join(dialect_names())}.")  # fmt: skip
    return name


def parse_sql(text: str, dialect: str, where: str, source: str) -> list[Any]:
    """The statements of ``text`` in ``dialect`` (read from ``source``)."""
    sqlglot = need("sqlglot")
    hint = f"Fix the statement, or give the right dialect in {source}."
    try:
        return [e for e in sqlglot.parse(text, read=dialect or None) if e is not None]
    except sqlglot.ParseError as exc:
        first = exc.errors[0] if exc.errors else {}
        raise bad_input("BAD_SQL", f"{where}: line {first.get('line', '?')}, column "
                        f"{first.get('col', '?')}: {first.get('description', str(exc))}"[:400],
                        hint) from None  # fmt: skip
    except sqlglot.TokenError as exc:
        raise bad_input("BAD_SQL", f"{where}: {exc}"[:400], hint) from None


def read_sql(path: Path, source: str) -> str:
    """The text of the SQL file ``path``, named in ``source``."""
    if not path.is_file():
        raise bad_input("FILE_NOT_FOUND", f"{path} does not exist.", f"Check the path in {source}.")
    return read_utf8(path)


# --- sql text block: end ---

"""What `probe`, `list` and `show` report, from an open `Database` (light: no driver).

The rules every engine shares live here: how an object's name is read (`SCHEMA.NAME`, a
quoted part keeps its case), how a pattern matches, and what is refused with which close
names. Reports are not data: they hold names, types and DDL text, never a row.
"""

from __future__ import annotations

import fnmatch
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.shell import word
from toft_db.engines import Access, Database, DbObject

# when two objects of one schema share a name (a table and its trigger), `show` takes the
# first of these
_PREFERRED = (
    "table",
    "view",
    "materialized view",
    "sequence",
    "synonym",
    "function",
    "procedure",
    "package",
    "type",
    "trigger",
)
COLUMNS = {"position": int, "name": str, "type": str, "nullable": bool, "default": str}
OBJECTS = {"schema": str, "name": str, "type": str}


def probe_report(platform: str, access: Access) -> dict[str, Any]:
    """`db.probe`'s report: `ok`, then what the login may do."""
    return {
        "platform": platform,
        "ok": True,
        "server": access.server,
        "user": access.user,
        "schema": access.schema,
        "may": list(access.may),
        "roles": list(access.roles),
        "privileges": list(access.privileges),
    }


def list_report(
    db: Database, profile: str, schema: str | None, pattern: str | None
) -> dict[str, Any]:
    """`db.list`'s report: the objects of `schema` (every user schema when None) whose names
    match `pattern`. SCHEMA_NOT_FOUND, with the close name, for a schema the login can't see."""
    named = None if schema is None else _schema(db, schema)
    found = db.objects(named)
    if named is not None and not found:
        known = db.schemas()
        if named not in known:
            raise _schema_not_found(profile, named, known)
    if pattern is not None:
        wanted = pattern.casefold()
        found = [o for o in found if fnmatch.fnmatchcase(o.name.casefold(), wanted)]
    return {"objects": [o.row() for o in found]}


def show_report(db: Database, profile: str, text: str) -> dict[str, Any]:
    """`db.show`'s report: one object's schema, name, type, columns and DDL."""
    obj = find(db, profile, text)
    return {
        "object": f"{obj.schema}.{obj.name}",
        "schema": obj.schema,
        "name": obj.name,
        "type": obj.type,
        "columns": [c.row() for c in db.columns(obj)],
        "ddl": db.ddl(obj),
    }


def find(db: Database, profile: str, text: str) -> DbObject:
    """The object `text` names: `NAME` in the login's own schema, or `SCHEMA.NAME`. An
    unquoted part is folded as the database keeps names, and matched in any case when that
    finds nothing; a quoted part matches exactly. OBJECT_NOT_FOUND names the close one."""
    parts = split_name(text)
    if len(parts) == 1:
        schema, (name, quoted) = db.default_schema(), parts[0]
    else:
        schema, (name, quoted) = _fold(db, *parts[0]), parts[1]
    name = name if quoted else db.fold(name)
    objects = db.objects(schema)
    exact = [o for o in objects if o.name == name]
    if not exact and not quoted:
        exact = [o for o in objects if o.name.casefold() == name.casefold()]
    if not exact:
        if not objects and len(parts) == 2 and schema not in db.schemas():
            raise _schema_not_found(profile, schema, db.schemas())
        near = did_you_mean(name, sorted({o.name for o in objects}))
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "OBJECT_NOT_FOUND",
            f"profile {profile!r} has no object {name!r} in schema {schema!r} that its login "
            "can see",
            f"{near} List them: toft db list {word(profile)} --schema {word(schema)}".lstrip(),
        )
    return min(exact, key=lambda o: _rank(o.type))


def split_name(text: str) -> list[tuple[str, bool]]:
    """`SCHEMA.NAME` or `NAME` as its parts, each with whether it was quoted (`"Orders"`, a
    doubled `""` inside one being a quote). OBJECT_NAME_INVALID for anything else."""
    parts: list[tuple[str, bool]] = []
    buf, quoted, in_quotes, i = "", False, False, 0
    while i < len(text):
        ch = text[i]
        if in_quotes:
            if ch == '"' and text[i + 1 : i + 2] == '"':
                buf, i = buf + '"', i + 2
                continue
            if ch == '"':
                in_quotes = False
            else:
                buf += ch
        elif ch == '"' and not buf.strip():
            in_quotes, quoted, buf = True, True, ""
        elif ch == ".":
            parts.append((buf if quoted else buf.strip(), quoted))
            buf, quoted = "", False
        else:
            buf += ch
        i += 1
    parts.append((buf if quoted else buf.strip(), quoted))
    if in_quotes or len(parts) > 2 or any(not name for name, _ in parts):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "OBJECT_NAME_INVALID",
            "`object` is NAME or SCHEMA.NAME, a quoted part ending with its quote",
            'Name it as the database does: ORDERS, SALES.ORDERS or "Sales"."Orders".',
        )
    return parts


def _schema(db: Database, text: str) -> str:
    parts = split_name(text)
    if len(parts) != 1:
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "SCHEMA_NAME_INVALID",
            "`schema` is one name, with no dot outside quotes",
            "Give one schema: --schema SALES (quote it to keep its case: --schema '\"Sales\"').",
        )
    return _fold(db, *parts[0])


def _fold(db: Database, name: str, quoted: bool) -> str:
    return name if quoted else db.fold(name)


def _rank(kind: str) -> int:
    return _PREFERRED.index(kind) if kind in _PREFERRED else len(_PREFERRED)


def _schema_not_found(profile: str, schema: str, known: list[str]) -> HandlerError:
    near = did_you_mean(schema, known)
    return HandlerError(
        ErrorCategory.NOT_FOUND,
        "SCHEMA_NOT_FOUND",
        f"profile {profile!r} has no schema {schema!r} that its login can see",
        f"{near} List every schema's objects: toft db list {word(profile)}".lstrip(),
    )

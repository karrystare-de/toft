"""What is pinned in a level and Recent, as a test asks for them, through the operations alone; and
how a thing of `writer` goes to the trash and comes back (`conftest.THINGS`)."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Where, Whereabouts
from toft.session import Session

from .conftest import THINGS, as_, ok, reg

FAILED = "runs?status=failed"


def views(s: Session, **kw) -> dict:
    return ok(s.dispatch("artifacts.views", **kw))


def visit(s: Session, page: str, title: str | None = None) -> dict:
    return ok(s.dispatch("artifacts.visit", page=page, title=title))


def menu(s: Session, **kw) -> dict:
    return ok(s.read("artifacts.pages", **kw))


def recent(s: Session, **kw) -> list[str]:
    """What was opened last, each as its address has it, or its artifact's id."""
    return [one["page"] or one["id"] for one in menu(s, **kw)["recent"]]


def by_day(s: Session) -> list[tuple[str, str]]:
    """As "All of them" has it: each with the day that it was open."""
    rows = menu(s, limit=100, by_day=True)["recent"]
    return [(one["page"] or one["id"], one["day"]) for one in rows]


def kept(s: Session) -> list[dict]:
    """What the console keeps of it, to take a forget back."""
    return ok(s.read("artifacts.visits"))["visits"]


def pinned(s: Session) -> list[str]:
    return [one["page"] or one["id"] for one in menu(s)["pins"]]


def set_version(catalog: Path, version: int) -> None:
    """As of an older toft, whose personal no tenant can read, or as of this one again."""
    with sqlite3.connect(catalog) as con:
        con.execute(f"PRAGMA user_version = {version}")
    con.close()


def document(s: Session, name: str, **kw) -> str:
    return reg(s, name, type_="document", who="writer", **kw)


def put_away(s: Session, doc: str, state: Where | None = Where.TRASH) -> None:
    """To the trash, as its module does it; `state`: where that says it is from then on."""
    ok(as_(s, "writer", "artifacts.set_status", id=doc, status="archived", because="gone"))
    THINGS[doc] = None if state is None else Whereabouts(state)


def brought_back(s: Session, doc: str) -> None:
    THINGS[doc] = Whereabouts(Where.THERE)
    ok(as_(s, "writer", "artifacts.set_status", id=doc, status="active"))


def s_catalog() -> Path:

    return TenantContext.at(toft_home(), "acme").root / "catalogs" / "artifacts.sqlite"


def both(do: list) -> None:
    """Each in a session of its own, in a thread of its own, at the same moment."""
    gate, failed = threading.Barrier(len(do)), []

    def one(call) -> None:
        try:
            with Session("acme", opened_by="script") as own:
                gate.wait(20)
                call(own)
        except BaseException as exc:
            failed.append(exc)

    threads = [threading.Thread(target=one, args=(call,)) for call in do]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert failed == []

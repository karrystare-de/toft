"""Screens 2 and 3, the Inbox and Quick capture: one capture is kept, what waits in the level's own
Inbox is listed, and filed or deleted.

A capture is saved as every typed text is (`toft.console.screens.drafts`): its words are the draft
of `inbox.capture` until the console has saved them, so they outlive the box, the page and the
console. One that is sent has left the box, for the next thought to be typed there: it has a draft
of its own by then (`sent:` and the word that its page gave it), and that word finds the capture
when it is sent again (`once`). A file comes with the request, as the Library's does. Each change is
one run of the inbox plugin's, with one undo (`changes/RUN_ID/undo`)."""

from __future__ import annotations

from typing import Any

from toft.console.screens.base import Action, Asked, Report, Route
from toft.console.screens.drafts import DRAFT, saved, saves

SHOWN = 500  # captures in one answer
CAPTURE = "inbox.capture"
WORDS = ("text", "about", "once")
GONE = "sent:"  # what the draft is of that has left the box and is on its way


def found(asked: Asked) -> Report:
    """What waits, the last captured first, how many there are in all, and what a document among
    them can be filed as beside a task."""
    listed = asked.read("inbox.list", limit=SHOWN)["captures"]
    many = len(listed) if len(listed) < SHOWN else _waiting(asked)
    kinds = [one["name"] for one in asked.read("docs.kinds").get("kinds", [])]
    return {
        "captures": listed,
        "waiting": many,
        "kinds": [kind for kind in kinds if kind != "daily log"],  # the days have those
    }


def counts(asked: Asked) -> Report:
    """What Global says of a level: how many wait, never which."""
    return {"waiting": _waiting(asked)}


def _waiting(asked: Asked) -> int:
    own = "personal" if asked.level == "personal" else "tenant"
    counts = asked.read("artifacts.counts", unsorted=True, level=own)["counts"]
    return next((one["artifacts"] for one in counts if one["filter"] == "total"), 0)


def line(asked: Action) -> Report:
    """What a text says while it is typed. No run, and a POST, as its words are to be in no
    address."""
    return asked.read("inbox.read", from_cli=False, **asked.given)


def left(asked: Asked) -> Report:
    """What was sent and not captured, the first typed first: it was refused, or it never came, and
    its page is not there any more to say so. Each is told as a draft is (`drafts/ID/typed`)."""
    drafts = asked.read("artifacts.drafts", save=CAPTURE)["drafts"]
    return {"left": [{"save": CAPTURE, **one} for one in drafts if one["of"].startswith(GONE)]}


def capture(asked: Action) -> Report:
    return saved(asked, CAPTURE, from_cli=False, **asked.given)


def capture_file(asked: Action) -> Report:
    """Keep the file that the request brings; what was typed goes along as what it is. When the
    Library has the file already, nothing took that text, so it stays a draft."""
    assert asked.file is not None  # the route brings one
    kept = saves(asked, CAPTURE)
    given: dict[str, Any] = {k: v for k, v in asked.given.items() if k != DRAFT}
    done = asked.do("inbox.capture_file", from_cli=False, bytes=asked.file.size, **given)
    if kept is not None and done.get("added"):
        kept.saved(asked.session)
    return done


def sort(asked: Action) -> Report:
    return asked.do("inbox.sort", from_cli=False, **asked.given)


def delete(asked: Action) -> Report:
    return asked.do("inbox.delete", from_cli=False, **asked.given)


ROUTES = (
    Route("GET", "inbox", found),
    Route("GET", "inbox/counts", counts, opens=False),
    Route("GET", "inbox/left", left, exact=True),
    Route("POST", "inbox/line", line, takes=("text", "kind", "keep", "read_on")),
    Route("POST", "inbox/capture", capture, takes=("kind", "keep", "read_on", DRAFT, *WORDS)),
    Route("POST", "inbox/file", capture_file,
          takes=("name", "title", "confirm", DRAFT, *WORDS), brings=True),
    Route("POST", "inbox/sort", sort,
          takes=("captures", "as_", "initiative", "about", "title", "due", "tags", "suggested",
                 "dry_run")),
    Route("POST", "inbox/delete", delete, takes=("captures", "dry_run")),
)  # fmt: skip

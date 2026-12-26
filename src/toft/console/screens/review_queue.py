"""Screen 15, the Review queue: what of a level waits to be put in order, in the three lists that
`docs.review` tells apart. What was captured and not sorted is the Inbox's own list, and its sort
form files it (`toft.console.screens.inbox`); archiving is the artifacts' own change
(`artifacts/ID/status`). Here are the two that this screen alone has: a thing is still right, and a
question is answered.

Looking is no run, and a title is in no address: a thing is named by its id, a question by its
key."""

from __future__ import annotations

from typing import Any

from toft.console.screens.base import Action, Asked, Report, Route

SHOWN = 50  # things of each list in one answer
QUESTION = ("line", "question", "more", "key")


def found(asked: Asked) -> Report:
    """The three lists with how many each has in all, and what a capture can be filed as."""
    said = asked.read("docs.review", limit=SHOWN)
    counts = _counts(said)
    unsorted = asked.read("inbox.list", limit=SHOWN)["captures"] if counts["unsorted"] else []
    kinds = [one["name"] for one in asked.read("docs.kinds")["kinds"]]
    return {
        "unsorted": unsorted,
        "questions": _by_document(said["questions"]),
        "stale": said["stale"],
        "counts": counts,
        "days": said["stale_after_days"],
        "kinds": [kind for kind in kinds if kind != "daily log"],  # the days have those
    }


def counts(asked: Asked) -> Report:
    """How many wait in all, never which: what Global says of a level, and a tenant of personal."""
    return {"waiting": sum(_counts(asked.read("docs.review", limit=1)).values())}


def _counts(said: Report) -> dict[str, int]:
    return {one["why"]: one["things"] for one in said["counts"]}


def _by_document(rows: list[Report]) -> list[Report]:
    """Each document once, with those of its open questions that the answer has."""
    found: dict[str, dict[str, Any]] = {}
    for one in rows:
        about = {key: value for key, value in one.items() if key not in QUESTION}
        document = found.setdefault(one["id"], {**about, "questions": []})
        document["questions"].append({key: one[key] for key in QUESTION})
    return list(found.values())


def still_right(asked: Action) -> Report:
    return asked.do("docs.still_right", from_cli=False, **asked.given)


def tick(asked: Action) -> Report:
    return asked.do("docs.tick_question", from_cli=False, **asked.given)


ROUTES = (
    Route("GET", "review-queue", found),
    Route("GET", "review-queue/counts", counts, opens=False),
    Route("POST", "review-queue/still-right", still_right, takes=("thing",)),
    Route("POST", "review-queue/tick", tick, takes=("doc", "key")),
)

"""What is typed for a task, an initiative, a description or a table's note, and is not saved:
kept as it is typed by `artifacts.draft`, and there again after a reload, a crash or a restart.

A route's `{id}` says where it is typed: the operation that would save it, and what that is of
(`work.update:01J…`, `dataset.annotate:raw.orders`); without that it is of what the operation would
make (`work.create`). A document and a query keep theirs by routes of their own.

**What is saved is no draft, whether its page is there to say so or not.** A page that saves a text
says with that which draft it is (`draft`), and the console drops it once it is saved: the browser's
page may be closed by then. The text of a call that is started is made the draft first, with the
call's run: a console that ends before it could drop it finds in history that it is saved."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from toft.console.backs import ENDED_WELL
from toft.console.levels import LevelSession
from toft.console.screens.base import Action, Asked, Report, Route
from toft.console.screens.fields import invalid
from toft.core.errors import HandlerError
from toft.dispatch.writing import NUMBER_MAX

WRITING = ("base", "writer", "number")  # which text this is (`toft.dispatch.writing`)
TYPED = ("texts", "was", *WRITING)
BODY = 4_000_000  # bytes: `artifacts.draft` refuses what is too long, and says so
DRAFT = "draft"  # with a save: which draft it saves


def _place(asked: Asked) -> Report:
    save, _, of = asked.path["id"].partition(":")
    return {"save": save, "of": of}


def typed(asked: Asked) -> Report:
    """The draft there is; and what its page says of a text that was left as another one closed."""
    asked.warnings += asked.leaving.told(asked.level, asked.path["id"], "this form")
    now = asked.read("artifacts.typed", from_cli=False, **_place(asked))
    run_id = now.pop("run_id", None)
    is_saved = now["texts"] is not None and _is_saved(asked, run_id)
    gone = {"texts": None, "was": None, "typed_at": None} if is_saved else {}
    return {"typed": {**now, **gone, "is_saved": is_saved}}


def _is_saved(asked: Asked, run_id: str | None) -> bool:
    """Whether the run that was started to save a draft did so, though nobody dropped it then."""
    if run_id is None:
        return False
    try:
        return asked.read("runs.show", run_id=run_id)["status"] in ENDED_WELL
    except HandlerError:  # history has it no more, or can't be read: then it is a draft
        return False


def draft(asked: Action) -> Report:
    """Keep what was typed as the draft, or drop it when no `texts` are given. A page that closes
    sends its last text to `left`, which is the same, but done again by the console when it fails
    for now."""
    done = asked.do("artifacts.draft", from_cli=False, **_place(asked), **asked.given)
    asked.leaving.seen(asked.level, asked.path["id"])
    return done


# -- what saves one --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Saves:
    """The draft that a save is of: its place, which text it is, and that text."""

    place: Mapping[str, str]
    writing: Mapping[str, Any]
    text: Mapping[str, Any]

    def begun(self, session: LevelSession, run_id: str) -> None:
        """`run_id` is about to save it. It may be typed so lately that no draft has it yet."""
        self._draft(session, **self.writing, **self.text, run_id=run_id)

    def saved(self, session: LevelSession) -> None:
        """It is saved, so it is no draft. One that was typed since stays, whoever typed it; but the
        same text is the one that is saved, also when its page sent it once more."""
        number = self.writing["number"]
        now = session.dispatch("artifacts.typed", from_cli=False, **self.place).report
        mine = {key: now.get(key) for key in ("writer", "texts")}
        if mine == {"writer": self.writing["writer"], "texts": self.text.get("texts")}:
            number = max(number, now["number"] or 0)
        self._draft(session, **self.writing | {"number": number + 1})

    def _draft(self, session: LevelSession, **given: Any) -> None:
        # what it says is nobody's: another text may be the draft by now, which stays then
        session.dispatch("artifacts.draft", from_cli=False, **self.place, **given)


def saves(asked: Action, save: str) -> Saves | None:
    """The draft that the page's save by the operation `save` is of (`draft`); None without one."""
    if (said := asked.given.get(DRAFT)) is None:
        return None
    is_one = isinstance(said, dict) and said.keys() <= {"of", *TYPED} and "writer" in said
    of, number = (said.get("of", ""), said.get("number")) if is_one else (None, None)
    if not (isinstance(of, str) and type(number) is int and 0 <= number < NUMBER_MAX):
        raise invalid("`draft` does not say which draft the text is", "Reload the page.")
    writing = {key: said.get(key) for key in WRITING}
    return Saves(
        {"save": save, "of": of}, writing, {k: said[k] for k in ("texts", "was") if k in said}
    )


def saved(asked: Action, save: str, /, **params: Any) -> Report:
    """The report of the operation `save`, and the draft of what it saved is dropped."""
    kept = saves(asked, save)
    done = asked.do(save, **{name: given for name, given in params.items() if name != DRAFT})
    if kept is not None:
        kept.saved(asked.session)
    return done


ROUTES = (
    Route("GET", "drafts/{id}/typed", typed, exact=True),
    Route("POST", "drafts/{id}/draft", draft, takes=TYPED, body=BODY),
    # a browser lets a closing page send no more than the console takes of any request
    Route("POST", "drafts/{id}/left", draft, takes=TYPED, insists=("texts",)),
)

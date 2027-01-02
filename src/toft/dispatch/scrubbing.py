"""What of a call's result goes through the scrubber of its secrets, and what never does.

A `Scrubber` takes a secret out wherever it stands in a text, by the letters alone. That is right
for what came from a source, a driver or the owner, and wrong for what toft reads again itself: a
run given the value `sales` would lose the name of its table `sales.a`, and with it the link and
the write main makes for it. So five things stay as they are, whatever they hold: a result's own
fields and those of its issues, the names an operation says stand in it (`Handler.result_names`),
the names of an operation's own params (`scrubbed_params`), in the write of a file main's own words,
with which its `path` and `staged` begin (`scrubbed_after`, `Grants.own_words`), and the line with
which an issue's message begins (`scrubbed_message`). None can say a secret: toft wrote them, or the
owner did, in the open. What main planned itself, what stands in an effect's params, it knows again
in what a runtime scrubbed (`is_scrubbed`), and takes from its own ticket (`Grants.as_planned`)."""

from __future__ import annotations

import dataclasses
import re
from collections.abc import Collection, Mapping, Sequence
from typing import Any, Protocol

from toft.contracts import Issue
from toft.core.errors import ErrorCategory, Place
from toft.core.redact import CONNECTION_STRING, REDACTED, Scrubber

type Path = tuple[str, ...]


class Scrub(Protocol):
    """`Scrubber.scrub`: takes the secrets out of a text, but for a number of toft's own."""

    def __call__(self, text: str, own: tuple[int, int] | None = None, /) -> str: ...


# what toft itself writes in a result, from the ticket, its own clock or its catalogs
_RESULT_FIELDS = frozenset(
    {"schema_version", "run_id", "operation", "status", "classification", "artifacts"}
)
_ISSUE_FIELDS = frozenset(f.name for f in dataclasses.fields(Issue))
_PLACE_FIELDS = frozenset(f.name for f in dataclasses.fields(Place))
_MARK = re.compile(r"<[^<>]*>")  # what a scrubbed text holds in place of a secret
_MARKS = re.compile("|".join(map(re.escape, (REDACTED, CONNECTION_STRING))))
_ALL = "*"


def scrubbed_result(
    result: Mapping[str, Any], scrub: Scrub, names: Sequence[str] = ()
) -> dict[str, Any]:
    """An `ExecutionResult` as JSON with its texts scrubbed, a metric's name too: all but its own
    fields, those of its issues and what stands at `names` (`Handler.result_names`). An issue's code
    stays a code (`scrubbed_code`), and its line a line (`scrubbed_message`)."""
    paths = [tuple(name.split(".")) for name in names]
    out = {
        k: scrubbed_json(v, None if k in _RESULT_FIELDS else scrub, below(paths, k))
        for k, v in result.items()
    }
    for key in ("warnings", "errors"):
        if isinstance(issues := result.get(key), list | tuple):
            out[key] = [_scrubbed_issue(issue, scrub) for issue in issues]
    return out


def _scrubbed_issue(issue: Any, scrub: Scrub) -> Any:
    """An issue as JSON, scrubbed: what `Issue.from_dict` reads of it stays readable."""
    if not isinstance(issue, Mapping):
        return scrubbed_json(issue, scrub)
    out = {k if k in _ISSUE_FIELDS else scrub(k): scrubbed_json(v, scrub) for k, v in issue.items()}
    if isinstance(out.get("code"), str):
        out["code"] = scrubbed_code(out["code"])
    if issue.get("category") in list(ErrorCategory):
        out["category"] = issue["category"]
    if _is_place(at := issue.get("at")):  # three numbers of toft's: no text is in it
        out["at"] = dict(at)
        if isinstance(message := issue.get("message"), str):
            out["message"] = scrubbed_message(message, at["line"], scrub)
    return out


def _is_place(at: Any) -> bool:
    return (
        isinstance(at, Mapping)
        and at.keys() == _PLACE_FIELDS
        and all(type(number) is int for number in at.values())
    )


def scrubbed_issue(issue: Issue, scrub: Scrub) -> Issue:
    """`issue` as history keeps it: its message and its hint scrubbed."""
    line = issue.at.line if issue.at is not None else None
    message = scrubbed_message(issue.message, line, scrub)
    hint = scrub(issue.hint) if issue.hint is not None else None
    return dataclasses.replace(issue, message=message, hint=hint)


def scrubbed_message(message: str, line: int | None, scrub: Scrub) -> str:
    """An issue's message scrubbed. One about a place in the call's SQL begins with that place's
    `line` (`toft.core.sql_text.placed`): `line 3: regin: ...`. That number is toft's own, and goes
    out with the place, so it stays when a value is 3 too; the 3s behind it do not."""
    # the word itself goes when it is a value, and main scrubs what a runtime scrubbed before
    for word in ("line", REDACTED) if line is not None else ():
        said = f"{word} {line}"
        if message.startswith((f"{said}: ", f"{said}, at the end: ")):
            return scrub(message, (len(word) + 1, len(said)))
    return scrub(message)


def scrubbed_params(
    params: Mapping[str, Any], scrub: Scrub, own: Collection[str] | None = None
) -> dict[str, Any]:
    """An operation's params as JSON, what stands in them scrubbed and their names not. `own`: the
    names it has, for params read from a file, where any text may stand (None: they were parsed
    here, so each is one)."""
    return {
        name if own is None or name in own else scrub(name): scrubbed_json(value, scrub)
        for name, value in params.items()
    }


def scrubbed_after(text: str, own: str, scrubber: Scrubber) -> str:
    """`text`, which begins with `own`, words of toft's or the owner's, with what stands behind them
    scrubbed; all of it when a value begins in the one and ends in the other."""
    end = len(own)
    if any(start < end < stop for start, stop in scrubber.values_in(text)):
        return scrubber.scrub(text)
    return own + scrubber.scrub(text[end:])


def holds_mark(text: str) -> bool:
    """Whether a scrubber took something out of `text`."""
    return _MARKS.search(text) is not None


def scrubbed_code(scrubbed: str) -> str:
    """An issue's code once scrubbed, still a code (main raises an error by it)."""
    return _MARK.sub("REDACTED", scrubbed)


def is_scrubbed(sent: Any, whole: Any) -> bool:
    """Whether `sent` is the JSON value `whole` as a scrubber leaves it: the same, but for its
    marks, each in place of some text, in the keys of a mapping too."""
    if isinstance(sent, str) and isinstance(whole, str):
        return _is_scrubbed_text(sent, whole)
    if isinstance(sent, Mapping) and isinstance(whole, Mapping):
        return _is_scrubbed_mapping(sent, whole)
    if isinstance(sent, list | tuple) and isinstance(whole, list | tuple):
        return len(sent) == len(whole) and all(map(is_scrubbed, sent, whole))
    return type(sent) is type(whole) and bool(sent == whole)


def _is_scrubbed_mapping(sent: Mapping[str, Any], whole: Mapping[str, Any]) -> bool:
    """Each entry of `sent` is one of `whole`'s, and none of `whole`'s is missing. Two whose keys
    came out alike are one entry in `sent`, with the value of the last."""
    marked = [key for key in sent if key not in whole]
    lost = [key for key in whole if key not in sent]
    return (
        all(is_scrubbed(sent[key], whole[key]) for key in sent if key in whole)
        and all(any(is_scrubbed(key, was) for key in marked) for was in lost)
        and all(
            any(is_scrubbed(key, was) and is_scrubbed(sent[key], whole[was]) for was in lost)
            for key in marked
        )
    )


def lost_keys(sent: Any, whole: Any) -> set[str]:
    """The keys of the mappings in `whole` that `sent`, which `is_scrubbed` of it, holds no more:
    each held a secret. Below such a one, every key."""
    if isinstance(whole, Mapping):
        there = sent if isinstance(sent, Mapping) else {}
        lost = {key for key in whole if key not in there}
        return lost.union(*(lost_keys(there.get(key), value) for key, value in whole.items()))
    if isinstance(whole, list | tuple):
        items = sent if isinstance(sent, list | tuple) else [None] * len(whole)
        return set().union(*map(lost_keys, items, whole))
    return set()


def _is_scrubbed_text(sent: str, whole: str) -> bool:
    first, *between = _MARKS.split(sent)
    if not between:
        return sent == whole
    *between, last = between
    if not whole.startswith(first):
        return False
    at = len(first)  # what is between two marks is taken where it comes first: no other place
    for part in between:  # leaves more for what is behind it
        at = whole.find(part, at + 1)
        if at < 0:
            return False
        at += len(part)
    return at < len(whole) - len(last) and whole.endswith(last)


def scrubbed_json(value: Any, scrub: Scrub | None, names: Sequence[Path] = ()) -> Any:
    """`value`, JSON values as a contract holds them, as plain dicts and lists with every text
    scrubbed, the keys of a mapping too (None: as they are). What stands at one of `names` stays,
    each the keys down to it (`*`: each item of a list, each value of a mapping): a text there, or
    a mapping's keys. The keys on the way there are the operation's own words, and stay too."""
    if isinstance(value, str):
        return value if scrub is None or () in names else scrub(value)
    if isinstance(value, Mapping):
        return {
            k if scrub is None or names else scrub(k): scrubbed_json(v, scrub, below(names, k))
            for k, v in value.items()
        }
    if isinstance(value, list | tuple):
        return [scrubbed_json(v, scrub, below(names, _ALL)) for v in value]
    return value


def below(names: Sequence[Path], key: str) -> list[Path]:
    """Of `names`, each the keys down to it, those that stand below `key`, from there on."""
    return [path[1:] for path in names if path and path[0] in (key, _ALL)]

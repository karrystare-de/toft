"""What of a call's result goes through the scrubber of its secrets, and what never does.

A `Scrubber` takes a secret out wherever it stands in a text, by the letters alone. That is right
for what came from a source, a driver or the owner, and wrong for what toft reads again itself: a
run given the value `sales` would lose the name of its table `sales.a`, and with it the link and
the write main makes for it. So two things stay as they are, whatever they hold: a result's own
fields, and the names an operation says stand in it (`Handler.result_names`). Neither can
say a secret: toft wrote them, or the owner did, in the open. What main planned itself, an effect's
params, it knows again in what a runtime scrubbed (`is_scrubbed`), and takes from its own ticket
(`Grants.as_planned`)."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from toft.core.redact import CONNECTION_STRING, REDACTED

type Scrub = Callable[[str], str]
type Path = tuple[str, ...]

# what toft itself writes in a result, from the ticket, its own clock or its catalogs
_RESULT_FIELDS = frozenset(
    {"schema_version", "run_id", "operation", "status", "classification", "artifacts"}
)
_MARK = re.compile(r"<[^<>]*>")  # what a scrubbed text holds in place of a secret
_MARKS = re.compile("|".join(map(re.escape, (REDACTED, CONNECTION_STRING))))
_ALL = "*"


def scrubbed_result(
    result: Mapping[str, Any], scrub: Scrub, names: Sequence[str] = ()
) -> dict[str, Any]:
    """An `ExecutionResult` as JSON with its texts scrubbed, a metric's name too: all but its own
    fields and what stands at `names` (`Handler.result_names`). An issue's code stays a code
    (`scrubbed_code`)."""
    paths = [tuple(name.split(".")) for name in names]
    out = {
        k: scrubbed_json(v, None if k in _RESULT_FIELDS else scrub, _below(paths, k))
        for k, v in result.items()
    }
    for key in ("warnings", "errors"):
        for issue in out.get(key) or ():
            if isinstance(issue, dict) and isinstance(issue.get("code"), str):
                issue["code"] = scrubbed_code(issue["code"])
    return out


def scrubbed_code(scrubbed: str) -> str:
    """An issue's code once scrubbed, still a code (main raises an error by it)."""
    return _MARK.sub("REDACTED", scrubbed)


def is_scrubbed(sent: Any, whole: Any) -> bool:
    """Whether `sent` is the JSON value `whole` as a scrubber leaves it: the same, but for its
    marks, each in place of some text. One with a scrubbed key is not known again."""
    if isinstance(sent, str) and isinstance(whole, str):
        return _is_scrubbed_text(sent, whole)
    if isinstance(sent, Mapping) and isinstance(whole, Mapping):
        return sent.keys() == whole.keys() and all(is_scrubbed(sent[k], whole[k]) for k in whole)
    if isinstance(sent, list | tuple) and isinstance(whole, list | tuple):
        return len(sent) == len(whole) and all(map(is_scrubbed, sent, whole))
    return type(sent) is type(whole) and bool(sent == whole)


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
            k if scrub is None or names else scrub(k): scrubbed_json(v, scrub, _below(names, k))
            for k, v in value.items()
        }
    if isinstance(value, list | tuple):
        return [scrubbed_json(v, scrub, _below(names, _ALL)) for v in value]
    return value


def _below(names: Sequence[Path], key: str) -> list[Path]:
    return [path[1:] for path in names if path and path[0] in (key, _ALL)]

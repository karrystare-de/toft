"""Screen 21, Queries: a level's saved queries, one query with its revisions and what changed
between them, a save that never goes over another one unseen, and the rows a query gives, read
from a cursor (`toft.console.cursors`).

The saved text is run as `query.fetch_many`, and an edited one as `db.fetch_many`, so db's screen
for reads (READ_ONLY_SQL) and its read-only connection stand before both. A query over the lakes
has no profile: its edited text is run as `dataset.fetch_many`, in the sandbox of the lakes' SQL."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from decimal import Decimal, InvalidOperation
from typing import Any

from toft.console.levels import problem_shown
from toft.console.screens.base import MOST, Action, Asked, Report, Route, limit_of
from toft.console.screens.commands import ONCE_MAX, begun
from toft.console.screens.fields import invalid
from toft.console.screens.production import PRODUCTION, unchanged, weighed
from toft.core.personal import PREFIX
from toft.core.sql_text import LAKES

REVISIONS = 200  # revisions a query's page lists
SQL_MAX = 1_000_000  # bytes of UTF-8 a query holds (`QueriesConfig`)
# JSON writes a control character, one byte of the text, in six; and there is more than the text
BODY = 6 * SQL_MAX + 256 * 1024
SIZES = (50, 200, 500)  # rows at a time
FETCHES = ("query.fetch_many", "query.fetch_one", "query.fetch_all")
ON_A_PROFILE, ON_THE_LAKES = "db.fetch_many", "dataset.fetch_many"  # what runs a text of no name


# -- the library -----------------------------------------------------------------------------------


def queries(asked: Asked) -> Report:
    """The first `limit` queries by name, or the best that hold every word of `text`; of those
    that have the tag `tag`, when it is given; and how many have each tag."""
    limit = limit_of(asked)
    text = str(asked.given.get("text", "")).strip()
    every = asked.read("query.list", wide=True, brief=True)["queries"]
    found = every
    if text:
        found = asked.read("query.search", text=text, limit=MOST, wide=True)["queries"]
    tags = Counter(tag for query in every for tag in query["tags"])
    if tag := asked.given.get("tag"):
        found = [query for query in found if tag in query["tags"]]
    personal = sum(query["name"].startswith(PREFIX) for query in every)
    return {
        "queries": found[:limit],
        "found": len(found),
        "own": len(every) - personal,
        "personal": personal,
        "tags": [{"tag": name, "queries": n} for name, n in sorted(tags.items())],
        "drafts": asked.read("query.drafts")["drafts"],
    }


_OF_A_RUN = ("run_id", "operation", "status", "started_at", "opened_by", "parent_operation")


def last_runs(asked: Asked) -> Report:
    """The newest fetch of each query, by the query's id, which a rename leaves as it is; and since
    when the history was looked at, when that was not all of it. A fetch that kept no id (it was
    cancelled as it opened, it failed, an older toft made it) is found by the query's name, unless
    the query was made after it: another one had the name then. One of personal's runs in no tenant,
    so it has none in a tenant's history."""
    ran = asked.read("runs.latest", operations=list(FETCHES), key="id", param="name")
    by_id, by_name = ({run["value"]: run for run in ran[of]} for of in ("latest", "by_param"))
    last = {}
    for query in asked.read("query.list", brief=True)["queries"]:
        named = by_name.get(query["name"])
        runs = [by_id.get(query["id"]), named if named and named["run_id"] > query["id"] else None]
        if newest := max(filter(None, runs), key=lambda run: run["came"], default=None):
            last[query["id"]] = {k: newest[k] for k in _OF_A_RUN}
    return {"last": last, "since": ran["since"]}


def count(asked: Asked) -> Report:
    """How many queries the level has of its own: all that Global shows of them."""
    rows = asked.read("query.list", brief=True)["queries"]
    return {"queries": sum(not query["name"].startswith(PREFIX) for query in rows)}


# -- one query -------------------------------------------------------------------------------------


def query(asked: Asked) -> Report:
    """A query at its latest revision, or at `rev`: its text and binds, its revisions, what links
    to it, the profiles on its engine (none of one over the lakes), and what was typed and is not
    saved (`typed`), for a query of this level."""
    rev = asked.given.get("rev")
    shown = asked.read(
        "query.show", name=asked.path["name"], limit=REVISIONS, brief=True,
        **({"rev": rev} if rev else {}),
    )  # fmt: skip
    links = asked.read("artifacts.related", id=shown["id"])["links"]
    mine = not shown["name"].startswith(PREFIX)
    return {
        "query": shown,
        "links": [link for link in links if link["direction"] == "<-"],
        "profiles": _profiles(asked, shown["engine"]) if mine and shown["engine"] != LAKES else [],
        "typed": _typed(asked, shown["id"]) if mine else None,
    }


def _profiles(asked: Asked, engine: str) -> list[Report]:
    rows = asked.read("vault.list")["profiles"]
    return [offered(row) for row in rows if row["platform"] == engine]


def offered(row: Mapping[str, Any]) -> Report:
    """A profile as a page offers it."""
    kept = ("name", "environment", "classification", "has_secret")
    return {**{key: row[key] for key in kept}, "production": row["environment"] == PRODUCTION}


def ready(asked: Asked) -> Report:
    """Why no run with the profile can start: an archived tenant makes no runtime, so one with its
    database's driver has to be there. The page asks it in such a tenant alone. It is asked in the
    profile's own environment, as `rows` runs there."""
    operation = ON_A_PROFILE
    info = next(info for info in asked.operations() if info.name == operation)
    call = weighed(asked, info, {"profile": asked.given.get("profile"), "sql": "SELECT 1"}, "reads")
    asked.read_in(call.environment, "runtimes.explain", operation=operation, params=call.params)
    refused = [issue for issue in asked.warnings if issue.code == "TENANT_ARCHIVED"]
    asked.warnings = [issue for issue in asked.warnings if issue not in refused]
    return {"refused": problem_shown(refused[0]) if refused else None}


def diff(asked: Asked) -> Report:
    """What changed from revision `a` to `b`."""
    return asked.read("query.diff", name=asked.path["name"], **asked.given)


def compare(asked: Action) -> Report:
    """What an edited text, which no revision holds yet, changes in revision `rev`: no run."""
    sql, rev = text_of(asked, "sql"), asked.given.get("rev")
    return asked.read("query.compare", name=asked.path["name"], sql=sql, rev=rev)


def binds(asked: Action) -> Report:
    """The binds an edited text names, for the form to ask for; its refusal when they can't be
    read. Nothing is run or kept."""
    return asked.read("query.binds", sql=text_of(asked, "sql"), engine=text_of(asked, "engine"))


def save(asked: Action) -> Report:
    """Keep a text as the query's latest revision. `after` is the revision it was made from (0 for
    a new query), and a save over one made meanwhile is refused: QUERY_CHANGED."""
    after = asked.given.get("after")
    if type(after) is not int:
        raise invalid("a save says which revision its text was made from", "Reload the page.")
    return asked.do("query.save", name=asked.path["name"], **asked.given)


# -- what is typed and not saved -------------------------------------------------------------------


def _typed(asked: Asked, of: str) -> Report:
    """The draft of a query, by its id, of `new` or of `scratch`; and what its page says of a text
    that was left as another one closed."""
    what = "the Scratch page" if of == "scratch" else "this query"
    asked.warnings += asked.leaving.told(asked.level, of, what)
    return asked.read("query.typed", of=of)


def typed(asked: Asked) -> Report:
    return {"typed": _typed(asked, asked.path["id"])}


def draft(asked: Action) -> Report:
    """Keep what was typed as the draft, or `discard` it. A page that closes sends its last text to
    `left`, which is the same, but done again by the console when it fails for now."""
    done = asked.do("query.draft", of=asked.path["id"], **asked.given)
    asked.leaving.seen(asked.level, asked.path["id"])
    return done


def remember(asked: Action) -> Report:
    """Keep what the query's runs were given, but for the values."""
    return asked.do("query.remember", of=asked.path["id"], **asked.given)


def rename(asked: Action) -> Report:
    return asked.do("query.rename", name=asked.path["name"], **asked.given)


# -- its rows --------------------------------------------------------------------------------------


def rows(asked: Action) -> Report:
    """Open a cursor on the query's saved text, or on the edited one (`sql`), with a profile and a
    value for each bind; or say what is wrong with a value (`problems`), or, for a production
    profile, what to ask first (`asks`). A query over the lakes runs with none: the page says so
    (`profile` is null). `seen` is the latest revision that the page shows, and `rev` another one
    that was picked. `of` is the id of the query that the page shows: its name may be another one's
    by now, and then nothing runs."""
    given = asked.given
    once, size = once_and_size(asked)
    name, profile = asked.path["name"], _profile_of(asked)
    values, problems = values_of(given.get("binds"))
    if problems:
        return begun(problems=problems)
    params: Report = {"binds": values, "size": size}
    if profile is not None:
        params["profile"] = profile
    if "sql" in given:
        operation = ON_THE_LAKES if profile is None else ON_A_PROFILE
        params["sql"] = text_of(asked, "sql")
    else:
        operation = "query.fetch_many"
        which = {"rev": given.get("rev"), "seen": given.get("seen"), "id": given.get("of")}
        params |= {"name": name, **which}
    info = next(info for info in asked.operations() if info.name == operation)
    call = weighed(asked, info, params, "reads")
    if (asks := call.asks([])) and given.get("confirmed") != asks:
        return begun(asks=asks)
    still = unchanged(call.profiles)
    return begun(started=asked.open(operation, call.params, once, call.environment, still=still))


def _profile_of(asked: Asked) -> str | None:
    """The profile that a run is on; None when the page says that it is over the lakes. One that
    says nothing of it is refused: an edited text of a database would run over the lakes."""
    if "profile" in asked.given and asked.given["profile"] is None:
        return None
    return text_of(asked, "profile")


def once_and_size(asked: Asked) -> tuple[str, int]:
    """What each run says of itself, and how many rows come at a time."""
    once, size = asked.given.get("once"), asked.given.get("size")
    if not (isinstance(once, str) and 0 < len(once) <= ONCE_MAX) or size not in SIZES:
        raise invalid("a run of a query needs `once` and `size`", "Reload the page.")
    return once, size


def values_of(given: Any) -> tuple[dict[str, Any], list[Report]]:
    """The value of each bind, as its kind reads what was typed, and what is wrong with any: the
    field and what to do, never the value."""
    if not isinstance(given, list) or not all(isinstance(one, Mapping) for one in given):
        raise invalid("`binds` is no list of a form's fields", "Reload the page.")
    values: dict[str, Any] = {}
    problems: list[Report] = []
    for one in given:
        name, kind, text = (one.get(key) for key in ("name", "kind", "value"))
        if not isinstance(name, str) or not isinstance(text, str) or kind not in _KINDS:
            raise invalid("a bind has a name, a kind and what was typed", "Reload the page.")
        try:
            values[name] = _KINDS[kind](text)
        except _Unread as exc:
            message, hint = exc.args
            problems.append({"field": name, "message": message, "hint": hint})
    return values, problems


class _Unread(Exception):
    """What was typed is no value of its kind: why, and what to do."""


def _number(text: str) -> int | float:
    typed = text.strip()
    try:
        exact = Decimal(typed)
        whole = int(typed) if typed.lstrip("+-").isdecimal() else None
    except (InvalidOperation, ValueError):
        exact = whole = None
    if exact is None or not exact.is_finite() or not typed.isascii():
        raise _Unread("This is not a number", "Type one, such as 42 or 0.5, or give it as text.")
    if whole is not None:
        return whole
    if Decimal(repr(float(exact))) != exact:
        raise _Unread(
            "This has more digits than a number of a bind keeps",
            "Give it as text, and let the SQL make a number of it: to the last digit.",
        )
    return float(exact)


def _yes_no(text: str) -> bool:
    if text not in ("true", "false"):
        raise _Unread("This is neither true nor false", "Pick one of the two.")
    return text == "true"


_KINDS = {"text": str, "number": _number, "yes_no": _yes_no, "null": lambda text: None}


def text_of(asked: Asked, name: str) -> str:
    found = asked.given.get(name)
    if not isinstance(found, str) or not found:
        raise invalid(f"`{name}` is no text", "Reload the page.")
    return found


WRITING = ("base", "writer", "number")  # which text this is (`toft.dispatch.writing`)
TYPED = ("sql", "after", "rev", "name", "engine", "description", *WRITING)
ROUTES: Sequence[Route] = (
    Route("GET", "queries", queries, takes=("text", "tag", "limit")),
    Route("GET", "queries/last", last_runs),
    Route("GET", "queries/ready", ready, takes=("profile",)),
    Route("GET", "queries/count", count, opens=False),
    Route("POST", "queries/binds", binds, takes=("sql", "engine"), body=BODY),
    Route("GET", "queries/{id}/typed", typed, exact=True),
    Route("POST", "queries/{id}/draft", draft, takes=("discard", *TYPED), body=BODY),
    # a browser lets a closing page send no more than the console takes of any request
    Route("POST", "queries/{id}/left", draft, takes=TYPED, insists=("sql",)),
    Route("POST", "queries/{id}/remember", remember, takes=("profile", "size", "kinds")),
    Route("GET", "query/{name}", query, takes=("rev",), exact=True),
    Route("GET", "query/{name}/diff", diff, takes=("a", "b")),
    Route("POST", "query/{name}/compare", compare, takes=("rev", "sql"), body=BODY),
    Route("POST", "query/{name}/save", save,
          takes=("sql", "engine", "description", "after", "of", "draft", *WRITING), body=BODY),
    Route("POST", "query/{name}/rename", rename, takes=("to",)),
    Route("POST", "query/{name}/rows", rows,
          takes=("profile", "binds", "size", "rev", "seen", "of", "sql", "once", "confirmed"),
          body=BODY),
)  # fmt: skip

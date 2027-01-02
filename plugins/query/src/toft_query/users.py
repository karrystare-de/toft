"""Who uses a saved query: the pipelines and the presets that run it, the notebooks that did, and
the documents, tasks and other artifacts that link to it, by their kind, name and id.
`toft_query.usage` says it beside the query's runs, whose answers know most of it.

Each is told once: one that runs it says so, whether it links to it too or not. A notebook is told
by its place in the tenant's folder, as its artifact is named, and one that is anywhere else by its
file's name alone. Of one of personal's a tenant has what links to it there."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Iterable, Mapping
from typing import TYPE_CHECKING, Any

from toft.contracts import Issue
from toft.core.paths import same_name_key
from toft_query.params import QUERY

if TYPE_CHECKING:
    from toft_query.usage import Asked

type Report = dict[str, Any]

NAMED = 5  # pipelines that a warning names


class Users:
    """Adds to the queries of `asked` who uses each. `ask` is how another module is asked
    (`Usage.ask`), and what one can't tell is in `warnings`."""

    def __init__(self, ask: Callable[..., Report], asked: Asked, warnings: list[Issue]) -> None:
        self.ask = ask
        self.asked = asked
        self.warnings = warnings

    def add(self, ran: Report, piped: Report) -> None:
        """Who uses them, with what run history and the pipelines said of their runs."""
        self._pipelines(piped)
        for one in ran.get("presets", ()):
            if (used := self.asked.of(one["of"])) is not None:
                used.by.append(_user("preset", one["name"], one["id"], "runs it"))
        self._notebooks(ran.get("ran", ()))
        self._links()

    def _pipelines(self, piped: Report) -> None:
        for one in piped.get("run_by", ()):
            if (used := self.asked.of(one["query"])) is not None:
                steps = one["steps"]
                how = f"its step{'s' if len(steps) > 1 else ''} {', '.join(steps)}"
                used.by.append(_user("pipeline", one["name"], one["id"], how, steps=steps))
        if may := piped.get("may_run"):
            said = ", ".join(f"`{one['name']}`" for one in may[:NAMED])
            more = f" and {len(may) - NAMED} more" if len(may) > NAMED else ""
            self.warnings.append(
                Issue(
                    "USES_UNSURE",
                    f"these pipelines can't be read, so they may run any query: {said}{more}",
                    "See what is wrong: toft pipeline doctor",
                )
            )

    def _notebooks(self, ran: Iterable[Report]) -> None:
        """The notebooks that ran it, as far back as run history goes."""
        ran = [one for one in ran if one["notebooks"]]
        if not ran:
            return
        found = self.ask(
            "Which notebook ran a query", "artifacts.find", type="notebook", limit=10**6
        )
        kept = {same_name_key(one["name"]): one for one in found.get("artifacts", ())}
        made: dict[str, Counter[tuple[str, str | None]]] = {}
        for one in ran:  # twice for a query of which some runs are known by its name alone
            if (id_ := self.asked.id_of(one["of"])) is not None:
                for at in one["notebooks"]:
                    made.setdefault(id_, Counter())[_notebook(at, kept)] += at["times"]
        for id_, notebooks in made.items():
            for (name, notebook), times in notebooks.items():
                how = f"ran it {'once' if times == 1 else f'{times:,} times'}"
                self.asked.used[id_].by.append(_user("notebook", name, notebook, how, times=times))

    def _links(self) -> None:
        ids = {query.artifact.shown_id: query.artifact.id for query in self.asked.queries}
        found = self.ask(
            "What links to the queries", "artifacts.linked", ids=list(ids), direction="in"
        ).get("links", ())
        links = [one for one in found if one["status"] == "active" and one["end_type"] != QUERY]
        tasks = self._tasks({link["id"] for link in links if link["end_type"] == "task"})
        there = {(id_, one["id"]) for id_, used in self.asked.used.items() for one in used.by}
        for link in links:
            at, kind = (ids[link["of"]], link["id"]), link["end_type"]
            if at in there or (kind == "task" and tasks is not None and link["id"] not in tasks):
                continue
            there.add(at)
            said = (tasks or {}).get(link["id"], {})
            how = f"{link['type'].replace('_', ' ')} it"
            self.asked.used[at[0]].by.append(_user(kind, link["name"], link["id"], how, **said))

    def _tasks(self, ids: Collection[str]) -> dict[str, Report] | None:
        """How each of these tasks stands, of those that are left to do: one that is done uses
        nothing. None when nobody can tell."""
        if not ids:
            return {}
        told = self.ask("How the tasks stand", "work.list", ids=sorted(ids), limit=len(ids))
        if "tasks" not in told:
            return None
        return {one["id"]: {"status": one["status"], "due": one["due"]} for one in told["tasks"]}


def _notebook(at: Report, kept: Mapping[str, Report]) -> tuple[str, str | None]:
    """Its name and its id: those of its artifact, when it is in the tenant's folder; else where
    it is there, or its file's name, and no id."""
    if at["place"] is None:
        return at["name"], None
    its = kept.get(same_name_key(at["place"]))
    return (at["place"], None) if its is None else (its["name"], its["id"])


def _user(kind: str, name: str, id_: str | None, how: str, **more: Any) -> Report:
    return {"kind": kind, "name": name, "how": how, **more, "id": id_}

"""What the doctor finds among the lake_table artifacts: those a drop or an alias change left
behind (light: no driver)."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Any

from toft.contracts import Issue
from toft.core.ids import is_id
from toft.dispatch import HandlerContext
from toft.dispatch.fetch import LAKE_TABLE, Ask
from toft_dataset import manage, refs
from toft_dataset.doctor import wording
from toft_dataset.doctor.lakes import Finding, ReadLake, Seen, Trash
from toft_dataset.doctor.repair import GONE_FOR_GOOD, REPAIR, leaves


def in_artifacts(
    context: HandlerContext, ask: Ask, lakes: Sequence[ReadLake], trash: Trash
) -> list[Finding]:
    """The lake_table artifacts, each list read once (`manage.FIND_LIMIT`, newest change
    first; DOCTOR_LIST_CUT when it is cut): archived ones whose trash is gone, active ones
    named after an alias no lake has."""
    limit = manage.FIND_LIMIT
    found: list[Finding] = []
    listed: dict[str, list[Mapping[str, Any]]] = {}
    for status in ("active", "archived"):
        rows = ask("artifacts.find", type=LAKE_TABLE, status=status, limit=limit)
        listed[status] = rows["artifacts"]
        if len(listed[status]) >= limit:
            found.append(Finding(wording.cut(status, limit), None))
    for row in listed["archived"]:
        found += _dropped(context, row, lakes, trash)
    claimed: dict[str, str] = {}  # a new name, by the artifact that takes it
    for row in listed["active"]:  # newest first: the newest left behind takes the name
        left = _left_behind(row, lakes)
        if left is not None:
            found.append(_alias_orphan(context, ask, left, claimed, trash))
    return found


def _dropped(
    context: HandlerContext, row: Mapping[str, Any], lakes: Sequence[ReadLake], trash: Trash
) -> list[Finding]:
    """ARTIFACT_TRASH_GONE: an archived artifact a drop tagged, none of whose drops' trash
    items is left (two tags: its restore could not untag the first)."""
    tids = _tagged(row, manage.TRASH_TAG)
    if not tids or any(tid in trash for tid in tids):
        return []
    aid, what = str(row["id"]), f"{row['id']} ({row['name']})"
    message = (
        f"artifact {what} of a dropped table is archived, but its trash item "
        f"{', '.join(tids)} is gone"
    )
    hint = f"The table can't come back: {REPAIR} removes the artifact."
    fix = partial(_change, context, "artifacts.remove", "removed", id=aid)
    return [Finding(Issue("ARTIFACT_TRASH_GONE", message, hint), _lakes_of(row, lakes), what, fix)]


@dataclass(frozen=True)
class _Left:
    """An active artifact named `alias.folder` whose alias no lake has (after `storage mark
    --alias`). `tagged`: the lakes its `lake-<id>` tags name, by scope id; one without a tag
    (a user took it off) may be of any lake. `own`: those of them that are there, and among
    them `homes`, which hold a table of its folder name, and `unclear`, where toft can't tell."""

    aid: str
    name: str
    alias: str
    folder: str
    tagged: frozenset[str]
    own: Sequence[ReadLake]
    homes: Sequence[ReadLake]
    unclear: Sequence[ReadLake]

    def finding(
        self,
        why: str,
        hint: str,
        fix: Callable[[], str] | None = None,
        *,
        code: str = "ALIAS_ORPHAN",
    ) -> Finding:
        """It was left behind, and `why`."""
        message = f"artifact {self.aid} is named {self.name}, but no lake has the alias "
        lakes = self.tagged | {lake.lake_id for lake in (*self.homes, *self.unclear)}
        what = f"{self.aid} ({self.name})" if fix is not None else ""
        return Finding(Issue(code, f"{message}{self.alias}{why}", hint), lakes, what, fix)


def _left_behind(row: Mapping[str, Any], lakes: Sequence[ReadLake]) -> _Left | None:
    """The artifact when no lake has its name's alias, and where its table may be now."""
    name = str(row["name"])
    alias, _, folder = name.partition(".")
    if not folder or any(lake.alias == alias for lake in lakes):
        return None
    tagged = frozenset(_tagged(row, refs.LAKE_TAG))
    own = [lake for lake in lakes if lake.lake_id in tagged] if tagged else lakes
    seen = [(lake, lake.look(folder)) for lake in own]
    homes = [lake for lake, here in seen if here is Seen.TABLE]
    unclear = [lake for lake, here in seen if here is Seen.UNCLEAR]
    return _Left(str(row["id"]), name, alias, folder, tagged, own, homes, unclear)


def _alias_orphan(
    context: HandlerContext, ask: Ask, left: _Left, claimed: dict[str, str], trash: Trash
) -> Finding:
    """ALIAS_ORPHAN: the artifact is renamed only to a table that is there; with none, it is
    archived, unless its lake is in the trash, or what stands at its table's place can't be
    read. When two lakes could be its own, ALIAS_ORPHAN_AMBIGUOUS, never repaired."""
    if left.unclear:  # one of these may hold its table
        shown = ", ".join(lake.alias for lake in left.unclear)
        why = f"toft can't read {left.folder} in lake {shown} (its own finding says why)."
        return left.finding(", and its table can't be read", leaves(why))
    if len(left.homes) > 1:
        return _ambiguous(left)
    archive = partial(
        _change, context, "artifacts.set_status", "archived", id=left.aid, status="archived"
    )
    if left.homes:
        return _moved(context, ask, left, left.homes[0], claimed, archive)
    return _without_table(left, trash, archive)


def _ambiguous(left: _Left) -> Finding:
    """Two lakes hold a table of its folder name, and it has no tag to tell which is its."""
    shown = ", ".join(lake.alias for lake in left.homes)
    return left.finding(
        f", and lakes {shown} each hold a table {left.folder}",
        "The doctor can't tell which lake it is of, so it leaves it. Archive it (toft artifacts "
        f"set-status {left.aid} archived): its table's next write registers it under its name.",
        code="ALIAS_ORPHAN_AMBIGUOUS",
    )


def _moved(
    context: HandlerContext,
    ask: Ask,
    left: _Left,
    home: ReadLake,
    claimed: dict[str, str],
    archive: Callable[[], str],
) -> Finding:
    """Its table is there, under its lake's alias of now: the artifact takes that name, unless
    another has it, or one left behind later (`claimed`) takes it."""
    new = f"{home.alias}.{left.folder}"
    why = f": its table is {new}"
    if new in claimed:
        hint = f"{new} goes to {claimed[new]}, left behind later: {REPAIR} archives this one."
        return left.finding(why, hint, archive)
    if refs.artifact_id(ask, refs.TableRef(home.alias, left.folder)) is not None:
        hint = f"{new} has an active artifact already: {REPAIR} archives this one."
        return left.finding(why, hint, archive)
    claimed[new] = left.aid
    rename = partial(
        _change, context, "artifacts.rename", f"renamed to {new}", id=left.aid, name=new
    )
    return left.finding(why, f"{REPAIR} renames it to {new}.", rename)


def _without_table(left: _Left, trash: Trash, archive: Callable[[], str]) -> Finding:
    """No lake it can be of holds its table: it is archived, unless its lake may come back
    from the trash, with the alias."""
    if left.tagged and left.own:  # its lake is there, its table is not
        why = f", and its lake {left.own[0].alias} holds no table {left.folder}"
        return left.finding(why, f"{REPAIR} archives it.", archive)
    if not left.tagged:  # it names no lake: the doctor can't tell where it was
        hint = (
            f"If its lake is in the trash and you will restore it ({manage.TRASH_LIST}), "
            f"restore it first; otherwise {REPAIR} archives it."
        )
        return left.finding(f", and no lake holds a table {left.folder}", hint, archive)
    ids = sorted(left.tagged)
    away = next(filter(None, map(trash.lake, ids)), None)
    if away is not None:
        why = f", and its lake {away.scope} (scope id {away.lake_id}) is in the trash"
        return left.finding(why, leaves(away.why()))
    why = f", and its lake (scope id {', '.join(ids)}) is gone"
    return left.finding(why, f"{GONE_FOR_GOOD} {REPAIR} archives it.", archive)


def _change(context: HandlerContext, operation: str, done: str, **params: Any) -> str:
    """A repair through the artifacts module, as the owner (a failure raises)."""
    context.dispatch(operation, **params)
    return done


def _tagged(row: Mapping[str, Any], prefix: str) -> list[str]:
    """The ids that follow `prefix` in an artifacts.find row's tags (given joined with ", ":
    a tag has no comma): the trash ids of `trash-<id>`, the lake ids of `lake-<id>`. A user's
    tag of that shape with no id after the dash (`trash-later`) is not toft's."""
    tags = str(row["tags"] or "").split(", ")
    ids = (tag.removeprefix(prefix) for tag in tags if tag.startswith(prefix))
    return [i for i in ids if is_id(i)]


def _lakes_of(row: Mapping[str, Any], lakes: Sequence[ReadLake]) -> frozenset[str]:
    """The lake an artifact is of: its `lake-<id>` tag, else its name's alias, if a lake
    has it (none: a run that names a lake leaves it out)."""
    tagged = _tagged(row, refs.LAKE_TAG)
    if tagged:
        return frozenset(tagged)
    alias = str(row["name"]).partition(".")[0]
    return frozenset(lake.lake_id for lake in lakes if lake.alias == alias)

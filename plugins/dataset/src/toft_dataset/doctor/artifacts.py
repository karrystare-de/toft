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
from toft_dataset.doctor.repair import GONE_FOR_GOOD, LEFT, REPAIR, leaves


def in_artifacts(
    context: HandlerContext, ask: Ask, lakes: Sequence[ReadLake], trash: Trash
) -> list[Finding]:
    """The lake_table artifacts, each list read once (`manage.FIND_LIMIT`, newest change
    first; DOCTOR_LIST_CUT when it is cut): archived ones whose trash is gone, or whose table is
    back, active ones named after an alias no lake has."""
    limit = manage.FIND_LIMIT
    found: list[Finding] = []
    listed: dict[str, list[Mapping[str, Any]]] = {}
    for status in ("active", "archived"):
        rows = ask("artifacts.find", type=LAKE_TABLE, status=status, limit=limit)
        listed[status] = rows["artifacts"]
        if len(listed[status]) >= limit:
            found.append(Finding(wording.cut(status, limit), None))
    back: set[str] = set()  # tables that take one of the archived
    for row in listed["archived"]:  # newest first, as a restore would take it
        found += _dropped(context, ask, row, lakes, trash, back)
    claimed: dict[str, str] = {}  # a new name, by the artifact that takes it
    for row in listed["active"]:  # newest first: the newest left behind takes the name
        left = _left_behind(row, lakes)
        if left is not None:
            found.append(_alias_orphan(context, ask, left, claimed))
    return found


def _dropped(
    context: HandlerContext,
    ask: Ask,
    row: Mapping[str, Any],
    lakes: Sequence[ReadLake],
    trash: Trash,
    back: set[str],
) -> list[Finding]:
    """An archived artifact a drop tagged, none of whose drops' trash items is left (two tags:
    its restore could not untag the first). ARTIFACT_STILL_ARCHIVED when its table is there again
    and has no other: a restore was cut short, or could not change it. Else ARTIFACT_TRASH_GONE."""
    tids = _tagged(row, manage.TRASH_TAG)
    if not tids or any(tid in trash for tid in tids):
        return []
    aid, name, of = str(row["id"]), str(row["name"]), _lakes_of(row, lakes)
    folder = name.partition(".")[2]
    homes = [lake for lake in lakes if lake.lake_id in of]
    seen = [lake.look(folder) for lake in homes]
    for lake in (lake for lake, here in zip(homes, seen, strict=True) if here is Seen.TABLE):
        ref = refs.TableRef(lake.alias, folder)
        if ref.name in back or refs.artifact_id(ask, ref) is not None:
            continue
        back.add(ref.name)
        message = f"table {ref.name} is there, but its artifact {aid} is archived"
        hint = f"A restore was cut short. {REPAIR} makes it active again."
        fix = partial(_made_active, context, lake, folder, aid, tids)
        issue = Issue("ARTIFACT_STILL_ARCHIVED", message, hint)
        return [Finding(issue, of, f"{aid} ({name})", fix)]
    message = (
        f"artifact {aid} ({name}) of a dropped table is archived, but its trash item "
        f"{', '.join(tids)} is gone"
    )
    if Seen.UNCLEAR in seen:
        hint = leaves(f"Whether the table is there is not known: {name} can't be read.")
        return [Finding(Issue("ARTIFACT_TRASH_GONE", message, hint), of)]
    gone = [lake for lake, here in zip(homes, seen, strict=True) if here is Seen.NONE]
    why = "The table can't come back" if len(gone) == len(homes) else "Its table has another one"
    hint = f"{why}: {REPAIR} removes the artifact."
    fix = partial(_removed, context, gone, folder, aid)
    return [Finding(Issue("ARTIFACT_TRASH_GONE", message, hint), of, f"{aid} ({name})", fix)]


def _made_active(
    context: HandlerContext, lake: ReadLake, folder: str, aid: str, tids: Sequence[str]
) -> str:
    """As the restore would have, unless the table went again meanwhile."""
    if lake.look_now(folder) is not Seen.TABLE:
        return LEFT
    context.dispatch("artifacts.set_status", id=aid, status="active")
    context.dispatch("artifacts.untag", id=aid, tags=[manage.trash_tag(tid) for tid in tids])
    return "made active"


def _removed(context: HandlerContext, gone: Sequence[ReadLake], folder: str, aid: str) -> str:
    """For good, unless a table is where none was."""
    if any(lake.look_now(folder) is not Seen.NONE for lake in gone):
        return LEFT
    return _change(context, "artifacts.remove", "removed", id=aid)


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
    context: HandlerContext, ask: Ask, left: _Left, claimed: dict[str, str]
) -> Finding:
    """ALIAS_ORPHAN: the artifact is renamed only to a table that is there; with none, it is
    archived, unless what stands at its table's place can't be read. When two lakes could be its
    own, ALIAS_ORPHAN_AMBIGUOUS, never repaired."""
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
    return _without_table(left, archive)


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


def _without_table(left: _Left, archive: Callable[[], str]) -> Finding:
    """No lake it can be of holds its table: it is archived."""
    if left.tagged and left.own:  # its lake is there, its table is not
        why = f", and its lake {left.own[0].alias} holds no table {left.folder}"
        return left.finding(why, f"{REPAIR} archives it.", archive)
    if not left.tagged:  # it names no lake: the doctor can't tell where it was
        hint = (
            f"If its lake is in the trash and you will restore it ({manage.TRASH_LIST}), "
            f"restore it first; otherwise {REPAIR} archives it."
        )
        return left.finding(f", and no lake holds a table {left.folder}", hint, archive)
    why = f", and its lake (scope id {', '.join(sorted(left.tagged))}) is gone"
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

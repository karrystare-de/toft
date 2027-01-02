"""`parcel.take`: what a parcel holds into the level, each thing under its own id, all or nothing.

In this order, and until the last of it nobody finds a thing that is half here:

1. What can be told without changing anything: the parcel can be read, all of it is there, and what
   would become of each thing (each module's `take`, dry). No other tenant is asked whether it has
   one: the owner says where a parcel goes. A tenant sees what personal has, and that stays there.
2. What it brings is written down (`ParcelCatalog.begin_take`), with a digest of each as it comes.
3. Each module takes its own in, in the parcel's order; then they are linked as they were.
4. The take is done: `parcel.undo` takes it back from here on.

What fails, or is stopped, between 2 and 4 is taken back at once (`taken_back`): what nobody had yet
goes for good, what came out of the trash goes back into it. A process that died there left the row
of 2, and the next take, or `parcel.doctor --repair`, does the same by it. One take at a time holds
the level's gate, so a row that says `begun` while nobody does is of a dead one."""

from __future__ import annotations

import threading
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any

from toft.contracts import Issue, Status
from toft.core.errors import ErrorCategory, HandlerError, add_hint, close_names, did_you_mean
from toft.core.ids import new_id
from toft.core.level_copy import disk_full
from toft.core.locks import LockFolder, unlock
from toft.core.personal import PERSONAL, PREFIX, own_part
from toft.core.scoped_paths import ScopedPath
from toft.core.sizes import Progress
from toft.core.tenant import TenantContext
from toft.dispatch import HandlerContext, Outcome, Request
from toft.dispatch.calls import own_temp
from toft.dispatch.carried import Came, Comes, Thing
from toft_parcel.base import ParcelHandler, a_thing, calls, carried, invalid
from toft_parcel.catalog import BEGUN, ParcelCatalog, TakenRow
from toft_parcel.exporting import SPARE, free_at
from toft_parcel.opening import Parcel, from_another_tenant, newer_parts, opened, shown
from toft_parcel.params import TakeParams
from toft_parcel.trashed import stays_in_trash, trashed
from toft_parcel.zipped import Line

LOCKS = ("parcels", "takes")  # the folder of the gate that one take, or undo, holds at a time
IN_PERSONAL = "personal"  # personal has it here already, and a tenant sees that
IN_TRASH = "trash"  # it is in the trash, here or in personal's, and stays there
BRINGS = (Comes.NEW, Comes.BACK)
THE_THINGS = ("what the parcel holds", "TOFT_HOME")
OWNER = "owner"  # who wrote a link that no module did
type Said = dict[str, Any]  # what became of a thing, as the report has it


class Take(ParcelHandler):
    """Take what a parcel holds into the level: all of it, or nothing when something is wrong.

    Each thing keeps its id, so the same parcel twice does nothing the second time. What is here
    already stays as it is here. A name that is taken here refuses it all, until --names gives
    another one. --dry-run says what would become of each: it reads what each says of itself, and
    not its files, so one that is damaged is found as it is taken in. toft parcel undo RUN_ID puts
    what it brought into the trash."""

    name = "parcel.take"
    params_cls = TakeParams
    safety_tier = "S1"
    full_help = True
    history_keys = ("sealed", "from", "count", "new", "back", "here", "other", "trash", "dry_run")
    tables = {
        "things": {
            "type": str, "id": str, "name": str, "kind": str, "bytes": int, "size": str,
            "personal": bool, "comes": str,
        }
    }  # fmt: skip

    def on_handle(self, request: Request[TakeParams]) -> Outcome:
        p, self._stopped = request.params, threading.Event()
        with self.context.waits_for(self._stopped.set), opened(p.file, p.password) as parcel:
            newer = newer_parts(parcel.head, self.carried)
            if newer is not None:
                raise newer
            parcel.reader.links()  # first: with them its list is read, and all that its head names
            names = self._names(parcel.head.things, p.names)
            if p.dry_run:
                said, digests, warnings = self._look(parcel, names)
                links = self._coming(parcel, said)
                return self._outcome(parcel, said, digests, warnings, p, links=links)
            with one_at_a_time(self.context.tenant):
                left = settle(self.context)
                said, digests, warnings = self._look(parcel, names)
                warnings = (*left, *warnings)
                if any(one["comes"] == Comes.TAKEN for one in said):
                    return self._outcome(parcel, said, digests, warnings, p, links=0)
                links = self._taken(request, parcel, names, said, digests)
                undo = request.run_id if any(one["comes"] in BRINGS for one in said) else None
                return self._outcome(parcel, said, digests, warnings, p, links=links, undo=undo)

    # -- 1: what would become of each ----------------------------------------------------------

    def _look(
        self, parcel: Parcel, names: Mapping[str, str]
    ) -> tuple[list[Said], dict[str, str], tuple[Issue, ...]]:
        """What would become of each thing, in the parcel's order, and each one's digest."""
        lines = parcel.head.things
        in_personal, warnings = self._in_personal(lines)
        coming = [line for line in lines if line.id not in in_personal]
        comes: dict[str, Said] = {}
        for operation, some in calls(coming, self._takes):
            given = self._given(parcel, some, {})
            comes |= self._ask(operation, given, parcel, some, names, dry_run=True)
        trash, more = self._in_trash(lines, comes)
        warnings += more
        said, had = [], set[tuple[str, str]]()
        for line in lines:
            its = comes.get(line.id)
            one = shown(line)
            if its is None:
                said.append(one | {"name": f"{PREFIX}{line.name}", "comes": IN_PERSONAL})
                continue
            one |= {"name": its["name"], "comes": its["comes"]}
            called = (line.type, its["name"].casefold())
            if its["comes"] in BRINGS and called in had:  # two that came from two levels
                one["comes"] = Comes.TAKEN.value
            had.add(called)
            said.append(one)
        for one in said:
            if one["id"] in trash:
                one["comes"] = IN_TRASH
        if any(_not_used(one, names) for one in said):
            warnings += (NAME_NOT_USED,)
        return said, {id_: one["digest"] for id_, one in comes.items()}, warnings

    def _takes(self, line: Line) -> str:
        return self.carried[line.type].take

    def _in_trash(
        self, lines: Sequence[Line], comes: Mapping[str, Said]
    ) -> tuple[set[str], tuple[Issue, ...]]:
        """The ids of what is in the trash and doesn't come out of it: of the level's own, one that
        isn't the same or is there for too long; of personal's, each. And what that warns of."""
        others = [line for line in lines if _is_other(comes.get(line.id))]
        personals = [line for line in lines if line.id not in comes]
        own, unread = trashed(self.context, others, personal=False)
        theirs, unread_too = trashed(self.context, personals, personal=True)
        found = own | theirs
        said = (stays_in_trash(found.values()),) if found else ()
        return {*found}, (*unread, *unread_too, *said)

    def _in_personal(self, lines: Sequence[Line]) -> tuple[set[str], tuple[Issue, ...]]:
        """The ids of what personal has here and this level has not, for a tenant, which reads it;
        and a warning when it can't be read."""
        if self.context.tenant.name == PERSONAL:
            return set(), ()
        refs = [f"{PREFIX}{line.id}" for line in lines]
        done = self.context.read("artifacts.carried", ids=refs)
        found = {own_part(ref) for ref in done.report["artifacts"]}
        own = self.context.read("artifacts.carried", ids=sorted(found)).report["artifacts"]
        return found - own.keys(), done.warnings

    def _ask(
        self,
        operation: str,
        given: Iterator[Thing[Came]],
        parcel: Parcel,
        some: Sequence[Line],
        names: Mapping[str, str],
        *,
        dry_run: bool,
    ) -> dict[str, Said]:
        """What a module says of its things, by their ids."""
        done = self.context.dispatch(
            operation,
            value=given,
            names={line.id: names[line.id] for line in some if line.id in names},
            for_someone=parcel.head.for_someone,
            dry_run=dry_run,
        )
        return {one["id"]: one for one in done.report["things"]}

    def _given(
        self, parcel: Parcel, lines: Sequence[Line], files: Mapping[str, Mapping[str, Came]]
    ) -> Iterator[Thing[Came]]:
        """Each thing as its module is given it. Here a Cancel is heard."""
        for line in lines:
            self._go_on()
            document = parcel.reader.document(line)
            yield Thing(line.type, line.id, line.name, document, files.get(line.id, {}))

    def _names(self, lines: Sequence[Line], given: Mapping[str, str]) -> dict[str, str]:
        """The names that were given, by the id of the thing each is for. A thing is named by its
        id, or by the name that it has in the parcel."""
        ids, by_name = {line.id for line in lines}, dict[str, list[str]]()
        for line in lines:
            by_name.setdefault(line.name, []).append(line.id)
        found = {}
        for key, name in given.items():
            its = [key.upper()] if key.upper() in ids else by_name.get(key, [])
            if len(its) != 1:
                for one in close_names(key, by_name):  # a title is the owner's, and not kept
                    self.context.mark_secret(one)
                raise _no_such_thing(several=bool(its), near=did_you_mean(key, by_name))
            found[its[0]] = name
        return found

    def _go_on(self) -> None:
        if self._stopped.is_set():
            raise KeyboardInterrupt

    # -- 2 to 4: taking them -------------------------------------------------------------------

    def _taken(
        self,
        request: Request,
        parcel: Parcel,
        names: Mapping[str, str],
        said: Sequence[Said],
        digests: Mapping[str, str],
    ) -> int:
        """Take in what is new, and bring back what is in the trash; how many links came."""
        comes = {one["id"]: one["comes"] for one in said if one["comes"] in BRINGS}
        lines = [line for line in parcel.head.things if line.id in comes]
        if not lines:
            return 0
        rows = [
            TakenRow(type=line.type, id=line.id, comes=comes[line.id], digest=digests[line.id])
            for line in lines
        ]
        sizes = (parcel.reader.files(line).values() for line in lines)
        bytes_ = sum(sum(some) for some in sizes)
        with own_temp(self.context, request, purpose="parcel") as temp:
            if free_at(temp.folder) < bytes_ + SPARE:
                raise disk_full(*THE_THINGS)
            self._progress = Progress(bytes_, verbs=("taking in", "took in"))
            with ParcelCatalog.for_tenant(self.context.tenant) as catalog:
                catalog.begin_take(request.run_id, parcel.head.parcel, rows)
            try:
                for operation, some in calls(lines, self._takes):
                    given = self._copied(parcel, some, temp.folder)
                    self._ask(operation, given, parcel, some, names, dry_run=False)
                self._go_on()
                links = self._linked(parcel, new_ones(said))
                with ParcelCatalog.for_tenant(self.context.tenant) as catalog:
                    catalog.end_take(request.run_id)
            except BaseException as exc:
                self._undone(request.run_id, exc)
                raise
        self._progress.finish()
        return links

    def _coming(self, parcel: Parcel, said: Sequence[Said]) -> int:
        """How many links would come, as `artifacts.take_links` makes them: each that has an end
        which is new here, and whose other end this level finds, as long as all of it can."""
        if any(one["comes"] == Comes.TAKEN for one in said):
            return 0
        came, links, count = {*new_ones(said)}, parcel.reader.links(), 0
        ends = {str(link.get(end)) for link in links for end in ("source", "target")}
        ends |= {own_part(end) for end in ends}
        found = self.context.read("artifacts.carried", ids=sorted(ends - came)).report["artifacts"]
        here = came | found.keys()
        for link in links:
            source, target = own_part(str(link.get("source"))), str(link.get("target"))
            loses = link.get("type") == "supersedes"  # its target does, which no other one may
            new = own_part(target) in came or (source in came and not loses)
            count += new and source in here and (target in here or own_part(target) in here)
        return count

    def _linked(self, parcel: Parcel, came: list[str]) -> int:
        """Link what is new here (`came`) as it was; how many of the parcel's links came with it.
        Those of a text are there already, made by its module as it took the thing in, and what came
        out of the trash has its own still."""
        links = parcel.reader.links()
        done = self.context.dispatch("artifacts.take_links", links=links, came=came)
        return len(links) - int(done.report["left_out"])

    def _undone(self, run_id: str, why: BaseException) -> None:
        """Take back what came, as the take failed (`why`) or was stopped."""
        try:
            if (left := taken_back(self.context, run_id)) is not None:
                raise left
        except HandlerError as error:
            add_hint(
                why,
                f"A part of it is still here ({error.code}): toft parcel doctor --repair takes it "
                "away.",
            )
        else:
            add_hint(why, "Nothing of the parcel stayed here.")

    def _copied(
        self, parcel: Parcel, lines: Sequence[Line], temp: ScopedPath
    ) -> Iterator[Thing[Came]]:
        """Each thing with its files, which lie in the temp scope until its module has them: those
        of one thing at a time, so that no more than that lies there twice."""
        for line in lines:
            files, paths = {}, list[ScopedPath]()
            for name in parcel.reader.files(line):
                path = temp / new_id()
                paths.append(path)
                with path.open("wb") as out:
                    found = parcel.reader.copy(line, name, out, self._wrote)
                files[name] = Came(path, found.bytes, found.sha256)
            yield from self._given(parcel, [line], {line.id: files})
            for path in paths:
                path.unlink(missing_ok=True)

    def _wrote(self, count: int) -> None:
        self._go_on()
        self._progress.add(count)

    # -- what it says --------------------------------------------------------------------------

    def _outcome(
        self,
        parcel: Parcel,
        said: list[Said],
        digests: Mapping[str, str],
        warnings: tuple[Issue, ...],
        p: TakeParams,
        *,
        links: int,
        undo: str | None = None,
    ) -> Outcome:
        many = Counter(str(one["comes"]) for one in said)
        report = {
            **parcel.said(),
            "things": said,
            "count": len(said),
            **{str(one): many[str(one)] for one in (*Comes, IN_PERSONAL, IN_TRASH)},
            "links": links,
            "dry_run": p.dry_run,
            "undo": undo,
        }
        made_in = from_another_tenant(self.context, parcel, undo=undo)
        warnings = (*parcel.warnings, *made_in, *warnings)
        if many[Comes.OTHER]:
            warnings += (differs(many[Comes.OTHER]),)
        taken = next((one for one in said if one["comes"] == Comes.TAKEN), None)
        if taken is not None:
            error = names_taken(many[Comes.TAKEN], taken)
            if not p.dry_run:
                return Outcome(Status.FAILED, report, errors=(error,), warnings=warnings)
            warnings += (error,)
        if called_otherwise(parcel, said, in_personal=self.context.tenant.name == PERSONAL):
            warnings += (NAMES_IN_TEXTS,)
        brought = tuple(one["id"] for one in said if one["comes"] in BRINGS and not p.dry_run)
        return Outcome(report=report, warnings=warnings, artifacts=brought)


def new_ones(said: Sequence[Said]) -> list[str]:
    """The ids of what was not here before, in the trash neither: nothing else gets a link, or is
    changed by one."""
    return [one["id"] for one in said if one["comes"] == Comes.NEW]


# -- what take, undo and doctor share ----------------------------------------------------------


@contextmanager
def one_at_a_time(tenant: TenantContext) -> Iterator[None]:
    """Hold the level's gate. PARCEL_BUSY while another take, or undo, does."""
    gate = LockFolder.of(tenant, *LOCKS).take_gate()
    if gate is None:
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "PARCEL_BUSY",
            "another parcel is being taken in here, or taken back",
            "Wait until that is done, then run this again. Which run it is: toft runs list "
            "--status running",
        )
    try:
        yield
    finally:
        unlock(gate)


def settle(context: HandlerContext) -> tuple[Issue, ...]:
    """Take back what a take brought whose process died; what it warns of when a part of that stays.
    Its caller holds the gate."""
    lefts = [taken_back(context, run_id) for run_id in begun(context.tenant)]
    return tuple(Issue.from_error(left) for left in lefts if left is not None)


def begun(tenant: TenantContext) -> list[str]:
    """The takes that never ended, by their runs."""
    catalog = ParcelCatalog.existing(tenant)
    if catalog is None:
        return []
    with catalog:
        return [one.run_id for one in catalog.takes(BEGUN)]


def taken_back(context: HandlerContext, run_id: str) -> HandlerError | None:
    """Take back a take that never ended, the last thing first: for good what is as it came, into
    the trash what came out of it, or was changed since. What `back` says of the rest."""
    with ParcelCatalog.for_tenant(context.tenant) as catalog:
        rows = catalog.taken(run_id)
    return back(context, run_id, rows, as_came=True)


def back(
    context: HandlerContext, run_id: str, rows: Sequence[TakenRow], *, as_came: bool
) -> HandlerError | None:
    """Ask each module to take back its own of `rows`, and forget the take. `as_came`: it never
    ended. What no module here knows any more stays, and stays written down, for the day on which
    its plugin is here again: then PARCEL_TYPE_NOT_HERE, once all the rest is back."""
    how = carried(context)
    by_operation: dict[str, list[TakenRow]] = {}
    for row in reversed(rows):
        if row.type in how:
            by_operation.setdefault(how[row.type].back, []).append(row)
    for operation, some in by_operation.items():
        digests = {row.id: row.digest for row in some if as_came and row.comes == Comes.NEW}
        context.dispatch(operation, ids=[row.id for row in some], as_came=digests)
    with ParcelCatalog.for_tenant(context.tenant) as catalog:
        catalog.forget_take(run_id, but={row.type for row in rows if row.type not in how})
    return not_here(context, run_id, rows, as_came=as_came)


def not_here(
    context: HandlerContext, run_id: str, rows: Sequence[TakenRow], *, as_came: bool
) -> HandlerError | None:
    """PARCEL_TYPE_NOT_HERE when there is something of `rows` that no module here can take back."""
    how = carried(context)
    left = [row for row in rows if row.type not in how]
    if not left:
        return None
    again = "toft parcel doctor --repair" if as_came else f"toft parcel undo {run_id}"
    first = a_thing(left[0].type)
    what = first if len(left) == 1 else f"{len(left)} things ({first}, for one)"
    return HandlerError(
        ErrorCategory.UNSUPPORTED,
        "PARCEL_TYPE_NOT_HERE",
        f"the parcel brought {what} that no plugin here knows any more: that stays, and the rest "
        "goes back",
        f"Once the plugin that it is of is installed again: {again}",
    )


# -- names -------------------------------------------------------------------------------------


def called_otherwise(parcel: Parcel, said: Sequence[Said], *, in_personal: bool) -> bool:
    """Whether a text that came names something otherwise than that is called here: a link of a
    module's own says that a text of its source names its target. One that was renamed here is found
    by its old name too. `in_personal`: the level is personal itself, where `personal:` names its
    own."""
    were = {line.id: line for line in parcel.head.things}

    def in_texts(line: Line) -> str:
        return f"{PREFIX}{line.name}" if line.personal and not in_personal else line.name

    came = {one["id"] for one in said if one["comes"] in BRINGS}
    others = {
        one["id"]
        for one in said
        if one["comes"] in (*BRINGS, IN_PERSONAL)
        and one["name"].casefold() != in_texts(were[one["id"]]).casefold()
    }
    return bool(others) and any(
        own_part(str(link.get("source"))) in came
        and own_part(str(link.get("target"))) in others
        and link.get("written_by") != OWNER
        for link in parcel.reader.links()
    )


def _is_other(said: Said | None) -> bool:
    return said is not None and said["comes"] == Comes.OTHER


def _not_used(one: Said, names: Mapping[str, str]) -> bool:
    """Whether `names` calls it otherwise than it is called, and it is not taken in."""
    given = names.get(one["id"])
    stays = one["comes"] not in (*BRINGS, Comes.TAKEN)
    return stays and given is not None and given.strip() != own_part(one["name"])


# -- what it warns of, and refuses -------------------------------------------------------------

NAME_NOT_USED = Issue(
    "PARCEL_NAME_NOT_USED",
    "`names` gives another name to something that is there already (here, in the trash or in "
    "personal), and a take renames only what it brings",
    "Leave it out. The report says where that thing is and what it is called there; to rename it, "
    "do that there.",
)

NAMES_IN_TEXTS = Issue(
    "NAMES_IN_TEXTS",
    "a text that came names something as it was called where the parcel was made, and here that is "
    "called otherwise",
    "Open what came in the console, where a link that leads nowhere is marked, and write into it "
    "what the report calls the thing. `personal:` is a part of that name, for one of personal's.",
)


def _no_such_thing(*, several: bool, near: str) -> HandlerError:
    what = "several things in the parcel have" if several else "nothing in the parcel has"
    return invalid(
        f"`names` gives another name to something, and {what} the name that it gives first",
        f"{'' if several else near} Each is ID=NEW NAME, or the name it has in the parcel and the "
        "new one; toft parcel look FILE shows both.".lstrip(),
    )


def differs(many: int) -> Issue:
    what = "one thing is" if many == 1 else f"{many} things are"
    return Issue(
        "PARCEL_THING_DIFFERS",
        f"{what} here already, and not as the parcel has it: what is here stayed as it is",
        "The report has `other` for each. To look at the parcel's one, take it in on another "
        "computer, or in a new TOFT_HOME.",
        ErrorCategory.CONFLICT,
    )


def names_taken(many: int, first: Said) -> Issue:
    what = "a thing of the parcel has a name that" if many == 1 else (
        f"{many} things of the parcel have a name that"
    )  # fmt: skip
    return Issue(
        "PARCEL_NAME_TAKEN",
        f"{what} another one has here, so nothing was taken in",
        f'Give each that is `taken` in the report another one: --names {first["id"]}="NEW NAME", '
        "once for each.",
        ErrorCategory.CONFLICT,
    )


HANDLERS = (Take,)

"""What a ticket allows inside a runtime, and what main's own plan allows a call it runs
itself (`Handler.planned_in_main`, `Grants.from_plan`).

A Dispatcher asks one object what it allows: `IN_MAIN` in main, where every registered
operation runs as asked, or a ticket's `Grants` in a runtime (worker mode). `Grants` answers
one question: may module `caller` run `operation` with these params, and how? A runtime
operation listed in the ticket's `children` runs in the runtime, and so does a main operation
marked `child_in_runtime` (dataset's lake reads and writes, ADR 0004); a main-side read listed in
`answers` gets the stored report; a main-side write listed in `deferred` becomes an effect
main applies after the call. Anything else is NOT_GRANTED. Matching is exact on
`Call.key()`, but a child whose own plan was refused is answered with that refusal
(`Ticket.refused`). The exceptions: a deferred `storage.write_file` may be granted for a folder
(`path_under`), and params a defer allocated (`allocate=`) are main's: they take the
allocated ids, whatever the runtime passes.

Deferred grants are single use: each allows one effect, and a folder grant one per file.
Two identical defers in a plan are two grants, so they allow two identical writes. `use`
takes a grant; `find` and `match` only look. `use` holds a lock from its look to its mark,
so two threads (a plugin dispatching from threads in a runtime) never take one grant twice.
The ticket's own call runs once (`take_ticket_call`).

Answers can hold secrets: no `repr` here shows params or reports.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any, Literal, Protocol

from toft.contracts import Answer, Call, DeferredGrant, Effect, Issue, Ticket
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.params import Params
from toft.core.paths import is_within, resolved, same_name_key, same_path
from toft.core.scoped_paths import OutsidePlacement, relative_parts
from toft.dispatch.downloads import is_part_name
from toft.dispatch.files import path_in_folder
from toft.dispatch.handler import Handler, Planned
from toft.dispatch.planner import FOLDER_WRITE, Plan, call_of
from toft.dispatch.scrubbing import is_scrubbed

GrantKind = Literal["child", "answer", "deferred"]
# the params a folder grant matches by its own rule (the file, its source), or not at all
# (`source_name`, where the file came from, which only the call's `files` rows show)
_LOOSE = ("path", "from_file", "staged", "source_name")


def runs_here(handler: type[Handler]) -> bool:
    """Whether a runtime runs `handler` itself, as a planned child: a runtime operation, or a
    main one marked `child_in_runtime`. Any other main operation is a stand-in there, but for
    the ticket's own call (`runs_as_job`)."""
    return handler.runs_in == "runtime" or handler.child_in_runtime


def runs_as_job(handler: type[Handler]) -> bool:
    """Whether a ticket's own call may be one of `handler`: a runtime operation, or one of main's
    whose plan may say that a call of it is a job."""
    return handler.runs_in == "runtime" or handler.may_be_job


def not_granted(module: str, operation: str) -> HandlerError:
    """The refusal of a call the ticket does not allow; says which plan() must declare it."""
    return HandlerError(
        ErrorCategory.PERMISSION,
        "NOT_GRANTED",
        f"{operation} is not allowed in this call",
        f"`{operation}` was not planned for this call: declare it in `{module}`'s plan() "
        "(planner.ask for a read, planner.child for one it runs itself, planner.defer for "
        "a write). If it is declared, params must match the planned call; a param left out "
        "matches its default.",
    )


def already_used(module: str, operation: str) -> HandlerError:
    """The refusal of a second write through a deferred grant that allowed one."""
    return HandlerError(
        ErrorCategory.PERMISSION,
        "NOT_GRANTED",
        f"{operation} with these params was already deferred once in this call",
        f"Each deferred grant allows one write (a folder grant one per file), and this one "
        f"was already used. Plan one defer per write in `{module}`'s plan(): call "
        f"planner.defer({operation!r}, ...) once for each write the call makes.",
    )


def file_key(path: Any, folder: str) -> str | None:
    """The key of the file `path` names strictly inside `folder`, or None when it names none.
    Both are read by storage's own rule (`relative_parts`: `/` or `\\` between names, `.`
    dropped, no root, drive or `..`, and every name one Windows keeps as it is, so `a.csv.`,
    `CON` or a NUL byte is no file), then each name keyed as `same_name_key` says: two
    spellings of one file have one key."""
    try:
        names, inside = relative_parts(path), relative_parts(folder)
    except HandlerError:  # not text, outside a scope, or a name storage refuses
        return None
    keys = [same_name_key(n) for n in names]
    if len(keys) <= len(inside) or keys[: len(inside)] != [same_name_key(n) for n in inside]:
        return None
    return "/".join(keys)


@dataclass(frozen=True)
class TicketCall:
    """The one top-level call a runtime runs: its ticket's run id, operation, the caller main
    had, and the calls main planned that it may make itself."""

    run_id: str
    operation: str
    caller: str | None
    children: tuple[Call, ...] = field(default=(), repr=False)


class CallRules(Protocol):
    """What a Dispatcher asks of the place it runs in (`IN_MAIN`, or a ticket's `Grants`)."""

    @property
    def in_runtime(self) -> bool:
        """Runtime operations run right here, not through an executor."""
        ...

    @property
    def ticket_call(self) -> TicketCall | None:
        """The one top-level call allowed, when only one is."""
        ...

    @property
    def planned(self) -> Planned | None:
        """How main planned the call every request here belongs to; None in main."""
        ...

    @property
    def outside(self) -> Mapping[str, OutsidePlacement] | None:
        """What main found binding each outside path it planned, by the text given, for a
        runtime to bind it from; None in main, which binds one against TOFT_HOME."""
        ...

    def take_ticket_call(self, handler: type[Handler]) -> None: ...

    def allow(
        self, handler: type[Handler], caller: str, operation: str, params: Params | None
    ) -> None:
        """Refuse a child call (NOT_GRANTED); `params` None: by its name only."""
        ...

    def unknown(self, caller: str | None, operation: str) -> HandlerError | None:
        """The refusal of an operation with no handler, when it is not UNKNOWN_OPERATION."""
        ...


class _InMain:
    """Main's rules: every registered operation runs as asked, a runtime one through the
    executor, and an unknown one is UNKNOWN_OPERATION."""

    in_runtime = False
    ticket_call: TicketCall | None = None
    planned: Planned | None = None
    outside: Mapping[str, OutsidePlacement] | None = None

    def take_ticket_call(self, handler: type[Handler]) -> None:
        pass  # main has no ticket: never asked, since ticket_call is None

    def allow(
        self, handler: type[Handler], caller: str, operation: str, params: Params | None
    ) -> None:
        pass

    def unknown(self, caller: str | None, operation: str) -> HandlerError | None:
        return None


IN_MAIN: CallRules = _InMain()


@dataclass(frozen=True)
class _Slot:
    grant: DeferredGrant
    mark: tuple[int, str]  # (the grant's place in the ticket, the file of a folder grant)


@dataclass(frozen=True, repr=False)
class Grants:
    operation: str  # the ticket's own operation: the only top-level call
    run_id: str
    temp: str  # the call's temp scope; a folder grant may write files staged there
    caller: str | None = None  # who called the operation in main: the top-level call's caller
    planned: Planned | None = None  # the ticket's run id and planned_at: every request's
    children: Mapping[str, Call] = field(default_factory=dict)
    refused: Mapping[str, Issue] = field(default_factory=dict)  # those its plan refused, and why
    answers: Mapping[str, Answer] = field(default_factory=dict)
    deferred: tuple[DeferredGrant, ...] = ()  # in plan order: exact and `path_under` grants
    named: frozenset[tuple[str, str]] = frozenset()  # (module, operation) of every grant
    # the outside paths main bound, by the text given: a runtime binds only these
    outside: Mapping[str, OutsidePlacement] = field(default_factory=dict)
    _used: set[tuple[int, str]] = field(default_factory=set, init=False, compare=False)
    _ticket_taken: list[str] = field(default_factory=list, init=False, compare=False)
    _taking: threading.Lock = field(default_factory=threading.Lock, init=False, compare=False)
    in_runtime = True  # CallRules: runtime operations run right here

    @classmethod
    def from_ticket(cls, ticket: Ticket) -> Grants:
        refused = {r.call.key(): r.error for r in ticket.refused}
        return cls._of(ticket, ticket.operation, ticket.caller, ticket.temp, refused)

    @classmethod
    def from_plan(cls, plan: Plan, operation: str, caller: str | None, temp: str) -> Grants:
        """What `plan`, main's own of a call it runs itself, allows its handler, which works in
        the folder `temp`. A child the plan refused is refused as main plans it again."""
        return cls._of(plan, operation, caller, temp, {})

    @classmethod
    def _of(
        cls,
        made: Ticket | Plan,
        operation: str,
        caller: str | None,
        temp: str,
        refused: Mapping[str, Issue],
    ) -> Grants:
        calls = [
            *made.children,
            *(a.call for a in made.answers),
            *(d.call for d in made.deferred),
        ]
        return cls(
            operation=operation,
            run_id=made.run_id,
            temp=temp,
            caller=caller,
            planned=Planned(made.run_id, made.planned_at, temp),
            children={c.key(): c for c in made.children},
            refused=refused,
            answers={a.call.key(): a for a in made.answers},
            deferred=tuple(made.deferred),
            named=frozenset((c.module, c.operation) for c in calls),
            outside={o.given: o.placement() for o in made.outside},
        )

    def __repr__(self) -> str:  # answers can hold secrets: counts only
        return (
            f"Grants(operation={self.operation!r}, children={len(self.children)}, "
            f"answers={len(self.answers)}, deferred={len(self.deferred)})"
        )

    @property
    def module(self) -> str:
        """The module of the ticket's own operation."""
        return self.operation.split(".")[0]

    @property
    def ticket_call(self) -> TicketCall:
        return TicketCall(self.run_id, self.operation, self.caller, tuple(self.children.values()))

    def unknown(self, caller: str | None, operation: str) -> HandlerError:
        """A runtime has only what the ticket needs: an operation with no handler is
        NOT_GRANTED too, never UNKNOWN_OPERATION."""
        return not_granted(caller or self.module, operation)

    def allow(
        self, handler: type[Handler], caller: str, operation: str, params: Params | None
    ) -> None:
        """Refuse a child call the ticket does not allow (NOT_GRANTED): a handler that runs
        here (a runtime operation, or a main one marked `child_in_runtime`) only as a granted
        `child`, and a main-side stand-in only as a granted answer or deferred write. A child
        that main's plan of it refused is refused as it was there. Without params (before they are
        parsed), by its name only."""
        if params is None:
            if not self.plans_operation(caller, operation):
                raise not_granted(caller, operation)
            return
        call = call_of(caller, operation, params)
        if (self.match(call) == "child") != runs_here(handler):
            raise not_granted(caller, operation)
        if (error := self.refused.get(call.key())) is not None:
            raise error.to_error()

    def take_ticket_call(self, handler: type[Handler]) -> None:
        """Allow the one top-level call a runtime runs: the ticket's own operation, one of a
        runtime's or one that `may_be_job`, once. Anything else is NOT_GRANTED, a second run of it
        too: a ticket is single use."""
        operation = handler.name
        if operation != self.operation or not runs_as_job(handler):
            raise not_granted(self.module, operation)
        with self._taking:
            if self._ticket_taken:
                raise HandlerError(
                    ErrorCategory.PERMISSION,
                    "NOT_GRANTED",
                    f"{operation} already ran with this ticket, which runs once",
                    "A ticket is single use: plan the call again in main for a new one.",
                )
            self._ticket_taken.append(operation)

    def plans_operation(self, caller: str, operation: str) -> bool:
        """Whether any grant is for `operation` called by `caller` (before params count)."""
        return (caller, operation) in self.named

    def match(self, call: Call) -> GrantKind:
        """How `call` (as `call_of` gives it) may run; raises NOT_GRANTED."""
        return self.find(call)[0]

    def find(self, call: Call) -> tuple[GrantKind, Call | Answer | DeferredGrant]:
        """The grant that allows `call`, with its kind; raises NOT_GRANTED, also for a
        deferred grant already used. Takes nothing: `use` does."""
        key = call.key()
        if key in self.children:
            return "child", self.children[key]
        if key in self.answers:
            return "answer", self.answers[key]
        return "deferred", self._free(call).grant

    def use(self, call: Call) -> DeferredGrant:
        """Take the deferred grant that allows this write, so it allows no second one. The
        effect is `{**call.params, **grant.ids}`: allocated params take main's ids. Raises
        NOT_GRANTED."""
        return self.take(call)[1]

    def take(self, call: Call) -> tuple[int, DeferredGrant]:
        """`use`, with the grant's place in the ticket (`Effect.grant`)."""
        with self._taking:  # from the look to the mark: no other thread takes it between
            slot = self._free(call)
            self._used.add(slot.mark)
        return slot.mark[0], slot.grant

    def as_planned(self, effect: Effect) -> Call:
        """The call `effect` asks for, with each param that is what main planned of its grant, but
        scrubbed, as it was planned: a runtime scrubs all it sends, and a table `sales.a` holds the
        letters of a value `sales`. Any other param stays as it was sent, for `use` to match: what
        the plan never said is refused, and of a folder grant's file the runtime left main's own
        words as they are (`own_words`)."""
        call, place = effect.call, effect.grant
        if place is None or not 0 <= place < len(self.deferred):
            return call
        grant = self.deferred[place]
        if (grant.call.module, grant.call.operation) != (call.module, call.operation):
            return call
        own = () if grant.path_under is None else _LOOSE
        planned = {
            name: value
            for name, value in grant.call.params.items()
            if name not in own and name in call.params and is_scrubbed(call.params[name], value)
        }
        return Call(call.module, call.operation, {**call.params, **planned})

    def own_words(self, effect: Effect) -> dict[str, str]:
        """With what the `path` and `staged` of a folder grant's write begin that is main's own
        word, not the job's: the whole path of a file the plan named (`DeferredGrant.files`),
        letter for letter, or the folder it granted; the call's temp folder, and in it the name
        `downloads.Delivery` gives a file. Main wrote them in the ticket, so a runtime sends them
        back as they are: two names of a call may differ in a value alone (`a-1.csv`, `a-2.csv`),
        and are one text without it."""
        place, params = effect.grant, effect.call.params
        if place is None or not 0 <= place < len(self.deferred):
            return {}
        grant = self.deferred[place]
        if grant.path_under is None:
            return {}
        own = {}
        if isinstance(path := params.get("path"), str):
            folder = path_in_folder(grant.path_under, "")
            own["path"] = path if path in self._files else _begins(path, folder)
        if isinstance(staged := params.get("staged"), str):
            top = next((top for top in self._temps if staged.startswith(top)), "")
            toft_s = bool(top) and is_part_name(staged[len(top) :], self.run_id)
            own["staged"] = staged if toft_s else top
        return own

    @cached_property
    def _files(self) -> frozenset[str]:
        """The files main named, a call's thousands at once. Of every grant: two of one folder
        allow the same write, which takes the first that is free."""
        return frozenset(file for grant in self.deferred for file in grant.files)

    @cached_property
    def _temps(self) -> tuple[str, ...]:
        """How a path in the call's temp folder begins, as the system writes it (`Delivery` sends
        that) and as the ticket does."""
        if not self.temp:
            return ()
        try:
            folders = (resolved(self.temp), Path(self.temp))
        except (OSError, ValueError, RuntimeError):  # it is gone, no path can say it, a loop
            folders = (Path(self.temp),)
        return tuple(str(folder) + os.sep for folder in folders)

    def _free(self, call: Call) -> _Slot:
        slots = self._slots(call)
        for slot in slots:
            if slot.mark not in self._used:
                return slot
        for slot in slots:  # a second file of this call with the name of one it wrote
            if slot.grant.path_under is not None:
                return self._again(slot, call)
        if slots:
            raise already_used(call.module, call.operation)
        raise not_granted(call.module, call.operation)

    @staticmethod
    def _again(slot: _Slot, call: Call) -> _Slot:
        """A folder grant's file written a second time in one call (a fixed `to_name` for two
        sources, or names that differ only in case where the system ignores it): the planned
        `if_exists` rules, as it would for a file already there. `overwrite` and `skip` let
        storage apply it in order (the later file wins, or the first is kept); `fail`
        refuses it here, FILE_EXISTS."""
        if slot.grant.call.params.get("if_exists") in ("overwrite", "skip"):
            return slot
        raise HandlerError(
            ErrorCategory.CONFLICT,
            "FILE_EXISTS",
            f"{call.operation}: this call already wrote a file named {call.params.get('path')!r}"
            " in its folder (names that differ only in case count as one on Windows and macOS)",
            "Give each file its own name, with a to_name template that keeps the source's "
            "name (to_name='{stem}_out{ext}'), or say what the second file does: "
            "if_exists='overwrite' (the later file wins) or if_exists='skip' (the first is "
            "kept).",
        )

    def _slots(self, call: Call) -> list[_Slot]:
        """Every deferred grant that allows the write, used or not, in plan order."""
        slots = []
        for place, grant in enumerate(self.deferred):
            filled = Call(call.module, call.operation, {**call.params, **grant.ids})
            if grant.path_under is None:  # allocated params are main's
                if filled.key() == grant.call.key():
                    slots.append(_Slot(grant, (place, "")))
            elif (file := self._in_folder(grant, filled)) is not None:
                slots.append(_Slot(grant, (place, file)))
        return slots

    def _in_folder(self, grant: DeferredGrant, call: Call) -> str | None:
        """The key of the file `call` writes inside the grant's folder (`file_key`), or None
        when the grant does not allow it."""
        planned, params = grant.call, call.params
        if (call.module, call.operation) != (planned.module, planned.operation):
            return None
        if call.operation != FOLDER_WRITE:
            return None
        rest = Call(
            call.module, call.operation, {k: v for k, v in params.items() if k not in _LOOSE}
        )
        if rest.key() != Call(call.module, call.operation, _fixed(planned)).key():
            return None
        sources = [params[k] for k in ("from_file", "staged") if params.get(k) is not None]
        if not all(self._staged(source) for source in sources):
            return None
        return file_key(params.get("path"), grant.path_under or "")

    def staged_size(self, call: Call) -> int:
        """How many bytes the file has that `call` moves out of the call's temp folder; 0 when it
        names none there, which is refused later."""
        source = call.params.get("staged")
        if not isinstance(source, str) or ".." in Path(source).parts:
            return 0
        if not any(source.startswith(top) for top in self._temps):
            return 0
        try:
            return os.lstat(source).st_size
        except (OSError, ValueError):
            return 0

    def _staged(self, source: Any) -> bool:
        """`source` is a file inside this call's temp scope (links resolved)."""
        if not isinstance(source, str) or not self.temp or not Path(source).is_absolute():
            return False
        try:
            root, staged = resolved(self.temp), resolved(source)
        except (OSError, ValueError, RuntimeError):  # no file's name (a NUL byte), a loop of links
            return False
        return is_within(staged, root) and not same_path(staged, root)


def _begins(text: str, own: str) -> str:
    """`own` when `text` begins with it, else nothing."""
    return own if text.startswith(own) else ""


def _fixed(planned: Call) -> dict[str, Any]:
    """The planned params a folder grant matches exactly: all but the file and its source."""
    return {k: v for k, v in planned.params.items() if k not in _LOOSE}

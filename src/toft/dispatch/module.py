"""ModuleSpec: what every module and plugin exports as `MODULE`."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from toft.contracts import ExecutionResult
from toft.core.config import ConnectorConfig, ModuleConfig
from toft.core.params import Params
from toft.core.personal import PERSONAL
from toft.dispatch.carried import Carried
from toft.dispatch.handler import Handler, HandlerContext
from toft.dispatch.tally import Tallied

if TYPE_CHECKING:
    from toft.core.catalog import Catalog
    from toft.core.tenant import TenantContext
    from toft.dispatch.dispatcher import RunStore
    from toft.dispatch.executor import Executor


@dataclass(frozen=True)
class NameSource:
    """Where the names of a `complete` type are listed, for the CLI's completion and prompts:
    `operation` reports a list of records under `key`; each record's `field` is a name. Only
    the records whose fields hold the values in `where` count (`{"status": "active"}`). It
    runs with `params` (none by default: `{"type": "profile"}` lists one artifact type), and
    the values of the `given` fields already typed for the command being completed (a
    project's tasks need its `scope`); with one of them not typed yet, there are no names. A
    `maybe` field's value goes along when it is typed. For names too many to list, the
    param `typed` takes the word as it is typed so far, and the operation lists those that
    start with it. `suffix` follows each name: `=` where the person types a value next. A
    question shows the record's field `beside` with each: what an id is of, say. `of`: the
    field with the id of the artifact that it was done to, whose name stands beside it then too.
    `titled`: what is beside is a title, which the call takes too, and Tab offers it in the place
    of the id; the id stays where two have it, or something of one of these types has it by now.
    `own`: the level's own alone, and none of personal's from a tenant, as the call would change
    them. `said` is what a question calls the type when there is none to offer (the type itself, by
    default); None: it says nothing then, as the list may lack some."""

    operation: str
    key: str
    field: str = "name"
    where: Mapping[str, Any] = MappingProxyType({})
    given: tuple[str, ...] = ()
    params: Mapping[str, Any] = MappingProxyType({})
    maybe: tuple[str, ...] = ()
    typed: str | None = None
    suffix: str = ""
    beside: str | None = None
    of: str | None = None
    titled: tuple[str, ...] | None = None
    own: bool = False
    said: str | None = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "where", MappingProxyType(dict(self.where)))
        object.__setattr__(self, "params", MappingProxyType(dict(self.params)))


def to_undo(module: str) -> NameSource:
    """The runs whose changes the module's `undo` can still take back."""
    return NameSource(
        f"{module}.undoable", key="changes", field="run_id", beside="operation", of="artifact",
        said="change to undo",
    )  # fmt: skip


# the shortcut words a field marked `complete` takes, in the CLI and the facades
SHORTCUT_WORDS = ("@last", "@last-run")
# the `complete` of a field that names an operation (explain's OPERATION): its names are
# the operations there are, so no module's NameSource lists them
OPERATION_NAMES = "operation"

type Dispatch = Callable[..., ExecutionResult]  # dispatch(operation, **params), at one level


@dataclass(frozen=True)
class Shortcut:
    """What a shortcut word (`@last`) stands for in a field of one of `types`: the name
    `find(dispatch, complete)` gives, dispatching at the level of the call it serves (a
    session's own, or personal's) with the field's `complete` type."""

    types: frozenset[str]
    find: Callable[[Dispatch, str], str]

    def __post_init__(self) -> None:
        object.__setattr__(self, "types", frozenset(self.types))


@dataclass(frozen=True)
class Staged:
    """An artifact type whose artifacts have a stage (`artifacts.set_stage`): those of its `kinds`
    alone, when it names some. `unfinished` is the module's hidden read-only operation that says
    what is still open of one, by its `id`: its report lists it under `unfinished`, each with the
    `code`, the `message` and the `hint` of a warning, and in `names` the owner's words in them,
    which run history keeps out. A move ahead gives those warnings, and is never refused for
    them."""

    kinds: tuple[str, ...] = ()
    unfinished: str | None = None


class Where(StrEnum):
    """Where the thing is that an artifact stands for."""

    THERE = "there"
    TRASH = "trash"  # in its module's trash
    GONE = "gone"  # for good
    AWAY = "away"  # not there; its module, which put the artifact away for it, says no more


@dataclass(frozen=True)
class Whereabouts:
    """What a module's read of `ModuleSpec.whereabouts` reports of an artifact's thing."""

    state: Where
    until: str | None = None  # of one in the trash: till when it is kept there for sure
    restore: str | None = None  # the command that brings it back; None: none does any more

    def report(self) -> dict[str, Any]:
        return asdict(self)


def for_personal(command: str) -> str:
    """`command`, which a module gives for its own level (`Whereabouts.restore`), as a tenant gives
    it for one of personal's."""
    return command.replace("toft ", f"toft --tenant {PERSONAL} ", 1)


@dataclass(frozen=True, kw_only=True)
class WhereaboutsParams(Params):
    """What a read of `ModuleSpec.whereabouts` takes: things of its module, any number of them at
    once, as a list has many."""

    ids: list[str] = field(
        default_factory=list, metadata={"help": "Artifacts, each by its whole id."}
    )
    names: list[str] = field(
        default_factory=list,
        metadata={
            "help": "Things that have no artifact, each by its name, as the address of its page "
            "in the console has it."
        },
    )
    personal: bool = field(
        default=False, metadata={"help": "They are personal's, and the call is a tenant's."}
    )

    def told(
        self, of: Callable[[str], Whereabouts], named: Callable[[str], Whereabouts]
    ) -> dict[str, dict[str, Any]]:
        """What the read reports: where each is, by its id and by its name."""
        return {
            "ids": {one: of(one).report() for one in self.ids},
            "names": {one: named(one).report() for one in self.names},
        }


@dataclass(frozen=True)
class ModuleSpec:
    name: str
    config_cls: type[ModuleConfig]
    handlers: tuple[type[Handler], ...]
    owns_scope: bool = False
    scope: str | None = None  # its scope's top-level name when owns_scope; None: its name
    made_again: tuple[str, ...] = ()  # folders in its scope that it makes again: in no backup
    artifact_types: tuple[str, ...] = ()
    # those of them whose active artifacts may share a name, as a task's title does; an
    # artifact of any other type has its name alone
    shared_names: tuple[str, ...] = ()
    # those of them whose artifacts have a stage; one of any other type or kind has none
    stages: Mapping[str, Staged] = MappingProxyType({})
    # those of them whose thing can go without its artifact, or have none, each to the module's
    # hidden read-only operation that says where some of them are now (`WhereaboutsParams`,
    # `Whereabouts`). While that is not `there`, only the module makes the artifact active
    whereabouts: Mapping[str, str] = MappingProxyType({})
    # those of them whose things a parcel carries, each with the version of its document and the
    # module's hidden operations that say what it needs, write it, take it in and take that back
    # (`toft.dispatch.carried`)
    carried: Mapping[str, Carried] = MappingProxyType({})
    # what it tells the global view of a level, and its hidden, child-only read that does
    # (`toft.dispatch.tally`): how many, how much and when, never what
    tally: Tallied | None = None
    # platform -> its engine's config; the plugin that holds a platform owns its feature
    connector_configs: Mapping[str, type[ConnectorConfig]] = MappingProxyType({})
    # the modules of toft's or its own that its calls import only as they work (its engines), by
    # their whole names. A job imports them before its call begins, so an update of toft in
    # between takes nothing from it (`toft.dispatch.loaded`)
    loads: tuple[str, ...] = ()
    # the class of the module's catalog, when it keeps one: a restore migrates and settles the
    # backup's copy with it (`Catalog.carry_over`)
    catalog: type[Catalog] | None = None
    # the module that keeps run history (runs): its tenant and its config -> its RunStore
    # (the session injects it into the Dispatcher)
    run_store: Callable[[TenantContext, ModuleConfig], RunStore] | None = None
    # the one module that runs runtime operations (runtimes): its context -> the executor. A
    # second module that sets it is refused with EXECUTOR_EXISTS.
    executor: Callable[[HandlerContext], Executor] | None = None
    # `complete` type -> where its names are listed; one module lists each type (a second is
    # refused with NAME_SOURCE_EXISTS)
    names: Mapping[str, NameSource] = MappingProxyType({})
    # shortcut word (one of SHORTCUT_WORDS) -> what it stands for: the module that keeps what
    # it names fills it (artifacts `@last`, runs `@last-run`); one module fills each word
    shortcuts: Mapping[str, Shortcut] = MappingProxyType({})
    # wraps the module's own command group facade (`s.<module>`): the session calls it once,
    # with the generic facade, and gives what it returns (dataset's adds `s.dataset["a.t"]`).
    # The generic one's `module_config` is the module's config in that session
    facade: Callable[[Any], Any] | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "scope", self.scope or self.name)
        object.__setattr__(
            self, "connector_configs", MappingProxyType(dict(self.connector_configs))
        )
        object.__setattr__(self, "stages", MappingProxyType(dict(self.stages)))
        object.__setattr__(self, "whereabouts", MappingProxyType(dict(self.whereabouts)))
        object.__setattr__(self, "carried", MappingProxyType(dict(self.carried)))
        object.__setattr__(self, "names", MappingProxyType(dict(self.names)))
        object.__setattr__(self, "shortcuts", MappingProxyType(dict(self.shortcuts)))
